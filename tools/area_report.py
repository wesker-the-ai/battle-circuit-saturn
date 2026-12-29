#!/usr/bin/env python3
"""Casillas de sprites y de fondos por zona del juego (byte de nivel + byte de zona), uniendo varias partidas.

uso: area_report.py --config C [--stage-addr ff5934] [--area-addr ff5d2e] [--step 2] [--demo 1000]
                    [--scroll SCROLL.txt ...] [--json SALIDA] GOLDEN [GOLDEN ...]

Cada interrupción grabada (una de cada --step) se apunta a la zona (nivel, zona) que marcan en ese momento los dos
bytes del juego. Las primeras --demo interrupciones (arranque y título) quedan fuera.
  por partida  casillas distintas que una sola partida dibujó en esa zona: lo que hace falta para esa partida.
  unión        casillas que dibujó alguna de las partidas: lo que tendría que llevar un archivo de zona que sirviera
               para todas ellas (cambia con los personajes elegidos y con lo que salga en pantalla).
--scroll: salidas de region_run.py --scroll-census NIVEL,ZONA (etiquetas "nivel.zona"); casillas de 8, 16 y 32
puntos de los tres fondos, contando el mapa entero y no solo lo visible.
Una casilla de sprite son 128 bytes (16x16 a 4 bits por punto); las de fondo, 32, 128 y 512 bytes.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cps2saturn" / "tools"))
import cfg  # noqa: E402
import cps_objects  # noqa: E402
import golden_reader  # noqa: E402

SCROLL_BYTES = (32, 128, 512)


def kb(n_bytes: int) -> int:
    return round(n_bytes / 1024)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--stage-addr", default="ff5934")
    ap.add_argument("--area-addr", default="ff5d2e")
    ap.add_argument("--step", type=int, default=2)
    ap.add_argument("--demo", type=int, default=1000)
    ap.add_argument("--scroll", type=pathlib.Path, action="append", default=[])
    ap.add_argument("--json", type=pathlib.Path)
    ap.add_argument("goldens", nargs="*", type=pathlib.Path)
    a = ap.parse_args(argv)
    c = cfg.load(a.config)
    base, ws, os_ = golden_reader.sizes(c)
    g = cps_objects.geometry(c)
    s_off, a_off = int(a.stage_addr, 16) - base, int(a.area_addr, 16) - base

    per_run: dict[tuple, dict[str, set]] = collections.defaultdict(dict)      # zona -> partida -> casillas
    frames: dict[tuple, dict[str, int]] = collections.defaultdict(dict)       # zona -> partida -> imágenes
    visits: dict[tuple, dict[str, list]] = collections.defaultdict(dict)      # zona -> partida -> [inicio, fin] por visita
    for path in a.goldens:
        name = path.parent.name
        prev = None
        for n, _, image in golden_reader.records(path, ws, os_, True):
            if n < a.demo:
                continue
            key = (image[s_off] + 1, image[a_off])
            if key != prev:
                visits[key].setdefault(name, []).append([n, n])
                prev = key
            visits[key][name][-1][1] = n
            frames[key][name] = frames[key].get(name, 0) + 1
            if n % a.step:
                continue
            per_run[key].setdefault(name, set()).update(t.code for t, on in cps_objects.tiles(image[ws:], g) if on)
        print(name, "leída", file=sys.stderr)

    scroll: dict[tuple, list[set]] = collections.defaultdict(lambda: [set(), set(), set()])
    for path in a.scroll:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("#") or not line.strip():
                continue
            label, layer, code, _ = line.split()
            if "." not in label:
                continue
            s, z = label.split(".")
            scroll[(int(s) + 1, int(z))][int(layer) - 1].add(int(code, 16))

    rows = []
    for key in sorted(set(per_run) | set(scroll)):
        runs = per_run.get(key, {})
        union = set().union(*runs.values()) if runs else set()
        sc = scroll.get(key)
        rows.append(dict(
            nivel=key[0], zona=key[1],
            partidas=len(runs),
            imagenes_max=max(frames[key].values()) if key in frames else 0,
            visita_mas_larga=max((e - s + 1 for v in visits[key].values() for s, e in v), default=0),
            casillas_por_partida=sorted((len(t) for t in runs.values()), reverse=True),
            kb_max_por_partida=kb(max((len(t) for t in runs.values()), default=0) * 128),
            casillas_union=len(union), kb_union=kb(len(union) * 128),
            casillas_fondos_8_16_32=[len(x) for x in sc] if sc else None,
            kb_fondos=kb(sum(len(x) * size for x, size in zip(sc, SCROLL_BYTES))) if sc else None,
            sprites=sorted(union)))
    print("| Nivel | Zona | Partidas | Imágenes (visita más larga) | Sprites, una partida (KB) | Sprites, unión (KB) | Fondos (KB) |")
    print("| ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for r in rows:
        if r["imagenes_max"] < 300 and not r["kb_fondos"]:
            continue
        print(f"| {r['nivel']} | {r['zona']} | {r['partidas']} | {r['visita_mas_larga']} | {r['kb_max_por_partida']} | "
              f"{r['kb_union']} | {r['kb_fondos'] if r['kb_fondos'] is not None else ''} |")
    big = [r for r in rows if r["imagenes_max"] >= 300]
    if big:
        one = max(big, key=lambda r: r["kb_max_por_partida"])
        uni = max(big, key=lambda r: r["kb_union"])
        print(f"\nmayor zona en una partida: nivel {one['nivel']} zona {one['zona']}, {one['kb_max_por_partida']} KB")
        print(f"mayor zona uniendo partidas: nivel {uni['nivel']} zona {uni['zona']}, {uni['kb_union']} KB")
        sizes = sorted(r["kb_max_por_partida"] for r in big)
        print(f"zonas: {len(big)}; mediana por partida {sizes[len(sizes) // 2]} KB")
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
