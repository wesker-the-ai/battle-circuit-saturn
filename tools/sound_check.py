#!/usr/bin/env python3
"""Comprueba la regla de sonido de Saturn contra el programa de sonido de la placa (fase 4).

uso: sound_check.py [--captures a,b] [--jobs 5] [--sound work/saturn/sonido/SOUND.BIN] [--keep]

Con las órdenes de una grabación (el censo de sonido: qué orden en qué interrupción):
  - MAME: se le mandan al Z80 de la placa a su ritmo, con el juego callado (tools/mame/sound_probe.lua), y en lo
    que el Z80 escribe en el chip se mira, orden por orden, si arranca la primera nota de su canal principal;
  - Saturn: el simulador del PC (tools/host/bc_sndsim.c, con runtime/bc_sound.h y el SOUND.BIN de verdad) dice de
    cada una si entra (con muestra o sin ella) o no entra.
Se comparan las dos cosas en las órdenes de efecto. Las diferencias esperadas: la consola calla todo al cambiar
de escena (se cuentan aparte las órdenes de los dos segundos siguientes) y en Saturn la música no ocupa canales.

Salida: work/sonido/comprobacion.json. Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import bisect
import collections
import concurrent.futures
import json
import pathlib
import shutil
import subprocess
import sys
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import sem_audit  # noqa: E402  (find_gcc)
import sound_catalog  # noqa: E402

STOP_ALL = bytes.fromhex("ff00ffffffff0010ffffffffffffff")
STARTED, PHANTOM, REJECTED, UNKNOWN, MUSIC, SYSTEM, NOTHING = range(1, 8)
AFTER_LOAD = 120                             # interrupciones tras un cambio de escena que se cuentan aparte
DEMO = 0xD0                                  # las escenas de la demostración (runtime/bc_scene.h) comparten muestras
SLACK_US = 60_000


def build_sim(gcc: str, out: pathlib.Path) -> pathlib.Path:
    out.mkdir(parents=True, exist_ok=True)
    exe = out / "bc_sndsim.exe"
    cmd = [gcc, "-O1", "-Wall", "-Wextra", "-o", str(exe), str(ROOT / "tools" / "host" / "bc_sndsim.c")]
    done = subprocess.run(cmd, capture_output=True, text=True)
    (out / "gcc.txt").write_text(done.stdout + done.stderr, encoding="utf-8")
    if done.returncode:
        sys.exit(f"no compila bc_sndsim: {out / 'gcc.txt'}")
    return exe


def starts(chip_path: pathlib.Path) -> dict[int, tuple[list, list]]:
    """Del registro del chip: por canal, cuándo se escribe cada dirección de muestra (µs) y con qué (dirección, banco)."""
    bank = [0] * 16
    at: dict[int, list] = {n: [] for n in range(16)}
    what: dict[int, list] = {n: [] for n in range(16)}
    with open(chip_path, "r") as f:
        for line in f:
            _, us, reg, data = line.split()
            reg = int(reg, 16)
            if reg >= 0x80:
                continue
            r = reg & 7
            if r == 0:
                bank[((reg >> 3) + 1) & 15] = int(data, 16) & 0x7F
            elif r == 1:
                n = reg >> 3
                at[n].append(int(us))
                what[n].append((int(data, 16), bank[n]))
    return {n: (at[n], what[n]) for n in range(16)}


def check(c: dict, exe: pathlib.Path, sound: pathlib.Path, census: pathlib.Path, capture: str, out: pathlib.Path,
          chip: dict, keep: bool, reuse: bool = False) -> dict:
    raw = np.fromfile(census / f"{capture}.bin", dtype=np.uint8).reshape(-1, 40)
    irq = raw[:, 0:4].copy().view(">u4")[:, 0].astype(np.int64)
    scene = raw[:, 4:8].copy().view(">u4")[:, 0]
    packets = [bytes(row) for row in raw[:, 8:][:, 1::2][:, :15]]
    codes = [p[0] << 8 | p[1] for p in packets]
    count = len(packets)
    # MAME: todas las órdenes en un solo tramo, cada una a sus interrupciones de la primera
    series = [packets[0]] + [(int(irq[i] - irq[0]), packets[i]) for i in range(1, count)]
    window = (int(irq[-1] - irq[0]) + 300) / sound_catalog.FRAMES_PER_SECOND
    folder = out / f"repaso-{capture}"
    if reuse and (folder / "chip.txt").exists() and (folder / "marcas.txt").exists():
        # lo que MAME dejó en una pasada anterior con --keep: las órdenes son las mismas, que salen del censo
        wav = folder / "sonido.wav"
        marks = [(int(i), float(t.replace(",", ".")), what)
                 for i, t, what in (line.split() for line in (folder / "marcas.txt").read_text().splitlines())]
    else:
        wav, marks = sound_catalog.run_batch(c, out, f"repaso-{capture}", [series], STOP_ALL, window, chip=True, rate=8000, gap=30)
    sent = [t for _, t, what in marks if what in ("manda", "sigue")]
    if len(sent) != count:
        raise SystemExit(f"{capture}: MAME ha mandado {len(sent)} órdenes de {count}")
    t_us = [int((t - sent[0]) * 1_000_000) for t in sent]
    by_channel = starts(wav.parent / "chip.txt")
    # Saturn: el simulador
    decided_path = wav.parent / "decisiones.bin"
    done = subprocess.run([str(exe), str(sound), str(census / f"{capture}.bin"), str(decided_path)],
                          capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"{capture}: el simulador ha fallado: {done.stderr}")
    stats = json.loads(done.stdout)
    decided = np.fromfile(decided_path, dtype=np.uint8)

    tally = collections.Counter()
    strict = collections.Counter()               # Saturn no deja entrar y la placa sí
    lax = collections.Counter()                  # Saturn deja entrar y la placa no
    music_on = False
    last_load = -10 ** 9
    for i in range(count):
        code = codes[i]
        if i and scene[i] != scene[i - 1] and not scene[i] >> 8 == scene[i - 1] >> 8 == DEMO:
            last_load = int(irq[i])
        if decided[i] == MUSIC:
            music_on = True
        elif code in (0xFF05, 0xFF00):
            music_on = False
        info = chip.get(code)
        if decided[i] not in (STARTED, PHANTOM, REJECTED) or not info or not info["pistas"]:
            continue
        tracks = info["pistas"]
        main = min(tracks, key=lambda ch: (tracks[ch]["empieza_ms"], int(ch)))
        want = (tracks[main]["direccion"], tracks[main]["banco"])
        at, what = by_channel[int(main)]
        k = bisect.bisect_left(at, t_us[i] - 2000)
        end = t_us[i] + tracks[main]["empieza_ms"] * 1000 + SLACK_US
        entered = False
        while k < len(at) and at[k] <= end:
            if what[k] == want:
                entered = True
                break
            k += 1
        sim = decided[i] != REJECTED
        where = "tras_cambio_de_escena" if irq[i] - last_load < AFTER_LOAD else "con_musica" if music_on else "sin_musica"
        tally[(where, "igual" if sim == entered else "saturn_no_y_placa_si" if entered else "saturn_si_y_placa_no")] += 1
        if sim != entered and where != "tras_cambio_de_escena":
            (strict if entered else lax)[f"{code:04x}"] += 1
    if not keep and not reuse:
        shutil.rmtree(wav.parent)
    result = dict(captura=capture, ordenes=count, simulador=stats)
    for where in ("sin_musica", "con_musica", "tras_cambio_de_escena"):
        result[where] = {k: tally[(where, k)] for k in ("igual", "saturn_no_y_placa_si", "saturn_si_y_placa_no")}
    result["saturn_no_y_placa_si_mas_repetidas"] = strict.most_common(12)
    result["saturn_si_y_placa_no_mas_repetidas"] = lax.most_common(12)
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs" / "batcir.yaml"))
    ap.add_argument("--census", type=pathlib.Path, default=ROOT / "work" / "census" / "sonido")
    ap.add_argument("--sounds", type=pathlib.Path, default=ROOT / "work" / "sonido")
    ap.add_argument("--sound", type=pathlib.Path, default=ROOT / "work" / "saturn" / "sonido" / "SOUND.BIN")
    ap.add_argument("--captures")
    ap.add_argument("--jobs", type=int, default=5)
    ap.add_argument("--gcc")
    ap.add_argument("--keep", action="store_true", help="no borrar lo que deja MAME (registro del chip, WAV)")
    ap.add_argument("--reuse", action="store_true",
                    help="no pasar MAME otra vez: usar lo que dejó una pasada con --keep (para probar otro SOUND.BIN)")
    ap.add_argument("--result", type=pathlib.Path, help="dónde dejar el resultado (por omisión, comprobacion.json)")
    a = ap.parse_args(argv)
    began = time.time()
    c = sound_catalog.cfg.load(a.config)
    gcc = sem_audit.find_gcc(a.gcc)
    if not gcc:
        sys.exit("no encuentro gcc: pásalo con --gcc")
    exe = build_sim(gcc, ROOT / "work" / "host" / "sonido")
    chip = {int(e["numero"], 16): e for e in json.loads((a.sounds / "chip.json").read_text(encoding="utf-8"))["ordenes"]}
    names = [p.stem for p in sound_catalog.census_files(a.census)]
    if a.captures:
        names = [n for n in names if n in a.captures.split(",")]
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        results = list(pool.map(lambda n: check(c, exe, a.sound, a.census, n, a.sounds, chip, a.keep, a.reuse), names))
    total = collections.Counter()
    for r in results:
        for where in ("sin_musica", "con_musica", "tras_cambio_de_escena"):
            for k, v in r[where].items():
                total[(where, k)] += v
    compared = sum(v for (where, _), v in total.items() if where != "tras_cambio_de_escena")
    same = sum(v for (where, k), v in total.items() if where != "tras_cambio_de_escena" and k == "igual")
    summary = dict(grabaciones=len(results), ordenes=sum(r["ordenes"] for r in results), efectos_comparados=compared,
                   iguales=same, iguales_de_cada_100=round(100 * same / max(compared, 1), 3),
                   sin_musica={k: total[("sin_musica", k)] for k in ("igual", "saturn_no_y_placa_si", "saturn_si_y_placa_no")},
                   con_musica={k: total[("con_musica", k)] for k in ("igual", "saturn_no_y_placa_si", "saturn_si_y_placa_no")},
                   tras_cambio_de_escena={k: total[("tras_cambio_de_escena", k)]
                                          for k in ("igual", "saturn_no_y_placa_si", "saturn_si_y_placa_no")},
                   sound_bin=str(a.sound).replace("\\", "/"), segundos=round(time.time() - began, 1))
    (a.result or a.sounds / "comprobacion.json").write_text(json.dumps(dict(resumen=summary, por_grabacion=results), indent=1,
                                                           ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
