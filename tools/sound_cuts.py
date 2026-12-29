#!/usr/bin/env python3
"""Qué sonido corta a cuál (fase 4): las prioridades del programa de sonido, medidas en MAME.

uso: sound_cuts.py [--jobs 10] [--batch 600] [--delay 4] [--only-a 015e,00a3] [--solve-only] [--add] [--out work/sonido]

El programa de sonido de la placa toca cada orden en unos canales fijos del QSound (tools/sound_chip.py) y, si en
uno de ellos suena otra, decide por prioridad: la nueva entra y corta a la vieja, o no entra. En Saturn no está ese
programa: hay que saber la regla. Aquí se mide entera: para cada pareja de órdenes que comparten canal se manda la
primera y, --delay imágenes después, la segunda, y se mira en lo que el Z80 escribe en el chip si la segunda arranca,
canal por canal: cada orden es una pista por canal y la regla va por pista (una orden de cuatro canales puede
entrar en dos y no en los otros).

Solo cuentan los canales en que la primera está sonando cuando llega la segunda y en que la segunda arranca pronto
(su primera nota en ese canal, a menos de 150 ms de mandarla): de los demás no se sabe. Las pistas de la primera
que a las --delay imágenes no suenan todavía (las de las órdenes de varios canales que empiezan tarde) se miden
aparte, cada una con su espera.

Entre parejas se manda FF00 (lo para todo; FF05, la que usa el juego, solo para la música).

LA REGLA. Un solo número de prioridad por pista no explica lo medido; dos sí: cada pista tiene en su canal una
fuerza al entrar y otra mientras suena, y la nueva no entra si la que suena tiene más fuerza sonando que la nueva
entrando. (Con todas las parejas medidas, eso es lo mismo que decir que los conjuntos de «las que no entran
mientras suena x» van metidos unos dentro de otros.) Los dos números salen de las medidas como la solución más
baja de: no entra => suena(x) > entra(y); entra => entra(y) >= suena(x).

Salida: work/sonido/cortes-medidas-dN.json (lo medido, tal cual, con N imágenes entre las dos órdenes) y
work/sonido/cortes.json: por cada orden y canal, sus dos números. El resumen dice cuántas parejas medidas no
cumplen la regla. Con --solve-only no se mide: se rehace cortes.json con lo ya medido. Con --add se miden solo las
parejas en las que entra alguna orden que no estaba, se suman a lo ya medido y se rehace cortes.json. Deriva del ROM:
se queda en work/.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import math
import pathlib
import shutil
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import sound_catalog  # noqa: E402
import sound_chip  # noqa: E402

STOP_ALL = bytes.fromhex("ff00ffffffff0010ffffffffffffff")
FRAME_S = 1 / 59.6
AFTER = 14                                   # imágenes que se mira después de la segunda orden


def entered(writes: list, at_us: int, tracks: dict) -> dict:
    """Por cada canal de la segunda orden: ¿arranca en él su primera nota después de at_us?"""
    bank = [0] * sound_chip.CHANNELS
    found = {c: False for c in tracks}
    for us, reg, data in writes:
        if reg >= 0x80:
            continue
        n, r = reg >> 3, reg & 7
        if r == 0:
            bank[(n + 1) % sound_chip.CHANNELS] = data & 0x7f
        elif r == 1 and us >= at_us and str(n) in tracks:
            t = tracks[str(n)]
            if data == t["direccion"] and bank[n] == t["banco"]:
                found[str(n)] = True
    return found


def solve(a, measures: pathlib.Path, tracks: dict) -> int:
    """De lo medido a dos números por pista y canal: suena (fuerza mientras suena) y entra (fuerza al entrar).

    Canal por canal: primero las órdenes de un solo canal y luego, una a una, las de varios; la pista que no cuadra
    con las que ya están (unas pocas de órdenes de varios canales) se queda fuera del sistema y recibe después los
    dos números que menos medidas suyas contradicen."""
    data = json.loads(measures.read_text(encoding="utf-8"))
    raw = data["medidas"]
    stops = a.out / "paradas.json"
    if stops.exists():                           # las órdenes de música van por el CD: no entran en la tabla
        music = {e["numero"] for e in json.loads(stops.read_text(encoding="utf-8"))["ordenes"] if e["ff05_la_calla"]}
        tracks = {code: chans for code, chans in tracks.items() if code not in music}
    report = {}
    sounding: dict[tuple, int] = {}
    entering: dict[tuple, int] = {}
    wrong = pairs = blocked_pairs = 0
    exceptions: list = []
    for ch in sorted({ch for chans in tracks.values() for ch in chans}, key=int):
        here = [code for code, chans in tracks.items() if ch in chans]
        m = {x: dict(entran=[y for y in raw[x][ch]["entran"] if y in tracks],
                     no_entran=[y for y in raw[x][ch]["no_entran"] if y in tracks])
             for x in here if ch in raw.get(x, {})}

        def run(active: list) -> tuple[dict, dict, bool]:
            s_of = {t: 0 for t in active}
            e_of = {t: 0 for t in active}
            for _ in range(2 * len(active) + 3):
                changed = False
                for x in active:
                    mx = m.get(x)
                    if not mx:
                        continue
                    for y in mx["no_entran"]:
                        if y in e_of and s_of[x] < e_of[y] + 1:
                            s_of[x] = e_of[y] + 1
                            changed = True
                    for y in mx["entran"]:
                        if y in e_of and e_of[y] < s_of[x]:
                            e_of[y] = s_of[x]
                            changed = True
                if not changed:
                    return s_of, e_of, True
            return s_of, e_of, False

        active: list = []
        left_out = []
        for t in sorted(here, key=lambda t: (len(tracks[t]) > 1, t)):
            if run(active + [t])[2]:
                active.append(t)
            else:
                left_out.append(t)
        s_of, e_of, _ = run(active)
        top = max(list(s_of.values()) + list(e_of.values()) + [0])
        for t in left_out:
            def cost_entering(v: int) -> int:
                return sum((t in m[x]["no_entran"] and not s_of[x] > v) + (t in m[x]["entran"] and s_of[x] > v)
                           for x in active if x in m)
            def cost_sounding(v: int) -> int:
                mt = m.get(t, dict(entran=[], no_entran=[]))
                return (sum(not v > e_of[y] for y in mt["no_entran"] if y in e_of)
                        + sum(v > e_of[y] for y in mt["entran"] if y in e_of))
            e_of[t] = min(range(top + 2), key=lambda v: (cost_entering(v), -v))
            s_of[t] = min(range(top + 2), key=lambda v: (cost_sounding(v), v))
        # una pista de la que no hay medida al entrar: que entre siempre (lo más alto); la regla no dice nada de ella
        seen_entering = {y for mx in m.values() for y in mx["entran"] + mx["no_entran"]}
        values = sorted(set(s_of.values()) | {e_of[y] for y in seen_entering})
        if len(values) > 16:
            sys.exit(f"canal {ch}: {len(values)} niveles no caben en 4 bits")
        step = {v: i for i, v in enumerate(values)}
        bad = 0
        for x in here:
            sounding[(x, ch)] = step[s_of[x]]
            entering[(x, ch)] = step[e_of[x]] if x in seen_entering else len(values) - 1
        for x, mx in m.items():
            for y in mx["no_entran"]:
                pairs += 1
                blocked_pairs += 1
                if not sounding[(x, ch)] > entering[(y, ch)]:
                    bad += 1
                    exceptions.append(dict(ocupa=x, llega=y, canal=int(ch), entra=False))
            for y in mx["entran"]:
                pairs += 1
                if sounding[(x, ch)] > entering[(y, ch)]:
                    bad += 1
                    exceptions.append(dict(ocupa=x, llega=y, canal=int(ch), entra=True))
        wrong += bad
        report[ch] = dict(pistas=len(here), medidas_al_sonar=len(m), medidas_al_entrar=len(seen_entering),
                          niveles=len(values), no_cuadran=left_out, parejas_que_no_cumplen=bad)
    total = dict(ordenes=len(tracks), parejas=data["parejas"], parejas_y_canal_medidas=pairs, no_entran=blocked_pairs,
                 parejas_que_no_cumplen_la_regla=wrong, por_canal=report,
                 niveles_como_mucho=max(v["niveles"] for v in report.values()),
                 imagenes_entre_ordenes=data["imagenes_entre_ordenes"], segundos_de_medida=data["segundos"])
    entries = [dict(numero=code, canales=[int(ch) for ch in chans],
                    suena={ch: sounding[(code, ch)] for ch in chans}, entra={ch: entering[(code, ch)] for ch in chans})
               for code, chans in sorted(tracks.items())]
    # con otra espera entre las dos órdenes que la de costumbre, a otro archivo: es una comprobación
    name = "cortes-prueba.json" if a.only_a else "cortes.json" if a.delay == 4 else f"cortes-d{a.delay}.json"
    # las parejas medidas que los dos números no explican van aparte, tal cual se midieron
    exceptions.sort(key=lambda e: (e["ocupa"], e["llega"], e["canal"]))
    (a.out / name).write_text(json.dumps(dict(resumen=total, excepciones=exceptions, ordenes=entries), indent=1,
                                         ensure_ascii=False), encoding="utf-8")
    print(json.dumps(total, ensure_ascii=False))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs" / "batcir.yaml"))
    ap.add_argument("--census", type=pathlib.Path, default=ROOT / "work" / "census" / "sonido")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "sonido")
    ap.add_argument("--jobs", type=int, default=10)
    ap.add_argument("--batch", type=int, default=600)
    ap.add_argument("--delay", type=int, default=4, help="imágenes entre la primera orden y la segunda")
    ap.add_argument("--only-a", help="solo con estas como primera orden (prueba)")
    ap.add_argument("--solve-only", action="store_true", help="no medir: rehacer cortes.json con lo ya medido")
    ap.add_argument("--add", action="store_true", help="medir solo las parejas con alguna orden que no estaba")
    a = ap.parse_args(argv)
    began = time.time()
    c = sound_catalog.cfg.load(a.config)
    packets, stop, times = sound_catalog.orders(a.census)
    catalog = {int(e["numero"], 16): e for e in json.loads((a.out / "catalogo.json").read_text(encoding="utf-8"))["ordenes"]}
    chip = {int(e["numero"], 16): e for e in json.loads((a.out / "chip.json").read_text(encoding="utf-8"))["ordenes"]}
    # las que acaban y arrancan alguna nota; la música va por CD en Saturn y no entra en la tabla
    codes = sorted(code for code, e in catalog.items() if e["clase"] == "acaba" and chip[code]["pistas"])
    tracks = {code: chip[code]["pistas"] for code in codes}
    channels = {code: set(map(int, tracks[code])) for code in codes}
    measures = a.out / (f"cortes-medidas-d{a.delay}.json" if not a.only_a else "cortes-prueba-medidas.json")
    if a.solve_only:
        return solve(a, measures, {f"{code:04x}": sorted(tracks[code], key=int) for code in codes})
    firsts = [int(x, 16) for x in a.only_a.split(",")] if a.only_a else codes
    before = json.loads(measures.read_text(encoding="utf-8")) if a.add else None
    if before:
        done = {e["numero"] for e in json.loads((a.out / "cortes.json").read_text(encoding="utf-8"))["ordenes"]} | set(before["medidas"])
        fresh = {code for code in codes if f"{code:04x}" not in done}
        if not fresh:
            print("no falta ninguna orden en lo medido")
            return 0
    frame_ms = 1000 * FRAME_S
    # primera pasada: todas las parejas que comparten canal, con --delay imágenes entre las dos
    tests = [(x, y, a.delay, None) for x in firsts for y in codes if channels[x] & channels[y]]
    # segunda: las pistas que a esas alturas no suenan todavía (o ya no): cada una con su espera, contra las pistas
    # de ese canal que arrancan pronto
    late = 0
    for x in firsts:
        for ch, tx in tracks[x].items():
            if tx["empieza_ms"] <= a.delay * frame_ms < tx["acaba_ms"] - 20 or tx["acaba_ms"] - tx["empieza_ms"] < 80:
                continue
            wait = math.ceil((tx["empieza_ms"] + 30) / frame_ms)
            late += 1
            tests += [(x, y, wait, ch) for y in codes if ch in tracks[y] and tracks[y][ch]["empieza_ms"] <= 150]
    if before:
        tests = [t for t in tests if t[0] in fresh or t[1] in fresh]
    tests.sort(key=lambda t: t[2])
    batches = [tests[i:i + a.batch] for i in range(0, len(tests), a.batch)]

    def one(k: int) -> list:
        batch = batches[k]
        series = [[packets[x], (wait, packets[y])] for x, y, wait, _ in batch]
        window = (batch[-1][2] + AFTER) * FRAME_S + 0.004
        wav, marks = sound_catalog.run_batch(c, a.out, f"cortes-{k:03d}", series, STOP_ALL, window, chip=True, gap=10)
        by = sound_chip.read_chip(wav.parent / "chip.txt")
        sent = {i: t for i, t, what in marks if what == "manda"}
        again = {i: t for i, t, what in marks if what == "sigue"}
        found = []
        for i, (x, y, wait, only) in enumerate(batch, 1):
            if i not in again:
                continue
            at_ms = 1000 * (again[i] - sent[i])
            got = entered(by.get(i, []), int(at_ms * 1000) - 500, tracks[y])
            for ch, ok in got.items():
                tx, ty = tracks[x].get(ch), tracks[y][ch]
                if only not in (None, ch) or tx is None or ty["empieza_ms"] > 150:
                    continue
                if not tx["empieza_ms"] <= at_ms < tx["acaba_ms"] - 20:
                    continue                             # la primera no suena en ese canal cuando llega la segunda
                found.append((x, y, ch, ok))
        shutil.rmtree(wav.parent)
        return found

    raw: dict = before["medidas"] if before else {}
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for found in pool.map(one, range(len(batches))):
            for x, y, ch, ok in found:
                entry = raw.setdefault(f"{x:04x}", {}).setdefault(ch, dict(entran=[], no_entran=[]))
                entry["entran" if ok else "no_entran"].append(f"{y:04x}")
    for by in raw.values():
        for entry in by.values():
            entry["entran"] = sorted(set(entry["entran"]))
            entry["no_entran"] = sorted(set(entry["no_entran"]))
    measures.write_text(json.dumps(dict(imagenes_entre_ordenes=a.delay, parejas=len(tests) + (before["parejas"] if before else 0),
                                        pistas_tardias=late, segundos=round(time.time() - began + (before["segundos"] if before else 0), 1),
                                        medidas=raw)), encoding="utf-8")
    return solve(a, measures, {f"{code:04x}": sorted(tracks[code], key=int) for code in codes})


if __name__ == "__main__":
    sys.exit(main())
