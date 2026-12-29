#!/usr/bin/env python3
"""Censo de casillas de objeto por quién juega (fase 4): de qué personaje es cada dibujo.

uso: who_census.py [--build f2-5-n900x] [--games PATRÓN] [--jobs 5] [--out work/census/personajes] [--again]
     who_census.py --rest [...]          (las escenas que se pueden saltar y las partidas que se pierden, en lugar de las partidas)

Repite en el PC las partidas al azar que ya están hechas (tools/play_census.py: work/vcheck/azar-*) y apunta en cuántas
imágenes ha salido cada casilla, además de por escena, por los personajes que juegan (runtime/bc_scene.h, bc_who;
bc_free --vcheck-who). Con eso tools/gfx_packs.py sabe qué casillas son de un personaje, que son las que solo salen cuando juega,
y las pone en su paquete en lugar de en el de cada escena (runtime/bc_screen.h, POR PARTES).

--games: expresión regular con los nombres. Por omisión, todas las de uno y dos jugadores de las semillas 1 a 8, y las que
empiezan en el nivel 7. Las que ya están en la carpeta de salida no se repiten (--again: sí).
Salida: PARTIDA.bin, como casillas.bin (tools/host/bc_vcheck.h) y, en los bits 16 a 20 de la clave, los personajes, un bit cada
uno. Comprueba que cada partida es la misma por lo que cuenta de ella el censo que ya había (SAME).

--rest: lo mismo con las ramas en inglés de tools/scene_census.py (work/vcheck/escena-*) y con las de tools/lose_census.py
(work/vcheck/pierde-*). Ahí salen personajes que no juega nadie: el Alien Green de después del jefe del nivel 4, los cinco de los créditos,
los de la clasificación de después de perder sin créditos. No cambian de quién es cada casilla, que lo dicen las partidas, sino en qué
escenas hace falta aunque su personaje no juegue. Comprueba que, juntando a todos, sale el censo que ya había, casilla por casilla.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import re
import subprocess
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
SAME = ("imagenes", "mas_casillas_de_objeto_en_una_imagen", "prioridades_que_vdp2_no_da_igual", "control_de_capas_raro")
GAMES = r"^azar-((p\d+-)?[bygos]{1,2}-s[1-8]|n7-.*)$"


def tiles_of(path: pathlib.Path) -> np.ndarray:
    """(escena, clase y casilla; veces) de un censo, sumando a todos los que juegan, en orden. Sin el fondo 1: su letra va entera en todos
    los paquetes, y los censos de antes de colocar los marcadores para los 352 puntos de Saturn (runtime/bc_fit.h) la cuentan de otra manera."""
    a = np.fromfile(path, dtype="<u4").reshape(-1, 4).astype(np.int64)
    a = a[(a[:, 0] != 0xffffffff) & (a[:, 1] != 1)]
    code, where = np.unique((a[:, 0] & 0xffff) << 34 | a[:, 1] << 32 | a[:, 2], return_inverse=True)
    return np.stack([code, np.bincount(where.reshape(-1), weights=a[:, 3], minlength=len(code)).astype(np.int64)])


def rest(a, out: pathlib.Path) -> int:
    """--rest: las ramas que ya están censadas, otra vez y por quién juega."""
    sys.path.insert(0, str(ROOT / "tools"))
    import lose_census
    import sound_play
    eeproms = {g["partida"]: g["eeprom"] for g in sound_play.counted_games()}
    todo = []
    for folder in sorted((ROOT / "work" / "vcheck").glob("*-*")):
        if not folder.name.startswith(("escena-", "pierde-")) or folder.name.startswith(("escena-es-", "escena-pt-")):
            continue
        if not (folder / "casillas.bin").exists() or not a.again and (out / f"{folder.name}.bin").exists():
            continue
        info = json.loads((folder / "resultado.json").read_text(encoding="utf-8"))
        if folder.name.startswith("escena-"):
            job = (info["desde"], info["hasta"], ROOT / "work" / "census" / "escenas" / f"{info['rama']}.guion", eeproms[info["partida"]])
        else:
            job = (info["corte"], info["hasta"], folder / "guion.bin", lose_census.eeprom_of(info["base"]))
        todo.append((folder, *job))
    todo.sort(key=lambda j: -j[2])                                       # las largas primero

    def one(j) -> tuple[str, str]:
        folder, since, stop, script, eeprom = j
        fresh = out / f"{folder.name}.tmp"
        result, _ = lose_census.run_free(a.build, f"quien-{folder.name}", stop, script, None, eeprom,
                                         ["--vcheck", str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin"), "--vcheck-every", "99991",
                                          "--vcheck-from", str(since), "--vcheck-who", "--vcheck-tiles", str(fresh)])
        if result.get("codigo") != 0 or not fresh.exists():
            return folder.name, result.get("fallo") or "no termina"
        if not np.array_equal(tiles_of(fresh), tiles_of(folder / "casillas.bin")):
            return folder.name, "no sale el censo que ya había"
        fresh.replace(out / f"{folder.name}.bin")
        return folder.name, ""

    return report(a, [("ramas", todo, one)])


def report(a, work: list) -> int:
    bad = 0
    for what, todo, one in work:
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            for n, (name, error) in enumerate(pool.map(one, todo), 1):
                bad += bool(error)
                if error or n % (10 if len(todo) < 400 else 50) == 0 or n == len(todo):
                    print(f"{n} de {len(todo)}: {name} {error or 'bien'}", flush=True)
        print(f"CENSO POR PERSONAJES: {'PASA' if not bad else 'FALLA'} ({len(todo)} {what}, {bad} mal)")
    return 1 if bad else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--build", default="f2-5-n900x")
    ap.add_argument("--games", default=GAMES)
    ap.add_argument("--jobs", type=int, default=5)
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "census" / "personajes")
    ap.add_argument("--again", action="store_true")
    ap.add_argument("--rest", action="store_true", help="las escenas que se pueden saltar y las partidas que se pierden")
    a = ap.parse_args(argv)
    out = a.out if a.out.is_absolute() else ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    if a.rest:
        return rest(a, out)
    folders = [p.parent for p in sorted((ROOT / "work" / "vcheck").glob("azar-*/guion.bin")) if re.match(a.games, p.parent.name)]
    folders = [f for f in folders if (f / "resultado.json").exists() and (a.again or not (out / f"{f.name}.bin").exists())]
    if not folders:
        print("no hay nada que hacer")
        return 0

    def one(folder: pathlib.Path) -> tuple[str, str]:
        known = json.loads((folder / "resultado.json").read_text(encoding="utf-8"))
        tiles = out / f"{folder.name}.tmp"
        r = subprocess.run([PY, "-B", str(ROOT / "tools" / "free_run.py"), "--build", a.build, "--script", str(folder / "guion.bin"),
                            "--stop", str(known["interrupciones"]), "--tag", f"quien-{folder.name}", "--show", "0",
                            "--vcheck", str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin"), "--vcheck-every", "99991", "--vcheck-who",
                            "--vcheck-tiles", str(tiles)] + (["--vcheck-from", str(known["desde"])] if "desde" in known else []),
                           cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True)
        log = ROOT / "work" / "free" / a.build / f"quien-{folder.name}" / "stderr.txt"
        if r.returncode or not tiles.exists():
            return folder.name, f"no termina: {(r.stdout + r.stderr)[-200:].decode('utf-8', 'replace')}"
        lines = [x for x in log.read_text(encoding="utf-8", errors="replace").splitlines() if f'"{SAME[1]}"' in x]
        mine = json.loads(lines[-1][lines[-1].index("{"):]) if lines else {}
        other = [k for k in SAME if mine.get(k) != known["video"].get(k)]
        if other:
            return folder.name, f"no es la misma partida: {other[0]}, {mine.get(other[0])} en lugar de {known['video'].get(other[0])}"
        tiles.replace(out / f"{folder.name}.bin")
        return folder.name, ""

    return report(a, [("partidas", folders, one)])


if __name__ == "__main__":
    sys.exit(main())
