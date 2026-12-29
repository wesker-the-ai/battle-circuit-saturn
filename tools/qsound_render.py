#!/usr/bin/env python3
"""Reproductor pequeño del QSound, en un solo canal y sin el efecto 3D (fase 4).

Entrada: lo que el programa de sonido escribe en el chip (tools/mame/sound_probe.lua, BC_SOUND_QS: microsegundos,
registro, dato) y las muestras del juego (la región ":qsound" de MAME, tools/mame/dump_region.lua).
Salida: la suma de las 16 voces a 24.038 muestras por segundo, antes del reparto entre altavoces.

Por qué no se usa el sonido que graba MAME: el QSound reparte cada voz entre los dos altavoces con filtros y
desfases (el efecto 3D), y los dos lados no se pueden sumar en un canal sin estropear el timbre. En Saturn cada
efecto es una muestra de un canal que el SCSP reparte con su propio registro, así que hace falta la voz limpia.

Lo que hace cada voz, como el programa del DSP (descrito en el código de MAME, src/devices/sound/qsoundhle.cpp;
aquí está reescrito, no copiado): posición con 12 bits de fracción, que avanza `tono` por muestra; al llegar al
final retrocede el largo del bucle; salida = volumen * muestra / 16384, con la muestra de 8 bits repetida en los
dos bytes. El eco es una línea de retardo con realimentación, alimentada con salida * envío.

No reproduce: el reparto entre altavoces, los filtros del efecto 3D, las tres voces ADPCM (este juego no las usa).
"""
from __future__ import annotations

import numpy as np

RATE = 60_000_000 / 2 / 1248                # 24.038,46 muestras por segundo
VOICES = 16
FRACTION = 12
POS_MAX, POS_MIN = 0x7FFFFFF, -0x8000000
ECHO_BASE = 0x554                           # el largo del eco es el registro 0xd9 menos esto


def _signed16(v: int) -> int:
    return v - 0x10000 if v & 0x8000 else v


def _positions(p0: int, rate: int, end: int, loop: int, count: int) -> tuple[np.ndarray, int]:
    """Las posiciones de las `count` muestras siguientes y la posición en que queda la voz."""
    if count <= 0:
        return np.zeros(0, dtype=np.int64), p0
    limit = end << FRACTION
    span = loop << FRACTION
    k = np.arange(count + 1, dtype=np.int64)
    if p0 < limit and (rate == 0 or p0 + rate * count < limit):
        p = p0 + rate * k                                   # no llega al final
    elif p0 < limit and 0 < rate <= span:
        first = -(-(limit - p0) // rate)                    # primera muestra que pasa del final
        p = p0 + rate * k
        inside = p[first:] - span - (limit - span)          # desde ahí da vueltas dentro del bucle
        p[first:] = inside % span + (limit - span)
    else:                                                   # casos raros: de una en una, como el DSP
        p = np.empty(count + 1, dtype=np.int64)
        at = p0
        for i in range(count + 1):
            p[i] = at
            at += rate
            if at >= limit:
                at -= span
            at = max(POS_MIN, min(POS_MAX, at))
    np.clip(p, POS_MIN, POS_MAX, out=p)
    return p[:count], int(p[count])


def render(writes: list[tuple[int, int, int]], rom: np.ndarray, seconds: float) -> tuple[np.ndarray, np.ndarray, dict]:
    """(voces sumadas, salida del eco, datos). Las dos en las unidades de 16 bits del DSP, a RATE muestras por segundo."""
    total = int(seconds * RATE)
    dry = np.zeros(total, dtype=np.int64)
    echo_in = np.zeros(total, dtype=np.int64)
    voice = [dict(bank=0, pos=0, rate=0, loop=0, end=0, vol=0, echo=0) for _ in range(VOICES)]
    feedback, echo_end = 0, 0
    mask = len(rom) - 1
    info = dict(voces=set(), eco=False)

    def advance(a: int, b: int) -> None:
        for n, v in enumerate(voice):
            p, v["pos"] = _positions(v["pos"], v["rate"], v["end"], v["loop"], b - a)
            if not v["vol"]:
                continue
            index = ((v["bank"] & 0x7f) << 16 | ((p >> FRACTION) & 0xffff)) & mask
            byte = rom[index].astype(np.int64)
            sample = np.where(byte >= 0x80, (byte << 8 | byte) - 0x10000, byte << 8 | byte)
            out = (_signed16(v["vol"]) * sample) >> 14
            dry[a:b] += out
            if v["echo"]:
                echo_in[a:b] += (out * _signed16(v["echo"])) << 2
                info["eco"] = True
            if out.any():
                info["voces"].add(n)

    now = 0
    for us, reg, data in writes:
        at = min(total, int(round(us * RATE / 1_000_000)))
        if at > now:
            advance(now, at)
            now = at
        if reg < 0x80:
            n, r = reg >> 3, reg & 7
            if r == 0:
                voice[(n + 1) % VOICES]["bank"] = data
            elif r == 1:
                v = voice[n]
                v["pos"] = _signed16(data) << FRACTION | (v["pos"] & 0xfff)
            elif r == 2:
                voice[n]["rate"] = data
            elif r == 3:
                v = voice[n]
                v["pos"] = (v["pos"] >> FRACTION) << FRACTION | data >> 4
            elif r == 4:
                voice[n]["loop"] = data
            elif r == 5:
                voice[n]["end"] = _signed16(data)
            elif r == 6:
                voice[n]["vol"] = data
        elif 0xba <= reg <= 0xc9:
            voice[reg - 0xba]["echo"] = data
        elif reg == 0x93:
            feedback = _signed16(data)
        elif reg == 0xd9:
            echo_end = data
    advance(now, total)

    wet = np.zeros(total, dtype=np.int64)
    length = echo_end - ECHO_BASE
    if info["eco"] and length > 1:
        # línea de retardo: lo que sale es la media de las dos muestras más viejas; entra lo nuevo más la realimentación
        stored = np.zeros(total + length + 1, dtype=np.int64)      # stored[j + length + 1]: lo guardado en la muestra j
        for a in range(0, total, length):
            b = min(total, a + length)
            old = (stored[a + 1:b + 1] + stored[a:b]) >> 1
            wet[a:b] = old
            stored[a + length + 1:b + length + 1] = (echo_in[a:b] + ((old * feedback) << 2)) >> 16
    info["voces"] = sorted(info["voces"])
    info["eco_largo"] = max(length, 0)
    return dry, wet, info


def resample(x: np.ndarray, src: float, dst: float, zeros: int = 14) -> np.ndarray:
    """Cambio de frecuencia de muestreo con un seno cardinal enventanado (paso bajo al 92 % de la banda que queda)."""
    if not len(x):
        return np.zeros(0)
    ratio = dst / src
    cut = min(1.0, ratio) * 0.92
    half = int(np.ceil(zeros / cut))
    count = int(len(x) * ratio)
    k = np.arange(-half, half + 1)
    padded = np.concatenate([np.zeros(half), x.astype(np.float64), np.zeros(half + 1)])
    out = np.zeros(count)
    step = max(1, (1 << 21) // len(k))                       # por trozos: un sonido largo entero no cabría en la memoria
    for first in range(0, count, step):
        t = np.arange(first, min(first + step, count)) / ratio
        base = np.floor(t).astype(np.int64)
        u = (t - base)[:, None] - k[None, :]                 # distancia de cada muestra de entrada al punto pedido
        kernel = cut * np.sinc(cut * u) * np.where(np.abs(u) < half, 0.5 + 0.5 * np.cos(np.pi * u / half), 0.0)
        kernel /= kernel.sum(axis=1, keepdims=True)
        out[first:first + len(t)] = (padded[base[:, None] + k[None, :] + half] * kernel).sum(axis=1)
    return out
