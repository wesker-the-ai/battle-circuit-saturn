#!/usr/bin/env python3
"""Lee la memoria de la consola (SYSTEM MEMORY) que guarda el emulador: qué archivos hay y qué lleva cada uno (fase 4).

uso: backup_memory.py IMAGEN [--extract NOMBRE SALIDA]

IMAGEN es la memoria interna de Saturn como la guarda Ymir (deps/ymir-consola/yrun.exe, YBRAM): 32 KB, o 64 si lleva los
bytes pares sin nada delante de cada uno. El formato es el de la BIOS: bloques de 64 bytes; los dos primeros, reservados;
el primero de cada archivo empieza por 80000000 y lleva el nombre (11 letras), el idioma, el comentario (10), la fecha, los
bytes que mide y la lista de los demás bloques, acabada en 0; detrás, los datos, que siguen en esos bloques a partir de su
quinto byte.

Sirve para comprobar por fuera lo que guarda el juego (tools/saturn_run.py lo compara con lo que habría guardado el PC).
"""
from __future__ import annotations

import argparse
import pathlib
import struct
import sys

BLOCK = 64


def raw(image: bytes) -> bytes:
    return image[1::2] if len(image) == 0x10000 else image


def files(image: bytes) -> dict:
    """nombre -> dict(comentario, idioma, bytes, datos)"""
    memory, out = raw(image), {}
    if memory[:16] != b"BackUpRam Format":
        return out
    for first in range(2, len(memory) // BLOCK):
        block = memory[first * BLOCK:(first + 1) * BLOCK]
        if block[:4] != b"\x80\0\0\0":
            continue
        size = struct.unpack(">I", block[30:34])[0]
        stream, chain, at, taken = bytearray(block[34:]), [], 0, 0
        while True:                             # la lista de bloques puede seguir en los propios bloques que da
            if at + 2 > len(stream):
                if taken >= len(chain):
                    raise ValueError(f"archivo del bloque {first}: la lista de bloques no acaba")
                stream += memory[chain[taken] * BLOCK + 4:(chain[taken] + 1) * BLOCK]
                taken += 1
                continue
            n = struct.unpack(">H", stream[at:at + 2])[0]
            at += 2
            if not n:
                break
            chain.append(n)
        for n in chain[taken:]:
            stream += memory[n * BLOCK + 4:(n + 1) * BLOCK]
        name = block[4:15].split(b"\0")[0].decode("ascii", "replace")
        out[name] = dict(comentario=block[16:26].split(b"\0")[0].decode("latin-1"), idioma=block[15],
                         bytes=size, bloques=1 + len(chain), datos=bytes(stream[at:at + size]))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("image", type=pathlib.Path)
    ap.add_argument("--extract", nargs=2, metavar=("NOMBRE", "SALIDA"))
    a = ap.parse_args(argv)
    found = files(a.image.read_bytes())
    for name, f in found.items():
        print(f"{name:12} {f['comentario']:11} {f['bytes']:6} bytes {f['bloques']:4} bloques")
    if a.extract:
        if a.extract[0] not in found:
            sys.exit(f"no hay ningún archivo {a.extract[0]}")
        pathlib.Path(a.extract[1]).write_bytes(found[a.extract[0]]["datos"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
