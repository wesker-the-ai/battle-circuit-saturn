#!/usr/bin/env python3
"""Empaqueta el sonido para Saturn (fase 4): las muestras de los efectos y la tabla de órdenes -> SOUND.BIN.

uso: sound_packs.py [--fixed 360448] [--repeats 0.4] [--length 0.5] [--demo-weight 112] [--scenes-weight 25]
                    [--out work/saturn/sonido] [--japanese]

En Saturn cada efecto es una muestra de 8 bits en la memoria del SCSP (512 KiB) y cada música una pista del CD
(runtime/bc_sound.h, que dice también el formato de la tabla y del archivo). No caben todos los efectos a la vez:
  - un juego FIJO, cargado una vez al arrancar, que vale para todas las escenas. Los de ALWAYS (lo que suena al perder,
    que puede pasar en cualquiera) van siempre;
  - un juego POR ESCENA, que se cambia con los gráficos. Los de ALWAYS_IN van siempre en la suya (la voz de cada
    personaje al elegirlo).
Qué va en cada uno sale de contar cuánto se pide cada sonido en cada escena (share_out). Cuentan las diez grabaciones de
MAME (tools/sound_census.py), las partidas al azar, que son muchas más y con los cinco personajes por todo el juego, y las
escenas que se pueden saltar, vistas enteras (las dos, de tools/sound_play.py). Lo que falta de verdad en una partida se
mide en otras que no se han contado (sound_play.py --seeds).

De cada sonido hay varias versiones, con más o menos agudos y con el final entero o recortado, y se sabe cuánto se oye en
cada una (calidad.json, de tools/sound_quality.py). El reparto elige a la vez qué sonidos van y en qué versión: el mismo
puede ir mejor en una escena que en otra. Lo que vale un sonido en una escena es, sumando las partidas que pasan por ella,
las veces que se pide elevadas a --repeats (que falte un golpe que suena mil veces no es mil veces peor que quedarse sin
la única frase de un jefe) por lo que dura elevado a --length. Y de una versión que conserva una parte del sonido, esa
parte elevada a --fidelity: la mitad de una voz no es media voz, es un murmullo.

La demostración cambia de paquete de gráficos cada pocos segundos (runtime/bc_scene.h: D000 a D008), pero no de
muestras: todas sus claves comparten un juego, que se lee una vez, al empezar la historia. Sale de los censos de la
vuelta entera (work/census/sonido/demo-*.bin, de tools/demo_census.py). Es siempre la misma y dura poco al lado de las
partidas: cada orden suya pesa --demo-weight veces.
El final del juego también tiene paquete de gráficos propio (06F0), y sus muestras son las de la zona 0 del nivel 7
(0600), que era su clave: en el índice, las dos apuntan al mismo sitio.
La tabla lleva TODAS las órdenes, también las de los sonidos que no están cargados: ocupan sus canales igual, sin
sonar, para que lo que entra y lo que no entra no dependa de qué muestras cupieron.

El nivel: las muestras están en las unidades de MAME por altavoz con el sonido en el centro; se suben GAIN veces (como
las pistas de música), se guardan a toda la escala de 8 bits y el TL del SCSP las deja en su sitio.

Las voces de los personajes se graban para cada versión del juego: con las japonesas (--japanese) salen otra tabla y otro
reparto, work/saturn/sonido-japon, que en el disco es SOUNDJ.BIN. Las partidas son las mismas: se cuentan con sus voces
cambiadas por las japonesas, como dice tools/sound_voices.py. Cada archivo lleva solo las órdenes que se piden con sus
voces.

Entra: work/sonido/ (catalogo.json, chip.json, cortes.json, paradas.json, efectos.json, efectos-24k.f32, calidad.json) y
el censo de sonido. Sale: SOUND.BIN y sonido.json (qué hay en cada escena, qué falta, pistas del CD). Deriva del ROM: se
queda en work/.
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import pathlib
import re
import struct
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import qsound_render  # noqa: E402
import sound_exact  # noqa: E402
import sound_catalog  # noqa: E402

RATES = (689, 1102, 1378, 2205, 2756, 3307, 4000, 4800, 5512, 6615, 8000, 9600, 11025, 13230, 16000, 19200, 22050)
GAIN = 3.0                                     # nivel sobre el de MAME, como las pistas de música
FADE, FADE_CUT = 240, 1440                     # muestras a 24 kHz en las que se apaga el final, y si va recortado
RAM_BYTES = 0x80000
TABLE_AT, ROWS_AT, ROW, ROWS_MAX, CLIPS_AT = 0x20, 0x30, 48, 741, 0x8C00
EXCEPTIONS_MAX = 32                            # parejas que no siguen los dos números (6 bytes cada una, tras las filas)
assert ROWS_AT + ROWS_MAX * ROW + EXCEPTIONS_MAX * 6 <= CLIPS_AT      # como runtime/bc_sound.h
ROW_FORMAT = ">HHHHIHH16s16s"                # número, clase y TL, frecuencia o pista, muestras, dónde, imágenes que
                                             # suena, canales, fuerzas por canal, ocupación por canal
assert struct.calcsize(ROW_FORMAT) == ROW
EFFECT, ABSENT, MUSIC, TUNE, NOTHING = range(5)
ANY_SCENE = 0xFFFFFFFF
DEMO = 0xD000                                  # BC_DEMO, de runtime/bc_scene.h: la primera clave de la demostración
ENDING, ENDING_AS = 0x06F0, 0x0600             # BC_ENDING, el final del juego, y la clave con la que comparte muestras
FRAMES_PER_SECOND = 59.637
# Siempre en el juego fijo, por poco que salgan en el censo: el aviso de la cuenta atrás de continuar y el rótulo de fin
# de partida. Decisión del usuario, 2026-12-24 («Sí, mételos»). tools/sound_lose.py comprueba que suenan al perder.
# Y la moneda (0050): con el modo ARCADE del menú (fase 6, 2026-12-26) L y R son las ranuras de la placa, y el juego la
# pide en cualquier escena. Sin ese modo no se pide nunca: no sale en ningún censo.
ALWAYS = (0x0056, 0x0091, 0x0050)
# Las frases habladas de los personajes (v0.4.8+: el usuario, con SOUND SET, oyó «como en una cueva» la 00A3, la 00C2 y la
# 00E2, que iban a 1.378, 2.756 y 2.204 Hz): siempre en el fijo y con su propia exigencia (--phrases-at-least). Las de
# la segunda línea son las de las voces japonesas; se cogen las que se piden.
# Gritos y ruidos que el usuario oyó mal con SOUND SET (2.204 a 4.000 Hz): también en el fijo, con --extra-at-least. Con la
# exigencia de las frases no caben todos.
EXTRA = (0x00EE, 0x00CC, 0x00CD, 0x00A0, 0x00C8)
FIRST_PHRASE = 0x00A3      # la de C. Blue («No problem», según el usuario): suena también en la tabla de récords; 11 kHz
PHRASES = (0x00A2, 0x00A3, 0x00B2, 0x00C2, 0x00E2,      # la 00F3 (la planta) no: el usuario dice que no se ahoga
           0x00A1, 0x00B1, 0x00C1, 0x00E1, 0x00F1, 0x00F2)
# Siempre en el juego de una escena: la voz de cada personaje al elegirlo, que en la 0000 (la pantalla de elegir y el nivel 1)
# se pide una vez por partida y perdía el sitio frente a los golpes. Es la misma muestra para los cuatro jugadores. Las hay de
# las dos versiones (008f es de la de exportación, 008c de la japonesa); se cogen las que se piden. tools/sound_pick.py
# comprueba que suenan. Opción recomendada, con el visto bueno del usuario del 2026-12-24 («usa siempre las opciones
# recomendadas»).
# Y la voz del título al final de la presentación (0089, 3,1 s): suena sola sobre el título y en la v0.4.5 iba a tan poca
# frecuencia que el usuario la oyó «a muy baja calidad» en su consola (2026-12-28). Va en el juego de la demostración con
# la misma exigencia que las voces de elegir.
# Y la frase de cada personaje al acabar un nivel (00a4, 00b4, 00c4, 00e4 y 00f4; la de C. Blue es la 00b4): suena sola
# sobre el recuento, una vez por nivel, y el reparto la dejaba a 1.378 Hz. El usuario la oyó en su consola «muy apagada
# y baja de calidad» (v0.4.7, 2026-12-28). Va en la última zona de cada nivel con la exigencia de las voces de elegir.
VICTORY = (0x00A4, 0x00B4, 0x00C4, 0x00E4, 0x00F4, 0x00B3, 0x00C3, 0x00E3)       # las tres últimas, las de las voces japonesas
LAST_ZONES = (0x0102, 0x0202, 0x0303, 0x0405, 0x0502, 0x0604)       # y la 0000, que es todo el nivel 1
# Las de VICTORY iban aquí, en la última zona de cada nivel; con las frases y los gritos en el fijo ya no cabía lo obligado
# de la escena 0000, y van también en el fijo (se piden en todos los niveles).
ALWAYS_IN = {0x0000: (0x008A, 0x008B, 0x008C, 0x008D, 0x008E, 0x008F), DEMO: (0x0089,)}
# Los que no se piden nunca y no gastan sitio. Hasta el modo ARCADE era la moneda; ahora, ninguno.
UNUSED = ()
# Los que van mezclados en la pista de CD de una música (tools/sound_music.py, WITH): la placa los pide siempre con ella,
# una imagen después. No gastan memoria: su fila queda sin muestra (toma sus canales y no suena).
IN_TRACK = (0x002F,)
# Los sonidos PROPIOS de una escena (--own): los que se piden en ella en buena parte de las partidas que pasan por ahí, y
# así en OWN_SCENES escenas como mucho (los golpes y las voces de siempre se piden en todas, y ya ganan su sitio solos).
# Suenan una vez, en un momento concreto (un portal, la transformación de un jefe), y por veces perdían siempre el sitio:
# van en el juego de esa escena pase lo que pase, aunque sea en su versión más pequeña. La demostración no entra en la
# regla: todo lo suyo se pide en todas las vueltas. Petición del usuario, 2026-12-27.
OWN, OWN_SCENES = 0.3, 3
# Los exponentes del reparto. Hasta la v0.4.3 eran 0,4 y 1,3: ganaba la calidad de lo que más se pide, y a cada escena le
# faltaban de 15 a 37 sonidos de los que se piden pocas veces; en consola el juego quedaba «un poco mudo» (el usuario,
# 2026-12-27). Con 0,3 y 0,8 entran muchos más, a menos frecuencia: de 620 parejas de escena y sonido sin muestra a 428,
# y de lo que se oye de cada sonido, de 93,0 a 92,1 de cada 100 (docs/fase6-consola.md, 9.6).
REPEATS, FIDELITY = 0.3, 0.8
# La voz del título, en la demostración: con 0,88 se iba a 22 kHz, la mitad del sitio de la demostración, y dejaba fuera
# otros 13 sonidos suyos. Con esta cota va a 11 kHz, como las voces de elegir.
FLOOR_IN = {DEMO: 0.84}
VOICES_AT_LEAST = 0.88                         # y de la voz de cada personaje al elegirlo (11 kHz): suena sola, y a menos se nota
AT_LEAST = 0.75                                # la parte que se tiene que oír, como poco, de los que van siempre
SECTOR = 2048
FIRST_TRACK = 2                                # la pista 1 del disco son los datos


def rate_word(hz: int) -> int:
    """Como sat_scsp_rate_word() del kit: OCT en los bits 14 a 11, FNS en los bits 9 a 0."""
    base, h, octave = 44100, hz, 0
    while h >= 2 * base and octave < 7:
        base *= 2
        octave += 1
    while h < base and octave > -8:
        h *= 2
        octave -= 1
    fns = (h * 1024 + base // 2) // base - 1024
    if fns > 1023:
        fns, octave = 0, octave + 1
    return ((octave & 15) << 11) | fns


def real_rate(word: int) -> float:
    octave = (word >> 11) & 15
    octave -= 16 if octave > 7 else 0
    return 44100 * 2.0 ** octave * (1 + (word & 1023) / 1024)


def size_at(count: int, rate: int) -> int:
    """Bytes de un sonido de tantas muestras a 24 kHz, guardado a esa frecuencia."""
    samples = int(count / qsound_render.RATE * real_rate(rate_word(rate)))
    return (samples + 1) & ~1


def fill(value: np.ndarray, size: np.ndarray, room: float, must: np.ndarray) -> tuple[np.ndarray, float]:
    """Qué versión de cada sonido va en un sitio (-1: ninguna), y el precio por byte al que se ha llenado.

    value[sonido][versión], size[sonido][versión]. A cada precio, cada sonido se queda con la versión que más gana
    después de pagar sus bytes; se busca el precio más bajo al que caben, y lo que sobra se llena con las mejoras que más
    dan por byte. must: los que tienen que ir, aunque sea en la versión más pequeña."""
    rows = np.arange(len(value))

    def at(price):
        net = value - price * size
        pick = net.argmax(axis=1)
        pick[(net[rows, pick] <= 0) & ~must] = -1
        return pick

    def used(pick):
        return size[rows, pick][pick >= 0].sum()

    low, high = 1e-15, max(float((value / size).max()), 1e-14) * 1.001
    pick = at(low)
    if used(pick) <= room:
        high = low
    else:
        for _ in range(45):
            middle = math.sqrt(low * high)
            if used(at(middle)) > room:
                low = middle
            else:
                high = middle
        pick = at(high)
    left = room - used(pick)
    if left < 0:
        sys.exit("los sonidos que van siempre no caben en su sitio")
    while True:
        there = pick >= 0
        more = size - np.where(there, size[rows, pick], 0.0)[:, None]
        gain = value - np.where(there, value[rows, pick], 0.0)[:, None]
        fits = (more > 0) & (more <= left) & (gain > 0)
        if not fits.any():
            return pick, high
        k, v = divmod(int(np.divide(gain, more, out=np.zeros_like(gain), where=fits).argmax()), size.shape[1])
        left -= more[k, v]
        pick[k] = v


def share_out(worth: np.ndarray, size: np.ndarray, heard: np.ndarray, always: list, always_in: dict, fixed_room: int,
              scene_room: int, rounds: int = 150) -> tuple[np.ndarray, list, float, float]:
    """Qué versión de cada sonido va en el juego fijo y en el de cada escena, lo que valen en total y la cota: lo que
    valdrían, como mucho, con cualquier reparto. -1: no va.

    worth[escena][sonido]: lo que vale oírlo entero en esa escena (la demostración es una escena más). heard: qué parte se
    oye en cada versión; size, sus bytes. always: los que van en el fijo pase lo que pase. always_in: {escena: los que van
    en ella pase lo que pase, si no están en el fijo}. Un sonido en el fijo ocupa una vez y vale para todas las escenas.

    Cada sitio tiene un precio por byte. Un sonido va al fijo si, pagando lo que ocupa, gana ahí más que sumando lo que
    ganaría en cada escena pagando el precio de ella. Los precios suben donde lo elegido no cabe y bajan donde sobra
    (relajación lagrangiana). En cada vuelta se hace un reparto de verdad con esos precios, y se queda el mejor."""
    scenes, count = worth.shape
    rows = np.arange(count)
    pinned = np.zeros(count, dtype=bool)
    pinned[always] = True
    must = np.zeros(worth.shape, dtype=bool)
    for i, keys in always_in.items():
        must[i, keys] = True
    total = worth.sum(axis=0)
    room = np.array([fixed_room] + [scene_room] * scenes, dtype=np.float64)

    def grade(pick):
        return np.where(pick >= 0, heard[rows, pick], 0.0)

    def complete(fixed: np.ndarray) -> tuple[float, np.ndarray, list, list]:
        """Con ese juego fijo, lo que vale todo, el de cada escena y el precio de cada una."""
        inside = fixed >= 0
        got, per, prices = float((total * grade(fixed)).sum()), [], []
        for i in range(scenes):
            value = worth[i][:, None] * heard
            value[inside] = 0.0
            pick, price = fill(value, size, scene_room, must[i] & ~inside)
            per.append(pick)
            prices.append(price)
            got += float((worth[i] * grade(pick)).sum())
        return got, fixed, per, prices

    first, price = fill(total[:, None] * heard, size, fixed_room, pinned)
    best = complete(first)
    price = np.array([price] + best[3])
    bound, step, stuck = math.inf, 1.0, 0
    for _ in range(rounds):
        net = worth[:, :, None] * heard[None] - price[1:, None, None] * size[None]
        version = net.argmax(axis=2)
        in_scene = np.where(must, net.max(axis=2), np.maximum(net.max(axis=2), 0.0))      # lo que gana cada uno en cada escena
        apart = in_scene.sum(axis=0)
        net = total[:, None] * heard - price[0] * size
        in_fixed = net.max(axis=1)
        to_fixed = (in_fixed > apart) | pinned
        value = float(np.where(to_fixed, in_fixed, apart).sum() + (price * room).sum())
        if value < bound * (1 - 1e-6):
            bound, stuck = value, 0
        else:
            stuck += 1
            if stuck > 12:
                step, stuck = step * 0.6, 0
        tried = complete(fill(total[:, None] * heard - apart[:, None], size, fixed_room, pinned)[0])
        if tried[0] > best[0]:
            best = tried
        there = ((in_scene > 0) | must) & ~to_fixed
        used = np.array([size[rows, net.argmax(axis=1)][to_fixed].sum()] + [size[rows, version[i]][there[i]].sum() for i in range(scenes)])
        excess = used - room
        if not excess.any():
            break
        price = np.maximum(price + step * max(value - best[0], 1e-9) * excess / (excess @ excess), 1e-15)
    return best[1], best[2], best[0], bound


def coverage(asked: np.ndarray, different: np.ndarray, grades: np.ndarray, scenes: list) -> dict:
    """asked[escena][sonido]: veces que se pide un efecto; different: en cuántas partidas se pide; grades: cuánto se oye."""
    loaded = grades > 0
    by_scene = asked.sum(axis=1)
    part = np.where(by_scene > 0, (asked * loaded).sum(axis=1) / np.maximum(by_scene, 1), 2.0)
    worst = int(part.argmin())
    return dict(veces_que_se_pide_un_efecto=int(asked.sum()),
                con_su_muestra_cargada_de_cada_100=round(100 * float((asked * loaded).sum() / asked.sum()), 2),
                en_la_peor_escena_de_cada_100=round(100 * float(part[worst]), 2), peor_escena=f"{scenes[worst]:04x}",
                volumen_que_se_oye_de_cada_100=round(100 * float((asked * grades).sum() / asked.sum()), 1),
                sonidos_distintos_de_una_partida_que_suenan_de_cada_100=round(100 * float((different * loaded).sum() / different.sum()), 2))


def count(paths: list, demo: bool = False) -> dict[int, collections.Counter]:
    """Veces que se pide cada orden en cada escena. Lo de la demostración solo cuenta en sus censos (demo): las partidas
    empiezan con un rato de ella, hasta que entra la moneda."""
    out: dict[int, collections.Counter] = collections.defaultdict(collections.Counter)
    for path in paths:
        raw = np.fromfile(path, dtype=np.uint8).reshape(-1, 40)
        scene = raw[:, 4:8].copy().view(">u4")[:, 0].astype(np.int64)
        in_demo = scene >> 8 == DEMO >> 8
        scene = np.where(scene == ENDING, ENDING_AS, scene)
        key = np.where(in_demo, DEMO, scene) << 16 | raw[:, 9].astype(np.int64) << 8 | raw[:, 11]
        for k, n in zip(*(x.tolist() for x in np.unique(key[in_demo == demo], return_counts=True))):
            out[k >> 16][k & 0xFFFF] += n
    return out


def with_voices(by_scene: dict, changes: dict) -> dict:
    """Las mismas cuentas con las voces japonesas. changes: por qué números cambia cada orden de exportación y cuántas
    veces cada uno; si son varios, la cuenta se reparte entre ellos en esa proporción (el resto, para el primero)."""
    out: dict[int, collections.Counter] = collections.defaultdict(collections.Counter)
    for scene, by in by_scene.items():
        for code, n in by.items():
            to = sorted(changes.get(code, {code: 1}).items(), key=lambda x: (-x[1], x[0]))
            parts = [n * times // sum(t for _, t in to) for _, times in to]
            parts[0] += n - sum(parts)
            for (new, _), part in zip(to, parts):
                if part:
                    out[scene][new] += part
    return out


def played(census: pathlib.Path) -> list[pathlib.Path]:
    """Los censos de una carpeta de tools/sound_play.py."""
    summary = census / "resumen.json"
    if not summary.exists():
        sys.exit(f"no está {summary}: tools/sound_play.py (--record y --still)")
    return [census / f"{g['partida']}.bin" for g in json.loads(summary.read_text(encoding="utf-8"))["partidas"]]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--census", type=pathlib.Path, default=ROOT / "work" / "census" / "sonido")
    ap.add_argument("--sounds", type=pathlib.Path, default=ROOT / "work" / "sonido")
    ap.add_argument("--out", type=pathlib.Path, help="por omisión, work/saturn/sonido o, con --japanese, work/saturn/sonido-japon")
    ap.add_argument("--japanese", action="store_true", help="con las voces japonesas (tools/sound_voices.py)")
    ap.add_argument("--board", type=pathlib.Path,
                    help="carpeta de tools/sound_board_run.py: las muestras salen del modelo de la placa, solo con enteros "
                         "(lo que repite la página del parcheador), y se escribe receta.json")
    ap.add_argument("--fixed", type=int, default=360448, help="bytes del juego fijo de muestras")
    ap.add_argument("--voices-at-least", type=float, default=VOICES_AT_LEAST,
                    help="la parte que se tiene que oír, como poco, de la voz de cada personaje al elegirlo (ALWAYS_IN)")
    ap.add_argument("--phrases-at-least", type=float, default=0.80,
                    help="lo mismo, de las frases habladas de los personajes (PHRASES)")
    ap.add_argument("--human-rate", type=int, default=5512,
                    help="frecuencia mínima (Hz) de los sonidos de las filas 00A a 00E, vayan donde vayan; 0, sin mínimo")
    ap.add_argument("--extra-at-least", type=float, default=0.75, help="lo mismo, de los de EXTRA")
    ap.add_argument("--victory-at-least", type=float, default=VOICES_AT_LEAST,
                    help="lo mismo, de la frase de cada personaje al acabar un nivel (VICTORY)")
    ap.add_argument("--own", type=float, default=OWN,
                    help="parte de las partidas que pasan por una escena que tienen que pedir un sonido para que vaya "
                         "siempre en ella (0: sin esa regla)")
    ap.add_argument("--own-scenes", type=int, default=OWN_SCENES, help="en cuántas escenas, como mucho, para ser propio")
    ap.add_argument("--repeats", type=float, default=REPEATS, help="exponente de las veces que se pide un sonido en una partida")
    ap.add_argument("--length", type=float, default=0.5, help="exponente de lo que dura")
    ap.add_argument("--fidelity", type=float, default=FIDELITY, help="exponente de la parte que se oye de él")
    ap.add_argument("--demo-weight", type=float, default=112.0, help="lo que pesa cada orden de la demostración")
    ap.add_argument("--scenes-weight", type=float, default=25.0, help="lo que pesa cada orden de las escenas sin saltar")
    ap.add_argument("--busy-lead", type=float, default=5.0,
                    help="milisegundos que tarda el procesador de sonido en atender una orden")
    a = ap.parse_args(argv)
    a.out = a.out or ROOT / "work" / "saturn" / ("sonido-japon" if a.japanese else "sonido")

    def load(name):
        return json.loads((a.sounds / name).read_text(encoding="utf-8"))

    catalog = {int(e["numero"], 16): e for e in load("catalogo.json")["ordenes"]}
    chip = {int(e["numero"], 16): e for e in load("chip.json")["ordenes"]}
    cuts_file = load("cortes.json")
    cuts = {int(e["numero"], 16): e for e in cuts_file["ordenes"]}
    exceptions = b"".join(struct.pack(">HHBB", int(e["ocupa"], 16), int(e["llega"], 16), e["canal"], e["entra"])
                          for e in cuts_file.get("excepciones", []))
    if len(exceptions) > 6 * EXCEPTIONS_MAX:
        sys.exit(f"{len(exceptions) // 6} parejas fuera de la regla no caben ({EXCEPTIONS_MAX})")
    stopped = {int(e["numero"], 16) for e in load("paradas.json")["ordenes"] if e["ff05_la_calla"]}
    effects = load("efectos.json")
    sounds = effects["sonidos"]
    whole = np.fromfile(a.sounds / "efectos-24k.f32", dtype="<f4")
    quality = load("calidad.json")
    if {q["sonido"]: q["firma"] for q in quality["sonidos"]} != {s["sonido"]: s["firma"] for s in sounds if s["bytes"]} \
            or quality["ganancia"] != GAIN:
        sys.exit("calidad.json no es de estos sonidos: tools/sound_quality.py")
    versions = {q["sonido"]: q["versiones"] for q in quality["sonidos"]}
    sound_of = {int(code, 16): s["sonido"] for s in sounds for code in s["numeros"]}

    # los censos: veces que se pide cada orden en cada escena, por clases de partida, y lo que pesa cada clase
    demo_files = sorted(a.census.glob("demo-*.bin"))
    if not demo_files:
        sys.exit("no hay censo de sonido de la demostración: tools/demo_census.py")
    files = dict(grabaciones=sound_catalog.census_files(a.census), partidas_al_azar=played(a.census.parent / "sonido-azar"),
                 escenas_sin_saltar=played(a.census.parent / "sonido-escenas"), demostracion=demo_files)
    weight = dict(grabaciones=1.0, partidas_al_azar=1.0, escenas_sin_saltar=a.scenes_weight, demostracion=a.demo_weight)
    games = {name: [count([path], name == "demostracion") for path in paths] for name, paths in files.items()}
    voices_file = a.census.parent / "sonido-voces" / "voces.json"
    if not voices_file.exists():
        sys.exit(f"falta {voices_file}: tools/sound_voices.py")
    voices = json.loads(voices_file.read_text(encoding="utf-8"))
    if a.japanese:
        changes = {int(t, 16): {int(m, 16): n for m, n in by.items()} for t, by in voices["cambia"].items()}
        games = {name: [with_voices(by_scene, changes) for by_scene in many] for name, many in games.items()}
    asked = {}                                              # veces que se pide cada orden, en todas las partidas de cada clase
    for name, many in games.items():
        asked[name] = collections.defaultdict(collections.Counter)
        for by_scene in many:
            for scene, by in by_scene.items():
                asked[name][scene].update(by)
    others = {int(c, 16) for c in voices["solo_de_exportacion" if a.japanese else "solo_japonesas"]}
    codes = {c for by_scene in asked.values() for by in by_scene.values() for c in by if c < 0xFF00}
    if codes & others:
        sys.exit(f"se piden órdenes de las otras voces: {[f'{c:04x}' for c in sorted(codes & others)]}")
    codes = sorted((set(catalog) - others) | codes)
    if len(codes) > ROWS_MAX:
        sys.exit(f"{len(codes)} órdenes no caben en la tabla ({ROWS_MAX})")
    unknown = [f"{c:04x}" for c in codes if c not in catalog]
    if unknown:
        sys.exit(f"órdenes que se piden y no están en el catálogo (tools/sound_catalog.py --add y los pasos de detrás): {unknown}")

    # la música: las órdenes que FF05 calla. Las que no acaban, en bucle; las que acaban (sintonías), una vez. Primero van
    # las pistas de las que salen en las grabaciones (también en su rato de demostración): las que se añadan por otros
    # censos no les cambian el número
    recorded = {c for by in [*asked["grabaciones"].values(), *count(files["grabaciones"], True).values()] for c in by}
    music = sorted((c for c in codes if c in stopped), key=lambda c: (c not in recorded, c))
    track = {c: FIRST_TRACK + i for i, c in enumerate(music)}
    once = {c for c in music if catalog[c]["clase"] == "acaba"}
    unknown_music = [f"{c:04x}" for c in codes if c in catalog and catalog[c]["clase"] == "sigue" and c not in stopped]
    if unknown_music:
        sys.exit(f"órdenes que no acaban y que FF05 no calla (¿efectos en bucle?): {unknown_music}")

    # veces que suena cada sonido (no cada orden) en cada escena, sin la música
    def of_sounds(by: collections.Counter) -> collections.Counter:
        out = collections.Counter()
        for c, n in by.items():
            if c in sound_of and c not in stopped:
                out[sound_of[c]] += n
        return out

    plays = {name: {scene: of_sounds(by) for scene, by in by_scene.items()} for name, by_scene in asked.items()}
    scene_keys = sorted({scene for by_scene in plays.values() for scene in by_scene})
    where_scene = {scene: i for i, scene in enumerate(scene_keys)}
    seconds = np.array([s["entero_muestras"] / qsound_render.RATE for s in sounds])
    unused = [sound_of[c] for c in UNUSED + IN_TRACK if c in sound_of]
    shape = (len(scene_keys), len(sounds))
    times, different = ({name: np.zeros(shape) for name in games} for _ in range(2))
    worth = np.zeros(shape)
    for name, many in games.items():
        mine = np.zeros(shape)
        for by_scene in many:
            for scene, by in by_scene.items():
                for k, n in of_sounds(by).items():
                    times[name][where_scene[scene], k] += n
                    different[name][where_scene[scene], k] += 1
                    mine[where_scene[scene], k] += n ** a.repeats
        mine *= seconds ** a.length
        mine[:, unused] = 0.0
        # cada clase pesa en total lo que sus veces por su peso
        worth += mine * (weight[name] * times[name].sum() / mine.sum())
    worth /= worth.sum()
    # cuántas claves tiene la demostración: los grupos de la regla
    rule = re.search(r"static const u8 from\[(\d+)\]", (ROOT / "runtime" / "bc_scene.h").read_text(encoding="utf-8"))
    demo_keys = [DEMO + i for i in range(int(rule.group(1)) + 1)]

    scene_room = RAM_BYTES - CLIPS_AT - a.fixed
    scene_at = CLIPS_AT + a.fixed
    phrases = list(dict.fromkeys(sound_of[c] for c in PHRASES if c in codes and c in sound_of))
    extra = [sound_of[c] for c in EXTRA if c in codes and c in sound_of and sound_of[c] not in phrases]
    victory = [sound_of[c] for c in VICTORY if c in codes and c in sound_of]
    always = list(dict.fromkeys([sound_of[c] for c in ALWAYS] + phrases + extra + victory))
    always_in = {scene_keys.index(scene): list(dict.fromkeys(sound_of[c] for c in wanted if c in codes))
                 for scene, wanted in ALWAYS_IN.items()}

    # los propios de cada escena: en alguna clase de partidas con tres o más que pasen por ella, las piden esa parte
    own = []
    if a.own > 0:
        share = np.zeros(shape)
        for name, many in games.items():
            if name == "demostracion":
                continue
            through = np.zeros(len(scene_keys))
            for by_scene in many:
                for scene, by in by_scene.items():
                    if of_sounds(by):
                        through[where_scene[scene]] += 1
            share = np.maximum(share, np.where(through[:, None] >= 3, different[name] / np.maximum(through[:, None], 1), 0.0))
        share[:, unused] = 0.0
        if DEMO in where_scene:
            share[where_scene[DEMO]] = 0.0
        few = (share >= a.own).sum(axis=0) <= a.own_scenes
        for i, k in zip(*np.nonzero((share >= a.own) & few[None])):
            own.append((int(i), int(k)))
            always_in.setdefault(int(i), [])
            if int(k) not in always_in[int(i)]:
                always_in[int(i)].append(int(k))
    most = max(map(len, versions.values()))
    size, heard = np.full((len(sounds), most), np.inf), np.zeros((len(sounds), most))
    # las voces de los personajes de gritos «humanos» (filas 00A a 00E): nunca por debajo de --human-rate
    human = {sound_of[c] for c in codes if c in sound_of and 0xA0 <= c <= 0xEF} if a.human_rate else set()
    settled = {k: a.phrases_at_least if k in phrases else a.extra_at_least if k in extra else a.victory_at_least if k in victory
               else AT_LEAST for k in always}
    settled[sound_of[FIRST_PHRASE]] = max(a.phrases_at_least, VOICES_AT_LEAST)
    settled.update({sound_of[c]: FLOOR_IN.get(scene, max(AT_LEAST, a.victory_at_least if c in VICTORY else a.voices_at_least))
                    for scene, wanted in ALWAYS_IN.items() for c in wanted if c in codes})
    for k, some in versions.items():
        for v, (hz, _, length, part) in enumerate(some):
            if (k not in settled or part >= settled[k]) and (k not in human or hz >= a.human_rate or v == len(some) - 1):
                size[k, v], heard[k, v] = length, part
    fixed_pick, scene_picks, value, bound = share_out(worth, size, heard ** a.fidelity, always, always_in, a.fixed, scene_room)

    def chosen(pick: np.ndarray) -> list:
        return [(int(k), int(pick[k])) for k in np.flatnonzero(pick >= 0)]

    fixed = chosen(fixed_pick)
    per_scene = {scene: chosen(pick) for scene, pick in zip(scene_keys, scene_picks)}
    everything = np.arange(len(sounds))
    grades = np.array([np.where(fixed_pick >= 0, heard[everything, fixed_pick], np.where(pick >= 0, heard[everything, pick], 0.0))
                       for pick in scene_picks])
    got = {name: dict(censos=len(files[name]), pesa=weight[name], **coverage(times[name], different[name], grades, scene_keys))
           for name in games}
    per_scene[ANY_SCENE] = []

    # las muestras: del sonido entero a 24 kHz a su frecuencia, a 8 bits a toda escala, con su TL
    made: dict[tuple[int, int], dict] = {}

    board = {d["sonido"]: d for d in json.loads((a.board / "placa.json").read_text(encoding="utf-8"))["sonidos"]} if a.board else {}
    alike = []

    def exact(k: int, v: int) -> dict:
        """Como clip(), con enteros: la salida de un canal del modelo de la placa en vez de efectos-24k.f32."""
        s = sounds[k]
        rate, end, _, _ = versions[k][v]
        word = rate_word(rate)
        hz = real_rate(word)
        mono = np.fromfile(a.board / "mono" / f"{s['sonido']:03d}.i32", dtype="<i4").astype(np.int64)
        count = min(int(end * hz / qsound_render.RATE), 0xFFFF)
        op = dict(sonido=s["sonido"], begin=board[s["sonido"]]["begin"], length=end,
                  fade=min(FADE if end == s["entero_muestras"] else FADE_CUT, end), word=word, count=count)
        y = sound_exact.resample(sound_exact.faded(mono, op["begin"], end, op["fade"]), word, count)
        peak = float(np.abs(y).max()) * GAIN
        tl = int(math.floor(20 * math.log10(32512 / peak) / 0.375)) if 0 < peak < 32512 else 0
        tl = max(0, min(tl, 120))
        op["mul"] = int(round(GAIN * 10 ** (tl * 0.375 / 20) / 256 * 65536))
        data = sound_exact.clip(mono, op)
        return dict(word=word, hz=hz, tl=tl, data=data, samples=count, op=op,
                    frames=int(math.ceil(count / hz * FRAMES_PER_SECOND)) + 2)

    def clip(k: int, v: int) -> dict:
        if (k, v) not in made and a.board:
            made[k, v] = exact(k, v)
        if (k, v) not in made:
            s = sounds[k]
            rate, end, _, _ = versions[k][v]
            word = rate_word(rate)
            hz = real_rate(word)
            x = whole[s["entero_desde"]:s["entero_desde"] + end].astype(np.float64) * GAIN
            fade = min(FADE if end == s["entero_muestras"] else FADE_CUT, len(x))
            x[-fade:] *= np.linspace(1, 0, fade)
            y = qsound_render.resample(x, qsound_render.RATE, hz)[:0xFFFF]
            peak = float(np.abs(y).max())
            tl = int(math.floor(20 * math.log10(32512 / peak) / 0.375)) if 0 < peak < 32512 else 0
            tl = max(0, min(tl, 120))
            data = np.clip(np.rint(y * 10 ** (tl * 0.375 / 20) / 256), -128, 127).astype(np.int8)
            samples = len(data)
            if samples & 1:
                data = np.append(data, np.int8(0))
            made[k, v] = dict(word=word, hz=hz, tl=tl, data=data.tobytes(), samples=samples,
                              frames=int(math.ceil(samples / hz * FRAMES_PER_SECOND)) + 2)
        return made[k, v]

    placed = []                                  # por cada juego de muestras, en el orden en que van al archivo

    def place(some: list, at: int, room: int) -> tuple[bytes, dict]:
        image, where = bytearray(), {}
        placed.append([(len(image) if not i else None, k, v) for i, (k, v) in enumerate(some)])
        for k, v in some:
            where[k] = (at + len(image), v)
            image += clip(k, v)["data"]
        if len(image) > room:
            sys.exit(f"las muestras elegidas ocupan {len(image)} y hay {room}")
        return bytes(image), where

    fixed_image, fixed_where = place(fixed, CLIPS_AT, a.fixed)

    def busy_byte(ms: float) -> int:
        """Imágenes que una pista ocupa su canal, en un byte: hasta 127 tal cual; de ahí arriba, de 8 en 8.
        La orden que llega se atiende --busy-lead milisegundos después de mandarla: ese tiempo ya no cuenta."""
        frames = max(1, int(math.ceil((ms - a.busy_lead) / 1000 * FRAMES_PER_SECOND)))
        return frames if frames < 128 else min(255, 128 + -(-(frames - 128) // 8))

    def row_of(code: int, where: dict) -> bytes:
        """La fila de una orden en una escena (where: dónde está cada sonido cargado)."""
        none = bytes(16)
        if code in track:
            return struct.pack(ROW_FORMAT, code, TUNE if code in once else MUSIC, track[code], 0, 0, 0, 0, none, none)
        info = chip.get(code)
        tracks = info["pistas"] if info else {}
        if not tracks:
            touched = info["canales_tocados"] if info else []
            if not touched:
                return struct.pack(ROW_FORMAT, code, NOTHING, 0, 0, 0, 0, 0, none, none)
            # no suena pero escribe en unos canales: los toma (corta lo que hubiera) y los deja
            mask = sum(1 << c for c in touched)
            prio = bytes(0x0F if c in touched else 0 for c in range(16))
            busy = bytes(1 if c in touched else 0 for c in range(16))
            return struct.pack(ROW_FORMAT, code, ABSENT | min(touched) << 4, 0, 0, 0, 0, mask, prio, busy)
        main = min(tracks, key=lambda ch: (tracks[ch]["empieza_ms"], int(ch)))
        mask = sum(1 << int(ch) for ch in tracks)
        cut = cuts.get(code)
        prio = bytearray(16)
        busy = bytearray(16)
        for ch, t in tracks.items():
            sounding, entering = (cut["suena"][ch], cut["entra"][ch]) if cut and ch in cut["suena"] else (0, 15)
            prio[int(ch)] = sounding << 4 | entering
            ms = t["acaba_ms"]
            if ms >= 7900 and catalog[code]["dura_s"]:
                ms = max(ms, catalog[code]["dura_s"] * 1000)            # el repaso del chip mira 8 segundos
            busy[int(ch)] = busy_byte(ms)
        k = sound_of.get(code)
        if k is None or k not in where:
            return struct.pack(ROW_FORMAT, code, ABSENT | int(main) << 4, 0, 0, 0, 0, mask, bytes(prio), bytes(busy))
        at, v = where[k]
        c = clip(k, v)
        return struct.pack(ROW_FORMAT, code, c["tl"] << 8 | int(main) << 4 | EFFECT, c["word"], c["samples"], at,
                           c["frames"], mask, bytes(prio), bytes(busy))

    def pad(b: bytes) -> bytes:
        return b + bytes(-len(b) % SECTOR)

    scenes = sorted(per_scene)
    body = bytearray(pad(fixed_image))
    image_at = [SECTOR]                          # dónde cae cada juego de muestras en el archivo
    directory = []
    report = []
    for scene in scenes:
        image, where = place(per_scene[scene], scene_at, scene_room)
        where.update(fixed_where)
        rows = b"".join(row_of(code, where) for code in codes)
        head = struct.pack(">4sHHHHHH", b"BSND", 4, len(codes), len(exceptions) // 6, 0, 0, 0)
        table_bytes = head + rows + exceptions
        first = 1 + len(body) // SECTOR
        for key in demo_keys if scene == DEMO else [scene, ENDING] if scene == ENDING_AS else [scene]:
            directory.append((key, first, len(table_bytes), len(image)))
        image_at.append(SECTOR + len(body) + len(pad(table_bytes)))
        body += pad(table_bytes) + pad(image)
        by = {name: by_scene[scene] for name, by_scene in plays.items() if by_scene.get(scene)}
        weigh = lambda k: sum(weight[name] * n[k] for name, n in by.items())
        ask = {k for n in by.values() for k in n}
        missing = sorted((k for k in ask if k not in where and k not in unused), key=lambda k: -weigh(k))
        report.append(dict(escena=f"{scene:04x}" if scene != ANY_SCENE else "las demás", sonidos_que_piden=len(ask),
                           cargados_de_escena=len(per_scene[scene]), bytes_de_escena=len(image),
                           veces={name: dict(se_piden=sum(n.values()), con_muestra=sum(v for k, v in n.items() if k in where))
                                  for name, n in by.items()},
                           faltan=len(missing),
                           los_que_mas_faltan=[dict(orden=sounds[k]["representante"], veces={name: n[k] for name, n in by.items() if n[k]},
                                                    segundos=round(float(seconds[k]), 2)) for k in missing[:6]]))
    if len(directory) > (SECTOR - 32) // 16:
        sys.exit("demasiadas escenas para el índice")
    head = bytearray(SECTOR)
    struct.pack_into(">8sIIII", head, 0, b"BCSN0001", len(directory), 1, len(fixed_image), scene_at)
    for i, entry in enumerate(directory):
        struct.pack_into(">IIII", head, 32 + 16 * i, *entry)
    blob = bytes(head) + bytes(body)
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "SOUND.BIN").write_bytes(blob)
    if a.board:
        # la receta del parcheador: qué muestras hay que hacer y dónde va cada una en el archivo
        keys = sorted(made)
        number = {key: i for i, key in enumerate(keys)}
        spots = []
        for at, some in zip(image_at, placed):
            for _, k, v in some:
                size = len(made[k, v]["data"])
                assert blob[at:at + size] == made[k, v]["data"]
                spots.append([at, number[k, v]])
                at += size
        recipe = dict(archivo="SOUND.BIN", bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest(),
                      muestras=[made[key]["op"] for key in keys], sitios=spots)
        (a.out / "receta.json").write_text(json.dumps(recipe, separators=(",", ":")), encoding="utf-8")

    used_rates = collections.Counter(versions[k][v][0] for k, v in made)
    ever = {k for k, _ in made}
    summary = dict(
        archivo="SOUND.BIN", bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest(), voces="japonesas" if a.japanese else "de exportación",
        ordenes_en_la_tabla=len(codes),
        escenas=len(scenes) - 1, ganancia=GAIN, veces_elevadas_a=a.repeats, duracion_elevada_a=a.length, parte_que_se_oye_elevada_a=a.fidelity,
        memoria=dict(tabla_hasta=CLIPS_AT, fijo_bytes=a.fixed, fijo_usado=len(fixed_image), escena_desde=scene_at,
                     escena_bytes=scene_room, escena_usado_max=max(d[3] for d in directory)),
        sonidos=dict(distintos=len(sounds), en_el_juego_fijo=len(fixed), siempre_fijos=[f"{c:04x}" for c in ALWAYS],
                     siempre_en_su_escena={f"{k:04x}": [f"{c:04x}" for c in v if c in codes] for k, v in ALWAYS_IN.items()},
                     version_de_los_de_su_escena={f"{c:04x}": dict(zip(("hz", "muestras", "bytes", "parte_que_se_oye"),
                                                                  versions[sound_of[c]][dict(per_scene[s]).get(sound_of[c], dict(fixed).get(sound_of[c], 0))]))
                                                  for s, wanted in ALWAYS_IN.items() for c in wanted if c in codes},
                     solo_en_juegos_de_escena=len(ever - {k for k, _ in fixed}),
                     nunca_cargados=len(sounds) - len(ever), que_no_se_piden=[f"{c:04x}" for c in UNUSED],
                     muestras_distintas=len(made), recortadas=sum(versions[k][v][1] < sounds[k]["entero_muestras"] for k, v in made),
                     por_frecuencia=dict(sorted(used_rates.items()))),
        propios_de_escena=dict(parte_de_las_partidas=a.own, escenas_como_mucho=a.own_scenes, parejas=len(own), sonidos=len({k for _, k in own}),
                               por_escena={f"{scene_keys[i]:04x}": sum(1 for j, _ in own if j == i) for i in sorted({i for i, _ in own})}),
        cobertura=got, reparto=dict(vale=round(value, 4), como_mucho_podria_valer=round(bound, 4)),
        claves_de_la_demostracion=[f"{k:04x}" for k in demo_keys],
        musica=dict(pistas=len(music), primera_pista=FIRST_TRACK,
                    ordenes=[dict(orden=f"{c:04x}", pista=track[c], una_vez=c in once,
                                  veces_en_los_censos={name: n for name, by_scene in asked.items()
                                                       if (n := sum(by.get(c, 0) for by in by_scene.values()))}) for c in music]))
    (a.out / "sonido.json").write_text(json.dumps(dict(resumen=summary, por_escena=report), indent=1, ensure_ascii=False),
                                       encoding="utf-8")
    print(json.dumps({k: v for k, v in summary.items() if k != "musica"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
