#!/usr/bin/env python3
"""Cuántas casillas de sprites distintas hacen falta a la vez: por zona de juego y por ventanas de tiempo.

uso: tile_windows.py --config C [--stage-addr ff5934] [--flag-addr ff5953] [--min-event 120] [--min-zone 600]
                     [--step 2] [--json SALIDA] GOLDEN [GOLDEN ...]

Lee la tabla de objetos de cada interrupción grabada (una de cada --step) y apunta las casillas de 16x16 visibles.
  zonas     tramos entre dos pausas largas del juego o cambios del byte de nivel. Pausa larga = el byte --flag-addr
            activo durante --min-event imágenes o más (cambio de escenario, escena hablada, fin de nivel). Las pausas
            cortas (el destello de 91 imágenes de un potenciador) no cortan. La pausa cuenta con la zona que sigue; las
            zonas de menos de --min-zone imágenes se unen a la siguiente.
            Comprobado con capturas en una partida: 5 de 7 pausas largas coinciden con un cambio de escenario; es una
            aproximación a las zonas reales, no la variable de zona del juego (sin localizar).
  ventanas  casillas distintas en ventanas deslizantes de 1000, 3000 y 5000 imágenes, y casillas nuevas en cada tramo
            de 1000 imágenes respecto al anterior (ritmo de carga si se trajeran del disco sobre la marcha).
Una casilla de sprite son 128 bytes (16x16 a 4 bits por punto).
"""
from __future__ import annotations

import argparse
import json
import pathlib
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cps2saturn" / "tools"))
import cfg  # noqa: E402
import cps_objects  # noqa: E402
import golden_reader  # noqa: E402


def kb(n: int) -> int:
    return round(n * 128 / 1024)


def boundaries(path, ws, os_, stage_off, flag_off, min_event):
    """Interrupciones en las que empieza una zona, y el nivel de cada interrupción."""
    stage_at, cuts = [], [0]
    run_start = None
    prev_stage = None
    for n, _, image in golden_reader.records(path, ws, os_, True):
        stage, flag = image[stage_off], image[flag_off]
        stage_at.append(stage)
        if prev_stage is not None and stage != prev_stage:
            cuts.append(n)
        prev_stage = stage
        if flag and run_start is None:
            run_start = n
        elif not flag and run_start is not None:
            if n - run_start >= min_event:
                cuts.append(run_start)
            run_start = None
    return sorted(set(cuts)), stage_at


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--stage-addr", default="ff5934")
    ap.add_argument("--flag-addr", default="ff5953")
    ap.add_argument("--min-event", type=int, default=120)
    ap.add_argument("--min-zone", type=int, default=600)
    ap.add_argument("--step", type=int, default=2)
    ap.add_argument("--json", type=pathlib.Path)
    ap.add_argument("goldens", nargs="+", type=pathlib.Path)
    a = ap.parse_args(argv)
    c = cfg.load(a.config)
    base, ws, os_ = golden_reader.sizes(c)
    g = cps_objects.geometry(c)
    stage_off, flag_off = int(a.stage_addr, 16) - base, int(a.flag_addr, 16) - base
    report, all_zones = {}, []
    for path in a.goldens:
        cuts, stage_at = boundaries(path, ws, os_, stage_off, flag_off, a.min_event)
        total = len(stage_at)
        spans = [[s, e] for s, e in zip(cuts, cuts[1:] + [total])]
        merged = []
        for s, e in spans:                            # une las zonas cortas con la siguiente
            if merged and merged[-1][1] - merged[-1][0] < a.min_zone:
                merged[-1][1] = e
            else:
                merged.append([s, e])
        zone_of = [0] * total
        for k, (s, e) in enumerate(merged):
            for n in range(s, e):
                zone_of[n] = k
        zsets = [set() for _ in merged]
        segs: dict[int, set] = {}
        for n, _, image in golden_reader.records(path, ws, os_, True):
            if n % a.step or n >= total:
                continue
            seen = {t.code for t, on in cps_objects.tiles(image[ws:], g) if on}
            zsets[zone_of[n]] |= seen
            segs.setdefault(n // 1000, set()).update(seen)
        name = path.parent.name
        keys = sorted(segs)
        zones = [dict(partida=name, nivel=stage_at[min(e - 1, s + (e - s) // 2)] + 1, inicio=s + 60, fin=e + 60, casillas=len(t),
                      kb=kb(len(t))) for (s, e), t in zip(merged, zsets)]
        sizes = sorted(z["casillas"] for z in zones)
        out = dict(zonas=len(zones),
                   casillas_por_zona=dict(mediana=sizes[len(sizes) // 2], max=sizes[-1], kb_mediana=kb(sizes[len(sizes) // 2]),
                                          kb_max=kb(sizes[-1])),
                   zonas_mayores=[{k: z[k] for k in ("nivel", "inicio", "fin", "casillas", "kb")}
                                  for z in sorted(zones, key=lambda z: -z["casillas"])[:3]])
        for w in (1, 3, 5):
            counts = [len(set().union(*(segs[k] for k in keys[i:i + w]))) for i in range(0, max(1, len(keys) - w + 1))]
            out[f"ventana_{w}000"] = dict(mediana=int(statistics.median(counts)), max=max(counts), kb_max=kb(max(counts)))
        prev_seg, fresh, acc = set(), [], set()
        for k in keys:
            fresh.append(len(segs[k] - prev_seg))
            prev_seg = segs[k]
            acc |= segs[k]
        out["nuevas_por_tramo_de_1000"] = dict(mediana=int(statistics.median(fresh)), max=max(fresh), kb_max=kb(max(fresh)))
        out["distintas_en_toda_la_partida"] = len(acc)
        report[name] = out
        all_zones += zones
        print(name, json.dumps(out, ensure_ascii=False))
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(dict(partidas=report, zonas=all_zones), indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
