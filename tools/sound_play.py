#!/usr/bin/env python3
"""Los sonidos de las partidas al azar: contarlos para repartir las muestras y medir lo que falta donde no se ha contado (fase 4).

uso: sound_play.py --record [--only PARTIDA,...] [--again] [--jobs 12] [--build f2-5-n900x]
     sound_play.py --still [--only PARTIDA,...] [--wait 3600] [--end-wait 30000] [--again] [--jobs 12]
     sound_play.py --seeds 101,102 [--games LISTA] [--pauses 20] [--stop 220000] [--sound work/saturn/sonido/SOUND.BIN]
                   [--against OTRO.BIN,...] [--japanese] [--again] [--jobs 12] [--build f2-5-n900x] [--result ARCHIVO.json]

En la memoria de sonido no caben todas las muestras: tools/sound_packs.py elige las que más se oyen, y para saberlo
cuenta las órdenes de sonido de unas partidas. Las diez grabaciones de MAME son pocas para eso (lo mismo que pasaba con
las casillas: tools/play_census.py). Las partidas al azar son las de esa herramienta, que ya tienen su guion de entradas.

Con --record se repiten en el PC las del censo de casillas (work/vcheck/azar-*, sin el comprobador de vídeo) apuntando
las órdenes, en work/census/sonido-azar/PARTIDA.bin; de las que siguen a otra (--resume) se guarda solo lo suyo. El
resumen.json dice cuáles son: es lo que lee tools/sound_packs.py. Las órdenes no dependen de SOUND.BIN, así que las que
ya están no se repiten, salvo con --again. Se comprueba que cada partida es la misma que se censó: la suma de la memoria
al final y la de lo que se manda al sonido, si la pasada del censo sigue en work/free.

Con --still se cuentan las escenas que se pueden saltar, sin saltarlas. Al azar se pulsan botones sin parar, y las
escenas de después de cada jefe, las historias y el final se cortan nada más empezar: tres músicas y varios efectos no
salían en ninguna cuenta y a un jugador que mira la escena sí le suenan. El juego marca esas escenas con sus órdenes de
música y de volumen. De unas partidas que llegan al final (STILL), en la primera de cada marca y escena, se saca una rama
que desde ahí deja los mandos quietos --wait interrupciones (--end-wait en el final del juego). Van a
work/census/sonido-escenas, cada una con su guion, y guardan solo lo de después del corte.

Con --seeds se mide lo que falta en partidas que no se han contado: las mismas parejas de personajes con otras semillas
(work/census/sonido-azar-nuevas). El simulador (tools/host/bc_sndsim.c, con runtime/bc_sound.h y el SOUND.BIN de verdad)
dice de cada orden de efecto si suena, si no tiene su muestra cargada o si no entra porque el canal lo ocupa algo más
fuerte. De paso se mide lo mismo en las diez grabaciones y en la demostración. Con --against, también con otros archivos,
para comparar. Una semilla que esté entre las contadas no vale. En --games, tres o cuatro letras son tres o cuatro
jugadores, y van en un grupo aparte. Con --japanese, las partidas se juegan con las voces japonesas y se miden con su
archivo (work/saturn/sonido-japon); de las contadas, se miran las que tools/sound_voices.py ha repetido con ellas.

Deja work/sonido/partidas-nuevas.json. Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import itertools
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
import play_census  # noqa: E402  (script, NAMES)
import sem_audit  # noqa: E402  (find_gcc)
import sound_catalog  # noqa: E402  (census_files)
import sound_check  # noqa: E402  (el simulador)
from sound_lose import replay  # noqa: E402

GAMES = ROOT / "work" / "vcheck"
COUNTED = ROOT / "work" / "census" / "sonido-azar"
UNSEEN = ROOT / "work" / "census" / "sonido-azar-nuevas"
VOICES = ROOT / "work" / "census" / "sonido-voces"            # con las voces japonesas (tools/sound_voices.py)
SCENES = ROOT / "work" / "census" / "sonido-escenas"
# Partidas al azar que llegan al final del juego: entre todas, los cinco personajes
STILL = "azar-bg-s1,azar-bs-s6,azar-n7-by-s8-s42,azar-n7-ys-s5-s41,azar-n7-p40-go-s1-s41,azar-n7-os-s7-s41,azar-n7-p20-yo-s31-s42"
MUSIC_BELOW = 0x2f                                           # las órdenes de música y sintonías van por debajo de esta
VOLUME = (0xff06, 0xff07)                                    # bajar la música y volver a subirla
FIRST_CHOICE = 640                                           # antes de la primera moneda está la demostración
ENDING = (0x0019, 0x0603)                                    # la música del final del juego
RECORDINGS = ROOT / "work" / "census" / "sonido"
SAME = ("suma_final", "paquetes_de_sonido", "suma_del_sonido")


def eeprom_in(language: str | None) -> str | None:
    return str(ROOT / "work" / "nvram" / language / "eeprom") if language not in (None, "en") else None


def counted_games() -> list[dict]:
    """Las partidas al azar del censo de casillas, con lo que hace falta para repetirlas."""
    out = []
    for path in sorted(GAMES.glob("azar-*/resultado.json")):
        info = json.loads(path.read_text(encoding="utf-8"))
        if info["veredicto"] != "PASA" or not (path.parent / "casillas.bin").exists():
            continue
        first = info
        eeprom = eeprom_in(info.get("idioma"))
        while first.get("sigue_a"):                           # la EEPROM es la de la partida de la que sale
            before = GAMES / first["sigue_a"] / "resultado.json"
            if not before.exists():
                eeprom = lose_census.eeprom_of(first["sigue_a"])
                break
            first = json.loads(before.read_text(encoding="utf-8"))
            eeprom = eeprom_in(first.get("idioma"))
        if len(first.get("jugadores", "")) > 2:
            eeprom = lose_census.FOUR
        out.append(dict(partida=info["nombre"], guion=path.parent / "guion.bin", desde=info.get("desde", 0),
                        hasta=info["interrupciones"], eeprom=eeprom))
    return out


def read(path: pathlib.Path) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Los registros de un censo de sonido, y de cada uno la interrupción, la escena y la orden."""
    raw = np.fromfile(path, dtype=np.uint8).reshape(-1, 40)
    irq = raw[:, 0:4].copy().view(">u4")[:, 0].astype(np.int64)
    scene = raw[:, 4:8].copy().view(">u4")[:, 0].astype(np.int64)
    return raw, irq, scene, raw[:, 9].astype(np.int64) << 8 | raw[:, 11]


def record_one(game: dict, folder: pathlib.Path, build: str, again: bool, extra: list = ()) -> dict:
    path = folder / f"{game['partida']}.bin"
    out = dict(partida=game["partida"], desde=game["desde"], hasta=game["hasta"])
    kept = folder / f"{game['partida']}.json"
    if path.exists() and kept.exists() and not again:
        return json.loads(kept.read_text(encoding="utf-8"))
    began = time.time()
    run = replay(build, ("voces-" if extra else "") + game["partida"], game["guion"], game["hasta"], game["eeprom"], path, extra)
    if run.get("veredicto") != "termina":
        return dict(out, mal=f"{run.get('veredicto')} {run.get('fallo', '')}")
    census = ROOT / "work" / "free" / build / game["partida"] / "result.json"
    then = json.loads(census.read_text(encoding="utf-8")) if census.exists() else {}
    if then.get("interrupciones") == run["interrupciones"] and "suma_del_sonido" in then:
        out["la_misma_que_se_censo"] = all(then[k] == run[k] for k in SAME)
    raw, irq, _, _ = read(path)
    raw = raw[irq >= game["desde"]]
    raw.tofile(path)
    # lo que la consola no vería como el PC: bytes del programa que la imagen única no lleva y puertos que no se conocen
    out.update(ordenes=len(raw), lecturas_que_la_imagen_no_lleva=run["lecturas_del_rom_por_la_vista_que_no_esta"],
               accesos_desconocidos=run["accesos_desconocidos_a_la_placa"], segundos=round(time.time() - began, 1))
    kept.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def record(a) -> int:
    games = [g for g in counted_games() if not a.only or g["partida"] in a.only.split(",")]
    if not games:
        sys.exit("no hay partidas al azar censadas: tools/play_census.py")
    COUNTED.mkdir(parents=True, exist_ok=True)
    games.sort(key=lambda g: -g["hasta"])                     # las largas primero
    began, rows = time.time(), []
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for r in pool.map(lambda g: record_one(g, COUNTED, a.build, a.again), games):
            rows.append(r)
            if len(rows) % 20 == 0 or "mal" in r:
                print(f"{len(rows)} de {len(games)}, {time.time() - began:.0f} s", r.get("mal", ""), flush=True)
    bad = [f"{r['partida']}: {r['mal']}" for r in rows if "mal" in r]
    other = [r["partida"] for r in rows if r.get("la_misma_que_se_censo") is False]
    if bad or other:
        sys.exit(f"partidas que no se pueden repetir: {bad[:5]}; que no salen iguales: {other[:5]}")
    rows.sort(key=lambda r: r["partida"])
    if not a.only:
        (COUNTED / "resumen.json").write_text(json.dumps(dict(construccion=a.build, partidas=rows), indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{len(rows)} partidas, {sum(r['hasta'] - r['desde'] for r in rows)} interrupciones, {sum(r['ordenes'] for r in rows)} órdenes; "
          f"comprobadas contra su censo {sum('la_misma_que_se_censo' in r for r in rows)}, todas iguales; {time.time() - began:.0f} s")
    return 0


def marks_of(game: dict, games: dict) -> list[tuple[int, int, int]]:
    """Las órdenes de música y de volumen de una partida, la primera de cada escena: (interrupción, orden, escena), hasta
    el final del juego. Lo de antes de donde se guardó sale de la partida a la que sigue."""
    info = json.loads((GAMES / game["partida"] / "resultado.json").read_text(encoding="utf-8"))
    parts = [game["partida"]]
    while info.get("sigue_a") in games:
        parts.append(info["sigue_a"])
        info = json.loads((GAMES / info["sigue_a"] / "resultado.json").read_text(encoding="utf-8"))
    out, seen, until = [], set(), game["hasta"]
    rows = []
    for name in parts:
        _, irq, scene, code = read(COUNTED / f"{name}.bin")
        ours = ((code < MUSIC_BELOW) | np.isin(code, VOLUME)) & (irq >= FIRST_CHOICE) & (irq < until)
        rows += list(zip(irq[ours].tolist(), code[ours].tolist(), scene[ours].tolist()))
        until = games[name]["desde"]
    for irq, code, scene in sorted(rows):
        if (code, scene) not in seen:
            seen.add((code, scene))
            out.append((irq, code, scene))
        if (code, scene) == ENDING:
            break
    return out


def still(a) -> int:
    games = {g["partida"]: g for g in counted_games()}
    SCENES.mkdir(parents=True, exist_ok=True)
    branches = []
    for name in (a.only or STILL).split(","):
        g = games[name]
        script = np.fromfile(g["guion"], dtype=lose_census.REC)
        for irq, code, scene in marks_of(g, games):
            branch = f"{name}-{irq}"
            path = SCENES / f"{branch}.guion"
            cut = irq + 3
            wait = a.end_wait if (code, scene) == ENDING else a.wait
            end = np.array([(cut, 0xffff, 0xffff, 0xffff, 0), (0xffffffff, 0xffff, 0xffff, 0xffff, 0xffff)], dtype=lose_census.REC)
            path.write_bytes(script[script["irq"] < cut].tobytes() + end.tobytes())
            branches.append(dict(partida=branch, guion=path, desde=cut, hasta=irq + wait, eeprom=g["eeprom"], marca=[f"{code:04x}", f"{scene:04x}"]))
    branches.sort(key=lambda b: -b["hasta"])
    began, rows = time.time(), []
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for b, r in zip(branches, pool.map(lambda b: record_one(b, SCENES, a.build, a.again), branches)):
            rows.append(dict(r, marca=b["marca"]))
            if len(rows) % 50 == 0 or "mal" in r:
                print(f"{len(rows)} de {len(branches)}, {time.time() - began:.0f} s", r.get("mal", ""), flush=True)
    bad = [f"{r['partida']}: {r['mal']}" for r in rows if "mal" in r]
    if bad:
        sys.exit(f"ramas que no se pueden hacer: {bad[:5]}")
    rows.sort(key=lambda r: r["partida"])
    if not a.only:
        (SCENES / "resumen.json").write_text(json.dumps(dict(construccion=a.build, partidas=rows), indent=1, ensure_ascii=False), encoding="utf-8")
    odd = [r["partida"] for r in rows if r.get("lecturas_que_la_imagen_no_lleva") or r.get("accesos_desconocidos")]
    print(f"{len(rows)} ramas, {sum(r['hasta'] - r['desde'] for r in rows)} interrupciones quietas, {sum(r['ordenes'] for r in rows)} órdenes; "
          f"ramas que leen lo que la imagen única no lleva o tocan un puerto desconocido: {len(odd)} {odd[:5]}; {time.time() - began:.0f} s")
    return 1 if odd else 0


def kinds(sounds: pathlib.Path) -> tuple[np.ndarray, np.ndarray]:
    """Por número de orden: si es un efecto que suena y si es una música, según lo medido en MAME. Hay órdenes que no
    suenan y solo dejan mudo un canal (la 017d sale mucho): a esas no les falta ninguna muestra."""
    effect, music = np.zeros(0x10000, dtype=bool), np.zeros(0x10000, dtype=bool)
    load = lambda name: json.loads((sounds / name).read_text(encoding="utf-8"))["ordenes"]
    music[[int(e["numero"], 16) for e in load("paradas.json") if e["ff05_la_calla"]]] = True
    effect[[int(e["numero"], 16) for e in load("chip.json") if e["pistas"]]] = True
    return effect & ~music, music


def heard(exe: pathlib.Path, sound: pathlib.Path, path: pathlib.Path, demo: bool, effect: np.ndarray, music: np.ndarray) -> dict:
    """Lo que hace la consola con las órdenes de una partida. demo: solo las de la demostración. Un efecto que la tabla de
    ese archivo no conoce, o que tiene por mudo, cuenta como que le falta la muestra."""
    decided = path.with_suffix(f".{sound.stem}.dec")
    r = subprocess.run([str(exe), str(sound), str(path), str(decided)], capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"{path.stem}: el simulador no acaba: {r.stderr.strip()[:200]}")
    _, _, scene, code = read(path)
    what = np.fromfile(decided, dtype=np.uint8)
    decided.unlink()
    mine = (scene >> 8 == sound_check.DEMO) == demo
    absent = mine & np.isin(what, (sound_check.UNKNOWN, sound_check.NOTHING))
    lacks = (mine & (what == sound_check.PHANTOM) | absent) & effect[code]
    sound_here = mine & (what == sound_check.STARTED) | lacks
    count = lambda x: collections.Counter(x.tolist())
    return dict(partida=path.stem, efectos=int(sound_here.sum()), sin_muestra=int(lacks.sum()),
                no_entran=int((mine & (what == sound_check.REJECTED)).sum()), efectos_que_no_conoce=int((absent & effect[code]).sum()),
                musicas_que_no_conoce=int((absent & music[code]).sum()),
                por_escena=count(scene[sound_here]), faltan_por_escena=count(scene[lacks]), faltan=count(code[lacks]))


def group(rows: list) -> dict:
    """La cuenta de un grupo de partidas."""
    total = {k: sum(r[k] for r in rows) for k in ("efectos", "sin_muestra", "no_entran", "efectos_que_no_conoce", "musicas_que_no_conoce")}
    by, lacks, codes = collections.Counter(), collections.Counter(), collections.Counter()
    for r in rows:
        by.update(r["por_escena"])
        lacks.update(r["faltan_por_escena"])
        codes.update(r["faltan"])
    pct = lambda n, d: round(100 * n / max(d, 1), 3)
    worst = max(rows, key=lambda r: r["sin_muestra"] / max(r["efectos"], 1))
    scene = max(by, key=lambda s: lacks[s] / by[s])
    return dict(partidas=len(rows), **total, sin_muestra_de_cada_100=pct(total["sin_muestra"], total["efectos"]),
                peor_partida=[worst["partida"], pct(worst["sin_muestra"], worst["efectos"])],
                peor_escena=[f"{scene:04x}", pct(lacks[scene], by[scene]), by[scene]],
                los_que_mas_faltan=[[f"{c:04x}", n] for c, n in codes.most_common(12)])


def main(argv=None) -> int:
    pairs = ["".join(p) for p in itertools.combinations(play_census.NAMES, 2)]
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--record", action="store_true", help="cuenta las partidas al azar del censo de casillas")
    ap.add_argument("--still", action="store_true", help="cuenta las escenas que se pueden saltar, sin saltarlas")
    ap.add_argument("--wait", type=int, default=3600, help="con --still: interrupciones con los mandos quietos")
    ap.add_argument("--end-wait", type=int, default=30000, help="con --still: lo mismo desde el final del juego")
    ap.add_argument("--only")
    ap.add_argument("--seeds", help="mide con estas semillas, que no estén entre las contadas")
    ap.add_argument("--games", default=",".join(list(play_census.NAMES) + pairs))
    ap.add_argument("--pauses", type=int, default=20)
    ap.add_argument("--stop", type=int, default=220000)
    ap.add_argument("--sound", type=pathlib.Path, help="por omisión, el de work/saturn/sonido o, con --japanese, el de work/saturn/sonido-japon")
    ap.add_argument("--japanese", action="store_true", help="con las voces japonesas")
    ap.add_argument("--against", default="", help="otros SOUND.BIN, con comas")
    ap.add_argument("--again", action="store_true")
    ap.add_argument("--build", default="f2-5-n900x")
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--result", type=pathlib.Path, help="por omisión, work/sonido/partidas-nuevas.json (con --japanese, partidas-nuevas-japon.json)")
    ap.add_argument("--gcc")
    a = ap.parse_args(argv)
    if a.record:
        return record(a)
    if a.still:
        return still(a)
    if not a.seeds:
        ap.error("--record, --still o --seeds")
    began = time.time()
    a.sound = a.sound or ROOT / "work" / "saturn" / ("sonido-japon" if a.japanese else "sonido") / "SOUND.BIN"
    a.result = a.result or ROOT / "work" / "sonido" / f"partidas-nuevas{'-japon' if a.japanese else ''}.json"
    folder = VOICES / "nuevas" if a.japanese else UNSEEN
    folder.mkdir(parents=True, exist_ok=True)
    games = []
    for seed in map(int, a.seeds.split(",")):
        for players in a.games.split(","):
            name = f"azar-{f'p{a.pauses}-' if a.pauses else ''}{players}-s{seed}"
            if (GAMES / name / "casillas.bin").exists():
                sys.exit(f"{name} está entre las contadas")
            script = folder / f"{name}.guion"
            if not script.exists() or a.again:
                play_census.script(players, seed, a.stop, script, a.pauses)
            games.append(dict(partida=name, guion=script, desde=0, hasta=a.stop, jugadores=len(players),
                              eeprom=lose_census.FOUR if len(players) > 2 else None))
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        voices = ["--voices", "0"] if a.japanese else []
        bad = [f"{r['partida']}: {r['mal']}" for r in pool.map(lambda g: record_one(g, folder, a.build, a.again, voices), games) if "mal" in r]
    if bad:
        sys.exit(f"partidas que no acaban: {bad[:5]}")
    effect, music = kinds(ROOT / "work" / "sonido")
    exe = sound_check.build_sim(sem_audit.find_gcc(a.gcc), ROOT / "work" / "host" / "sonido-azar")
    sets = dict(partidas_nuevas=([folder / f"{g['partida']}.bin" for g in games if g["jugadores"] < 3], False),
                nuevas_de_tres_o_cuatro=([folder / f"{g['partida']}.bin" for g in games if g["jugadores"] > 2], False))
    if a.japanese:
        sets["contadas"] = (sorted(VOICES.glob("azar-*.bin")), False)
    else:
        sets.update(escenas_sin_saltar=([SCENES / f"{g['partida']}.bin" for g in
                                         json.loads((SCENES / "resumen.json").read_text(encoding="utf-8"))["partidas"]], False),
                    grabaciones=(sound_catalog.census_files(RECORDINGS), False), demostracion=(sorted(RECORDINGS.glob("demo-*.bin")), True))
    sets = {name: s for name, s in sets.items() if s[0]}
    out = dict(semillas=a.seeds, pausas_pct=a.pauses, interrupciones=a.stop, archivos={})
    for sound in [a.sound, *(pathlib.Path(x) for x in a.against.split(",") if x)]:
        mine = {}
        for name, (paths, demo) in sets.items():
            with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
                mine[name] = group(list(pool.map(lambda p: heard(exe, sound, p, demo, effect, music), paths)))
        out["archivos"][str(sound).replace("\\", "/")] = mine
        for name, g in mine.items():
            print(f"{sound.parent.name + "/" + sound.name:32} {name:23} sin muestra {g['sin_muestra']:6} de {g['efectos']:7} = {g['sin_muestra_de_cada_100']:6.3f} %  "
                  f"la peor {g['peor_partida'][1]:5.2f} % ({g['peor_partida'][0]})  no conoce {g['efectos_que_no_conoce']} efectos y {g['musicas_que_no_conoce']} músicas")
    out["segundos"] = round(time.time() - began, 1)
    a.result.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{out['segundos']} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
