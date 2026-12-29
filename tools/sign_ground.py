#!/usr/bin/env python3
"""Sobre qué fondo sale cada letrero de carga (fase 6): NOW LOADING y PLEASE WAIT tienen que ir siempre solos y sobre negro.

uso: sign_ground.py CARPETA [CARPETA ...] [--json ARCHIVO]

Cada CARPETA es una pasada de tools/saturn_run.py --second --sign-shots: lleva una captura a las 3 y otra a las 40
imágenes de salir cada letrero (s_IMAGEN_0_N.ppm, NOW LOADING; s_IMAGEN_1_N.ppm, PLEASE WAIT). De cada letrero mira la
última en la que sigue puesto (una carga corta ya lo ha quitado a las 40), y dice qué hay fuera de su sitio:
  negro    nada encendido
  liso     un solo color que no es negro: el letrero deja ver un color de fondo que no es el suyo
  imagen   algo del juego detrás
La regla: los dos, siempre negro (hasta los discos v15, PLEASE WAIT podía ir sobre la escena quieta de una carga a media
escena). Y el letrero tiene que estar en su sitio. Código 0 si se cumple en todas.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import numpy as np
from PIL import Image

W, H = 352, 224
BOX = {0: (130, 102, 222, 122), 1: (246, 190, 338, 210)}        # dónde va cada letrero: como en tools/load_sheet.py
NAME = {0: "NOW LOADING", 1: "PLEASE WAIT"}
ALLOWED = {0: ("negro",), 1: ("negro",)}
COUNT_MOST = 4096


def ground(path: pathlib.Path, kind: int) -> dict:
    a = np.asarray(Image.open(path).convert("RGB")).astype(int)
    if a.shape[:2] != (H, W):
        return dict(fondo="otro tamaño", letrero=False, media=0.0, encendidos=0.0)
    x0, y0, x1, y1 = BOX[kind]
    inside = np.zeros((H, W), bool)
    inside[y0:y1, x0:x1] = True
    level = a.sum(axis=2)
    out = a[~inside]
    lit = float((level[~inside] > 24).mean())
    if lit < 0.002:
        what = "negro"
    elif (out.max(axis=0) - out.min(axis=0)).max() == 0:
        what = "liso"
    else:
        what = "imagen"
    # El letrero: dentro de su sitio tiene que haber puntos que no sean los del fondo.
    here = a[inside]
    base = out.reshape(-1, 3)[0] if what != "imagen" else None
    seen = bool((np.abs(here - base).sum(axis=1) > 24).mean() > 0.05) if base is not None else bool((level[inside] > 300).mean() > 0.05)
    return dict(fondo=what, letrero=seen, media=round(float(out.mean()), 2), encendidos=round(100 * lit, 1))


def folder(run: pathlib.Path, early: list) -> list:
    last = {}
    for f in sorted(run.glob("s_*.ppm")):
        try:
            _, frame, kind, value = f.stem.split("_")
            kind, value, frame = int(kind), int(value), int(frame)
        except ValueError:
            continue
        # El contador es el número de orden del letrero: 1, 2, 3... Uno enorme es la memoria de antes de que el programa
        # la ponga a cero (el emulador mira esa palabra desde que se enciende): no es un letrero.
        if kind in NAME and value > COUNT_MOST:
            early.append(f.name)
        elif kind in NAME:
            last.setdefault((kind, value), []).append((frame, f))
    rows = []
    for (kind, value), shots in sorted(last.items(), key=lambda x: x[1][0][0]):
        # De más tarde a más pronto: la última en la que el letrero sigue puesto. Una carga corta (menos de 40 imágenes)
        # ya lo ha quitado en la segunda captura, y lo que se ve entonces es el juego: esa no dice nada del letrero.
        seen = [(frame, ground(f, kind)) for frame, f in sorted(shots, reverse=True)]
        frame, g = next(((fr, x) for fr, x in seen if x["letrero"]), seen[0])
        g.update(letrero_que=NAME[kind], numero=value, imagen=frame, bien=g["fondo"] in ALLOWED[kind] and g["letrero"],
                 corto=not seen[0][1]["letrero"] and g["letrero"])
        rows.append(g)
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+", type=pathlib.Path)
    ap.add_argument("--json", type=pathlib.Path)
    a = ap.parse_args(argv)
    result, bad = {}, 0
    for run in a.runs:
        early = []
        rows = folder(run, early)
        result[str(run)] = rows
        if early:
            print(f"  {run.name}: {len(early)} capturas de antes de arrancar el programa, que no cuentan ({', '.join(early[:4])})")
        count = {}
        for r in rows:
            count[(r["letrero_que"], r["fondo"])] = count.get((r["letrero_que"], r["fondo"]), 0) + 1
            if not r["bien"]:
                bad += 1
                print(f"  MAL  {run.name}: {r['letrero_que']} n.º {r['numero']} (imagen {r['imagen']}): fondo {r['fondo']}"
                      f"{'' if r['letrero'] else ', y el letrero no se ve'} (media {r['media']}, encendidos {r['encendidos']} %)")
        short = sum(r["corto"] for r in rows)
        if short:
            print(f"  {run.name}: {short} letreros cortos, quitados antes de las 40 imágenes (se miran a las 3)")
        parts = ", ".join(f"{n} sobre {g}: {c}" for (n, g), c in sorted(count.items()))
        print(f"{run.name}: {len(rows)} letreros. {parts if parts else 'ninguno'}")
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(dict(pasadas=result, mal=bad), ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print("PASA" if not bad else f"NO PASA: {bad} letreros")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
