#!/usr/bin/env python3
"""Busca en una grabación (golden) bytes de la RAM de trabajo que cambian pocas veces: candidatos a nivel, zona o modo.

uso: find_state.py --config C GOLDEN [--max-changes 12] [--from IRQ] [--step] [--watch DIR,DIR...]

Sin --watch lista los bytes con entre 2 y --max-changes cambios desde --from; con --step, solo los que suben de uno
en uno. Con --watch (direcciones hex) escribe todos los cambios de esos bytes: "irq dirección valor".
"""
from __future__ import annotations

import argparse
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cps2saturn" / "tools"))
import cfg  # noqa: E402
import golden_reader  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("golden", type=pathlib.Path)
    ap.add_argument("--max-changes", type=int, default=12)
    ap.add_argument("--from", dest="start", type=int, default=0)
    ap.add_argument("--step", action="store_true")
    ap.add_argument("--watch")
    a = ap.parse_args(argv)
    c = cfg.load(a.config)
    base, ws, os_ = golden_reader.sizes(c)
    watch = [int(x, 16) - base for x in a.watch.split(",")] if a.watch else None
    prev = None
    count = np.zeros(ws, dtype=np.int32)
    log: dict[int, list[tuple[int, int]]] = {}
    for n, _, image in golden_reader.records(a.golden, ws, os_, True):
        cur = np.frombuffer(image, dtype=np.uint8)[:ws]
        if watch is not None:
            for w in watch:
                if prev is None or cur[w] != prev[w]:
                    print(n, f"{base + w:06x}", int(cur[w]))
        elif prev is not None and n >= a.start:
            idx = np.flatnonzero(cur != prev)
            count[idx] += 1
            for i in idx[count[idx] <= a.max_changes]:
                log.setdefault(int(i), []).append((n, int(cur[i])))
        elif prev is None or n < a.start:
            pass
        prev = cur.copy()
    if watch is None:
        for i in sorted(log):
            if not 2 <= count[i] <= a.max_changes:
                continue
            vals = [v for _, v in log[i]]
            if a.step and not all(b - a_ == 1 for a_, b in zip(vals, vals[1:])):
                continue
            print(f"{base + i:06x}", " ".join(f"{n}:{v}" for n, v in log[i]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
