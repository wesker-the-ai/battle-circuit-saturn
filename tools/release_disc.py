#!/usr/bin/env python3
"""El disco en su forma final, para grabarlo o meterlo en un lector de tarjetas (fase 4).

uso: release_disc.py --build work/saturn/NOMBRE [--title "Battle Circuit (v0.4.1)"] [--out work/disco] [--check]

NOMBRE es un disco de tools/build_saturn.py. Los suyos sirven para el emulador: los datos van en sectores de 2.048 bytes
(.iso) y la música se nombra donde esté. En --out sale el mismo disco como los de The Punisher, que son los que se han
probado en una consola, con los nombres y el reparto de Redump:
  TITULO.cue                   el índice, con CR LF
  TITULO (Track 01).bin        los datos, MODE1/2352: cada sector con su sincronismo, su cabecera (la hora, de su número más
                               150, y el modo), su EDC y su ECC (ECMA-130, 14 y anexo A)
  TITULO (Track 02).bin ...    la música, cada pista con sus dos segundos de silencio delante (INDEX 00 y 01)
Y un LEEME.txt con las sumas, para saber si una copia está bien.

Al acabar lo lee todo otra vez y lo comprueba: los datos son los del .iso; las ecuaciones de la corrección de errores dan
cero (que es como lo mira un lector, no la misma cuenta con la que se ha hecho); las pistas son las de la construcción; y
los archivos del disco están donde dice su directorio. Con --check solo comprueba uno ya hecho.

Lleva contenido del juego: es para uso propio y no se reparte.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import shutil
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA, RAW, STEP = 2048, 2352, 4096                  # bytes de datos y del sector entero; sectores de cada tanda
SYNC = bytes([0] + [255] * 10 + [0])


def tables() -> tuple:
    edc = np.zeros(256, dtype=np.uint32)
    for i in range(256):
        v = i
        for _ in range(8):
            v = (v >> 1) ^ (0xD8018001 if v & 1 else 0)
        edc[i] = v
    log, exp = np.zeros(256, dtype=np.int32), np.zeros(512, dtype=np.uint8)       # GF(256), x^8 + x^4 + x^3 + x^2 + 1
    v = 1
    for i in range(255):
        exp[i] = exp[i + 255] = v
        log[v] = i
        v = (v << 1) ^ (0x11D if v & 0x80 else 0)
    return edc, log, exp


EDC, LOG, EXP = tables()


def times(a: np.ndarray, power: int) -> np.ndarray:
    """a por x^power en GF(256)."""
    return np.where(a == 0, 0, EXP[(LOG[a] + power) % 255]).astype(np.uint8)


# Las palabras del código corrector: cada una, la lista de posiciones de sus bytes dentro del sector, los dos últimos de
# paridad. P: 86 columnas de 24 más 2; Q: 52 diagonales de 43 más 2.
P_WORDS = [[12 + 86 * k + c for k in range(24)] + [0x81C + c, 0x81C + 86 + c] for c in range(86)]
Q_WORDS = [[12 + ((c >> 1) * 86 + (c & 1) + 88 * k) % 2236 for k in range(43)] + [0x8C8 + c, 0x8C8 + 52 + c] for c in range(52)]


def checksum(sectors: np.ndarray) -> np.ndarray:
    value = np.zeros(sectors.shape[0], dtype=np.uint32)
    for i in range(16 + DATA):
        value = (value >> 8) ^ EDC[(value ^ sectors[:, i]) & 255]
    return value


def encode(first: int, data: np.ndarray) -> np.ndarray:
    """Sectores enteros a partir de sus 2.048 bytes; first, el número del primero."""
    n = data.shape[0]
    s = np.zeros((n, RAW), dtype=np.uint8)
    s[:, :12] = np.frombuffer(SYNC, np.uint8)
    at = np.arange(first, first + n) + 150
    for k, v in enumerate((at // 4500, at // 75 % 60, at % 75)):
        s[:, 12 + k] = (v // 10 << 4) | v % 10
    s[:, 15] = 1
    s[:, 16:16 + DATA] = data
    s[:, 2064:2068] = checksum(s).astype("<u4").view(np.uint8).reshape(n, 4)
    for words in (P_WORDS, Q_WORDS):                # la Q cubre también a la P
        for word in words:
            total, weighted = np.zeros(n, np.uint8), np.zeros(n, np.uint8)
            for k, position in enumerate(word[:-2]):
                total ^= s[:, position]
                weighted ^= times(s[:, position], len(word) - 1 - k)
            # p0 + p1 = total y x·p0 + p1 = weighted, así que p0 = (total + weighted) / (x + 1)
            s[:, word[-2]] = times(total ^ weighted, 255 - int(LOG[3]))
            s[:, word[-1]] = total ^ s[:, word[-2]]
    return s


def faults(first: int, s: np.ndarray) -> list:
    """Lo que tiene mal cada sector, visto como lo ve un lector."""
    n, bad = s.shape[0], []
    if (s[:, :12] != np.frombuffer(SYNC, np.uint8)).any():
        bad.append("sincronismo")
    clock = sum(((s[:, 12 + k] >> 4).astype(int) * 10 + (s[:, 12 + k] & 15)) * w for k, w in enumerate((4500, 75, 1)))
    if (clock - 150 != np.arange(first, first + n)).any() or (s[:, 15] != 1).any():
        bad.append("cabecera")
    if (checksum(s) != s[:, 2064:2068].copy().view("<u4").reshape(n)).any():
        bad.append("EDC")
    if s[:, 2068:2076].any():
        bad.append("ceros")
    for name, words in (("P", P_WORDS), ("Q", Q_WORDS)):
        for word in words:
            total, weighted = np.zeros(n, np.uint8), np.zeros(n, np.uint8)
            for position in word:                   # por Horner: la palabra, evaluada en 1 y en x, tiene que dar cero
                total ^= s[:, position]
                weighted = times(weighted, 1) ^ s[:, position]
            if total.any() or weighted.any():
                bad.append(f"ECC {name}")
                break
    return bad


def sha(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 22):
            h.update(block)
    return h.hexdigest()


def tracks_of(cue: pathlib.Path) -> list:
    """(archivo, pista, clase, índices) de cada pista de un .cue."""
    out = []
    for m in re.finditer(r'FILE "([^"]+)" BINARY\s+TRACK (\d+) (\S+)((?:\s+INDEX \d+ \d+:\d+:\d+)*)', cue.read_text(encoding="ascii")):
        index = {int(a): int(b) * 4500 + int(c) * 75 + int(d) for a, b, c, d in re.findall(r"INDEX (\d+) (\d+):(\d+):(\d+)", m[4])}
        out.append((cue.parent / m[1], int(m[2]), m[3], index))
    return out


def files_of(image: bytes) -> list:
    """Los archivos del directorio raíz de una imagen ISO 9660: nombre, sector y bytes."""
    volume = image[16 * DATA:17 * DATA]
    if volume[:6] != b"\x01CD001":
        sys.exit("el .iso no tiene un volumen ISO 9660")
    at, size = int.from_bytes(volume[158:162], "little") * DATA, int.from_bytes(volume[166:170], "little")
    block, out, i = image[at:at + size], [], 0
    while i < size:
        length = block[i]
        if not length:
            i = (i // DATA + 1) * DATA
            continue
        name = block[i + 33:i + 33 + block[i + 32]]
        if name not in (b"\0", b"\1"):
            out.append((name.decode("ascii").split(";")[0], int.from_bytes(block[i + 2:i + 6], "little"), int.from_bytes(block[i + 10:i + 14], "little")))
        i += length
    return out


def check(source: list, target: pathlib.Path, build: pathlib.Path) -> dict:
    made, image = tracks_of(target), source[0][0].read_bytes()
    if b"\r\n" not in target.read_bytes() or b"\n" in target.read_bytes().replace(b"\r\n", b""):
        sys.exit("el .cue no va con CR LF")
    if [(t, "AUDIO" if k == "AUDIO" else "DATOS") for _, t, k, _ in made] != [(t, "AUDIO" if k == "AUDIO" else "DATOS") for _, t, k, _ in source]:
        sys.exit("las pistas no son las de la construcción")
    raw = np.fromfile(made[0][0], np.uint8)
    if made[0][2] != "MODE1/2352" or raw.size % RAW or raw.size // RAW != len(image) // DATA:
        sys.exit("la pista de datos no mide lo que tiene que medir")
    raw, want = raw.reshape(-1, RAW), np.frombuffer(image, np.uint8).reshape(-1, DATA)
    for first in range(0, len(raw), STEP):
        bad = faults(first, raw[first:first + STEP])
        if (raw[first:first + STEP, 16:16 + DATA] != want[first:first + STEP]).any():
            bad.append("datos")
        if bad:
            sys.exit(f"pista 1, sectores desde el {first}: mal {', '.join(bad)}")
    inside = raw[:, 16:16 + DATA].tobytes()
    names = {}
    for name, sector, size in files_of(inside):
        names[name] = size
        original = build / "cd" / name
        if original.exists() and inside[sector * DATA:sector * DATA + size] != original.read_bytes():
            sys.exit(f"{name}: en el disco no es el de la construcción")
    sums = {made[0][0].name: sha(made[0][0])}
    for (old, track, _, index), (new, _, _, now) in zip(source[1:], made[1:]):
        if index != now or index.get(1, 0) - index.get(0, 0) != 150:
            sys.exit(f"pista {track}: los dos segundos de silencio no están donde tienen que estar")
        if old.stat().st_size != new.stat().st_size or new.stat().st_size % RAW:
            sys.exit(f"pista {track}: no mide lo mismo")
        with new.open("rb") as f:
            if any(f.read(150 * RAW)):
                sys.exit(f"pista {track}: los dos segundos de delante no son silencio")
        sums[new.name] = sha(new)
        if sums[new.name] != sha(old):
            sys.exit(f"pista {track}: no es la de la construcción")
    return dict(archivos=names, sumas=sums, sectores_de_datos=len(raw))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True, type=pathlib.Path)
    ap.add_argument("--title", default="Battle Circuit (v0.4.1)")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "disco")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    build = a.build.resolve()
    source = tracks_of(build / f"{build.name}.cue")
    if not source or source[0][2] != "MODE1/2048" or any(k != "AUDIO" for _, _, k, _ in source[1:]):
        sys.exit(f"{build.name}.cue no es de los de tools/build_saturn.py")
    a.out.mkdir(parents=True, exist_ok=True)
    cue = a.out / f"{a.title}.cue"
    if not a.check:
        names = [f"{a.title} (Track {t:02d}).bin" for _, t, _, _ in source]
        text = f'FILE "{names[0]}" BINARY\r\n  TRACK 01 MODE1/2352\r\n    INDEX 01 00:00:00\r\n'
        data = np.fromfile(source[0][0], np.uint8).reshape(-1, DATA)
        with (a.out / names[0]).open("wb") as f:
            for first in range(0, len(data), STEP):
                f.write(encode(first, data[first:first + STEP]).tobytes())
        for (old, track, _, index), name in zip(source[1:], names[1:]):
            shutil.copyfile(old, a.out / name)
            text += f'FILE "{name}" BINARY\r\n  TRACK {track:02d} AUDIO\r\n'
            text += "".join(f"    INDEX {k:02d} {v // 4500:02d}:{v // 75 % 60:02d}:{v % 75:02d}\r\n" for k, v in sorted(index.items()))
        cue.write_bytes(text.encode("ascii"))
    got = check(source, cue, build)
    total = sum(p.stat().st_size for p, _, _, _ in tracks_of(cue))
    info = json.loads((build / "build.json").read_text(encoding="utf-8"))
    if not a.check:
        note = [f"{a.title}: hecho con {build.name} (tools/release_disc.py). Uso propio: lleva contenido del juego.", "",
                f"Se abre o se graba con {cue.name}. {len(source)} pistas, {total:,} bytes, {total / RAW / 75 / 60:.1f} minutos.".replace(",", "."),
                "Hace falta el cartucho de ampliación de RAM de 4 MB.", "", "SHA-256:", f"{sha(cue)}  {cue.name}"]
        note += [f"{v}  {k}" for k, v in got["sumas"].items()]
        (a.out / "LEEME.txt").write_bytes("\r\n".join(note + [""]).encode("utf-8"))
    print(json.dumps(dict(disco=str(cue), pistas=len(source), bytes=total, minutos=round(total / RAW / 75 / 60, 1), cabecera=info.get("cabecera"),
                          datos_sha256=got["sumas"][tracks_of(cue)[0][0].name], sectores_de_datos=got["sectores_de_datos"],
                          archivos=got["archivos"], comprobado=True), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
