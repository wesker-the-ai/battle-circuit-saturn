#!/usr/bin/env python3
"""Muestras de los sonidos que acaban (efectos, voces, sintonías), listas para el SCSP de Saturn (fase 4).

uso: sound_clips.py [--rate 11025] [--jobs 10] [--batch 24] [--only 015e,00a3] [--wav CARPETA] [--add] [--out work/sonido]

Entrada: el censo de órdenes (tools/sound_census.py), el catálogo (tools/sound_catalog.py: cuáles acaban y cuánto
duran), el repaso del chip (tools/sound_chip.py: qué órdenes suenan igual) y las muestras del juego
(work/dumps/batcir/qsound.bin; si falta, se vuelca de MAME con tools/mame/dump_region.lua).

Qué hace: de cada sonido distinto elige la orden más usada, la manda en MAME con la posición en el centro, apunta
lo que el programa de sonido escribe en el chip y lo toca con el reproductor propio (tools/qsound_render.py) en un
canal limpio. Luego baja la frecuencia a --rate, recorta el silencio, lo deja en 8 bits con el pico al máximo y
calcula el nivel (TL del SCSP) que le devuelve su volumen. Compara cada uno con lo que graba MAME (la envolvente,
cada 10 ms) para saber si el reproductor ha hecho lo mismo.

Niveles: una voz en el centro sale por cada altavoz a 0,75 de su valor (la mediana de lo medido contra MAME en los
300 sonidos: de 0,56 a 0,93 según el timbre, porque el efecto 3D suma una parte filtrada); el eco, a 1,28 veces eso
(en MAME sale a 1,0 por la izquierda y a 0,8, filtrado, por la derecha).

Salida, en work/sonido/: efectos-24k.f32 (cada sonido en un canal, a 24.038 muestras por segundo, en coma flotante de
32 bits y en las unidades de 16 bits de MAME: de ahí saca tools/sound_packs.py las muestras a la frecuencia que
elija), efectos.bin (los mismos a --rate, 8 bits con signo, para saber cuánto ocupan) y efectos.json (por sonido:
órdenes que lo usan, dónde está, bytes, TL, duración, parecido con MAME, y qué parte de su energía queda por
encima de cada banda). Con --wav, además un WAV por sonido para escucharlo. Con --add se hacen solo los sonidos que
falten, que van detrás de los que hay; los que ya están no se tocan. Todo deriva del ROM: se queda en work/.
Nadie ha escuchado estas muestras.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import math
import os
import pathlib
import shutil
import subprocess
import sys
import time
import wave

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import qsound_render  # noqa: E402
import sound_catalog  # noqa: E402
import sound_chip  # noqa: E402

VOICE_GAIN = 0.75                           # una voz en el centro, por altavoz
RATES = (5512, 6615, 8000, 9600, 11025, 13230, 16000, 19200, 22050)
ECHO_GAIN = 1.28                            # el eco respecto a las voces
SCSP_FULL = 127 * 256                       # una muestra de 8 bits al máximo, con TL 0
TL_STEP_DB = 0.375
TRIM_DB = -45.0                             # por debajo de esto respecto al pico se recorta (8 bits no dan para más)
CENTRE = 0x10
MAME_DELAY_S = 0.0021                       # lo que tarda el DSP de MAME en sacar una muestra (medido)


def sample_rom(c: dict) -> np.ndarray:
    path = ROOT / "work" / "dumps" / sound_catalog.cfg.get(c, "game.set") / "qsound.bin"
    if not path.exists():
        folder = ROOT / "work" / "sonido" / "region"
        folder.mkdir(parents=True, exist_ok=True)
        sound_catalog.mame_golden_run.seed(c, folder)
        env = dict(os.environ, BC_REGION=":qsound", BC_REGION_OUT=path.as_posix())
        cmd = [sound_catalog.cfg.get(c, "paths.mame_exe") or "mame", sound_catalog.cfg.get(c, "game.set"),
               "-rompath", sound_catalog.cfg.get(c, "paths.rompath") or ".", "-video", "none", "-sound", "none",
               "-nothrottle", "-skip_gameinfo", "-autoboot_delay", "0", "-nvram_directory", str(folder / "nvram"),
               "-cfg_directory", str(folder / "cfg"), "-autoboot_script", str(ROOT / "tools" / "mame" / "dump_region.lua")]
        done = subprocess.run(cmd, env=env, cwd=ROOT, capture_output=True, text=True, timeout=900)
        if done.returncode or not path.exists():
            sys.exit("no se han podido volcar las muestras de MAME: " + (done.stdout + done.stderr)[-300:])
    rom = np.fromfile(path, dtype=np.uint8)
    if len(rom) & (len(rom) - 1):
        sys.exit(f"{path}: el tamaño no es potencia de dos")
    return rom


def envelope(x: np.ndarray, block: int) -> np.ndarray:
    n = len(x) // block
    return np.sqrt((x[:n * block].reshape(n, block) ** 2).mean(axis=1)) if n else np.zeros(0)


def make_clip(writes: list, rom: np.ndarray, seconds: float, rate: int, mame: np.ndarray | None, mame_rate: int) -> dict:
    dry, wet, info = qsound_render.render(writes, rom, seconds)
    mono = dry.astype(np.float64) + ECHO_GAIN * wet.astype(np.float64)
    found = dict(voces=len(info["voces"]), eco=bool(info["eco"]))
    if mame is not None and len(mame):
        # parecido con MAME: la envolvente del reproductor contra la potencia media de los dos altavoces
        mine = qsound_render.resample(mono, qsound_render.RATE, mame_rate)
        shift = int(MAME_DELAY_S * mame_rate)
        side = np.sqrt((mame[shift:] ** 2).mean(axis=1))
        a, b = envelope(mine, mame_rate // 100), envelope(side, mame_rate // 100)
        n = min(len(a), len(b))
        if n > 3 and a[:n].std() > 0 and b[:n].std() > 0:
            found["parecido_envolvente"] = round(float(np.corrcoef(a[:n], b[:n])[0, 1]), 4)
            found["nivel_mame_entre_propio"] = round(float(np.sqrt((b[:n] ** 2).sum() / max((a[:n] ** 2).sum(), 1e-9))), 4)
    top = float(np.abs(mono).max()) if len(mono) else 0.0
    if top < 1.0:
        return dict(found, bytes=0, segundos=0.0, pico=0.0, tl=255, datos=b"", entero=np.zeros(0, dtype=np.float32))
    # el sonido entero a la frecuencia del chip, recortado, y con el nivel que tiene que salir por cada altavoz
    loud = np.nonzero(np.abs(mono) > top * 10 ** (TRIM_DB / 20))[0]
    whole = mono[max(0, int(loud[0]) - 48):min(len(mono), int(loud[-1]) + 240)] * VOICE_GAIN
    spectrum = np.abs(np.fft.rfft(whole)) ** 2
    freq = np.fft.rfftfreq(len(whole), 1 / qsound_render.RATE)
    found["energia_por_encima"] = {str(r): round(float(spectrum[freq > 0.45 * r].sum() / max(spectrum.sum(), 1e-9)), 5)
                                   for r in RATES}
    found["entero"] = whole.astype(np.float32)
    out = qsound_render.resample(mono, qsound_render.RATE, rate)
    peak = float(np.abs(out).max()) if len(out) else 0.0
    loud = np.nonzero(np.abs(out) > peak * 10 ** (TRIM_DB / 20))[0]
    first, last = max(0, int(loud[0]) - rate // 500), min(len(out), int(loud[-1]) + rate // 100)
    cut = out[first:last]
    if len(cut) & 1:
        cut = np.append(cut, 0.0)
    data = np.clip(np.rint(cut / peak * 127), -127, 127).astype(np.int8)
    level = VOICE_GAIN * peak / SCSP_FULL                      # lo que tiene que salir, respecto al máximo del SCSP
    tl = 0 if level >= 1 else min(255, int(round(-20 * math.log10(level) / TL_STEP_DB)))
    return dict(found, bytes=len(data), segundos=round(len(data) / rate, 3), empieza_ms=round(1000 * first / rate, 1),
                pico=round(peak, 1), tl=tl, se_queda_corto_de_nivel=bool(level > 1), datos=data.tobytes())


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs" / "batcir.yaml"))
    ap.add_argument("--census", type=pathlib.Path, default=ROOT / "work" / "census" / "sonido")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "sonido")
    ap.add_argument("--rate", type=int, default=11025)
    ap.add_argument("--jobs", type=int, default=10)
    ap.add_argument("--batch", type=int, default=24)
    ap.add_argument("--only")
    ap.add_argument("--wav", type=pathlib.Path, help="carpeta donde dejar un WAV por sonido, para escucharlo")
    ap.add_argument("--add", action="store_true", help="solo los sonidos que falten en efectos.json; lo demás se queda como está")
    a = ap.parse_args(argv)
    began = time.time()
    c = sound_catalog.cfg.load(a.config)
    packets, stop, times = sound_catalog.orders(a.census)
    for name in ("catalogo.json", "chip.json"):
        if not (a.out / name).exists():
            sys.exit(f"falta {name}: tools/sound_catalog.py y tools/sound_chip.py")
    catalog = {int(e["numero"], 16): e for e in json.loads((a.out / "catalogo.json").read_text(encoding="utf-8"))["ordenes"]}
    chip = {int(e["numero"], 16): e for e in json.loads((a.out / "chip.json").read_text(encoding="utf-8"))["ordenes"]}
    rom = sample_rom(c)

    groups: dict[str, list[int]] = collections.defaultdict(list)
    for code, e in sorted(catalog.items()):
        if e["clase"] == "acaba" and chip[code]["arranques"]:
            groups[chip[code]["firma_sin_canal"]].append(code)
    if a.only:
        wanted = {int(x, 16) for x in a.only.split(",")}
        groups = {k: v for k, v in groups.items() if wanted & set(v)}
    kept = json.loads((a.out / "efectos.json").read_text(encoding="utf-8"))["sonidos"] if a.add else []
    for s in kept:                               # puede haber órdenes nuevas que suenan igual que algo que ya está
        codes = groups.pop(s["firma"])
        s.update(numeros=[f"{code:04x}" for code in codes], veces_en_el_censo=sum(times[code] for code in codes))
    sounds = []
    for firm, codes in groups.items():
        lead = max(codes, key=lambda code: (times[code], -code))
        sounds.append(dict(firma=firm, numeros=codes, representante=lead,
                           dura=max(catalog[code]["dura_s"] for code in codes)))
    sounds.sort(key=lambda s: (s["dura"], s["representante"]))
    batches = [sounds[i:i + a.batch] for i in range(0, len(sounds), a.batch)]
    mame_rate = sound_catalog.RATE

    def one(k: int) -> list[dict]:
        batch = batches[k]
        window = max(s["dura"] for s in batch) + 1.0
        orders = []
        for s in batch:
            p = bytearray(packets[s["representante"]])
            p[7] = CENTRE
            orders.append(bytes(p))
        wav, marks = sound_catalog.run_batch(c, a.out, f"clips-{k:03d}", orders, stop, window, chip=True)
        by = sound_chip.read_chip(wav.parent / "chip.txt")
        with wave.open(str(wav), "rb") as w:
            data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").reshape(-1, w.getnchannels()).astype(np.float64)
        sent = {i: t for i, t, what in marks if what == "manda"}
        done = []
        for i, s in enumerate(batch, 1):
            seconds = s["dura"] + 0.6
            seg = data[int(sent[i] * mame_rate):int((sent[i] + seconds) * mame_rate)]
            done.append(dict(s, **make_clip(by.get(i, []), rom, seconds, a.rate, seg - seg.mean(axis=0), mame_rate)))
        shutil.rmtree(wav.parent)
        return done

    made = []
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for done in pool.map(one, range(len(batches))):
            made += done
    made.sort(key=lambda s: s["representante"])
    blob = bytearray((a.out / "efectos.bin").read_bytes() if kept else b"")
    whole = [np.fromfile(a.out / "efectos-24k.f32", dtype="<f4")] if kept else []
    whole_at = sum(map(len, whole))
    entries = list(kept)
    if a.wav:
        a.wav.mkdir(parents=True, exist_ok=True)
    for index, s in enumerate(made, len(kept)):
        data = s.pop("datos")
        full = s.pop("entero")
        codes = s.pop("numeros")
        entries.append(dict(sonido=index, numeros=[f"{code:04x}" for code in codes],
                            representante=f"{s.pop('representante'):04x}", veces_en_el_censo=sum(times[code] for code in codes),
                            desde=len(blob), entero_desde=whole_at, entero_muestras=len(full),
                            **{k: v for k, v in s.items() if k != "dura"}))
        blob += data
        whole.append(full)
        whole_at += len(full)
        if a.wav and len(full):
            with wave.open(str(a.wav / f"{entries[-1]['representante']}.wav"), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(int(round(qsound_render.RATE)))
                w.writeframes(np.clip(np.rint(full), -32768, 32767).astype("<i2").tobytes())
    like = [e["parecido_envolvente"] for e in entries if "parecido_envolvente" in e]
    level = [e["nivel_mame_entre_propio"] for e in entries if "nivel_mame_entre_propio" in e]
    q = lambda v, p: round(float(np.percentile(v, p)), 3) if v else None
    total = dict(sonidos=len(entries), ordenes=sum(len(e["numeros"]) for e in entries), muestras_por_segundo=a.rate,
                 bytes=len(blob), segundos=round(sum(e["segundos"] for e in entries), 1),
                 sin_sonido=sum(e["bytes"] == 0 for e in entries), con_eco=sum(e["eco"] for e in entries),
                 se_quedan_cortos_de_nivel=sum(bool(e.get("se_queda_corto_de_nivel")) for e in entries),
                 parecido_con_mame=dict(minimo=q(like, 0), percentil_5=q(like, 5), mediana=q(like, 50),
                                        por_debajo_de_0_9=sum(x < 0.9 for x in like)),
                 nivel_mame_entre_propio=dict(percentil_5=q(level, 5), mediana=q(level, 50), percentil_95=q(level, 95)),
                 ganancia_de_voz=VOICE_GAIN, ganancia_de_eco=ECHO_GAIN, recorte_db=TRIM_DB,
                 tiempo_s=round(time.time() - began, 1))
    if not a.only:
        (a.out / "efectos.bin").write_bytes(bytes(blob))
        np.concatenate(whole).astype("<f4").tofile(a.out / "efectos-24k.f32")
        (a.out / "efectos.json").write_text(json.dumps(dict(resumen=total, sonidos=entries), indent=1, ensure_ascii=False),
                                            encoding="utf-8")
    else:
        for e in entries:
            print(json.dumps(e, ensure_ascii=False))
    print(json.dumps(total, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
