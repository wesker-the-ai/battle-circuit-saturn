#!/usr/bin/env python3
"""Lista de funciones traducidas recortada por las más frías, para dejar sitio en el cartucho (fase 4).

uso: native_trim.py --build work/saturn/NOMBRE --cart-code BYTES --out LISTA
                    [--order work/saturn/ram-code-900x.args] [--native work/census/nativo-f2-5b-Os/native-900x.txt]

El cartucho de 4 MB lleva el código traducido que no cabe en la RAM alta, la imagen del programa y, en lo que
sobre, casillas de objeto (saturn/bc_main.c). Cada función traducida que se quita del cartucho la ejecuta el
intérprete, que es unas once veces más lento: sale a cuenta quitar las que casi no se ejecutan.

Entra una construcción ya hecha con la lista entera (--build: de ahí salen los bytes de cada función, de sus
trozos compilados, y lo que va a la RAM alta, de build.json) y el orden de preferencia: las listas de --order,
en ese orden (las mismas que elige la RAM alta: las más ejecutadas primero, según el censo de
tools/native_plan.py), y detrás las demás de --native. Se quedan, por ese orden, las que caben en lo que ocupa
el código de la RAM alta más --cart-code bytes de cartucho; una función que no cabe se salta y se sigue con las
siguientes. Sale la lista (una dirección por línea, en hexadecimal) y un resumen.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True, type=pathlib.Path)
    ap.add_argument("--cart-code", required=True, type=int, help="bytes de código traducido que se dejan en el cartucho")
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--order", type=pathlib.Path, default=ROOT / "work" / "saturn" / "ram-code-900x.args")
    ap.add_argument("--native", type=pathlib.Path, default=ROOT / "work" / "census" / "nativo-f2-5b-Os" / "native-900x.txt")
    ap.add_argument("--toolchain", type=pathlib.Path)
    a = ap.parse_args(argv)
    local = ROOT / "work" / "local.json"
    toolchain = a.toolchain or pathlib.Path(json.loads(local.read_text(encoding="utf-8"))["toolchain"])
    objdump = toolchain / "sh-elf" / "bin" / "objdump.exe"
    env = dict(os.environ, PATH=str(toolchain / "bin") + os.pathsep + os.environ["PATH"])
    info = json.loads((a.build / "build.json").read_text(encoding="utf-8"))
    if not info.get("codigo_traducido_en_ram_alta"):
        sys.exit(f"{a.build}: la construcción no lleva código traducido en la RAM alta")
    sizes: dict[int, int] = {}
    for o in sorted(a.build.glob("chunk_*.o")):
        r = subprocess.run([str(objdump), "-h", str(o)], capture_output=True, text=True, env=env)
        for line in r.stdout.splitlines():
            f = line.split()
            m = re.fullmatch(r"\.text\.f_([0-9a-f]+)(\..+)?", f[1]) if len(f) >= 7 and f[0].isdigit() else None
            if m:
                sizes[int(m[1], 16)] = sizes.get(int(m[1], 16), 0) + int(f[2], 16)
    if len(sizes) != info["traducidas"]:
        sys.exit(f"{a.build}: los trozos compilados llevan {len(sizes)} funciones y build.json dice {info['traducidas']}")
    lists = [pathlib.Path(x) for x in a.order.read_text().split() if not x.startswith("--")] + [a.native]
    order, seen = [], set()
    for listing in lists:
        for token in (ROOT / listing).read_text().split():
            x = int(token, 16)
            if x in sizes and x not in seen:
                seen.add(x)
                order.append(x)
    room = info["codigo_traducido_en_ram_alta"]["bytes"] + a.cart_code
    used, kept = 0, []
    for x in order:
        if used + sizes[x] <= room:
            used += sizes[x]
            kept.append(x)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("".join(f"{x:x}\n" for x in sorted(kept)), newline="\n")
    print(json.dumps(dict(de=len(order), se_quedan=len(kept), fuera=len(order) - len(kept), bytes=used, bytes_de_todas=sum(sizes.values()),
                          en_el_cartucho_bytes=used - info["codigo_traducido_en_ram_alta"]["bytes"], lista=str(a.out)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
