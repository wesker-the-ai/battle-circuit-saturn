#!/usr/bin/env python3
"""Tamaño del código caliente: cuánto ocupan las funciones que concentran el 90, 95 y 99 % de lo ejecutado.

uso: hot_set.py --cfg CFG.json --sizes sizes.json [--idle LO-HI] [--out LISTA.txt] RUN_EXEC [RUN_EXEC ...]

Suma las ejecuciones (lecturas de código / palabras de la instrucción) de cada función en las grabaciones dadas, sin
el bucle de espera, ordena las funciones por ejecuciones por byte de SH-2 y acumula. Sirve para saber cuánta RAM
rápida hace falta para el código que de verdad pesa. Con --out escribe las funciones del 95 %, de más a menos.
"""
from __future__ import annotations

import argparse
import bisect
import collections
import json
import pathlib
import sys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", required=True, type=pathlib.Path)
    ap.add_argument("--sizes", required=True, type=pathlib.Path)
    ap.add_argument("--idle", default="1170-11be")
    ap.add_argument("--out", type=pathlib.Path)
    ap.add_argument("runs", nargs="+", type=pathlib.Path)
    a = ap.parse_args(argv)
    d = json.loads(a.cfg.read_text())
    seen = {int(k, 16): v for k, v in d["seen"].items()}
    table = json.loads(a.sizes.read_text())["funciones"]
    funcs = sorted(set(d["funcs"]) | {int(k, 16) for k in table})
    lo, hi = (int(x, 16) for x in a.idle.split("-"))
    runs_of = collections.Counter()
    for run in a.runs:
        for line in (run / "exec-final.txt").read_text().splitlines():
            pc, n = line.split()
            pc, n = int(pc, 16), int(n)
            if lo <= pc <= hi or pc not in seen:
                continue
            k = bisect.bisect_right(funcs, pc) - 1
            if k >= 0:
                runs_of[funcs[k]] += n / (seen[pc] // 2)
    total = sum(runs_of.values())
    order = sorted(runs_of, key=lambda f: -runs_of[f] / max(1, table.get(f"{f:x}", 1)))
    acc = size = 0
    marks = {0.5: None, 0.8: None, 0.9: None, 0.95: None, 0.99: None, 1.0: None}
    picked = []
    for n, f in enumerate(order, 1):
        acc += runs_of[f]
        size += table.get(f"{f:x}", 0)
        for m in marks:
            if marks[m] is None and acc >= m * total - 1e-6:
                marks[m] = dict(funciones=n, kb_sh2=round(size / 1024, 1))
        if acc <= 0.95 * total:
            picked.append(f)
    print(json.dumps(dict(variante=a.sizes.parent.name, ejecuciones=round(total), funciones_ejecutadas=len(order),
                          acumulado={f"{int(m * 100)}%": v for m, v in marks.items()}), ensure_ascii=False))
    if a.out:
        a.out.write_text(" ".join(f"{f:x}" for f in picked) + "\n", encoding="ascii")
    return 0


if __name__ == "__main__":
    sys.exit(main())
