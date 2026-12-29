#!/usr/bin/env python3
"""Tamaño del código de un juego CPS-2 sin su clave: compara los ROM de programa de varias regiones.

uso: region_code_estimate.py --mame MAME.EXE --rompath DIR[;DIR...] BASE REGION [REGION ...]

Cada región se cifra con su propia clave y solo se cifra lo que se ejecuta. Por eso, entre dos regiones, las palabras
de código cambian y las tablas no. Las palabras que cambian frente a todas las regiones son el código (más lo poco que
de verdad cambie de una región a otra). No hace falta arrancar el juego ni tener las claves.

Los ROM se buscan por CRC-32 dentro de cualquier zip de las carpetas (sirven sets partidos, fusionados y antiguos).
Solo imprime direcciones y recuentos: ningún byte del juego.
"""
from __future__ import annotations

import argparse
import pathlib
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile

import numpy as np


def program_roms(mame: str, name: str) -> list[tuple[int, int, int]]:
    """(offset, size, crc) de cada ROM de la región maincpu del set, según MAME."""
    xml = subprocess.run([mame, "-listxml", name], capture_output=True, check=True).stdout
    for m in ET.fromstring(xml).iter("machine"):
        if m.get("name") == name:
            return [(int(r.get("offset"), 16), int(r.get("size")), int(r.get("crc"), 16))
                    for r in m.iter("rom") if r.get("region") == "maincpu" and r.get("crc")]
    sys.exit(f"MAME no conoce el set {name}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mame", required=True)
    ap.add_argument("--rompath", required=True)
    ap.add_argument("--only", help="mirar solo los zip cuyo nombre empieza así (por defecto, el nombre de BASE)")
    ap.add_argument("sets", nargs="+")
    a = ap.parse_args(argv)
    if len(a.sets) < 2:
        sys.exit("hacen falta la base y al menos una región")
    dirs = [pathlib.Path(p) for p in a.rompath.split(";") if p]
    prefix = a.only or a.sets[0]

    layouts = {s: program_roms(a.mame, s) for s in a.sets}
    want = {crc for lay in layouts.values() for _, _, crc in lay}
    found: dict[int, bytes] = {}
    for d in dirs:
        for z in sorted(d.glob(prefix + "*.zip")):
            with zipfile.ZipFile(z) as zf:
                for info in zf.infolist():
                    if info.CRC in want and info.CRC not in found:
                        found[info.CRC] = zf.read(info)
    images: dict[str, np.ndarray] = {}
    for s, lay in layouts.items():
        missing = [f"{crc:08x}" for _, _, crc in lay if crc not in found]
        if missing:
            print(f"{s}: faltan {len(missing)} ROM de programa (CRC {', '.join(missing)}): se deja fuera")
            continue
        size = max(o + n for o, n, _ in lay)
        img = bytearray(size)
        for o, n, crc in lay:
            img[o:o + n] = found[crc][:n]
        images[s] = np.frombuffer(bytes(img), dtype=">u2")
    base = a.sets[0]
    if base not in images or len(images) < 2:
        sys.exit("no hay bastantes sets completos para comparar")
    b = images[base]
    print(f"{base}: programa de {b.size * 2 / 1024:.0f} KB")
    every = np.ones(b.size, dtype=bool)
    some = np.zeros(b.size, dtype=bool)
    for s, img in images.items():
        if s == base:
            continue
        if img.size != b.size:
            print(f"{s}: mide distinto, se deja fuera")
            continue
        d = img != b
        idx = np.flatnonzero(d)
        span = f"{idx[0] * 2:06x}-{(idx[-1] + 1) * 2:06x}" if idx.size else "ninguna"
        print(f"  frente a {s}: {int(d.sum()) * 2 / 1024:8.1f} KB distintos, entre {span}")
        every &= d
        some |= d
    print(f"  distintos frente a todas (código):            {int(every.sum()) * 2 / 1024:8.1f} KB")
    print(f"  distintos solo frente a algunas (regionales): {int((some & ~every).sum()) * 2} bytes")
    idx = np.flatnonzero(every)
    if idx.size:
        end = (int(idx[-1]) + 1) * 2
        print(f"  el código acaba en {end:06x}; tablas hasta el final del programa: {(b.size * 2 - int(every.sum()) * 2) / 1024:.1f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
