#!/usr/bin/env python3
"""Graba con MAME una captura de referencia de la fase 3 (tools/mame/golden3.lua).

uso: golden3_run.py --name NOMBRE [--config configs/batcir.yaml] [--route RUTA] [--last N] [--save F,F]
                    [--nvram NOMBRE] [--region-byte HEX] [--poke DIR=PALABRA]... [--maxirq N] [--timeout S]
                    [--dry-run]

  --nvram NOMBRE     EEPROM de partida: carpeta de work/nvram (4p, es, pt...). Sin la opción, EEPROM vacía: la
                     variable CPS2SAT_NVRAM_BASELINE del entorno no se usa, para que no se cuele un ajuste viejo.
  --region-byte HEX  arranca la base con otro byte de región (0xC0) en memoria: 00 Japón, 02 Asia
  --poke DIR=PALABRA cambia en memoria una palabra de lo que el 68000 lee como dato (nunca en disco)

Salida: work/mame/NOMBRE/{golden3.bin, golden3.bin.io.txt, run.json, stdout.txt, nvram/, cfg/, sta/}.
run.json apunta la ruta, la EEPROM y las palabras cambiadas; tools/host_run.py las aplica igual en el comprobador.
No pisa una carpeta que ya exista. La orden y el entorno salen de la configuración con el mismo código que usa el
kit (cps2saturn/tools/mame_golden_run.py); solo cambian el guion de MAME y el nombre del archivo.
Lo grabado deriva del juego: se queda en work/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cps2saturn" / "tools"))
sys.dont_write_bytecode = True          # el clon del kit se queda como está
import cfg  # noqa: E402
import mame_golden_run  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs" / "batcir.yaml"))
    ap.add_argument("--name", required=True)
    ap.add_argument("--route")
    ap.add_argument("--last")
    ap.add_argument("--save")
    ap.add_argument("--nvram")
    ap.add_argument("--region-byte", type=lambda s: int(s, 16))
    ap.add_argument("--poke", action="append", default=[])
    ap.add_argument("--dumps", type=pathlib.Path, default=ROOT / "work" / "dumps" / "batcir")
    ap.add_argument("--maxirq", type=int, default=400000)
    ap.add_argument("--timeout", type=int, default=40000)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    os.environ.pop("CPS2SAT_NVRAM_BASELINE", None)
    if a.nvram:
        base = ROOT / "work" / "nvram" / a.nvram
        if not base.is_dir():
            sys.exit(f"no existe la EEPROM de partida {base}")
        os.environ["CPS2SAT_NVRAM_BASELINE"] = str(base)
    c = cfg.load(a.config)
    root = pathlib.Path(cfg.get(c, "paths.work") or ".") / "mame"
    cmd, env, out = mame_golden_run.build(c, a.name, root, a.route, a.last, a.save, False, a.maxirq)
    assert cmd[-2] == "-autoboot_script", cmd[-2:]
    env["CPS2SAT_OUT"] = (out / "golden3.bin").as_posix()
    pokes = {}
    for item in a.poke:
        addr, word = item.split("=")
        pokes[int(addr, 16) & ~1] = int(word, 16) & 0xffff
    if a.region_byte is not None:
        program = (a.dumps / "program.bin").read_bytes()
        pokes[0xc0] = (a.region_byte & 0xff) << 8 | program[0xc1]
    golden = ROOT / "tools" / "mame" / "golden3.lua"
    if pokes:
        cmd[-1] = str(ROOT / "tools" / "mame" / "poke_then.lua")
        env["BC_POKE"] = ",".join(f"{k:x}={v:04x}" for k, v in sorted(pokes.items()))
        env["BC_THEN"] = golden.as_posix()
    else:
        cmd[-1] = str(golden)
    if a.dry_run:
        for k, v in env.items():
            print(f"{k}={v}")
        print(" ".join(f'"{x}"' if " " in x else x for x in cmd))
        return 0
    if out.exists():
        sys.exit(f"{out} ya existe: no se pisa")
    out.mkdir(parents=True)
    mame_golden_run.seed(c, out)
    start = time.time()
    with open(out / "stdout.txt", "w") as log:
        r = subprocess.run(cmd, env=dict(os.environ, **env), stdout=log, stderr=subprocess.STDOUT, timeout=a.timeout)
    g = out / "golden3.bin"
    io = out / "golden3.bin.io.txt"
    irqs = reads = writes = 0
    if io.exists():
        with open(io) as f:
            for line in f:
                if line[0] == "V":
                    irqs += 1
                elif line[0] == "w":
                    writes += 1
                else:
                    reads += 1
    text = (out / "stdout.txt").read_text(errors="replace")
    info = dict(nombre=a.name, ruta=a.route,
                ruta_sha256=hashlib.sha256(pathlib.Path(a.route).read_bytes()).hexdigest() if a.route else None,
                ultima_imagen=a.last, eeprom=a.nvram,
                palabras_cambiadas={f"{k:x}": f"{v:04x}" for k, v in sorted(pokes.items())},
                palabras_bien_leidas=text.count("leido bien"), salida=r.returncode, interrupciones=irqs, lecturas=reads,
                escrituras=writes, bytes=g.stat().st_size if g.exists() else 0, segundos=round(time.time() - start))
    (out / "run.json").write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(info, ensure_ascii=False))
    if pokes and info["palabras_bien_leidas"] != len(pokes):
        print("AVISO: alguna palabra cambiada no se lee como se escribió")
        return 1
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
