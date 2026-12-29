#!/usr/bin/env python3
"""Cuánto trabajo hace el juego por interrupción y qué velocidad daría en Saturn a un coste dado (fase 4).

uso: free_load.py --build NOMBRE [--captures f3-attract,...] [--costs 30,40,50,60,80] [--jobs N]

Por cada grabación de la fase 3 pasa la ejecución libre del PC (tools/free_run.py --from-capture) hasta el final de
la grabación y lee del registro cuántas instrucciones del 68000 se han ejecutado al llegar cada interrupción.
De ahí:
  - instrucciones por interrupción: mediana, percentiles y máximo, y la media del segundo más cargado
  - para cada coste (ciclos de SH-2 por instrucción del 68000), con el procesador principal entero para la lógica y
    una interrupción por barrido como mucho: qué parte de las interrupciones no cabe en una imagen de consola y a
    qué velocidad iría el juego (interrupciones por segundo; la recreativa da 59,6)
El coste real lo mide tools/saturn_run.py en el emulador con tiempos de consola. Esto solo dice qué coste hace
falta: es aritmética sobre el recuento del PC, no una medida de Saturn.
Escribe work/free/NOMBRE/carga.json.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import subprocess
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
HEAD_WORDS = 17
CYCLES_PER_FRAME = 28636360 / 59.94


def instructions(capture: str, build: str) -> tuple[np.ndarray, dict]:
    info = json.loads((ROOT / "work" / "mame" / capture / "run.json").read_text(encoding="utf-8"))
    stop = int(info.get("interrupciones") or info.get("irqs") or 0)
    if not stop:
        # lo que dure el guion: la última interrupción con entradas
        script = ROOT / "work" / "free" / "guiones" / f"{capture}.bin"
        raw = script.read_bytes() if script.exists() else b""
        stop = int.from_bytes(raw[-24:-20], "big") if len(raw) >= 24 else 3000
    out = ROOT / "work" / "free" / build / f"{capture}-carga"
    log = out / "registro.bin"
    exe = ROOT / "work" / "host" / build / "bc_free.exe"
    if not log.exists() or log.stat().st_mtime < exe.stat().st_mtime:
        subprocess.run([PY, "-B", "tools/free_run.py", "--build", build, "--stop", str(stop), "--from-capture", capture,
                        "--tag", f"{capture}-carga", "--show", "0"], cwd=ROOT, capture_output=True, text=True)
    blob = log.read_bytes()
    n = int.from_bytes(blob[4:8], "big")
    if len(blob) < 4 * HEAD_WORDS + 10 * n:
        sys.exit(f"{log}: el registro no lleva el recuento de instrucciones (reconstruye con tools/build_host.py)")
    count = np.unwrap(np.frombuffer(blob, ">u4", n, 4 * HEAD_WORDS + 6 * n).astype(np.float64), period=2.0 ** 32).astype(np.int64)
    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    return count, result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True)
    ap.add_argument("--captures")
    ap.add_argument("--costs", default="30,40,50,60,80")
    ap.add_argument("--jobs", type=int, default=5)
    a = ap.parse_args(argv)
    captures = a.captures.split(",") if a.captures else sorted(p.name for p in (ROOT / "work" / "mame").glob("f3-*") if p.is_dir())
    costs = [float(x) for x in a.costs.split(",")]
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        runs = list(pool.map(lambda c: instructions(c, a.build), captures))
    rows, everything = [], []
    for capture, (count, result) in zip(captures, runs):
        per = np.diff(count)                       # instrucciones entre una interrupción y la siguiente
        if per.size < 120:
            continue
        everything.append(per)
        second = np.convolve(per, np.ones(60), "valid") / 60.0
        row = dict(grabacion=capture, veredicto=result.get("veredicto"), interrupciones=int(per.size + 1),
                   instrucciones=int(count[-1]), por_interrupcion=dict(
                       media=round(float(per.mean())), mediana=int(np.median(per)), p90=int(np.percentile(per, 90)),
                       p99=int(np.percentile(per, 99)), p999=int(np.percentile(per, 99.9)), maximo=int(per.max())),
                   segundo_mas_cargado=dict(media=round(float(second.max())), desde=int(second.argmax())))
        row["a_cada_coste"] = {}
        for c in costs:
            frames = np.maximum(1, np.ceil(per * c / CYCLES_PER_FRAME))
            worst = np.convolve(frames, np.ones(60), "valid")
            row["a_cada_coste"][f"{c:g}"] = dict(
                no_caben_en_una_imagen_pct=round(100.0 * float((frames > 1).mean()), 2),
                interrupciones_por_segundo=round(59.94 * per.size / float(frames.sum()), 2),
                peor_segundo_interrupciones_por_segundo=round(59.94 * 60 / float(worst.max()), 1))
        rows.append(row)
    total = np.concatenate(everything)
    summary = dict(interrupciones=int(total.size), por_interrupcion=dict(
        media=round(float(total.mean())), mediana=int(np.median(total)), p90=int(np.percentile(total, 90)),
        p99=int(np.percentile(total, 99)), p999=int(np.percentile(total, 99.9)), maximo=int(total.max())), a_cada_coste={})
    for c in costs:
        frames = np.maximum(1, np.ceil(total * c / CYCLES_PER_FRAME))
        summary["a_cada_coste"][f"{c:g}"] = dict(
            instrucciones_que_caben_en_una_imagen=int(CYCLES_PER_FRAME / c),
            no_caben_en_una_imagen_pct=round(100.0 * float((frames > 1).mean()), 2),
            interrupciones_por_segundo=round(59.94 * total.size / float(frames.sum()), 2))
    out = dict(construccion=a.build, ciclos_de_sh2_por_imagen=round(CYCLES_PER_FRAME), total=summary, grabaciones=rows)
    (ROOT / "work" / "free" / a.build / "carga.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    for row in rows:
        print(row["grabacion"], row["veredicto"], json.dumps(row["por_interrupcion"], ensure_ascii=False),
              "segundo más cargado:", row["segundo_mas_cargado"]["media"],
              " ".join(f"{c}:{v['interrupciones_por_segundo']}/{v['peor_segundo_interrupciones_por_segundo']}" for c, v in row["a_cada_coste"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
