#!/usr/bin/env python3
"""El letrero de la presentación que no cabe, partido entre dos fondos (runtime/bc_screen.h, BCS_SQUASH y BCS_SPLIT_*).

uso: split_check.py IMAGEN_DEL_PC IMAGEN_DEL_EMULADOR [...]

IMAGEN_DEL_PC: la de tools/menu_check.py para el recorrido letrero-encogido (work/menu-check/letrero-encogido/
final-saturn.ppm): la pantalla de Saturn sin partir, con el letrero cortado por los dos lados.
IMAGEN_DEL_EMULADOR: la última de esa misma pasada en la consola emulada (run-letrero-encogido/y_*.ppm, o la de Beetle).

Hace con la imagen del PC lo que tiene que hacer la consola: dentro de la ventana (de BCS_SPLIT_X al borde derecho, hasta
la línea BCS_SPLIT_Y), el plano BCS_SPLIT_RIGHT puntos más a la izquierda; fuera, BCS_SPLIT_LEFT más a la derecha. Y la
compara punto por punto con la del emulador, a cinco bits por color. Además mide que el letrero ya no toca ningún borde
con algo cortado: la primera y la última columna con letra, y el hueco que queda entre los dos trozos.

No dice nada de una consola de verdad: solo que los dos emuladores pintan lo que se ha querido pintar.
"""
import pathlib
import re
import sys

import numpy as np
from PIL import Image

ROOT = pathlib.Path(__file__).resolve().parent.parent


def constant(name: str) -> int:
    text = (ROOT / "runtime" / "bc_screen.h").read_text(encoding="utf-8")
    return int(re.search(rf"#define {name} (\d+)u", text).group(1))


def main() -> int:
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    left, right, at, until = (constant(f"BCS_SPLIT_{n}") for n in ("LEFT", "RIGHT", "X", "Y"))
    pc = np.array(Image.open(sys.argv[1]).convert("RGB")).astype(np.int32)
    height, width = pc.shape[:2]
    ground = pc[0, 0]
    want = np.empty_like(pc)
    want[:] = ground
    want[:, left:] = pc[:, :width - left]                       # todo, a la derecha
    want[:until + 1, at:width - right] = pc[:until + 1, at + right:]     # y en la ventana, lo de la derecha a la izquierda
    # lo que la ventana enseña en sus últimas columnas es plano que el PC no ha pintado (está fuera de su pantalla): no se compara
    known = np.ones((height, width), dtype=bool)
    known[:until + 1, width - right:] = False
    known[:, :left] = False                                     # y las primeras: las columnas de la placa que antes se cortaban
    bad = 0
    for name in sys.argv[2:]:
        got = np.array(Image.open(name).convert("RGB")).astype(np.int32)[:height, :width]
        differ = ((got >> 3) != (want >> 3)).any(axis=2) & known
        lit = (np.abs(got - got[0, 0]).sum(axis=2) > 60)
        rows = lit[:until + 1].any(axis=0)
        columns = np.flatnonzero(rows)
        middle = [x for x in range(at - 12, at + 12) if not rows[x]]
        ok = not differ.any() and columns.size and columns.min() >= 0 and len(middle) >= 19 - left - right - 2
        bad += not ok
        print(f"{'pasa ' if ok else 'FALLA'} {name}: {int(differ.sum())} puntos distintos de {int(known.sum())}; "
              f"la primera línea va de la columna {int(columns.min()) if columns.size else -1} a la {int(columns.max()) if columns.size else -1}; "
              f"hueco entre los trozos, {len(middle)} puntos")
    print("PASA" if not bad else "FALLA")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
