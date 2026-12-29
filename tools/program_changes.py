#!/usr/bin/env python3
"""El programa de la versión de Saturn: el volcado de la base con los cambios de translator/changes.txt.

uso: program_changes.py [--dumps work/dumps/batcir] [--out work/dumps/batcir-cambios]
     program_changes.py --check         sale con 1 si lo escrito no sale de la lista y del volcado que hay ahora

La lista dice por qué hace falta cada cambio. Aquí se comprueba, antes de escribir nada, que en cada dirección está la
instrucción que la lista espera, que la nueva es también una sola instrucción y que ocupa lo mismo.

Escribe opcodes.bin (la vista de código), merged.bin (las dos vistas juntas, de la fase 0), program.bin (la vista de
datos) y codemask.bin, como los de tools/dump, y receipt.json. En program.bin solo cambia un byte: el $C8, que en las
voces hace de byte de región, empieza valiendo lo mismo que el $C0. Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

import capstone

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import translate  # noqa: E402

LIST = ROOT / "translator" / "changes.txt"
REGION_AT, VOICES_AT = 0xC0, 0xC8               # los mismos de runtime/bc_machine.h
FILES = ("opcodes.bin", "merged.bin", "program.bin", "codemask.bin")


def changes(path: pathlib.Path = LIST) -> list[tuple[int, bytes, bytes]]:
    out = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        t = line.split("#")[0].split()
        if not t:
            continue
        if len(t) != 3:
            sys.exit(f"{path.name}, línea {n}: dirección, lo de la placa y lo nuevo")
        out.append((int(t[0], 16), bytes.fromhex(t[1]), bytes.fromhex(t[2])))
    return out


def one_instruction(md, code: bytes, at: int) -> bool:
    ins = next(md.disasm(code + bytes(8), at, 1), None)
    return ins is not None and ins.size == len(code)


def make(dumps: pathlib.Path, out: pathlib.Path) -> int:
    md = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_M68K_000 | capstone.CS_MODE_BIG_ENDIAN)
    opcodes, merged, program = (bytearray((dumps / n).read_bytes()) for n in FILES[:3])
    done = set()
    for at, old, new in changes():
        where = range(at, at + len(old))
        if len(old) != len(new) or not one_instruction(md, old, at) or not one_instruction(md, new, at):
            sys.exit(f"{at:06x}: tiene que ser una instrucción por otra del mismo largo")
        if opcodes[at:at + len(old)] != old or merged[at:at + len(old)] != old:
            sys.exit(f"{at:06x}: ahí no está la instrucción que dice la lista")
        if done & set(where):
            sys.exit(f"{at:06x}: dos cambios se pisan")
        done |= set(where)
        opcodes[at:at + len(new)] = merged[at:at + len(new)] = new
    if program[VOICES_AT] or merged[VOICES_AT]:
        sys.exit(f"el byte {VOICES_AT:x} no está libre")
    program[VOICES_AT] = merged[VOICES_AT] = program[REGION_AT]
    out.mkdir(parents=True, exist_ok=True)
    (out / "receipt.json").unlink(missing_ok=True)
    for name, data in zip(FILES, (opcodes, merged, program, (dumps / FILES[3]).read_bytes())):
        (out / name).write_bytes(data)
    translate.write_receipt(out, "programa", dict(cambios=len(changes())), {},
                            [LIST, pathlib.Path(__file__)] + [dumps / n for n in FILES], list(FILES))
    print(f"{translate.rel(out)}: {len(changes())} instrucciones cambiadas ({len(done)} bytes)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dumps", type=pathlib.Path, default=translate.BASE)
    ap.add_argument("--out", type=pathlib.Path, default=translate.CHANGED)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    if a.check:
        bad = translate.check(a.out)
        print("\n".join(f"NO AL DÍA: {b}" for b in bad) or f"al día: {translate.rel(a.out)}")
        return 1 if bad else 0
    return make(a.dumps, a.out)


if __name__ == "__main__":
    sys.exit(main())
