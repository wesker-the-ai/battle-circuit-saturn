#!/usr/bin/env python3
"""Una vuelta del mapa estático: añade raíces y destinos nuevos a las listas del traductor, rehace el mapa y lo resume.

uso: static_round.py --name NOMBRE [--add RAICES.txt ...] [--targets PARES.txt ...] [--drop DIR ...] [--scan 0|1]
                     [--dumps work/dumps/batcir]

Salida en work/static/NOMBRE (cfg.json, report.json, sites.txt, sites-all.txt).
translator/roots.txt: direcciones de instrucción vistas ejecutándose en MAME (tools/exec_report.py) o puestas a mano;
nunca resultados de un barrido. translator/targets.txt: pares "sitio destino" de saltos calculados vistos en MAME.
--drop quita raíces (direcciones hex) que resultaron no ser código.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--add", type=pathlib.Path, action="append", default=[])
    ap.add_argument("--targets", type=pathlib.Path, action="append", default=[])
    ap.add_argument("--drop", action="append", default=[])
    ap.add_argument("--scan", default="1")
    ap.add_argument("--dumps", type=pathlib.Path, default=ROOT / "work" / "dumps" / "batcir")
    a = ap.parse_args(argv)
    roots_file = ROOT / "translator" / "roots.txt"
    roots = {int(x, 16) for x in roots_file.read_text().split()}
    before = len(roots)
    for p in a.add:
        roots |= {int(x, 16) for x in p.read_text().split()}
    roots -= {int(x, 16) for x in a.drop}
    roots_file.write_text(" ".join(f"{x:x}" for x in sorted(roots)) + "\n", encoding="ascii")
    targets_file = ROOT / "translator" / "targets.txt"
    pairs = set()
    for p in [targets_file] + a.targets:
        if p.exists():
            for line in p.read_text().splitlines():
                t = line.split("#")[0].split()
                if len(t) >= 2:
                    pairs.add((int(t[0], 16), int(t[1], 16)))
    pairs_before = sum(1 for _ in targets_file.read_text().splitlines()) if targets_file.exists() else 0
    targets_file.write_text("".join(f"{s:x} {t:x}\n" for s, t in sorted(pairs)), encoding="ascii")
    out = ROOT / "work" / "static" / a.name
    out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, BC_OPCODES=str(a.dumps / "opcodes.bin"), BC_PROGRAM=str(a.dumps / "program.bin"),
               BC_CODEMASK=str(a.dumps / "codemask.bin"), LEARN_OUT=str(out), BC_SCAN=a.scan, BC_FOLLOW_POINTERS="1")
    for stale in ("roots_auto.txt",):
        (out / stale).unlink(missing_ok=True)
    r = subprocess.run([sys.executable, "-u", str(ROOT / "translator" / "learn_cfg68k.py"), "build"], env=env,
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stdout[-2000:] + r.stderr[-3000:])
    lines = [l for l in r.stdout.splitlines() if l.startswith(("reachable", "unresolved", "scan roots"))]
    print(f"raices: {before} -> {len(roots)}; pares sitio-destino: {pairs_before} -> {len(pairs)}")
    print("\n".join(lines[-3:]))
    subprocess.run([sys.executable, str(ROOT / "tools" / "static_report.py"), str(out / "cfg.json"), "--sites",
                    str(out / "sites.txt"), "--all-sites", str(out / "sites-all.txt"), "--json", str(out / "report.json")],
                   check=True, capture_output=True)
    sys.path.insert(0, str(ROOT / "tools"))
    import translate                                   # recibo del mapa: generador, entradas y cfg.json
    translate.map_receipt(out, a.dumps, dict(BC_SCAN=a.scan, BC_FOLLOW_POINTERS="1"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
