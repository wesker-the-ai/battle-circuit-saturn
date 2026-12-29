#!/usr/bin/env python3
"""Las músicas del juego, a pistas de CD.

uso: sound_music.py [--jobs 8] [--window 300] [--long-window 900] [--gain 3] [--least 90] [--fade 3]
                    [--only 0001,001a] [--add] [--out work/saturn/musica]

En Saturn la música va por pistas de audio del disco (runtime/bc_sound.h): las órdenes que FF05 calla en la placa
(tools/sound_stops.py), que son las músicas, que no acaban, y las sintonías, que acaban. El número de pista de
cada una lo pone tools/sound_packs.py (sonido.json): es el que la tabla de SOUND.BIN manda tocar.

Cada orden se manda sola al procesador de sonido de la placa en MAME (tools/mame/sound_probe.lua) y se graba lo
que sale, a 44.100 Hz y en estéreo, con lo que el Z80 escribe en el chip. La pista empieza en el momento en que
se manda la orden.

  - Una sintonía se graba entera: la pista dura lo que suena, y medio segundo más.
  - De una música se busca el bucle en las escrituras del chip. Una nota es una escritura en el registro de
    arranque de un canal, con la muestra y el tono que tiene el canal en ese momento. El periodo es el tiempo P
    con el que todas las notas, a partir de un momento S (la entrada), tienen su pareja (mismo canal, muestra y
    tono) P después, con 30 ms de margen. Los canales no dan la vuelta todos a la vez ni en el mismo orden, así
    que no vale mirar un canal ni la lista de notas en orden: se miran todas, por tiempo. De los periodos que
    salen vale el que empieza a cumplirse antes (un dibujo corto que solo se repite al final no es el bucle) y,
    a igualdad, el más corto. Un periodo solo se da por bueno si después de la entrada hay grabadas dos vueltas
    enteras; si con --window segundos no las hay, la música se graba otra vez con --long-window.
    El programa de sonido de la placa cuenta el tiempo a pasos de 16 ms y el tempo de una música no cae en pasos
    enteros: de una vuelta a otra las mismas notas caen un paso antes o después (por eso el margen, y por eso el
    periodo se afina midiendo a muchas vueltas de distancia), y con ellas se mueven un poco las envolventes de
    volumen. La música vuelve a ser idéntica al paso cada tantas vueltas (dos, tres, cinco, ocho, según la
    música: ahí el audio de dos vueltas se parece más, y se apunta), pero las notas son las mismas en todas: el
    periodo es el de las notas.
  - La pista de una música, como en The Punisher: la entrada, las vueltas que hagan falta para llegar a --least
    segundos (una, si la vuelta ya los pasa; si no, dos o más) y --fade segundos más, apagándose. El lector la
    toca otra vez desde el principio. Si no se encuentra bucle, --fallback segundos y el fundido.

El nivel: lo de MAME por --gain, el mismo número que las muestras de los efectos (tools/sound_packs.py), para
que música y efectos guarden la proporción de la placa. Los picos que pasan de nueve décimas del máximo se doblan
con suavidad en vez de recortarse (y se cuentan).

Sale: pistaNN.raw (16 bits, estéreo, 44.100 Hz, sin cabecera, en sectores enteros de 2.352 bytes: lo que pide una
hoja de pistas) y musica.json. Cada fichero empieza con los dos segundos de silencio que el disco lleva delante de
cada pista (150 sectores: en la hoja, INDEX 00 00:00:00 e INDEX 01 00:02:00), como el disco final de The Punisher:
con la otra manera de decirlo (PREGAP y el fichero sin silencio) el emulador se salta los dos primeros segundos del
fichero cuando cada pista va en el suyo. En musica.json, "segundos" es lo que suena y "bytes" lo que mide el
fichero, con su silencio. Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import hashlib
import json
import math
import pathlib
import shutil
import sys
import time
import wave

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import sound_catalog  # noqa: E402
import sound_chip  # noqa: E402

RATE = 44100
SECTOR = 2352
PREGAP = 150                                   # sectores de silencio al principio de cada fichero: el índice 0 de la pista
TOLERANCE_US = 30000                           # lo que puede bailar una nota de una vuelta a otra
ANCHOR_US = 60_000_000                         # las notas del último minuto proponen los periodos
BIN_US = 16000
TURNS = 2.0                                    # vueltas enteras que tiene que haber grabadas tras la entrada
KNEE = 0.9 * 32767                             # desde aquí los picos se doblan
STOP_ALL = bytes.fromhex("ff00ffffffff0010ffffffffffffff")


def note_events(writes: list[tuple[int, int, int]], until_us: int) -> dict[tuple[int, int, int], np.ndarray]:
    """Las notas, por (canal, muestra, tono): las horas en que arranca cada una."""
    address: dict[int, int] = {}
    pitch: dict[int, int] = {}
    out: dict[tuple[int, int, int], list[int]] = collections.defaultdict(list)
    for t, reg, data in writes:
        if t >= until_us or reg >= 0x80:
            continue
        channel, kind = reg >> 3, reg & 7
        if kind == 1:
            address[channel] = data
        elif kind == 2:
            pitch[channel] = data
        elif kind == 3:
            out[(channel, address.get(channel, 0), pitch.get(channel, 0))].append(t)
    return {k: np.array(v, dtype=np.int64) for k, v in out.items()}


def nearest(t: np.ndarray, target: np.ndarray) -> np.ndarray:
    """Para cada hora pedida, lo que le falta a la nota más cercana (con signo)."""
    idx = np.searchsorted(t, target)
    lo = np.clip(idx - 1, 0, len(t) - 1)
    hi = np.clip(idx, 0, len(t) - 1)
    a, b = t[lo] - target, t[hi] - target
    return np.where(np.abs(a) <= np.abs(b), a, b)


def unmatched(notes: dict, period: int, end: int) -> np.ndarray:
    """Las horas de las notas que no tienen pareja un periodo después."""
    out = []
    for t in notes.values():
        sel = t[t <= end - period - TOLERANCE_US]
        if len(sel):
            out.append(sel[np.abs(nearest(t, sel + period)) > TOLERANCE_US])
    return np.sort(np.concatenate(out)) if out else np.zeros(0, dtype=np.int64)


def refine(notes: dict, period: float, until_us: int) -> float:
    """El periodo, afinado: lo que tardan de verdad en volver las notas del último minuto, medido cada vez con más
    vueltas de por medio (1, 2, 4...). La placa cuenta el tiempo a pasos, así que una nota vuelve un paso antes o
    después de una vuelta a otra: con una sola vuelta el periodo sale con varios milisegundos de error, que al
    comparar a muchas vueltas de distancia se acumulan."""
    turns = 1
    while until_us - ANCHOR_US - turns * period > 20_000_000:
        delays = []
        for t in notes.values():
            late = t[t >= until_us - ANCHOR_US]
            if len(late):
                d = nearest(t, late - int(round(turns * period)))
                delays.append(d[np.abs(d) <= 2 * TOLERANCE_US])
        delays = np.concatenate(delays) if delays else np.zeros(0)
        if len(delays) < 10:
            break
        period -= float(delays.mean()) / turns
        turns *= 2
    return period


def find_loop(writes: list[tuple[int, int, int]], until_us: int) -> tuple[dict | None, list]:
    """El bucle de una música: (periodo y entrada, o nada; los periodos que se han mirado)."""
    notes = note_events(writes, until_us)
    total = sum(len(t) for t in notes.values())
    if total < 40:
        return None, []
    votes: collections.Counter = collections.Counter()
    anchors = 0
    for t in notes.values():
        late = t[t >= until_us - ANCHOR_US]
        anchors += len(late)
        for x in late.tolist():
            bins = set(((x - t[t < x - 900_000]) // BIN_US).tolist())
            votes.update(bins | {b + 1 for b in bins} | {b - 1 for b in bins})    # una nota baila hasta un cubo
    if anchors < 20:
        return None, []
    good = sorted(b for b, n in votes.items() if n >= 0.97 * anchors)
    groups: list[list[int]] = []
    for b in good:
        if groups and b - groups[-1][-1] <= 2:
            groups[-1].append(b)
        else:
            groups.append([b])
    found = []
    for group in groups:
        period = refine(notes, float(np.mean(group) * BIN_US), until_us)
        missing = unmatched(notes, int(round(period)), until_us)
        entry = int(missing[-1]) + 1 if len(missing) else 0
        found.append((period, entry, len(missing), (until_us - entry) / period))
    looked = [(round(p / 1e6, 4), round(e / 1e6, 3), m, round(t, 2)) for p, e, m, t in found]
    valid = [f for f in found if f[3] >= TURNS]
    if not valid:
        return None, looked
    # el bucle es el que empieza antes (un dibujo corto que solo se repite al final no lo es); a igualdad, el más corto
    earliest = min(f[1] for f in valid)
    period, entry, missing, turns = min(f for f in valid if f[1] <= earliest + 1_000_000)
    first = min((int(t[t >= entry][0]) for t in notes.values() if (t >= entry).any()), default=entry)   # la primera nota que ya se repite
    return dict(periodo_us=period, entrada_us=first, periodo_s=round(period / 1e6, 4),
                entrada_s=round(first / 1e6, 3), notas=total, notas_de_la_entrada_sin_pareja=missing,
                vueltas_grabadas=round((until_us - first) / period, 2)), looked


def drift(writes: list[tuple[int, int, int]], until_us: int, period: float, start: int) -> float:
    """Lo que cambia de una vuelta a la siguiente sin ser notas: la parte del tiempo en que un canal suena y su tono
    (más de un 3 %) o su volumen (más de una cuarta parte) no son los de un periodo después, con 32 ms de margen."""
    step, shifts = 4000, 8
    n = until_us // step
    grid = np.arange(n, dtype=np.int64) * step
    per: dict = collections.defaultdict(lambda: ([], []))
    for t, reg, data in writes:
        if t < until_us and reg < 0x80 and (reg & 7) in (2, 6):
            per[(reg >> 3, reg & 7)][0].append(t)
            per[(reg >> 3, reg & 7)][1].append(data)
    track = {}
    for key, (ts, vs) in per.items():
        idx = np.searchsorted(np.array(ts, dtype=np.int64), grid, side="right") - 1
        track[key] = np.where(idx >= 0, np.array(vs, dtype=np.float64)[np.clip(idx, 0, None)], 0.0)
    lag, i0 = int(round(period / step)), start // step
    i1 = n - lag - shifts
    if i1 - i0 < 250:
        return 0.0
    bad = total = 0
    for channel in range(16):
        if (channel, 6) not in track:
            continue
        vol, pit = track[(channel, 6)], track.get((channel, 2), np.zeros(n))
        v0, p0 = vol[i0:i1], pit[i0:i1]
        wrong = np.ones(i1 - i0, dtype=bool)
        for shift in range(-shifts, shifts + 1):
            v1, p1 = vol[i0 + lag + shift:i1 + lag + shift], pit[i0 + lag + shift:i1 + lag + shift]
            wrong &= (np.abs(v1 - v0) > 0.25 * np.maximum(v0, v1) + 64) | (
                (np.abs(p1 - p0) > 0.03 * np.maximum(p0, p1)) & ((v0 > 0) | (v1 > 0)))
        bad += int((wrong & (v0 > 0)).sum())
        total += int((v0 > 0).sum())
    return bad / max(total, 1)


def alike(audio: np.ndarray, a0: int, period: float, turns: int) -> float | None:
    """Lo que se parece el audio de una vuelta al de la que suena `turns` vueltas después: correlación de la
    envolvente (cada 50 ms) de la vuelta entera. Es una comprobación aparte de la de las notas; la forma de onda no
    vale, porque las notas bailan un paso de una vuelta a otra."""
    block, n, lag = 2205, int(period), int(round(turns * period))
    if a0 + lag + n > len(audio):
        return None
    x = audio[a0:a0 + n].astype(np.float32).mean(axis=1)
    y = audio[a0 + lag:a0 + lag + n].astype(np.float32).mean(axis=1)
    ex = np.sqrt((x[:n // block * block].reshape(-1, block) ** 2).mean(axis=1))
    ey = np.sqrt((y[:n // block * block].reshape(-1, block) ** 2).mean(axis=1))
    if ex.std() < 1e-6 or ey.std() < 1e-6:
        return None
    return round(float(np.corrcoef(ex, ey)[0, 1]), 4)


# Efectos que la placa pide siempre con una sintonía y que en Saturn van mezclados en su pista: {sintonía: ((imágenes
# después, orden), ...)}. 002f es la capa de voz y efectos de la pantalla de título («Battle Circuit»): se pide una imagen
# después de 002e en todos los censos (13 de 13) y, con sus 8 segundos, no cabía en la memoria de sonido. En la tabla de
# SOUND.BIN queda sin muestra (tools/sound_packs.py, IN_TRACK). Petición del usuario, 2026-12-27.
WITH = {0x002E: ((1, 0x002F),)}


def render(c: dict, a: argparse.Namespace, entry: dict, packet: bytes, long_s: float | None, window: float) -> dict:
    code, track, once = int(entry["orden"], 16), entry["pista"], entry["una_vez"]
    seconds = (long_s or 20.0) + 2.5 if once else window
    wav, marks = sound_catalog.run_batch(c, a.sounds, f"musica-{code:04x}-{a.out.name}", [packet], STOP_ALL, seconds, chip=True,
                                         rate=RATE, gap=30)
    sent = next(t for i, t, what in marks if what == "manda")
    quiet = next(t for i, t, what in marks if what == "calla" and t > sent)
    with wave.open(str(wav), "rb") as w:
        if w.getframerate() != RATE or w.getnchannels() != 2 or w.getsampwidth() != 2:
            sys.exit(f"{wav}: MAME no ha grabado a 44.100 Hz, 16 bits y dos canales")
        w.setpos(int(sent * RATE))
        audio = np.frombuffer(w.readframes(int((quiet - sent) * RATE)), dtype="<i2").reshape(-1, 2)
    info = dict(orden=f"{code:04x}", pista=track, una_vez=once, grabado_s=round(len(audio) / RATE, 2),
                pico_en_mame=round(max(int(audio.max()), -int(audio.min())) / 32768, 4))
    if once:
        level = np.sqrt((audio[:len(audio) // 441 * 441].astype(np.float32).reshape(-1, 441, 2) ** 2).mean(axis=(1, 2)))
        loud = np.flatnonzero(level > 40)
        end = min(len(audio), (int(loud[-1]) + 1) * 441 + RATE // 2) if len(loud) else len(audio)
        info.update(suena_s=round((int(loud[-1]) + 1) / 100, 2) if len(loud) else 0.0,
                    sigue_al_acabar_lo_grabado=bool(len(loud) and loud[-1] >= len(level) - 30))
        fade = int(0.05 * RATE)
    else:
        writes = sound_chip.read_chip(wav.parent / "chip.txt").get(1, [])
        until = int((quiet - sent - 0.2) * 1e6)
        loop, looked = find_loop(writes, until)
        info["periodos_mirados"] = looked[:8]
        fade = int(a.fade * RATE)
        if loop:
            period = loop["periodo_us"] * RATE / 1e6
            first = loop["entrada_us"] * RATE / 1e6
            loops = 1 if period >= a.least * RATE else max(2, math.ceil(a.least * RATE / period))
            end = int(round(first + loops * period)) + fade
        if not loop or end > len(audio):
            if window < a.long_window:                 # no hay bastante grabado: otra vez, con más
                shutil.rmtree(wav.parent)
                return render(c, a, entry, packet, long_s, a.long_window)
            if loop:
                loops = max(1, int((len(audio) - fade - first) // period))
                end = int(round(first + loops * period)) + fade
        if loop and end <= len(audio):
            likeness = [alike(audio, int(first), period, k) for k in range(1, 9)]
            likeness = [x for x in likeness if x is not None]
            loop.update(vueltas_en_la_pista=loops, parecido_del_audio_a_1_2_3_vueltas=likeness,
                        vueltas_hasta_el_audio_mas_parecido=1 + int(np.argmax(likeness)) if likeness else None,
                        tiempo_audible_que_cambia_de_una_vuelta_a_otra=round(
                            drift(writes, until, loop["periodo_us"], loop["entrada_us"]), 5))
            info["bucle"] = loop
        else:
            end = min(len(audio), int(a.fallback * RATE) + fade)
            info["bucle"] = None
        info["fundido_s"] = a.fade
    audio = audio[:end].astype(np.float32) * a.gain
    over = np.abs(audio) > KNEE
    info["muestras_dobladas"] = int(over.sum())
    info["muestras_que_pasaban_del_maximo"] = int((np.abs(audio) > 32767).sum())
    audio[over] = np.sign(audio[over]) * (KNEE + (32767 - KNEE) * np.tanh((np.abs(audio[over]) - KNEE) / (32767 - KNEE)))
    fade = min(fade, len(audio))
    if fade:
        audio[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)[:, None]
    sound = np.round(audio).astype("<i2").tobytes()
    sound += bytes(-len(sound) % SECTOR)
    data = bytes(PREGAP * SECTOR) + sound
    (a.out / f"pista{track:02d}.raw").write_bytes(data)
    info.update(segundos=round(len(sound) / 4 / RATE, 2), silencio_previo_sectores=PREGAP, bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(), sha256_de_lo_que_suena=hashlib.sha256(sound).hexdigest())
    shutil.rmtree(wav.parent)
    return info


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs" / "batcir.yaml"))
    ap.add_argument("--sounds", type=pathlib.Path, default=ROOT / "work" / "sonido")
    ap.add_argument("--table", type=pathlib.Path, default=ROOT / "work" / "saturn" / "sonido" / "sonido.json")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "saturn" / "musica")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--window", type=float, default=300.0, help="segundos que se graba cada música")
    ap.add_argument("--long-window", type=float, default=900.0,
                    help="segundos que se graba una música si con --window no hay dos vueltas")
    ap.add_argument("--least", type=float, default=90.0, help="segundos de vueltas que lleva, como poco, una pista")
    ap.add_argument("--fade", type=float, default=3.0, help="segundos de fundido al final de una música")
    ap.add_argument("--fallback", type=float, default=120.0, help="segundos de pista si no se encuentra el bucle")
    ap.add_argument("--gain", type=float, default=3.0, help="nivel sobre el de MAME: el mismo que tools/sound_packs.py")
    ap.add_argument("--only", help="solo estas órdenes (prueba): no rehace musica.json")
    ap.add_argument("--add", action="store_true", help="solo las pistas que falten en musica.json; las demás se quedan como están")
    a = ap.parse_args(argv)
    began = time.time()
    c = sound_catalog.cfg.load(a.config)
    catalog = {e["numero"]: e for e in json.loads((a.sounds / "catalogo.json").read_text(encoding="utf-8"))["ordenes"]}
    music = json.loads(a.table.read_text(encoding="utf-8"))["resumen"]["musica"]["ordenes"]
    if a.only:
        music = [m for m in music if m["orden"] in a.only.split(",")]
    kept = json.loads((a.out / "musica.json").read_text(encoding="utf-8"))["pistas"] if a.add else []
    if kept:
        where = {t["orden"]: t["pista"] for t in kept}
        moved = [m["orden"] for m in music if where.get(m["orden"], m["pista"]) != m["pista"]]
        if moved or len(where) > len(music):
            sys.exit(f"las pistas que hay no son las de la tabla (han cambiado de número: {moved}): sin --add")
        music = [m for m in music if m["orden"] not in where]
    a.out.mkdir(parents=True, exist_ok=True)

    def one(entry: dict) -> dict:
        e = catalog[entry["orden"]]
        packet, long_s = bytes.fromhex(e["orden"]), e.get("dura_s")
        more = WITH.get(int(entry["orden"], 16), ())
        if more:
            packet = [packet] + [(at, bytes.fromhex(catalog[f"{code:04x}"]["orden"])) for at, code in more]
            long_s = max([long_s or 0.0] + [at / 59.637 + (catalog[f"{code:04x}"].get("dura_s") or 0.0) for at, code in more])
        return render(c, a, entry, packet, long_s, a.window)

    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        tracks = sorted(kept + list(pool.map(one, music)), key=lambda t: t["pista"])
    looped = [t for t in tracks if not t["una_vez"]]
    summary = dict(pistas=len(tracks), primera_pista=min(t["pista"] for t in tracks), ganancia=a.gain,
                   segundos=round(sum(t["segundos"] for t in tracks), 1), bytes=sum(t["bytes"] for t in tracks),
                   sectores=sum(t["bytes"] for t in tracks) // SECTOR, silencio_previo_sectores=PREGAP,
                   musicas=len(looped), con_bucle_encontrado=sum(bool(t["bucle"]) for t in looped),
                   sin_bucle=[t["orden"] for t in looped if not t["bucle"]],
                   pico_mayor_en_mame=max(t["pico_en_mame"] for t in tracks),
                   pistas_con_picos_doblados=sum(bool(t["muestras_dobladas"]) for t in tracks),
                   muestras_dobladas=sum(t["muestras_dobladas"] for t in tracks),
                   muestras_que_pasaban_del_maximo=sum(t["muestras_que_pasaban_del_maximo"] for t in tracks),
                   segundos_de_trabajo=round(time.time() - began, 1))
    if not a.only:
        (a.out / "musica.json").write_text(json.dumps(dict(resumen=summary, pistas=tracks), indent=1, ensure_ascii=False),
                                           encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    if a.only:
        print(json.dumps(tracks, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
