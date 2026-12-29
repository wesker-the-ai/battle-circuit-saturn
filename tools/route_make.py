#!/usr/bin/env python3
"""Escribe un archivo de ruta del kit (entradas por imagen) a partir de una secuencia corta de pasos.

uso: route_make.py --config C --out RUTA [--tap N] [--gap N] PASO [PASO ...]

PASO:
  wN         esperar N imágenes
  +Campo     pulsar y mantener          -Campo     soltar
  Campo      pulsación: --tap imágenes pulsado y --gap suelto (por defecto 6 y 10)
  Campo*K    K pulsaciones seguidas
  !          marca: apunta la imagen en la que va la secuencia (para pedir ahí una imagen de MAME)
Campo es el nombre del campo de MAME de inputs.route_bits, con _ en vez de espacios: P1_Down, Service_Mode.
La ruta termina (línea "last") en la última imagen de la secuencia. Imprime esa imagen y, tras un espacio, las marcas.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cps2saturn" / "tools"))
import cfg  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--tap", type=int, default=6)
    ap.add_argument("--gap", type=int, default=10)
    ap.add_argument("steps", nargs="+")
    a = ap.parse_args(argv)
    bits = {name.replace(" ", "_"): i for i, (_, name) in enumerate(cfg.get(cfg.load(a.config), "inputs.route_bits"))}

    def bit(name: str) -> int:
        if name not in bits:
            sys.exit(f"campo desconocido: {name}")
        return 1 << bits[name]

    frame, word, lines = 1, 0, []

    def emit() -> None:
        if lines and lines[-1][0] == frame:
            lines[-1] = (frame, word)
        else:
            lines.append((frame, word))

    marks = []
    for step in a.steps:
        if step == "!":
            marks.append(frame)
        elif step[0] == "w" and step[1:].isdigit():
            frame += int(step[1:])
        elif step[0] == "+":
            word |= bit(step[1:])
            emit()
        elif step[0] == "-":
            word &= ~bit(step[1:])
            emit()
        else:
            name, _, count = step.partition("*")
            for _ in range(int(count or 1)):
                word |= bit(name)
                emit()
                frame += a.tap
                word &= ~bit(name)
                emit()
                frame += a.gap
    a.out.write_text("".join(f"{f} {w}\n" for f, w in lines) + f"last {frame}\n", encoding="ascii")
    print(frame, ",".join(str(m) for m in marks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
