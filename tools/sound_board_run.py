#!/usr/bin/env python3
"""Cada efecto, tocado por el modelo de la placa de sonido en enteros (docs/parcheador.md).

uso: sound_board_run.py [--zips roms] [--sounds work/sonido] [--out work/parche/sonido] [--jobs 8] [--only 5,17]

Hasta la v0.4.9 los efectos salían de lo que MAME apuntaba que el Z80 escribía en el chip, tocado con un reproductor en
Python con coma flotante (tools/sound_clips.py): eso no se puede repetir en la página del parcheador. Aquí cada sonido de
efectos.json sale del modelo de la placa (tools/host/sound_board.c: el Z80 con su programa y el QSound, solo con enteros,
leídos de los zips del usuario), al que se le manda la misma orden, con la posición en el centro, dos segundos después de
encenderlo. Lo que se guarda es su salida de un canal (las voces antes del reparto entre altavoces, con los niveles de la
versión de Saturn), a 312500/13 muestras por segundo y desde el instante en que se manda la orden.

Dónde empieza el sonido en esa salida (begin) se decide aquí una vez, con coma flotante: donde mejor casa con el sonido
entero de efectos-24k.f32, para que los recortes de tools/sound_quality.py y tools/sound_packs.py, que cuentan muestras desde
su principio, sigan valiendo. Lo que hace las muestras a partir de ahí usa solo enteros (tools/sound_packs.py --board).

Escribe en --out: z80.bin, dsp.bin y sound_board.exe (lo que necesita el modelo), mono/NNN.i32 (un canal, 32 bits, byte bajo
primero), y placa.json: por sonido, el paquete, los segundos, begin, y cuánto se parece al de antes. Deriva de las ROM: se
queda en work/.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import pathlib
import subprocess
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import rom_sets  # noqa: E402
import sem_audit  # noqa: E402
import sound_catalog  # noqa: E402

BOOT = 2.0                                  # segundos que se deja arrancar al Z80 antes de mandarle la orden
CENTRE = 0x10
TAIL = 1.0                                  # segundos de más detrás de lo que dura el sonido
SEARCH = 2400                               # muestras a cada lado de donde se espera el principio


def board(out: pathlib.Path, zips: pathlib.Path) -> dict:
    """Compila el modelo si hace falta y deja a su lado lo que lee. Devuelve las rutas."""
    out.mkdir(parents=True, exist_ok=True)
    source, exe = ROOT / "tools" / "host" / "sound_board.c", out / "sound_board.exe"
    if not exe.exists() or source.stat().st_mtime > exe.stat().st_mtime:
        gcc = sem_audit.find_gcc(None)
        r = subprocess.run([gcc, "-O2", "-w", "-o", str(exe), str(source)], capture_output=True, text=True)
        if r.returncode:
            sys.exit("tools/host/sound_board.c no compila:\n" + r.stderr)
    sets = rom_sets.read(zips)
    files = dict(exe=exe, program=out / "z80.bin", samples=out / "samples.bin", dsp=out / "dsp.bin")
    files["program"].write_bytes(rom_sets.sound_program(sets))
    files["samples"].write_bytes(rom_sets.samples(sets))
    files["dsp"].write_bytes(rom_sets.group(sets, rom_sets.COMMON["dsp"])[0])
    return files


def run(files: dict, packet: bytes, seconds: float, mono: pathlib.Path | None = None, raw: pathlib.Path | None = None) -> None:
    cmd = [str(files["exe"]), "--program", str(files["program"]), "--samples", str(files["samples"]), "--dsp", str(files["dsp"]),
           "--packet", packet.hex(), "--seconds", repr(seconds), "--boot", repr(BOOT)]
    cmd += ["--mono", str(mono)] if mono else []
    cmd += ["--raw", str(raw)] if raw else []
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode or '"packet_taken":1' not in r.stdout:
        sys.exit(f"el modelo de la placa falla con la orden {packet.hex()}: {r.stdout} {r.stderr}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zips", type=pathlib.Path, default=ROOT / "roms")
    ap.add_argument("--sounds", type=pathlib.Path, default=ROOT / "work" / "sonido")
    ap.add_argument("--census", type=pathlib.Path, default=ROOT / "work" / "census" / "sonido")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "parche" / "sonido")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--only")
    a = ap.parse_args(argv)
    files = board(a.out, a.zips)
    (a.out / "mono").mkdir(exist_ok=True)
    sounds = json.loads((a.sounds / "efectos.json").read_text(encoding="utf-8"))["sonidos"]
    whole = np.fromfile(a.sounds / "efectos-24k.f32", dtype="<f4")
    packets, _, _ = sound_catalog.orders(a.census)
    only = {int(x) for x in a.only.split(",")} if a.only else None

    def one(s: dict) -> dict:
        k = s["sonido"]
        p = bytearray(packets[int(s["representante"], 16)])
        p[7] = CENTRE
        old = whole[s["entero_desde"]:s["entero_desde"] + s["entero_muestras"]].astype(np.float64)
        seconds = round(len(old) / (312500 / 13) + TAIL + SEARCH / 24000, 3)
        path = a.out / "mono" / f"{k:03d}.i32"
        run(files, bytes(p), seconds, mono=path)
        new = np.fromfile(path, dtype="<i4").astype(np.float64)
        # el principio: donde mejor casa lo primero del sonido de antes (hasta un segundo)
        n = min(len(old), 24000)
        ref = old[:n]
        loud = np.nonzero(np.abs(new) > np.abs(new).max() * 10 ** (-45 / 20))[0] if np.abs(new).max() > 0 else np.zeros(0, int)
        if not len(loud) or not ref.any():
            return dict(sonido=k, paquete=bytes(p).hex(), segundos=seconds, begin=0, parecido=0.0, nivel=0.0, suena=bool(len(loud)))
        guess = max(0, int(loud[0]) - 48)
        low = max(0, guess - SEARCH)
        span = new[low:guess + SEARCH + n]
        if len(span) < n:
            span = np.concatenate([span, np.zeros(n - len(span))])
        dots = np.correlate(span, ref, "valid")                         # todas las posiciones de una vez
        squares = np.concatenate([[0.0], np.cumsum(span * span)])
        energy = np.sqrt((squares[n:] - squares[:-n]) * float((ref * ref).sum()))
        alike = np.where(energy > 0, dots / np.maximum(energy, 1e-9), 0.0)
        at = int(np.argmax(alike))
        best = (float(alike[at]), low + at)
        seg = new[best[1]:best[1] + len(old)]
        m = min(len(seg), len(old))
        level = math.sqrt(float((seg[:m] ** 2).mean()) / max(float((old[:m] ** 2).mean()), 1e-9))
        full = float((seg[:m] * old[:m]).sum()) / max(math.sqrt(float((seg[:m] ** 2).sum()) * float((old[:m] ** 2).sum())), 1e-9)
        return dict(sonido=k, paquete=bytes(p).hex(), segundos=seconds, begin=best[1], parecido=round(best[0], 4),
                    parecido_entero=round(full, 4), nivel=round(level, 4), suena=True, muestras=len(new))

    todo = [s for s in sounds if only is None or s["sonido"] in only]
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        done = list(pool.map(one, todo))
    report = a.out / "placa.json"
    kept = {d["sonido"]: d for d in json.loads(report.read_text(encoding="utf-8"))["sonidos"]} if only is not None and report.exists() else {}
    kept.update({d["sonido"]: d for d in done})
    rows = [kept[k] for k in sorted(kept)]
    alike = sorted(d["parecido"] for d in rows)
    levels = sorted(d["nivel"] for d in rows)
    summary = dict(sonidos=len(rows), arranque_s=BOOT, frecuencia=[312500, 13],
                   parecido_del_principio=dict(minimo=alike[0], mediana=alike[len(alike) // 2]),
                   nivel_nuevo_entre_antiguo=dict(minimo=levels[0], mediana=levels[len(levels) // 2], maximo=levels[-1]),
                   los_que_menos_se_parecen=[(d["sonido"], d["parecido"], d["nivel"]) for d in sorted(rows, key=lambda d: d["parecido"])[:12]])
    report.write_text(json.dumps(dict(resumen=summary, sonidos=rows), indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
