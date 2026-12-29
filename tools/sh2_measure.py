#!/usr/bin/env python3
"""Compila el código traducido con el GCC de SH-2 y mide cuántos bytes ocupa por cada byte de 68000.

uso: sh2_measure.py --lifted lifted_mem.c --cfg cfg.json --toolchain GNU_SH --out DIR [--opt -Os] [--jobs N]

Parte el archivo traducido en trozos de funciones enteras (cada uno con la cabecera), los compila en paralelo con
-m2 -mb -ffixed-r14 -ffunction-sections y suma las secciones de código y de datos de solo lectura (objdump -h).
Escribe sizes.json: tamaño de SH-2 de cada función traducida (nm), para sumar luego por conjuntos de funciones.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import re
import subprocess
import sys
import time


def split_blocks(text: str) -> tuple[str, list[str]]:
    lines = text.splitlines(keepends=True)
    first = next(k for k, l in enumerate(lines) if l.startswith("void f_"))
    while first > 0 and lines[first - 1].startswith("#define") and re.match(r"#define [ad][0-7] ", lines[first - 1]):
        first -= 1
    header = "".join(lines[:first])
    blocks, cur = [], []
    for l in lines[first:]:
        if cur and re.match(r"#define [ad][0-7] |void f_", l) and cur[-1].startswith(("#undef", "}")):
            blocks.append("".join(cur))
            cur = []
        cur.append(l)
    if cur:
        blocks.append("".join(cur))
    return header, blocks


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lifted", required=True, type=pathlib.Path)
    ap.add_argument("--cfg", required=True, type=pathlib.Path)
    ap.add_argument("--toolchain", required=True, type=pathlib.Path)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--opt", default="-Os")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--chunks", type=int, default=32)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    header, blocks = split_blocks(a.lifted.read_text())
    per = -(-len(blocks) // a.chunks)
    sources = []
    for k in range(0, len(blocks), per):
        src = a.out / f"chunk_{k // per:02d}.c"
        src.write_text(header + "".join(blocks[k:k + per]))
        sources.append(src)
    gcc = a.toolchain / "bin" / "sh-elf-gcc.exe"
    env = dict(os.environ, PATH=str(a.toolchain / "bin") + os.pathsep + os.environ["PATH"])
    flags = ["-m2", "-mb", "-ffixed-r14", "-ffunction-sections", "-fdata-sections", a.opt, "-std=gnu99", "-ffreestanding",
             "-fno-builtin", "-w"]

    def build(src: pathlib.Path):
        obj = src.with_suffix(".o")
        r = subprocess.run([str(gcc), *flags, "-c", str(src), "-o", str(obj)], env=env, capture_output=True, text=True)
        return src, obj, r.returncode, r.stderr[-1500:]

    start = time.time()
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        results = list(pool.map(build, sources))
    failed = [(s.name, err) for s, _, rc, err in results if rc]
    for name, err in failed:
        print(f"FALLO {name}: {err}")
    objdump = a.toolchain / "sh-elf" / "bin" / "objdump.exe"
    nm = a.toolchain / "sh-elf" / "bin" / "nm.exe"
    code = data = 0
    sizes: dict[str, int] = {}
    for _, obj, rc, _ in results:
        if rc:
            continue
        text = subprocess.run([str(objdump), "-h", str(obj)], env=env, capture_output=True, text=True, check=True).stdout.splitlines()
        for k, l in enumerate(text):
            m = re.match(r"\s*\d+\s+(\S+)\s+([0-9a-f]{8})\s", l)
            if not m:
                continue
            fl = text[k + 1] if k + 1 < len(text) else ""
            if "CODE" in fl:
                code += int(m[2], 16)
                f = re.fullmatch(r"\.text\.f_([0-9a-f]+)", m[1])
                if f:
                    sizes[f[1]] = sizes.get(f[1], 0) + int(m[2], 16)
            elif "READONLY" in fl and "ALLOC" in fl:
                data += int(m[2], 16)
    d = json.loads(a.cfg.read_text())
    m68k = sum(d["seen"].values())
    out = dict(opt=a.opt, funciones=len(blocks), trozos=len(sources), fallos=len(failed), sh2_codigo=code, sh2_datos=data,
               bytes_68000=m68k, bytes_por_byte=round((code + data) / m68k, 3), segundos=round(time.time() - start))
    print(json.dumps(out, ensure_ascii=False))
    (a.out / "sizes.json").write_text(json.dumps(dict(resumen=out, funciones=sizes)), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
