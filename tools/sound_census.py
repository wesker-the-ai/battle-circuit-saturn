#!/usr/bin/env python3
"""Censo de sonido: qué le pide el juego al procesador de sonido, y cuándo.

El programa del juego deja paquetes de 16 bytes en la RAM compartida con el procesador de sonido (618000-61801F,
bytes impares) y los da por entregados cuando 61801F vuelve a FF. En Saturn no hay procesador de sonido de la
placa: lo que suene saldrá de esos paquetes. Aquí se apuntan todos los de las diez grabaciones (la ejecución libre
del PC con --sound-census, tools/host/bc_free.c) y se resumen: cuántos, cuántos distintos, qué bytes cambian y qué
valores toma cada uno, por escena.

Uso:  sound_census.py [--build f2-5] [--captures a,b] [--jobs 5] [--only-summary]

Deja work/census/sonido/<grabación>.bin (registros de 40 bytes: u32 interrupción, u32 escena, 32 bytes del paquete)
y work/census/sonido/resumen.json. No interpreta los paquetes: eso es trabajo de la fase de sonido.

Sin --captures censa las diez grabaciones de la fase 3 (las de nombre f3-), que son con las que está hecho
SOUND.BIN. Las cuatro de partidas perdidas y de la demostración entera (f4-) no entran solas, y no hace falta: los dos
sonidos que solo se oyen al perder van siempre cargados (ALWAYS en tools/sound_packs.py, decisión del usuario del
2026-12-24) y la demostración tiene su propio juego de muestras (tools/demo_census.py).
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import pathlib
import subprocess
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
sys.path.insert(0, str(ROOT / "tools"))
from video_check import LENGTHS  # noqa: E402

OUT = ROOT / "work" / "census" / "sonido"


def one(build: str, capture: str) -> dict:
    path = OUT / f"{capture}.bin"
    cmd = [PY, "-B", str(ROOT / "tools" / "free_run.py"), "--build", build, "--from-capture", capture,
           "--stop", str(LENGTHS[capture]), "--tag", f"sonido-{capture}", "--show", "0", "--sound-census", str(path)]
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    free = json.loads((ROOT / "work" / "free" / build / f"sonido-{capture}" / "result.json").read_text(encoding="utf-8"))
    return dict(captura=capture, codigo=r.returncode, ejecucion_libre=free.get("veredicto"),
                interrupciones=free.get("interrupciones"))


def load(path: pathlib.Path):
    data = np.frombuffer(path.read_bytes(), np.uint8).reshape(-1, 40)
    be = lambda c: (c[:, 0].astype(np.uint32) << 24) | (c[:, 1].astype(np.uint32) << 16) | (c[:, 2].astype(np.uint32) << 8) | c[:, 3]
    return be(data[:, 0:4]), be(data[:, 4:8]), data[:, 8:40]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", default="f2-5")
    ap.add_argument("--captures")
    ap.add_argument("--jobs", type=int, default=5)
    ap.add_argument("--only-summary", action="store_true")
    a = ap.parse_args(argv)
    captures = a.captures.split(",") if a.captures else [c for c in LENGTHS if c.startswith("f3-")]
    OUT.mkdir(parents=True, exist_ok=True)
    runs = []
    if not a.only_summary:
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            runs = list(pool.map(lambda c: one(a.build, c), captures))
    packets = []
    per_capture = []
    for c in captures:
        path = OUT / f"{c}.bin"
        if not path.exists():
            continue
        irq, scene, body = load(path)
        packets.append((irq, scene, body))
        per_capture.append(dict(captura=c, paquetes=int(len(body)), distintos=int(len(np.unique(body, axis=0))) if len(body) else 0,
                                primera_interrupcion=int(irq[0]) if len(irq) else None))
    if not packets:
        sys.exit("no hay censos de sonido")
    body = np.concatenate([p[2] for p in packets])
    scene = np.concatenate([p[1] for p in packets])
    varying = [i for i in range(32) if len(np.unique(body[:, i])) > 1]
    fields = {}
    for i in varying:
        values, counts = np.unique(body[:, i], return_counts=True)
        fields[f"byte_{i:02d}"] = dict(valores_distintos=int(len(values)),
                                       mas_frecuentes=[[f"{int(v):02x}", int(n)] for v, n in
                                                       sorted(zip(values, counts), key=lambda x: -x[1])[:8]])
    # Los pares de bytes que más valores distintos juntan: candidatos a "código de sonido".
    pairs = collections.Counter()
    for i, j in zip(varying, varying[1:]):
        pairs[f"bytes_{i:02d}_{j:02d}"] = int(len(np.unique(body[:, [i, j]], axis=0)))
    by_scene = {}
    for key in sorted(set(scene.tolist())):
        mine = body[scene == key]
        by_scene[f"{key:04x}"] = dict(paquetes=int(len(mine)), distintos=int(len(np.unique(mine, axis=0))))
    total = dict(construccion=a.build, paquetes=int(len(body)), paquetes_distintos=int(len(np.unique(body, axis=0))),
                 bytes_que_cambian=varying, campos=fields, valores_distintos_por_par_de_bytes_vecinos=dict(pairs),
                 por_escena=by_scene, por_grabacion=per_capture, ejecuciones=runs)
    (OUT / "resumen.json").write_text(json.dumps(total, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in total.items() if k not in ("campos", "por_escena", "ejecuciones")}, ensure_ascii=False))
    return 0 if all(r["codigo"] == 0 for r in runs) else 1


if __name__ == "__main__":
    sys.exit(main())
