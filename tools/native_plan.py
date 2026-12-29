#!/usr/bin/env python3
"""Cuánto código nativo hace falta: reparto entre código traducido (nativo) y código que se deja al intérprete.

uso: native_plan.py --config C --cfg CFG.json --sizes sizes.json [--lifted lifted_mem.c] [--stage-addr ff5934] [--idle 1170-11be]
                    [--budgets 100,150,250,400,600,800] [--interp 2.8] [--attract RUN] [--out DIR] RUN [RUN ...]

RUN es la carpeta de una grabación con censo y volcados periódicos (work/mame/NOMBRE). Para cada nivel (byte
--stage-addr; el primer tramo de cada partida y --attract son "demo") suma las ejecuciones de cada función (lecturas de
código / palabras de la instrucción), sin el bucle de espera.
  conjunto por nivel   bytes de SH-2 de las funciones que hacen el 95, 99 y 99,9 % de las ejecuciones de ese nivel
  conjunto único       para cada presupuesto de bytes de SH-2, las funciones con más ejecuciones por byte (cada nivel
                       pesa lo mismo); da la parte de las ejecuciones de cada nivel que queda nativa y el coste extra
                       si el resto corre en un intérprete --interp veces más lento que el código traducido (2,8 en
                       The Punisher, medido en PC; aquí es un SUPUESTO).
Con --out escribe native-PRESUPUESTO.txt (direcciones de las funciones del conjunto único) y plan.json.
Cada instrucción ejecutada se apunta a su función. Sin --lifted, la función es la entrada anterior más cercana del
mapa, que falla cuando una rutina tiene trozos más allá de otra entrada. Con --lifted (el C traducido), es la función
que de verdad contiene esa instrucción (las marcas P(dirección) de cada función); si está en varias, a partes
iguales.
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
import golden_reader  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--cfg", required=True, type=pathlib.Path)
    ap.add_argument("--sizes", required=True, type=pathlib.Path)
    ap.add_argument("--lifted", type=pathlib.Path)
    ap.add_argument("--stage-addr", default="ff5934")
    ap.add_argument("--idle", default="1170-11be")
    ap.add_argument("--budgets", default="100,150,250,400,600,800")
    ap.add_argument("--interp", type=float, default=2.8)
    ap.add_argument("--attract", type=pathlib.Path, action="append", default=[])
    ap.add_argument("--out", type=pathlib.Path)
    ap.add_argument("runs", nargs="+", type=pathlib.Path)
    a = ap.parse_args(argv)
    c = cfg.load(a.config)
    base, ws, os_ = golden_reader.sizes(c)
    stage_off = int(a.stage_addr, 16) - base
    d = json.loads(a.cfg.read_text())
    seen = {int(k, 16): v for k, v in d["seen"].items()}
    table = {int(k, 16): v for k, v in json.loads(a.sizes.read_text())["funciones"].items()}
    funcs = sorted(set(d["funcs"]) | set(table))
    lo, hi = (int(x, 16) for x in a.idle.split("-"))
    owner_cache: dict[int, tuple] = {}
    real: dict[int, list] = {}
    if a.lifted:
        import re
        sys.path.insert(0, str(ROOT / "tools"))
        import sh2_measure
        for block in sh2_measure.split_blocks(a.lifted.read_text())[1]:
            f = int(re.search(r"^void f_([0-9a-f]+)\(void\)\{", block, re.M)[1], 16)
            for p in set(re.findall(r"\bP\(0x([0-9a-f]+)u?\)", block)):
                real.setdefault(int(p, 16), []).append(f)
        print(f"dueños reales: {len(real)} instrucciones", file=sys.stderr)

    def owners(pc):
        if pc not in owner_cache:
            if pc in real:
                owner_cache[pc] = tuple(real[pc])
            else:
                k = bisect.bisect_right(funcs, pc) - 1
                owner_cache[pc] = (funcs[k] if k >= 0 else -1,)
        return owner_cache[pc]

    stages: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for run in list(a.runs) + list(a.attract):
        is_attract = run in a.attract
        stage_at = [image[stage_off] for _, _, image in golden_reader.records(run / "golden.bin", ws, os_, True)]
        ex = run / "exec"
        prev, f0 = {}, 0
        for p in sorted(ex.glob("exec-[0-9]*.txt")) + [ex / "exec-final.txt"]:
            tag = p.stem.split("-")[1]
            f1 = int(tag) if tag != "final" else len(stage_at) + 60
            if f1 <= f0:
                continue
            cur = {}
            for line in p.read_text().splitlines():
                pc, n = line.split()
                cur[int(pc, 16)] = int(n)
            vals = stage_at[max(0, f0 - 60):max(0, f1 - 60)]
            label = "demo" if is_attract or f0 == 0 or not vals else f"nivel {collections.Counter(vals).most_common(1)[0][0] + 1}"
            acc = stages[label]
            for pc, n in cur.items():
                delta = n - prev.get(pc, 0)
                if delta and pc in seen and not lo <= pc <= hi:
                    who = owners(pc)
                    for f in who:
                        acc[f] += delta / (seen[pc] // 2) / len(who)
            prev, f0 = cur, f1
        print(f"leida {run.name}", file=sys.stderr)

    size = lambda f: table.get(f, 0)
    labels = sorted(stages)
    report = dict(variante=a.sizes.parent.name, niveles={}, conjunto_unico={})
    for label in labels:
        acc = stages[label]
        total = sum(acc.values())
        order = sorted(acc, key=lambda f: -acc[f] / max(1, size(f)))
        marks, run_sum, run_size = {}, 0.0, 0
        for f in order:
            run_sum += acc[f]
            run_size += size(f)
            for m in (0.95, 0.99, 0.999):
                if m not in marks and run_sum >= m * total:
                    marks[m] = round(run_size / 1024)
        report["niveles"][label] = dict(funciones=len(acc), kb_sh2_todas=round(sum(size(f) for f in acc) / 1024),
                                        kb_95=marks.get(0.95), kb_99=marks.get(0.99), kb_999=marks.get(0.999))
    score = collections.Counter()
    for label in labels:
        total = sum(stages[label].values())
        for f, n in stages[label].items():
            score[f] += n / total
    order = sorted(score, key=lambda f: -score[f] / max(1, size(f)))
    for budget in (int(x) for x in a.budgets.split(",")):
        chosen, used = set(), 0
        for f in order:
            if used + size(f) > budget * 1024:
                continue
            chosen.add(f)
            used += size(f)
        shares = {label: sum(n for f, n in stages[label].items() if f in chosen) / sum(stages[label].values()) for label in labels}
        worst = min(shares, key=shares.get)
        report["conjunto_unico"][f"{budget} KB"] = dict(
            funciones=len(chosen), kb=round(used / 1024),
            nativo_por_nivel={k: round(100 * v, 2) for k, v in shares.items()},
            peor=worst, coste_extra_peor_nivel_pct=round(100 * (1 - shares[worst]) * (a.interp - 1), 1))
        if a.out:
            a.out.mkdir(parents=True, exist_ok=True)
            (a.out / f"native-{budget}.txt").write_text(" ".join(f"{f:x}" for f in sorted(chosen)) + "\n", encoding="ascii")
    union_999 = set()
    for label in labels:
        acc = stages[label]
        total, run_sum = sum(acc.values()), 0.0
        for f in sorted(acc, key=lambda f: -acc[f] / max(1, size(f))):
            if run_sum >= 0.999 * total:
                break
            run_sum += acc[f]
            union_999.add(f)
    report["union_de_los_conjuntos_del_99_9_por_nivel"] = dict(funciones=len(union_999), kb=round(sum(size(f) for f in union_999) / 1024))
    print(json.dumps(report, ensure_ascii=False, indent=1))
    if a.out:
        (a.out / "plan.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
