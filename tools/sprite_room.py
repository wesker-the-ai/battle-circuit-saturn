#!/usr/bin/env python3
"""Cuánto se queda fuera según cuántas casillas de objeto quepan por escena (fase 4).

uso: sprite_room.py [--out work/saturn/gfx/cabida.json] [--sizes 3580,6140,...] [--only f3-]

--only cuenta solo los censos cuyo nombre empieza así (varios, separados por comas): f3- son las diez grabaciones de la
fase 3 y azar- las partidas al azar. Sin él cuentan todos, también las partidas que se pierden a propósito.

Entrada: el censo de casillas por escena de la comprobación de vídeo (work/vcheck/CAPTURA/casillas.bin), los
gráficos de la placa y, si está, work/saturn/gfx/packs.json (lo que lleva hoy cada paquete). Para cada tamaño, si
en la escena cupieran sus N casillas de objeto más vistas, qué parte de las apariciones (casilla por imagen en que
sale) se quedaría sin pintar. Las casillas que no pintan nada no cuentan. Cada aparición cuenta una vez, sea de la clase
de partida que sea. Es la cuenta del censo: una partida que no esté en él verá otras casillas.

Salida: una tabla por pantalla y el JSON con lo mismo por escena. Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import gfx_packs  # noqa: E402

ROOT = gfx_packs.ROOT


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "saturn" / "gfx" / "cabida.json")
    ap.add_argument("--sizes", default="3580,6140,8500,10500,12500,16000,20000")
    ap.add_argument("--only", default="", help="solo los censos cuyo nombre empieza por esto (separados por comas)")
    a = ap.parse_args(argv)
    sizes = [int(x) for x in a.sizes.split(",")]
    paths = sorted(p for p in (ROOT / "work" / "vcheck").glob("*/casillas.bin")
                   if p.parent.name != "prueba" and p.parent.name.startswith(tuple(a.only.split(","))))
    if not paths:
        sys.exit("no hay censos: tools/video_check.py")
    scenes = gfx_packs.census(paths, 1, 1)          # apariciones de verdad: sin los pesos con que se eligen los paquetes
    gfx = np.fromfile(ROOT / "work" / "dumps" / "batcir" / "gfx.bin", dtype=np.uint8)
    packs = {}
    packs_path = ROOT / "work" / "saturn" / "gfx" / "packs.json"
    if packs_path.exists():
        packs = {p["escena"]: p["objetos"]["llevadas"] for p in json.loads(packs_path.read_text(encoding="utf-8"))["paquetes"]}
    blank = b"\0" * 128
    rows = []
    total = 0.0
    out_at = np.zeros(len(sizes))
    out_now = 0.0
    for key in sorted(scenes):
        seen = scenes[key]["kinds"][0]
        weights = np.array(sorted((count for code, count in seen.items() if gfx_packs.sprite(gfx, code) != blank),
                                  reverse=True), dtype=np.float64)
        if not len(weights):
            continue
        cum = np.cumsum(weights)
        left = lambda n: float(cum[-1] - cum[min(n, len(cum)) - 1]) if n else float(cum[-1])
        name = f"{key:04x}"
        row = dict(escena=name, casillas_que_pintan=len(weights), apariciones=int(cum[-1]),
                   fuera_pct={str(n): round(100.0 * left(n) / cum[-1], 3) for n in sizes})
        if name in packs:
            row["en_el_paquete"] = packs[name]
            row["fuera_pct_con_el_paquete"] = round(100.0 * left(packs[name]) / cum[-1], 3)
            out_now += left(packs[name])
        rows.append(row)
        total += cum[-1]
        out_at += [left(n) for n in sizes]
    result = dict(censos=[p.parent.name for p in paths], tamanos=sizes,
                  fuera_pct={str(n): round(100.0 * v / total, 3) for n, v in zip(sizes, out_at)},
                  fuera_pct_con_los_paquetes=round(100.0 * out_now / total, 3) if packs else None,
                  apariciones=int(total), escenas=rows)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print("escena  pintan  " + "  ".join(f"{n:>6}" for n in sizes) + "   hoy   (% de apariciones que se quedan fuera)")
    for r in rows:
        print(f"{r['escena']}    {r['casillas_que_pintan']:6}  " + "  ".join(f"{r['fuera_pct'][str(n)]:6.2f}" for n in sizes)
              + f"  {r.get('fuera_pct_con_el_paquete', float('nan')):5.2f}")
    print("todas           " + "  ".join(f"{result['fuera_pct'][str(n)]:6.2f}" for n in sizes)
          + (f"  {result['fuera_pct_con_los_paquetes']:5.2f}" if packs else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
