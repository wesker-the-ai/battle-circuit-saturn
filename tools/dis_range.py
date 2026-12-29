#!/usr/bin/env python3
"""Desensambla un tramo del programa (vista de cÃ³digo descifrado) con capstone.

uso: dis_range.py [--image work/dumps/batcir/opcodes.bin] [--counts exec.txt] DESDE [HASTA | +N]
DESDE y HASTA en hex; +N = N instrucciones. Con --counts aÃ±ade las lecturas de cÃ³digo del censo de ejecuciÃ³n.
"""
from __future__ import annotations

import argparse
import pathlib
import sys

import capstone


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", type=pathlib.Path, default=pathlib.Path("work/dumps/batcir/opcodes.bin"))
    ap.add_argument("--counts", type=pathlib.Path)
    ap.add_argument("start")
    ap.add_argument("end", nargs="?", default="+24")
    a = ap.parse_args(argv)
    rom = a.image.read_bytes()
    counts = {}
    if a.counts:
        for line in a.counts.read_text().splitlines():
            pc, n = line.split()
            counts[int(pc, 16)] = int(n)
    md = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_M68K_000 | capstone.CS_MODE_BIG_ENDIAN)
    pc = int(a.start, 16)
    limit = int(a.end[1:]) if a.end.startswith("+") else None
    end = None if limit is not None else int(a.end, 16)
    n = 0
    while (limit is None or n < limit) and (end is None or pc < end):
        ins = next(md.disasm(rom[pc:pc + 12], pc, 1), None)
        raw = rom[pc:pc + (ins.size if ins else 2)].hex()
        tail = f"  ; {counts[pc]}" if pc in counts else ""
        if ins is None:
            print(f"{pc:06x}  {raw:<20} dc.w{tail}")
            pc += 2
        else:
            print(f"{pc:06x}  {raw:<20} {ins.mnemonic} {ins.op_str}{tail}")
            pc += ins.size
        n += 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
