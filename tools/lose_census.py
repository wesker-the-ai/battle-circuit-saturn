#!/usr/bin/env python3
"""Partidas que se pierden, para el censo de casillas de cada escena (fase 4).

uso: lose_census.py [--no-credits] [--bases f3-2p-s24,...] [--build f2-5] [--after 24000] [--min 600] [--title 400]
                    [--every 1] [--jobs 8] [--only ESCENA,ESCENA...] [--list]
     lose_census.py --again [--no-credits] [--every 1] [--jobs 8] [--bases ...] [--only ...]
     lose_census.py --packs work/saturn/gfx/PACKS.BIN (--saturn-build work/saturn/NOMBRE | --store A,B)
                    [--label SUFIJO] [--build f2-5-n900x] [--bases ...] [--only ...] [--every 1] [--jobs 8] [--judge]

Las partidas grabadas casi nunca se pierden, y lo que el juego enseña al perder (la cuenta atrás de continuar, el
diálogo de derrota y el fin de partida) hace falta en todas las escenas de juego: una casilla que el censo no ha
visto en una escena no va en su paquete. Esta herramienta lo censa sin MAME. Por cada grabación base y cada escena por
la que pasa, repite en el PC (tools/free_run.py) la partida de la grabación hasta un punto de esa escena y desde ahí
deja los mandos quietos: los jugadores caen, la cuenta atrás se agota y la partida se acaba. El título que viene detrás
va con la escena 0000 (runtime/bc_scene.h). Antes de tener esa regla salía con la zona 0 del nivel donde se había
perdido, y así está en los censos de las ramas con créditos que no se hayan repetido después con --again: lo que lleva
de más el paquete de esa zona no hace falta, pero tampoco estorba más que por el sitio que ocupa.

Por cada rama (una base y una escena):
  1. la línea de escenas de la base (qué escena hay en cada interrupción) sale de una pasada con --watch;
  2. el corte es la mitad del tramo seguido más largo de esa escena; si desde ahí no se pierde, a un cuarto y a
     tres cuartos, y después lo mismo en el segundo tramo más largo. Los tramos de menos de --min interrupciones
     no cuentan;
  3. una primera pasada con el apunte por imagen (--vcheck-log) busca el fin de partida: el primer tramo de 60
     imágenes o más sin ningún objeto en pantalla (el rótulo de fin de partida va en el fondo 1) con el título
     quieto detrás;
  4. la segunda pasada censa desde el corte hasta --title imágenes después de ese tramo, comparando una de cada
     --every imágenes con el modelo de la placa, como tools/video_check.py.
Deja en work/vcheck/pierde-BASE-ESCENA: guion.bin (las entradas), casillas.bin (lo recoge tools/gfx_packs.py con
los demás censos), resultado.json y la última imagen; y en work/vcheck/pierde.json, el resumen. Una rama que no
llega a perderse en --after interrupciones no deja censo.

SIN CRÉDITOS (--no-credits). Si al acabarse la cuenta atrás no queda ningún crédito, el juego no vuelve al título:
detrás del fin de partida enseña el título y la clasificación y sigue con la historia de la demostración. El título y
la clasificación van con la escena 0000 y la historia con los paquetes de la demostración (runtime/bc_scene.h: antes
de tener esa regla, con la escena del nivel 0 y la zona que hubiera). Para llegar al corte sin créditos se quitan del
guion las últimas monedas de antes del corte, tantas como créditos quedaban: la partida es la misma hasta ahí (se
comprueba con la línea de escenas) y solo cambia el contador. Si la cuenta no llega a cero se quitan más (una moneda
echada con el contador en su tope no suma). Con el ajuste de cuatro jugadores cada jugador tiene su contador y su
moneda, y se vacían los cuatro. El fin de partida es aquí el primer tramo sin objetos con la clasificación detrás, y se
censa hasta --title imágenes después de que empiece la primera demostración. Las ramas se llaman pierde-BASE-ESCENA-sc
y el resumen va a work/vcheck/pierde-sin-creditos.json.

Con --again vuelve a censar las ramas que ya están (su guion.bin, del corte al final), sin buscar otra vez el corte: es
lo que hace falta cuando cambia la clave de escena y no la partida.

PASA si en ninguna rama hay una imagen distinta con prioridades que VDP2 sí puede dar, un control de capas raro,
más casillas de objeto de las que caben en la lista, una lectura del ROM por la vista que la imagen única no
lleva, un acceso que la consola no vería o un fallo. Las ramas que no se pierden se cuentan aparte.

Con --packs repite las ramas que ya están censadas (su guion.bin, del corte al final) con el escritor de pantalla
de la consola y los paquetes de gráficos de verdad, como tools/video_check.py --packs, con el almacén de casillas
del disco que se diga: cuenta las casillas que faltan al perder. Deja los resultados en
work/vcheck-bSUFIJO/pierde-BASE-ESCENA y el resumen en work/vcheck-bSUFIJO/pierde.json. PASA si no hay ninguna
imagen distinta a la que no le falte ninguna casilla, ni recién cargado un paquete, ni escena sin paquete, ni
orden rara de VDP1, ni más de una de cada mil listas de objetos recortada entre todas las ramas, ni más de medio
segundo (30) en una sola: son cortas, y un momento de mucho jaleo pesa. Van las ramas de las dos clases, o con
--no-credits solo las que se pierden sin créditos. Las casillas que faltan se cuentan en todas las imágenes aunque
--every sea mayor que 1; las imágenes con alguna falta, solo entre las comparadas. Con --judge no repite nada: juzga
otra vez lo que hay en esa carpeta.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import shutil
import struct
import subprocess
import sys
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import free_run  # noqa: E402
import video_check  # noqa: E402

PY = sys.executable
# Las partidas base. f3-attract no es una partida, y f3-jp-s2 da en el PC la misma que f3-as-s2 (la ejecución
# libre no cambia el byte de región).
BASES = ("f3-2p-s24", "f3-4p-s23", "f3-1p-s11", "f3-2p-s12", "f3-2p-s14", "f3-es-s2", "f3-pt-s2", "f3-as-s2")
FRACTIONS = (0.5, 0.25, 0.75)
QUIET = 60                                          # imágenes sin objetos: el rótulo de fin de partida
LOG = np.dtype([("irq", "<u4"), ("scene", "<u2"), ("tiles", "<u2"), ("objects", "<u2"), ("bg1", "<u2")])
REC = np.dtype([("irq", ">u4"), ("p0", ">u2"), ("p1", ">u2"), ("p2", ">u2"), ("zero", ">u2")])    # un registro del guion
COINS = (12, 13, 14, 15)                            # la moneda de cada jugador, en el puerto 804020 (a 0 mientras entra)
# Nivel, zona y los créditos de cada jugador (en BCD). Con el ajuste de dos jugadores solo cuenta el primero, que
# suma las monedas de todos; con el de cuatro, cada jugador tiene el suyo.
WATCH = "ff5934,ff5d2e,ff5863,ff5865,ff5867,ff5869"
DEMO = 0xD0                                         # el byte alto de las claves de la demostración (runtime/bc_scene.h)


def run_free(build: str, tag: str, stop: int, script: pathlib.Path | None, capture: str | None, eeprom: str | None,
             rest: list) -> tuple[dict, dict]:
    """Una pasada de la ejecución libre: (su result.json, la línea de resumen del comprobador de vídeo)."""
    cmd = [PY, "-B", str(ROOT / "tools" / "free_run.py"), "--build", build, "--stop", str(stop), "--tag", tag, "--show", "0"]
    cmd += ["--script", str(script)] if script else ["--from-capture", capture]
    if eeprom:
        cmd += ["--eeprom", eeprom]
    r = subprocess.run(cmd + rest, capture_output=True, text=True, errors="replace")
    out = ROOT / "work" / "free" / build / tag
    try:
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        result = dict(veredicto="sin resultado", fallo=(r.stdout + r.stderr)[-300:], codigo=r.returncode)
    video = {}
    try:
        lines = (out / "stderr.txt").read_text(encoding="utf-8", errors="replace").strip().splitlines()
        video = json.loads(lines[-1]) if lines else {}
    except (OSError, ValueError):
        pass
    return result, video


def language(name: str | None) -> tuple[str | None, list]:
    """Cómo se pone un idioma en la ejecución libre: (su EEPROM, las opciones de bc_free). El japonés no está entre los de
    la placa europea: es el inglés con el byte de idioma del juego a 0 (runtime/bc_machine.h, m_language)."""
    if name in (None, "en"):
        return None, []
    if name == "ja":
        return None, ["--language", "0"]
    return str(ROOT / "work" / "nvram" / name / "eeprom"), []


FOUR = str(ROOT / "work" / "nvram" / "4p" / "eeprom")          # el ajuste de cuatro jugadores, en inglés


def census_folder(name: str | None) -> pathlib.Path:
    """Dónde queda el censo de un idioma. El japonés va aparte: tiene sus paquetes (tools/gfx_packs.py --japanese) y no
    cuenta para lo demás que se reparte por lo que sale en las partidas."""
    return ROOT / "work" / ("vcheck-ja" if name == "ja" else "vcheck")


def eeprom_of(base: str) -> str | None:
    run = ROOT / "work" / "mame" / base / "run.json"
    nv = json.loads(run.read_text(encoding="utf-8")).get("eeprom") if run.exists() else None
    return str(ROOT / "work" / "nvram" / nv / "eeprom") if nv else None


def watched(path: pathlib.Path) -> tuple[np.ndarray, np.ndarray]:
    """Lo que deja --watch con WATCH: la escena y los cuatro contadores de créditos en cada interrupción."""
    a = np.fromfile(path, dtype=np.uint8).reshape(-1, 6).astype(np.uint32)
    return a[:, 0] << 8 | a[:, 1], (a[:, 2:] >> 4) * 10 + (a[:, 2:] & 15)


def timeline(build: str, base: str) -> tuple[np.ndarray, np.ndarray]:
    """La escena (nivel * 256 + zona) y los créditos en cada interrupción de la partida base, en la ejecución libre."""
    length = video_check.LENGTHS[base]
    out = ROOT / "work" / "free" / build / f"pierde-linea-{base}"
    path = out / "linea6.bin"
    script = free_run.script_from_capture(base)
    if not path.exists() or path.stat().st_size != 6 * length or path.stat().st_mtime < script.stat().st_mtime:
        out.mkdir(parents=True, exist_ok=True)
        result, _ = run_free(build, out.name, length, None, base, None, ["--watch", WATCH, str(path)])
        if result.get("codigo") != 0 or path.stat().st_size != 6 * length:
            sys.exit(f"{base}: la pasada de la línea de escenas no ha terminado bien: {result.get('fallo') or result.get('veredicto')}")
    return watched(path)


def runs(line: np.ndarray) -> list:
    """Tramos seguidos de la misma escena: (escena, primera interrupción, interrupciones)."""
    edges = np.flatnonzero(np.diff(line)) + 1
    starts = np.concatenate(([0], edges))
    ends = np.concatenate((edges, [len(line)]))
    return [(int(line[s]), int(s), int(e - s)) for s, e in zip(starts, ends)]


def cut_script(base: str, at: int, out: pathlib.Path, drop=()) -> list:
    """Las entradas de la base hasta la interrupción at y, desde ahí, nada pulsado. drop: por cada contador de
    créditos, (los bits de sus monedas, cuántas de las últimas de antes del corte se quitan). Devuelve las que ha
    quitado de cada uno."""
    rec = np.frombuffer(free_run.script_from_capture(base).read_bytes(), dtype=REC)
    rec = rec[(rec["irq"] != 0xffffffff) & (rec["irq"] < at)].copy()
    gone = []
    for bits, count in drop:
        presses = []
        for bit in bits:
            down = ((rec["p2"] >> bit) & 1) == 0
            for first in np.flatnonzero(down & ~np.concatenate(([False], down[:-1]))):
                last = int(first)
                while last < len(rec) and down[last]:
                    last += 1
                presses.append((int(rec["irq"][first]), bit, int(first), last))
        last_ones = sorted(presses)[-count:] if count else []
        for _, bit, first, last in last_ones:
            rec["p2"][first:last] |= 1 << bit
        gone.append(len(last_ones))
    out.write_bytes(rec.tobytes() + struct.pack(">IHHHH", at, 0xffff, 0xffff, 0xffff, 0) + b"\xff" * 12)
    return gone


def find_end(log: np.ndarray, title: int):
    """(primera imagen sin objetos, primera imagen del título) del fin de partida, o None si no lo hay."""
    tiles = log["tiles"]
    quiet = np.flatnonzero(tiles == 0)
    if not len(quiet):
        return None
    breaks = np.flatnonzero(np.diff(quiet) > 1)
    starts = np.concatenate(([quiet[0]], quiet[breaks + 1]))
    ends = np.concatenate((quiet[breaks] + 1, [quiet[-1] + 1]))
    for s, e in zip(starts, ends):
        if e - s < QUIET or e + title > len(log):
            continue
        still = tiles[e + 100:e + title]             # el título, ya entero, no se mueve
        if still.min() == still.max() and still[0] > 0:
            return int(s), int(e)
    return None


def find_demo(log: np.ndarray):
    """Perdiendo sin créditos: (primera imagen sin objetos del fin de partida, primera del título y la clasificación,
    primera de la historia de la demostración que viene detrás), o None. El título sale con la escena 0000 y la historia
    con las claves de la demostración (runtime/bc_scene.h)."""
    tiles, scenes = log["tiles"], log["scene"]
    quiet = np.flatnonzero(tiles == 0)
    if not len(quiet):
        return None
    breaks = np.flatnonzero(np.diff(quiet) > 1)
    starts = np.concatenate(([quiet[0]], quiet[breaks + 1]))
    ends = np.concatenate((quiet[breaks] + 1, [quiet[-1] + 1]))
    for s, e in zip(starts, ends):
        if e - s < QUIET or e + 10 >= len(log) or int(scenes[e + 10]):
            continue
        demo = np.flatnonzero(scenes[e:] >> 8 == DEMO)
        if len(demo):
            return int(s), int(e), int(e + demo[0])
    return None


def branch(build: str, base: str, scene: int, spans: list, line: np.ndarray, credits: np.ndarray, a) -> dict:
    name = f"pierde-{base.removeprefix('f3-')}-{scene:04x}" + ("-sc" if a.no_credits else "")
    out = ROOT / "work" / "vcheck" / name
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    gfx = str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin")
    eeprom = eeprom_of(base)
    info = dict(nombre=name, base=base, escena=f"{scene:04x}", tramos=[list(s) for s in spans], pierde=False, cortes_probados=[],
                sin_creditos=bool(a.no_credits))
    began = time.time()
    for at in [start + int(length * fraction) for start, length in spans for fraction in FRACTIONS]:
        info["cortes_probados"].append(at)
        script = out / "guion.bin"
        log_path = out / "apunte.bin"
        # Un solo contador para las monedas de todos (ajuste de dos jugadores) o uno por jugador (el de cuatro).
        groups = [COINS] if not credits[:, 1:].any() else [(bit,) for bit in COINS]
        drop = [int(credits[at - 1, k]) for k in range(len(groups))] if a.no_credits else []
        while True:                                 # sin créditos: hasta que en el corte no quede ninguno
            gone = cut_script(base, at, script, list(zip(groups, drop)))
            result, _ = run_free(build, name, at + a.after, script, None, eeprom,
                                 ["--vcheck", gfx, "--vcheck-every", "1000000", "--vcheck-from", str(at), "--vcheck-ppm", str(out),
                                  "--vcheck-log", str(log_path), "--watch", WATCH, str(out / "linea.bin")])
            if result.get("codigo") != 0 or not a.no_credits:
                break
            now_line, now_credits = watched(out / "linea.bin")
            left = [int(now_credits[at - 1, k]) for k in range(len(groups))]
            info.update(creditos_en_la_base=[int(credits[at - 1, k]) for k in range(len(groups))], monedas_quitadas=gone,
                        creditos_en_el_corte=left, misma_partida_hasta_el_corte=bool((now_line[:at] == line[:at]).all()))
            more = [k for k in range(len(groups)) if left[k] and gone[k] == drop[k]]    # si no, ya no quedan monedas que quitar
            if not more:
                break
            for k in more:
                drop[k] += left[k]
        if result.get("codigo") != 0:
            info.update(fallo=result.get("fallo") or result.get("veredicto") or "la ejecución libre no ha terminado bien")
            break
        if a.no_credits and any(info["creditos_en_el_corte"]):
            continue
        log = np.fromfile(log_path, dtype=LOG)
        if a.no_credits:
            end = find_demo(log)
            if end is None:
                continue
            quiet, ranking_at, title_at = (int(log["irq"][i]) for i in end)
            lost_in = int(log["scene"][end[0]])
            info.update(clasificacion_desde=ranking_at, escena_donde_se_pierde=f"{lost_in:04x}",
                        escena_de_la_clasificacion=f"{int(log['scene'][log['irq'] == ranking_at + 10][0]):04x}")
        else:
            end = find_end(log, a.title)
            if end is None:
                continue
            quiet, title_at = (int(log["irq"][i]) for i in end)
        stop = title_at + a.title
        if stop > at + a.after:
            continue
        result, video = run_free(build, name, stop, script, None, eeprom,
                                 ["--vcheck", gfx, "--vcheck-every", str(a.every), "--vcheck-from", str(at), "--vcheck-ppm", str(out),
                                  "--vcheck-tiles", str(out / "casillas.bin"), "--vcheck-show", str(stop - 1)])
        last = log[log["irq"] == stop - 1][0]
        info.update(pierde=True, corte=at, sin_objetos_desde=quiet, titulo_desde=title_at, hasta=stop,
                    escena_al_final=f"{int(last['scene']):04x}", objetos_del_titulo=int(last["tiles"]),
                    imagenes=video.get("imagenes"), comparadas=video.get("comparadas"), distintas=video.get("distintas"),
                    distintas_con_prioridades_que_vdp2_si_da=video.get("distintas_con_prioridades_que_vdp2_si_da"),
                    distintas_con_prioridades_que_vdp2_no_da_igual=video.get("distintas_con_prioridades_que_vdp2_no_da_igual"),
                    control_de_capas_raro=video.get("control_de_capas_raro"),
                    imagenes_con_mas_de_1024_casillas_de_objeto=video.get("imagenes_con_mas_de_1024_casillas_de_objeto"),
                    escenas=video.get("escenas"), codigo=result.get("codigo"), fallo=result.get("fallo", ""),
                    lecturas_del_rom_por_la_vista_que_no_esta=result.get("lecturas_del_rom_por_la_vista_que_no_esta"),
                    accesos_por_registro_que_necesitan_el_modelo=result.get("accesos_por_registro_que_necesitan_el_modelo"),
                    accesos_desconocidos_a_la_placa=result.get("accesos_desconocidos_a_la_placa"))
        break
    if not info["pierde"]:
        for extra in ("casillas.bin",):             # sin fin de partida no hay censo
            (out / extra).unlink(missing_ok=True)
    (out / "linea.bin").unlink(missing_ok=True)
    info["segundos"] = round(time.time() - began, 1)
    (out / "resultado.json").write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
    return info


def again(build: str, info: dict, every: int) -> dict:
    """El censo de una rama que ya está, otra vez: la misma partida, con las claves de escena de ahora."""
    name = info["nombre"]
    out = ROOT / "work" / "vcheck" / name
    began = time.time()
    fresh, log_path = out / "casillas-nuevas.bin", out / "apunte-nuevo.bin"
    result, video = run_free(build, name, info["hasta"], out / "guion.bin", None, eeprom_of(info["base"]),
                             ["--vcheck", str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin"), "--vcheck-every", str(every),
                              "--vcheck-from", str(info["corte"]), "--vcheck-ppm", str(out), "--vcheck-tiles", str(fresh),
                              "--vcheck-log", str(log_path)])
    if result.get("codigo") != 0 or video.get("imagenes") != info["imagenes"]:
        fresh.unlink(missing_ok=True)
        log_path.unlink(missing_ok=True)
        info["fallo"] = result.get("fallo") or result.get("veredicto") or "al repetirla no sale igual"
        return info
    log = np.fromfile(log_path, dtype=LOG)
    log_path.unlink()
    fresh.replace(out / "casillas.bin")
    info.update(escenas=video.get("escenas"), escena_al_final=f"{int(log['scene'][-1]):04x}", comparadas=video.get("comparadas"),
                distintas=video.get("distintas"),
                distintas_con_prioridades_que_vdp2_si_da=video.get("distintas_con_prioridades_que_vdp2_si_da"),
                distintas_con_prioridades_que_vdp2_no_da_igual=video.get("distintas_con_prioridades_que_vdp2_no_da_igual"),
                segundos=round(time.time() - began, 1))
    if info.get("sin_creditos"):
        info["escena_de_la_clasificacion"] = f"{int(log['scene'][log['irq'] == info['clasificacion_desde'] + 10][0]):04x}"
    (out / "resultado.json").write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
    return info


def passes(row: dict) -> bool:
    video = row["video"]
    return bool(video) and row["ejecucion_libre"] == "termina" and row["codigo"] == 0 \
        and not video["distintas_sin_faltar_nada"] and not video["distintas_recien_cargado_el_paquete"] \
        and not video["cambios_a_escena_sin_paquete"] and not video["ordenes_raras_de_vdp1"] and video["listas_recortadas"] <= 30


def replay(build: str, info: dict, packs: str, store: str, every: int, label: str, judge: bool = False) -> dict:
    """Una rama ya censada, del corte al final, con los paquetes de gráficos y el almacén de un disco."""
    name = info["nombre"]
    out = ROOT / "work" / ("vcheck-b" + label) / name
    if judge:
        row = json.loads((out / "resultado.json").read_text(encoding="utf-8"))
        row["veredicto"] = "PASA" if passes(row) else "FALLA"
        return row
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.ppm"):
        old.unlink()
    began = time.time()
    result, _ = run_free(build, f"{name}-b{label}", info["hasta"], ROOT / "work" / "vcheck" / name / "guion.bin", None,
                         eeprom_of(info["base"]),
                         ["--vcheck", str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin"), "--vcheck-every", str(every),
                          "--vcheck-from", str(info["corte"]), "--vcheck-ppm", str(out), "--vcheck-packs", packs,
                          "--vcheck-store", store])
    video = None
    try:
        for line in (ROOT / "work" / "free" / build / f"{name}-b{label}" / "stderr.txt").read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith('{"imagenes"'):
                video = json.loads(line)
    except OSError:
        pass
    row = dict(nombre=name, base=info["base"], escena=info["escena"], veredicto="FALLA",
               ejecucion_libre=result.get("veredicto"), fallo=result.get("fallo", ""), codigo=result.get("codigo"),
               segundos=round(time.time() - began, 1), video=video)
    row["veredicto"] = "PASA" if passes(row) else "FALLA"
    (out / "resultado.json").write_text(json.dumps(row, indent=1, ensure_ascii=False), encoding="utf-8")
    return row


def replay_all(a) -> int:
    store = a.store
    if a.saturn_build:
        room = json.loads((a.saturn_build / "build.json").read_text(encoding="utf-8"))["almacen"]
        store = f"{room['ram_baja_bytes']},{room['cartucho_bytes']}"
    if not store:
        sys.exit("--packs pide el tamaño del almacén: --store A,B o --saturn-build CARPETA")
    bases = a.bases.split(",")
    only = {f"{int(x, 16):04x}" for x in a.only.split(",")} if a.only else None
    infos = []
    for path in sorted((ROOT / "work" / "vcheck").glob("pierde-*/resultado.json")):
        info = json.loads(path.read_text(encoding="utf-8"))
        if (info.get("pierde") and info["base"] in bases and (only is None or info["escena"] in only)
                and (info.get("sin_creditos") or not a.no_credits)):
            infos.append(info)
    if not infos:
        sys.exit("no hay ramas censadas: tools/lose_census.py sin --packs")
    began = time.time()
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(lambda i: replay(a.build, i, a.packs, store, a.every, a.label, a.judge), infos))
    keys = ("imagenes", "comparadas", "distintas", "distintas_sin_faltar_nada",
            "distintas_sin_faltar_nada_con_prioridades_que_vdp2_no_da_igual", "distintas_con_casillas_que_faltan",
            "distintas_recien_cargado_el_paquete", "imagenes_con_casillas_que_faltan", "faltas_de_fondo", "faltas_de_objeto",
            "imagenes_con_fondos_parecidos", "distintas_por_los_fondos_parecidos", "puntos_distintos_en_esas",
            "objetos_recortados", "listas_recortadas", "objetos_en_lista", "paquetes_cargados", "cambios_a_escena_sin_paquete", "ordenes_raras_de_vdp1",
            "casillas_subidas_del_almacen", "casillas_sin_sitio_de_cache")
    sums = {k: sum(r["video"][k] for r in rows if r["video"]) for k in keys}
    ok = all(r["veredicto"] == "PASA" for r in rows) and sums["listas_recortadas"] * 1000 <= sums["imagenes"]
    total = dict(veredicto="PASA" if ok else "FALLA", ramas=len(rows),
                 construccion=a.build, una_de_cada=a.every, paquetes=a.packs, almacen=store, **sums,
                 ramas_con_alguna_falta_de_objeto=sum(1 for r in rows if r["video"] and r["video"]["faltas_de_objeto"]),
                 segundos=round(time.time() - began), ramas_detalle=rows)
    (ROOT / "work" / ("vcheck-b" + a.label) / "pierde.json").write_text(json.dumps(total, indent=1, ensure_ascii=False), encoding="utf-8")
    for r in rows:
        v = r["video"] or {}
        print(f"{r['nombre']:24} {r['veredicto']:5} comparadas {v.get('comparadas', 0):6} sin faltar nada {v.get('distintas_sin_faltar_nada', 0)} "
              f"con faltas {v.get('imagenes_con_casillas_que_faltan', 0):6} faltas fondo {v.get('faltas_de_fondo', 0):5} "
              f"objeto {v.get('faltas_de_objeto', 0):7} de {v.get('objetos_en_lista', 0):8}  {r['segundos']} s"
              + (f"  <-- {r['fallo'] or r['ejecucion_libre']}" if r["veredicto"] != "PASA" else ""))
    print(json.dumps({k: v for k, v in total.items() if k != "ramas_detalle"}, ensure_ascii=False))
    print("PIERDE, CON LOS PAQUETES: " + total["veredicto"])
    return 0 if total["veredicto"] == "PASA" else 1


def bad(info: dict) -> str:
    if info.get("fallo"):
        return str(info["fallo"])
    if not info["pierde"]:
        return ""
    if info.get("codigo") != 0:
        return "la ejecución libre ha visto algo que la consola no vería"
    for key in ("distintas_con_prioridades_que_vdp2_si_da", "control_de_capas_raro", "imagenes_con_mas_de_1024_casillas_de_objeto",
                "lecturas_del_rom_por_la_vista_que_no_esta", "accesos_por_registro_que_necesitan_el_modelo",
                "accesos_desconocidos_a_la_placa"):
        if info.get(key) != 0:
            return f"{key}: {info.get(key)}"
    return ""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bases", default=",".join(BASES))
    ap.add_argument("--build", default="f2-5")
    ap.add_argument("--after", type=int, default=24000, help="interrupciones que se esperan al fin de partida desde el corte")
    ap.add_argument("--min", type=int, default=600, help="un tramo de escena más corto no se usa")
    ap.add_argument("--title", type=int, default=400, help="imágenes de título que se censan detrás del fin de partida")
    ap.add_argument("--every", type=int, default=1, help="se compara con el modelo de la placa una imagen de cada tantas")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--only", help="solo estas escenas (hex, con comas)")
    ap.add_argument("--list", action="store_true", help="solo dice las ramas que haría")
    ap.add_argument("--again", action="store_true", help="vuelve a censar las ramas que ya están, sin buscar el corte")
    ap.add_argument("--no-credits", action="store_true", help="las ramas se pierden sin créditos (ramas pierde-...-sc)")
    ap.add_argument("--packs", help="PACKS.BIN: repite las ramas censadas con los paquetes de gráficos")
    ap.add_argument("--store", help="con --packs: A,B, los bytes de los dos tramos del almacén de la consola que se imita")
    ap.add_argument("--saturn-build", type=pathlib.Path, help="con --packs: el almacén se toma del build.json de esta carpeta")
    ap.add_argument("--label", default="", help="con --packs: sufijo de la carpeta de resultados (work/vcheck-bSUFIJO)")
    ap.add_argument("--judge", action="store_true", help="con --packs: no repite nada, juzga lo que ya hay en esa carpeta")
    a = ap.parse_args(argv)
    if a.packs:
        return replay_all(a)
    bases = a.bases.split(",")
    only = {int(x, 16) for x in a.only.split(",")} if a.only else None
    began = time.time()
    plan, lines = [], {}
    if not a.again:
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            lines = dict(zip(bases, pool.map(lambda b: timeline(a.build, b), bases)))
    for base in lines:
        spans: dict[int, list] = {}
        for scene, start, length in runs(lines[base][0]):
            if length >= a.min:
                spans.setdefault(scene, []).append((start, length))
        for scene in sorted(spans):                 # los dos tramos más largos de cada escena, el mayor primero
            if only is None or scene in only:
                plan.append((base, scene, sorted(spans[scene], key=lambda s: -s[1])[:2]))
    if a.list:
        for base, scene, spans_of in plan:
            print(f"{base} {scene:04x}: " + "; ".join(f"tramo de {length} desde la {start}" for start, length in spans_of))
        print(len(plan), "ramas")
        return 0
    if a.again:
        old = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((ROOT / "work" / "vcheck").glob("pierde-*/resultado.json"))]
        old = [i for i in old if i.get("pierde") and bool(i.get("sin_creditos")) == bool(a.no_credits) and i["base"] in bases
               and (only is None or int(i["escena"], 16) in only)]
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            infos = list(pool.map(lambda i: again(a.build, i, a.every), old))
    else:
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            infos = list(pool.map(lambda p: branch(a.build, *p, *lines[p[0]], a), plan))
    ran = infos
    known = {i["nombre"]: i for i in ran}          # el resumen cuenta también las ramas de pasadas anteriores
    for path in sorted((ROOT / "work" / "vcheck").glob("pierde-*/resultado.json")):
        i = json.loads(path.read_text(encoding="utf-8"))
        if bool(i.get("sin_creditos")) == bool(a.no_credits) and i["base"] in bases:
            known.setdefault(i["nombre"], i)
    infos = [known[n] for n in sorted(known)]
    failures = [(i["nombre"], bad(i)) for i in infos if bad(i)]
    lost = [i for i in infos if i["pierde"]]
    summary = dict(
        veredicto="PASA" if not failures else "NO PASA", ramas=len(infos), se_pierden=len(lost),
        no_se_pierden=[i["nombre"] for i in infos if not i["pierde"] and not i.get("fallo")],
        fallos=[dict(rama=n, que=w) for n, w in failures],
        imagenes_censadas=sum(i["imagenes"] or 0 for i in lost), comparadas=sum(i["comparadas"] or 0 for i in lost),
        distintas=sum(i["distintas"] or 0 for i in lost),
        distintas_con_prioridades_que_vdp2_no_da_igual=sum(i["distintas_con_prioridades_que_vdp2_no_da_igual"] or 0 for i in lost),
        escenas_con_alguna_rama=sorted({i["escena"] for i in lost}),
        finales_fuera_de_la_zona_0=[i["nombre"] for i in lost if not i["escena_al_final"].endswith("00")],
        opciones=dict(bases=bases, construccion=a.build, espera=a.after, tramo_minimo=a.min, titulo=a.title, una_de_cada=a.every,
                      sin_creditos=bool(a.no_credits)),
        segundos=round(time.time() - began), ramas_detalle=infos)
    if a.no_credits:
        del summary["finales_fuera_de_la_zona_0"]
        summary.update(
            escenas_de_la_clasificacion=sorted({i["escena_de_la_clasificacion"] for i in lost}),
            se_quedan_con_creditos=[i["nombre"] for i in infos if any(i.get("creditos_en_el_corte") or [])],
            otra_partida_antes_del_corte=[i["nombre"] for i in infos if i.get("misma_partida_hasta_el_corte") is False])
    (ROOT / "work" / "vcheck" / ("pierde-sin-creditos.json" if a.no_credits else "pierde.json")).write_text(
        json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    for i in ran:
        if i["pierde"]:
            print(f"{i['nombre']}: corte en la {i['corte']}, fin de partida en la {i['sin_objetos_desde']}, "
                  + (f"clasificación en la {i['clasificacion_desde']} con la escena {i['escena_de_la_clasificacion']} y demostración "
                     f"en la {i['titulo_desde']}" if a.no_credits else f"título en la {i['titulo_desde']} con la escena {i['escena_al_final']}")
                  + f"; {i['imagenes']} imágenes, {i['distintas']} distintas"
                  + (f"  <-- {bad(i)}" if bad(i) else ""))
        else:
            print(f"{i['nombre']}: " + (f"FALLO: {i['fallo']}" if i.get("fallo") else f"no se pierde (cortes {i['cortes_probados']})"))
    print(json.dumps({k: v for k, v in summary.items() if k != "ramas_detalle"}, ensure_ascii=False))
    print("PIERDE: " + summary["veredicto"])
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
