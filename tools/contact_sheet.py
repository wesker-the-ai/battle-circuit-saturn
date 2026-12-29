#!/usr/bin/env python3
"""Hoja de contactos: junta imágenes en una cuadrícula con una etiqueta bajo cada una, para verlas de un vistazo.

uso: contact_sheet.py SALIDA.png --cols N [--scale S] [--title TEXTO] [--note TEXTO] ETIQUETA=IMAGEN [ETIQUETA=IMAGEN ...]
     contact_sheet.py SALIDA.png --cols N ... --list ARCHIVO      (una ETIQUETA=IMAGEN por línea, en UTF-8)
La etiqueta se parte en las líneas que haga falta. Las imágenes son material del juego: fuera de git.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

from PIL import Image, ImageDraw, ImageFont

FONTS = pathlib.Path("C:/Windows/Fonts")


def letters(size: int, bold: bool = False):
    """una letra con acentos; la de PIL, si no está la de Windows"""
    try:
        return ImageFont.truetype(str(FONTS / ("segoeuib.ttf" if bold else "segoeui.ttf")), size)
    except OSError:
        return ImageFont.load_default(size)


def wrap(text: str, font, width: int) -> list:
    out = []
    for word in text.split():
        if out and font.getlength(out[-1] + " " + word) <= width:
            out[-1] += " " + word
        else:
            out.append(word)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--cols", type=int, default=4)
    ap.add_argument("--scale", type=float, default=1.0)
    ap.add_argument("--title", default="")
    ap.add_argument("--note", default="")
    ap.add_argument("--list", type=pathlib.Path)
    ap.add_argument("items", nargs="*")
    a = ap.parse_args(argv)
    items = a.items + ([x for x in a.list.read_text(encoding="utf-8").splitlines() if "=" in x] if a.list else [])
    if not items:
        sys.exit("ninguna imagen")
    cells = []
    for item in items:
        label, _, path = item.rpartition("=")
        im = Image.open(path).convert("RGB")
        if a.scale != 1.0:
            im = im.resize((round(im.width * a.scale), round(im.height * a.scale)), Image.NEAREST)
        cells.append((label, im))
    w = max(im.width for _, im in cells)
    h = max(im.height for _, im in cells)
    small, big = letters(15), letters(26, bold=True)
    pad, line = 10, 20
    wide = a.cols * (w + pad) + pad
    texts = [wrap(label, small, w) for label, _ in cells]
    rows = [range(i, min(i + a.cols, len(cells))) for i in range(0, len(cells), a.cols)]
    bars = [max(len(texts[i]) for i in row) * line + 8 for row in rows]
    note = wrap(a.note, small, wide - 2 * pad) if a.note else []
    top = (44 if a.title else 0) + len(note) * line + pad
    sheet = Image.new("RGB", (wide, top + sum(h + bar + pad for bar in bars)), (28, 30, 36))
    draw = ImageDraw.Draw(sheet)
    if a.title:
        draw.text((pad, 6), a.title, font=big, fill=(255, 255, 255))
    for k, text in enumerate(note):
        draw.text((pad, (44 if a.title else 6) + k * line), text, font=small, fill=(176, 182, 194))
    y = top
    for row, bar in zip(rows, bars):
        for i in row:
            x = pad + (i - row[0]) * (w + pad)
            sheet.paste(cells[i][1], (x, y))
            for k, text in enumerate(texts[i]):
                draw.text((x + 1, y + h + 3 + k * line), text, font=small, fill=(232, 234, 240))
        y += h + bar + pad
    sheet.save(a.out)
    print(f"{a.out}: {len(cells)} imágenes, {sheet.width}x{sheet.height}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
