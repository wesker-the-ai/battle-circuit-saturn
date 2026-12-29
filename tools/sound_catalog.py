#!/usr/bin/env python3
"""Catálogo de las órdenes de sonido del juego, grabadas de MAME (fase 4).

uso: sound_catalog.py [--jobs 8] [--window 8] [--long 150] [--batch 24] [--only 0041,015e] [--out work/sonido]
                      [--keep-wav] [--add]

Entrada: el censo de órdenes de sonido (tools/sound_census.py: work/census/sonido/GRABACION.bin), del que sale,
para cada número de sonido que el juego ha mandado en las grabaciones, la orden entera más repetida, y la orden de
callar todo (la primera que manda el juego al arrancar). Los números que las grabaciones no piden salen, si los hay, de
los demás censos: la demostración entera (tools/demo_census.py), las partidas al azar y las escenas sin saltar
(tools/sound_play.py) y las partidas perdidas (tools/sound_lose.py). Y los que no pide ninguno, las voces japonesas y
algunas del tercer y el cuarto jugador, de tools/sound_voices.py.

Con --add solo se miden los números que falten en catalogo.json y lo demás se queda como está. Los pasos que vienen
detrás (sound_chip, sound_stops, sound_cuts, sound_clips, sound_music) tienen la misma opción.

Qué hace: lanza MAME sin imagen (tools/mame/sound_probe.lua): el juego arranca, se cortan sus órdenes de sonido y
se mandan las del censo una a una, cada una --window segundos, con la de callar entre ellas. MAME graba el sonido
(-wavwrite) y aquí se mide cada tramo. Las que siguen sonando al acabar su tramo se repiten con --long segundos,
para separar la música (sigue) de lo que acaba.

Hay órdenes que la de callar no calla, y otras que duran más que su tramo: lo que suena de ellas ensucia la medida
de las que van detrás en la misma ejecución de MAME (y por prioridad pueden no dejarlas sonar). Las que iban detrás
de una de esas se repiten en ejecuciones limpias, y el pase largo va de una en una.

Salida: work/sonido/catalogo.json. Por orden: si suena, cuándo empieza, cuánto dura, si sigue al acabar el tramo,
nivel de pico y medio, reparto entre los dos altavoces, y si la orden de callar la calla. Los WAV se borran salvo
--keep-wav. Todo deriva del ROM: se queda en work/.

Origen de las cifras: MAME 0.289, con el procesador de sonido y el QSound emulados. No es una prueba de escucha.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time
import wave

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cps2saturn" / "tools"))
sys.dont_write_bytecode = True          # el clon del kit se queda como está
import cfg  # noqa: E402
import mame_golden_run  # noqa: E402

RATE = 24000
FRAMES_PER_SECOND = 59.6
BLOCK = 240                              # 10 ms
FLOOR = 1.0e-4                           # nivel medio de un bloque por debajo del cual es silencio (-80 dB)


def census_files(census: pathlib.Path) -> list[pathlib.Path]:
    """Los censos de las grabaciones que dice el resumen (lo demás que haya en la carpeta no cuenta)."""
    summary = census / "resumen.json"
    if not summary.exists():
        sys.exit("no hay censo de sonido: tools/sound_census.py")
    names = [g["captura"] for g in json.loads(summary.read_text(encoding="utf-8"))["por_grabacion"]]
    return [census / f"{name}.bin" for name in names]


def more_files(census: pathlib.Path, voices: bool = True) -> list[pathlib.Path]:
    """Los censos que no son de las grabaciones: la demostración entera, las partidas al azar, las escenas sin saltar y
    las partidas perdidas. Y, con voices, las órdenes que ninguno pide (tools/sound_voices.py)."""
    out = sorted(census.glob("demo-*.bin"))
    for name in ("sonido-azar", "sonido-escenas"):
        summary = census.parent / name / "resumen.json"
        if summary.exists():
            out += [summary.parent / f"{g['partida']}.bin" for g in json.loads(summary.read_text(encoding="utf-8"))["partidas"]]
    out += sorted((census.parent / "sonido-perder").glob("*.bin"))
    return out + sorted((census.parent / "sonido-voces").glob("faltan.bin")) if voices else out


def orders(census: pathlib.Path, voices: bool = True) -> tuple[dict[int, bytes], bytes, dict[int, int]]:
    """Por número de sonido, la orden entera más repetida; la de callar; cuántas veces sale cada número. De los censos que
    no son de las grabaciones solo cuentan los números que ellas no piden. voices: como en more_files."""
    seen: dict[int, collections.Counter] = {}
    first = None
    for path in census_files(census):
        packets = np.fromfile(path, dtype=np.uint8).reshape(-1, 40)[:, 8:][:, 1::2]
        if first is None and len(packets):
            first = bytes(packets[0][:15])
        for row in packets:
            code = int(row[0]) << 8 | int(row[1])
            seen.setdefault(code, collections.Counter())[bytes(row[:15])] += 1
    if not seen:
        sys.exit("no hay censo de sonido: tools/sound_census.py")
    known = np.zeros(0x10000, dtype=bool)
    known[list(seen)] = known[0xff00:] = True
    for path in more_files(census, voices):
        raw = np.fromfile(path, dtype=np.uint8).reshape(-1, 40)
        for row in raw[~known[raw[:, 9].astype(np.int64) << 8 | raw[:, 11]]][:, 8:][:, 1::2]:
            seen.setdefault(int(row[0]) << 8 | int(row[1]), collections.Counter())[bytes(row[:15])] += 1
    if first[0] != 0xff:
        sys.exit("la primera orden del censo no es de sistema: no sé cuál calla todo")
    return ({code: c.most_common(1)[0][0] for code, c in seen.items() if code >> 8 != 0xff}, first,
            {code: sum(c.values()) for code, c in seen.items()})


def run_batch(c: dict, out: pathlib.Path, name: str, packets: list, stop: bytes, window: float,
              chip: bool = False, rate: int = RATE, gap: int = 60) -> tuple[pathlib.Path, list]:
    """Una ejecución de MAME con esas órdenes. Devuelve el WAV y las marcas (índice, segundos, cosa).

    Cada elemento de packets es una orden (15 bytes) o una lista [orden, (imágenes, orden), ...]: las siguientes se
    mandan esas imágenes después de la primera, en el mismo tramo.
    Con chip, deja además en la carpeta chip.txt: lo que el Z80 escribe en el QSound mientras suena cada orden."""
    folder = out / name
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    mame_golden_run.seed(c, folder)
    lines = []
    for p in packets:
        steps = [p] if isinstance(p, (bytes, bytearray)) else p
        lines.append(" ".join([bytes(steps[0]).hex()] + [f"{at}:{bytes(order).hex()}" for at, order in steps[1:]]))
    (folder / "lista.txt").write_text("".join(line + "\n" for line in lines), encoding="ascii")
    env = dict(os.environ, BC_SOUND_LIST=(folder / "lista.txt").as_posix(), BC_SOUND_STOP=stop.hex(),
               BC_SOUND_OUT=(folder / "marcas.txt").as_posix(), BC_SOUND_WINDOW=str(int(window * FRAMES_PER_SECOND)),
               BC_SOUND_QS=(folder / "chip.txt").as_posix() if chip else "", BC_SOUND_GAP=str(gap))
    cmd = [cfg.get(c, "paths.mame_exe") or "mame", cfg.get(c, "game.set"), "-rompath", cfg.get(c, "paths.rompath") or ".",
           "-video", "none", "-sound", "none", "-nothrottle", "-skip_gameinfo", "-autoboot_delay", "0",
           "-keyboardprovider", "none", "-mouseprovider", "none", "-joystickprovider", "none", "-lightgunprovider", "none",
           "-samplerate", str(rate), "-wavwrite", str(folder / "sonido.wav"),
           "-nvram_directory", str(folder / "nvram"), "-cfg_directory", str(folder / "cfg"),
           "-state_directory", str(folder / "sta"), "-autoboot_script", str(ROOT / "tools" / "mame" / "sound_probe.lua")]
    done = subprocess.run(cmd, env=env, cwd=ROOT, capture_output=True, text=True, timeout=7200)
    (folder / "mame.txt").write_text(done.stdout + done.stderr, encoding="utf-8", errors="replace")
    marks_path = folder / "marcas.txt"
    if done.returncode or not marks_path.exists():
        sys.exit(f"MAME ha fallado en {name} (código {done.returncode}): {folder / 'mame.txt'}")
    # los segundos pueden venir con coma decimal: Lua escribe los números como el idioma del sistema
    marks = [(int(i), float(t.replace(",", ".")), what)
             for i, t, what in (line.split() for line in marks_path.read_text().splitlines())]
    if not marks or marks[-1][2] != "fin":
        sys.exit(f"{name}: el sondeo no ha llegado al final")
    return folder / "sonido.wav", marks


def ac_level(samples: np.ndarray) -> np.ndarray:
    """Nivel medio de cada bloque de 10 ms sin su componente continua (el chip deja un resto fijo al callar)."""
    blocks = len(samples) // BLOCK
    if not blocks:
        return np.zeros(0)
    cut = samples[:blocks * BLOCK].reshape(blocks, BLOCK, 2)
    return np.sqrt(((cut - cut.mean(axis=1, keepdims=True)) ** 2).mean(axis=(1, 2)))


def measure(wav: pathlib.Path, marks: list, count: int) -> list[dict]:
    with wave.open(str(wav), "rb") as w:
        rate, channels = w.getframerate(), w.getnchannels()
        data = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").reshape(-1, channels).astype(np.float64) / 32768.0
    if channels == 1:
        data = np.repeat(data, 2, axis=1)
    sent = {i: t for i, t, what in marks if what == "manda"}
    quiet = sorted(t for i, t, what in marks if what == "calla")
    out = []
    for index in range(1, count + 1):
        start = sent[index]
        end = min(t for t in quiet if t > start)
        after = min((t for i, t, what in marks if what in ("manda", "fin") and t > end), default=end)
        seg = data[int(start * rate):int(end * rate)]
        tail = data[int((end + 0.25) * rate):int(after * rate)]      # tras callar: un cuarto de segundo de margen
        blocks = len(seg) // BLOCK
        level = ac_level(seg)
        loud = np.nonzero(level > FLOOR)[0]
        info = dict(suena=bool(len(loud)), tramo_s=round(end - start, 3))
        if len(loud):
            power = (seg ** 2).mean(axis=0)
            info.update(empieza_s=round(loud[0] * BLOCK / rate, 3), acaba_s=round((loud[-1] + 1) * BLOCK / rate, 3),
                        sigue_al_acabar_el_tramo=bool(loud[-1] >= blocks - 25),
                        bloques_con_sonido_pct=round(100.0 * len(loud) / blocks, 1),
                        pico=round(float(np.abs(seg).max()), 4), medio=round(float(np.sqrt((seg ** 2).mean())), 5),
                        izquierda_pct=round(100.0 * float(power[0] / max(power.sum(), 1e-12)), 1))
        if len(tail) > BLOCK:
            info["suena_tras_callar"] = bool((ac_level(tail) > FLOOR).any())
        out.append(info)
    return out


def sweep(c: dict, out: pathlib.Path, tag: str, codes: list[int], packets: dict, stop: bytes, window: float, batch: int,
          jobs: int, keep: bool) -> dict[int, dict]:
    groups = [codes[i:i + batch] for i in range(0, len(codes), batch)]
    result: dict[int, dict] = {}

    def one(k: int) -> dict[int, dict]:
        group = groups[k]
        wav, marks = run_batch(c, out, f"{tag}-{k:03d}", [packets[code] for code in group], stop, window)
        found = dict(zip(group, measure(wav, marks, len(group))))
        if not keep:
            wav.unlink()
        return found

    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for found in pool.map(one, range(len(groups))):
            result.update(found)
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs" / "batcir.yaml"))
    ap.add_argument("--census", type=pathlib.Path, default=ROOT / "work" / "census" / "sonido")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "sonido")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--window", type=float, default=8.0)
    ap.add_argument("--long", type=float, default=150.0, help="segundos del segundo pase, para las que siguen sonando (0: sin él)")
    ap.add_argument("--batch", type=int, default=24)
    ap.add_argument("--only", help="solo estos números de sonido (hexadecimal, separados por comas)")
    ap.add_argument("--keep-wav", action="store_true")
    ap.add_argument("--add", action="store_true", help="solo los números que falten en catalogo.json; lo demás se queda como está")
    a = ap.parse_args(argv)
    began = time.time()
    c = cfg.load(a.config)
    packets, stop, times = orders(a.census)
    codes = sorted(packets)
    if a.only:
        codes = [int(x, 16) for x in a.only.split(",")]
        missing = [f"{x:04x}" for x in codes if x not in packets]
        if missing:
            sys.exit("no están en el censo: " + " ".join(missing))
    kept = json.loads((a.out / "catalogo.json").read_text(encoding="utf-8"))["ordenes"] if a.add else []
    codes = [code for code in codes if f"{code:04x}" not in {e["numero"] for e in kept}]
    if a.add and not codes:
        print("no falta ningún número en el catálogo")
        return 0
    a.out.mkdir(parents=True, exist_ok=True)
    short = sweep(c, a.out, "corto", codes, packets, stop, a.window, a.batch, a.jobs, a.keep_wav)
    spills = lambda code: bool(short[code].get("sigue_al_acabar_el_tramo") or short[code].get("suena_tras_callar"))
    groups = [codes[i:i + a.batch] for i in range(0, len(codes), a.batch)]
    repeated = 0
    for again in range(4):
        dirty = []
        for group in groups:
            first = next((k for k, code in enumerate(group) if spills(code)), None)
            if first is not None:
                dirty += [code for code in group[first + 1:] if not spills(code)]
        if not dirty:
            break
        repeated += len(dirty)
        short.update(sweep(c, a.out, f"limpio{again}", dirty, packets, stop, a.window, a.batch, a.jobs, a.keep_wav))
        groups = [dirty[i:i + a.batch] for i in range(0, len(dirty), a.batch)]
    going = [code for code in codes if short[code].get("sigue_al_acabar_el_tramo")]
    long = sweep(c, a.out, "largo", going, packets, stop, a.long, 1, a.jobs, a.keep_wav) if a.long and going else {}
    entries = []
    for code in codes:
        e = dict(numero=f"{code:04x}", veces_en_el_censo=times[code], orden=packets[code].hex(), corto=short[code])
        if code in long:
            e["largo"] = long[code]
        last = long.get(code, short[code])
        e["clase"] = ("muda" if not short[code]["suena"] else "sigue" if last.get("sigue_al_acabar_el_tramo") else "acaba")
        e["dura_s"] = None if e["clase"] != "acaba" else last["acaba_s"]
        entries.append(e)
    entries = sorted(kept + entries, key=lambda e: e["numero"])
    ends = [e["dura_s"] for e in entries if e["clase"] == "acaba"]
    total = dict(ordenes=len(entries), mudas=sum(e["clase"] == "muda" for e in entries),
                 acaban=len(ends), siguen_sonando=sum(e["clase"] == "sigue" for e in entries),
                 segundos_de_las_que_acaban=round(sum(ends), 1),
                 acaban_en_menos_de={str(s): sum(d <= s for d in ends) for s in (0.5, 1, 2, 4, 8, 30, 150)},
                 no_las_calla_la_orden_de_callar=sum(bool(e["corto"].get("suena_tras_callar")) for e in entries),
                 repetidas_en_limpio=repeated,
                 ventana_s=a.window, ventana_larga_s=a.long, orden_de_callar=stop.hex(), muestras_por_segundo=RATE,
                 segundos=round(time.time() - began, 1))
    plain = lambda o: o.item()                      # números de numpy
    (a.out / "catalogo.json").write_text(json.dumps(dict(resumen=total, ordenes=entries), indent=1, ensure_ascii=False,
                                                    default=plain), encoding="utf-8")
    print(json.dumps(total, ensure_ascii=False, default=plain))
    return 0


if __name__ == "__main__":
    sys.exit(main())
