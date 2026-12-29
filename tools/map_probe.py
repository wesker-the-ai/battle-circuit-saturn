#!/usr/bin/env python3
"""Explica cómo ha entrado una dirección en el mapa estático y si se ha ejecutado en MAME.

uso: map_probe.py --cfg CFG.json [--runs work/mame/A/exec work/mame/B/exec ...] [--before N] [--after N] ADDR [ADDR ...]

Para cada dirección (hex): la entrada del mapa que la contiene y de dónde sale esa entrada (vector, raíz puesta a
mano o vista en MAME, barrido, destino de llamada o de salto), quién la referencia de forma directa, cuántas veces
se ha ejecutado en las grabaciones dadas y el desensamblado de alrededor (* = ejecutada, . = en el mapa, ? = fuera
del mapa). No modifica nada.
"""
from __future__ import annotations

import argparse
import bisect
import json
import pathlib
import re
import sys

import capstone

MD = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_M68K_000 | capstone.CS_MODE_BIG_ENDIAN)
DIRECT = re.compile(r"\$([0-9a-f]+)(\.[lw]|\(pc\))?$")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", required=True, type=pathlib.Path)
    ap.add_argument("--opcodes", type=pathlib.Path, default=pathlib.Path("work/dumps/batcir/opcodes.bin"))
    ap.add_argument("--codemask", type=pathlib.Path, default=pathlib.Path("work/dumps/batcir/codemask.bin"))
    ap.add_argument("--roots", type=pathlib.Path, default=pathlib.Path("translator/roots.txt"))
    ap.add_argument("--runs", nargs="*", type=pathlib.Path, default=[])
    ap.add_argument("--before", type=int, default=6)
    ap.add_argument("--after", type=int, default=5)
    ap.add_argument("addr", nargs="+")
    a = ap.parse_args(argv)
    rom = a.opcodes.read_bytes()
    mask = a.codemask.read_bytes()
    d = json.loads(a.cfg.read_text())
    seen = {int(k, 16): v for k, v in d["seen"].items()}
    funcs = sorted(d["funcs"])
    kinds = {int(k, 16): v for k, v in d.get("roots", {}).items()}
    manual = {int(x, 16) for x in a.roots.read_text().split()} if a.roots.exists() else set()
    counts: dict[int, int] = {}
    for run in a.runs:
        for line in (run / "exec-final.txt").read_text().splitlines():
            pc, n = line.split()
            counts[int(pc, 16)] = counts.get(int(pc, 16), 0) + int(n)
    order = sorted(seen)
    # referencias directas: quién salta o llama a cada dirección
    refs: dict[int, list[tuple[int, str]]] = {}
    for addr in order:
        i = next(MD.disasm(rom[addr:addr + 12], addr, 1), None)
        if i is None:
            continue
        m = i.mnemonic.split(".")[0]
        if m in ("jsr", "bsr", "jmp", "bra") or (m[0] == "b" and len(m) == 3) or m.startswith("db"):
            last = i.op_str.replace(" ", "").split(",")[-1]
            mm = DIRECT.match(last)
            if mm:
                refs.setdefault(int(mm[1], 16), []).append((addr, m))
    tables = {int(k, 16): v for k, v in d["tables"].items()}
    in_table: dict[int, list[int]] = {}
    for t, dests in tables.items():
        for x in dests:
            in_table.setdefault(x, []).append(t)

    def mark(addr):
        return "*" if counts.get(addr) else "." if addr in seen else "?"

    def origin(entry):
        out = []
        if entry in kinds:
            out.append(kinds[entry] + (" (vista en MAME o puesta a mano)" if kinds[entry] == "extra" else ""))
        elif entry in manual:
            out.append("extra")
        for src, m in refs.get(entry, [])[:4]:
            out.append(f"{m} desde {src:x}{mark(src)}")
        if len(refs.get(entry, [])) > 4:
            out.append(f"y {len(refs[entry]) - 4} más")
        for t in in_table.get(entry, [])[:3]:
            out.append(f"tabla {t:x}")
        return "; ".join(out) or "sin referencia directa (¿cae desde arriba?)"

    for text in a.addr:
        addr = int(text, 16)
        k = bisect.bisect_right(funcs, addr) - 1
        entry = funcs[k] if k >= 0 else None
        print(f"== {addr:x}: {'en el mapa' if addr in seen else 'FUERA del mapa'}; ejecutada {counts.get(addr, 0)} veces; "
              f"cifrada {'sí' if mask[addr >> 1] == 1 else 'NO'}")
        if entry is not None:
            body = [x for x in order[bisect.bisect_left(order, entry):bisect.bisect_right(order, addr)]]
            ex = sum(1 for x in body if counts.get(x))
            print(f"   entrada {entry:x} ({origin(entry)}); de la entrada hasta aquí {len(body)} instrucciones, {ex} ejecutadas")
        if addr in refs or addr in in_table:
            print(f"   referencias a la propia dirección: {origin(addr)}")
        # ventana alrededor, siguiendo el mapa hacia atrás
        pos = bisect.bisect_left(order, addr)
        start = order[max(0, pos - a.before)] if order else addr
        if addr - start > 16 * a.before:
            start = addr
        p, n = start, 0
        while n < a.before + a.after + 1 and p < len(rom):
            i = next(MD.disasm(rom[p:p + 12], p, 1), None)
            if i is None:
                print(f"   {'>' if p == addr else ' '}{mark(p)} {p:06x}  {rom[p:p + 2].hex()}       (no se descodifica)")
                p += 2
            else:
                enc = "" if all(mask[q >> 1] == 1 for q in range(p, p + i.size, 2)) else "   <- palabras sin cifrar"
                print(f"   {'>' if p == addr else ' '}{mark(p)} {p:06x}  {rom[p:p + i.size].hex():<20} {i.mnemonic} {i.op_str}{enc}")
                p += i.size
            n += 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
