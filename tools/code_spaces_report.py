#!/usr/bin/env python3
"""Informe de los volcados de MAME de la versión base y de sus complementos (regiones, imagen ya fusionada).

uso: code_spaces_report.py DIR --base SET [--region SET ...] [--merged SET] [--write-merged ARCHIVO]

DIR/<set>/program.bin y DIR/<set>/opcodes.bin son la vista de datos y la vista descifrada del 68000, las dos desde la
dirección 0 y del mismo tamaño (las escribe cps2saturn/tools/mame/dump_code_spaces.lua).

Qué se puede saber sin ejecutar nada:
- En CPS-2 solo se cifra lo que se ejecuta. Dentro del rango cifrado, la vista descifrada vale para el código y la de
  datos para las tablas; fuera, las dos son iguales.
- Cada región lleva su clave. Si en una dirección las dos regiones tienen el mismo código, sus vistas descifradas
  coinciden y sus vistas de datos no. Si tienen la misma tabla, es al revés. Eso clasifica cada palabra sin desensamblar.
- Una imagen ya fusionada (--merged, un set sin cifrado) trae en cada palabra o el código descifrado o el dato:
  segunda clasificación, independiente de la primera. Solo se usa para contrastar.

--write-merged escribe la imagen fusionada de la base (código descifrado + tablas), que es lo que lee un traductor.
Sale solo de la base y de las regiones; es material del juego: fuera de git.

Lo que imprime son direcciones y recuentos: ningún byte del juego.
"""
from __future__ import annotations

import argparse
import hashlib
import pathlib
import sys

import numpy as np


def load(root: pathlib.Path, name: str) -> tuple[np.ndarray, np.ndarray]:
    d = root / name
    pr = np.frombuffer((d / "program.bin").read_bytes(), dtype=">u2")
    op = np.frombuffer((d / "opcodes.bin").read_bytes(), dtype=">u2")
    if pr.size != op.size:
        sys.exit(f"{name}: las dos vistas no miden lo mismo")
    return pr, op


def runs(mask: np.ndarray, gap: int = 0) -> list[tuple[int, int]]:
    """Tramos [primera, fin) en palabras donde mask es cierto; une tramos separados por hasta gap palabras."""
    idx = np.flatnonzero(mask)
    if idx.size == 0:
        return []
    cut = np.flatnonzero(np.diff(idx) > gap + 1)
    starts = np.concatenate(([idx[0]], idx[cut + 1]))
    ends = np.concatenate((idx[cut], [idx[-1]])) + 1
    return list(zip(starts.tolist(), ends.tolist()))


def kb(words: int) -> str:
    return f"{words * 2 / 1024:8.1f} KB"


def show_runs(title: str, mask: np.ndarray, gap: int, limit: int) -> None:
    rr = runs(mask, gap)
    total = int(mask.sum())
    print(f"  {title}: {total * 2} bytes en {len(rr)} tramos (uniendo huecos de hasta {gap * 2} bytes)")
    for a, b in sorted(rr, key=lambda r: r[0] - r[1])[:limit]:
        inside = int(mask[a:b].sum())
        print(f"      {a * 2:06x}-{b * 2:06x}  {(b - a) * 2:7d} bytes de tramo, {inside * 2:7d} distintos")
    if len(rr) > limit:
        print(f"      ... y {len(rr) - limit} tramos menores")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root", type=pathlib.Path)
    ap.add_argument("--base", required=True)
    ap.add_argument("--region", action="append", default=[])
    ap.add_argument("--merged")
    ap.add_argument("--write-merged", type=pathlib.Path)
    ap.add_argument("--write-codemask", type=pathlib.Path, help="con --write-merged: un byte por palabra, 1 = código")
    ap.add_argument("--limit", type=int, default=10)
    a = ap.parse_args(argv)

    pr, op = load(a.root, a.base)
    n = pr.size
    enc = pr != op
    idx = np.flatnonzero(enc)
    print(f"== {a.base}: {n * 2} bytes ({n * 2 / 1024:.0f} KB) por vista")
    if idx.size == 0:
        print("  las dos vistas son iguales: este set no está cifrado")
        lo, hi = 0, 0
    else:
        lo, hi = int(idx[0]), int(idx[-1]) + 1
        print(f"  las vistas difieren entre {lo * 2:06x} y {hi * 2:06x}: rango cifrado de {(hi - lo) * 2 / 1024:.0f} KB")
        print(f"  dentro del rango, palabras distintas: {kb(int(enc.sum()))}; iguales por casualidad: "
              f"{(hi - lo - int(enc.sum())) * 2} bytes")
        print(f"  fuera del rango (solo datos, sin cifrar): {kb(n - (hi - lo))}")
    span = np.zeros(n, dtype=bool)
    span[lo:hi] = True

    code_m = patch_m = mpr = None
    if a.merged:
        mpr, mop = load(a.root, a.merged)
        if mpr.size != n:
            sys.exit(f"{a.merged}: no mide lo mismo que la base")
        print(f"\n== {a.merged} (imagen ya fusionada) frente a {a.base}")
        print(f"  sus dos vistas difieren en {int((mpr != mop).sum()) * 2} bytes (0 = sin cifrado)")
        code_m = (mpr == op) & (mpr != pr)
        data_m = (mpr == pr) & (mpr != op)
        both_m = (mpr == pr) & (mpr == op)
        patch_m = (mpr != pr) & (mpr != op)
        print(f"  igual a la vista descifrada (código):        {kb(int(code_m.sum()))}")
        print(f"  igual a la vista de datos, en el rango:      {kb(int((data_m & span).sum()))}")
        print(f"  igual a las dos (fuera del rango o empate):  {kb(int(both_m.sum()))}")
        print(f"  distinta de las dos (retoques del set):      {kb(int(patch_m.sum()))}")
        cr = runs(code_m, 8)
        if cr:
            print(f"  el código va de {cr[0][0] * 2:06x} a {cr[-1][1] * 2:06x} en {len(cr)} tramos (huecos de hasta 16 bytes)")
        big = runs(code_m, 0x800)
        print("  zonas de código (uniendo huecos de hasta 4 KB): "
              + ", ".join(f"{x * 2:06x}-{y * 2:06x}" for x, y in big[:12]) + (" ..." if len(big) > 12 else ""))
        show_runs("retoques", patch_m, 8, a.limit)

    code = np.zeros(n, dtype=bool)
    data = np.zeros(n, dtype=bool)
    for name in a.region:
        rpr, rop = load(a.root, name)
        if rpr.size != n:
            sys.exit(f"{name}: no mide lo mismo que la base")
        print(f"\n== {name} frente a {a.base}")
        same_code = (rpr != pr) & (rop == op)
        same_data = (rpr == pr) & (rop != op)
        same_both = (rpr == pr) & (rop == op)
        differ = (rpr != pr) & (rop != op)
        code |= same_code
        data |= same_data
        print(f"  mismo código (descifradas iguales, cifradas no): {kb(int(same_code.sum()))}")
        print(f"  mismo dato dentro del rango cifrado:             {kb(int(same_data.sum()))}")
        print(f"  iguales en las dos vistas:                       {kb(int(same_both.sum()))}"
              f"  (dentro del rango: {int((same_both & span).sum()) * 2} bytes)")
        print(f"  distintas en las dos vistas:                     {int(differ.sum()) * 2} bytes"
              f"  (dentro del rango {int((differ & span).sum()) * 2}, fuera {int((differ & ~span).sum()) * 2})")
        if code_m is not None:
            print(f"     de ellas donde la base tiene código (según {a.merged}): {int((differ & code_m).sum()) * 2} bytes")
            agree = int((same_code & code_m).sum())
            print(f"  cruce de las dos clasificaciones de código: coinciden {kb(agree)}; solo por región "
                  f"{int((same_code & ~code_m).sum()) * 2} bytes; solo por {a.merged} {int((code_m & ~same_code).sum()) * 2} bytes")
        show_runs("tramos distintos", differ, 8, a.limit)

    if a.write_merged:
        if not a.region:
            sys.exit("--write-merged necesita al menos una --region")
        clash = code & data
        open_ = span & enc & ~code & ~data
        merged = np.where(code & ~data, op, pr)
        print(f"\n== imagen fusionada de {a.base}")
        print(f"  código (vista descifrada): {kb(int((code & ~data).sum()))}; el resto, vista de datos")
        print(f"  palabras con las dos clasificaciones a la vez: {int(clash.sum())}")
        print(f"  palabras del rango sin clasificar (se dejan como dato): {int(open_.sum())}"
              + (" en " + ", ".join(f"{i * 2:06x}" for i in np.flatnonzero(open_)[:12].tolist()) if open_.any() else ""))
        if mpr is not None:
            bad = (merged != mpr) & ~patch_m
            print(f"  frente a {a.merged}, fuera de sus retoques: {int(bad.sum()) * 2} bytes distintos"
                  + (" en " + ", ".join(f"{i * 2:06x}" for i in np.flatnonzero(bad)[:12].tolist()) if bad.any() else ""))
        blob = merged.astype(">u2").tobytes()
        a.write_merged.write_bytes(blob)
        print(f"  escrita: {a.write_merged} ({len(blob)} bytes, sha256 {hashlib.sha256(blob).hexdigest()[:16]})")
        if a.write_codemask:
            # Un byte por palabra del programa: 1 donde la imagen fusionada lleva código descifrado.
            a.write_codemask.write_bytes((code & ~data).astype(np.uint8).tobytes())
            print(f"  máscara de código: {a.write_codemask} ({n} bytes, uno por palabra)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
