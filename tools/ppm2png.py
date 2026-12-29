#!/usr/bin/env python3
"""De PPM (P6) a PNG, sin bibliotecas: para mirar las imágenes del comparador de vídeo y las capturas de Ymir.

uso: ppm2png.py ENTRADA.ppm SALIDA.png [--scale N]
     ppm2png.py --side A.ppm B.ppm SALIDA.png     las dos, una al lado de la otra (misma altura)
"""
from __future__ import annotations

import struct
import sys
import zlib


def read_ppm(path):
    data = open(path, "rb").read()
    parts, at = [], 0
    while len(parts) < 4:
        while data[at:at + 1].isspace():
            at += 1
        if data[at:at + 1] == b"#":
            at = data.index(b"\n", at) + 1
            continue
        end = at
        while not data[end:end + 1].isspace():
            end += 1
        parts.append(data[at:end])
        at = end
    if parts[0] != b"P6":
        raise SystemExit(f"{path}: no es P6")
    w, h = int(parts[1]), int(parts[2])
    return w, h, data[at + 1:at + 1 + w * h * 3]


def write_png(path, w, h, rgb):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff)
    rows = b"".join(b"\0" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                           + chunk(b"IDAT", zlib.compress(rows, 6)) + chunk(b"IEND", b""))


def scale(w, h, rgb, n):
    if n == 1:
        return w, h, rgb
    out = bytearray()
    for y in range(h):
        row = rgb[y * w * 3:(y + 1) * w * 3]
        wide = b"".join(row[x * 3:x * 3 + 3] * n for x in range(w))
        out += wide * n
    return w * n, h * n, bytes(out)


def main():
    args = sys.argv[1:]
    n = 1
    if "--scale" in args:
        at = args.index("--scale")
        n = int(args[at + 1])
        del args[at:at + 2]
    if args and args[0] == "--side":
        wa, ha, a = read_ppm(args[1])
        wb, hb, b = read_ppm(args[2])
        h = min(ha, hb)
        rgb = b"".join(a[y * wa * 3:(y + 1) * wa * 3] + b"\xff\0\xff" * 4 + b[y * wb * 3:(y + 1) * wb * 3] for y in range(h))
        w, h, rgb = scale(wa + 4 + wb, h, rgb, n)
        write_png(args[3], w, h, rgb)
        return 0
    w, h, rgb = read_ppm(args[0])
    w, h, rgb = scale(w, h, rgb, n)
    write_png(args[1], w, h, rgb)
    return 0


if __name__ == "__main__":
    sys.exit(main())
