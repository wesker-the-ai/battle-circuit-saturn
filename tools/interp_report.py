#!/usr/bin/env python3
"""Qué código pasa por el intérprete en una ejecución libre del PC y qué funciones convendría traducir (fase 4).

uso: interp_report.py --census ARCHIVO [ARCHIVO ...] --native LISTA [--map f2-5] [--sizes work/sh2/f2-5-host-Os/sizes.json]
                      [--total N] [--cover 99] [--out LISTA_NUEVA]

ARCHIVO es lo que deja bc_free --interp-census (tools/free_run.py ... --interp-census ARCHIVO, con una construcción
híbrida de tools/build_host.py --native LISTA): cuántas veces ha interpretado cada instrucción.
Reparte esas instrucciones por función del mapa (la entrada anterior más cercana) y dice:
  - cuántas instrucciones se han interpretado y, con --total (instrucciones de la ejecución), qué parte son
  - cuántas caen en funciones que SÍ están en la lista (se ha entrado en ellas por el medio: el intérprete sigue
    con el resto de la rutina) y cuántas en funciones que no están
  - las funciones interpretadas que más pesan, con su tamaño en SH-2
Con --out escribe la lista de funciones que no están en LISTA y cubren el --cover % de lo interpretado, por
instrucciones interpretadas por byte de SH-2 (para añadirlas a las traducidas).
Solo direcciones y recuentos.
"""
from __future__ import annotations

import argparse
import bisect
import json
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--census", required=True, type=pathlib.Path, nargs="+")
    ap.add_argument("--native", required=True, type=pathlib.Path)
    ap.add_argument("--map", default="f2-5")
    ap.add_argument("--sizes", type=pathlib.Path, default=ROOT / "work" / "sh2" / "f2-5-host-Os" / "sizes.json")
    ap.add_argument("--total", type=int)
    ap.add_argument("--cover", type=float, default=99.0)
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--out", type=pathlib.Path)
    a = ap.parse_args(argv)
    d = json.loads((ROOT / "work" / "static" / a.map / "cfg.json").read_text())
    sizes = {int(k, 16): v for k, v in json.loads(a.sizes.read_text())["funciones"].items()}
    funcs = sorted(set(d["funcs"]) | set(sizes))
    native = {int(t, 16) for line in a.native.read_text().splitlines() for t in line.split("#")[0].split()}
    counts = None
    for path in a.census:
        c = np.fromfile(path, "<u4").astype(np.int64)
        counts = c if counts is None else counts + c
    at = np.flatnonzero(counts)
    per_function: dict[int, int] = {}
    for i in at.tolist():
        k = bisect.bisect_right(funcs, i * 2) - 1
        owner = funcs[k] if k >= 0 else -1
        per_function[owner] = per_function.get(owner, 0) + int(counts[i])
    total = int(counts.sum())
    inside = sum(n for f, n in per_function.items() if f in native)
    out = dict(instrucciones_interpretadas=total, instrucciones_distintas=int(at.size), funciones=len(per_function),
               en_funciones_de_la_lista=inside, en_funciones_fuera_de_la_lista=total - inside)
    if a.total:
        out["parte_del_total_pct"] = round(100.0 * total / a.total, 3)
    print(json.dumps(out, ensure_ascii=False))
    order = sorted(per_function.items(), key=lambda kv: -kv[1])
    print("las que más pesan (función, instrucciones interpretadas, % de lo interpretado, bytes de SH-2, en la lista):")
    for f, n in order[:a.top]:
        print(f"  {f:6x} {n:10d} {100.0 * n / total:6.2f} {sizes.get(f, 0):6d} {'sí' if f in native else 'no'}")
    if a.out:
        outside = [(f, n) for f, n in per_function.items() if f not in native and f in sizes]
        outside.sort(key=lambda kv: -kv[1] / max(1, sizes[kv[0]]))
        want = a.cover / 100.0 * sum(n for _, n in outside)
        chosen, got, used = [], 0, 0
        for f, n in outside:
            if got >= want:
                break
            chosen.append(f)
            got += n
            used += sizes[f]
        a.out.write_text("".join(f"{f:x}\n" for f in sorted(chosen)))
        print(json.dumps(dict(lista=str(a.out), funciones=len(chosen), bytes_de_sh2=used,
                              cubre_pct=round(100.0 * got / max(1, sum(n for _, n in outside)), 2)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
