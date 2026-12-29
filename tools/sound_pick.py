#!/usr/bin/env python3
"""Qué suena al elegir personaje, con los cuatro jugadores y con las dos versiones de las voces (fase 4).

uso: sound_pick.py [--only exportacion|japonesas] [--build f2-5-n900x] [--jobs 12] [--again]

Al elegir, el juego pide la voz de ese personaje, y el número depende también del jugador: en un censo de partidas solo están
los que alguien ha elegido en cada puesto. Aquí se prueban todos en el PC: los cuatro jugadores, los cinco personajes y los tres
botones que valen (golpe, salto y los dos). De cada una se apuntan las órdenes de sonido y el simulador (tools/host/bc_sndsim.c,
con runtime/bc_sound.h y el SOUND.BIN que toca) dice qué hace la consola con ellas.

PASA si en todas se pide la voz que dice la tabla del programa, esa voz suena (su muestra está cargada: ALWAYS_IN de
tools/sound_packs.py) y no hay ninguna orden que la tabla del disco no tenga. Los censos se quedan en
work/census/sonido-elegir (las órdenes no dependen de SOUND.BIN; con --again se repiten) y el resumen en
work/sonido/elegir.json. Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import struct
import subprocess
import sys
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import play_census as pc  # noqa: E402
import sem_audit  # noqa: E402  (find_gcc)
import sound_check  # noqa: E402  (el simulador)
from lose_census import FOUR  # noqa: E402
from sound_lose import replay  # noqa: E402

CENSUS = ROOT / "work" / "census" / "sonido-elegir"
VOICES = {"exportacion": (ROOT / "work" / "saturn" / "sonido" / "SOUND.BIN", [], 20),       # y en la tabla, la segunda mitad
          "japonesas": (ROOT / "work" / "saturn" / "sonido-japon" / "SOUND.BIN", ["--voices", "0"], 0)}
TABLE = 0x12610                                              # la voz al elegir: 20 órdenes por versión, personaje y jugador
CHARACTERS = "bsyog"                                         # en el orden de la tabla
BUTTONS = {"golpe": pc.HIT, "salto": pc.JUMP, "los-dos": pc.HIT | pc.JUMP}
STOP = 1500


def script(player: int, who: str, buttons: int, path: pathlib.Path) -> None:
    """Las entradas: la moneda y el Start de ese jugador, el cursor hasta su personaje y el botón."""
    keys, ports = [0] * (STOP + 1), [0] * (STOP + 1)

    def hold(row: list, bits: int, at: int, frames: int) -> None:
        for f in range(at, at + frames):
            row[f] |= bits
    hold(ports, 0x1000 << player, pc.JOIN, 6)
    hold(ports, 0x0100 << player, pc.JOIN + 40, 6)
    for i in range(pc.RIGHTS[player][who]):
        hold(keys, pc.RIGHT, pc.CHOOSE + 14 * i, 4)
    hold(keys, buttons, pc.CHOOSE + 100, 6)
    out, last = [], None
    for f in range(STOP + 1):
        both = keys[f] << 8 * player
        now = (0xFFFF & ~both, 0xFFFF & ~(both >> 16), 0xFFFF & ~ports[f])
        if now != last:
            out.append(struct.pack(">IHHHH", f, *now, 0))
            last = now
    path.write_bytes(b"".join(out) + b"\xff" * 12)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--only", choices=tuple(VOICES))
    ap.add_argument("--build", default="f2-5-n900x")
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--again", action="store_true")
    ap.add_argument("--gcc")
    a = ap.parse_args(argv)
    began = time.time()
    code = (ROOT / "work" / "dumps" / "batcir" / "opcodes.bin").read_bytes()
    exe = sound_check.build_sim(sem_audit.find_gcc(a.gcc), ROOT / "work" / "host" / "sonido-elegir")
    jobs = [(v, p, w, b) for v in VOICES if a.only in (None, v) for p in range(4) for w in CHARACTERS for b in BUTTONS]
    for v in {j[0] for j in jobs}:
        (CENSUS / v).mkdir(parents=True, exist_ok=True)

    def one(job: tuple) -> dict:
        voices, player, who, button = job
        sound, extra, half = VOICES[voices]
        name = f"{player + 1}{who}-{button}"
        path = CENSUS / voices / f"{name}.bin"
        if not path.exists() or a.again:
            keys = path.with_suffix(".guion")
            script(player, who, BUTTONS[button], keys)
            run = replay(a.build, f"elegir-{voices}-{name}", keys, STOP, FOUR, path, extra)
            if run.get("veredicto") != "termina":
                return dict(prueba=f"{voices} {name}", mal=f"{run.get('veredicto')} {run.get('fallo', '')}")
        decided = path.with_suffix(".decide")
        r = subprocess.run([str(exe), str(sound), str(path), str(decided)], capture_output=True, text=True)
        if r.returncode:
            return dict(prueba=f"{voices} {name}", mal=f"el simulador no acaba: {r.stderr.strip()[:200]}")
        what = np.fromfile(decided, dtype=np.uint8)
        decided.unlink()
        raw = np.fromfile(path, dtype=np.uint8).reshape(-1, 40)
        orders = (raw[:, 9].astype(np.int64) << 8 | raw[:, 11]).tolist()
        wanted, = struct.unpack_from(">H", code, TABLE + 2 * (half + 4 * CHARACTERS.index(who) + player))
        unknown = sorted({f"{c:04x}" for c, w in zip(orders, what.tolist()) if w == sound_check.UNKNOWN})
        silent = sorted({f"{c:04x}" for c, w in zip(orders, what.tolist()) if w == sound_check.PHANTOM})
        asked = [w for c, w in zip(orders, what.tolist()) if c == wanted]
        bad = [] if len(asked) == 1 else [f"pide {len(asked)} veces la voz {wanted:04x}"]
        bad += [] if all(w == sound_check.STARTED for w in asked) else [f"la voz {wanted:04x} no suena"]
        bad += [f"órdenes que la tabla no tiene: {' '.join(unknown)}"] if unknown else []
        return dict(prueba=f"{voices} {name}", voz=f"{wanted:04x}", sin_muestra=silent, mal="; ".join(bad))

    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(one, jobs))
    wrong = [r for r in rows if r["mal"]]
    quiet = sorted({c for r in rows for c in r.get("sin_muestra", ())})
    out = dict(veredicto="NO PASA" if wrong else "PASA", pruebas=len(rows), mal=wrong, otras_sin_muestra_hasta_empezar=quiet,
               segundos=round(time.time() - began, 1), detalle=rows)
    result = ROOT / "work" / "sonido" / "elegir.json"
    result.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "detalle"}, ensure_ascii=False)[:1500])
    print(f"VOCES AL ELEGIR: {out['veredicto']} ({len(rows)} pruebas, {len(wrong)} mal)")
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
