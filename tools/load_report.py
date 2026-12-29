#!/usr/bin/env python3
"""Carga del 68000 por imagen en las grabaciones con censo: instrucciones ejecutadas fuera del bucle de espera.

uso: load_report.py --config C [--window 300] [--stage-addr ff5934] [--no-stages] [--json SALIDA] RUN [RUN ...]

RUN es la carpeta de una grabación hecha con region_run.py --exec-census --exec-idle LO-HI. Lee exec/frames.txt
("imagen lecturas lecturas_de_espera instrucciones_nuevas instrucciones instrucciones_de_espera"); el trabajo de una
imagen es instrucciones - instrucciones_de_espera (recuento exacto de MAME, no un modelo).
Da por partida: mediana, percentiles 90, 95 y 99, máximo, el tramo de --window imágenes seguidas más cargado, las
imágenes en las que el 68000 no llega al bucle de espera (la recreativa también se retrasa ahí) y, con el golden,
lo mismo por nivel (imagen = interrupción + 60).
"umbral" = instrucciones por imagen que caben a 60 pasos por segundo con un coste dado en ciclos de SH-2 por
instrucción de 68000 (28.636.360 ciclos por segundo): sirve para decir qué parte de las imágenes se pasaría.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cps2saturn" / "tools"))
import cfg  # noqa: E402
import golden_reader  # noqa: E402

CYCLES_PER_SECOND = 28_636_360
COSTS = (81, 62, 50, 40)


def speed(work: np.ndarray) -> dict:
    """Velocidad media respecto a la recreativa si cada instrucción de 68000 costara `coste` ciclos (MODELLED): cada
    imagen dura lo que tarda su paso, con un mínimo de 1/60 de segundo."""
    out = {}
    budget = CYCLES_PER_SECOND / 60
    for cost in COSTS:
        t = np.maximum(1.0, work * cost / budget)             # en imágenes de 1/60 s
        out[str(cost)] = dict(velocidad_media_pct=round(100 * work.size / float(t.sum()), 1),
                              imagenes_tarde_pct=round(100 * float((t > 1.0).mean()), 1),
                              pasos_por_segundo_p95=round(60 / float(np.percentile(t, 95)), 1),
                              pasos_por_segundo_p99=round(60 / float(np.percentile(t, 99)), 1))
    return out


def stats(work: np.ndarray, window: int) -> dict:
    if work.size == 0:
        return {}
    out = dict(imagenes=int(work.size), media=int(work.mean()))
    for name, q in (("p50", 50), ("p90", 90), ("p95", 95), ("p99", 99)):
        out[name] = int(np.percentile(work, q))
    out["max"] = int(work.max())
    if work.size >= window:
        sums = np.convolve(work, np.ones(window, dtype=np.int64), "valid")
        k = int(sums.argmax())
        out["tramo_mas_cargado"] = dict(media=int(sums[k] / window), desde=k)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--window", type=int, default=300)
    ap.add_argument("--stage-addr", default="ff5934")
    ap.add_argument("--no-stages", action="store_true")
    ap.add_argument("--json", type=pathlib.Path)
    ap.add_argument("runs", nargs="+", type=pathlib.Path)
    a = ap.parse_args(argv)
    c = cfg.load(a.config)
    base, ws, os_ = golden_reader.sizes(c)
    s_off = int(a.stage_addr, 16) - base
    report = {}
    pooled = []
    for run in a.runs:
        rows = [tuple(map(int, line.split())) for line in (run / "exec" / "frames.txt").read_text().splitlines()
                if line.count(" ") == 5]
        if not rows:
            print(f"{run.name}: frames.txt sin recuento exacto", file=sys.stderr)
            continue
        frame = np.array([r[0] for r in rows])
        work = np.array([r[4] - r[5] for r in rows], dtype=np.int64)
        no_idle = np.array([r[5] == 0 for r in rows])
        r = stats(work, a.window)
        r["tramo_mas_cargado"]["desde"] = int(frame[r["tramo_mas_cargado"]["desde"]])
        r["sin_llegar_a_la_espera_pct"] = round(100 * float(no_idle[1000:].mean()), 3)
        r["por_encima_del_umbral_pct"] = {str(cost): round(100 * float((work > CYCLES_PER_SECOND / 60 / cost).mean()), 1)
                                          for cost in COSTS}
        r["velocidad"] = speed(work[1000:])
        if not a.no_stages:
            stage_at = np.array([image[s_off] for _, _, image in golden_reader.records(run / "golden.bin", ws, os_, True)])
            irq = frame - 60
            ok = (irq >= 1000) & (irq < stage_at.size)
            st = stage_at[irq[ok]]
            r["niveles"] = {f"nivel {int(s) + 1}": stats(work[ok][st == s], a.window) for s in sorted(set(st.tolist()))}
        report[run.name] = r
        pooled.append(work[1000:])
    if pooled:
        allw = np.concatenate(pooled)
        report["todas"] = dict(imagenes=int(allw.size), p50=int(np.percentile(allw, 50)), p90=int(np.percentile(allw, 90)),
                               p95=int(np.percentile(allw, 95)), p99=int(np.percentile(allw, 99)), max=int(allw.max()),
                               por_encima_del_umbral_pct={str(cost): round(100 * float((allw > CYCLES_PER_SECOND / 60 / cost).mean()), 1)
                                                          for cost in COSTS},
                               velocidad=speed(allw))
    print("| Partida | Imágenes | Mediana | P90 | P95 | P99 | Máximo | Tramo más cargado (media de %d, desde) | Sin llegar a la espera |" % a.window)
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for name, r in report.items():
        if name == "todas":
            continue
        t = r["tramo_mas_cargado"]
        print(f"| {name} | {r['imagenes']} | {r['p50']} | {r['p90']} | {r['p95']} | {r['p99']} | {r['max']} | "
              f"{t['media']} ({t['desde']}) | {r['sin_llegar_a_la_espera_pct']} % |")
    for name, r in report.items():
        if "niveles" in r:
            print(f"\n{name}, por nivel (mediana / P95 / tramo más cargado):")
            print("  " + "; ".join(f"{k}: {v['p50']} / {v['p95']} / {v.get('tramo_mas_cargado', {}).get('media', '-')}"
                                  for k, v in r["niveles"].items() if v))
    print("\n| Partida | Coste (ciclos por instrucción) | Velocidad media | Imágenes que llegan tarde | Pasos/s en el P95 | Pasos/s en el P99 |")
    print("| --- | ---: | ---: | ---: | ---: | ---: |")
    for name, r in report.items():
        for cost, v in r.get("velocidad", {}).items():
            print(f"| {name} | {cost} | {v['velocidad_media_pct']} % | {v['imagenes_tarde_pct']} % | {v['pasos_por_segundo_p95']} | "
                  f"{v['pasos_por_segundo_p99']} |")
    if "todas" in report:
        print("\ntodas juntas:", json.dumps({k: v for k, v in report["todas"].items() if k != "velocidad"}, ensure_ascii=False))
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
