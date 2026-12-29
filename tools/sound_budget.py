#!/usr/bin/env python3
"""Cuánto sonido pide cada escena (fase 4): el censo de órdenes cruzado con el catálogo grabado de MAME.

uso: sound_budget.py [--clip 4] [--rate 11025] [--room 400000] [--out work/sonido/presupuesto.json]

Entrada: work/census/sonido/GRABACION.bin (tools/sound_census.py: qué órdenes manda el juego y en qué escena) y
work/sonido/catalogo.json (tools/sound_catalog.py: qué hace cada orden y cuánto dura).

Reparto que se mide, el que propone el kit: lo que sigue sonando es música (pista de CD); lo que acaba en --clip
segundos o menos es un efecto (muestra en la memoria del SCSP, 512 KB para todo); lo que acaba más tarde es una
sintonía (pista de CD o lectura del disco: no cabe como muestra). Por escena (nivel * 256 + zona): cuántos efectos
distintos pide, cuántos segundos suman y cuántos bytes serían a --rate muestras por segundo de 8 bits, en mono.

Y qué parte de lo que suena se cubriría si de cada escena solo cupieran --room bytes de efectos, quedándose con
los que más veces se piden en ella: con --rate y, para comparar, a 8.000 y a 5.512 muestras por segundo.

Es una cuenta para decidir, no un reparto hecho. Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCSP_RAM = 512 * 1024


def census_files(census: pathlib.Path) -> list[pathlib.Path]:
    """Los censos de las grabaciones que dice el resumen (lo demás que haya en la carpeta no cuenta)."""
    summary = census / "resumen.json"
    if not summary.exists():
        sys.exit("no hay censo de sonido: tools/sound_census.py")
    names = [g["captura"] for g in json.loads(summary.read_text(encoding="utf-8"))["por_grabacion"]]
    return [census / f"{name}.bin" for name in names]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--census", type=pathlib.Path, default=ROOT / "work" / "census" / "sonido")
    ap.add_argument("--catalog", type=pathlib.Path, default=ROOT / "work" / "sonido" / "catalogo.json")
    ap.add_argument("--clip", type=float, default=4.0, help="segundos: lo que acaba antes es un efecto")
    ap.add_argument("--rate", type=int, default=11025)
    ap.add_argument("--room", type=int, default=400000, help="bytes de la memoria del SCSP para efectos")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "sonido" / "presupuesto.json")
    a = ap.parse_args(argv)
    if not a.catalog.exists():
        sys.exit("falta el catálogo: tools/sound_catalog.py")
    catalog = {int(e["numero"], 16): e for e in json.loads(a.catalog.read_text(encoding="utf-8"))["ordenes"]}
    kind = {}
    for code, e in catalog.items():
        kind[code] = ("muda" if e["clase"] == "muda" else "musica" if e["clase"] == "sigue"
                      else "efecto" if e["dura_s"] <= a.clip else "sintonia")
    scenes: dict[int, collections.Counter] = {}
    for path in census_files(a.census):
        rec = np.fromfile(path, dtype=np.uint8).reshape(-1, 40)
        scene = rec[:, 4:8].copy().view(">u4").ravel()          # los números del censo van en big-endian
        odd = rec[:, 8:][:, 1::2]
        code = (odd[:, 0].astype(np.int64) << 8) | odd[:, 1]
        for s, c in zip(scene.tolist(), code.tolist()):
            scenes.setdefault(s, collections.Counter())[c] += 1
    rates = sorted({a.rate, 8000, 5512}, reverse=True)
    plays = 0
    covered = {rate: 0 for rate in rates}
    rows = []
    for s in sorted(scenes):
        used = scenes[s]
        fx = sorted((c for c in used if kind.get(c) == "efecto"), key=lambda c: (-used[c], c))
        seconds = sum(catalog[c]["dura_s"] for c in fx)
        plays += sum(used[c] for c in fx)
        fits = {}
        for rate in rates:
            room = a.room
            kept = 0
            for c in fx:                            # los más pedidos primero; el que no cabe se salta
                size = int(catalog[c]["dura_s"] * rate)
                if size <= room:
                    room -= size
                    kept += used[c]
            covered[rate] += kept
            fits[str(rate)] = round(100.0 * kept / max(sum(used[c] for c in fx), 1), 1)
        rows.append(dict(escena=f"{s:04x}", ordenes=sum(used.values()), numeros_distintos=len(used),
                         musicas=sorted(f"{c:04x}" for c in used if kind.get(c) == "musica"),
                         sintonias=sorted(f"{c:04x}" for c in used if kind.get(c) == "sintonia"),
                         efectos=len(fx), efectos_segundos=round(seconds, 1), efectos_bytes=int(seconds * a.rate),
                         veces_cubiertas_pct=fits,
                         de_sistema=sum(1 for c in used if c >> 8 == 0xff)))
    everything = [e for c, e in catalog.items() if kind[c] == "efecto"]
    total = dict(muestras_por_segundo=a.rate, limite_de_efecto_s=a.clip, memoria_del_scsp_bytes=SCSP_RAM,
                 musicas=sum(k == "musica" for k in kind.values()), sintonias=sum(k == "sintonia" for k in kind.values()),
                 sintonias_segundos=round(sum(catalog[c]["dura_s"] for c, k in kind.items() if k == "sintonia"), 1),
                 efectos=len(everything), efectos_segundos=round(sum(e["dura_s"] for e in everything), 1),
                 efectos_bytes=int(sum(e["dura_s"] for e in everything) * a.rate), mudas=sum(k == "muda" for k in kind.values()),
                 escenas=len(rows), escena_con_mas_efectos_bytes=max(r["efectos_bytes"] for r in rows),
                 escenas_que_pasan_de_la_memoria_del_scsp=sum(r["efectos_bytes"] > SCSP_RAM for r in rows),
                 musicas_por_escena_como_mucho=max(len(r["musicas"]) for r in rows),
                 sitio_para_efectos_bytes=a.room, veces_que_se_pide_un_efecto=plays,
                 veces_cubiertas_pct={str(rate): round(100.0 * covered[rate] / max(plays, 1), 2) for rate in rates},
                 escena_peor_cubierta_pct={str(rate): min(r["veces_cubiertas_pct"][str(rate)] for r in rows if r["efectos"])
                                           for rate in rates})
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(dict(resumen=total, escenas=rows), indent=1, ensure_ascii=False), encoding="utf-8")
    print("escena  órdenes  números  músicas  sintonías  efectos  segundos   bytes")
    for r in rows:
        print(f"{r['escena']}   {r['ordenes']:7}  {r['numeros_distintos']:7}  {len(r['musicas']):7}  {len(r['sintonias']):9}  "
              f"{r['efectos']:7}  {r['efectos_segundos']:8}  {r['efectos_bytes']:7}")
    print(json.dumps(total, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
