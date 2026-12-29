#!/usr/bin/env python3
"""Encaje en la memoria de Saturn, nivel a nivel, a partir de los informes ya calculados (no mide nada).

uso: fit_report.py --stages .../niveles/stages.json --areas zonas-2p.json [--areas-4p zonas-4p.json]
                   [--fixed 800] [--native 600] [--high 944] [--low 1024] [--cart 4096] [--json SALIDA]

Todo es MODELLED. Suma para cada nivel:
  diseño C (el de The Punisher): lo fijo + el código nativo que pesa + las páginas de 1 KB del programa que llevan
            código (para el intérprete) + las tablas del nivel que no van ya en esas páginas + los sprites de su
            zona mayor;
  diseño B (el del kit): lo fijo + todo el código que el nivel ejecutó, traducido + las tablas del nivel en
            páginas de 1 KB + los sprites de su zona mayor.
Los sprites se dan de dos maneras: lo que usó una sola partida y la unión de todas las partidas de --areas.
--fixed sale del mapa de memoria de la última versión de The Punisher (760 KB de programa base, variables y
búferes) más unos 40 KB de lo que añade CPS-2 (ASSUMED).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys


def n(x) -> str:
    return f"{x:,}".replace(",", ".")


def zones(path: pathlib.Path) -> dict[int, tuple[int, int]]:
    """nivel -> (zona mayor en una partida, zona mayor uniendo partidas), en KB."""
    out: dict[int, tuple[int, int]] = {}
    for r in json.loads(path.read_text(encoding="utf-8")):
        if r["imagenes_max"] < 300:
            continue
        one, uni = out.get(r["nivel"], (0, 0))
        out[r["nivel"]] = (max(one, r["kb_max_por_partida"]), max(uni, r["kb_union"]))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stages", required=True, type=pathlib.Path)
    ap.add_argument("--areas", required=True, type=pathlib.Path)
    ap.add_argument("--areas-4p", type=pathlib.Path)
    ap.add_argument("--fixed", type=int, default=800)
    ap.add_argument("--native", type=int, default=600)
    ap.add_argument("--high", type=int, default=944)
    ap.add_argument("--low", type=int, default=1024)
    ap.add_argument("--cart", type=int, default=4096)
    ap.add_argument("--json", type=pathlib.Path)
    a = ap.parse_args(argv)
    st = json.loads(a.stages.read_text(encoding="utf-8"))
    code_pages = st.pop("_paginas_de_1k_con_codigo")
    plain = next(k for k in st["demo"] if k.startswith("kb_sh2_") and "plain" in k)
    abi = next(k for k in st["demo"] if k.startswith("kb_sh2_") and "abi" in k)
    budget = a.high + a.low + a.cart
    z2 = zones(a.areas)
    z4 = zones(a.areas_4p) if a.areas_4p else {}
    rows = []
    for s in sorted(z2):
        v = st[f"nivel {s}"]
        one, uni = z2[s]
        c_base = a.fixed + a.native + code_pages + v["kb_datos_en_paginas_de_1k_sin_codigo"]
        b_lo = a.fixed + round(v[plain]) + v["kb_datos_en_paginas_de_1k"]
        b_hi = a.fixed + round(v[abi]) + v["kb_datos_en_paginas_de_1k"]
        row = dict(nivel=s, tablas_sin_codigo=v["kb_datos_en_paginas_de_1k_sin_codigo"], tablas=v["kb_datos_en_paginas_de_1k"],
                   sprites_una_partida=one, sprites_union=uni, c_una_partida=c_base + one, c_union=c_base + uni,
                   b_una_partida=[b_lo + one, b_hi + one], b_union=[b_lo + uni, b_hi + uni])
        if s in z4:
            row["sprites_4p"] = z4[s][0]
            row["c_4p"] = c_base + z4[s][0]
        rows.append(row)
    print(f"Presupuesto: {n(a.high)} + {n(a.low)} + {n(a.cart)} = {n(budget)} KB. Fijo {n(a.fixed)}, código nativo {n(a.native)}, "
          f"páginas de programa con código {n(code_pages)}.\n")
    print("| Nivel | Tablas sin código | Sprites, una partida | Sprites, unión | C, una partida (sobra) | C, unión (sobra) | "
          "C, cuatro jugadores (sobra) | B, una partida | B, unión |")
    print("| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for r in rows:
        four = f"{n(r['c_4p'])} ({n(budget - r['c_4p'])})" if "c_4p" in r else ""
        print(f"| {r['nivel']} | {n(r['tablas_sin_codigo'])} | {n(r['sprites_una_partida'])} | {n(r['sprites_union'])} | "
              f"{n(r['c_una_partida'])} ({n(budget - r['c_una_partida'])}) | {n(r['c_union'])} ({n(budget - r['c_union'])}) | {four} | "
              f"{n(r['b_una_partida'][0])} a {n(r['b_una_partida'][1])} | {n(r['b_union'][0])} a {n(r['b_union'][1])} |")
    worst_one = max(rows, key=lambda r: r["c_una_partida"])
    worst_uni = max(rows, key=lambda r: r["c_union"])
    print(f"\nC, peor nivel con los sprites de una partida: nivel {worst_one['nivel']}, {n(worst_one['c_una_partida'])} KB, "
          f"sobran {n(budget - worst_one['c_una_partida'])}.")
    print(f"C, peor nivel con los sprites de todas las partidas: nivel {worst_uni['nivel']}, {n(worst_uni['c_union'])} KB, "
          f"sobran {n(budget - worst_uni['c_union'])}.")
    if any("c_4p" in r for r in rows):
        w = max((r for r in rows if "c_4p" in r), key=lambda r: r["c_4p"])
        print(f"C, peor nivel con cuatro jugadores (una partida): nivel {w['nivel']}, {n(w['c_4p'])} KB, sobran {n(budget - w['c_4p'])}.")
    print(f"B, peor nivel con una partida: {n(max(r['b_una_partida'][0] for r in rows))} a {n(max(r['b_una_partida'][1] for r in rows))} KB; "
          f"con la unión: {n(max(r['b_union'][0] for r in rows))} a {n(max(r['b_union'][1] for r in rows))} KB.")
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(dict(presupuesto=budget, fijo=a.fixed, nativo=a.native, paginas_con_codigo=code_pages,
                                          niveles=rows), indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
