#!/usr/bin/env python3
"""Censo de casillas de partidas al azar en el PC, sin MAME, con el personaje de cada jugador elegido a propósito.

uso: play_census.py [--games LISTA] [--seeds S,S...] [--language es|pt|ja] [--pauses P] [--stop N] [--every N]
                    [--build f2-5-n900x] [--jobs N] [--show N,N...] [--out-prefix azar] [--sounds CARPETA]
     play_census.py --packs work/saturn/gfx/PACKS.BIN (--saturn-build work/saturn/NOMBRE | --store A,B) [--label=-X]
                    [--games ...]           (juega con los paquetes puestos: cuenta lo que falta y no censa nada)
     play_census.py --resume PARTIDA,PARTIDA... --level L [--more N] --seeds S,S... [--pauses P]
                    (repite esas partidas hasta que entran en el nivel L y desde ahí sigue con otras semillas)
     play_census.py --again [--only PARTIDA,...] [--language ja] [--jobs N]     (vuelve a censar las que ya hay)
     play_census.py --route RUTA --games UNA --seeds UNA --stop N     (la misma partida, como ruta para MAME)

Los paquetes de gráficos (tools/gfx_packs.py) llevan lo que el censo ha visto en cada escena, y las grabaciones de
MAME son pocas y largas de hacer: en ellas Alien Green no sale en el nivel 1, y su paquete no lo llevaba. Aquí el
juego traducido corre solo en el PC (tools/free_run.py) con entradas al azar, las mismas de tools/route_fuzz.py
(que tira hacia la derecha, machaca el golpe y mete moneda y empezar cada 900 imágenes para continuar), y el
comprobador de vídeo apunta en cuántas imágenes sale cada casilla en cada escena. La ejecución libre hace lo mismo
que la placa en las grabaciones de MAME (tools/phase3_gate.py); lo que estas partidas ejecutan de más no está
contrastado con ella, así que aquí se exige lo que se puede: ninguna imagen distinta del modelo de la placa (salvo las
que piden un orden de capas que VDP2 no puede dar: una suelta en el fundido de entrada con dos jugadores), ninguna
lectura del ROM por la vista que la imagen única no lleva y ningún acceso a la placa que no se conozca.

LISTA, con comas: los personajes de cada jugador por su inicial en inglés (b Cyber Blue, y Yellow Iris, g Alien
Green, o Pink Ostrich, s Captain Silver). "g" es una partida de un jugador con Alien Green; "go", una de dos, con
Alien Green y Pink Ostrich. Al continuar, el personaje lo eligen las entradas al azar. Por omisión, las cinco de uno
y las diez de dos. Con tres o cuatro letras juegan tres o cuatro, con el ajuste de la recreativa para cuatro mandos
(work/nvram/4p/eeprom). Cada partida deja work/vcheck/azar-PERSONAJES-sSEMILLA/{guion.bin,casillas.bin,resultado.json}.
--pauses P hace que cada jugador esté quieto, sin tocar nada, el P % del tiempo, a ratos de uno a cinco segundos (las
partidas se llaman entonces azar-pP-...). Sin eso no sueltan el mando casi nunca, y los fotogramas de estar quieto,
que en una partida de verdad se ven mucho, casi no entraban en el censo: Alien Green, quieto en el nivel 1, se veía a
ratos y a ratos no.

--language es o pt juega con la EEPROM de ese idioma (work/nvram/IDIOMA/eeprom; las partidas se llaman
azar-IDIOMA-PERSONAJES-sSEMILLA): los diálogos llevan letras que en inglés no salen nunca, y las grabaciones de MAME
en español y en portugués solo llegan al nivel 3. Con ja se juega en japonés, que no está en la EEPROM (tools/lose_census.py,
language), y el censo queda en work/vcheck-ja: el japonés tiene sus paquetes.

Con --packs la misma partida va por el escritor de pantalla de la consola con los paquetes de verdad y el almacén de
ese disco: con semillas que no están en el censo, dice lo que le faltará a una partida que los paquetes no han visto.
Deja work/vcheck-bETIQUETA/azar.json y no escribe casillas.bin.

Con --resume no empieza de cero: repite cada PARTIDA (una de las de aquí, por su nombre, o una grabación de MAME) hasta
que entra en el nivel L y desde ahí juega --more interrupciones más con otra semilla, con dos jugadores. Solo se censa
desde ahí. Es para los últimos niveles, a los que jugando al azar casi ninguna llega. Se llaman azar-nL-PARTIDA-sSEMILLA.

--again repite cada partida del censo con su guion guardado y vuelve a contar sus casillas: hace falta si cambia la regla
que dice la escena (runtime/bc_scene.h). Comprueba que la partida es la misma (la suma final de la ejecución).

--sounds CARPETA deja además en ella las órdenes de sonido de cada partida (el censo de tools/host/bc_free.c).

--every N compara con el modelo de la placa una imagen de cada N (el censo cuenta siempre todas). Con --show se pintan
además esas interrupciones, para ver quién juega.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import itertools
import json
import pathlib
import random
import struct
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import route_fuzz  # noqa: E402
import free_run  # noqa: E402
from lose_census import FOUR, REC, census_folder, eeprom_of, language, run_free, runs, watched, WATCH  # noqa: E402
import numpy as np  # noqa: E402

NAMES = {"b": "Cyber Blue", "y": "Yellow Iris", "g": "Alien Green", "o": "Pink Ostrich", "s": "Captain Silver"}
# Veces que hay que pulsar derecha en la pantalla de elegir, desde donde empieza cada jugador.
RIGHTS = ({"b": 0, "y": 1, "g": 2, "o": 3, "s": 4}, {"s": 0, "b": 1, "y": 2, "g": 3, "o": 4},
          {"y": 0, "g": 1, "o": 2, "s": 3, "b": 4}, {"o": 0, "s": 1, "b": 2, "y": 3, "g": 4})
RIGHT, LEFT, DOWN, UP, HIT, JUMP = 0x01, 0x02, 0x04, 0x08, 0x10, 0x20      # en el byte de cada jugador de 804000
KEY = {"Right": RIGHT, "Left": LEFT, "Down": DOWN, "Up": UP}
JOIN = 641                      # interrupción de la primera moneda
CHOOSE = 780                    # la pantalla de elegir ya atiende a los mandos
PLAY = 960                      # y desde aquí, al azar
LATER = 120                     # con tres o cuatro, elegir y jugar empiezan tantas después: el último tarda más en entrar


def inputs(players: str, seed: int, stop: int, pauses: int = 0) -> tuple[list, list]:
    """Las entradas de cada interrupción (lo pulsado, a 1): el byte de cada jugador de 804000 y la palabra de monedas
    y empezar de 804020. Primero, moneda, empezar y el personaje de cada uno; después, al azar, con cada jugador quieto
    el pauses % del tiempo."""
    rng = random.Random(seed)
    pads = [[0] * (stop + 1) for _ in players]
    ports = [0] * (stop + 1)
    later = LATER if len(players) > 2 else 0
    choose, play = CHOOSE + later, PLAY + later

    def hold(row, bits, start, length):
        for f in range(start, min(start + length, stop + 1)):
            row[f] |= bits

    for p, who in enumerate(players):
        first = f = JOIN + 45 * p
        while f <= stop:
            hold(ports, 0x1000 << p, f, 6)
            hold(ports, 0x0100 << p, f + 40, 6)
            f += 900 if f > first else 1500
        for i in range(RIGHTS[p][who]):
            hold(pads[p], RIGHT, choose + 14 * i, 4)
        hold(pads[p], HIT, choose + 100 + 20 * p, 6)
        f = play
        while f <= stop:                             # movimiento
            n = rng.randint(10, 50)
            for d in route_fuzz.pick(rng, route_fuzz.DIRS):
                hold(pads[p], KEY[d], f, n)
            f += n
        f = play
        while f <= stop:                             # botones
            n = rng.randint(20, 120)
            mode = route_fuzz.pick(rng, route_fuzz.MODES)
            for k in range(f, min(f + n, stop + 1)):
                t = k - f
                if mode == "mash1" and t % 6 < 3 or mode == "hold1":
                    pads[p][k] |= HIT
                elif mode == "mash12" and t % 8 < 4:
                    pads[p][k] |= HIT | JUMP
                elif mode == "jump" and t % 40 < 4:
                    pads[p][k] |= JUMP
                elif mode == "jump" and 10 <= t % 40 < 14:
                    pads[p][k] |= HIT
                elif mode == "dash" and t % 12 in (0, 1, 2, 6, 7, 8) and not pads[p][k] & LEFT:
                    pads[p][k] |= RIGHT
            f += n
        if pauses:
            still = random.Random(f"{seed} {p} quieto")      # aparte: sin pausas la partida es la de siempre
            around = 180 * (100 - pauses) / pauses           # lo que juega, de media, entre pausas de 180 imágenes
            f = play + still.randint(0, int(around))
            while f <= stop:
                n = still.randint(60, 300)
                for k in range(f, min(f + n, stop + 1)):
                    pads[p][k] = 0
                f += n + still.randint(int(around * 0.4), int(around * 1.6))
    return pads, ports


def script(players: str, seed: int, stop: int, out: pathlib.Path, pauses: int = 0, before: bytes = b"", at: int = 0) -> None:
    """El guion de entradas de la ejecución libre (tools/free_run.py --script). before: los registros de otra partida
    hasta la interrupción at, desde la que manda esta."""
    pads, ports = inputs(players, seed, stop, pauses)
    records, last = [before], None
    for f in range(at, stop + 1):
        both = 0
        for p, row in enumerate(pads):
            both |= row[f] << (8 * p)
        now = (0xffff & ~both, 0xffff & ~(both >> 16), 0xffff & ~ports[f])
        if now != last:
            records.append(struct.pack(">IHHHH", f, *now, 0))
            last = now
    out.write_bytes(b"".join(records) + b"\xff" * 12)


def route(players: str, seed: int, stop: int, out: pathlib.Path, pauses: int = 0) -> None:
    """La misma partida como ruta de MAME (tools/golden3_run.py --route). La interrupción N es la imagen N + 59; la
    partida que sale no es la misma que en el PC, porque la placa se salta imágenes cuando no le da tiempo."""
    sys.path.insert(0, str(ROOT / "cps2saturn" / "tools"))
    import cfg
    names = {name: i for i, (_, name) in enumerate(cfg.get(cfg.load(str(ROOT / "configs" / "batcir.yaml")), "inputs.route_bits"))}
    pads, ports = inputs(players, seed, stop, pauses)
    keys = dict(KEY, **{"Button 1": HIT, "Button 2": JUMP})
    lines, last = [], 0
    for f in range(stop + 1):
        word = 0
        for p in range(len(players)):
            for key, bit in keys.items():
                if pads[p][f] & bit:
                    word |= 1 << names[f"P{p + 1} {key}"]
            if ports[f] & 0x1000 << p:
                word |= 1 << names[f"Coin {p + 1}"]
            if ports[f] & 0x0100 << p:
                word |= 1 << names[f"{p + 1} Player{'s' if p else ''} Start"]
        if word != last:
            lines.append(f"{f + 59} {word}")
            last = word
    out.write_text("\n".join(lines) + f"\nlast {stop + 60}\n", encoding="ascii")


def entry(a, base: str) -> dict:
    """La partida que se va a seguir: sus entradas, su EEPROM y la interrupción en la que entra en el nivel a.level."""
    folder = ROOT / "work" / "vcheck" / base
    if (folder / "guion.bin").exists():
        path = folder / "guion.bin"
        info = json.loads((folder / "resultado.json").read_text(encoding="utf-8"))
        lang, length = info.get("idioma", "en"), info["interrupciones"]
        eeprom = FOUR if len(info.get("jugadores", "")) > 2 else language(lang)[0]
    else:
        import video_check
        path, eeprom, length = free_run.script_from_capture(base), eeprom_of(base), video_check.LENGTHS[base]
    out = ROOT / "work" / "free" / a.build / f"linea-{base}"
    out.mkdir(parents=True, exist_ok=True)
    line = out / "linea6.bin"
    result, _ = run_free(a.build, out.name, length, path, None, eeprom, ["--watch", WATCH, str(line)])
    if result.get("codigo") != 0 or line.stat().st_size != 6 * length:
        sys.exit(f"{base}: la pasada que busca el nivel no ha terminado bien: {result.get('fallo') or result.get('veredicto')}")
    scene, _ = watched(line)
    line.unlink()
    at = next((s for level, s, n in runs(scene >> 8) if level == a.level - 1 and n >= 600), None)
    if at is None:
        sys.exit(f"{base} no llega al nivel {a.level}")
    rec = np.frombuffer(path.read_bytes(), dtype=REC)
    return dict(base=base, eeprom=eeprom, at=at, before=rec[rec["irq"] < at].tobytes())


def game(a, players: str, seed: int, base: dict | None = None) -> dict:
    name = (f"{a.out_prefix}-{a.language + '-' if a.language else ''}{f'p{a.pauses}-' if a.pauses else ''}"
            f"{players}-s{seed}")
    eeprom, spoken = language(a.language)
    eeprom = FOUR if len(players) > 2 else eeprom
    stop = a.stop
    if base:
        name = f"{a.out_prefix}-n{a.level}-{base['base'].removeprefix(a.out_prefix + '-')}-s{seed}"
        eeprom, stop = base["eeprom"], base["at"] + a.more
    out = (ROOT / "work" / ("vcheck-b" + a.label) if a.packs else census_folder(a.language)) / name
    out.mkdir(parents=True, exist_ok=True)
    for old in list(out.glob("*.ppm")) + [out / "casillas.bin"]:
        old.unlink(missing_ok=True)
    began = time.time()
    script(players, seed, stop, out / "guion.bin", a.pauses, *((base["before"], base["at"]) if base else ()))
    extra = ["--vcheck", str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin"), "--vcheck-every", str(a.every),
             "--vcheck-ppm", str(out)] + spoken
    extra += ["--vcheck-packs", a.packs, "--vcheck-store", a.store] if a.packs else []
    extra += ["--vcheck-tiles", str(out / ("faltan.bin" if a.packs else "casillas.bin"))]        # las que faltan, o las vistas
    if a.show:
        extra += ["--vcheck-show", a.show]
    if a.sounds:
        a.sounds.mkdir(parents=True, exist_ok=True)
        extra += ["--sound-census", str((a.sounds / f"{name}.bin").resolve())]
    if base:
        extra += ["--vcheck-from", str(base["at"])]
    result, video = run_free(a.build, name + a.label if a.packs else name, stop, out / "guion.bin", None, eeprom, extra)
    good = (video.get("comparadas", 0) > 0 and result.get("veredicto") == "termina" and result.get("codigo") == 0
            and not (video["distintas_sin_faltar_nada"] or video["distintas_recien_cargado_el_paquete"]
                     or video["cambios_a_escena_sin_paquete"] or video["ordenes_raras_de_vdp1"] if a.packs
                     else video["distintas_con_prioridades_que_vdp2_si_da"])
            and not result.get("lecturas_del_rom_por_la_vista_que_no_esta")
            and not result.get("accesos_desconocidos_a_la_placa"))
    row = dict(nombre=name, jugadores=[NAMES[c] for c in players], idioma=a.language or "en", semilla=seed,
               pausas_pct=a.pauses, interrupciones=stop, **(dict(sigue_a=base["base"], desde=base["at"], nivel=a.level) if base else {}),
               veredicto="PASA" if good else "FALLA", ejecucion_libre=result.get("veredicto"), fallo=result.get("fallo", ""),
               codigo=result.get("codigo"), segundos=round(time.time() - began, 1), video=video)
    if not good:
        (out / "casillas.bin").unlink(missing_ok=True)          # una partida que falla no entra en los paquetes
    (out / "resultado.json").write_text(json.dumps(row, indent=1, ensure_ascii=False), encoding="utf-8")
    return row


def again(a, folder: pathlib.Path) -> dict:
    """Vuelve a censar una partida que ya está, con su guion. Lo nuevo solo sustituye a lo que había si pasa y es la misma."""
    kept = json.loads((folder / "resultado.json").read_text(encoding="utf-8"))
    name, first = kept["nombre"], kept
    while first.get("sigue_a", "").startswith(a.out_prefix):             # la EEPROM es la de la partida de la que sale
        first = json.loads((folder.parent / first["sigue_a"] / "resultado.json").read_text(encoding="utf-8"))
    lang = first.get("idioma", "en")
    eeprom, spoken = language(lang) if lang != "en" else (eeprom_of(first["sigue_a"]) if first.get("sigue_a") else None, [])
    eeprom = FOUR if len(first["jugadores"]) > 2 else eeprom
    census = ROOT / "work" / "free" / a.build / name / "result.json"
    before = json.loads(census.read_text(encoding="utf-8")).get("suma_final") if census.exists() else None
    began, new = time.time(), folder / "casillas.nuevas"
    extra = ["--vcheck", str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin"), "--vcheck-every", str(a.every), "--vcheck-ppm", str(folder),
             "--vcheck-tiles", str(new)] + (["--vcheck-from", str(kept["desde"])] if "desde" in kept else []) + spoken
    result, video = run_free(a.build, name, kept["interrupciones"], folder / "guion.bin", None, eeprom, extra)
    good = (result.get("veredicto") == "termina" and result.get("codigo") == 0 and video.get("comparadas", 0) > 0
            and not video["distintas_con_prioridades_que_vdp2_si_da"] and not result.get("lecturas_del_rom_por_la_vista_que_no_esta")
            and not result.get("accesos_desconocidos_a_la_placa"))
    same = before is None or result.get("suma_final") == before
    row = dict(kept, veredicto="PASA" if good and same else "FALLA", ejecucion_libre=result.get("veredicto"), codigo=result.get("codigo"),
               fallo=result.get("fallo", "") if same else "no es la misma partida", segundos=round(time.time() - began, 1), video=video)
    if row["veredicto"] == "PASA":
        new.replace(folder / "casillas.bin")
        (folder / "resultado.json").write_text(json.dumps(row, indent=1, ensure_ascii=False), encoding="utf-8")
    else:
        new.unlink(missing_ok=True)
    return row


def main(argv=None) -> int:
    pairs = ["".join(p) for p in itertools.combinations(NAMES, 2)]
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--games", default=",".join(list(NAMES) + pairs))
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--language", choices=("es", "pt", "ja"))
    ap.add_argument("--pauses", type=int, default=0, help="qué parte del tiempo está quieto cada jugador, en %%")
    ap.add_argument("--packs", help="PACKS.BIN: juega con el escritor de pantalla de la consola y esos paquetes")
    ap.add_argument("--store", help="con --packs: A,B, los bytes de los dos tramos del almacén de la consola que se imita")
    ap.add_argument("--saturn-build", type=pathlib.Path, help="con --packs: el almacén se toma del build.json de esta carpeta")
    ap.add_argument("--label", default="", help="con --packs: sufijo de la carpeta de resultados (work/vcheck-bSUFIJO)")
    ap.add_argument("--resume", help="sigue estas partidas desde el nivel --level, con las semillas de --seeds")
    ap.add_argument("--level", type=int, default=7)
    ap.add_argument("--more", type=int, default=40000, help="con --resume: cuántas interrupciones se juegan desde ahí")
    ap.add_argument("--again", action="store_true", help="vuelve a censar las partidas que ya están, con sus guiones")
    ap.add_argument("--only", help="con --again: solo estas partidas")
    ap.add_argument("--stop", type=int, default=220000)
    ap.add_argument("--every", type=int, default=50)
    ap.add_argument("--build", default="f2-5-n900x")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--show", default="")
    ap.add_argument("--out-prefix", default="azar")
    ap.add_argument("--route", type=pathlib.Path)
    ap.add_argument("--sounds", type=pathlib.Path, help="carpeta para las órdenes de sonido de cada partida")
    a = ap.parse_args(argv)
    if a.again:
        folders = [p.parent for p in sorted(census_folder(a.language).glob(f"{a.out_prefix}-*/resultado.json"))]
        folders = [f for f in folders if (f / "casillas.bin").exists() and (not a.only or f.name in a.only.split(","))]
        folders.sort(key=lambda f: -json.loads((f / "resultado.json").read_text(encoding="utf-8"))["segundos"])
        began, bad = time.time(), []
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            for n, r in enumerate(pool.map(lambda f: again(a, f), folders), 1):
                bad += [r["nombre"]] if r["veredicto"] != "PASA" else []
                if n % 20 == 0 or r["veredicto"] != "PASA":
                    print(f"{n} de {len(folders)}, {time.time() - began:.0f} s", r["nombre"] + " " + r["fallo"] if r["veredicto"] != "PASA" else "", flush=True)
        print(f"PARTIDAS VUELTAS A CENSAR: {len(folders)}, {time.time() - began:.0f} s:", "PASA" if not bad else "FALLA " + " ".join(bad))
        return 1 if bad else 0
    jobs = [(g, int(s)) for s in a.seeds.split(",") for g in a.games.split(",")]
    for g, _ in jobs:
        if not 1 <= len(g) <= 4 or set(g) - set(NAMES) or len(set(g)) != len(g) or (len(g) > 2 and a.language):
            sys.exit(f"partida que no entiendo: {g}")
    if not 0 <= a.pauses <= 90:
        sys.exit("--pauses: de 0 a 90")
    if a.resume and a.language:
        sys.exit("--resume sigue en el idioma de cada partida: sin --language")
    if a.packs and a.saturn_build:
        room = json.loads((a.saturn_build / "build.json").read_text(encoding="utf-8"))["almacen"]
        a.store = f"{room['ram_baja_bytes']},{room['cartucho_bytes']}"
    if a.packs and not a.store:
        sys.exit("--packs pide el tamaño del almacén: --store A,B o --saturn-build CARPETA")
    if a.route:
        if len(jobs) != 1:
            sys.exit("--route es para una sola partida")
        route(*jobs[0], a.stop, a.route, a.pauses)
        print("escrita", a.route)
        return 0
    rows = []
    if a.resume:
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            bases = list(pool.map(lambda b: entry(a, b), a.resume.split(",")))
        print(" ".join(f"{b['base']}@{b['at']}" for b in bases), flush=True)
        jobs = [("bs", int(s), b) for s in a.seeds.split(",") for b in bases]      # los personajes ya están elegidos
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for r in pool.map(lambda j: game(a, *j), jobs):
            rows.append(r)
            v = r["video"]
            said = f"distintas {v.get('distintas', '-')}"
            if a.packs and v:
                shown = v["faltas_de_objeto"] + v["objetos_en_lista"]
                said = (f"distintas sin faltar nada {v['distintas_sin_faltar_nada']} | faltan {v['faltas_de_objeto']} de "
                        f"{shown} ({100 * v['faltas_de_objeto'] / max(shown, 1):.3f} %), de fondo {v['faltas_de_fondo']}")
            print(f"{r['nombre']:18} {r['veredicto']}  comparadas {v.get('comparadas', 0):6} {said}  "
                  f"{r['segundos']:6.1f} s  {r['fallo']}", flush=True)
    if a.packs:
        keys = ("imagenes", "comparadas", "distintas_sin_faltar_nada", "distintas_recien_cargado_el_paquete",
                "imagenes_con_casillas_que_faltan", "faltas_de_fondo", "faltas_de_objeto", "listas_recortadas", "objetos_en_lista",
                "imagenes_con_fondos_parecidos", "distintas_por_los_fondos_parecidos", "puntos_distintos_en_esas",
                "paquetes_cargados", "cambios_a_escena_sin_paquete", "casillas_sin_sitio_de_cache")
        total = dict(veredicto="PASA" if all(r["veredicto"] == "PASA" for r in rows) else "FALLA", partidas=len(rows),
                     construccion=a.build, una_de_cada=a.every, paquetes=a.packs, almacen=a.store,
                     **{k: sum(r["video"].get(k, 0) for r in rows) for k in keys}, detalle=rows)
        shown = total["faltas_de_objeto"] + total["objetos_en_lista"]
        total["faltas_de_objeto_pct"] = round(100 * total["faltas_de_objeto"] / max(shown, 1), 4)
        (ROOT / "work" / ("vcheck-b" + a.label) / "azar.json").write_text(json.dumps(total, indent=1, ensure_ascii=False),
                                                                          encoding="utf-8")
        print(json.dumps({k: v for k, v in total.items() if k != "detalle"}, ensure_ascii=False))
    bad = [r["nombre"] for r in rows if r["veredicto"] != "PASA"]
    print("PARTIDAS AL AZAR:", "PASA" if not bad else "FALLA " + " ".join(bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
