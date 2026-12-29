#!/usr/bin/env python3
"""Carga de trabajo del 68000 imagen a imagen y coste MODELADO en un SH-2, a partir del detalle del censo.

uso: tick_model.py --image PROGRAMA --detail CARPETA_EXEC --idle LO-HI --bb B [--name N] [--json SALIDA]
                   [--exec-cycles C] [--p-exec P] [--fill-high 7] [--fill-low 56] [--fill-cart 80]

Lee detail-NNNNNN.txt (lecturas de código por instrucción en esa imagen). Para cada imagen, sin el bucle de espera:
  N  instrucciones de 68000 ejecutadas (lecturas / palabras de la instrucción)
  U  bytes distintos de código de 68000 ejecutados (huella)
Modelo (MODELADO; C, P y los costes de llenado son SUPUESTOS salvo el de cartucho, ajustado en The Punisher con un
vídeo de consola): cada byte de 68000 son B bytes de SH-2; una instrucción de SH-2 cuesta C ciclos sin fallos de
caché y se ejecuta la fracción P de lo emitido. La caché del SH-2 tiene 4 KB en líneas de 16 bytes: como mínimo se
llena una vez cada línea distinta de la imagen (huella) y como máximo cada línea ejecutada (sin reutilización).
Imprime ambos extremos para código en RAM alta, RAM baja y cartucho, en ciclos y en fracción de una imagen
(477 000 ciclos a 28,6 MHz y 60 Hz).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys

import capstone

FRAME = 477_000


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True, type=pathlib.Path)
    ap.add_argument("--detail", required=True, type=pathlib.Path)
    ap.add_argument("--idle", required=True)
    ap.add_argument("--bb", required=True, type=float)
    ap.add_argument("--name", default="")
    ap.add_argument("--exec-cycles", type=float, default=1.4)
    ap.add_argument("--p-exec", type=float, default=0.8)
    ap.add_argument("--fill-high", type=float, default=7)
    ap.add_argument("--fill-low", type=float, default=56)
    ap.add_argument("--fill-cart", type=float, default=80)
    ap.add_argument("--json", type=pathlib.Path)
    a = ap.parse_args(argv)
    rom = a.image.read_bytes()
    md = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_M68K_000 | capstone.CS_MODE_BIG_ENDIAN)
    lo, hi = (int(x, 16) for x in a.idle.split("-"))
    size_cache: dict[int, int] = {}

    def size(pc):
        if pc not in size_cache:
            i = next(md.disasm(rom[pc:pc + 12], pc, 1), None)
            size_cache[pc] = i.size if i else 2
        return size_cache[pc]

    rows = []
    for p in sorted(a.detail.glob("detail-*.txt")):
        n = u = executed_bytes = 0
        for line in p.read_text().splitlines():
            pc, fetches = line.split()
            pc, fetches = int(pc, 16), int(fetches)
            if lo <= pc <= hi:
                continue
            s = size(pc)
            times = fetches / (s // 2)
            n += times
            executed_bytes += times * s
            u += s
        rows.append((n, u, executed_bytes))
    if not rows:
        sys.exit("sin archivos detail-*.txt")
    n_mean = statistics.fmean(r[0] for r in rows)
    u_mean = statistics.fmean(r[1] for r in rows)
    x_mean = statistics.fmean(r[2] for r in rows)
    order = sorted(rows)
    p95 = order[int(0.95 * len(order))]
    worst = order[-1]

    def model(n, u, x):
        run = x * a.bb * a.p_exec / 2 * a.exec_cycles                 # ejecutar, sin fallos de caché
        fills_min = u * a.bb / 16                                      # cada línea distinta, una vez
        fills_max = x * a.bb * a.p_exec / 16                           # cada línea ejecutada
        out = dict(ciclos_ejecucion=round(run), llenados_min=round(fills_min), llenados_max=round(fills_max))
        for name, cost in (("ram_alta", a.fill_high), ("ram_baja", a.fill_low), ("cartucho", a.fill_cart)):
            out[name] = [round((run + fills_min * cost) / FRAME, 2), round((run + fills_max * cost) / FRAME, 2)]
        return out

    report = dict(nombre=a.name, imagenes=len(rows), bytes_sh2_por_byte=a.bb,
                  media=dict(instrucciones=round(n_mean), huella_bytes=round(u_mean), bytes_ejecutados=round(x_mean),
                             repeticion=round(x_mean / u_mean, 2), **model(n_mean, u_mean, x_mean)),
                  p95=dict(instrucciones=round(p95[0]), huella_bytes=round(p95[1]), **model(*p95)),
                  peor=dict(instrucciones=round(worst[0]), huella_bytes=round(worst[1]), **model(*worst)))
    print(json.dumps(report, ensure_ascii=False))
    if a.json:
        a.json.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
