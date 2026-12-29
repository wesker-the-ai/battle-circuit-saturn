#!/usr/bin/env python3
"""A qué órdenes calla la orden de parar la música (fase 4), medido en MAME.

uso: sound_stops.py [--jobs 10] [--batch 60] [--delay 6] [--add] [--out work/sonido]

El juego solo manda tres órdenes de sistema (censo de sonido): FF05 (callar la música), FF06 y FF07 (volumen de la
música). FF05 no calla los efectos. En Saturn la música va por el CD y lo demás por muestras: hay que saber qué
órdenes son «de música» para el programa de sonido, porque esas se callan con FF05 y, al entrar, quitan la música
que hubiera.

Para cada orden que ocupa sus canales más de --min milisegundos se hacen dos tramos: la orden sola, y la orden con
FF05 --delay imágenes después. Se mira lo que el Z80 escribe en el chip desde 100 ms después de FF05: si sola sigue
escribiendo (o deja algún volumen puesto) y con FF05 no, FF05 la calla.

Salida: work/sonido/paradas.json: por orden, callada (true, false) o null si no se puede saber (ya había acabado).
Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import shutil
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import sound_catalog  # noqa: E402
import sound_chip  # noqa: E402

STOP_ALL = bytes.fromhex("ff00ffffffff0010ffffffffffffff")
STOP_MUSIC = bytes.fromhex("ff05ffffffff0010ffffffffffffff")
FRAME_S = 1 / 59.6
AFTER = 40                                   # imágenes que se mira después de FF05


def after(writes: list, from_us: int, channels: set) -> tuple[int, bool]:
    """Escrituras en esos canales desde from_us, y si al final queda algún volumen puesto."""
    count = 0
    volume = {}
    for us, reg, data in writes:
        if reg >= 0x80:
            continue
        n, r = reg >> 3, reg & 7
        if r == 0:
            n = (n + 1) % sound_chip.CHANNELS
        if n not in channels:
            continue
        if r == 6:
            volume[n] = data
        if us >= from_us:
            count += 1
    return count, any(volume.values())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs" / "batcir.yaml"))
    ap.add_argument("--census", type=pathlib.Path, default=ROOT / "work" / "census" / "sonido")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "sonido")
    ap.add_argument("--jobs", type=int, default=10)
    ap.add_argument("--batch", type=int, default=60)
    ap.add_argument("--delay", type=int, default=6, help="imágenes entre la orden y FF05")
    ap.add_argument("--min", type=int, default=700, help="solo las que ocupan sus canales más de estos milisegundos")
    ap.add_argument("--add", action="store_true", help="solo las órdenes que falten en paradas.json; lo demás se queda como está")
    a = ap.parse_args(argv)
    began = time.time()
    c = sound_catalog.cfg.load(a.config)
    packets, stop, times = sound_catalog.orders(a.census)
    chip = {int(e["numero"], 16): e for e in json.loads((a.out / "chip.json").read_text(encoding="utf-8"))["ordenes"]}
    codes = sorted(code for code, e in chip.items() if e["canales_tocados"] and e["ocupado_ms"] >= a.min)
    kept = json.loads((a.out / "paradas.json").read_text(encoding="utf-8"))["ordenes"] if a.add else []
    codes = [code for code in codes if f"{code:04x}" not in {e["numero"] for e in kept}]
    if a.add and not codes:
        print("no falta ninguna orden en paradas.json")
        return 0
    series = [[packets[code]] for code in codes] + [[packets[code], (a.delay, STOP_MUSIC)] for code in codes]
    which = [(code, False) for code in codes] + [(code, True) for code in codes]
    batches = [list(range(i, min(i + a.batch, len(series)))) for i in range(0, len(series), a.batch)]
    window = (a.delay + AFTER) * FRAME_S + 0.004
    from_us = int((a.delay * FRAME_S + 0.1) * 1_000_000)

    def one(k: int) -> dict:
        batch = batches[k]
        wav, marks = sound_catalog.run_batch(c, a.out, f"paradas-{k:03d}", [series[i] for i in batch], STOP_ALL, window,
                                             chip=True, gap=10)
        by = sound_chip.read_chip(wav.parent / "chip.txt")
        found = {}
        for at, i in enumerate(batch, 1):
            code, stopped = which[i]
            found[(code, stopped)] = after(by.get(at, []), from_us, set(chip[code]["canales_tocados"]))
        shutil.rmtree(wav.parent)
        return found

    result: dict = {}
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for found in pool.map(one, range(len(batches))):
            result.update(found)

    entries = []
    for code in codes:
        alone, with_stop = result[(code, False)], result[(code, True)]
        if not alone[0] and not alone[1]:
            verdict = None                               # sola ya no hace nada a esas alturas
        else:
            verdict = not with_stop[0] and not with_stop[1]
        entries.append(dict(numero=f"{code:04x}", canales=chip[code]["canales_tocados"], ff05_la_calla=verdict,
                            sola=dict(escrituras=alone[0], volumen=alone[1]),
                            con_ff05=dict(escrituras=with_stop[0], volumen=with_stop[1])))
    entries = sorted(kept + entries, key=lambda e: e["numero"])
    counts = {name: sum(e["ff05_la_calla"] is verdict for e in entries)
              for name, verdict in (("calla", True), ("no_calla", False), ("no_se_sabe", None))}
    total = dict(ordenes=len(entries), **counts, imagenes_hasta_ff05=a.delay, segundos=round(time.time() - began, 1))
    (a.out / "paradas.json").write_text(json.dumps(dict(resumen=total, ordenes=entries), indent=1), encoding="utf-8")
    print(json.dumps(total, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
