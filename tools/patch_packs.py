#!/usr/bin/env python3
"""Los paquetes de gráficos del disco (PACKS.BIN, PACKSJ.BIN) vistos desde el parcheador (docs/parcheador.md).

uso: patch_packs.py [--zips roms] [--packs work/saturn/gfx/PACKS.BIN] [--deep]

Un paquete es una cabecera nuestra y un flujo comprimido. Sin comprimir son siete partes (tools/gfx_packs.py): dos tablas
nuestras y cinco montones de casillas, y cada casilla es un trozo de las ROM de gráficos cambiado de forma. El parche no
lleva las casillas: lleva de dónde sale cada una (la receta), y la página las saca de las ROM del usuario, monta las siete
partes y las comprime con el mismo compresor (tools/host/bc_lzpack.c, en JavaScript), que solo usa enteros.

  converted(gfx)        las ROM de gráficos con cada grupo de cuatro bytes (cuatro planos de ocho puntos) pasado a
                        cuatro bytes de Saturn (medio byte por punto). Todas las casillas son trozos de esto.
  recipe(blob, G)       la receta de un archivo de paquetes, sacada del propio archivo: se descomprime cada paquete y
                        cada casilla se busca entre las que dan las ROM. Sale ya comprobada: plain() da lo mismo.
  plain(entry, G)       las siete partes de un paquete a partir de su receta: lo que repite la página.
  fields(entry)         la receta de un paquete en bytes, como viaja en el parche.

Con --deep vuelve a comprimir todos los paquetes y los compara con los del archivo.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import pathlib
import struct
import subprocess
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import gfx_packs  # noqa: E402
import rom_sets  # noqa: E402

SECTOR, HEAD = 2048, 128
FONT1 = 1536                                 # BCS_FONT1
SHOP = 0x80000000                            # en la lista del fondo 1: una casilla del rótulo de la tienda, y cuál
TEXEL = (15, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 0)


def converted(gfx: np.ndarray) -> np.ndarray:
    groups = np.frombuffer(gfx, np.uint8).reshape(-1, 4)
    bits = np.unpackbits(groups, axis=1).reshape(-1, 4, 8)
    pens = bits[:, 0] | (bits[:, 1] << 1) | (bits[:, 2] << 2) | (bits[:, 3] << 3)
    t = np.array(TEXEL, np.uint8)[pens]
    return ((t[:, 0::2] << 4) | t[:, 1::2]).astype(np.uint8).reshape(-1)


def unpack(stream: bytes) -> bytes:
    """El descompresor de runtime/bc_unpack.h, de un tirón."""
    out, i, n = bytearray(), 0, len(stream)
    while i < n:
        t = stream[i]
        i += 1
        lits, m = t >> 4, t & 15
        if lits == 15:
            lits += stream[i]
            i += 1
        out += stream[i:i + lits]
        i += lits
        if i >= n:
            break
        d = stream[i]
        i += 1
        if d & 0x80:
            off, size = (d & 0x7f) + 1, m + 3
        else:
            off = d << 8 | stream[i]
            i += 1
            if not off:
                continue
            size = m + 4
        if m == 15:
            size += stream[i]
            i += 1
        if off >= size:
            out += out[len(out) - off:len(out) - off + size]
        else:
            for _ in range(size):
                out.append(out[-off])
    return bytes(out)


def char16(block: np.ndarray) -> np.ndarray:
    """(..., 16 filas, 8 bytes) -> (..., 128): las cuatro casillas de 8x8, arriba izquierda, arriba derecha, abajo izquierda,
    abajo derecha."""
    lead = block.shape[:-2]
    return block.reshape(lead + (2, 8, 2, 4)).swapaxes(-3, -2).reshape(lead + (128,))


def turned(block: np.ndarray, how: int) -> np.ndarray:
    """(16 filas, 8 bytes) dado la vuelta: 1, de lado; 2, de arriba abajo; 3, las dos cosas."""
    if how & 2:
        block = block[..., ::-1, :]
    if how & 1:
        block = block[..., ::-1]
        block = (block << 4) | (block >> 4)
    return block


def cell1(G: np.ndarray, key: int) -> bytes:
    at = 0x800000 + (key >> 1) * 64 + (4 if key & 1 else 0)
    return b"".join(G[at + y * 8:at + y * 8 + 4].tobytes() for y in range(8))


def shop_blits(lim: dict) -> list:
    """El rótulo de la tienda: (casilla del fondo 1 de donde sale, columna, fila) de cada trozo de 8x8 puntos, en una tira de
    dos filas de BCE_DRAWN_ROW casillas. Como gfx_packs.shop_cells."""
    blits = []
    for (word, shift), first in zip(gfx_packs.SHOP_WORDS, (lim["BCE_WORD2"], lim["BCE_WORD3"])):
        for n, letter in enumerate(word):
            i = 10 + ord(letter) - ord("A")
            code = 0x300 + (i & 7) * 2 + (i >> 3) * 0x20
            left = 8 * (first - lim["BCE_WORD2"]) + shift + 16 * n
            blits += [(code, left, 0), (code + 1, left + 8, 0), (code + 0x10, left, 8), (code + 0x11, left + 8, 8)]
    return blits


def shop_cells(G: np.ndarray, blits: list, row: int) -> list:
    """Las 2 * row casillas de la tira, en bytes."""
    strip = np.zeros((16, 8 * row), np.uint8)
    for code, x, y in blits:
        cell = np.frombuffer(cell1(G, 2 * code), np.uint8).reshape(8, 4)
        strip[y:y + 8, x:x + 8] = np.stack([cell >> 4, cell & 15], axis=-1).reshape(8, 8)
    out = []
    for half in (0, 1):
        for n in range(row):
            p = strip[8 * half:8 * half + 8, 8 * n:8 * n + 8]
            out.append(((p[:, 0::2] << 4) | p[:, 1::2]).astype(np.uint8).tobytes())
    return out


def squeeze(tile: bytes) -> bytes:
    words = np.frombuffer(tile, dtype=">u2")
    return np.packbits(words != 0).tobytes() + words[words != 0].tobytes()


class Sources:
    """Las casillas que dan las ROM, para buscar en ellas."""

    def __init__(self, G: np.ndarray, lim: dict):
        self.G, self.lim = G, lim
        self.blits = shop_blits(lim)
        self.shop = shop_cells(G, self.blits, lim["BCE_DRAWN_ROW"])
        t2 = char16(G[0x800000:].reshape(0x10000, 16, 8))
        self.tile2 = {}
        for code in range(0xffff, -1, -1):
            self.tile2[t2[code].tobytes()] = code
        t3 = G[0x800000:].reshape(0x4000, 2, 16, 2, 8).swapaxes(2, 3).reshape(0x4000, 4, 16, 8)       # código, cuarto, fila, bytes
        self.char3 = {}
        for how in (3, 2, 1, 0):
            all3 = char16(turned(t3, how)).reshape(-1, 128)
            for n in range(len(all3) - 1, -1, -1):
                self.char3[all3[n].tobytes()] = n << 2 | how          # código << 4 | cuarto << 2 | cómo
        sp = G.reshape(-1, 128)
        self.sprite = {}
        for code in range(len(sp) - 1, -1, -1):
            self.sprite[sp[code].tobytes()] = code


def directory(blob: bytes) -> list:
    if blob[:8] != b"BCGP0009":
        sys.exit("el archivo de paquetes no es BCGP0009")
    count = struct.unpack_from(">I", blob, 8)[0]
    return [struct.unpack_from(">3I", blob, 16 + 12 * k) for k in range(count)]


def part_sizes(head: bytes, lim: dict) -> list:
    keys1, codes2, c2, codes3, c3, order0, pinned, stored, _ = struct.unpack_from(">9I", head, 8)
    store = struct.unpack_from(">I", head, 60)[0]
    tables = 4 * keys1 + 4 * codes2 + ((2 * codes3 + 3) & ~3) + 8 * codes3 if keys1 or codes2 or codes3 else 0
    cells = 32 * (FONT1 + keys1) if keys1 or codes2 or codes3 or pinned else 0
    return [tables, 4 * order0, cells, 128 * c2, 128 * c3, 128 * pinned, store]


def G128(src: Sources, code: int) -> bytes:
    return src.G[code * 128:code * 128 + 128].tobytes()


def recipe(blob: bytes, src: Sources) -> list:
    """Por paquete distinto (por su sector): dict con sector, sectores, tamaños, las dos tablas y las listas de fuentes."""
    out, seen = [], set()
    for key, sector, more in directory(blob):
        if sector in seen:
            continue
        seen.add(sector)
        sectors = more & 0xffffff
        pack = blob[sector * SECTOR:(sector + sectors) * SECTOR]
        if pack[:4] != b"BCG8":
            sys.exit(f"paquete {key:04x}: no es BCG8")
        packed = struct.unpack_from(">I", pack, 64)[0]
        data = unpack(pack[HEAD:HEAD + packed])
        sizes = part_sizes(pack[:HEAD], src.lim)
        if sum(sizes) != len(data):
            sys.exit(f"paquete {key:04x}: las partes suman {sum(sizes)} y sin comprimir mide {len(data)}")
        cuts = np.cumsum([0] + sizes).tolist()
        parts = [data[cuts[i]:cuts[i + 1]] for i in range(7)]
        keys1 = struct.unpack_from(">9I", pack, 8)[0]
        cells = [2 * code for code in range(FONT1)] if sizes[2] else []
        for k in struct.unpack_from(f">{keys1}I", parts[0], 0) if sizes[2] else ():
            drawn = (k >> 1) - src.lim["BCE_DRAWN"]
            cells.append(SHOP | drawn if 0 <= drawn < 2 * src.lim["BCE_DRAWN_ROW"] and not k & 1 else k)
        try:
            chars2 = [src.tile2[parts[3][i:i + 128]] for i in range(0, sizes[3], 128)]
            chars3 = [src.char3[parts[4][i:i + 128]] for i in range(0, sizes[4], 128)]
            pinned = [src.sprite[parts[5][i:i + 128]] for i in range(0, sizes[5], 128)]
            store, at = [], 0
            while at < sizes[6]:
                number = struct.unpack_from(">H", parts[6], at)[0]
                mask = np.unpackbits(np.frombuffer(parts[6][at + 2:at + 10], np.uint8)).astype(bool)
                words = np.zeros(64, dtype=">u2")
                words[mask] = np.frombuffer(parts[6][at + 10:at + 10 + 2 * int(mask.sum())], dtype=">u2")
                store.append((number, src.sprite[words.tobytes()]))
                at += 10 + 2 * int(mask.sum())
        except KeyError:
            sys.exit(f"paquete {key:04x}: una casilla no sale de las ROM de gráficos")
        entry = dict(key=key, sector=sector, sectors=sectors, packed=packed, sizes=sizes, tables=parts[0], objects=parts[1],
                     cells=cells, chars2=chars2, chars3=chars3, pinned=pinned, store=store)
        codes = stored_codes(parts[1])
        if any(G128(src, codes[number]) != G128(src, code) for number, code in store):
            sys.exit(f"paquete {key:04x}: el almacén no sigue la tabla de objetos")
        entry["store"] = [(number, codes[number]) for number, _ in store]
        if plain(entry, src) != data:
            sys.exit(f"paquete {key:04x}: la receta no da lo que lleva el paquete")
        out.append(entry)
    return out


def plain(entry: dict, src: Sources) -> bytes:
    G = src.G
    out = [entry["tables"], entry["objects"]]
    out.append(b"".join(src.shop[k & 0xffff] if k & SHOP else cell1(G, k) for k in entry["cells"]))
    out.append(b"".join(char16(G[0x800000 + code * 128:0x800000 + code * 128 + 128].reshape(16, 8)).tobytes() for code in entry["chars2"]))
    chars = []
    for n in entry["chars3"]:
        code, quarter, how = n >> 4, n >> 2 & 3, n & 3
        tile = G[0x800000 + code * 512:0x800000 + code * 512 + 512].reshape(32, 16)
        y, x = 16 * (quarter >> 1), 8 * (quarter & 1)
        chars.append(char16(np.ascontiguousarray(turned(tile[y:y + 16, x:x + 8], how))).tobytes())
    out.append(b"".join(chars))
    out.append(b"".join(G[code * 128:code * 128 + 128].tobytes() for code in entry["pinned"]))
    out.append(b"".join(struct.pack(">H", number) + squeeze(G[code * 128:code * 128 + 128].tobytes()) for number, code in entry["store"]))
    return b"".join(out)


def stored_codes(objects: bytes) -> list:
    """Las casillas del almacén de un paquete, por su número: de la tabla de objetos (tools/gfx_packs.py, object_table), las
    que llevan el bit 30, ordenadas por de quién son (bits 17 a 19) y por código."""
    code, found = 0, []
    for (entry,) in struct.iter_unpack(">I", objects):
        code += entry & 0x1ffff
        if entry & 0x40000000:
            found.append((entry >> 17 & 7, code))
    return [c for _, c in sorted(found)]


def delta(values: list) -> bytes:
    a = np.array(values, dtype=np.int64)
    return (np.diff(a, prepend=0) & 0xffffffff).astype(">u4").tobytes()


FIELDS = ("tables", "objects", "cells", "chars2", "chars3", "pinned", "store")


def fields(e: dict) -> dict:
    """Lo que viaja en el parche de un paquete: las dos tablas tal cual; las listas de casillas, cada número como diferencia
    con el anterior, en 32 bits; y del almacén solo el número de cada casilla, en 16 bits (cuál es lo dice la tabla de
    objetos). Todo con el byte alto delante."""
    return dict(tables=e["tables"], objects=e["objects"], cells=delta(e["cells"]), chars2=delta(e["chars2"]), chars3=delta(e["chars3"]),
                pinned=delta(e["pinned"]), store=np.array([n for n, _ in e["store"]], dtype=">u2").tobytes())


def shop_recipe(src: Sources) -> dict:
    return dict(row=src.lim["BCE_DRAWN_ROW"], blits=[list(b) for b in src.blits])


def body_at(e: dict) -> tuple:
    """Dónde va el flujo comprimido en el archivo y lo que hay hasta el final del paquete."""
    return e["sector"] * SECTOR + HEAD, e["sectors"] * SECTOR - HEAD


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zips", type=pathlib.Path, default=ROOT / "roms")
    ap.add_argument("--packs", type=pathlib.Path, action="append")
    ap.add_argument("--deep", action="store_true")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args(argv)
    lim = gfx_packs.limits()
    src = Sources(converted(rom_sets.graphics(rom_sets.read(a.zips))), lim)
    pool = set()
    for path in a.packs or [ROOT / "work" / "saturn" / "gfx" / "PACKS.BIN", ROOT / "work" / "saturn" / "gfx-japon" / "PACKS.BIN"]:
        blob = path.read_bytes()
        entries = recipe(blob, src)
        for e in entries:
            pool.update(fields(e).values())
        print(f"{path}: {len(entries)} paquetes; todas las casillas salen de las ROM")
        if a.deep:
            exe = gfx_packs.packer()
            work = ROOT / "work" / "parche" / "paquetes"
            work.mkdir(parents=True, exist_ok=True)

            def again(e: dict) -> bool:
                p = plain(e, src)
                cuts = np.cumsum([0] + e["sizes"]).tolist()
                parts = [p[cuts[i]:cuts[i + 1]] for i in range(7)]
                packed = gfx_packs.squash(exe, work, e["key"] | e["sector"] << 16, parts)
                at, room = body_at(e)
                return packed + bytes(room - len(packed)) == blob[at:at + room]

            with concurrent.futures.ThreadPoolExecutor(a.jobs) as workers:
                same = list(workers.map(again, entries))
            print(f"  vueltos a comprimir: {sum(same)} de {len(same)} iguales")
            if not all(same):
                return 1
    import zlib
    whole = b"".join(sorted(pool, key=len))
    print(f"receta: {len(pool)} listas distintas, {len(whole)} bytes, {len(zlib.compress(whole, 9))} comprimida")
    return 0


if __name__ == "__main__":
    sys.exit(main())
