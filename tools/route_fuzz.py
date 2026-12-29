#!/usr/bin/env python3
"""Escribe una ruta de entradas al azar, repetible por semilla, para recorrer el juego sin jugarlo a mano.

uso: route_fuzz.py --config C --out RUTA --frames N [--seed S] [--players 1..4] [--join IMAGEN] [--recoin N]

Cada jugador mete moneda y pulsa Start al entrar, y lo repite cada --recoin imágenes para continuar si ha caído.
El movimiento tira hacia la derecha (el juego avanza hacia allí) y el botón de golpe se machaca casi siempre.
Los nombres de los campos salen de inputs.route_bits. Imprime cuántas líneas ha escrito.
"""
from __future__ import annotations

import argparse
import pathlib
import random
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cps2saturn" / "tools"))
import cfg  # noqa: E402

DIRS = [(("Right",), 40), (("Left",), 10), (("Up",), 8), (("Down",), 8), (("Right", "Up"), 9), (("Right", "Down"), 9),
        (("Left", "Up"), 3), (("Left", "Down"), 3), ((), 10)]
MODES = [("mash1", 60), ("mash12", 6), ("jump", 12), ("hold1", 5), ("rest", 9), ("dash", 8)]


def pick(rng, table):
    return rng.choices([t[0] for t in table], [t[1] for t in table])[0]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--frames", required=True, type=int)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--players", type=int, default=1)
    ap.add_argument("--join", type=int, default=700)
    ap.add_argument("--recoin", type=int, default=900)
    a = ap.parse_args(argv)
    names = {name: i for i, (_, name) in enumerate(cfg.get(cfg.load(a.config), "inputs.route_bits"))}
    rng = random.Random(a.seed)
    words = [0] * (a.frames + 2)

    def hold(name, start, length):
        for f in range(start, min(start + length, a.frames + 1)):
            words[f] |= 1 << names[name]

    for p in range(1, a.players + 1):
        start_name = f"{p} Player{'s' if p > 1 else ''} Start"
        first = a.join + 45 * (p - 1)
        f = first
        while f < a.frames:
            hold(f"Coin {p}", f, 6)
            hold(start_name, f + 40, 6)
            f += a.recoin if f > first else 1500
        f = first + 60
        while f < a.frames:                      # movimiento
            n = rng.randint(10, 50)
            for d in pick(rng, DIRS):
                hold(f"P{p} {d}", f, n)
            f += n
        f = first + 60
        while f < a.frames:                      # botones
            n = rng.randint(20, 120)
            mode = pick(rng, MODES)
            for k in range(f, min(f + n, a.frames + 1)):
                t = k - f
                if mode == "mash1" and t % 6 < 3:
                    words[k] |= 1 << names[f"P{p} Button 1"]
                elif mode == "mash12" and t % 8 < 4:
                    words[k] |= 1 << names[f"P{p} Button 1"] | 1 << names[f"P{p} Button 2"]
                elif mode == "jump":
                    if t % 40 < 4:
                        words[k] |= 1 << names[f"P{p} Button 2"]
                    elif 10 <= t % 40 < 14:
                        words[k] |= 1 << names[f"P{p} Button 1"]
                elif mode == "hold1":
                    words[k] |= 1 << names[f"P{p} Button 1"]
                elif mode == "dash" and t % 12 in (0, 1, 2, 6, 7, 8) and not words[k] & (1 << names[f"P{p} Left"]):
                    words[k] |= 1 << names[f"P{p} Right"]
            f += n
    lines, last = [], 0
    for f in range(1, a.frames + 1):
        if words[f] != last:
            lines.append(f"{f} {words[f]}")
            last = words[f]
    a.out.write_text("\n".join(lines) + f"\nlast {a.frames}\n", encoding="ascii")
    print(len(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
