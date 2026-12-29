#!/usr/bin/env python3
"""Huecos de la imagen del programa: bloques que son solo instrucciones y que nadie lee como dato.

uso: code_holes.py [--map f2-5] [--build f2-5-n900x] [--jobs 5] [--reuse] [--out work/saturn/image/huecos.json]

El cartucho de 4 MB lo llenan la imagen del programa y el código traducido frío. Para que quepan más casillas de
objeto hay que vaciar parte de la imagen, y lo único que se puede vaciar sin que cambie lo que el juego lee son
los bytes que solo son instrucciones del 68000:

  - el código traducido no lee instrucciones: lee datos (por la tabla de páginas) y tablas relativas a PC;
  - el intérprete sí las lee, pero mira un mapa antes de cada instrucción (runtime/bc_fix.h): si el bloque no
    está, se trae del disco. Cuesta una pausa, no un dato equivocado;
  - una lectura de datos que caiga en una instrucción ya da hoy un valor que no es el de la placa (la imagen lleva
    ahí la vista de código): eso lo vigila la ejecución libre del PC, y vaciar el bloque no lo empeora.

Un bloque de 64 bytes es candidato a hueco si todos sus bytes son de instrucciones del mapa y ninguno se ha leído
como dato ni relativo a PC en ningún censo. De los candidatos se quedan en el cartucho (residentes) los que el
intérprete ha ejecutado en alguna grabación: los demás son huecos.

Aquí se mide: cuánto código pasa por el intérprete en cada grabación, cuántos bloques quedan libres, en tramos de
qué largo, y cuántos bloques nuevos traería una partida que no está en el censo (cada grabación contra las otras).

Pasa la ejecución libre del PC con --interp-census en las diez grabaciones (con --reuse usa lo que dejó la vez
anterior). La construcción tiene que llevar la misma lista de funciones traducidas que la consola.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import re
import subprocess
import sys

import capstone
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
LENGTHS = {"f3-attract": 11940, "f3-1p-s11": 89940, "f3-2p-s12": 89940, "f3-2p-s14": 89940, "f3-2p-s24": 219940,
           "f3-4p-s23": 219940, "f3-as-s2": 35940, "f3-es-s2": 35940, "f3-jp-s2": 35940, "f3-pt-s2": 35940}
BLOCK = 64
LONGEST = 10
SECTOR = 2048


def census_run(build: str, capture: str, reuse: bool) -> pathlib.Path:
    out = ROOT / "work" / "free" / build / f"{capture}-huecos"
    if reuse and (out / "interp.bin").exists() and (out / "rom.bin").exists():
        return out
    out.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([PY, "-B", str(ROOT / "tools" / "free_run.py"), "--build", build, "--from-capture", capture,
                        "--stop", str(LENGTHS[capture]), "--tag", f"{capture}-huecos", "--show", "0",
                        "--interp-census", str(out / "interp.bin")], capture_output=True, text=True, errors="replace")
    if not (out / "interp.bin").exists():
        sys.exit(f"{capture}: la ejecución libre no ha dejado el censo del intérprete\n{r.stdout[-600:]}{r.stderr[-600:]}")
    return out


def instruction_bytes(lifted: pathlib.Path, opcodes: bytes) -> tuple[np.ndarray, dict]:
    """Bytes de instrucción de las funciones del mapa (como tools/saturn_image.py) y el largo de cada instrucción."""
    md = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_M68K_000 | capstone.CS_MODE_BIG_ENDIAN)
    mark = re.compile(r"P\(0x([0-9a-f]+)u\);")
    code = np.zeros(len(opcodes), bool)
    sizes = {}
    with open(lifted, encoding="utf-8") as f:
        for line in f:
            for m in mark.finditer(line):
                at = int(m[1], 16)
                if at not in sizes:
                    ins = next(md.disasm(opcodes[at:at + 12], at, 1), None)
                    sizes[at] = ins.size if ins else 2
                code[at:at + sizes[at]] = True
    return code, sizes


def run_lengths(mask: np.ndarray) -> np.ndarray:
    edge = np.diff(np.concatenate(([0], mask.astype(np.int8), [0])))
    return np.flatnonzero(edge == -1) - np.flatnonzero(edge == 1)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", default="f2-5")
    ap.add_argument("--build", default="f2-5-n900x")
    ap.add_argument("--image", type=pathlib.Path, default=ROOT / "work" / "saturn" / "image")
    ap.add_argument("--dumps", type=pathlib.Path, default=ROOT / "work" / "dumps" / "batcir")
    ap.add_argument("--jobs", type=int, default=5)
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "saturn" / "image" / "huecos.json")
    a = ap.parse_args(argv)
    info = json.loads((a.image / "image.json").read_text(encoding="utf-8"))
    n = info["bytes"]
    opcodes = (a.dumps / "opcodes.bin").read_bytes()
    code, sizes = instruction_bytes(ROOT / "work" / "lift" / f"{a.map}-host" / "lifted_mem.c", opcodes[:n])
    captures = list(LENGTHS)
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        folders = dict(zip(captures, pool.map(lambda c: census_run(a.build, c, a.reuse), captures)))

    # Lo leído como dato o relativo a PC: los censos con los que se hizo la imagen y los de estas ejecuciones.
    seen = np.zeros(0x400000, np.uint8)
    for f in [ROOT / "work" / ("host/" + a.map if c.startswith("runs/") else "free") / c / "rom.bin" for c in info["censos"]]:
        seen |= np.frombuffer(f.read_bytes(), np.uint8)
    for folder in folders.values():
        seen |= np.frombuffer((folder / "rom.bin").read_bytes(), np.uint8)
    seen = seen[:n]
    as_data, as_code = (seen & 1) > 0, (seen & 2) > 0
    two = [int(x, 16) for x in info["paginas_con_dos_vistas"]]
    for page in two:                       # ahí los datos se leen de su copia: la imagen del cartucho es toda de código
        as_data[page << 16:(page + 1) << 16] = False
    blocks = n // BLOCK
    candidate = (code & ~as_data & ~as_code).reshape(blocks, BLOCK).all(axis=1)

    # Lo que ejecuta el intérprete en cada grabación: bloques que toca cada instrucción, de su primer byte al último.
    ran = {}
    executed_bytes = {}
    for capture, folder in folders.items():
        count = np.fromfile(folder / "interp.bin", dtype="<u4")
        at = np.flatnonzero(count) * 2
        at = at[at < n]
        touched = np.zeros(blocks, bool)
        bytes_run = np.zeros(n, bool)
        for x in at.tolist():
            size = sizes.get(x)
            if size is None:
                size = LONGEST                         # una instrucción fuera del mapa: lo más largo
            touched[x // BLOCK:(x + size - 1) // BLOCK + 1] = True
            bytes_run[x:x + size] = True
        ran[capture] = touched
        executed_bytes[capture] = int(bytes_run.sum())
    everyone = np.any(list(ran.values()), axis=0)
    resident = candidate & everyone
    holes = candidate & ~everyone
    lengths = run_lengths(holes) * BLOCK
    sectors = n // SECTOR

    def per_sector(mask):
        return mask.reshape(sectors, SECTOR // BLOCK)

    # Una partida fuera del censo: lo que cada grabación ejecuta en bloques que serían hueco con las otras nueve.
    alone = {}
    for capture in captures:
        others = np.any([ran[c] for c in captures if c != capture], axis=0)
        new = candidate & ran[capture] & ~others
        alone[capture] = dict(bloques=int(new.sum()), sectores=int(per_sector(new).any(axis=1).sum()))
    # Con residencia por sectores enteros: se quedan los sectores con algún bloque ejecutado.
    by_sector = per_sector(everyone).any(axis=1)
    holes_by_sector = candidate & ~np.repeat(by_sector, SECTOR // BLOCK)
    alone_sector = {}
    for capture in captures:
        others = per_sector(np.any([ran[c] for c in captures if c != capture], axis=0)).any(axis=1)
        mine = per_sector(candidate & ran[capture]).any(axis=1)
        alone_sector[capture] = int((mine & ~others).sum())
    usable = lambda sizes_, least: int(sizes_[sizes_ >= least].sum())
    lengths_s = run_lengths(holes_by_sector) * BLOCK
    result = dict(
        construccion=a.build, imagen_bytes=n, bloque=BLOCK,
        bytes_de_instruccion=int(code.sum()),
        de_ellos_leidos_como_dato_o_relativos_a_pc=int((code & (as_data | as_code)).sum()),
        bloques_solo_de_instrucciones=int(candidate.sum()), bytes_en_ellos=int(candidate.sum()) * BLOCK,
        interprete=dict(bytes_ejecutados_por_grabacion=executed_bytes,
                        bloques_candidatos_ejecutados=int(resident.sum()), bytes=int(resident.sum()) * BLOCK),
        huecos=dict(bloques=int(holes.sum()), bytes=int(holes.sum()) * BLOCK, tramos=int(len(lengths)),
                    tramo_mas_largo=int(lengths.max()) if len(lengths) else 0,
                    bytes_en_tramos_de_al_menos={str(k): usable(lengths, k) for k in (64, 128, 192, 256, 512, 1024, 2048, 4096)}),
        huecos_con_residencia_por_sectores=dict(bytes=int(holes_by_sector.sum()) * BLOCK, tramos=int(len(lengths_s)),
                                                bytes_en_tramos_de_al_menos={str(k): usable(lengths_s, k) for k in (64, 128, 192, 256, 512, 1024, 2048, 4096)}),
        una_partida_fuera_del_censo=dict(por_bloques=alone, sectores_nuevos_con_residencia_por_sectores=alone_sector))
    a.out.write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    np.save(a.out.with_suffix(".npy"), np.stack([candidate, everyone, holes]))
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
