#!/usr/bin/env python3
"""Elige qué funciones quedan como entradas del código traducido acortado (tools/lift_opt.py) y en qué orden van a la RAM
alta (fase 4).

El código acortado une a cada entrada los trozos a los que se llega saltando desde ella; cuantas menos entradas, menos
veces hay que guardar y recoger registros y banderas. A una función que no es entrada solo se puede llegar así: si el
intérprete o un salto calculado van a su dirección, la ejecuta el intérprete, que hace lo mismo pero despacio. Por eso
aquí se mira, en partidas enteras, cuántas instrucciones se ejecutan después de entrar por cada sitio: las entradas por
las que pasan muy pocas se quitan.

  --entries CARPETA   recuentos de bc_free --entry-census, uno por partida: por qué entrada iba cada instrucción
  --exec CARPETA      recuentos de bc_free --exec-census de las interrupciones más cargadas: con ellos se ordenan las
                      entradas, de más a menos instrucciones ejecutadas por byte
  --least N           instrucciones que tiene que llevar una entrada, sumando todas las partidas, para quedarse

Escribe en --out una entrada por línea, en orden: sirve para --short y para --ram-code de tools/build_saturn.py.

uso: short_entries.py --native LISTA --entries CARPETA --exec CARPETA --out ARCHIVO [--map f2-5] [--least 300000]
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_host  # noqa: E402
import lift_opt  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", default="f2-5")
    ap.add_argument("--native", type=pathlib.Path, required=True)
    ap.add_argument("--entries", type=pathlib.Path, required=True)
    ap.add_argument("--exec", type=pathlib.Path, required=True)
    ap.add_argument("--least", type=int, default=300_000)
    ap.add_argument("--out", type=pathlib.Path, required=True)
    a = ap.parse_args(argv)
    text = (ROOT / "work" / "lift" / f"{a.map}-host" / "lifted_mem.c").read_text()
    functions = {f: lines for f, lines in lift_opt.parse(text).items() if f not in build_host.NATIVE}
    native, _ = build_host.read_native(str(a.native), set(functions))
    # 1. Instrucciones propias de cada entrada: las ejecutadas yendo por ella y que son de los trozos que se le unirían.
    seen = collections.defaultdict(collections.Counter)
    games = sorted(a.entries.glob("*.txt"))
    for game in games:
        for line in game.read_text().splitlines():
            word, *runs = line.split()
            mine = seen[int(word, 16)]
            for run in runs:
                at, n = run.split(":")
                mine[int(at, 16)] += int(n)
    where = {f: {x.pc & ~15 for x in functions[f] if x.pc is not None} for f in native}
    own = {}
    for entry in seen:
        if entry in native:
            reach = set().union(*(where[p] for p in lift_opt.merge(entry, functions, native, set(), 0).parts))
            own[entry] = sum(n for at, n in seen[entry].items() if at in reach)
    roots = {e for e, n in own.items() if n >= a.least} | build_host.KEEP
    # 2. Las que hacen falta además (a las que se llama por su nombre y los trozos grandes compartidos) y su peso.
    blocks, info, merged = lift_opt.build(text, native, set(roots), kernel=build_host.NATIVE)
    counts = np.zeros(0x200000, np.uint64)
    heavy = sorted(a.exec.glob("*.bin"))
    for f in heavy:
        counts += np.fromfile(f, dtype=np.uint32)
    # Cada instrucción, repartida entre las entradas que la llevan.
    owners = collections.Counter(pc for m in merged.values() for pc in {x.pc for x in m.lines if x.pc is not None})
    weight = {}
    for root, body in blocks:
        pcs = {x.pc for x in merged[root].lines if x.pc is not None}
        weight[root] = sum(int(counts[pc >> 1]) / owners[pc] for pc in pcs) / max(1, len(pcs))
    order = sorted(weight, key=lambda r: -weight[r])
    out = [f"{r:x}  # {weight[r]:.0f} por instrucción, {own.get(r, 0)} propias\n" for r in order]
    a.out.write_text("".join(out), encoding="utf-8", newline="\n")
    print(json.dumps(dict(partidas=len(games), recuentos_de_ejecucion=len(heavy), se_entra_por=len(own), minimo=a.least,
                          instrucciones_que_dejan_de_ir_traducidas=sum(n for e, n in own.items() if e not in merged),
                          de=sum(own.values()), **info), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
