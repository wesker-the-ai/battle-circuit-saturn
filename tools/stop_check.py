#!/usr/bin/env python3
"""El aviso de que el juego se ha parado, visto en un emulador (fase 6).

uso: stop_check.py --notices work/saturn/DISCO/cd/NOCART.BIN PASADA:CLASE:IDIOMA ...

PASADA es la carpeta de una pasada de tools/saturn_run.py con un disco de prueba (-DBC_STOP_TEST=CLASE: 0 no se puede leer el
disco, 1 los archivos no valen, 2 lo cargado no es lo que tenía que ser, 3 el juego se ha parado) e IDIOMA el de la consola
(--console-language: 0 inglés, 3 español, 5 japonés; cualquier otro sale en inglés).

Mira la última captura de la pasada (y_N.ppm): las 128 primeras líneas tienen que ser, punto por punto, las de la pantalla
que le toca de NOCART.BIN (tools/cart_screens.py: las doce que van detrás de las seis del cartucho), y debajo tiene que haber
algo escrito (los números de la consola). Dice PASA solo si todas coinciden.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

PICTURE, W, TOP, LINES = 43008, 352, 8, 128


def expected(blob: bytes, index: int) -> list:
    """Las 128 líneas de esa pantalla, como colores de cinco bits por componente."""
    data = blob[index * PICTURE:(index + 1) * PICTURE]
    if len(data) < PICTURE:
        sys.exit(f"NOCART.BIN no lleva la pantalla {index}")
    colours = []
    for i in range(16):
        word = int.from_bytes(data[2 * i:2 * i + 2], "big")
        colours.append((word & 31, word >> 5 & 31, word >> 10 & 31))
    out = []
    for y in range(TOP, TOP + LINES):
        row = data[32 + y * (W // 2):32 + (y + 1) * (W // 2)]
        for b in row:
            out.append(colours[b >> 4])
            out.append(colours[b & 15])
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--notices", required=True, type=pathlib.Path)
    ap.add_argument("runs", nargs="+")
    a = ap.parse_args(argv)
    from PIL import Image
    blob = a.notices.read_bytes()
    bad = 0
    for one in a.runs:
        folder, kind, language = one.rsplit(":", 2)
        index = 6 + 3 * int(kind) + {5: 1, 3: 2}.get(int(language), 0)
        shots = sorted(pathlib.Path(folder).glob("y_*.ppm"))
        if not shots:
            print(f"FALLA {one}: no hay captura")
            bad += 1
            continue
        shot = Image.open(shots[-1]).convert("RGB")
        if shot.size != (W, 224):
            print(f"FALLA {one}: la captura es de {shot.size}")
            bad += 1
            continue
        dots = [(r >> 3, g >> 3, b >> 3) for r, g, b in shot.getdata()]
        want = expected(blob, index)
        differ = sum(x != y for x, y in zip(dots[:W * LINES], want))
        written = sum(d != (0, 0, 0) for d in dots[W * LINES:])
        lit = sum(d != (0, 0, 0) for d in want)
        ok = differ == 0 and written > 500 and lit > 500
        bad += not ok
        print(f"{'pasa ' if ok else 'FALLA'} {one}: pantalla {index}, {differ} puntos distintos de {W * LINES} ({lit} con letra), "
              f"{written} puntos escritos debajo")
    print("PASA" if not bad else f"FALLAN {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
