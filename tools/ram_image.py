#!/usr/bin/env python3
"""Imágenes de memoria con las que encender la consola emulada (fase 6): lo que hay en sus memorias antes de que arranque nada.

uso: ram_image.py CLASE[:SEMILLA] SALIDA [--start work/saturn/NOMBRE [--no-video]]       hace una imagen
     ram_image.py --info IMAGEN...               dice qué lleva cada una
     ram_image.py --compare A B [--image I]      cuenta, zona por zona, los bytes distintos entre dos imágenes (con --image, además,
                                                 cuántos de los distintos siguen como los dejó la imagen I con la que se encendió B)

Una consola no se enciende con la memoria a cero: tiene lo que deja la corriente al llegar, o lo que dejó el programa de antes
si solo se ha pulsado RESET o se viene del menú de un lector de tarjetas. Los emuladores la ponen a cero, y un programa que
cuenta con eso funciona en ellos y falla en la consola. Con una imagen de estas, deps/ymir-consola/yrun-encendido.exe (YRAM)
y deps/beetle-saturn/brun.py (--ram) escriben las memorias justo después de encender y antes de que la BIOS ejecute nada.

Clases:
  azar[:N]    bytes al azar, con esa semilla (1 si no se dice)
  ff          todo unos
  rayas[:N]   palabras alternas de unos y de ceros, que es como suelen despertar las memorias, con un bit de cada 512 cambiado
  aa          el patrón 10101010 01010101
  de:ARCHIVO  lo que lleve esa otra imagen
Las imágenes «sucias» (lo que deja otro programa, o este mismo) no se hacen aquí: las dejan los lanzadores al acabar una pasada
(YRAMOUT y --ram-out; tools/saturn_run.py --ram las guarda como memoria-final.bin). Con de:ARCHIVO se recortan.

Con --start la imagen no es para encender sino para el instante en que empieza el programa de ese disco (YRAMSTART, --ram-start):
la BIOS borra las dos RAM al encender, pero un lector de tarjetas que arranca el juego por su cuenta no pasa por ahí y deja lo
suyo. Lleva solo lo que se puede tocar entonces sin estropear lo que ya está cargado: la RAM baja entera; de la alta, desde
el final de lo cargado (A.BIN, que incluye su zona a cero) hasta arriba; el cartucho; las memorias de vídeo y los colores. La
de sonido no: el 68000 del sonido está en marcha con lo que le dejó la BIOS y se pondría a ejecutar lo que se le escribiera.
En ese instante la pantalla sigue encendida como la dejó la BIOS, así que lo que se ponga en las memorias de vídeo se ve una
o dos imágenes, hasta que el programa la apaga; con --no-video la imagen no las lleva, para comprobar que es solo eso.

Formato: "BCRAM001", el número de zonas (32 bits, como todos, con el byte bajo primero), por zona su dirección en la consola y
sus bytes, y detrás los bytes de todas, en el orden de la consola. Las zonas:
  00200000 RAM baja, 06000000 RAM alta, 02400000 cartucho de 4 MB, 05C00000 memoria de VDP1, 05C80000 la imagen que VDP1 está
  pintando, 05E00000 memoria de VDP2, 05F00000 colores, 05A00000 memoria de sonido
Los colores van dos veces seguidas (2 KB y los mismos 2 KB): recién encendida, la consola enseña los mismos en las dos mitades.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import struct
import sys

import numpy as np

MAGIC = b"BCRAM001"
ZONES = (("RAM baja", 0x00200000, 0x100000), ("RAM alta", 0x06000000, 0x100000), ("cartucho", 0x02400000, 0x400000),
         ("VDP1", 0x05C00000, 0x80000), ("imagen de VDP1", 0x05C80000, 0x40000), ("VDP2", 0x05E00000, 0x80000),
         ("colores", 0x05F00000, 0x1000), ("sonido", 0x05A00000, 0x80000))
NAMES = {at: name for name, at, _ in ZONES}


def read(path: pathlib.Path) -> dict:
    """La imagen, por zonas: dirección -> bytes."""
    blob = path.read_bytes()
    if blob[:8] != MAGIC:
        sys.exit(f"{path} no es una imagen de memoria")
    count = struct.unpack_from("<I", blob, 8)[0]
    table = [struct.unpack_from("<II", blob, 12 + 8 * i) for i in range(count)]
    at, out = 12 + 8 * count, {}
    for address, size in table:
        out[address] = blob[at:at + size]
        at += size
    if at != len(blob):
        sys.exit(f"{path}: sobran o faltan bytes")
    return out


def write(path: pathlib.Path, zones: dict) -> None:
    head = MAGIC + struct.pack("<I", len(zones)) + b"".join(struct.pack("<II", at, len(data)) for at, data in zones.items())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(head + b"".join(zones.values()))


def make(kind: str, seed: int) -> dict:
    if kind == "de":
        sys.exit("de:ARCHIVO")
    rng = np.random.default_rng(seed)
    out = {}
    for _, at, size in ZONES:
        real = size // 2 if at == 0x05F00000 else size
        if kind == "azar":
            data = rng.integers(0, 256, real, dtype=np.uint8)
        elif kind == "ff":
            data = np.full(real, 0xff, np.uint8)
        elif kind == "aa":
            data = np.tile(np.array([0xaa, 0x55], np.uint8), real // 2)
        elif kind == "rayas":
            data = np.tile(np.array([0xff, 0xff, 0x00, 0x00], np.uint8), real // 4)
            flips = rng.integers(0, real * 8, real * 8 // 512)
            np.bitwise_xor.at(data, flips >> 3, (1 << (flips & 7)).astype(np.uint8))
        else:
            sys.exit(f"no hay clase {kind}: azar, ff, rayas o aa")
        out[at] = data.tobytes() * (size // real)
    return out


VIDEO = (0x05C00000, 0x05C80000, 0x05E00000, 0x05F00000)


def at_start(zones: dict, build: pathlib.Path, video: bool = True) -> dict:
    """De una imagen entera, lo que se puede poner en el instante en que empieza el programa de ese disco."""
    info = json.loads((build / "build.json").read_text(encoding="utf-8"))
    loaded = 0x06004000 + (info["disco"]["archivos"]["A.BIN"]["bytes"] + 15 & ~15)
    out = {}
    for at, data in zones.items():
        if at == 0x05A00000 or at in VIDEO and not video:
            continue
        if at == 0x06000000:
            out[loaded] = data[loaded - at:]
        else:
            out[at] = data
    return out


def overlay(under: dict | None, over: dict | None) -> dict:
    """Lo que había en cada zona entera después de poner una imagen y, encima, otra que puede llevar trozos (--start)."""
    out = {at: bytearray(data) for at, data in (under or {}).items()}
    known = {at: np.ones(len(data), bool) for at, data in out.items()}
    for at, data in (over or {}).items():
        zone = next((z for _, z, size in ZONES if z <= at < z + size), None)
        if zone is None:
            sys.exit(f"la imagen lleva un trozo que no es de ninguna zona: {at:08X}")
        if zone not in out:
            size = next(s for _, z, s in ZONES if z == zone)
            out[zone], known[zone] = bytearray(size), np.zeros(size, bool)
        out[zone][at - zone:at - zone + len(data)] = data
        known[zone][at - zone:at - zone + len(data)] = True
    return {at: (bytes(data), known[at]) for at, data in out.items()}


def compare(a: dict, b: dict, image: dict | None) -> list:
    """Zona por zona, los bytes distintos entre dos memorias enteras. image: lo que se puso en la segunda (overlay): de los
    distintos, cuántos siguen como se pusieron y cuántos tienen otro valor."""
    rows = []
    for at in a:
        if at not in b:
            continue
        x, y = np.frombuffer(a[at], np.uint8), np.frombuffer(b[at], np.uint8)
        differ = x != y
        row = dict(zona=NAMES.get(at, f"{at:08X}"), bytes=int(x.size), distintos=int(differ.sum()))
        if image is not None:
            if at in image:
                data, known = image[at] if isinstance(image[at], tuple) else (image[at], np.ones(x.size, bool))
                z = np.frombuffer(data, np.uint8)
                row["siguen_como_se_pusieron"] = int((differ & known & (y == z)).sum())
                row["escritos_con_otro_valor"] = int((differ & ~(known & (y == z))).sum())
            else:
                row["siguen_como_se_pusieron"], row["escritos_con_otro_valor"] = 0, row["distintos"]
        rows.append(row)
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", nargs="*")
    ap.add_argument("--info", action="store_true")
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--image", type=pathlib.Path)
    ap.add_argument("--start", type=pathlib.Path)
    ap.add_argument("--no-video", action="store_true")
    a = ap.parse_args(argv)
    if a.info:
        for name in a.what:
            zones = read(pathlib.Path(name))
            print(name, hashlib.sha256(pathlib.Path(name).read_bytes()).hexdigest()[:16])
            for at, data in zones.items():
                d = np.frombuffer(data, np.uint8)
                name = next((n for n, z, size in ZONES if z <= at < z + size), "?")
                print(f"  {at:08X} {name:15} {len(data):8} bytes, {int((d == 0).sum()):8} a cero, {int((d == 0xff).sum()):8} a FF")
        return 0
    if a.compare:
        if len(a.what) != 2:
            ap.error("--compare A B")
        for row in compare(read(pathlib.Path(a.what[0])), read(pathlib.Path(a.what[1])), overlay(read(a.image), None) if a.image else None):
            print(row)
        return 0
    if len(a.what) != 2:
        ap.error("CLASE[:SEMILLA] SALIDA")
    kind, _, seed = a.what[0].partition(":")
    zones = read(pathlib.Path(seed)) if kind == "de" else make(kind, int(seed or 1))
    if a.start:
        zones = at_start(zones, a.start, not a.no_video)
    write(pathlib.Path(a.what[1]), zones)
    print(a.what[1], sum(len(d) for d in zones.values()), "bytes", hashlib.sha256(pathlib.Path(a.what[1]).read_bytes()).hexdigest()[:16])
    return 0


if __name__ == "__main__":
    sys.exit(main())
