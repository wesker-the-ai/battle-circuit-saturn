#!/usr/bin/env python3
"""Las muestras del disco a partir de la salida de la placa de sonido, solo con enteros (docs/parcheador.md).

Lo que hay aquí es lo que la página del parcheador repite en JavaScript (tools/web/sound_make.js) y tiene que dar los
mismos bytes: nada de coma flotante, y toda división es hacia abajo. Ningún producto pasa de 2^53.

  prototype()                 la curva del filtro (nuestra; viaja en el parche): un seno cardinal con ventana de Hann, de
                              0 a 14 cruces, 64 puntos por cruce, a escala 2^14
  step(word)                  muestras de la placa por muestra del SCSP a la frecuencia de esa palabra, como fracción
  resample(m, word, count)    cambio de frecuencia de muestreo
  clip(mono, op)              las muestras de 8 bits de un efecto; op: begin, length, fade, word, count, mul
  knee()                      la curva con la que se doblan los picos de la música (nuestra; viaja en el parche)
  track(pcm, frames, fade)    los bytes de una pista de CD: la salida de la placa a 44.100 Hz por tres, con los picos
                              doblados y el final apagándose, en sectores enteros
"""
from __future__ import annotations

import math

import numpy as np

SRC_N, SRC_D = 312500, 13                   # la frecuencia de la placa: 60 MHz / 2496
ZEROS, PER_ZERO, SCALE_BITS = 14, 64, 14
CUT = 0.92                                  # paso bajo: parte de la banda que queda
_proto = None


def prototype() -> np.ndarray:
    """ZEROS * PER_ZERO + 2 enteros de 16 bits. Se calcula una vez con coma flotante; la página lo lee del parche."""
    global _proto
    if _proto is None:
        v = np.arange(ZEROS * PER_ZERO + 2) / PER_ZERO
        g = np.sinc(v) * np.where(v < ZEROS, 0.5 + 0.5 * np.cos(np.pi * v / ZEROS), 0.0)
        _proto = np.rint(g * (1 << SCALE_BITS)).astype(np.int64)
    return _proto


def step(word: int) -> tuple[int, int]:
    octave = (word >> 11) & 15
    octave -= 16 if octave > 7 else 0
    num, den = SRC_N * 1024, SRC_D * 44100 * (1024 + (word & 1023))
    if octave < 0:
        num <<= -octave
    else:
        den <<= octave
    g = math.gcd(num, den)
    return num // g, den // g


def cut_of(word: int) -> tuple[int, int]:
    """(el corte en 1/65536 de la frecuencia de la placa, muestras de la placa a cada lado)."""
    num, den = step(word)
    cut = min(65536 * CUT, 65536 * CUT * den / num)
    q = int(cut + 0.5)
    return q, -(-ZEROS * 65536 // q)


def resample(m: np.ndarray, word: int, count: int, cut: tuple[int, int] | None = None) -> np.ndarray:
    """La muestra k sale de la posición k * num / den de m (fuera de m, silencio)."""
    num, den = step(word)
    q, half = cut or cut_of(word)
    g = prototype()
    n = len(m)
    padded = np.concatenate([np.zeros(half, dtype=np.int64), m.astype(np.int64), np.zeros(half + 1, dtype=np.int64)])
    j = np.arange(1 - half, half + 1, dtype=np.int64)                  # la muestra de entrada, respecto a la base
    out = np.zeros(count, dtype=np.int64)
    chunk = max(1, (1 << 20) // len(j))
    for first in range(0, count, chunk):
        k = np.arange(first, min(first + chunk, count), dtype=np.int64)
        pos = k * num
        base = pos // den
        frac = (pos - base * den) * 4096 // den
        t = np.abs(frac[:, None] - j[None, :] * 4096) * q               # la distancia, en 1/2^28 de cruce
        at = np.minimum(t >> 22, ZEROS * PER_ZERO)
        f = (t >> 14) & 255
        c = (g[at] * (256 - f) + g[at + 1] * f) >> 8
        index = np.clip(base[:, None] + j[None, :] + half, 0, n + 2 * half)
        inside = base[:, None] + j[None, :] + half <= n + 2 * half
        acc = (padded[index] * c * inside).sum(axis=1)
        out[first:first + len(k)] = acc // c.sum(axis=1)
    return out


def faded(mono: np.ndarray, begin: int, length: int, fade: int) -> np.ndarray:
    m = mono[begin:begin + length].astype(np.int64)
    if len(m) < length:
        m = np.concatenate([m, np.zeros(length - len(m), dtype=np.int64)])
    if fade > 1:
        i = np.arange(fade, dtype=np.int64)
        m[length - fade:] = m[length - fade:] * (fade - 1 - i) // (fade - 1)
    return m


def clip(mono: np.ndarray, op: dict) -> bytes:
    y = resample(faded(mono, op["begin"], op["length"], op["fade"]), op["word"], op["count"])
    data = np.clip((y * op["mul"] + (1 << 15)) >> 16, -128, 127).astype(np.int8)
    if len(data) & 1:
        data = np.append(data, np.int8(0))
    return data.tobytes()


GAIN = 3
KNEE = 29490                                # nueve décimas del máximo: desde aquí los picos se doblan
ROOM = 32767 - KNEE
KNEE_STEP = 16
_knee = None


def knee() -> np.ndarray:
    """Lo que queda de lo que pasa de KNEE, de 16 en 16: ROOM * tanh(pasa / ROOM). Enteros de 16 bits."""
    global _knee
    if _knee is None:
        e = np.arange(0, GAIN * 32768 - KNEE + 2 * KNEE_STEP, KNEE_STEP)
        _knee = np.rint(ROOM * np.tanh(e / ROOM)).astype(np.int64)
    return _knee


def track(pcm: np.ndarray, frames: int, fade: int) -> tuple[bytes, int]:
    """pcm: (n, 2) a 44.100 Hz. Devuelve los bytes (sin el silencio de delante) y cuántas muestras se han doblado."""
    y = pcm[:frames].astype(np.int64) * GAIN
    assert len(y) == frames
    table = knee()
    size = np.abs(y)
    over = size > KNEE
    e = np.where(over, size - KNEE, 0)
    bent = KNEE + ((table[e >> 4] * (KNEE_STEP - (e & 15)) + table[(e >> 4) + 1] * (e & 15)) >> 4)
    y = np.where(over, np.where(y < 0, -bent, bent), y)
    if fade > 1:
        i = np.arange(fade, dtype=np.int64)[:, None]
        y[frames - fade:] = y[frames - fade:] * (fade - 1 - i) // (fade - 1)
    data = y.astype("<i2").tobytes()
    return data + bytes(-len(data) % 2352), int(over.sum())
