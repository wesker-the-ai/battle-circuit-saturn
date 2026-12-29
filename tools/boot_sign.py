#!/usr/bin/env python3
"""El rótulo NOW LOADING del arranque de la versión de Saturn, con la letra alta del juego (fase 6).

uso: boot_sign.py --out work/saturn/rotulo/bc_boot_sign.h [--gfx work/dumps/batcir/gfx.bin] [--text "NOW LOADING"]
                  [--preview IMAGEN.png]

Al encender, antes de leer nada del disco, la consola enseña una pantalla de puntos escrita a mano en los chips
(saturn/bc_panel.h) con NOW LOADING y la barra de la carga. Las letras de esa pantalla eran las suyas, de 5x7. Aquí se
componen con las del juego, como hizo The Punisher (su tools/loading_screen.py): las dos casillas de cada letra de la letra
alta del fondo 1 (el código de la de arriba sale del ASCII, como en runtime/bc_screen.h, bcs_sign; la de abajo está 0x10
más allá), leídas de los gráficos del propio usuario y puestas una al lado de otra, con los colores de las letras del menú
(runtime/bc_screen.h, bcs_grid_colours). Sale una cabecera de C con la tira de puntos, de cuatro en cuatro (una palabra de
16 bits, como los escribe el panel), y sus colores. El rótulo queda en el mismo sitio y con el mismo dibujo que el que la
consola pone después en las cargas de escena, así que al pasar de una pantalla a otra no se mueve.

La cabecera lleva gráficos del juego: no se publica ni va en saturn/. tools/build_saturn.py la hace en la carpeta de cada
disco, dentro de work/, y compila saturn/bc_main.c con BC_BOOT_SIGN; sin ella, la pantalla de arranque usa su letra.
"""
from __future__ import annotations

import argparse
import pathlib
import re
import sys

import numpy as np

import gfx_packs

ROOT = pathlib.Path(__file__).resolve().parent.parent
TEXT = "NOW LOADING"
FIRST_INK = 4                                       # los colores 0 a 3 del panel son suyos (saturn/bc_panel.h)


def colours() -> dict:
    """pluma de la letra -> color de Saturn, de runtime/bc_screen.h (bcs_grid_colours): los de las letras sin elegir."""
    text = (ROOT / "runtime" / "bc_screen.h").read_text(encoding="utf-8")
    pens = re.search(r"static const u8 pen\[\d+\]=\{([^}]*)\}", text)
    values = re.search(r"static const u16 colour\[2\]\[\d+\]=\{\{([^}]*)\}", text)
    if not pens or not values:
        sys.exit("no encuentro los colores de las letras del menú en runtime/bc_screen.h (bcs_grid_colours)")
    # Los cinco primeros son los de la letra alta, la de este letrero; los demás, los de la pequeña (v0.4.7).
    return dict(list(zip((int(x, 0) for x in pens.group(1).split(",")), (int(x, 0) for x in values.group(1).split(","))))[:5])


def strip(gfx: np.ndarray, text: str = TEXT) -> np.ndarray:
    """El texto en puntos de Saturn (0, transparente): 16 líneas por 8 puntos por letra."""
    out = np.zeros((16, 8 * len(text)), np.uint8)
    for i, letter in enumerate(text):
        c = ord(letter) - 0x20
        if not 0 < c < 0x60:
            if c:
                sys.exit(f"no hay letra alta para {letter!r}")
            continue
        code = 0x80 + ((c >> 4) << 5) + (c & 15)
        for half in (0, 1):
            if gfx_packs.cell1(gfx, 2 * (code + 0x10 * half)) != gfx_packs.cell1(gfx, 2 * (code + 0x10 * half) + 1):
                sys.exit(f"la casilla {code + 0x10 * half:x} de la letra tiene dos dibujos")
            out[8 * half:8 * half + 8, 8 * i:8 * i + 8] = gfx_packs.points1(gfx, code + 0x10 * half)
    return out


def header(gfx: np.ndarray, text: str = TEXT) -> str:
    """La cabecera de C: la tira en palabras de cuatro puntos, con los colores cambiados de sitio, y esos colores."""
    points, inks = strip(gfx, text), colours()
    used = sorted(set(points.flatten().tolist()) - {0})
    if set(used) - set(inks):
        sys.exit(f"la letra usa plumas que el menú no colorea: {sorted(set(used) - set(inks))}")
    if points.shape[1] % 4:
        sys.exit("la tira no cabe en palabras enteras de cuatro puntos")
    place = {pen: FIRST_INK + n for n, pen in enumerate(sorted(inks))}
    if max(place.values()) > 15:
        sys.exit("demasiados colores para el panel")
    moved = np.zeros_like(points)
    for pen, ink in place.items():
        moved[points == pen] = ink
    words = (moved[:, 0::4].astype(np.uint16) << 12) | (moved[:, 1::4].astype(np.uint16) << 8) | (moved[:, 2::4].astype(np.uint16) << 4) | moved[:, 3::4]
    lines = ["/* Hecho por tools/boot_sign.py con los gráficos del juego del usuario: no se publica ni se copia fuera de work/. */",
             f"#define BC_BOOT_SIGN_LINES {words.shape[0]}u", f"#define BC_BOOT_SIGN_WORDS {words.shape[1]}u",
             "static const u16 bc_boot_sign[BC_BOOT_SIGN_LINES][BC_BOOT_SIGN_WORDS]={"]
    lines += ["    {" + ",".join(f"0x{int(w):04x}" for w in row) + "}," for row in words]
    lines += ["};", "/* color del panel y su valor: los de las letras del menú (runtime/bc_screen.h, bcs_grid_colours) */",
              "static const u16 bc_boot_sign_colours[][2]={" + ",".join(f"{{{place[pen]},0x{inks[pen]:04x}}}" for pen in sorted(inks)) + "};", ""]
    return "\n".join(lines)


def preview(gfx: np.ndarray, text: str, path: pathlib.Path) -> None:
    """La pantalla de arranque como se verá, para mirarla (no se publica: lleva las letras del juego)."""
    from PIL import Image
    points, inks = strip(gfx, text), colours()
    im = Image.new("RGB", (352, 224), (0, 0, 0))
    rgb = lambda v: tuple(((v >> s) & 31) * 255 // 31 for s in (0, 5, 10))
    x0, y0 = (352 - points.shape[1]) // 2, 104
    for y in range(points.shape[0]):
        for x in range(points.shape[1]):
            if points[y, x]:
                im.putpixel((x0 + x, y0 + y), rgb(inks[int(points[y, x])]))
    im.save(path)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--gfx", type=pathlib.Path, default=ROOT / "work" / "dumps" / "batcir" / "gfx.bin")
    ap.add_argument("--text", default=TEXT)
    ap.add_argument("--preview", type=pathlib.Path)
    a = ap.parse_args(argv)
    out = a.out.resolve()
    if (ROOT / "work").resolve() not in out.parents:
        sys.exit("la cabecera lleva gráficos del juego: tiene que quedar dentro de work/")
    gfx = np.fromfile(a.gfx, dtype=np.uint8)
    text = header(gfx, a.text)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8", newline="\n")
    if a.preview:
        preview(gfx, a.text, a.preview)
    print(f"{out}: {len(a.text)} letras, {len(text)} caracteres")
    return 0


if __name__ == "__main__":
    sys.exit(main())
