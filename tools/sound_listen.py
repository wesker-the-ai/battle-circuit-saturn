#!/usr/bin/env python3
"""Lo que sale del SCSP del emulador contra lo que la regla de sonido manda sonar.

uso: sound_listen.py --build work/saturn/NOMBRE [--tag consola] [--music work/saturn/musica] [--wav-out ARCHIVO]

tools/saturn_run.py --wav deja en la carpeta de la pasada lo que el emulador saca por el SCSP (sonido.wav, 44.100 Hz,
desde que se enciende) y la hora de cada interrupción del juego (tiempos.bin). El PC, con la misma prueba, deja
cada escritura en una voz del SCSP y cada orden al CD (escrituras.txt, de bc_free --saturn-sound-log). Aquí se
hace con esas escrituras y con las muestras del SOUND.BIN del disco lo que un SCSP sacaría (cada voz: su muestra de
8 bits a su frecuencia, con su nivel y su reparto entre altavoces, hasta que se suelta la tecla o se acaba) y se
compara con lo que el emulador ha sacado:

  - nota a nota: la forma de onda prevista de cada muestra arrancada, buscada en lo grabado alrededor de su
    momento (la hora que apunta la consola es la de entrada a la interrupción; la escritura en la voz viene algo
    después): correlación en la mejor posición. Una nota que suena a la vez que otras no puede dar 1, y el
    momento de cada escritura no se conoce con precisión de muestra, así que la medida que vale es la de las notas
    que suenan solas (ninguna otra cerca): ahí la forma de onda tiene que ser la misma. En los discos con las sumas
    de la memoria la hora se apunta detrás de la suma, y el sonido se escribe delante (m_frame, runtime/bc_machine.h):
    lo que la suma tarde de más mueve la nota respecto a su hora. Una nota sola que no está en su sitio se busca otra
    vez con una imagen de margen; si aparece igual, vale, y se dice cuántas hay así y cuánto se apartan;
  - la señal entera desde la primera interrupción (antes suena el arranque de la BIOS): la correlación de las dos
    envolventes (nivel cada 10 ms), la relación de niveles, y las porciones en que una suena y la otra no;
  - con --music (el disco lleva las pistas de audio), la música: de cada pista que el juego manda tocar se buscan
    en lo grabado trozos de un segundo (uno cada dos segundos de pista) alrededor del momento en que tendrían que
    sonar. La pista va seguida, así que todos sus trozos tienen que aparecer con el mismo retraso: se toma el
    retraso con el que más se parecen entre todos (una música repite compases, y un trozo suelto se parece también
    a un compás de distancia). Con efectos encima un trozo no puede dar 1; los que caen donde no hay efectos
    previstos y la música no cambia de nivel sí: ahí lo grabado tiene que ser la pista tal cual. Se mira por tramos:
      . desde la orden (o desde el final de la carga de escena, si la orden sale en ella): lo que tarda la pista en
        empezar a sonar (el lector tiene que llegar a ella; si sale negativo, ha empezado más adelante de su
        principio);
      . después de cada lectura de datos del disco, que la para (una carga de escena; en una prueba, también leer
        otro tramo del guion de entradas), si el juego no pide otra música en las interrupciones que la consola
        espera: la pista tiene que seguir donde iba. Cuándo se para el lector para leer lo dice el emulador
        (lector.json, de tools/saturn_run.py --wav); sin eso, una lectura es el juego parado más de 0,75 s. Se mide en qué punto de la pista deja de estar en lo grabado y en cuál vuelve a estar (por
        mínimos cuadrados, con la pista puesta en su sitio a cada lado): la diferencia es lo que se ha saltado
        (positivo) o repetido (negativo);
      . cuando la pista se acaba y es de las que se repiten: la vuelta al principio, y lo que tarda.
    Un tramo corto que sigue a una carga (en el que caben uno o dos trozos) se compara además entero, de una vez:
    con efectos más fuertes que la música, un trozo de un segundo puede no bastar para reconocerla ni para saber
    por dónde va. Y también una pista que se pide para menos de dos segundos y medio: descontando lo que tarda el
    lector en llegar a ella puede no quedar un trozo entero. Un tramo en el que no cabe un trozo entero no se juzga. En una pasada con música las medidas de los efectos
    (notas, envolvente) se dan con la música encima y no cuentan para el veredicto: los efectos se comprueban con
    el disco sin pistas (tools/saturn_run.py --no-music).

La hora de cada interrupción la apunta la consola (barrido y contador fino), pero solo de las primeras M_LOG. En
una pasada más larga, de las demás se sabe la imagen del emulador en la que se dieron (tools/saturn_run.py --wav
lo guarda): sus medidas llevan una imagen (17 ms) de margen.

No es oír el juego: dice que el emulador saca las muestras que la regla ordena, a su frecuencia y en su momento.
Deriva del ROM (las muestras): se queda en work/.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import struct
import sys
import wave

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
RATE = 44100
BLOCK = 441                                   # 10 ms
CLIPS_AT = 0x8C00
RAM_BYTES = 0x80000
SECTOR = 2048
TL_DB = (0.4, 0.8, 1.5, 3.0, 6.0, 12.0, 24.0, 48.0)       # lo que quita cada bit del nivel de una voz
SEARCH = 1800                                 # muestras después de su momento en las que se busca una nota (40 ms)
BEFORE = 300                                  # y antes
TICK_S = 128 / 28636360                       # un paso del contador fino de la consola (reloj de 352 puntos entre 128)
NOTE = 3528                                   # y trozo de nota que se compara (80 ms)
COARSE = 800                                  # margen de más para una nota cuya hora viene del emulador (algo más de una imagen)
MOVED_FROM, MOVED_MAX = 0.95, 0.1             # parecido con el que vale una nota sola fuera de su sitio, y cuántas como mucho


def read_wav(path: pathlib.Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        if w.getframerate() != RATE or w.getnchannels() != 2 or w.getsampwidth() != 2:
            sys.exit(f"{path}: no es 44.100 Hz, 16 bits, dos canales")
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").reshape(-1, 2).astype(np.float32)


def envelope(x: np.ndarray, block: int = BLOCK) -> np.ndarray:
    mono = x.mean(axis=1)
    blocks = len(mono) // block
    return np.sqrt((mono[:blocks * block].reshape(blocks, block) ** 2).mean(axis=1))


def gains(tl: int, pan_word: int) -> tuple[float, float]:
    """Nivel de una voz en cada altavoz: TL, nivel directo y reparto (como en el SCSP: 3 dB por paso a un lado)."""
    db = -sum(TL_DB[b] for b in range(8) if tl >> b & 1)
    level = (pan_word >> 13) & 7
    if not level:
        return 0.0, 0.0
    base = 10 ** ((db - 6.0 * (7 - level)) / 20)
    pan = (pan_word >> 8) & 0x1F
    side = 0.0 if pan & 0xF == 0xF else 10 ** (-3.0 * (pan & 0xF) / 20)
    return (base, base * side) if pan & 0x10 else (base * side, base)      # bit 4: el sonido a la izquierda


def predict(log: pathlib.Path, sound_bin: bytes, at: np.ndarray, total: int) -> tuple[np.ndarray, list, list]:
    """Las escrituras del PC hechas sonido. at: muestra en la que cae cada interrupción. Devuelve la señal prevista,
    las notas (muestra de arranque, de final, voz, interrupción, principio de su onda) y las órdenes al CD (muestra,
    qué, valor, cómo, interrupción)."""
    out = np.zeros((total, 2), dtype=np.float32)
    ram = bytearray(RAM_BYTES)
    fixed_sector, fixed_bytes, scene_at = struct.unpack(">III", sound_bin[12:24])
    ram[CLIPS_AT:CLIPS_AT + fixed_bytes] = sound_bin[fixed_sector * SECTOR:fixed_sector * SECTOR + fixed_bytes]
    regs = [dict() for _ in range(32)]
    playing: dict[int, dict] = {}
    notes, cd = [], []

    def stop(voice: int, when: int) -> None:
        note = playing.pop(voice, None)
        if note is None:
            return
        first, wave_l, wave_r = note["at"], note["l"], note["r"]
        count = max(0, min(len(wave_l), when - first, total - first))
        if count and first >= 0:
            out[first:first + count, 0] += wave_l[:count]
            out[first:first + count, 1] += wave_r[:count]
        notes.append((first, first + count, voice, note["irq"], note["mono"][:min(count, NOTE)].copy()))

    for order, line in enumerate(log.read_text(encoding="ascii", errors="replace").splitlines()):
        f = line.split()
        irq = int(f[0])
        when = int(at[min(irq, len(at) - 1)])
        if f[1] == "escena":
            first, table, clips = int(f[3]), int(f[4]), int(f[5])
            for voice in list(playing):
                stop(voice, when)
            start = (first + (table + SECTOR - 1) // SECTOR) * SECTOR
            ram[scene_at:scene_at + clips] = sound_bin[start:start + clips]
            continue
        if f[1] == "cd":
            cd.append((when, f[2], int(f[3]) if len(f) > 3 and f[3].isdigit() else 0, " ".join(f[4:]), irq))
            continue
        voice, reg, value = int(f[1]), int(f[2], 16), int(f[3], 16)
        regs[voice][reg] = value
        if reg != 0 or not value & 0x1000:
            continue
        stop(voice, when)                       # soltar la tecla, o pulsarla otra vez, corta lo que sonaba
        if not value & 0x0800:
            continue
        r = regs[voice]
        start = (value & 0xF) << 16 | r.get(2, 0)
        samples = r.get(6, 0)
        data = np.frombuffer(bytes(ram[start:start + samples]), dtype=np.int8).astype(np.float32) * 256.0
        octave = (r.get(0x10, 0) >> 11) & 0xF
        octave -= 16 if octave & 8 else 0
        step = 2.0 ** octave * (1024 + (r.get(0x10, 0) & 0x3FF)) / 1024
        count = int(len(data) / step)
        position = np.arange(count) * step
        whole = position.astype(np.int64)
        part = (position - whole).astype(np.float32)
        nxt = np.minimum(whole + 1, len(data) - 1)
        mono = data[whole] * (1 - part) + data[nxt] * part if count else np.zeros(0, np.float32)
        left, right = gains(r.get(0x0C, 0) & 0xFF, r.get(0x16, 0))
        playing[voice] = dict(at=when, l=mono * left, r=mono * right, irq=irq, mono=mono * max(left, right))
    for voice in list(playing):
        stop(voice, total)
    return out, notes, cd


def best_lag(a: np.ndarray, b: np.ndarray) -> int:
    """Cuánto hay que retrasar b para que case con a (en elementos)."""
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    fa, fb = np.fft.rfft(a - a.mean(), n), np.fft.rfft(b - b.mean(), n)
    c = np.fft.irfft(fa * np.conj(fb), n)
    k = int(np.argmax(c))
    return k if k < n // 2 else k - n


def note_match(actual: np.ndarray, mono: np.ndarray, first: int, slack: int = 0) -> tuple[float, int]:
    """La forma de onda prevista de una nota, buscada en lo grabado: mejor correlación y dónde (muestras después).
    slack: margen de más a cada lado, para las notas cuya hora se sabe peor."""
    piece = mono[:NOTE]
    if len(piece) < 400 or float(np.abs(piece).max()) < 1.0:
        return float("nan"), 0
    lo, hi = first - BEFORE - slack, first + SEARCH + slack + len(piece)
    if lo < 0 or hi > len(actual):
        return float("nan"), 0
    window = actual[lo:hi]
    piece = piece - piece.mean()
    norm = float(np.sqrt((piece ** 2).sum()))
    c = np.correlate(window, piece, mode="valid")
    ones = np.ones(len(piece), dtype=np.float32)
    energy = np.correlate(window ** 2, ones, mode="valid") - np.correlate(window, ones, mode="valid") ** 2 / len(piece)
    score = c / (norm * np.sqrt(np.maximum(energy, 1e-6)))
    k = int(np.argmax(score))
    return float(score[k]), k - BEFORE - slack


PROBE = RATE                                    # un trozo de pista: un segundo
PROBE_EVERY = 2 * RATE
PROBE_EARLY = 3 * RATE                          # se mira desde tres segundos antes de la orden (¿se come el principio?)...
PROBE_LATE = int(4.5 * RATE)                    # ...hasta lo más que se espera que tarde el lector en llegar a la pista
PROBE_REACH = RATE // 4                         # lo que se le da al lector para llegar, al decidir si a una pista le da tiempo a sonar
PROBE_FOUND = 0.3                               # parecido desde el que un trozo, con efectos encima, se da por oído
PROBE_CLEAN = 0.95                              # parecido que tiene que dar un trozo sin efectos encima
CD_GO_WAIT = 8                                  # interrupciones que la consola espera tras una lectura antes de seguir la música (saturn/bc_main.c)
SPLICE_MS = 150.0                               # lo más que puede saltarse o repetirse de la pista al seguirla
WHOLE_PIECES = 2                                # un tramo con tan pocos trozos se compara además entero, de una vez...
WHOLE_FROM = int(0.45 * RATE)                   # ...desde que la consola ya ha seguido la música tras la carga...
WHOLE_LONG = 12 * RATE                          # ...y como mucho este tiempo
BRIEF, BRIEF_FROM = int(2.5 * RATE), int(0.75 * RATE)    # y una pista que se pide para menos de lo primero, desde lo segundo
BRIEF_SURE = 0.6                                # si no se la ha reconocido ya, a trozos, con este parecido
WHOLE_TIMES, WHOLE_LEVEL = 7.0, 0.2             # se da por oído si su sitio sobresale tantas desviaciones de los demás y la
                                                # pista está ahí a su nivel, con ese margen. Medido en los 20 tramos cortos
                                                # de demo-censo2: con la pista que suena, de 7,7 a 20,3 desviaciones; con las
                                                # otras 30, que no suenan, 6,6 como mucho en 600 pruebas


def probe(window: np.ndarray, piece: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Un trozo de pista paseado por un tramo de lo grabado: en cada posición, cuánto se parece y a qué nivel está."""
    piece = piece - piece.mean()
    n = 1 << int(np.ceil(np.log2(len(window) + len(piece))))
    room = len(window) - len(piece) + 1
    c = np.fft.irfft(np.fft.rfft(window, n) * np.conj(np.fft.rfft(piece, n)), n)[:room]
    total = np.concatenate([[0.0], np.cumsum(window.astype(np.float64))])
    squares = np.concatenate([[0.0], np.cumsum(window.astype(np.float64) ** 2)])
    m = len(piece)
    energy = (squares[m:m + room] - squares[:room]) - (total[m:m + room] - total[:room]) ** 2 / m
    norm = float((piece.astype(np.float64) ** 2).sum())
    score = np.where(energy > 1e-4 * norm, c / np.sqrt(norm * np.maximum(energy, 1e-9)), 0.0)   # el silencio no se parece a nada
    return score, c / max(norm, 1e-9)


def whole(mono: np.ndarray, audio: np.ndarray, a: int, b: int, lo: int, hi: int) -> tuple[int, float, float, float] | None:
    """Un tramo entero de lo grabado (de la muestra a a la b) paseado por la pista, con su principio entre las
    posiciones lo y hi: la posición en la que más se parece, cuánto, a qué nivel está ahí la pista y cuántas
    desviaciones sobresale de los demás sitios. Con efectos más fuertes que la música, un trozo de un segundo puede
    no bastar para encontrarla; todo el tramo de una vez, sí."""
    lo, hi, m = max(lo, 0), min(hi, len(audio) - (b - a)), b - a
    if hi - lo < RATE // 2 or m < RATE // 2:
        return None
    y = mono[a:b].astype(np.float64)
    y -= y.mean()
    x = audio[lo:hi + m].astype(np.float64)
    n = 1 << int(np.ceil(np.log2(len(x) + m)))
    c = np.fft.irfft(np.fft.rfft(x, n) * np.conj(np.fft.rfft(y, n)), n)[:hi - lo + 1]
    squares = np.concatenate([[0.0], np.cumsum(x ** 2)])
    energy, power = squares[m:m + len(c)] - squares[:len(c)], float((y ** 2).sum())
    if power <= 0.0 or float(energy.max()) <= 0.0:
        return None
    score = np.where(energy > 1e-4 * float(energy.max()), c / np.sqrt(np.maximum(energy, 1e-9) * power), 0.0)
    k = int(np.argmax(score))
    rest = score[np.abs(np.arange(len(score)) - k) > RATE // 20]
    if not len(rest):
        return None
    return lo + k, float(score[k]), float(c[k] / max(float(energy[k]), 1e-9)), float(score[k] / max(float(rest.std()), 1e-9))


def weighed(level: np.ndarray, audio: np.ndarray, at: int) -> float:
    """El volumen que tendría que salirle a whole en ese sitio de la pista: la media de los que pide el programa, contando cada
    muestra por la energía de la pista en ella. Si el juego va bajando la música, la media a secas no es la que se mide."""
    x = audio[at:at + len(level)].astype(np.float64) ** 2
    return float((level[:len(x)] * x).sum() / max(float(x.sum()), 1e-9))


def splice(mono: np.ndarray, audio: np.ndarray, align: int, lo: int, hi: int, gain: float, rising: bool) -> int | None:
    """La muestra, entre lo y hi de lo grabado, en la que la pista deja de estar (o, con rising, empieza a estar). La
    pista está puesta con su principio en la muestra align y a nivel gain. Mientras la pista está, lo grabado menos
    la pista es más pequeño que lo grabado solo: la suma acumulada de la diferencia de cuadrados baja mientras está
    y sube cuando no (lo demás que suene no tiene que ver con la pista y se promedia)."""
    lo, hi = max(lo, align, 0), min(hi, align + len(audio), len(mono))
    if hi - lo < RATE // 10:
        return None
    x = audio[lo - align:hi - align].astype(np.float64) * gain
    y = mono[lo:hi].astype(np.float64)
    total = np.concatenate([[0.0], np.cumsum(x * x - 2.0 * x * y)])
    return lo + int(np.argmax(total) if rising else np.argmin(total))


def check_music(recorded: np.ndarray, predicted: np.ndarray, cd: list, exact: np.ndarray, folder: pathlib.Path,
                rests: list | None = None, coarse_from: int | None = None) -> list:
    """Cada pista pedida, buscada a trozos en lo grabado, tramo a tramo: desde la orden, después de cada lectura de
    datos que la para (tiene que seguir donde iba) y en cada vuelta al principio. rests: las interrupciones dadas
    cuando el lector se paró para leer (lector.json); sin eso, una lectura es el juego parado más de 0,75 s.
    coarse_from: la muestra desde la que la hora de las interrupciones viene del emulador (una imagen de margen)."""
    total = len(recorded)
    mono = recorded.mean(axis=1)
    gaps = np.diff(exact)
    if rests is None:
        loads = np.flatnonzero(gaps > int(0.75 * RATE))      # el juego parado: una lectura larga del disco
    else:
        # la lectura se hace al ir a dar la interrupción siguiente a las ya dadas: es el hueco que hay delante de ella
        # (el más largo de los de al lado, por si la cuenta se miró una imagen antes o después)
        found = set()
        for done in rests:
            near = [i for i in (done - 2, done - 1, done) if 0 <= i < len(gaps)]
            if near:
                found.add(max(near, key=lambda i: int(gaps[i])))
        loads = np.array(sorted(found), dtype=np.int64)
    level = np.ones(total, dtype=np.float32)
    for when, what, value, _, _ in cd:
        if what == "nivel":
            level[max(0, when):] = 0.0 if value == 0 else 2.0 ** (value - 7)
    env = envelope(predicted)
    loud = env > 0.002 * max(float(env.max()), 1.0)                        # hay efectos previstos
    if coarse_from is not None:
        # donde la hora se sabe con una imagen de margen, un efecto puede sonar esa imagen antes o después de lo previsto
        wide = np.convolve(loud.astype(np.int8), np.ones(2 * (COARSE // BLOCK + 1) + 1, dtype=np.int8), mode="same") > 0
        loud = np.where(np.arange(len(loud)) >= coarse_from // BLOCK, wide, loud)
    busy = np.repeat(loud, BLOCK)
    busy = np.concatenate([busy, np.zeros(total - len(busy), dtype=bool)])
    recipe = {t["pista"]: t for t in json.loads((folder / "musica.json").read_text(encoding="utf-8"))["pistas"]}
    lags = PROBE_EARLY + PROBE_LATE

    def measure(audio: np.ndarray, at0: int, pos0: int, cut: int) -> tuple[dict, int | None, float]:
        """Un tramo: la pista desde su posición pos0, que tendría que oírse desde la muestra at0 y hasta cut. Devuelve
        las cuentas, el retraso con el que se oye (None si no se oye o no se juzga) y su nivel."""
        seg: dict = {}
        pieces = []
        for pos in range(pos0, len(audio) - PROBE, PROBE_EVERY):
            want = at0 + pos - pos0
            if want + PROBE > cut + PROBE_EARLY or len(pieces) >= 40:
                break
            piece = audio[pos:pos + PROBE]
            lo = want - PROBE_EARLY
            if float(np.abs(piece).max()) < 200.0 or lo < 0 or lo + lags + PROBE > total:
                continue                                     # un silencio de la pista no dice nada
            score, gain = probe(mono[lo:lo + lags + PROBE], piece)
            pieces.append((want, score[:lags], gain[:lags]))
        seg["trozos_buscados"] = len(pieces)
        # se juzga si cabe un trozo entero antes de lo que lo corta, con un cuarto de segundo para que el lector llegue
        whole, counted = np.zeros(lags), np.zeros(lags)
        if any(want + PROBE + PROBE_REACH <= cut for want, _, _ in pieces):
            # el retraso del tramo: con el que más se parecen, de media, los trozos que con ese retraso suenan enteros
            # (con la suma ganaría el retraso con el que entran más trozos)
            for want, score, _ in pieces:
                sounding = want + np.arange(lags) - PROBE_EARLY + PROBE <= cut
                whole += np.where(sounding, np.maximum(score, 0.0), 0.0)
                counted += sounding
        if not counted.any():
            seg["trozos_que_tendrian_que_sonar"] = 0
            return seg, None, 1.0
        k = int(np.argmax(whole / np.maximum(counted, 1.0)))
        delay = k - PROBE_EARLY
        found, clean, due, gains = [], [], 0, []
        for want, score, gain in pieces:
            first = want + delay
            if first < 0 or first + PROBE > cut or float(level[first:first + PROBE].mean()) < 0.2:
                continue                                     # cortado por lo que viene después, o con la música apagada
            due += 1
            near = slice(max(0, k - 44), k + 45)             # un milisegundo de margen
            best = float(score[near].max())
            if best < PROBE_FOUND:
                continue
            found.append(best)
            gains.append(float(gain[near][int(np.argmax(score[near]))]) / float(level[first:first + PROBE].mean()))
            # sin efectos encima y con la música a un solo nivel (el juego la sube y la baja con órdenes): ahí lo grabado
            # tiene que ser la pista tal cual
            edge = COARSE if coarse_from is not None and first >= coarse_from else 0
            around = level[max(0, first - edge):first + PROBE + edge]
            if not bool(busy[first:first + PROBE].any()) and float(around.min()) == float(around.max()):
                clean.append((best, gains[-1]))
        seg.update(trozos_que_tendrian_que_sonar=due, trozos_oidos=len(found))
        if due:
            seg["tarda_ms"] = round(1000 * delay / RATE, 1)
        if found:
            seg.update(parecido=round(float(np.median(found)), 3), nivel_grabado_entre_pista=round(float(np.median(gains)), 3),
                       trozos_sin_efectos=len(clean))
        if clean:
            seg.update(parecido_sin_efectos=round(min(c[0] for c in clean), 4),
                       nivel_sin_efectos=round(float(np.median([c[1] for c in clean])), 3))
        return seg, (delay if found else None), (float(np.median(gains)) if gains else 1.0)

    tracks = []
    for i, (when, what, value, how, irq) in enumerate(cd):
        if what != "pista":
            continue
        once = how == "una vez"
        wait = int(gaps[irq]) if irq < len(gaps) and irq in loads else 0     # la orden sale al acabar la carga
        nxt = next((c for c in cd[i + 1:] if c[1] in ("pista", "pausa")), None)
        end, end_irq = (min(nxt[0], total), nxt[4]) if nxt else (total, len(exact) + CD_GO_WAIT + 1)
        s0 = when + wait
        order = dict(pista=value, como=how, pedida_s=round(s0 / RATE, 2), segundos_hasta_la_orden_siguiente=round((end - s0) / RATE, 2),
                     tramos=[])
        tracks.append(order)
        path = folder / f"pista{value:02d}.raw"
        if value not in recipe or not path.exists():
            order["falta_la_pista"] = True
            continue
        skip = recipe[value].get("silencio_previo_sectores", 0) * 2352 // 4
        audio = np.fromfile(path, dtype="<i2").reshape(-1, 2).astype(np.float32).mean(axis=1)[skip:]
        at0, pos0, why, from_irq = s0, 0, "orden", irq
        before = None                                        # del tramo anterior a una carga: alineación, nivel y la carga
        for _ in range(64):
            later = loads[loads > from_irq]
            stop_irq = int(later[0]) if len(later) else None
            stop = int(exact[stop_irq]) if stop_irq is not None else total      # una carga para el lector
            until = min(stop, end)
            shift = PROBE_REACH if why == "sigue" else 0     # el primer trozo, algo después del empalme
            seg, delay, gain = measure(audio, at0 + shift, pos0 + shift, until)
            seg = dict(como=why, desde_s=round(at0 / RATE, 2), posicion_en_la_pista_s=round(pos0 / RATE, 2)) | seg
            if why == "sigue" and 0 < seg["trozos_que_tendrian_que_sonar"] <= WHOLE_PIECES:
                # hasta que acabe el tramo o la pista (que entonces vuelve al principio)
                a, b = at0 + WHOLE_FROM, min(until, at0 + WHOLE_FROM + WHOLE_LONG, at0 + len(audio) - pos0)
                here = float(level[a:b].mean()) if b > a else 0.0
                place = whole(mono, audio, a, b, pos0 + WHOLE_FROM - PROBE_LATE, pos0 + WHOLE_FROM + PROBE_EARLY) if here >= 0.2 else None
                here = weighed(level[a:b], audio, place[0]) if place is not None else here
                if place is not None and place[3] >= WHOLE_TIMES and abs(place[2] / max(here, 1e-3) - 1.0) <= WHOLE_LEVEL:
                    delay, gain = pos0 + WHOLE_FROM - place[0], place[2] / here
                    seg.update(trozos_oidos=seg["trozos_que_tendrian_que_sonar"], tarda_ms=round(1000 * delay / RATE, 1),
                               parecido=round(place[1], 3), nivel_grabado_entre_pista=round(gain, 3),
                               entero=dict(segundos=round((b - a) / RATE, 2), desviaciones=round(place[3], 1)))
            if why == "orden" and until - at0 < BRIEF and seg["trozos_que_tendrian_que_sonar"] and (seg.get("parecido") or 0.0) < BRIEF_SURE:
                a, b = at0 + BRIEF_FROM, until - RATE // 50
                here = float(level[a:b].mean()) if b > a else 0.0
                place = whole(mono, audio, a, b, BRIEF_FROM - PROBE_LATE, BRIEF_FROM + PROBE_EARLY) if here >= 0.2 else None
                here = weighed(level[a:b], audio, place[0]) if place is not None else here
                if place is not None and place[3] >= WHOLE_TIMES and abs(place[2] / max(here, 1e-3) - 1.0) <= WHOLE_LEVEL:
                    delay, gain = BRIEF_FROM - place[0], place[2] / here
                    seg.pop("parecido_sin_efectos", None)
                    seg.update(trozos_que_tendrian_que_sonar=1, trozos_oidos=1, tarda_ms=round(1000 * delay / RATE, 1),
                               parecido=round(place[1], 3), nivel_grabado_entre_pista=round(gain, 3),
                               entero=dict(segundos=round((b - a) / RATE, 2), desviaciones=round(place[3], 1)))
            align = at0 - pos0 + (delay or 0)                # la muestra de lo grabado en la que caería el principio de la pista
            if why == "sigue" and delay is not None and before is not None:
                was, was_gain, began, ended, sure = before
                here = float(level[min(max(began, 0), total - 1)])
                if sure:
                    t_stop = splice(mono, audio, was, began - RATE // 2, began + RATE, was_gain * here, False)
                else:                                        # antes de la carga no dio tiempo a medir por dónde iba: se
                    t_stop, was = began, began - pos0        # toma lo que habría sonado desde la orden, sin su retraso
                t_go = splice(mono, audio, align, ended - RATE // 4, min(ended + 3 * RATE, until), gain * here, True)
                if t_stop is not None and t_go is not None:
                    seg.update(silencio_s=round((t_go - t_stop) / RATE, 2), sigue_tras_la_carga_ms=round(1000 * (t_go - ended) / RATE, 1),
                               salto_ms=round(1000 * ((t_go - align) - (t_stop - was)) / RATE, 1))
            order["tramos"].append(seg)
            finish = align + len(audio)                      # donde se acaba la pista si nada la para
            if finish + PROBE_REACH < until:                 # se acaba sola: la que se repite vuelve al principio
                if once:
                    break
                why, at0, pos0, before = "vuelta", finish, 0, None
                from_irq = int(np.searchsorted(exact, finish)) - 1
                continue
            if stop_irq is not None and until == stop and stop < end:      # la para una carga
                if end_irq <= stop_irq + CD_GO_WAIT or stop_irq + 1 >= len(exact):
                    break                                    # el juego pide otra música antes de que la consola la siga
                before = (align, gain, stop, int(exact[stop_irq + 1]), delay is not None)
                why, at0, pos0, from_irq = "sigue", int(exact[stop_irq + 1]), max(0, stop - align), stop_irq
                continue
            break
    return tracks


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True, type=pathlib.Path)
    ap.add_argument("--tag", default="consola")
    ap.add_argument("--music", type=pathlib.Path, help="carpeta con las pistas del CD (pistaNN.raw) para comprobar la música")
    ap.add_argument("--wav-out", type=pathlib.Path, help="guarda lo previsto, para oírlo al lado de lo grabado")
    a = ap.parse_args(argv)
    build = a.build.resolve()
    run = build / f"run-{a.tag}"
    result = json.loads((run / "resultado.json").read_text(encoding="utf-8"))
    recorded = read_wav(run / "sonido.wav")
    frames = result["imagenes_del_emulador"]
    per_frame = len(recorded) / frames                    # muestras por imagen del emulador
    times = np.fromfile(run / "tiempos.bin", dtype="<u4")
    blanks = np.unwrap((times >> 16).astype(np.float64), period=65536.0)
    # la hora fina: el contador de 16 bits da la vuelta cada 0,29 s; los barridos dicen cuántas vueltas
    ticks = (times & 0xFFFF).astype(np.float64)
    step = np.diff(ticks) % 65536.0
    coarse = np.diff(blanks) * (per_frame / RATE) / TICK_S
    step += np.round((coarse - step) / 65536.0) * 65536.0
    fine = np.concatenate([[0.0], np.cumsum(step)])
    per_tick = (blanks[-1] - blanks[0]) * per_frame / max(fine[-1], 1.0)      # muestras por paso, medido en la pasada
    base = np.round(fine * per_tick).astype(np.int64)
    # Una pasada más larga que el registro de horas de la consola: de las interrupciones que no caben se sabe la imagen
    # del emulador en la que se dieron (barridos.bin, de tools/saturn_run.py). Su hora sale con una imagen de margen.
    known = len(base)
    seen = np.fromfile(run / "barridos.bin", dtype="<i4").astype(np.float64) if (run / "barridos.bin").exists() else np.zeros(0)
    hours: dict = dict(interrupciones_con_la_hora_de_la_consola=known, con_la_del_emulador=max(0, len(seen) - known))

    def whole(first: np.ndarray) -> np.ndarray:
        """Las horas de todas las interrupciones: a las de la consola se añaden las del emulador, puestas en la misma
        cuenta con las interrupciones que tienen las dos."""
        if len(seen) <= known:
            return first
        shared = seen[:known] >= 0
        apart = first[shared] - seen[:known][shared] * per_frame
        shift = float(np.median(apart))
        hours["diferencia_entre_las_dos_ms"] = dict(
            percentil_5=round(float(np.percentile(apart - shift, 5)) / 44.1, 1),
            percentil_95=round(float(np.percentile(apart - shift, 95)) / 44.1, 1))
        return np.concatenate([first, np.round(seen[known:] * per_frame + shift).astype(np.int64)])

    log = ROOT / result["pc"]["registro"] / "escrituras.txt"
    sound_bin = (build / "cd" / "SOUND.BIN").read_bytes()

    def match_all(mono: np.ndarray, found: list) -> tuple[list, list, list, list, list]:
        """Cada nota buscada en lo grabado."""
        spans = sorted((first, last) for first, last, _, _, _ in found)
        scores, alone, delays, clear, moved = [], [], [], [], []
        for first, last, voice, irq, wave_mono in found:
            score, delay = note_match(mono, wave_mono, first, 0 if irq < known else COARSE)
            if np.isnan(score):
                continue
            end = min(last, first + NOTE)
            others = sum(1 for s0, s1 in spans if s0 < end + SEARCH and s1 > first - BEFORE) - 1
            if score > 0.9 and irq < known:             # para ajustar el reloj, las notas con la hora de la consola
                clear.append((first, delay))
            if others <= 0 and score < 0.8 and irq < known:
                again, there = note_match(mono, wave_mono, first, COARSE)
                if again > MOVED_FROM:
                    score, delay = again, there
                    moved.append(dict(interrupcion=irq, ms=round(there / 44.1, 1), parecido=round(again, 4)))
            scores.append(score)
            delays.append(delay)
            if others <= 0:
                alone.append(score)
        return scores, alone, delays, clear, moved

    def align(signal: np.ndarray) -> tuple[np.ndarray, np.ndarray, list, list]:
        """Dónde cae cada interrupción en lo grabado, y lo previsto con esas horas."""
        predicted, notes, cd = predict(log, sound_bin, whole(base), len(signal))
        # el desfase: la interrupción 0 cae en algún momento de lo grabado
        lag = best_lag(envelope(signal), envelope(predicted)) * BLOCK
        lag += best_lag(envelope(signal, 44)[:220000], envelope(np.roll(predicted, lag, axis=0), 44)[:220000]) * 44
        # las notas claras dicen cuánto se va el reloj de la consola del de las muestras a lo largo de la pasada (la
        # relación entre los dos se mide con los barridos, que son enteros): se corrige con una recta
        shifted_notes = [(first + lag, last + lag, voice, irq, w) for first, last, voice, irq, w in notes]
        _, _, _, clear, _ = match_all(signal.mean(axis=1), shifted_notes)
        slope, offset = np.polyfit([c[0] - lag for c in clear], [c[1] for c in clear], 1) if len(clear) > 20 else (0.0, 0.0)
        fit.update(desfase=int(lag), pendiente=float(slope), resto=float(offset), notas_claras=len(clear))
        del predicted, notes, shifted_notes
        exact = whole(np.round(base * (1.0 + slope) + offset).astype(np.int64) + lag)
        predicted, notes, cd = predict(log, sound_bin, exact, len(signal))
        return exact, predicted, notes, cd

    fit: dict = {}

    exact, predicted, notes, cd = align(recorded)
    actual = recorded
    mono = actual.mean(axis=1)
    scores, alone, delays, clear, moved = match_all(mono, notes)

    # la señal entera, desde la primera interrupción
    since = max(0, int(exact[0]) // BLOCK)
    env_a, env_p = envelope(actual)[since:], envelope(predicted)[since:]
    m = min(len(env_a), len(env_p))
    env_a, env_p = env_a[:m], env_p[:m]
    loud_p, loud_a = env_p > 0.02 * env_p.max(), env_a > 0.02 * env_a.max()
    both = loud_p | loud_a
    ratio = float(np.sqrt((env_a[loud_p] ** 2).sum() / max((env_p[loud_p] ** 2).sum(), 1e-9)))
    correlation = float(np.corrcoef(env_a[both], env_p[both])[0, 1]) if both.sum() > 10 else float("nan")
    missing = int((loud_p & (env_a < 0.25 * ratio * env_p)).sum())
    extra = int((loud_a & (ratio * env_p < 0.25 * env_a)).sum())

    def q(values: list, p: float) -> float | None:
        return round(float(np.percentile(values, p)), 3) if values else None

    summary = dict(
        pasada=str(run.relative_to(ROOT)).replace("\\", "/"), segundos_grabados=round(len(actual) / RATE, 1),
        muestras_por_imagen=round(per_frame, 3), desfase_muestras=int(exact[0] - base[0]),
        primera_interrupcion_s=round(float(exact[0]) / RATE, 2), con_musica_encima=bool(a.music), ajuste_de_horas=fit,
        horas=hours,
        envolvente=dict(correlacion=round(correlation, 4), nivel_grabado_entre_previsto=round(ratio, 3),
                        bloques_con_sonido_previsto=int(loud_p.sum()), de_ellos_casi_mudos_en_lo_grabado=missing,
                        bloques_con_sonido_grabado=int(loud_a.sum()), de_ellos_sin_nada_previsto=extra),
        notas=dict(arrancadas=len(notes), comparadas=len(scores),
                   correlacion=dict(percentil_5=q(scores, 5), percentil_25=q(scores, 25), mediana=q(scores, 50)),
                   por_encima_de_0_8=int(sum(s > 0.8 for s in scores)), por_debajo_de_0_3=int(sum(s < 0.3 for s in scores)),
                   solas=dict(notas=len(alone), percentil_5=q(alone, 5), mediana=q(alone, 50),
                              por_debajo_de_0_8=int(sum(s < 0.8 for s in alone)), fuera_de_su_sitio=moved),
                   retraso_ms=dict(percentil_5=q([d / 44.1 for d in delays], 5), mediana=q([d / 44.1 for d in delays], 50),
                                   percentil_95=q([d / 44.1 for d in delays], 95))),
        ordenes_al_cd=len(cd))
    ok_notes = bool(scores) and summary["notas"]["solas"]["mediana"] is not None and summary["notas"]["solas"]["mediana"] > 0.9
    ok_notes = ok_notes and not any(s < 0.8 for s in alone) and len(moved) <= max(1, MOVED_MAX * len(alone))
    ok = (correlation > 0.9 and ok_notes and 0.8 < ratio < 1.25
          and missing <= 0.02 * max(int(loud_p.sum()), 1) and extra <= 0.02 * max(int(loud_a.sum()), 1))
    if a.music:
        reader = run / "lector.json"
        rests = ([m["interrupciones"] for m in json.loads(reader.read_text(encoding="utf-8"))["paradas_para_leer"]]
                 if reader.exists() else None)
        tracks = check_music(recorded, predicted, cd, exact, a.music, rests,
                             int(exact[known]) if len(exact) > known else None)
        parts = [dict(pista=t["pista"]) | part for t in tracks for part in t["tramos"]]
        due = [t for t in parts if t.get("trozos_que_tendrian_que_sonar")]
        heard = [t for t in due if t["trozos_oidos"]]
        starts = [t for t in heard if t["como"] == "orden"]
        follows = [t for t in due if t["como"] == "sigue"]
        loops = [t for t in due if t["como"] == "vuelta"]
        pieces = sum(t["trozos_que_tendrian_que_sonar"] for t in due)
        lost = pieces - sum(t["trozos_oidos"] for t in due)
        clean = [t["parecido_sin_efectos"] for t in heard if "parecido_sin_efectos" in t]
        early = [t["pista"] for t in starts if t["tarda_ms"] < -30.0]
        jumps = [t["salto_ms"] for t in follows if "salto_ms" in t]

        def spread(values: list) -> dict:
            return dict(minimo=q(values, 0), mediana=q(values, 50), maximo=q(values, 100))

        summary["musica"] = dict(
            ordenes_de_pista=len(tracks), tramos_con_tiempo_para_sonar=len(due), oidos=len(heard),
            no_oidos=[[t["pista"], t["como"]] for t in due if not t["trozos_oidos"]], empiezan_mas_adelante_de_su_principio=early,
            trozos_que_tendrian_que_sonar=pieces, de_ellos_no_oidos=lost,
            desde_la_orden=dict(tramos=sum(1 for t in due if t["como"] == "orden"), oidos=len(starts),
                                tarda_ms=spread([t["tarda_ms"] for t in starts])),
            tras_una_carga=dict(tramos=len(follows), oidos=sum(1 for t in follows if t["trozos_oidos"]),
                                salto_ms=spread(jumps), silencio_s=spread([t["silencio_s"] for t in follows if "silencio_s" in t]),
                                sigue_tras_la_carga_ms=spread([t["sigue_tras_la_carga_ms"] for t in follows if "sigue_tras_la_carga_ms" in t])),
            vueltas_al_principio=dict(tramos=len(loops), oidas=sum(1 for t in loops if t["trozos_oidos"]),
                                      tarda_ms=spread([t["tarda_ms"] for t in loops if t["trozos_oidos"]])),
            nivel_grabado_entre_pista=spread([t["nivel_grabado_entre_pista"] for t in heard]),
            parecido_sin_efectos=dict(tramos=len(clean), minimo=q(clean, 0), mediana=q(clean, 50)),
            detalle=tracks)
        # el veredicto de una pasada con música es el de la música: cada tramo con tiempo para sonar se oye (casi todos
        # sus trozos, con el mismo retraso), las pistas empiezan por su principio, después de una carga siguen donde
        # iban, y donde no hay efectos lo grabado es la pista tal cual
        ok = (bool(due) and len(heard) == len(due) and not early and lost <= 0.05 * pieces
              and bool(clean) and all(c > PROBE_CLEAN for c in clean)
              and all("salto_ms" in t and abs(t["salto_ms"]) <= SPLICE_MS for t in follows))
    summary["veredicto"] = "SUENA LO PREVISTO" if ok else "NO CASA CON LO PREVISTO"
    (run / "escucha.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    if a.wav_out:
        with wave.open(str(a.wav_out), "wb") as w:
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(np.clip(predicted * ratio, -32768, 32767).astype("<i2").tobytes())
    print(json.dumps({k: v for k, v in summary.items() if k != "musica"} | (
        {"musica": {k: v for k, v in summary["musica"].items() if k != "detalle"}} if "musica" in summary else {}),
        ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
