#!/usr/bin/env python3
"""Pasa todas las grabaciones de la fase 3 por un comprobador del PC ya construido y resume el resultado.

uso: host_all.py --build CARPETA [--captures f3-attract,...] [--jobs N] [--tag ETIQUETA] [opciones de bc_host...]

CARPETA es el nombre de una carpeta de work/host/ con su bc_host.exe (tools/build_host.py --out). Sirve para las
variantes del comprobador que no son la de la fase 3: todo el juego por el intérprete (--native none) o parte
traducida y parte interpretada (--native LISTA). Cada grabación se compara con MAME interrupción a interrupción,
igual que en la fase 3 (tools/host_run.py).
Pasa si todas las grabaciones pasan enteras y sin banderas distintas. Escribe work/host/CARPETA/todas.json.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True)
    ap.add_argument("--captures")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) - 4))
    ap.add_argument("--tag")
    a, rest = ap.parse_known_args(argv)
    if a.captures:
        captures = a.captures.split(",")
    else:
        captures = sorted(p.name for p in (ROOT / "work" / "mame").glob("f3-*") if (p / "golden3.bin").exists())

    def one(capture):
        cmd = [sys.executable, "-B", "tools/host_run.py", "--map", a.build, "--golden", capture, "--show", "0", *rest]
        if a.tag:
            cmd += ["--tag", a.tag]
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            res = dict(veredicto="sin resultado", salida=(r.stdout + r.stderr)[-300:])
        res["grabacion"] = capture
        return res

    start = time.time()
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(one, captures))
    total = dict(interrupciones=0, instrucciones=0, banderas_comprobadas=0, banderas_distintas=0)
    for r in rows:
        ok = r.get("veredicto") == "pasa" and not r.get("banderas_distintas") and r.get("codigo") == 0
        r["pasa"] = bool(ok)
        print(f"{r['grabacion']:14} {r.get('veredicto', '?'):6} interrupciones {r.get('interrupciones', 0):>7} "
              f"instrucciones {r.get('instrucciones', 0):>13} banderas {r.get('banderas_comprobadas', 0):>6} "
              f"distintas {r.get('banderas_distintas', 0)}  pila {r.get('pila_nativa_maxima_tarea', 0):>5}  {r.get('segundos', 0)} s")
        for k in total:
            total[k] += r.get(k) or 0
    ok = bool(rows) and all(r["pasa"] for r in rows)
    out = ROOT / "work" / "host" / a.build / "todas.json"
    out.write_text(json.dumps(dict(construccion=a.build, opciones=rest, pasa=ok, total=total, grabaciones=rows,
                                   segundos=round(time.time() - start)), indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"total: {total['interrupciones']} interrupciones, {total['instrucciones']} instrucciones, "
          f"{total['banderas_comprobadas']} comparaciones de banderas, {total['banderas_distintas']} distintas")
    print(f"{a.build}: " + ("PASA" if ok else "NO PASA") + f" ({round(time.time() - start)} s)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
