#!/usr/bin/env python3
"""Pasa una captura de MAME por el comprobador del PC (fase 3) y guarda el resultado.

uso: host_run.py --map NOMBRE --golden CAPTURA [--tag ETIQUETA] [opciones de bc_host...]
  CAPTURA es el nombre de una carpeta de work/mame/ grabada con tools/golden3_run.py.
  Lo que no reconoce se pasa tal cual a bc_host.exe (--max, --mask, --watch, --poke, --log-from, --trace...).
Salida: work/host/NOMBRE/runs/CAPTURA[-ETIQUETA]/{result.json, stderr.txt, cover.txt}; sale con el código de bc_host
(0 pasa, 2 parada). result.json lleva además qué ejecutable y qué captura se usaron (sha256).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import translate  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--golden", required=True)
    ap.add_argument("--tag")
    ap.add_argument("--dumps", type=pathlib.Path, default=translate.CHANGED)
    ap.add_argument("--show", type=int, default=60, help="líneas de diagnóstico que se imprimen")
    a, rest = ap.parse_known_args(argv)
    exe = ROOT / "work" / "host" / a.map / "bc_host.exe"
    gold = ROOT / "work" / "mame" / a.golden / "golden3.bin"
    for p in (exe, gold):
        if not p.exists():
            sys.exit(f"falta {p}")
    out = ROOT / "work" / "host" / a.map / "runs" / (a.golden + (f"-{a.tag}" if a.tag else ""))
    out.mkdir(parents=True, exist_ok=True)
    info = gold.parent / "run.json"                 # lo que la captura cambió en el programa (otra región)
    pokes = json.loads(info.read_text(encoding="utf-8")).get("palabras_cambiadas", {}) if info.exists() else {}
    if "c0" in pokes:                               # las voces miran una copia del byte de región (translator/changes.txt)
        pokes = dict(pokes, c8=pokes["c0"][:2] + "00")
    for addr, word in pokes.items():
        rest += ["--rom-poke", f"{addr}={word}"]
    image = a.dumps / "image.json"                  # imagen única de Saturn: los vectores de arranque van aparte
    if image.exists():
        rest += ["--vectors", json.loads(image.read_text(encoding="utf-8"))["vectores"], "--code-fix", str(a.dumps / "fix.bin")]
    cmd = [str(exe), "--program", str(a.dumps / "program.bin"), "--opcodes", str(a.dumps / "opcodes.bin"),
           "--golden", str(gold), "--io", str(gold) + ".io.txt", "--cover", str(out / "cover.txt"), *rest]
    start = time.time()
    with open(out / "stderr.txt", "w", encoding="utf-8", errors="replace") as err:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=err, text=True, errors="replace")
    lines = (out / "stderr.txt").read_text(encoding="utf-8", errors="replace").splitlines()
    for line in lines[:a.show]:
        print(line)
    if len(lines) > a.show:
        print(f"... ({len(lines) - a.show} líneas más en {out / 'stderr.txt'})")
    try:
        result = json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        result = dict(veredicto="sin resultado", salida_cruda=r.stdout[-400:])
    result.update(codigo=r.returncode, segundos=round(time.time() - start, 1), opciones=rest,
                  ejecutable=translate.sha(exe), captura=translate.sha(gold))
    (out / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
