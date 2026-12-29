#!/usr/bin/env python3
"""La hoja de las pantallas de carga (fase 6): cómo sale cada NOW LOADING y cada PLEASE WAIT, una al lado de otra.

uso: load_sheet.py SALIDA.png --list ARCHIVO --now CAPTURA --wait CAPTURA [--cols 3] [--title TEXTO] [--note TEXTO]

ARCHIVO, en UTF-8, una pantalla por línea:  LETRERO | TÍTULO | TEXTO | CAPTURA
  LETRERO: now (NOW LOADING, en el centro), wait (PLEASE WAIT, abajo a la derecha), bar (la pantalla de arranque, con la
           barra) o nada. Una línea que empieza por "# " abre un apartado con ese texto.
--now, --wait: una captura de cada letrero sobre negro, de donde se coge el letrero tal cual sale.

Lo que interesa de cada pantalla es el letrero y sobre qué fondo sale. Si detrás no hay nada (negro, o un color liso),
la captura va tal cual. Si detrás hay una imagen del juego, quieta, aquí no va la imagen: va una mancha con sus tonos (la
imagen reducida a once por siete puntos y vuelta a ampliar), que es lo que hace falta para comparar fondos. El letrero se pone encima como es. Las capturas salen de los emuladores (tools/saturn_run.py --sign-shots): fuera de git, como todo work/.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from contact_sheet import letters, wrap                                    # noqa: E402

W, H = 352, 224
BOX = dict(now=(130, 102, 222, 122), wait=(246, 190, 338, 210), bar=(48, 100, 304, 140))
PAPER, INK, SOFT, EDGE = (24, 26, 34), (236, 236, 240), (170, 174, 186), (70, 74, 90)


def picture(path: pathlib.Path) -> Image.Image:
    im = Image.open(path).convert("RGB")
    return im if im.size == (W, H) else im.resize((W, H), Image.NEAREST)


def shown(path: pathlib.Path, sign: str, crops: dict) -> tuple:
    """La captura como va en la hoja, y qué fondo tiene: 'negro', 'liso' (un solo color, sin nada del juego) o 'imagen'."""
    im = picture(path)
    a = np.asarray(im).astype(int)
    outside = np.ones((H, W), bool)
    if sign in BOX:
        x0, y0, x1, y1 = BOX[sign]
        outside[y0:y1, x0:x1] = False
    level = a.sum(axis=2)[outside]
    if (level > 24).mean() < 0.002:                                         # nada detrás: tal cual
        return im, "negro"
    ground = a[outside]
    if (ground.max(axis=0) - ground.min(axis=0)).max() == 0:                # un color liso detrás: tal cual también
        return im, "liso"
    soft = im.resize((11, 7), Image.BOX).resize((W, H), Image.BICUBIC).filter(ImageFilter.GaussianBlur(6))
    if sign in crops:                                                       # el letrero, como es, encima
        x0, y0, x1, y1 = BOX[sign]
        crop = crops[sign]
        mask = Image.fromarray(((np.asarray(crop).sum(axis=2) > 0) * 255).astype("uint8"))
        soft.paste(crop, (x0, y0), mask)
    return soft, "imagen"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=pathlib.Path)
    ap.add_argument("--list", required=True, type=pathlib.Path)
    ap.add_argument("--now", required=True, type=pathlib.Path)
    ap.add_argument("--wait", required=True, type=pathlib.Path)
    ap.add_argument("--cols", type=int, default=3)
    ap.add_argument("--title", default="")
    ap.add_argument("--note", default="")
    a = ap.parse_args(argv)
    crops = {k: picture(p).crop(BOX[k]) for k, p in (("now", a.now), ("wait", a.wait))}
    big, bold, plain = letters(22, True), letters(15, True), letters(13)
    gap, text_w = 18, W
    rows, row = [], []                                                      # filas de celdas, o un apartado
    for line in a.list.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith("# "):
            if row:
                rows.append(row)
            rows.append(line[2:])
            row = []
            continue
        sign, title, text, path = [x.strip() for x in line.split("|")]
        im, ground = shown(pathlib.Path(path), sign, crops)
        row.append((im, title, wrap(text, plain, text_w), ground))
        if len(row) == a.cols:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    width = gap + a.cols * (W + gap)
    head = (wrap(a.title, big, width - 2 * gap) if a.title else []), (wrap(a.note, plain, width - 2 * gap) if a.note else [])
    height = gap + 30 * len(head[0]) + 18 * len(head[1]) + (10 if a.title or a.note else 0)
    for r in rows:
        height += 34 if isinstance(r, str) else H + 8 + 20 + 17 * max(len(c[2]) for c in r) + gap
    sheet = Image.new("RGB", (width, height), PAPER)
    d = ImageDraw.Draw(sheet)
    y = gap
    for t in head[0]:
        d.text((gap, y), t, font=big, fill=INK)
        y += 30
    for t in head[1]:
        d.text((gap, y), t, font=plain, fill=SOFT)
        y += 18
    y += 10 if a.title or a.note else 0
    for r in rows:
        if isinstance(r, str):
            d.line((gap, y + 6, width - gap, y + 6), fill=EDGE)
            d.text((gap, y + 10), r, font=bold, fill=INK)
            y += 34
            continue
        for i, (im, title, text, ground) in enumerate(r):
            x = gap + i * (W + gap)
            sheet.paste(im, (x, y))
            d.rectangle((x - 1, y - 1, x + W, y + H), outline=EDGE)
            d.text((x, y + H + 8), title, font=bold, fill=INK)
            for k, t in enumerate(text):
                d.text((x, y + H + 28 + 17 * k), t, font=plain, fill=SOFT)
        y += H + 8 + 20 + 17 * max(len(c[2]) for c in r) + gap
    a.out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(a.out)
    print(f"{a.out}: {sheet.size[0]}x{sheet.size[1]}, {sum(len(r) for r in rows if not isinstance(r, str))} pantallas")
    return 0


if __name__ == "__main__":
    sys.exit(main())
