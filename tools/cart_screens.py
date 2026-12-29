#!/usr/bin/env python3
"""Las pantallas que avisan de que falta el cartucho de RAM de 4 MB, o de que no está bien puesto (fase 4).

uso: cart_screens.py [--font LETRA.otf] [--size 15] [--out work/saturn/avisos]

Son las de The Punisher (su tools/nocart_screen.py, con los textos que quedaron en su disco), que a su vez siguen las de
los juegos de Capcom para Saturn: el título en amarillo, el nombre del cartucho en azul claro y lo demás en blanco. Seis
imágenes: inglés, japonés y español, y de cada una, "no está insertado" y "no está bien insertado". Cuál toca lo decide la
consola por su idioma (saturn/bc_cart.h).

Detrás van, con el mismo aspecto, las doce del aviso de que el juego se ha parado (panel_report, en saturn/bc_main.c): cuatro
clases (no se puede leer el disco, los archivos del disco no valen, lo cargado no es lo que tenía que ser, el juego se ha
parado) por tres idiomas (inglés, japonés, español). Solo usan las 120 primeras líneas que se ven: debajo la consola escribe
sus números.

Escribe en --out:
  NOCART.BIN     las dieciocho seguidas, en ese orden, de 43.008 bytes cada una (21 sectores): 32 bytes de colores (16, de 16
                 bits, el bit alto a 1) y 352x240 puntos de cuatro bits; lo que sobra, a cero. La consola enseña las 224
                 líneas del centro
  aviso-*.png    cómo se ven, al doble
tools/build_saturn.py mete NOCART.BIN en los discos con imagen.

La letra es Noto Sans CJK JP Regular (licencia SIL Open Font License 1.1). No se descarga: se da con --font o se deja en
work/saturn/avisos/. La que se ha usado es una copia de la del proyecto The Punisher.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
W, H = 352, 240
SEEN = (8, 232)                                 # las líneas que enseña la consola
PICTURE = 43008                                 # CART_PICTURE en saturn/bc_cart.h
LINE, SPACE = 17, 1                             # de una línea a la siguiente, y entre letra y letra
COLOURS = {"y": (255, 255, 0), "c": (0, 255, 255), "w": (255, 255, 255)}
CART = {"en": "EXTENDED RAM CARTRIDGE ４ＭＢ", "ja": "拡張ラムカートリッジ４ＭＢ", "es": "CARTUCHO DE RAM AMPLIADA ４ＭＢ"}


def texts(language: str, wrong: bool) -> tuple:
    """El título, lo que se separan sus letras, el margen (None: centrado) y las cinco líneas, por trozos de color."""
    cart = ("c", CART[language])
    if language == "ja":
        return "警告", 24, 70, [[cart, ("w", "が")], [("w", "正しく差し込まれていません。" if wrong else "差し込まれていません。")],
                              [("w", "電源を切り、")], [cart, ("w", "を")], [("w", "差し直してください。")]]
    if language == "en":
        return "WARNING", 4, 44, [[cart], [("w", "is not inserted correctly." if wrong else "is not inserted.")],
                                  [("w", "Turn the power off, reinsert the" if wrong else "Turn the power off, insert the")], [cart],
                                  [("w", "and turn the power on again.")]]
    return "ADVERTENCIA", 4, None, [[("w", "El "), cart], [("w", "no está bien insertado." if wrong else "no está insertado.")],
                                    [("w", "Apaga la consola, reinserta el" if wrong else "Apaga la consola, inserta el")], [cart],
                                    [("w", "y vuelve a encenderla.")]]


STOPS = ("lectura", "archivos", "datos", "parado")       # las clases del aviso de parada, en el orden de saturn/bc_main.c
STOP_END = 8 + 120                                      # hasta dónde pueden llegar: debajo van los números de la consola


def stop_texts(language: str, kind: str) -> tuple:
    """Lo mismo que texts, para el aviso de que el juego se ha parado: título, separación, margen (centrado) y cuatro líneas."""
    cart = ("c", CART[language])
    if language == "ja":
        first = {"lectura": "ディスクを読み込めません。", "archivos": "ディスクのファイルが正しくありません。",
                 "datos": "読み込んだデータが正しくありません。", "parado": "ゲームが停止しました。"}[kind]
        rest = {"lectura": ["電源を切り、ディスクを確認して", "もう一度電源を入れてください。"],
                "archivos": ["電源を切り、ディスクを確認して", "もう一度電源を入れてください。"],
                "datos": ["電源を切り、ディスクと", [cart, ("w", "を")], "確認してください。"],
                "parado": ["電源を入れ直してください。"]}[kind]
        title, apart = "エラー", 24
    elif language == "en":
        first = {"lectura": "The disc cannot be read.", "archivos": "The files on the disc are not valid.",
                 "datos": "The loaded data is not correct.", "parado": "The game has stopped."}[kind]
        rest = {"lectura": ["Turn the power off, check the disc", "and turn the power on again."],
                "archivos": ["Turn the power off, check the disc", "and turn the power on again."],
                "datos": ["Turn the power off, check the disc and the", [cart], "and turn the power on again."],
                "parado": ["Turn the power off and on again."]}[kind]
        title, apart = "ERROR", 4
    else:
        first = {"lectura": "No se puede leer el disco.", "archivos": "Los archivos del disco no son válidos.",
                 "datos": "Los datos cargados no son correctos.", "parado": "El juego se ha parado."}[kind]
        rest = {"lectura": ["Apaga la consola, comprueba el disco", "y vuelve a encenderla."],
                "archivos": ["Apaga la consola, comprueba el disco", "y vuelve a encenderla."],
                "datos": ["Apaga la consola, comprueba el disco y el", [cart], "y vuelve a encenderla."],
                "parado": ["Apaga la consola y vuelve a encenderla."]}[kind]
        title, apart = "ERROR", 4
    return title, apart, None, [[("w", first)]] + [x if isinstance(x, list) else [("w", x)] for x in rest]


def picture(font, language: str, wrong, stop: str | None = None):
    """Los puntos (índices de color), los 16 colores y la imagen para verla. Con stop, el aviso de parada de esa clase."""
    from PIL import Image, ImageDraw
    title, apart, left, lines = stop_texts(language, stop) if stop else texts(language, wrong)
    widest = max(sum(font.getlength(ch) + SPACE for _, text in parts for ch in text) for parts in lines)
    if left is None:
        left = min(44, int((W - widest) / 2))
    if left < 8 or left + widest > W - 8:
        sys.exit(f"{language}: el texto no cabe en la pantalla con esa letra")
    masks = {k: Image.new("L", (W, H), 0) for k in COLOURS}
    x = (W - sum(font.getlength(ch) + apart for ch in title) + apart) / 2
    for ch in title:
        ImageDraw.Draw(masks["y"]).text((x, 28), ch, font=font, fill=255)
        x += font.getlength(ch) + apart
    rows = (50, 53 + LINE, 53 + 2 * LINE, 53 + 3 * LINE) if stop else (64, 64 + LINE, 76 + 2 * LINE, 76 + 3 * LINE, 76 + 4 * LINE)
    for y, parts in zip(rows, lines):
        x = left
        for k, text in parts:
            for ch in text:
                ImageDraw.Draw(masks[k]).text((x, y), ch, font=font, fill=255)
                x += font.getlength(ch) + SPACE
    # El 0, negro; y de cada color, cinco pasos, para el borde de las letras.
    colours = [(0, 0, 0)] + [tuple(round(c * step / 5) for c in COLOURS[k]) for k in COLOURS for step in range(1, 6)]
    levels = [masks[k].tobytes() for k in COLOURS]
    dots = bytearray(W * H)
    for i in range(W * H):
        value, which = max((level[i], -n) for n, level in enumerate(levels))
        step = round(value * 5 / 255)
        dots[i] = 1 - which * 5 + step - 1 if step else 0
    shown = Image.new("RGB", (W, H))
    shown.putdata([colours[d] for d in dots])
    return dots, colours, shown


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "saturn" / "avisos")
    ap.add_argument("--font", type=pathlib.Path, default=ROOT / "work" / "saturn" / "avisos" / "NotoSansCJKjp-Regular.otf")
    ap.add_argument("--size", type=int, default=15)
    a = ap.parse_args(argv)
    try:
        from PIL import Image, ImageFont
    except ImportError:
        sys.exit("hace falta Pillow en el entorno de Python del proyecto")
    if not a.font.exists():
        sys.exit(f"no encuentro la letra: {a.font} (--font)")
    font = ImageFont.truetype(str(a.font), a.size)
    a.out.mkdir(parents=True, exist_ok=True)
    blob = b""
    for language in ("en", "ja", "es"):
        for wrong in (False, True):
            dots, colours, shown = picture(font, language, wrong)
            if any(dots[:W * SEEN[0]]) or any(dots[W * SEEN[1]:]):
                sys.exit(f"{language}: el texto cae fuera de las líneas que se ven")
            data = b"".join((0x8000 | (b >> 3) << 10 | (g >> 3) << 5 | r >> 3).to_bytes(2, "big") for r, g, b in colours)
            data += bytes(dots[i] << 4 | dots[i + 1] for i in range(0, W * H, 2))
            blob += data.ljust(PICTURE, b"\0")
            shown.crop((0, SEEN[0], W, SEEN[1])).resize((2 * W, 2 * (SEEN[1] - SEEN[0])), Image.NEAREST).save(
                a.out / f"aviso-{language}-{'mal-puesto' if wrong else 'falta'}.png")
    for kind in STOPS:
        for language in ("en", "ja", "es"):
            dots, colours, shown = picture(font, language, False, kind)
            # Debajo la consola escribe con sus tintas (1 blanco, 2 amarillo, 3 gris: bc_panel.h): esos colores, en esos sitios.
            for ink, was in ((1, 15), (2, 5), (3, 13)):
                colours[ink], colours[was] = colours[was], colours[ink]
                dots = dots.translate(bytes(was if d == ink else ink if d == was else d for d in range(256)))
            if any(dots[:W * SEEN[0]]) or any(dots[W * STOP_END:]):
                sys.exit(f"{language}, {kind}: el texto cae fuera de las líneas que le tocan")
            data = b"".join((0x8000 | (b >> 3) << 10 | (g >> 3) << 5 | r >> 3).to_bytes(2, "big") for r, g, b in colours)
            data += bytes(dots[i] << 4 | dots[i + 1] for i in range(0, W * H, 2))
            blob += data.ljust(PICTURE, b"\0")
            shown.crop((0, SEEN[0], W, SEEN[1])).resize((2 * W, 2 * (SEEN[1] - SEEN[0])), Image.NEAREST).save(
                a.out / f"parada-{language}-{kind}.png")
    (a.out / "NOCART.BIN").write_bytes(blob)
    print(json.dumps(dict(pantallas=len(blob) // PICTURE, bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest(), letra=a.font.name, tamano=a.size),
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
