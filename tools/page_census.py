#!/usr/bin/env python3
"""Qué parte de la imagen del programa lee cada escena.

En el cartucho de 4 MB van el código traducido frío y la imagen del programa del juego (tools/saturn_image.py), y no
sobra nada. Pero cada escena (nivel y zona, la clave con la que la consola cambia de paquete de gráficos) lee solo
una parte de la imagen: el resto podría llevar, mientras dura la escena, casillas de objeto que hoy no caben. Aquí
se mide cuánto.

Los censos los deja la ejecución libre del PC con --scene-census (tools/host/bc_free.c): por escena, qué bloques de
256 bytes de la imagen se han leído. Tiene que ser una construcción híbrida con la misma lista de funciones
traducidas que la consola (work/host/f2-5-n900x), porque las funciones que la consola interpreta leen sus
instrucciones de la imagen y las traducidas no. Se hacen de paso con:

    tools/video_check.py --packs work/saturn/gfx/PACKS.BIN --build f2-5-n900x --scene-census work/census/paginas

Uso:  page_census.py [--census work/census/paginas] [--packs work/saturn/gfx/packs.json]

Escribe work/census/paginas/resumen.json y enseña una tabla. Es una medida, no un plan: un bloque que ninguna
grabación ha leído en una escena puede leerse en una partida distinta (otro personaje, otra ruta, otro idioma).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import struct
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
BLOCK = 256
BLOCKS = 0x4000


def load(path: pathlib.Path) -> dict:
    data = path.read_bytes()
    if data[:8] != b"BCSC0001":
        sys.exit(f"{path}: no es un censo por escena")
    (count,) = struct.unpack_from(">I", data, 8)
    out, at = {}, 12
    for _ in range(count):
        key, irqs = struct.unpack_from(">2I", data, at)
        out[key] = (irqs, np.frombuffer(data, np.uint8, BLOCKS, at + 8) != 0)
        at += 8 + BLOCKS
    return out


def coarse(seen: np.ndarray, blocks: int) -> np.ndarray:
    """Los bloques leídos, en trozos de `blocks` bloques: un trozo cuenta si se lee algo de él."""
    return seen.reshape(-1, blocks).any(axis=1)


def runs(free: np.ndarray) -> list:
    """Tramos seguidos de trozos libres: (primero, cuántos)."""
    edge = np.diff(np.concatenate(([0], free.astype(np.int8), [0])))
    return list(zip(np.flatnonzero(edge == 1).tolist(), (np.flatnonzero(edge == -1) - np.flatnonzero(edge == 1)).tolist()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--census", type=pathlib.Path, default=ROOT / "work" / "census" / "paginas")
    ap.add_argument("--packs", type=pathlib.Path, default=ROOT / "work" / "saturn" / "gfx" / "packs.json")
    ap.add_argument("--image", type=pathlib.Path, default=ROOT / "work" / "saturn" / "image")
    a = ap.parse_args(argv)
    files = sorted(p for p in a.census.glob("*.bin"))
    if not files:
        sys.exit(f"no hay censos en {a.census}")
    info = json.loads((a.image / "image.json").read_text(encoding="utf-8"))
    image_bytes = (a.image / "opcodes.bin").stat().st_size
    used = (image_bytes + BLOCK - 1) // BLOCK
    scenes: dict[int, list] = {}
    by_capture: dict[str, np.ndarray] = {}
    for path in files:
        mine = by_capture.setdefault(path.stem, np.zeros(BLOCKS, bool))
        for key, (irqs, seen) in load(path).items():
            if seen[used:].any():
                sys.exit(f"{path}: lecturas más allá de la imagen")
            mine |= seen
            entry = scenes.setdefault(key, [0, np.zeros(BLOCKS, bool), []])
            entry[0] += irqs
            entry[1] |= seen
            entry[2].append(path.stem)
    packs = {}
    if a.packs.exists():
        for p in json.loads(a.packs.read_text(encoding="utf-8"))["paquetes"]:
            packs[int(p["escena"], 16)] = p["objetos"]
    everything = np.zeros(BLOCKS, bool)
    for _, seen, _ in scenes.values():
        everything |= seen
    in_how_many = np.zeros(BLOCKS, np.int32)
    for _, seen, _ in scenes.values():
        in_how_many += seen
    rows = []
    for key in sorted(scenes):
        irqs, seen, captures = scenes[key]
        page = coarse(seen[:used + (-used % 16)], 16)                  # trozos de 4 KB
        pages = (used + 15) // 16
        free_pages = ~page[:pages]
        free_runs = runs(free_pages)
        objects = packs.get(key)
        row = dict(escena=f"{key:04x}", interrupciones=irqs, partidas=captures,
                   leido_bytes=int(seen[:used].sum()) * BLOCK,
                   leido_en_trozos_de_4k_bytes=int(page[:pages].sum()) * 4096,
                   libre_en_trozos_de_4k_bytes=int(free_pages.sum()) * 4096,
                   tramos_libres=len(free_runs),
                   tramo_libre_mayor_bytes=max((n for _, n in free_runs), default=0) * 4096)
        if objects:
            wanted = objects["vistas"] - objects["que_no_pintan_nada"]
            row.update(casillas_de_objeto_que_pintan=wanted, casillas_que_hoy_se_quedan_fuera=objects["fuera"],
                       casillas_que_cabrian_en_lo_libre=row["libre_en_trozos_de_4k_bytes"] // 128,
                       caben_todas=row["libre_en_trozos_de_4k_bytes"] // 128 >= objects["fuera"] + objects.get("en_el_almacen", 0))
        rows.append(row)
    # ¿Ha convergido el censo? Lo que cada partida lee y ninguna de las otras: si se hubieran sacado los huecos de las
    # demás, esa partida habría leído de un hueco.
    pages_used = (used + 15) // 16
    alone = []
    for name, mine in by_capture.items():
        others = np.zeros(BLOCKS, bool)
        for other, seen in by_capture.items():
            if other != name:
                others |= seen
        only = mine & ~others
        mine_pages = coarse(mine[:pages_used * 16], 16)
        other_pages = coarse(others[:pages_used * 16], 16)
        alone.append(dict(partida=name, leido_bytes=int(mine[:used].sum()) * BLOCK,
                          solo_esta_partida_bytes=int(only[:used].sum()) * BLOCK,
                          trozos_de_4k_que_solo_lee_esta_partida=int((mine_pages & ~other_pages).sum())))
    total = dict(imagen=info.get("sha256"), imagen_bytes=image_bytes, censos=[p.stem for p in files], escenas=len(rows),
                 lo_que_cada_partida_lee_y_las_demas_no=alone,
                 leido_en_alguna_escena_bytes=int(everything[:used].sum()) * BLOCK,
                 nunca_leido_bytes=int((~everything[:used]).sum()) * BLOCK,
                 nunca_leido_en_trozos_de_4k_bytes=int((~coarse(everything[:used + (-used % 16)], 16)[:(used + 15) // 16]).sum()) * 4096,
                 leido_en_todas_las_escenas_bytes=int((in_how_many[:used] == len(rows)).sum()) * BLOCK,
                 leido_en_una_sola_escena_bytes=int((in_how_many[:used] == 1).sum()) * BLOCK,
                 escenas_en_las_que_cabrian_todas_las_casillas=sum(1 for r in rows if r.get("caben_todas")),
                 por_escena=rows)
    (a.census / "resumen.json").write_text(json.dumps(total, indent=1, ensure_ascii=False), encoding="utf-8")
    print("escena  interr.   leído  leído(4K)  libre(4K) tramos  casillas: pintan  fuera hoy  cabrían  ¿todas?")
    for r in rows:
        print(f'{r["escena"]}  {r["interrupciones"]:8} {r["leido_bytes"]:8} {r["leido_en_trozos_de_4k_bytes"]:9} '
              f'{r["libre_en_trozos_de_4k_bytes"]:9} {r["tramos_libres"]:5}  '
              f'{r.get("casillas_de_objeto_que_pintan", 0):12} {r.get("casillas_que_hoy_se_quedan_fuera", 0):9} '
              f'{r.get("casillas_que_cabrian_en_lo_libre", 0):9}  {"sí" if r.get("caben_todas") else "no"}')
    for r in alone:
        print(f'{r["partida"]:12} lee {r["leido_bytes"]:8} bytes; solo ella {r["solo_esta_partida_bytes"]:7} bytes, '
              f'{r["trozos_de_4k_que_solo_lee_esta_partida"]:4} trozos de 4K')
    print(json.dumps({k: v for k, v in total.items() if k not in ("por_escena", "lo_que_cada_partida_lee_y_las_demas_no")},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
