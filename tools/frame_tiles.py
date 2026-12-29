#!/usr/bin/env python3
"""Sprites por imagen en una grabación: casillas de 16x16 visibles (una orden de VDP1 cada una), casillas distintas
y bancos de color vivos.

uso: frame_tiles.py --config C [--step 4] [--skip 1000] [--json SALIDA] GOLDEN [GOLDEN ...]

Lee la tabla de objetos de una de cada --step interrupciones grabadas, desde la --skip (arranque y título fuera).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cps2saturn" / "tools"))
import cfg  # noqa: E402
import cps_objects  # noqa: E402
import golden_reader  # noqa: E402


def pcts(values: list[int]) -> dict:
    v = np.array(values)
    return dict(p50=int(np.percentile(v, 50)), p95=int(np.percentile(v, 95)), p99=int(np.percentile(v, 99)), max=int(v.max()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--step", type=int, default=4)
    ap.add_argument("--skip", type=int, default=1000)
    ap.add_argument("--json", type=pathlib.Path)
    ap.add_argument("goldens", nargs="+", type=pathlib.Path)
    a = ap.parse_args(argv)
    c = cfg.load(a.config)
    base, ws, os_ = golden_reader.sizes(c)
    g = cps_objects.geometry(c)
    report = {}
    print("| Partida | Casillas visibles: mediana | P95 | P99 | Máximo | Casillas distintas: P95 | Máximo | Bancos de color: P95 | Máximo |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for path in a.goldens:
        visible, distinct, banks = [], [], []
        for n, _, image in golden_reader.records(path, ws, os_, True):
            if n < a.skip or n % a.step:
                continue
            codes, bk, count = set(), set(), 0
            for t, on in cps_objects.tiles(image[ws:], g):
                if on:
                    count += 1
                    codes.add(t.code)
                    bk.add(t.bank)
            visible.append(count)
            distinct.append(len(codes))
            banks.append(len(bk))
        name = path.parent.name
        r = dict(visibles=pcts(visible), distintas=pcts(distinct), bancos=pcts(banks), muestras=len(visible))
        report[name] = r
        print(f"| {name} | {r['visibles']['p50']} | {r['visibles']['p95']} | {r['visibles']['p99']} | {r['visibles']['max']} | "
              f"{r['distintas']['p95']} | {r['distintas']['max']} | {r['bancos']['p95']} | {r['bancos']['max']} |")
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
