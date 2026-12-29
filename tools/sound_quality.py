#!/usr/bin/env python3
"""Las versiones de cada efecto, de menos a más bytes, y cuánto se oye en cada una (fase 4).

uso: sound_quality.py [--sounds work/sonido] [--jobs 8]

Un sonido guardado a menos frecuencia ocupa menos, pero pierde agudos. Además, el SCSP lo toca uniendo las muestras con
rectas: eso apaga lo que queda cerca del borde de la banda y pone por encima copias de lo de abajo. También ocupa menos
sin el final, que en muchos es una cola larga y floja. Aquí cada sonido se guarda a cada frecuencia de
tools/sound_packs.py como lo hace él, a 8 bits, se toca como el SCSP y se compara con el sonido entero, acabándolo en
varios sitios.

La medida es de volumen percibido, no de energía: los agudos llevan poca energía y se oyen mucho. En trozos de 46 ms y
bandas de Bark, la potencia de cada banda pasa a volumen elevándola a 0,23, sin contar lo que queda por debajo del
umbral del oído ni lo que tapan las bandas de más abajo. La nota de una versión es la parte del volumen del sonido
entero que conserva, menos la mitad del que añade y no estaba: 1 es igual y 0 es como no tenerlo.

De todas las versiones solo quedan las que merece la pena elegir: las que, por los bytes que gastan de más sobre otra,
dan más nota que cualquier mezcla de las demás (la envolvente convexa de nota y bytes).

Entra: efectos.json y efectos-24k.f32 (tools/sound_clips.py). Sale: calidad.json, que usa tools/sound_packs.py para
decidir qué sonidos lleva cada escena y en qué versión. Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import qsound_render  # noqa: E402
import sound_packs  # noqa: E402

OUT_RATE = 44100                               # la del SCSP
BLOCK = 2048
BARK = np.array([0, 100, 200, 300, 400, 510, 630, 770, 920, 1080, 1270, 1480, 1720, 2000, 2320, 2700, 3150, 3700, 4400, 5300,
                 6400, 7700, 9500, 12000, 15500], dtype=np.float64)
FULL_DB = 90.0                                 # a cuánto suena una onda a toda escala, para el umbral del oído
ADDED = 0.5                                    # lo que resta el volumen que no estaba en el sonido entero
ENDS = (0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 1.0)      # dónde se acaba: cuando ya ha sonado esa parte del volumen
LEAST = 0.4                                    # con menos nota que esta no se parece al sonido


def bands(x: np.ndarray) -> np.ndarray:
    """El volumen percibido de un sonido a 44,1 kHz, por trozos y bandas."""
    x = np.concatenate([x, np.zeros(BLOCK)])
    blocks = np.lib.stride_tricks.sliding_window_view(x, BLOCK)[::BLOCK // 2] * np.hanning(BLOCK)
    power = np.abs(np.fft.rfft(blocks, axis=1)) ** 2 * 4 / (0.375 * BLOCK * BLOCK)      # una onda de amplitud A suma A²
    line = np.fft.rfftfreq(BLOCK, 1 / OUT_RATE)
    first = np.searchsorted(line, BARK)
    energy = np.add.reduceat(power, first[:-1], axis=1)
    energy[:, -1] = power[:, first[-2]:first[-1]].sum(axis=1)
    level = 10 * np.log10(energy / 32768.0 ** 2 + 1e-12) + FULL_DB
    khz = np.sqrt(np.maximum(BARK[:-1], 50) * BARK[1:]) / 1000
    quiet = 3.64 * khz ** -0.8 - 6.5 * np.exp(-0.6 * (khz - 3.3) ** 2) + 1e-3 * khz ** 4           # umbral en silencio (Terhardt)
    hidden = np.tile(quiet, (len(level), 1))
    for b in range(1, level.shape[1]):                      # cada banda tapa a las de arriba: 16 dB menos en la siguiente y 10 en cada una más
        hidden[:, b] = np.maximum(quiet[b], np.maximum(level[:, b - 1] - 6, hidden[:, b - 1]) - 10)
    return np.where(level > hidden, 10 ** (0.023 * level) - 10 ** (0.023 * hidden), 0.0)


def played(x: np.ndarray, rate: int) -> np.ndarray:
    """El sonido guardado a esa frecuencia, a 8 bits a toda escala, y tocado por el SCSP."""
    hz = sound_packs.real_rate(sound_packs.rate_word(rate))
    y = qsound_render.resample(x, qsound_render.RATE, hz)
    top = max(float(np.abs(y).max()), 1e-9)
    y = np.rint(y / top * 127) * top / 127
    at = np.arange(int(len(x) * OUT_RATE / qsound_render.RATE)) * hz / OUT_RATE
    return np.interp(at, np.arange(len(y) + 1), np.append(y, 0.0))


def worth_keeping(versions: list) -> list:
    """La envolvente convexa, desde no llevar el sonido: cada versión da más nota por byte de más que la siguiente."""
    hull = [(0, 0.0)]
    for v in sorted(versions, key=lambda v: (v[2], -v[3])):
        while len(hull) > 1 and (hull[-1][1] - hull[-2][1]) * (v[2] - hull[-1][0]) <= (v[3] - hull[-1][1]) * (hull[-1][0] - hull[-2][0]):
            hull.pop()
        if v[3] > hull[-1][1] and v[2] > hull[-1][0]:
            hull.append((v[2], v[3], v))
    return [h[2] for h in hull[1:]]


def grade(job: tuple) -> tuple[int, list]:
    """[frecuencia, muestras a 24 kHz hasta donde llega, bytes, nota] de cada versión que merece la pena."""
    folder, k, start, count = job
    x = np.fromfile(pathlib.Path(folder) / "efectos-24k.f32", dtype="<f4", count=count, offset=4 * start).astype(np.float64)
    x *= sound_packs.GAIN
    whole = bands(qsound_render.resample(x, qsound_render.RATE, OUT_RATE))
    so_far = np.cumsum(whole.sum(axis=1))
    total = max(float(so_far[-1]), 1e-9)
    ends = sorted({count if part == 1.0 else
                   min(count, int((np.searchsorted(so_far, part * total) + 1) * (BLOCK // 2) * qsound_render.RATE / OUT_RATE)) for part in ENDS})
    out = []
    for rate in sound_packs.RATES:
        fits = [end for end in ends if sound_packs.size_at(end, rate) <= 0xFFFF]     # lo que cabe en una voz
        if not fits:
            continue
        mine = bands(played(x[:fits[-1]], rate))
        n = min(len(whole), len(mine))
        score = np.cumsum((np.minimum(whole[:n], mine[:n]) - ADDED * np.maximum(mine[:n] - whole[:n], 0)).sum(axis=1)) / total
        for end in fits:
            at = min(n - 1, int(end * OUT_RATE / qsound_render.RATE / (BLOCK // 2)) - 1) if end < fits[-1] else n - 1
            out.append([rate, end, sound_packs.size_at(end, rate), round(float(score[max(at, 0)]), 4)])
    return k, worth_keeping([v for v in out if v[3] >= LEAST])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sounds", type=pathlib.Path, default=ROOT / "work" / "sonido")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args(argv)
    sounds = json.loads((a.sounds / "efectos.json").read_text(encoding="utf-8"))["sonidos"]
    jobs = [(str(a.sounds), s["sonido"], s["entero_desde"], s["entero_muestras"]) for s in sounds if s["bytes"]]
    jobs.sort(key=lambda j: -j[3])
    with concurrent.futures.ProcessPoolExecutor(a.jobs) as pool:
        grades = dict(pool.map(grade, jobs))
    out = dict(ganancia=sound_packs.GAIN, resta_lo_que_se_anade=ADDED, version=["frecuencia", "muestras a 24 kHz", "bytes", "nota"],
               sonidos=[dict(sonido=k, firma=sounds[k]["firma"], versiones=grades[k]) for k in sorted(grades)])
    (a.sounds / "calidad.json").write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    least, most = [g[0] for g in grades.values() if g], [g[-1] for g in grades.values() if g]
    print(json.dumps(dict(sonidos=len(grades), sin_version=[sounds[k]["representante"] for k, g in grades.items() if not g],
                          versiones_por_sonido=round(sum(map(len, grades.values())) / len(grades), 1),
                          con_la_menor=dict(bytes=sum(v[2] for v in least), nota=round(float(np.mean([v[3] for v in least])), 3)),
                          con_la_mayor=dict(bytes=sum(v[2] for v in most), nota=round(float(np.mean([v[3] for v in most])), 3))),
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
