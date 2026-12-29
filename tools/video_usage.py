#!/usr/bin/env python3
"""Qué usa el juego del vídeo de la placa, imagen a imagen (fase 4): para decidir cómo se reparte en Saturn.

uso: video_usage.py [--captures f3-attract,...] [--out work/census/video/uso.json]

Lee work/census/video/<grabación>.txt, que escribe el comprobador del PC con --video-log (tools/picture_check.py
--census): una línea por interrupción con el estado con el que se dibuja esa imagen:
  interrupción, control de capas (CPS-B +26), control de vídeo (CPS-A +22), registro de prioridades (400004),
  desplazamiento X e Y de los objetos (400008, 40000A), objetos de la lista, casillas, casillas visibles en 384 y en
  las 352 columnas centrales, máscara de prioridades de las casillas visibles, y mínimo y máximo del desplazamiento
  por líneas del fondo 2 en las 224 líneas visibles.

Mira sobre todo si las prioridades caben en las del VDP2. En CPS-2 un píxel de objeto de prioridad i se ve si i es
mayor que la prioridad del fondo más alto que tenga un píxel opaco ahí. En el VDP2 cada píxel de sprite lleva un
número de prioridad que se compara con el de cada fondo: sirve si, para cada prioridad de objeto presente, "se ve
delante de este fondo" no vuelve a ser cierto en un fondo más alto después de ser falso en uno más bajo.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
NAMES = {1: "fondo 1", 2: "fondo 2", 3: "fondo 3"}


def layers(control: int, video: int, pri: int):
    """Fondos de abajo arriba: (número, prioridad, encendido), sin el hueco de los objetos."""
    order = [(control >> (6 + 2 * i)) & 3 for i in range(4)]
    on = {1: bool(control & 2), 2: bool(control & 4) and bool(video & 4), 3: bool(control & 8) and bool(video & 8)}
    return [(l, (pri >> (4 * l)) & 15, on[l]) for l in order if l]


def inversions(lay, mask: int):
    """Prioridades de objeto presentes que no caben en un solo número del VDP2."""
    live = [(l, p) for l, p, on in lay if on]
    bad = []
    for i in range(1, 8):
        if not mask & (1 << i):
            continue
        hidden_below = False
        for _, p in live:
            if i <= p:
                hidden_below = True
            elif hidden_below:
                bad.append(i)
                break
    return bad


def pct(sorted_values, q):
    return sorted_values[min(len(sorted_values) - 1, int(q * len(sorted_values)))] if sorted_values else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--captures")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "census" / "video" / "uso.json")
    a = ap.parse_args(argv)
    folder = ROOT / "work" / "census" / "video"
    files = [folder / f"{c}.txt" for c in a.captures.split(",")] if a.captures else sorted(folder.glob("f3-*.txt"))
    if not files:
        sys.exit("no hay registros de vídeo: tools/picture_check.py --map NOMBRE --census")
    combos = collections.Counter()
    combo_first = {}
    combo_masks = collections.defaultdict(int)
    offsets = collections.Counter()
    masks = collections.Counter()
    per = {}
    bad_frames = collections.Counter()
    bad_examples = []
    total = 0
    line_scroll = dict(imagenes_con_lineas_distintas=0, imagenes_con_desplazamiento_uniforme_no_cero=0, minimo=0, maximo=0, mayor_diferencia=0)
    for path in files:
        name = path.stem
        objs, tiles, vis, vis352 = [], [], [], []
        scroll_frames = 0
        for line in path.read_text().splitlines():
            f = line.split()
            if len(f) != 13:
                continue
            k = int(f[0])
            control, video, pri, xo, yo = (int(x, 16) for x in f[1:6])
            n_obj, n_tiles, n_vis, n_352 = (int(x) for x in f[6:10])
            mask = int(f[10], 16)
            lo, hi = int(f[11]), int(f[12])
            total += 1
            key = (control, video & 0xf, pri)
            combos[key] += 1
            combo_first.setdefault(key, (name, k))
            combo_masks[key] |= mask
            offsets[(xo, yo)] += 1
            masks[mask] += 1
            objs.append(n_obj); tiles.append(n_tiles); vis.append(n_vis); vis352.append(n_352)
            if lo != hi:
                scroll_frames += 1
                line_scroll["imagenes_con_lineas_distintas"] += 1
                line_scroll["mayor_diferencia"] = max(line_scroll["mayor_diferencia"], hi - lo)
            elif lo:
                line_scroll["imagenes_con_desplazamiento_uniforme_no_cero"] += 1
            line_scroll["minimo"] = min(line_scroll["minimo"], lo)
            line_scroll["maximo"] = max(line_scroll["maximo"], hi)
            bad = inversions(layers(control, video, pri), mask)
            if bad:
                bad_frames[name] += 1
                if len(bad_examples) < 20:
                    bad_examples.append(dict(grabacion=name, interrupcion=k, control=f"{control:04x}", prioridades=f"{pri:04x}",
                                             objetos_que_no_caben=bad))
        for v in (objs, tiles, vis, vis352):
            v.sort()
        per[name] = dict(imagenes=len(objs),
                         objetos=dict(mediana=pct(objs, .5), p95=pct(objs, .95), p99=pct(objs, .99), maximo=objs[-1] if objs else 0),
                         casillas=dict(mediana=pct(tiles, .5), p95=pct(tiles, .95), p99=pct(tiles, .99), maximo=tiles[-1] if tiles else 0),
                         visibles_384=dict(mediana=pct(vis, .5), p95=pct(vis, .95), p99=pct(vis, .99), maximo=vis[-1] if vis else 0),
                         visibles_352=dict(mediana=pct(vis352, .5), p95=pct(vis352, .95), p99=pct(vis352, .99), maximo=vis352[-1] if vis352 else 0),
                         imagenes_con_lineas_distintas=scroll_frames)
    rows = []
    for key, count in combos.most_common():
        control, video, pri = key
        lay = layers(control, video, pri)
        live = [p for _, p, on in lay if on]
        rows.append(dict(control=f"{control:04x}", video=f"{video:x}", prioridades=f"{pri:04x}", imagenes=count,
                         primera=dict(grabacion=combo_first[key][0], interrupcion=combo_first[key][1]),
                         fondos_de_abajo_arriba=[dict(fondo=l, prioridad=p, encendido=on) for l, p, on in lay],
                         prioridades_en_orden=live == sorted(live),
                         prioridades_de_objeto_vistas=[i for i in range(8) if combo_masks[key] & (1 << i)]))
    report = dict(imagenes=total, grabaciones=per, combinaciones=rows,
                  imagenes_que_no_caben_en_el_vdp2=dict(bad_frames), ejemplos=bad_examples,
                  desplazamiento_de_objetos=[dict(x=f"{x:04x}", y=f"{y:04x}", imagenes=n) for (x, y), n in offsets.most_common(12)],
                  mascaras_de_prioridad=[dict(mascara=f"{m:02x}", imagenes=n) for m, n in masks.most_common()],
                  desplazamiento_por_lineas=line_scroll)
    a.out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{total} imágenes en {len(files)} grabaciones; {len(rows)} combinaciones de capas y prioridades")
    for r in rows:
        lay = " < ".join(f"{NAMES[x['fondo']]}{'' if x['encendido'] else ' (apagado)'}={x['prioridad']}" for x in r["fondos_de_abajo_arriba"])
        print(f"  {r['control']} {r['prioridades']} x{r['imagenes']:<7} {lay}  objetos {r['prioridades_de_objeto_vistas']}"
              f"{'' if r['prioridades_en_orden'] else '  PRIORIDADES NO EN ORDEN'}")
    print("imágenes que no caben en las prioridades del VDP2:", dict(bad_frames) or 0)
    print("desplazamiento de objetos:", [(o["x"], o["y"], o["imagenes"]) for o in report["desplazamiento_de_objetos"]])
    print("desplazamiento por líneas:", line_scroll)
    for name, p in per.items():
        print(f"  {name:12} objetos máx {p['objetos']['maximo']:4}  casillas visibles (352) mediana {p['visibles_352']['mediana']:4} "
              f"p99 {p['visibles_352']['p99']:4} máx {p['visibles_352']['maximo']:4}  líneas distintas en {p['imagenes_con_lineas_distintas']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
