#!/usr/bin/env python3
"""Qué suena al perder la partida, con las muestras que lleva SOUND.BIN (fase 4).

uso: sound_lose.py [--sound work/saturn/sonido/SOUND.BIN] [--against OTRO.BIN] [--build f2-5-n900x] [--jobs 12]
                   [--only RAMA,...] [--again] [--result ARCHIVO.json]

SOUND.BIN se hace con el censo de las diez grabaciones (tools/sound_packs.py), que casi nunca pierden: lo que solo suena
al perder no está entre lo más oído de ninguna escena. Aquí se mira en las partidas perdidas a propósito de
tools/lose_census.py (work/vcheck/pierde-*: 24 escenas de juego, con créditos y sin ellos). Por cada una:
  1. se repite en el PC apuntando las órdenes de sonido (tools/free_run.py --sound-census), en
     work/census/sonido-perder/RAMA.bin. Solo la primera vez, o con --again: las órdenes no dependen de SOUND.BIN;
  2. el simulador (tools/host/bc_sndsim.c, con runtime/bc_sound.h) dice qué hace la consola con cada una: suena, no tiene
     su muestra cargada o no entra porque el canal lo ocupa algo más fuerte.
Cuenta la secuencia de derrota: desde el primer aviso de la cuenta atrás de continuar después del corte hasta que sale el
título (o la clasificación, sin créditos). Con --against, lo mismo con otro archivo, para comparar.

PASA si en ninguna rama falta la muestra de una de las órdenes que van siempre cargadas (ALWAYS de tools/sound_packs.py) y
todas las ramas tienen su cuenta atrás y su fin de partida. Deja work/sonido/perder.json. Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import pathlib
import subprocess
import sys
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import lose_census  # noqa: E402  (eeprom_of)
import sem_audit  # noqa: E402  (find_gcc)
import sound_check  # noqa: E402  (el simulador)
from sound_packs import ALWAYS  # noqa: E402

PY = sys.executable
CENSUS = ROOT / "work" / "census" / "sonido-perder"
COUNTDOWN, GAME_OVER = ALWAYS[:2]              # detrás va la moneda del modo ARCADE, que aquí no se mira
KINDS = {sound_check.STARTED: "suenan", sound_check.PHANTOM: "sin_muestra", sound_check.REJECTED: "no_entran"}


def replay(build: str, name: str, script: pathlib.Path, stop: int, eeprom: str | None, path: pathlib.Path,
           extra: tuple | list = ()) -> dict:
    """Repite una partida en el PC y, si llega al final, deja sus órdenes de sonido en path. Devuelve el resultado de la
    ejecución libre. extra: más opciones para ella."""
    tag = f"sonido-{name}"
    part = path.with_suffix(".parte")
    cmd = [PY, "-B", str(ROOT / "tools" / "free_run.py"), "--build", build, "--script", str(script), "--stop", str(stop),
           "--tag", tag, "--show", "0", "--sound-census", str(part), *extra]
    if eeprom:
        cmd += ["--eeprom", eeprom]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    out = ROOT / "work" / "free" / build / tag
    run = json.loads((out / "result.json").read_text(encoding="utf-8"))
    if run.get("veredicto") == "termina":
        part.replace(path)
        for f in out.iterdir():                      # la pasada solo servía para esto
            f.unlink()
        out.rmdir()
    return run


def record(branch: dict, build: str, again: bool) -> str:
    """Las órdenes de sonido de una rama, si no están ya. Devuelve qué ha ido mal, o nada."""
    name = branch["nombre"]
    path = CENSUS / f"{name}.bin"
    if path.exists() and not again:
        return ""
    run = replay(build, name, ROOT / "work" / "vcheck" / name / "guion.bin", branch["hasta"], lose_census.eeprom_of(branch["base"]), path)
    return "" if run.get("veredicto") == "termina" else f"{name}: {run.get('veredicto')} {run.get('fallo', '')}"


def heard(exe: pathlib.Path, sound: pathlib.Path, branch: dict, label: str) -> dict:
    """Lo que hace la consola con las órdenes de efecto de la derrota de una rama."""
    path = CENSUS / f"{branch['nombre']}.bin"
    decided = path.with_suffix(f".{label}")
    r = subprocess.run([str(exe), str(sound), str(path), str(decided)], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{branch['nombre']}: el simulador no acaba: {r.stderr.strip()[:200]}")
    raw = np.fromfile(path, dtype=np.uint8).reshape(-1, 40)
    what = np.fromfile(decided, dtype=np.uint8)
    decided.unlink()
    irq = raw[:, 0:4].copy().view(">u4")[:, 0].astype(np.int64)
    code = raw[:, 9].astype(np.int64) << 8 | raw[:, 11]
    end = branch.get("clasificacion_desde") or branch["titulo_desde"]
    ticks = irq[(code == COUNTDOWN) & (irq >= branch["corte"]) & (irq < end)]
    if not len(ticks):
        return dict(rama=branch["nombre"], sin_cuenta_atras=True, por_orden={})
    by = collections.defaultdict(collections.Counter)
    inside = (irq >= ticks[0]) & (irq < end)
    for c, w in zip(code[inside].tolist(), what[inside].tolist()):
        if w in KINDS:
            by[c][KINDS[w]] += 1
    return dict(rama=branch["nombre"], desde=int(ticks[0]), hasta=int(end), por_orden={f"{c:04x}": dict(n) for c, n in sorted(by.items())})


def summary(rows: list) -> dict:
    total = collections.Counter()
    codes = collections.defaultdict(collections.Counter)
    for r in rows:
        for c, n in r["por_orden"].items():
            total.update(n)
            codes[c].update(n)
    always = {f"{c:04x}": dict(codes.get(f"{c:04x}", {}), ramas_donde_se_pide=sum(f"{c:04x}" in r["por_orden"] for r in rows),
                               ramas_donde_falta=sum("sin_muestra" in r["por_orden"].get(f"{c:04x}", {}) for r in rows)) for c in ALWAYS}
    missing = sorted(((c, n["sin_muestra"]) for c, n in codes.items() if n["sin_muestra"]), key=lambda x: -x[1])
    return dict({k: total[k] for k in KINDS.values()}, siempre_cargadas=always, sin_cuenta_atras=[r["rama"] for r in rows if r.get("sin_cuenta_atras")],
                sin_muestra_por_orden=dict(missing[:12]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sound", type=pathlib.Path, default=ROOT / "work" / "saturn" / "sonido" / "SOUND.BIN")
    ap.add_argument("--against", type=pathlib.Path)
    ap.add_argument("--build", default="f2-5-n900x")
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--only")
    ap.add_argument("--again", action="store_true")
    ap.add_argument("--result", type=pathlib.Path, default=ROOT / "work" / "sonido" / "perder.json")
    ap.add_argument("--gcc")
    a = ap.parse_args(argv)
    branches = []
    for f in sorted((ROOT / "work" / "vcheck").glob("pierde-*/resultado.json")):
        b = json.loads(f.read_text(encoding="utf-8"))
        if b.get("pierde") and (not a.only or b["nombre"] in a.only.split(",")):
            branches.append(b)
    if not branches:
        sys.exit("no hay partidas perdidas: tools/lose_census.py")
    start = time.time()
    CENSUS.mkdir(parents=True, exist_ok=True)
    branches.sort(key=lambda b: -b["hasta"])         # las largas primero
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        bad = [x for x in pool.map(lambda b: record(b, a.build, a.again), branches) if x]
    if bad:
        sys.exit("ramas que no se pueden repetir: " + "; ".join(bad[:5]))
    exe = sound_check.build_sim(sem_audit.find_gcc(a.gcc), ROOT / "work" / "host" / "sonido-perder")
    out = dict(ramas=len(branches))
    for label, sound in (("ahora", a.sound), ("antes", a.against)):
        if sound:
            with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
                rows = list(pool.map(lambda b: heard(exe, sound, b, label), branches))
            out[label] = dict(archivo=str(sound.resolve().relative_to(ROOT)).replace("\\", "/"), **summary(rows), por_rama=rows)
    now = out["ahora"]
    # Las dos de perder se piden en todas las ramas; a ninguna de las que van siempre cargadas le falta la muestra.
    ok = (not now["sin_cuenta_atras"] and all(not n["ramas_donde_falta"] for n in now["siempre_cargadas"].values())
          and all(now["siempre_cargadas"][f"{c:04x}"]["ramas_donde_se_pide"] == len(branches) for c in (COUNTDOWN, GAME_OVER)))
    out.update(veredicto="PASA" if ok else "NO PASA", segundos=round(time.time() - start))
    a.result.parent.mkdir(parents=True, exist_ok=True)
    a.result.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    for label in ("antes", "ahora"):
        if label in out:
            print(label, json.dumps({k: v for k, v in out[label].items() if k != "por_rama"}, ensure_ascii=False))
    print(f"SONIDO AL PERDER: {out['veredicto']} ({len(branches)} ramas, {out['segundos']} s)")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
