#!/usr/bin/env python3
"""El disco del informe: se mira solo en una consola y enseña los números, para hacerles una foto (fase 4; saturn/bc_report.h).

uso: report_disc.py [--out work/saturn/informe] [--demo 14000] [--game gosy-s2] [--length 8000] [--define X ...] [--jobs 10]

Es el disco de jugar con una opción más (-DBC_REPORT). Mide la memoria y VDP1 al arrancar; deja correr la demostración hasta la
interrupción --demo; entra solo en el menú, elige cuatro jugadores y juega --length interrupciones de una partida al azar
(tools/menu_check.py, --random: los personajes y la semilla); y se queda enseñando cinco pantallas de números, por turnos.

Los mandos de esa sesión van apuntados en el disco. Primero la juega el PC (tools/free_run.py --menu), que dice lo que tiene que sumar
al final la memoria del juego: el disco lo lleva dentro y enseña si le ha salido lo mismo.

Deja en --out el disco, como tools/build_saturn.py, y además mandos.bin (la sesión) y sesion.json (en qué interrupción empieza cada
cosa, y en qué ha quedado en el PC). Para llevarlo a una consola: tools/release_disc.py --build.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import subprocess
import sys

import menu_check

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
ENTRIES = ROOT / "work" / "saturn" / "listas" / "entradas-300k.txt"
NATIVE = ROOT / "work" / "saturn" / "listas" / "nativas-c200.txt"
PC = "f2-5-n900x"
REC_ROOM = 73728                                    # múltiplo de un sector: el guion entero cabe en la RAM baja
SETTLE = 300                                        # de Game Start a lo primero que se cuenta: el reinicio, que no se ve


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "saturn" / "informe")
    ap.add_argument("--demo", type=int, default=14000)
    ap.add_argument("--game", default="gosy-s2")
    ap.add_argument("--length", type=int, default=8000)
    ap.add_argument("--define", action="append", default=[])
    ap.add_argument("--title", default="BATTLE CIRCUIT INFORME")
    ap.add_argument("--jobs", type=int, default=10)
    a = ap.parse_args(argv)
    out = a.out.resolve()
    if ROOT / "work" not in out.parents:
        sys.exit("--out tiene que estar dentro de work/ (lo que sale deriva del ROM)")
    out.mkdir(parents=True, exist_ok=True)
    # La sesión. menu_check cuenta el menú desde OPEN: aquí, desde donde acaba la demostración.
    menu_check.OPEN = a.demo
    pads, stop, expect, _, _ = menu_check.random_game(a.game, a.length)
    script = pads.blob()
    if len(script) > REC_ROOM:
        sys.exit(f"la sesión tiene {len(script) // 12} cambios en los mandos y caben {REC_ROOM // 12}: otra partida, o --length menor")
    (out / "mandos.bin").write_bytes(script)
    first = stop - a.length + SETTLE
    pc = out / "pc"
    pc.mkdir(exist_ok=True)
    regions = ROOT / "work" / "saturn" / "regions" / "REGION.BIN"
    r = subprocess.run([PY, "-B", str(ROOT / "tools" / "free_run.py"), "--build", PC, "--tag", f"informe-{out.name}", "--show", "0", "--stop", str(stop),
                        "--menu", str(out / "mandos.bin"), "--menu-out", str(pc), "--ram-out", str(pc / "ram.bin"), "--no-pause",
                        *(["--regions", str(regions)] if regions.exists() else [])], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                       encoding="cp1252", errors="replace")
    result = json.loads((ROOT / "work" / "free" / PC / f"informe-{out.name}" / "result.json").read_text(encoding="utf-8"))
    if result.get("codigo") != 0:
        sys.exit(f"el PC no acaba la sesión: {result.get('veredicto')} {result.get('fallo', '')}\n{(r.stdout + r.stderr)[-800:]}")
    state = json.loads((pc / "estado.json").read_text(encoding="utf-8"))
    got = menu_check.outcome(state, (pc / "ram.bin").read_bytes())
    players = bin(got["jugando"] & 15).count("1")
    if got["fase"] != "jugando" or got["ajustes"]["jugadores"] != 1 or state["interrupciones_en_total"] != stop:
        sys.exit(f"la sesión no acaba en una partida de cuatro: {got}")
    total = int(str(result["suma_final"]), 16)
    session = dict(demostracion=a.demo, partida=a.game, play_game=stop - a.length, partida_desde=first, para=stop, cambios=len(script) // 12 - 1,
                   suma_final=f"{total:08x}", jugadores_al_acabar=players, reinicios=state["reinicios"])
    (out / "sesion.json").write_text(json.dumps(session, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(session, ensure_ascii=False))
    defines = ["BC_PACED", "BC_VIDEO", "BC_SOUND", "BC_PADS", "BC_MENU", "M_NO_HASH", "M_LOG=16", "M_COARSE=16", "SCRIPT_CHUNK=6144", f"REC_ROOM={REC_ROOM}",
               f"BC_REPORT={a.demo}u", f"BC_REPORT_GAME={first}u", f"BC_REPORT_SUM=0x{total:08x}u", *a.define]
    return subprocess.run([PY, "-B", str(ROOT / "tools" / "build_saturn.py"), "--out", str(out), "--native", str(NATIVE), "--short", str(ENTRIES),
                           "--ram-code", str(ENTRIES), "--task-stack", "6144", "--ram-budget", "537000", "--jobs", str(a.jobs), "--stop", str(stop),
                           "--script", str(out / "mandos.bin"), "--title", a.title, *[x for d in defines for x in ("--define", d)]],
                          stdin=subprocess.DEVNULL).returncode


if __name__ == "__main__":
    sys.exit(main())
