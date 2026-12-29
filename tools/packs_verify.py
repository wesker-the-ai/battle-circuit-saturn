#!/usr/bin/env python3
"""Repasa un archivo de paquetes de gráficos (tools/gfx_packs.py) sin la consola: el índice, la suma de cada paquete y lo
que cada uno dice que se ha quedado fuera (fase 5).

uso: packs_verify.py ARCHIVO [ARCHIVO...] [--json SALIDA] [--control]

Por cada paquete: que empieza donde dice el índice, que su cabecera es la suya y que lo que sigue a la cabecera suma lo
que lleva apuntado (girar un bit y sumar: la misma suma que hace la consola al cargarlo). --control cambia un bit de cada
paquete, uno por uno, en una copia en memoria, y exige que la suma lo note: si no lo nota, la comprobación no vale.
Código 0 si todo cuadra.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import struct
import sys

SECTOR = 2048

def kind(key: int) -> tuple:
    """La clase de un paquete y su escena o su personaje, por su clave (tools/gfx_packs.py): la escena, entero; 10000 + escena (en hexadecimal), la
    parte de una escena; 20000 + personaje; 60000 + personaje, el recortado. Las escenas son 0000 a 06ff y d000 a d0ff."""
    def scene(k):
        return k < 0x700 or 0xd000 <= k < 0xd100
    if scene(key):
        return "entero", f"{key:04x}"
    if scene(key - 0x10000):
        return "escena", f"{key - 0x10000:04x}"
    if 0x20000 <= key < 0x20005:
        return "personaje", str(key - 0x20000)
    if 0x60000 <= key < 0x60005:
        return "recortado", str(key - 0x60000)
    return "?", str(key)


def rotsum(data: bytes) -> int:
    """Girar un bit y sumar, por palabras de 32 bits: la suma de tools/gfx_packs.py y de la consola."""
    s = 0
    for (w,) in struct.iter_unpack(">I", data[:len(data) // 4 * 4]):
        s = (((s << 1) | (s >> 31)) + w) & 0xffffffff
    return s


def packs(blob: bytes) -> list:
    if blob[:8] != b"BCGP0009":
        raise SystemExit("no es un archivo de paquetes BCGP0009")
    count, total = struct.unpack(">II", blob[8:16])
    out = []
    for i in range(count):
        key, first, more = struct.unpack(">III", blob[16 + 12 * i:28 + 12 * i])
        out.append(dict(clave=key, primer_sector=first, se_leen_con_el=more >> 24, sectores=more & 0xffffff))
    return out, total


def verify(path: pathlib.Path, control: bool) -> dict:
    blob = path.read_bytes()
    index, total = packs(blob)
    bad, rows, caught = [], [], 0
    if total * SECTOR != len(blob):
        bad.append(f"el índice dice {total} sectores y el archivo tiene {len(blob) / SECTOR}")
    for p in index:
        at, size = p["primer_sector"] * SECTOR, p["sectores"] * SECTOR
        head = blob[at:at + 128]
        key = struct.unpack(">I", head[4:8])[0]
        fixed, stored, empty, d1, d2, d3, ds, store_bytes, packed, want = struct.unpack(">10I", head[32:72])
        body = blob[at + 128:at + size]
        got = rotsum(body)
        row = dict(clave=p["clave"], clase=kind(p["clave"])[0], de=kind(p["clave"])[1], sectores=p["sectores"], fijas=fixed, en_el_almacen=stored,
                   fuera=dict(fondo_1=d1, fondo_2=d2, fondo_3=d3, objetos=ds), suma_bien=got == want)
        rows.append(row)
        if head[:4] != b"BCG8" or key != p["clave"]:
            bad.append(f"paquete {p['clave']}: la cabecera no es la suya")
        if got != want:
            bad.append(f"paquete {p['clave']}: suma {got:08x}, y lleva apuntado {want:08x}")
        if packed + 128 > size:
            bad.append(f"paquete {p['clave']}: el comprimido no cabe en sus sectores")
        if control:
            where = (p["clave"] * 2654435761 + 12345) % (len(body) // 4 * 4)
            hurt = bytearray(body)
            hurt[where] ^= 1 << (p["clave"] % 8)
            if rotsum(bytes(hurt)) != want:
                caught += 1
            else:
                bad.append(f"paquete {p['clave']}: un bit cambiado en el byte {where} y la suma no lo nota")
    return dict(archivo=str(path), bytes=len(blob), paquetes=len(index), sectores=total, sumas_bien=sum(r["suma_bien"] for r in rows),
                control_notados=caught if control else None, pasa=not bad, motivos=bad, lista=rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+", type=pathlib.Path)
    ap.add_argument("--json", type=pathlib.Path)
    ap.add_argument("--control", action="store_true")
    a = ap.parse_args(argv)
    results = [verify(f, a.control) for f in a.files]
    for r in results:
        out = sum(sum(x["fuera"].values()) for x in r["lista"])
        print(f"{'pasa ' if r['pasa'] else 'FALLA'} {r['archivo']}: {r['paquetes']} paquetes, {r['sectores']} sectores, {r['sumas_bien']} sumas bien"
              + (f", {r['control_notados']} cambios de un bit notados" if a.control else "") + f"; casillas fuera, entre todos: {out}"
              + ("; " + "; ".join(r["motivos"][:5]) if r["motivos"] else ""))
    if a.json:
        a.json.write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0 if all(r["pasa"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
