#!/usr/bin/env python3
"""Imagen ISO 9660 mínima para un disco de pruebas de Saturn (fase 4).

Un solo directorio, nombres 8.3 en mayúsculas, sin pistas de audio. La cabecera de arranque (IP.BIN) ocupa el
principio del disco y el primer archivo, por orden alfabético, tiene que ser A.BIN: es el que carga el arranque.
Lo usa tools/build_saturn.py; los archivos del juego que lleva derivan del ROM, así que la imagen se queda en work/.

Sectores: 0-15 arranque, 16 descriptor del volumen, 17 fin de descriptores, 18 y 19 tablas de rutas, 20 directorio,
21 en adelante los archivos, cada uno en sectores enteros.
"""
from __future__ import annotations

import pathlib
import struct

SECTOR = 2048
FIRST_FILE = 21


def _both16(v: int) -> bytes:
    return struct.pack("<H", v) + struct.pack(">H", v)


def _both32(v: int) -> bytes:
    return struct.pack("<I", v) + struct.pack(">I", v)


def _record(name: bytes, lba: int, size: int, directory: bool = False) -> bytes:
    length = 33 + len(name) + (1 if len(name) % 2 == 0 else 0)
    date = bytes([126, 12, 22, 0, 0, 0, 0])                    # 22/12/2026
    out = (bytes([length, 0]) + _both32(lba) + _both32(size) + date + bytes([2 if directory else 0, 0, 0])
           + _both16(1) + bytes([len(name)]) + name)
    return out.ljust(length, b"\0")


def make_iso(folder: pathlib.Path, ip: pathlib.Path, destination: pathlib.Path, volume: str = "BC_PRUEBA",
             label: str = "BATTLE CIRCUIT SATURN PRUEBA PRIVADA", date: str = "20261222") -> dict:
    files = sorted((p for p in pathlib.Path(folder).iterdir() if p.is_file()), key=lambda p: p.name.upper())
    if not files or files[0].name.upper() != "A.BIN":
        raise SystemExit("el primer archivo del disco tiene que ser A.BIN")
    boot = pathlib.Path(ip).read_bytes()
    if len(boot) > 16 * SECTOR or boot[:16] != b"SEGA SEGASATURN ":
        raise SystemExit("IP.BIN no es una cabecera de arranque de Saturn")
    entries, lba = [], FIRST_FILE
    for f in files:
        name = f.name.upper()
        stem, _, ext = name.partition(".")
        if len(stem) > 8 or len(ext) > 3 or not name.replace(".", "").replace("_", "").isalnum():
            raise SystemExit(f"nombre no válido para el disco: {f.name}")
        data = f.read_bytes()
        entries.append((name.encode("ascii") + b";1", lba, data))
        lba += (len(data) + SECTOR - 1) // SECTOR
    sectors = lba + 150
    image = bytearray(sectors * SECTOR)
    image[:len(boot)] = boot
    root = _record(b"\0", 20, SECTOR, True)
    pvd = bytearray(SECTOR)
    pvd[0:7] = b"\x01CD001\x01"
    pvd[8:40] = b"SEGA SEGASATURN".ljust(32)
    pvd[40:72] = volume.encode("ascii").ljust(32)
    pvd[80:88] = _both32(sectors)
    pvd[120:124] = _both16(1)
    pvd[124:128] = _both16(1)
    pvd[128:132] = _both16(SECTOR)
    pvd[132:140] = _both32(10)
    pvd[140:144] = struct.pack("<I", 18)
    pvd[148:152] = struct.pack(">I", 19)
    pvd[156:156 + len(root)] = root
    for at in (190, 318, 446, 574):
        pvd[at:at + 128] = label.encode("ascii").ljust(128)
    for at in (813, 830, 847, 864):
        pvd[at:at + 17] = date.encode("ascii") + b"00000000\0"
    pvd[881] = 1
    image[16 * SECTOR:17 * SECTOR] = pvd
    image[17 * SECTOR:17 * SECTOR + 7] = b"\xffCD001\x01"
    image[18 * SECTOR:18 * SECTOR + 10] = b"\x01\0" + struct.pack("<IH", 20, 1) + b"\0\0"
    image[19 * SECTOR:19 * SECTOR + 10] = b"\x01\0" + struct.pack(">IH", 20, 1) + b"\0\0"
    listing = root + _record(b"\x01", 20, SECTOR, True)
    for name, start, data in entries:
        listing += _record(name, start, len(data))
        image[start * SECTOR:start * SECTOR + len(data)] = data
    if len(listing) > SECTOR:
        raise SystemExit("demasiados archivos para un directorio de un sector")
    image[20 * SECTOR:20 * SECTOR + len(listing)] = listing
    pathlib.Path(destination).write_bytes(image)
    return dict(sectores=sectors, archivos={name.decode()[:-2]: dict(sector=start, bytes=len(data)) for name, start, data in entries})
