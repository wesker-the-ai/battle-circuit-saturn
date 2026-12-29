#!/usr/bin/env python3
"""Las ROM del usuario, leídas de sus zips sin MAME: lo mismo que hará el parcheador (docs/parcheador.md).

uso: rom_sets.py [--zips roms] [--check work/dumps]      comprueba contra los volcados de MAME
     (como módulo) sets = rom_sets.read(carpeta); rom_sets.program(sets, "batcir") ...

Los archivos se reconocen por su CRC-32, no por su nombre ni por el zip en que vengan (valen los zips partidos y los
unidos). De cada juego:
  program(sets, juego)   -> (datos, código): las dos vistas del programa del 68000, 0x380000 bytes cada una, en el
                            orden de las direcciones del 68000. La de datos es lo que hay en las ROM; la de código, lo
                            mismo descifrado con la clave del juego (el .key de 20 bytes que traen los zips de MAME)
  graphics(sets)         -> los 16 MiB de gráficos como la región "gfx" de MAME (work/dumps/batcir/gfx.bin)
  samples(sets)          -> los 4 MiB de muestras del QSound (work/dumps/batcir/qsound.bin)
  sound_program(sets)    -> el programa del Z80: las dos ROM seguidas, 0x40000 bytes

EL DESCIFRADO de CPS-2 sigue el de MAME (src/mame/capcom/cps2crypt.cpp, licencia BSD-3-Clause; Paul Leaman, Andreas Naive,
Nicola Salmoria, Charles MacDonald; el algoritmo lo descubrió Andreas Naive): dos redes de Feistel de cuatro vueltas
sobre 16 bits. La primera cifra la dirección con la clave maestra y da una semilla; con ella y la clave sale la clave de
la segunda, que descifra la palabra. Las cajas y los órdenes de bits son los de ese archivo. Aquí va con numpy sobre
todas las palabras a la vez y solo con enteros; la página lo hace igual, palabra a palabra.
Todo lo que devuelve deriva de las ROM: no se guarda fuera de work/.
"""
from __future__ import annotations

import argparse
import pathlib
import sys
import zipfile
import zlib

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent

# nombre en MAME y CRC-32 (los de la lista de MAME; son números de catálogo, no contenido)
SETS = dict(
    batcir=dict(program=[("btce.03", "bc60484b"), ("btce.04", "457d55f6"), ("btce.05", "e86560d7"), ("btce.06", "f778e61b")],
                key=("batcir.key", "e316ae67")),
    batcira=dict(program=[("btca.03", "1ad20d87"), ("btca.04", "2b3f4dbe"), ("btca.05", "8238a3d9"), ("btca.06", "446c7c02")],
                 key=("batcira.key", "384500f3")),
    batcirj=dict(program=[("btcj.03", "6b7e168d"), ("btcj.04", "46ba3467"), ("btcj.05", "0e23a859"), ("btcj.06", "a853b59c")],
                 key=("batcirj.key", "9f9fb965")),
)
COMMON = dict(
    program=[("btc.07", "7322d5db"), ("btc.08", "6aac85ab"), ("btc.09", "1203db08")],
    gfx=[("btc.13m", "dc705bad"), ("btc.15m", "e5779a3c"), ("btc.17m", "b33f4112"), ("btc.19m", "a6fcdb7e")],
    z80=[("btc.01", "1e194310"), ("btc.02", "01aeb8e6")],
    samples=[("btc.11m", "c27f2229"), ("btc.12m", "418a2e33")],
    dsp=[("dl-1425.bin", "d6cf5ef5")],
)


def wanted() -> dict:
    out = {}
    for group in list(SETS.values()) + [COMMON]:
        for value in group.values():
            for name, crc in ([value] if isinstance(value, tuple) else value):
                out[crc] = name
    return out


def read(folder) -> dict:
    """{crc: bytes} de todo lo que se reconoce en los zips de la carpeta (o en la lista de zips)."""
    want, have = wanted(), {}
    paths = sorted(pathlib.Path(folder).glob("*.zip")) if not isinstance(folder, (list, tuple)) else list(folder)
    for z in paths:
        with zipfile.ZipFile(z) as f:
            for i in f.infolist():
                crc = "%08x" % i.CRC
                if crc in want and crc not in have:
                    data = f.read(i)
                    if "%08x" % (zlib.crc32(data) & 0xffffffff) == crc:
                        have[crc] = data
    return have


def group(sets: dict, entries) -> list:
    missing = [name for name, crc in entries if crc not in sets]
    if missing:
        raise KeyError("faltan " + ", ".join(missing))
    return [sets[crc] for _, crc in entries]


def has(sets: dict, game: str) -> bool:
    g = SETS[game]
    return all(crc in sets for _, crc in g["program"] + [g["key"]])


# ---- el descifrado (MAME, cps2crypt.cpp) ----
FN1_A, FN1_B = (10, 4, 6, 7, 2, 13, 15, 14), (0, 1, 3, 5, 8, 9, 11, 12)
FN2_A, FN2_B = (6, 0, 2, 13, 1, 4, 14, 7), (3, 5, 9, 10, 8, 15, 12, 11)


def _boxes(text: str) -> list:
    """Cuatro vueltas de cuatro cajas: por caja, 64 valores, 6 entradas (-1: ninguna) y 2 salidas."""
    n = [int(x) for x in text.split()]
    assert len(n) == 16 * 72
    return [[(n[(r * 4 + b) * 72:(r * 4 + b) * 72 + 64], n[(r * 4 + b) * 72 + 64:(r * 4 + b) * 72 + 70],
              n[(r * 4 + b) * 72 + 70:(r * 4 + b) * 72 + 72]) for b in range(4)] for r in range(4)]


FN1 = _boxes("""
0 2 2 0 1 0 1 1 3 2 0 3 0 3 1 2 1 1 1 2 1 3 2 2 2 3 3 2 1 1 1 2 2 2 0 0 3 1 3 1 1 1 3 0 0 1 0 0 1 2 2 1 2 3 2 2 2 3 1 3 2 0 1 3  3 4 5 6 -1 -1  3 6
3 0 2 2 2 1 1 1 1 2 1 0 0 0 2 3 2 3 1 3 0 0 0 2 1 2 2 3 0 3 3 3 0 1 3 2 3 3 3 1 1 1 1 2 0 1 2 1 3 2 3 1 1 3 2 2 2 3 1 3 2 3 0 0  0 1 2 4 7 -1  2 7
3 0 3 1 1 0 2 2 3 1 2 0 3 3 2 3 0 1 0 1 2 3 0 2 0 2 0 1 0 0 1 0 2 3 1 2 1 0 2 0 2 1 0 1 0 2 1 0 3 1 2 3 1 3 1 1 1 2 0 2 2 0 0 0  0 1 2 3 6 7  0 1
3 2 0 3 0 2 2 1 1 2 3 2 1 3 2 1 2 2 1 3 3 2 1 0 1 0 1 3 0 0 0 2 2 1 0 1 0 1 0 1 3 1 1 2 2 3 2 0 3 3 2 0 2 1 3 3 0 0 3 0 1 1 3 3  0 1 3 5 6 7  4 5
3 3 2 0 3 0 3 1 0 3 0 1 0 2 1 3 1 3 0 3 3 1 3 3 3 2 3 2 2 3 1 2 0 2 2 1 0 1 2 0 3 3 0 1 3 2 1 2 3 0 1 3 0 1 2 2 1 2 1 2 0 1 3 0  0 1 2 3 6 -1  1 6
1 2 3 2 1 3 0 1 1 0 2 0 0 2 3 2 3 3 0 1 2 2 1 0 1 0 1 2 3 2 1 3 2 2 2 0 1 0 2 3 2 1 2 1 2 1 0 3 0 1 2 3 1 2 1 3 2 0 3 2 3 0 2 0  2 4 5 6 7 -1  5 7
0 1 0 2 1 1 0 1 0 2 2 2 1 3 0 0 1 1 3 1 2 2 2 3 1 0 3 3 3 2 2 2 1 1 3 0 3 1 3 0 1 3 3 2 1 1 0 0 1 2 2 2 1 1 1 2 2 0 0 3 2 3 1 3  1 2 3 4 5 7  0 3
2 1 0 3 3 3 2 0 1 2 1 1 1 0 3 1 1 3 3 0 1 2 1 0 0 0 3 0 3 0 3 0 1 3 3 3 0 3 2 0 2 1 2 2 2 1 1 3 0 1 0 1 0 1 1 1 1 3 1 0 1 2 3 3  0 1 3 4 6 7  2 4
0 0 0 3 3 1 1 0 2 0 2 0 0 0 3 2 0 1 2 3 2 2 1 0 3 0 0 0 0 0 2 3 3 0 0 1 1 2 3 3 0 1 3 2 0 1 3 3 2 0 0 1 0 2 0 0 0 3 1 3 3 3 3 3  0 1 5 6 7 -1  0 5
2 3 2 3 0 2 3 0 2 2 3 0 3 2 0 2 1 0 2 3 1 1 1 0 0 1 0 2 1 2 2 1 3 0 2 1 2 3 3 0 3 2 3 1 0 2 1 0 1 2 2 3 0 2 1 3 1 3 0 2 1 1 1 3  2 3 4 6 7 -1  6 7
3 0 2 1 1 3 1 2 2 1 2 2 2 0 0 1 2 3 1 0 2 0 0 2 3 1 2 0 0 0 3 0 2 1 1 2 0 0 1 2 3 1 1 2 0 1 3 0 3 1 1 0 0 2 3 0 0 0 0 3 2 0 0 0  0 2 3 4 5 6  1 4
0 1 0 0 2 1 3 2 3 3 2 1 0 1 1 1 1 1 0 3 3 1 1 0 0 2 2 1 0 3 3 2 1 3 3 0 3 0 2 1 1 2 3 2 2 2 1 0 0 3 3 3 2 2 3 1 0 2 3 0 3 1 1 0  0 1 2 3 5 7  2 3
1 1 1 1 1 0 1 3 3 2 3 0 1 2 0 2 3 3 0 1 2 1 2 3 0 3 2 3 2 0 1 2 0 1 0 3 2 1 3 2 3 1 2 3 2 0 1 2 2 0 0 0 2 1 3 0 3 1 3 0 1 3 3 0  1 2 3 4 5 7  0 4
3 0 0 0 0 1 0 2 3 3 1 3 0 3 1 2 2 2 3 1 0 0 2 0 1 0 2 2 3 3 0 0 1 1 3 0 2 3 0 3 0 3 0 2 0 2 0 1 0 3 0 1 3 1 1 0 0 1 3 3 2 2 1 0  0 1 2 3 5 6  1 3
0 1 1 2 0 1 3 1 2 0 3 2 0 0 3 0 3 0 1 2 2 3 3 2 3 2 0 1 0 0 1 0 3 0 2 3 0 2 2 2 1 1 0 2 2 0 0 1 2 1 1 1 2 3 0 3 1 2 3 3 1 1 3 0  0 2 4 5 6 7  2 6
0 1 2 2 0 1 0 3 2 2 1 1 3 2 0 2 0 1 3 3 0 2 2 3 3 2 0 0 2 1 3 3 1 1 1 3 1 2 1 1 0 3 3 2 3 2 3 0 3 1 0 0 3 0 0 0 2 2 2 1 2 3 0 0  0 1 3 4 6 7  5 7
""")
FN2 = _boxes("""
2 0 2 0 3 0 0 3 1 1 0 1 3 2 0 1 2 0 1 2 0 2 0 2 2 2 3 0 2 1 3 0 0 1 0 1 2 2 3 3 0 3 0 2 3 0 1 2 1 1 0 2 0 3 1 1 2 2 1 3 1 1 3 1  0 3 4 5 7 -1  6 7
1 1 0 3 0 2 0 1 3 0 2 0 1 1 0 0 1 3 2 2 0 2 2 2 2 0 1 3 3 3 1 1 1 3 1 3 2 2 2 2 2 2 0 1 0 1 1 2 3 1 1 2 0 3 3 3 2 2 3 1 1 1 3 0  1 2 3 4 6 -1  3 5
1 0 2 2 3 3 3 3 1 2 2 1 0 1 2 1 1 2 3 1 2 0 0 1 2 3 1 2 0 0 0 2 2 0 1 1 0 0 2 0 0 0 2 3 2 3 0 1 3 0 0 0 2 3 2 0 1 3 2 1 3 1 1 3  1 2 4 5 6 7  1 4
1 3 3 0 3 2 3 1 3 2 1 1 3 3 2 1 2 3 0 3 1 0 0 2 3 0 0 0 3 3 0 1 2 3 0 0 0 1 2 1 3 0 0 1 0 2 2 2 3 3 1 2 1 3 0 0 0 3 0 1 3 2 2 0  0 2 3 5 6 7  0 2
3 1 3 0 3 0 3 1 3 0 0 1 1 3 0 3 1 1 0 1 2 3 2 3 3 1 2 2 2 0 2 3 2 2 2 1 1 3 3 0 3 1 2 1 1 1 0 2 0 3 3 0 0 2 0 0 1 1 2 1 2 1 1 0  0 2 4 6 -1 -1  4 6
0 3 0 3 3 2 1 2 3 1 1 1 2 0 2 3 0 3 1 2 2 1 3 3 3 2 1 2 2 0 1 0 2 3 0 1 2 0 1 1 2 0 2 1 2 0 2 3 3 1 0 2 3 3 0 3 1 1 3 0 0 1 2 0  1 3 4 5 6 7  0 3
0 0 2 1 3 2 1 0 1 2 2 2 1 1 0 3 1 2 2 3 2 1 1 0 3 0 0 1 1 2 3 1 3 3 2 2 1 0 1 1 1 2 0 1 2 3 0 3 3 0 3 2 2 0 2 2 1 2 3 2 1 0 2 1  0 1 3 4 5 7  1 7
0 2 1 2 0 2 2 0 1 3 2 0 3 2 3 0 3 3 2 3 1 2 3 1 2 2 0 0 2 2 1 2 2 3 3 3 1 1 0 0 0 3 2 0 3 2 3 1 1 1 1 0 1 0 1 3 0 0 1 2 2 3 2 0  1 2 3 5 6 7  2 5
2 1 2 1 2 3 1 3 2 2 1 3 3 0 0 1 0 2 0 3 3 1 0 0 1 1 0 2 3 2 1 2 1 1 2 1 1 3 2 2 0 2 2 3 3 3 2 0 0 0 0 0 3 3 3 0 1 2 1 0 2 3 3 1  2 3 4 6 -1 -1  3 5
3 2 3 3 1 0 3 0 2 0 1 1 1 0 3 0 3 1 3 1 0 1 2 3 2 2 3 2 0 1 1 2 3 0 0 2 1 0 0 2 2 0 1 0 0 2 0 0 1 3 1 3 2 0 3 3 1 0 2 2 2 3 0 0  0 1 3 5 7 -1  0 2
2 2 1 0 2 3 3 0 0 0 1 3 1 2 3 2 2 3 1 3 0 3 0 3 3 2 2 1 0 0 0 2 1 2 2 2 0 0 1 2 0 1 3 0 2 3 2 1 3 2 2 2 3 1 3 0 2 0 2 1 0 3 3 1  0 1 2 3 5 7  1 6
1 2 3 2 0 2 1 3 3 1 0 1 1 2 2 0 0 1 1 1 2 1 1 2 0 1 3 3 1 1 1 2 3 3 1 0 2 1 1 1 2 1 0 0 2 2 3 2 3 2 2 0 2 2 3 3 0 2 3 0 2 2 1 1  0 2 4 5 6 7  4 7
2 0 1 1 2 1 3 3 1 1 1 2 0 1 0 2 0 1 2 0 2 3 0 2 3 3 2 2 3 2 0 1 3 0 2 0 2 3 1 3 2 0 0 1 1 2 3 1 1 1 0 1 2 0 3 3 1 1 1 3 3 1 1 0  0 1 3 6 7 -1  0 3
1 2 2 1 0 3 3 1 0 2 2 2 1 0 1 0 1 1 0 1 0 2 1 0 2 1 0 2 3 2 3 3 2 2 1 2 2 3 1 3 3 3 0 1 0 1 3 0 0 0 1 2 0 3 3 2 3 2 1 3 2 1 0 2  0 1 2 4 5 6  4 7
2 3 2 1 3 2 3 0 0 2 1 1 0 0 3 2 3 1 0 1 2 2 2 1 3 2 2 1 0 2 1 2 0 3 1 0 0 3 1 1 3 3 2 0 1 0 1 3 0 0 1 2 1 2 3 2 1 0 0 3 2 1 1 3  0 2 3 4 5 7  1 2
2 0 0 3 2 2 2 1 3 3 1 1 2 0 0 3 1 0 3 2 1 0 2 0 3 2 2 3 2 0 3 0 1 3 0 2 2 1 3 3 0 1 0 3 1 1 3 2 0 3 0 2 3 2 1 3 2 3 0 0 1 3 2 1  2 3 4 5 6 7  5 6
""")
KEY1_BITS = (33, 58, 49, 36, 0, 31, 22, 30, 3, 16, 5, 53, 10, 41, 23, 19, 27, 39, 43, 6, 34, 12, 61, 21, 48, 13, 32, 35, 6, 42, 43, 14, 21,
             41, 52, 25, 18, 47, 46, 37, 57, 53, 20, 8, 55, 54, 59, 60, 27, 33, 35, 18, 8, 15, 63, 1, 50, 44, 16, 46, 5, 4, 45, 51, 38, 25,
             13, 11, 62, 29, 48, 2, 59, 61, 62, 56, 51, 57, 54, 9, 24, 63, 22, 7, 26, 42, 45, 40, 23, 14, 2, 31, 52, 28, 44, 17)
KEY2_BITS = (34, 9, 32, 24, 44, 54, 38, 61, 47, 13, 28, 7, 29, 58, 18, 1, 20, 60, 15, 6, 11, 43, 39, 19, 63, 23, 16, 62, 54, 40, 31, 3, 56,
             61, 17, 25, 47, 38, 55, 57, 5, 4, 15, 42, 22, 7, 2, 19, 46, 37, 29, 39, 12, 30, 49, 57, 31, 41, 26, 27, 24, 36, 11, 63, 33, 16,
             56, 62, 48, 60, 59, 32, 12, 30, 53, 48, 10, 0, 50, 35, 3, 59, 14, 49, 51, 45, 44, 2, 21, 33, 55, 52, 23, 28, 8, 26)
SUBKEY_BITS = (5, 10, 14, 9, 4, 0, 15, 6, 1, 8, 3, 2, 12, 7, 13, 11, 5, 12, 7, 2, 13, 11, 9, 14, 4, 1, 6, 10, 8, 0, 15, 3,
               4, 10, 2, 0, 6, 9, 12, 1, 11, 7, 15, 8, 13, 5, 14, 3, 14, 11, 12, 7, 4, 5, 2, 10, 1, 15, 0, 9, 8, 6, 13, 3)
KEY1_EXTRA = ((0, 1, 4), (0, 2, 5), (0, 8, 11), (1, 0, 5), (1, 8, 11), (2, 1, 5), (2, 8, 11))
KEY2_EXTRA = ((0, 0, 5), (0, 6, 11), (1, 0, 5), (1, 1, 4), (2, 2, 5), (2, 3, 4), (2, 7, 11), (3, 1, 5))


def _tables(boxes: list) -> list:
    """Por vuelta y caja: (qué da cada byte de entrada, qué bits de salida pone cada valor de la caja)."""
    out = []
    for r in boxes:
        row = []
        for table, inputs, outputs in r:
            look = np.array([sum(((v >> p) & 1) << i for i, p in enumerate(inputs) if p >= 0) for v in range(256)], dtype=np.int64)
            put = np.array([((o & 1) << outputs[0]) | (((o >> 1) & 1) << outputs[1]) for o in table], dtype=np.int64)
            row.append((look, put))
        out.append(row)
    return out


def _fn(value, row, key):
    out = 0
    for b, (look, put) in enumerate(row):
        out = out | put[look[value] ^ ((key >> (6 * b)) & 0x3f)]
    return out


def _feistel(value, bits_a, bits_b, tables, keys):
    left = sum(((value >> p) & 1) << i for i, p in enumerate(bits_b))
    right = sum(((value >> p) & 1) << i for i, p in enumerate(bits_a))
    left = left ^ _fn(right, tables[0], keys[0])
    right = right ^ _fn(left, tables[1], keys[1])
    left = left ^ _fn(right, tables[2], keys[2])
    right = right ^ _fn(left, tables[3], keys[3])
    return sum(((left >> i) & 1) << p for i, p in enumerate(bits_a)) | sum(((right >> i) & 1) << p for i, p in enumerate(bits_b))


def _expand(bits, source):
    """96 bits en cuatro de 24, cada uno de un bit de source (dos números de 32, o dos listas de ellos)."""
    out = [0, 0, 0, 0]
    for i, b in enumerate(bits):
        out[i // 24] = out[i // 24] | (((source[b // 32] >> (b % 32)) & 1) << (i % 24))
    return out


def key_parts(key: bytes) -> tuple:
    """El .key de MAME (20 bytes): la clave maestra (dos de 32 bits) y hasta qué dirección va cifrado (como cps2.cpp)."""
    if len(key) != 20:
        raise ValueError("la clave no mide 20 bytes")
    decoded = [0] * 10
    for b in range(160):
        bit = (317 - b) % 160
        if (key[bit // 8] >> ((bit ^ 7) % 8)) & 1:
            decoded[b // 16] |= 0x8000 >> (b % 16)
    master = ((decoded[0] << 16) | decoded[1], (decoded[2] << 16) | decoded[3])
    if decoded[9] == 0xffff:
        return master, 0xff0000, 0xffffff
    return master, 0, (((~decoded[9] & 0x3ff) << 14) | 0x3fff) + 1


def decrypt(data: bytes, key: bytes) -> bytes:
    """La vista de código: las palabras de data (en el orden del 68000) descifradas."""
    master, lower, upper = key_parts(key)
    t1, t2 = _tables(FN1), _tables(FN2)
    key1 = _expand(KEY1_BITS, master)
    for k, src, dst in KEY1_EXTRA:
        key1[k] ^= ((key1[k] >> src) & 1) << dst
    seeds = _feistel(np.arange(0x10000, dtype=np.int64), FN1_A, FN1_B, t1, key1)
    sub = [0, 0]
    for i, b in enumerate(SUBKEY_BITS):
        sub[i // 32] = sub[i // 32] | (((seeds >> b) & 1) << (i % 32))
    sub = [sub[0] ^ master[0], sub[1] ^ master[1]]
    key2 = _expand(KEY2_BITS, sub)
    for k, src, dst in KEY2_EXTRA:
        key2[k] = key2[k] ^ (((key2[k] >> src) & 1) << dst)
    words = np.frombuffer(data, dtype=">u2").astype(np.int64)
    at = np.arange(len(words), dtype=np.int64)
    index = at & 0xffff
    plain = _feistel(words, FN2_A, FN2_B, t2, [k[index] for k in key2])
    inside = (at >= lower // 2) & (at <= upper // 2)
    return np.where(inside, plain, words).astype(">u2").tobytes()


def swap(data: bytes) -> bytes:
    out = bytearray(len(data))
    out[0::2], out[1::2] = data[1::2], data[0::2]
    return bytes(out)


def program(sets: dict, game: str = "batcir") -> tuple:
    g = SETS[game]
    data = b"".join(swap(d) for d in group(sets, g["program"] + COMMON["program"]))
    return data, decrypt(data, group(sets, [g["key"]])[0])


def graphics(sets: dict) -> bytes:
    out = np.zeros(0x1000000, dtype=np.uint8)
    for lane, d in enumerate(group(sets, COMMON["gfx"])):
        d = np.frombuffer(d, dtype=np.uint8)
        out[2 * lane::8], out[2 * lane + 1::8] = d[0::2], d[1::2]
    # el desorden de las ROM de gráficos de CPS-2 (MAME, cps2.cpp, unshuffle): en trozos de 2 MiB y por grupos de 8 bytes,
    # de bloques pequeños a grandes, se cambian entre sí el segundo y el tercer cuarto de cada bloque
    units = out.view(np.uint64).reshape(-1, 0x40000)
    size = 4
    while size <= 0x40000:
        blocks = units.reshape(units.shape[0], -1, size)
        quarter = size // 4
        middle = blocks[:, :, quarter:2 * quarter].copy()
        blocks[:, :, quarter:2 * quarter] = blocks[:, :, 2 * quarter:3 * quarter]
        blocks[:, :, 2 * quarter:3 * quarter] = middle
        size *= 2
    return out.tobytes()


def samples(sets: dict) -> bytes:
    return b"".join(swap(d) for d in group(sets, COMMON["samples"]))


def sound_program(sets: dict) -> bytes:
    return b"".join(group(sets, COMMON["z80"]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--zips", type=pathlib.Path, default=ROOT / "roms")
    ap.add_argument("--check", type=pathlib.Path, default=ROOT / "work" / "dumps")
    a = ap.parse_args(argv)
    sets, bad = read(a.zips), 0

    def same(what: str, mine: bytes, path: pathlib.Path) -> None:
        nonlocal bad
        if not path.exists():
            print(f"{what}: no hay volcado ({path.name})")
            return
        theirs = path.read_bytes()
        ok = mine == theirs
        if not ok and len(mine) == len(theirs):
            ok = swap(mine) == theirs and "con los bytes de cada palabra al revés"
        print(f"{what}: {'IGUAL' if ok is True else ok or 'DISTINTO'} ({len(mine)} bytes)")
        bad += not ok

    for game in SETS:
        if not has(sets, game):
            print(f"{game}: no está entero en {a.zips}")
            continue
        data, code = program(sets, game)
        same(f"{game} datos", data, a.check / game / "program.bin")
        same(f"{game} código", code, a.check / game / "opcodes.bin")
    same("gráficos", graphics(sets), a.check / "batcir" / "gfx.bin")
    same("muestras", samples(sets), a.check / "batcir" / "qsound.bin")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
