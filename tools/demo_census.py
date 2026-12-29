#!/usr/bin/env python3
"""La demostración, para el censo de casillas y de sonidos de sus paquetes (fase 4).

uso: demo_census.py [--configs en,es,pt,4p] [--build f2-5] [--loops 2] [--every 8] [--jobs 10]
     demo_census.py --packs work/saturn/gfx/PACKS.BIN (--saturn-build work/saturn/NOMBRE | --store A,B)
                    [--configs ...] [--label SUFIJO] [--build f2-5-n900x] [--coins 4] [--every 8] [--jobs 10]

La demostración tiene paquetes propios (runtime/bc_scene.h: claves D000 a D008) y es siempre la misma, así que se censa
entera: en los tres idiomas de la placa europea y con el ajuste de cuatro jugadores, sin MAME (tools/free_run.py, desde
el arranque y sin tocar nada). Los paquetes llevan además el título con el letrero de pulsar Start, que sale en
cualquiera de ellos cuando se echa una moneda: por cada grupo y cada ajuste se repite con una moneda en mitad del grupo
y, al final, Start (al pulsarlo cambia el contador de créditos, y el paquete de la partida tarda unas diez
interrupciones en llegar). Y dos veces más, con la moneda nada más empezar el grupo y justo antes de que acabe: al pasar
al título, la placa enseña durante una imagen un trozo del fondo que hubiera puesto ya, que puede ser el del grupo de
antes o el que tiene preparado del siguiente (medido con la moneda en unos 1.050 momentos de la vuelta).

Con --configs ja va en japonés (tools/lose_census.py, language), y lo que deja queda en work/vcheck-ja y en
work/census/sonido-ja: el japonés tiene sus paquetes.

Deja en work/vcheck/demo-AJUSTE y demo-AJUSTE-monedaN (y -monedaN-primera y -ultima): casillas.bin (lo recoge
tools/gfx_packs.py con los demás censos) y resultado.json; en work/census/sonido/demo-AJUSTE.bin, los sonidos que se
piden (tools/sound_packs.py hace con ellos las muestras de la demostración); y en work/vcheck/demo.json, el resumen.
PASA si ninguna pasada da una imagen distinta con prioridades que VDP2 sí puede dar, ni un control de capas raro, ni
un fallo, y si las claves pasan por los nueve grupos, por orden y en todas las vueltas.

Con --packs no censa: repite lo mismo con el escritor de pantalla de la consola y los paquetes de gráficos de verdad
(como tools/video_check.py --packs), con el almacén del disco que se diga, echando --coins monedas en cada grupo y
pulsando Start después de cada una. Deja los resultados en work/vcheck-bSUFIJO/demo-*. PASA si no falta ninguna casilla
ni hay ninguna imagen distinta, si solo se lee del disco donde se espera y si, de la moneda a la partida, la única
carga es la de la escena 0000.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import re
import struct
import subprocess
import sys
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from gfx_packs import FOLLOWERS  # noqa: E402
from lose_census import LOG, census_folder, language  # noqa: E402

PY = sys.executable
CONFIGS = ("en", "es", "pt", "4p", "ja")
DEMO = 0xD000
LOOP = 12600                                        # interrupciones de una vuelta, y un poco más
BEGIN = 1801                                        # la historia de la primera vuelta
COIN, START = 0x1000, 0x0100                        # jugador 1, en el puerto 804020 (a 0 mientras se aprieta)
COIN_WAIT = 400                                     # en el censo, de echar la moneda a pulsar Start
EDGE = 16                                           # y la última de un grupo, tantas interrupciones antes de que acabe
TITLE_WAIT = 24                                     # de echar la moneda a que ya esté el título (medido: 10)
MODE_WAIT = 60                                      # de pulsar Start a que empiece la partida (medido: 10)


def groups() -> int:
    """Cuántos grupos hay, de runtime/bc_scene.h: una sola fuente."""
    text = (ROOT / "runtime" / "bc_scene.h").read_text(encoding="utf-8")
    m = re.search(r"static const u8 from\[(\d+)\]", text)
    if not m or f"#define BC_DEMO 0x{DEMO:x}u" not in text:
        sys.exit("no encuentro los grupos de la demostración en runtime/bc_scene.h")
    return int(m.group(1)) + 1


def eeprom(config: str) -> list:
    path, rest = language(config)
    return (["--eeprom", path] if path else []) + rest


def buttons(path: pathlib.Path, presses: list) -> pathlib.Path:
    """Un guion con botones sueltos: (interrupción, bits del puerto 804020), seis interrupciones cada uno."""
    rec = [(0, 0xffff, 0xffff, 0xffff, 0)]
    for at, bits in presses:
        rec += [(at, 0xffff, 0xffff, 0xffff & ~bits, 0), (at + 6, 0xffff, 0xffff, 0xffff, 0)]
    path.write_bytes(b"".join(struct.pack(">IHHHH", *r) for r in rec) + b"\xff" * 12)
    return path


def run(build: str, tag: str, stop: int, rest: list) -> tuple[dict, dict]:
    cmd = [PY, "-B", str(ROOT / "tools" / "free_run.py"), "--build", build, "--stop", str(stop), "--tag", tag, "--show", "0",
           "--vcheck", str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin")]
    r = subprocess.run(cmd + rest, capture_output=True, text=True, errors="replace")
    out = ROOT / "work" / "free" / build / tag
    try:
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        lines = (out / "stderr.txt").read_text(encoding="utf-8", errors="replace").strip().splitlines()
        return result, json.loads(lines[-1]) if lines else {}
    except (OSError, ValueError):
        return dict(veredicto="sin resultado", fallo=(r.stdout + r.stderr)[-300:], codigo=r.returncode), {}


def spans(log: pathlib.Path) -> list:
    """(primera interrupción, última + 1, clave) de cada tramo con la misma clave."""
    a = np.fromfile(log, dtype=LOG)
    at = np.concatenate(([0], np.flatnonzero(np.diff(a["scene"].astype(np.int64))) + 1, [len(a)]))
    return [(int(a["irq"][s]), int(a["irq"][e - 1]) + 1, int(a["scene"][s])) for s, e in zip(at[:-1], at[1:])]


def order_ok(line: list, count: int) -> str:
    """Las claves de una pasada sin tocar nada: 0000 y, desde ahí, los grupos por orden y dando la vuelta."""
    keys = [k for _, _, k in line]
    if not keys or keys[0]:
        return "la primera escena no es la 0000"
    want = [DEMO + i % count for i in range(len(keys) - 1)]
    return "" if keys[1:] == want and len(keys) > count else f"claves fuera de orden: {[f'{k:04x}' for k in keys]}"


def clean(result: dict, video: dict) -> bool:
    return (result.get("codigo") == 0 and result.get("veredicto") == "termina" and video.get("comparadas", 0) > 0
            and not result.get("lecturas_del_rom_por_la_vista_que_no_esta") and not result.get("accesos_desconocidos_a_la_placa"))


def census(a, config: str, at: int | None, group: int | None, stop: int, where: str = "") -> dict:
    """Una pasada del censo: entera (at None) o con una moneda en la interrupción at, de ahí a stop. Con where
    ("-primera" o "-ultima") no se pulsa Start."""
    name = f"demo-{config}" + (f"-moneda{group}{where}" if at is not None else "")
    out = census_folder(config) / name
    out.mkdir(parents=True, exist_ok=True)
    for old in list(out.glob("*.ppm")) + [out / "casillas.bin"]:
        old.unlink(missing_ok=True)
    began = time.time()
    rest = eeprom(config) + ["--vcheck-every", str(a.every), "--vcheck-ppm", str(out), "--vcheck-tiles", str(out / "casillas.bin"),
                             "--vcheck-log", str(out / "apunte.bin")]
    if at is None:
        heard = ROOT / "work" / "census" / ("sonido-ja" if config == "ja" else "sonido")
        heard.mkdir(parents=True, exist_ok=True)
        rest += ["--sound-census", str(heard / f"{name}.bin")]
    else:
        rest += ["--script", str(buttons(out / "guion.bin", [(at, COIN)] + ([] if where else [(at + COIN_WAIT, START)]))),
                 "--vcheck-from", str(at)]
    result, video = run(a.build, name, stop, rest)
    line = spans(out / "apunte.bin") if result.get("codigo") == 0 else []
    keys = [k for _, _, k in line]
    if at is None:
        bad = order_ok(line, a.groups)
    elif where:
        bad = "" if keys == [DEMO + group] else f"con la moneda no se queda en su paquete: {[f'{k:04x}' for k in keys]}"
    else:
        bad = "" if keys == [DEMO + group, 0] and line[1][0] > at + COIN_WAIT else (
            f"con la moneda y Start no pasa de su paquete al de la partida: {[(s, f'{k:04x}') for s, _, k in line]}")
    ok = clean(result, video) and not bad and not video["distintas_con_prioridades_que_vdp2_si_da"] and not video["control_de_capas_raro"]
    row = dict(nombre=name, ajuste=config, moneda=at, grupo=group, veredicto="PASA" if ok else "FALLA", fallo=bad or result.get("fallo", ""),
               interrupciones=stop, tramos=[(s, e, f"{k:04x}") for s, e, k in line], segundos=round(time.time() - began, 1), video=video)
    if not ok:
        (out / "casillas.bin").unlink(missing_ok=True)          # una pasada que falla no entra en los paquetes
    (out / "resultado.json").write_text(json.dumps(row, indent=1, ensure_ascii=False), encoding="utf-8")
    return row


def expected(config: str, at: int | None, stop: int) -> tuple[int, int]:
    """(paquetes que se cargan, los que ya esperaban en memoria) en una pasada con los paquetes, según los tramos del
    censo: uno por cambio de clave y, si se echa una moneda y se pulsa Start, uno más, el de la escena 0000."""
    spent = json.loads((census_folder(config) / f"demo-{config}" / "resultado.json").read_text(encoding="utf-8"))["tramos"]
    keys = [int(k, 16) for s, _, k in spent if s < stop and (at is None or s <= at)] + ([0] if at is not None else [])
    waiting, held = set(), 0
    for key in keys:
        if key in waiting:
            held += 1
            waiting.discard(key)
        else:
            waiting = {key + n for n in range(1, FOLLOWERS.get(key, 0) + 1)}
    return len(keys), held


def play(a, config: str, at: int | None, group: int | None, stop: int) -> dict:
    """Una pasada con los paquetes: entera, o con moneda en at y Start 90 interrupciones después."""
    name = f"demo-{config}" + (f"-moneda{group}-{at}" if at is not None else "")
    out = ROOT / "work" / ("vcheck-b" + a.label) / name
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.ppm"):
        old.unlink()
    began = time.time()
    rest = eeprom(config) + ["--vcheck-every", str(a.every), "--vcheck-ppm", str(out), "--vcheck-packs", a.packs, "--vcheck-store", a.store]
    if at is not None:
        rest += ["--script", str(buttons(out / "guion.bin", [(at, COIN), (at + 90, START)]))]
    result, video = run(a.build, name + a.label, stop, rest)
    ok = clean(result, video) and not (video["distintas_sin_faltar_nada"] or video["distintas_recien_cargado_el_paquete"]
                                       or video["cambios_a_escena_sin_paquete"] or video["ordenes_raras_de_vdp1"]
                                       or video["faltas_de_fondo"] or video["faltas_de_objeto"] or video["casillas_sin_sitio_de_cache"])
    want = expected(config, at, stop)
    loads = (video.get("paquetes_cargados"), video.get("paquetes_que_esperaban_en_memoria"))
    bad = "" if loads == want else f"paquetes cargados y, de ellos, sin leer del disco: {loads}, y tenían que ser {want}"
    ok = ok and not bad
    row = dict(nombre=name, ajuste=config, moneda=at, grupo=group, veredicto="PASA" if ok else "FALLA", fallo=result.get("fallo") or bad,
               interrupciones=stop, segundos=round(time.time() - began, 1), video=video)
    (out / "resultado.json").write_text(json.dumps(row, indent=1, ensure_ascii=False), encoding="utf-8")
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--configs", default="en,es,pt,4p")
    ap.add_argument("--build")
    ap.add_argument("--loops", type=int, default=2)
    ap.add_argument("--every", type=int, default=8, help="se compara una imagen de cada tantas (las casillas se cuentan en todas)")
    ap.add_argument("--jobs", type=int, default=10)
    ap.add_argument("--packs")
    ap.add_argument("--store", help="con --packs: A,B, los bytes de los dos tramos del almacén de la consola que se imita")
    ap.add_argument("--saturn-build", type=pathlib.Path, help="con --packs: el almacén se toma del build.json de esta carpeta")
    ap.add_argument("--label", default="")
    ap.add_argument("--coins", type=int, default=4, help="con --packs: monedas repartidas por cada grupo")
    a = ap.parse_args(argv)
    configs = a.configs.split(",")
    if set(configs) - set(CONFIGS):
        sys.exit(f"--configs: {','.join(CONFIGS)}")
    a.groups = groups()
    a.build = a.build or ("f2-5-n900x" if a.packs else "f2-5")
    if a.packs and a.saturn_build:
        room = json.loads((a.saturn_build / "build.json").read_text(encoding="utf-8"))["almacen"]
        a.store = f"{room['ram_baja_bytes']},{room['cartucho_bytes']}"
    if a.packs and not a.store:
        sys.exit("--packs pide el tamaño del almacén: --store A,B o --saturn-build CARPETA")
    stop = BEGIN + a.loops * LOOP
    one = play if a.packs else census
    began = time.time()
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        whole = list(pool.map(lambda c: one(a, c, None, None, stop), configs))
        if a.packs:                                 # los tramos son los del censo
            for row in whole:
                row["tramos"] = json.loads((census_folder(row["ajuste"]) / row["nombre"] / "resultado.json").read_text(encoding="utf-8"))["tramos"]
        jobs = []
        for row in whole:
            for g in range(a.groups):
                mine = [(s, e) for s, e, k in row["tramos"] if int(k, 16) == DEMO + g and e < stop]
                if not mine:
                    continue
                s, e = mine[0]
                for i in range(a.coins if a.packs else 1):
                    at = s + (e - s) * (2 * i + 1) // (2 * a.coins if a.packs else 2)
                    jobs.append((row["ajuste"], at, g, at + (90 + MODE_WAIT + 300 if a.packs else COIN_WAIT + 20)))
                if not a.packs:
                    jobs += [(row["ajuste"], at, g, at + TITLE_WAIT, w) for at, w in ((s, "-primera"), (e - EDGE, "-ultima"))]
        coins = list(pool.map(lambda j: one(a, *j), jobs))
    rows = whole + coins
    summary = dict(veredicto="PASA" if all(r["veredicto"] == "PASA" for r in rows) else "FALLA", construccion=a.build, paquetes=a.packs,
                   almacen=a.store, una_de_cada=a.every, segundos=round(time.time() - began, 1), pasadas=len(rows),
                   fallan=[(r["nombre"], r["fallo"]) for r in rows if r["veredicto"] != "PASA"], vueltas=a.loops, resultados=rows)
    out = (ROOT / "work" / ("vcheck-b" + a.label) if a.packs else census_folder("ja" if configs == ["ja"] else None)) / "demo.json"
    out.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    for r in whole:
        v = r["video"]
        print(r["nombre"], r["veredicto"], r["segundos"], "s;", " ".join(f"{s}:{k}" for s, _, k in r["tramos"][:a.groups + 2]),
              f"; paquetes {v.get('paquetes_cargados')} (en memoria {v.get('paquetes_que_esperaban_en_memoria')}), faltas "
              f"{v.get('faltas_de_fondo')}+{v.get('faltas_de_objeto')}" if a.packs else "")
    print(json.dumps({k: v for k, v in summary.items() if k != "resultados"}, ensure_ascii=False))
    return 0 if summary["veredicto"] == "PASA" else 1


if __name__ == "__main__":
    sys.exit(main())
