#!/usr/bin/env python3
"""Tablas en Markdown de la fase 1 a partir de los informes ya calculados (no mide nada).

uso: phase1_tables.py --stages work/census/niveles-X/stages.json --native-abi work/census/nativo-abi-Os/plan.json
                      --native-plain work/census/nativo-plain-Os/plan.json --zones work/census/zonas-X.json
                      [--partial "nivel 5"]

Imprime: reparto por niveles, código nativo necesario por nivel, conjunto único nativo y zonas de sprites.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys


def n(x) -> str:
    """Número con punto de millar y coma decimal."""
    if isinstance(x, float):
        s = f"{x:,.1f}"
    else:
        s = f"{x:,}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stages", required=True, type=pathlib.Path)
    ap.add_argument("--native-abi", required=True, type=pathlib.Path)
    ap.add_argument("--native-plain", required=True, type=pathlib.Path)
    ap.add_argument("--zones", required=True, type=pathlib.Path)
    ap.add_argument("--partial", action="append", default=[])
    ap.add_argument("--areas", type=pathlib.Path, help="salida --json de area_report.py: zonas del propio juego")
    a = ap.parse_args(argv)
    st = json.loads(a.stages.read_text(encoding="utf-8"))
    code_pages = st.pop("_paginas_de_1k_con_codigo", None)
    plain = next(k for k in next(iter(st.values())) if k.startswith("kb_sh2_") and "plain" in k)
    abi = next(k for k in next(iter(st.values())) if k.startswith("kb_sh2_") and "abi" in k)

    def name(k):
        return k + (" (parcial)" if k in a.partial else "")

    print("| | Funciones activas | 68000 (KB) | SH-2 sin/con convención (KB) | Tablas leídas (KB) | En páginas de 1 KB | "
          "De ellas, sin código | En páginas de 4 KB | Sprites (casillas / KB) | Fondos 8/16/32 (KB) |")
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    order = [k for k in st if not k.startswith("propio")]
    for k in order:
        s = st[k]
        print(f"| {name(k)} | {n(s['funciones'])} | {n(s['kb_68000'])} | {n(round(s[plain]))} / {n(round(s[abi]))} | "
              f"{n(round(s['kb_datos_rom']))} | {n(s['kb_datos_en_paginas_de_1k'])} | "
              f"{n(s['kb_datos_en_paginas_de_1k_sin_codigo']) if 'kb_datos_en_paginas_de_1k_sin_codigo' in s else ''} | "
              f"{n(s['kb_datos_en_paginas_de_4k'])} | {n(s['casillas_sprites'])} / {n(s['kb_sprites'])} | "
              f"{' / '.join(n(x) for x in s['casillas_fondos_8_16_32'])} ({n(s['kb_fondos'])}) |")
    if code_pages is not None:
        print(f"\nPáginas de 1 KB del programa que llevan código: {n(code_pages)} KB.")
    print()
    print("| Propio de cada nivel (lo que no es común) | Funciones | SH-2 sin/con convención (KB) | Tablas (KB) | Sprites (KB) | Fondos (KB) |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for k in st:
        if k.startswith("propio"):
            s = st[k]
            print(f"| {name(k.replace('propio de ', ''))} | {n(s['funciones'])} | {n(round(s[plain]))} / {n(round(s[abi]))} | "
                  f"{n(round(s['kb_datos_rom']))} | {n(s['kb_sprites'])} | {n(s['kb_fondos'])} |")
    print()
    pa = json.loads(a.native_abi.read_text(encoding="utf-8"))
    pp = json.loads(a.native_plain.read_text(encoding="utf-8"))
    print("| Nivel | Todo lo ejecutado (KB de SH-2, sin/con) | 95 % de las ejecuciones | 99 % | 99,9 % |")
    print("| --- | ---: | ---: | ---: | ---: |")
    for k in pa["niveles"]:
        x, y = pp["niveles"][k], pa["niveles"][k]
        print(f"| {name(k)} | {n(x['kb_sh2_todas'])} / {n(y['kb_sh2_todas'])} | {n(x['kb_95'])} / {n(y['kb_95'])} | "
              f"{n(x['kb_99'])} / {n(y['kb_99'])} | {n(x['kb_999'])} / {n(y['kb_999'])} |")
    print(f"| unión de los conjuntos del 99,9 % | {n(pp['union_de_los_conjuntos_del_99_9_por_nivel']['kb'])} / "
          f"{n(pa['union_de_los_conjuntos_del_99_9_por_nivel']['kb'])} | | | |")
    print()
    print("| Código nativo en RAM (KB de SH-2) | Funciones (sin/con) | Parte nativa en el peor nivel, sin convención | "
          "Coste extra | Parte nativa en el peor nivel, con convención | Coste extra |")
    print("| ---: | ---: | ---: | ---: | ---: | ---: |")
    for k in pa["conjunto_unico"]:
        x, y = pp["conjunto_unico"][k], pa["conjunto_unico"][k]
        wx, wy = min(x["nativo_por_nivel"].values()), min(y["nativo_por_nivel"].values())
        print(f"| {k.replace(' KB', '')} | {n(x['funciones'])} / {n(y['funciones'])} | {n(float(wx))} % ({x['peor']}) | "
              f"+{n(float(x['coste_extra_peor_nivel_pct']))} % | {n(float(wy))} % ({y['peor']}) | +{n(float(y['coste_extra_peor_nivel_pct']))} % |")
    print()
    z = json.loads(a.zones.read_text(encoding="utf-8"))
    zones = z["zonas"]
    sizes = sorted(q["kb"] for q in zones)
    print(f"Zonas: {len(zones)} en {len(z['partidas'])} partidas; sprites por zona: mediana {n(int(statistics.median(sizes)))} KB, "
          f"percentil 90 {n(sizes[int(0.9 * (len(sizes) - 1))])} KB, máximo {n(sizes[-1])} KB.")
    by_stage: dict[int, list] = {}
    for q in zones:
        by_stage.setdefault(q["nivel"], []).append(q["kb"])
    print("| Nivel | Zonas vistas | Sprites de la zona mayor (KB) | Mediana (KB) |")
    print("| --- | ---: | ---: | ---: |")
    for k in sorted(by_stage):
        v = by_stage[k]
        print(f"| {k} | {len(v)} | {n(max(v))} | {n(int(statistics.median(v)))} |")
    for name_, p in z["partidas"].items():
        print(f"- {name_}: ventanas de 1000/3000/5000 imágenes, máximo {n(p['ventana_1000']['kb_max'])} / {n(p['ventana_3000']['kb_max'])} / "
              f"{n(p['ventana_5000']['kb_max'])} KB; casillas nuevas por tramo de 1000 imágenes: mediana "
              f"{n(p['nuevas_por_tramo_de_1000']['mediana'])}, máximo {n(p['nuevas_por_tramo_de_1000']['max'])} "
              f"({n(p['nuevas_por_tramo_de_1000']['kb_max'])} KB)")
    if a.areas:
        rows = [r for r in json.loads(a.areas.read_text(encoding="utf-8")) if r["imagenes_max"] >= 300]
        print()
        print("| Nivel | Zonas del juego | Sprites de la zona mayor en una partida (KB) | Uniendo todas las partidas (KB) | "
              "Fondos de la zona mayor (KB) |")
        print("| --- | ---: | ---: | ---: | ---: |")
        for s in sorted({r["nivel"] for r in rows}):
            v = [r for r in rows if r["nivel"] == s]
            sc = [r["kb_fondos"] for r in v if r["kb_fondos"]]
            print(f"| {s} | {len(v)} | {n(max(r['kb_max_por_partida'] for r in v))} | {n(max(r['kb_union'] for r in v))} | "
                  f"{n(max(sc)) if sc else ''} |")
        one = sorted(r["kb_max_por_partida"] for r in rows)
        uni = sorted(r["kb_union"] for r in rows)
        print(f"\nZonas del juego: {len(rows)}. En una partida: mediana {n(one[len(one) // 2])} KB, máximo {n(one[-1])} KB. "
              f"Uniendo partidas: mediana {n(uni[len(uni) // 2])} KB, máximo {n(uni[-1])} KB.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
