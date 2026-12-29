#!/usr/bin/env python3
"""Resume un mapa estático de código (cfg.json del traductor) y escribe la lista de saltos calculados sin resolver.

uso: static_report.py CFG.json [--opcodes IMG] [--codemask MASK] [--sites SALIDA.txt] [--json SALIDA.json]

Cuenta instrucciones, bytes, funciones (destinos de llamada y destinos de salto aparte), tablas de saltos, saltos
calculados por forma y cuánto del contenido cifrado del ROM queda sin alcanzar.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re
import sys

import capstone

COND = {"beq", "bne", "bcc", "bcs", "bhi", "bls", "bge", "blt", "bgt", "ble", "bpl", "bmi", "bvc", "bvs", "bhs", "blo"}
DIRECT = re.compile(r"\$[0-9a-f]+(\.[lw]|\(pc\))?")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cfg", type=pathlib.Path)
    ap.add_argument("--opcodes", type=pathlib.Path, default=pathlib.Path("work/dumps/batcir/opcodes.bin"))
    ap.add_argument("--codemask", type=pathlib.Path, default=pathlib.Path("work/dumps/batcir/codemask.bin"))
    ap.add_argument("--sites", type=pathlib.Path)
    ap.add_argument("--all-sites", type=pathlib.Path,
                    help="escribe todos los sitios cuyo destino interesa al censo: saltos calculados por registro y "
                         "por tabla, y cada rts")
    ap.add_argument("--json", type=pathlib.Path)
    a = ap.parse_args(argv)
    d = json.loads(a.cfg.read_text())
    rom = a.opcodes.read_bytes()
    mask = a.codemask.read_bytes()
    seen = {int(k, 16): v for k, v in d["seen"].items()}
    funcs = set(d["funcs"])
    md = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_M68K_000 | capstone.CS_MODE_BIG_ENDIAN)
    called, jumped, forms, sites = set(), set(), collections.Counter(), []
    every = []
    mnem = collections.Counter()
    for addr in sorted(seen):
        i = next(md.disasm(rom[addr:addr + 12], addr, 1))
        m = i.mnemonic.split(".")[0]
        mnem[m] += 1
        ops = i.op_str.replace(" ", "")
        if m == "rts":
            every.append(addr)
        if m in ("jsr", "bsr", "jmp"):
            if DIRECT.fullmatch(ops):
                (jumped if m == "jmp" else called).add(int(re.search(r"\$([0-9a-f]+)", ops)[1], 16))
            else:
                form = re.sub(r"\b[ad][0-7]\b", lambda x: x[0][0] + "n", re.sub(r"-?\$[0-9a-f]+", "N", ops))
                forms[f"{m} {form}"] += 1
                every.append(addr)
                if "(pc," not in ops:
                    sites.append(addr)
    covered = bytearray(len(mask))
    for addr, size in seen.items():
        for k in range(addr, addr + size, 2):
            covered[k >> 1] = 1
    cipher = sum(1 for x in mask if x == 1) * 2
    reached = sum(1 for k in range(len(mask)) if mask[k] == 1 and covered[k]) * 2
    out = dict(
        instrucciones=len(seen), bytes=sum(seen.values()), entradas=len(funcs),
        destinos_de_llamada=len(called), destinos_de_salto_directo=len(jumped - called),
        tablas=len(d["tables"]), destinos_en_tablas=sum(len(v) for v in d["tables"].values()),
        saltos_calculados=dict(forms.most_common()), saltos_por_registro_sin_resolver=len(sites),
        sin_resolver_segun_mapa=len(d.get("unresolved_sites", [])),
        contenido_cifrado=cipher, cifrado_alcanzado=reached, cifrado_sin_alcanzar=cipher - reached,
        mas_frecuentes=dict(mnem.most_common(12)),
    )
    print(json.dumps(out, indent=1, ensure_ascii=False))
    if a.sites:
        a.sites.write_text("\n".join(f"{s:x}" for s in sites) + "\n", encoding="ascii")
    if a.all_sites:
        a.all_sites.write_text("\n".join(f"{s:x}" for s in every) + "\n", encoding="ascii")
    if a.json:
        a.json.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
