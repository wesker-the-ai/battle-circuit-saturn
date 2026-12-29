#!/usr/bin/env python3
"""Reparte por niveles lo que usan las grabaciones con censo: código, datos del ROM y casillas gráficas.

uso: stage_report.py --config C --cfg CFG.json --sizes sizes.json [--sizes ...] [--stage-addr ff5934]
                     [--attract RUN] [--tile-step 4] [--out DIR] RUN [RUN ...]

RUN es la carpeta de una grabación (work/mame/NOMBRE) hecha con region_run.py --exec-census --exec-data y volcados
cada N imágenes. Cada tramo entre volcados se asigna al nivel que marca el byte --stage-addr en la mayoría de sus
interrupciones (imagen = interrupción + 60). El primer tramo de cada partida y la grabación --attract cuentan
como "demo". Para cada nivel: funciones activas (bytes de 68000 y de SH-2), bloques de 256 bytes del ROM leídos como
dato, casillas de sprites vistas en la RAM de objetos y casillas de los tres fondos.
"común" = lo que aparece en todos los niveles jugados; "propio" = lo de un nivel que no es común.
"""
from __future__ import annotations

import argparse
import bisect
import collections
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cps2saturn" / "tools"))
import cfg  # noqa: E402
import cps_objects  # noqa: E402
import golden_reader  # noqa: E402

CODE_END = 0x200000


def read_counts(path: pathlib.Path, key=lambda parts: int(parts[0], 16)) -> dict:
    out = {}
    for line in path.read_text().splitlines():
        parts = line.split()
        out[key(parts)] = int(parts[-1])
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--cfg", required=True, type=pathlib.Path)
    ap.add_argument("--sizes", type=pathlib.Path, action="append", default=[])
    ap.add_argument("--stage-addr", default="ff5934")
    ap.add_argument("--attract", type=pathlib.Path, action="append", default=[])
    ap.add_argument("--tile-step", type=int, default=4)
    ap.add_argument("--scroll", type=pathlib.Path, action="append", default=[],
                    help="scroll.txt de una pasada con region_run.py --scroll-census")
    ap.add_argument("--codemask", type=pathlib.Path, default=ROOT / "work" / "dumps" / "batcir" / "codemask.bin",
                    help="un byte por palabra del programa, distinto de 0 donde hay código")
    ap.add_argument("--out", type=pathlib.Path)
    ap.add_argument("runs", nargs="+", type=pathlib.Path)
    a = ap.parse_args(argv)
    c = cfg.load(a.config)
    # Páginas de 1 KB del programa que llevan algo de código: un diseño con intérprete las guarda enteras, así que
    # las tablas que caen en ellas no se cuentan otra vez.
    mask = a.codemask.read_bytes() if a.codemask.exists() else b""
    code_pages = {(2 * i) >> 10 for i, m in enumerate(mask) if m}
    base, ws, os_ = golden_reader.sizes(c)
    geometry = cps_objects.geometry(c)
    stage_off = int(a.stage_addr, 16) - base
    d = json.loads(a.cfg.read_text())
    seen = {int(k, 16): v for k, v in d["seen"].items()}
    sizes = [(p.parent.name, json.loads(p.read_text())["funciones"]) for p in a.sizes]
    funcs = sorted(set(d["funcs"]) | ({int(k, 16) for k in sizes[0][1]} if sizes else set()))
    fbytes = collections.Counter()
    for addr, size in seen.items():
        k = bisect.bisect_right(funcs, addr) - 1
        if k >= 0:
            fbytes[funcs[k]] += size

    def owner(addr):
        k = bisect.bisect_right(funcs, addr) - 1
        return funcs[k] if k >= 0 else None

    stages: dict[str, dict] = collections.defaultdict(lambda: dict(tramos=0, f=set(), blocks=set(), sprites=set(),
                                                                   scroll=[set(), set(), set()]))
    for run in list(a.runs) + list(a.attract):
        is_attract = run in a.attract
        # nivel de cada interrupción y casillas de sprites
        stage_at, tiles_at = [], collections.defaultdict(set)
        for n, _, image in golden_reader.records(run / "golden.bin", ws, os_, True):
            s = image[stage_off]
            stage_at.append(s)
            if n % a.tile_step == 0:
                bucket = tiles_at[(n + 60) // 1000]
                for t, on in cps_objects.tiles(image[ws:], geometry):
                    if on:
                        bucket.add(t.code)
        ex = run / "exec"
        dumps = sorted(ex.glob("exec-[0-9]*.txt")) + [ex / "exec-final.txt"]
        prev, prev_d, f0 = {}, {}, 0
        for p in dumps:
            tag = p.stem.split("-")[1]
            f1 = int(tag) if tag != "final" else len(stage_at) + 60
            if f1 <= f0:
                continue
            cur = read_counts(p)
            vals = stage_at[max(0, f0 - 60):max(0, f1 - 60)]
            label = "demo" if is_attract or f0 == 0 or not vals else f"nivel {collections.Counter(vals).most_common(1)[0][0] + 1}"
            st = stages[label]
            st["tramos"] += 1
            st["f"] |= {owner(pc) for pc, n in cur.items() if n != prev.get(pc, 0) and pc in seen} - {None}
            dp = ex / f"data-{tag}.txt"
            if dp.exists():
                cur_d = read_counts(dp)
                st["blocks"] |= {b for b, n in cur_d.items() if n != prev_d.get(b, 0)}
                prev_d = cur_d
            for seg in range(f0 // 1000, -(-f1 // 1000)):
                st["sprites"] |= tiles_at.get(seg, set())
            prev, f0 = cur, f1
        print(f"leida {run.name}: {len(stage_at)} interrupciones", file=sys.stderr)
    for path in a.scroll:                       # salida de tools/mame/scroll_tap.lua: "nivel capa código veces"
        for line in path.read_text().splitlines():
            if line.startswith("#"):
                continue
            label, layer, code, _ = line.split()
            label = label.split(".")[0]             # "nivel.zona" cuando el censo se hizo por zona
            label = "demo" if label == "d" else f"nivel {int(label) + 1}"
            stages[label]["scroll"][int(layer) - 1].add(int(code, 16))

    played = sorted(k for k in stages if k.startswith("nivel"))
    keys = ("f", "blocks", "sprites")

    def measure(st: dict) -> dict:
        f, blocks = st["f"], st["blocks"]
        out = dict(funciones=len(f), kb_68000=round(sum(fbytes[x] for x in f) / 1024, 1))
        for name, table in sizes:
            out[f"kb_sh2_{name}"] = round(sum(table.get(f"{x:x}", 0) for x in f) / 1024, 1)
        out["kb_datos_rom"] = round(len(blocks) * 256 / 1024, 1)
        out["kb_datos_rom_desde_200000"] = round(sum(256 for b in blocks if b * 256 >= CODE_END) / 1024, 1)
        out["kb_datos_en_paginas_de_1k"] = len({b >> 2 for b in blocks})    # el tamaño de página del kit (rounds.page_size)
        out["kb_datos_en_paginas_de_1k_sin_codigo"] = len({b >> 2 for b in blocks} - code_pages)
        out["kb_datos_en_paginas_de_4k"] = len({b >> 4 for b in blocks}) * 4
        out["kb_datos_en_paginas_de_64k"] = len({b >> 8 for b in blocks}) * 64
        out["casillas_sprites"] = len(st["sprites"])
        out["kb_sprites"] = round(len(st["sprites"]) * 128 / 1024)           # 16x16 a 4 bits por punto
        out["casillas_fondos_8_16_32"] = [len(x) for x in st["scroll"]]
        out["kb_fondos"] = round(sum(len(x) * size for x, size in zip(st["scroll"], (32, 128, 512))) / 1024)
        return out

    report = {}
    for k in ["demo"] + played:
        if k in stages:
            report[k] = dict(tramos=stages[k]["tramos"], **measure(stages[k]))
    if played:
        common = {key: set.intersection(*(stages[k][key] for k in played)) for key in keys}
        common["scroll"] = [set.intersection(*(stages[k]["scroll"][i] for k in played)) for i in range(3)]
        union = {key: set.union(*(stages[k][key] for k in list(stages))) for key in keys}
        union["scroll"] = [set.union(*(stages[k]["scroll"][i] for k in list(stages))) for i in range(3)]
        if "demo" in stages and "nivel 1" in stages:
            first = {key: stages["demo"][key] | stages["nivel 1"][key] for key in keys}
            first["scroll"] = [stages["demo"]["scroll"][i] | stages["nivel 1"]["scroll"][i] for i in range(3)]
            report["ronda 1 (demo + nivel 1)"] = measure(first)
        report["comun a los niveles jugados"] = measure(common)
        report["union de todo"] = measure(union)
        for k in played:
            own = {key: stages[k][key] - common[key] for key in keys}
            own["scroll"] = [stages[k]["scroll"][i] - common["scroll"][i] for i in range(3)]
            report[f"propio de {k}"] = measure(own)
    for k, v in report.items():
        print(f"{k}: {json.dumps(v, ensure_ascii=False)}")
    print(f"paginas de 1 KB del programa con codigo: {len(code_pages)}")
    report["_paginas_de_1k_con_codigo"] = len(code_pages)
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "stages.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
        (a.out / "sets.json").write_text(json.dumps({k: dict(f=sorted(v["f"]), blocks=sorted(v["blocks"]),
                                                           sprites=sorted(v["sprites"]),
                                                           scroll=[sorted(x) for x in v["scroll"]]) for k, v in stages.items()}),
                                         encoding="ascii")
    return 0


if __name__ == "__main__":
    sys.exit(main())
