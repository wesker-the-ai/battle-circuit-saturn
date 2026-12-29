#!/usr/bin/env python3
"""Las regiones que ofrece el menú de la versión de Saturn: REGION.BIN.

uso: region_file.py [--base work/dumps/batcir] [--sets work/dumps/batcira,work/dumps/batcirj]
                    [--image work/saturn/image] [--out work/saturn/regions/REGION.BIN]

El programa base es el europeo y el menú deja elegir otra región solo si quien hace el disco ha aportado también el juego
de esa región (el asiático, el japonés): sirve de llave, como en The Punisher. Los tres programas son el mismo; lo que el
juego mira para saber su región es el byte $C0 de la cabecera. Aparte de ese hay unos pocos bytes que cambian de un juego
a otro y que el programa lee alguna vez sin que signifiquen nada (punteros que apuntan donde no deben). Van también, para
que lo que se lee sea lo del juego de cada región.

Qué bytes son: los que alguna ejecución del PC ha leído (vistas.npz, de tools/saturn_image.py), cada uno por la vista por
la que se lee, y que no son iguales en todos los juegos. En la página 0, que en la consola lleva las dos vistas, solo se
puede cambiar la de datos: si cambiara algo de lo que ahí se lee relativo a PC, se avisa y no se escribe nada.

El formato está en runtime/bc_machine.h (m_region), que es quien lo aplica al arrancar la máquina. Cabe en un sector.
Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import struct
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
REGION_AT = 0xC0                                # M_REGION_AT, runtime/bc_machine.h
SECTOR = 2048
MOST = 3                                        # BCF_REGIONS, runtime/bc_front.h
GAP = 3


def views(folder: pathlib.Path) -> tuple:
    return tuple(np.fromfile(folder / n, np.uint8) for n in ("program.bin", "opcodes.bin"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", type=pathlib.Path, default=ROOT / "work" / "dumps" / "batcir")
    ap.add_argument("--sets", default="work/dumps/batcira,work/dumps/batcirj", help="los juegos de las otras regiones; vacío, ninguno")
    ap.add_argument("--image", type=pathlib.Path, default=ROOT / "work" / "saturn" / "image")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "saturn" / "regions" / "REGION.BIN")
    a = ap.parse_args(argv)
    folders = [a.base] + [ROOT / s for s in a.sets.split(",") if s]
    if not 1 <= len(folders) <= MOST:
        sys.exit(f"entre la base y las demás, {MOST} regiones como mucho")
    sets = [views(f) for f in folders]
    n = len(sets[0][0])
    if any(len(v) != n for s in sets for v in s):
        sys.exit("los programas no miden lo mismo: ¿son del mismo juego?")
    seen = np.load(a.image / "vistas.npz")
    as_data, as_code = (np.unpackbits(seen[k])[:n].astype(bool) for k in ("datos", "codigo"))
    two = [int(x, 16) for x in json.loads((a.image / "image.json").read_text(encoding="utf-8"))["paginas_con_dos_vistas"]]
    differ = [np.any([s[v] != sets[0][v] for s in sets], axis=0) for v in (0, 1)]
    data, code = as_data & differ[0], as_code & differ[1]
    data[REGION_AT] = False                         # ese lo pone siempre m_region
    if any(code[p << 16:(p + 1) << 16].any() for p in two):
        sys.exit("en una página con las dos vistas cambia algo que se lee relativo a PC: no se puede cambiar en la consola")
    if (data & code).any():
        sys.exit("un byte que cambia se lee por las dos vistas")
    where = data | code
    regions = [int(s[0][REGION_AT]) for s in sets]
    if len(set(regions)) != len(regions):
        sys.exit(f"dos juegos son de la misma región: {regions}")
    # Tramos. Dos que casi se tocan van en uno: los bytes de en medio, que no cambian, son los de la imagen.
    image = np.fromfile(a.image / "program.bin", np.uint8)
    edges = np.flatnonzero(np.diff(np.concatenate([[False], where, [False]]).astype(np.int8)))
    runs = []
    for x, y in zip(edges[::2].tolist(), edges[1::2].tolist()):
        if runs and x - (runs[-1][0] + runs[-1][1]) <= GAP:
            runs[-1][1] = y - runs[-1][0]
        else:
            runs.append([x, y - x])
    whole = np.zeros(n, bool)
    for x, count in runs:
        whole[x:x + count] = True
    blob = b"BCRG0001" + struct.pack(">I", len(sets)) + bytes(regions).ljust(4, b"\0") + struct.pack(">I", len(runs))
    blob += b"".join(struct.pack(">II", *r) for r in runs)
    for program, opcodes in sets:
        blob += np.where(data, program, np.where(code, opcodes, image))[whole].tobytes()
    if len(blob) > SECTOR:
        sys.exit(f"REGION.BIN no cabe en un sector: {len(blob)} bytes")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_bytes(blob.ljust(SECTOR, b"\0"))
    info = dict(regiones=dict(zip(map(str, regions), (f.name for f in folders))), tramos=[f"{x:x}+{y:x}" for x, y in runs],
                bytes_que_cambian=int(where.sum()), leidos_como_dato=int(data.sum()), leidos_relativos_a_pc=int(code.sum()), bytes=len(blob))
    a.out.with_suffix(".json").write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
