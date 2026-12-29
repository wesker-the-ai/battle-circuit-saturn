#!/usr/bin/env python3
"""Pruebas de control del comprobador del PC (fase 3): fallos metidos a propósito que tiene que detectar.

uso: host_control.py --map NOMBRE [--golden f3-attract]

Sobre una captura que pasa limpia, lanza bc_host.exe una vez por control y exige que se pare (código 2):
  - un byte cambiado en cada región que se compara con MAME (RAM de trabajo, los dos bancos de la RAM de objetos,
    RAM de vídeo y salida de objetos), justo después de una interrupción
  - una escritura de entrada y salida con un bit cambiado, al principio, a la mitad y cerca del final
  - las banderas de una interrupción con un bit cambiado, en la primera y en la última que se comparan
Antes comprueba que la captura sin tocar pasa. Si un control no se detecta, sale con 1 y lo dice: o el comparador
no mira ahí, o el juego reescribe ese byte antes de la siguiente comparación (entonces hay que elegir otro).
Resultado en work/host/NOMBRE/control-CAPTURA.json.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

# (nombre, opciones). Direcciones elegidas en zonas que el modo demostración no reescribe en cada imagen.
POKES = [
    ("RAM de trabajo", "ffffe1"),
    ("RAM de objetos, banco 1", "701ff1"),
    ("RAM de objetos, banco 2", "709ff1"),
    ("RAM de vídeo", "92fff1"),
    ("salida de objetos", "40000b"),
]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--golden", default="f3-attract")
    ap.add_argument("--dumps", type=pathlib.Path, default=ROOT / "work" / "dumps" / "batcir-cambios")
    ap.add_argument("--irq", type=int, default=2000, help="interrupción tras la que se cambia el byte")
    a = ap.parse_args(argv)
    exe = ROOT / "work" / "host" / a.map / "bc_host.exe"
    gold = ROOT / "work" / "mame" / a.golden / "golden3.bin"
    base = [str(exe), "--program", str(a.dumps / "program.bin"), "--opcodes", str(a.dumps / "opcodes.bin"),
            "--golden", str(gold), "--io", str(gold) + ".io.txt"]

    def run(extra):
        r = subprocess.run(base + extra, capture_output=True, text=True, errors="replace")
        try:
            result = json.loads(r.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            result = dict(veredicto="sin resultado")
        return r.returncode, result, r.stderr

    code, clean, _ = run([])
    if code != 0:
        sys.exit(f"la captura {a.golden} no pasa limpia ({clean.get('veredicto')}): no hay control que valga")
    writes = sum(1 for line in open(str(gold) + ".io.txt") if line[0] == "w")
    controls = [(f"byte cambiado: {name} ({addr})", ["--poke", f"{a.irq}:{addr}:01"]) for name, addr in POKES]
    controls += [(f"escritura {n} de {writes} con un bit cambiado", ["--flip-write", str(n)])
                 for n in (1, writes // 2, writes - 50)]
    flags = clean.get("banderas_comprobadas", 0)
    if flags < 2:
        sys.exit(f"la captura {a.golden} no compara banderas en ninguna interrupción: no hay control de banderas")
    controls += [(f"banderas de la interrupción comparada {n} de {flags} con un bit cambiado", ["--flip-flags", str(n)])
                 for n in (1, flags)]
    rows, missed = [], 0
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        for (name, extra), (code, result, err) in zip(controls, pool.map(lambda c: run(c[1]), controls)):
            seen = code == 2
            missed += not seen
            where = next((line.strip() for line in err.splitlines() if line.startswith(("E/S:", "candidato mas cercano"))), "")
            rows.append(dict(control=name, opciones=extra, detectado=seen, veredicto=result.get("veredicto"),
                             interrupciones=result.get("interrupciones"), detalle=where))
            print(("detectado   " if seen else "NO DETECTADO") + f"  {name}: {result.get('veredicto')} "
                  f"(interrupción {result.get('interrupciones')})")
    out = ROOT / "work" / "host" / a.map / f"control-{a.golden}.json"
    out.write_text(json.dumps(dict(captura=a.golden, limpia=clean, controles=rows, sin_detectar=missed),
                              indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"controles: {len(rows) - missed} de {len(rows)} detectados")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
