#!/usr/bin/env python3
"""Censo de casillas de las escenas que se pueden saltar, sin saltarlas (fase 4), en el PC y sin MAME.

uso: scene_census.py [--languages en,es,pt,ja] [--marks todas|jefes] [--only RAMA,...] [--jobs N]
     scene_census.py --packs work/saturn/gfx/PACKS.BIN (--saturn-build work/saturn/NOMBRE | --store A,B) [--label=-X]
                     [--marks jefes] [--languages ...] [--unseen N]      (mide lo que falta y no censa nada)

Lo que pasa después de cada jefe, la entrada de los niveles y el final del juego son escenas que se saltan pulsando un
botón, y las partidas al azar (tools/play_census.py) están siempre pulsando: se las saltan todas, así que sus casillas
casi no entraban en los paquetes de gráficos (tools/gfx_packs.py). Aquí cada partida se repite hasta un punto y desde ahí
se suelta el mando: el juego sigue solo y la escena se ve entera. Cada una de esas pasadas es una rama.

Dónde se suelta el mando: tres interrupciones después de cada orden de música o de volumen, la primera de cada escena, en
siete partidas que llegan al final del juego (las mismas de tools/sound_play.py --still, y por lo mismo: las escenas
empiezan con música nueva). Las de después de un jefe (la orden 001e, y 0019 la del final del juego) dependen además de
quién juegue: el que habla, su retrato y lo que dice. Por eso, de esas hay también una rama por cada pareja de
personajes que haya llegado a cada jefe en alguna otra partida (quién juega en cada una se mira una vez y se guarda en
work/census/escenas/personajes.json).

Cuánto se espera: --wait interrupciones; después de un jefe, --boss-wait (la más larga, la del nivel 4, tarda unas 4.100
en pasar al nivel siguiente); desde el final del juego, --end-wait (a las 11.900 vuelve el título).

Los idiomas: las partidas son en inglés, y jugadas en otro idioma se desvían (los diálogos no duran lo mismo) y no
llegan tan lejos. El juego copia el idioma de la EEPROM a cuatro bytes de la RAM de trabajo al arrancar, y es de ahí de
donde lo lee: la rama en español o en portugués es la misma con esos bytes cambiados justo al soltar el mando
(--poke de tools/host/bc_free.c). Lo que sale es lo mismo que en una partida jugada en ese idioma: comprobado con las
escenas de después de los jefes de los niveles 2 y 4. En los otros idiomas van todas las de después de un jefe y, de
cada una de las demás, una partida: la primera que en inglés lleva letras de diálogo. Lo que cambia son unas pocas
letras, y tools/gfx_packs.py pone en todos los paquetes de jugar todas las que usan los textos del programa. El japonés no
está en la EEPROM: es el byte del que salen los textos a 0. Su censo queda en work/vcheck-ja, porque tiene sus paquetes
(tools/gfx_packs.py --japanese), y no va si no se pide.

Se exige lo mismo que en tools/play_census.py: ninguna imagen distinta del modelo de la placa, ninguna lectura del ROM por
la vista que la imagen única no lleva y ningún acceso a la placa que no se conozca. Cada rama deja
work/vcheck/escena-RAMA/{casillas.bin,resultado.json}; su guion de entradas queda en work/census/escenas.

Con --packs la misma rama va por el escritor de pantalla de la consola, con los paquetes de verdad y el almacén de ese
disco, y dice lo que falta en cada escena. Con --unseen N mide N ramas por jefe que no están en el censo (otras
partidas, con los idiomas por turno). Deja work/vcheck-bETIQUETA/escenas.json. Si la batería se corta, con --resume la
siguiente no repite las ramas que llegaron al final con esos paquetes, ese almacén y ese guion.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import numpy as np  # noqa: E402
import sound_play  # noqa: E402
from lose_census import REC, census_folder, run_free  # noqa: E402

OUT = ROOT / "work" / "census" / "escenas"
WHO = OUT / "personajes.json"
PREFIX = "escena-"
LANGUAGES = {"en": 0, "es": 1, "pt": 2, "ja": None}
CHARACTERS = {0: "b", 1: "s", 2: "y", 3: "o", 4: "g"}          # como los numera la partida (en la pantalla de elegir, otro orden)
PLAYERS = "ff8268,ff826b,ff83a8,ff83ab"                         # por jugador: si está jugando y su personaje
AFTER_BOSS = 0x1e
ENDING = sound_play.ENDING                                      # (orden, escena)
DEEP = 0x405                                                    # se mira quién juega en las partidas que pasan de este jefe
OTHERS = 1                                                      # partidas por escena en los otros idiomas, salvo los jefes
LETTERS = (0x1af00, 0x1b000)                                    # las casillas de objeto con las letras de los diálogos


def pokes(irq: int, language: str) -> list[str]:
    """Las opciones de bc_free que ponen ese idioma al llegar a esa interrupción."""
    v = LANGUAGES[language]
    where = (("ff58b6", 0),) if v is None else (("ff0099", v), ("ff00c9", v), ("ff58c5", v), ("ff58b6", 2 * v + 1))
    return [x for at, value in where for x in ("--poke", f"{irq},{at},{value:x}")]


def origin(name: str, irq: int, games: dict) -> tuple[str, int]:
    """De qué partida es de verdad una marca: las que siguen a otra (play_census.py --resume) son esa otra hasta que se
    desvían, y la misma escena no se cuenta dos veces."""
    while name in games and irq < games[name]["desde"]:
        before = json.loads((sound_play.GAMES / name / "resultado.json").read_text(encoding="utf-8")).get("sigue_a")
        if not before:
            break
        name = before
    return name, irq


def is_boss(code: int, scene: int) -> bool:
    return code == AFTER_BOSS and scene != 0 or (code, scene) == ENDING


def players(a, games: dict) -> dict:
    """Quién juega en cada marca de las partidas en inglés que llegan lejos: {partida: [[interrupción, orden, escena, "bs"], ...]}."""
    if WHO.exists() and not a.again:
        return json.loads(WHO.read_text(encoding="utf-8"))
    marks = {n: sound_play.marks_of(g, games) for n, g in games.items() if not n.startswith(("azar-es-", "azar-pt-"))}
    marks = {n: m for n, m in marks.items() if any(c == AFTER_BOSS and s == DEEP for _, c, s in m)}

    def look(name):
        g, line = games[name], OUT / f"{name}.quien"
        run_free(a.build, f"quien-{name}", marks[name][-1][0] + 10, g["guion"], None, g["eeprom"], ["--watch", PLAYERS, str(line)])
        row = np.fromfile(line, dtype=np.uint8).reshape(-1, 4)
        line.unlink()
        return name, [[i, c, s, "".join(CHARACTERS.get(int(who), "?") if on else "-" for on, who in (row[i][:2], row[i][2:]))]
                      for i, c, s in marks[name]]

    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        out = dict(pool.map(look, sorted(marks, key=lambda n: -marks[n][-1][0])))
    WHO.write_text(json.dumps(dict(sorted(out.items())), indent=None), encoding="utf-8")
    return out


def branches(a) -> list[dict]:
    """Las ramas, todas en inglés: las de las siete partidas y las que faltan para tener a cada pareja después de cada jefe.
    Con --unseen, otras de después de cada jefe, de partidas que no están entre esas."""
    games = {g["partida"]: g for g in sound_play.counted_games()}
    who = players(a, games)
    full = sound_play.STILL.split(",")
    chosen = [(n, i, c, s) for n in full for i, c, s in sound_play.marks_of(games[n], games)]
    pair = {(n, i): "".join(sorted(p)) for n, rows in who.items() for i, _, _, p in rows}
    have = {(c, s, pair.get((n, i))) for n, i, c, s in chosen}
    known, spare = {origin(n, i, games) for n, i, _, _ in chosen}, []
    for n, rows in sorted(who.items()):
        for i, c, s, p in rows:
            if not is_boss(c, s) or origin(n, i, games) in known:
                continue
            known.add(origin(n, i, games))
            if (c, s, "".join(sorted(p))) in have:
                spare.append((n, i, c, s))
            else:
                have.add((c, s, "".join(sorted(p))))
                chosen.append((n, i, c, s))
    if a.unseen:
        chosen, by = [], collections.defaultdict(list)
        for x in spare:
            by[x[2:]].append(x)
        for rows in by.values():                                # salteadas, para que no salgan seguidas las de una misma partida
            step = max(1, len(rows) // a.unseen)
            chosen += rows[step // 2::step][:a.unseen]
    if a.marks == "jefes":
        chosen = [x for x in chosen if is_boss(*x[2:])]
    out = []
    for n, irq, code, scene in chosen:
        g, name, cut = games[n], f"{n.removeprefix('azar-')}-{irq}", irq + 3
        wait = a.end_wait if (code, scene) == ENDING else a.boss_wait if code == AFTER_BOSS and scene else a.wait
        path = OUT / f"{name}.guion"
        script = np.fromfile(g["guion"], dtype=REC)
        end = np.array([(cut, 0xffff, 0xffff, 0xffff, 0), (0xffffffff, 0xffff, 0xffff, 0xffff, 0xffff)], dtype=REC)
        path.write_bytes(script[script["irq"] < cut].tobytes() + end.tobytes())
        out.append(dict(rama=name, partida=n, guion=path, desde=cut, hasta=irq + wait, eeprom=g["eeprom"], jugadores=pair.get((n, irq)),
                        orden=f"{code:04x}", escena=f"{scene:04x}"))
    if a.only:
        out = [b for b in out if b["rama"] in a.only.split(",")]
    return out


def speaks(folder: pathlib.Path) -> bool:
    """Si en el censo de una rama hay letras de diálogo."""
    if not (folder / "casillas.bin").exists():
        sys.exit(f"falta el censo en inglés de {folder.name}: sin --languages, o con en")
    t = np.fromfile(folder / "casillas.bin", dtype="<u4").reshape(-1, 4)
    code = t[(t[:, 0] != 0xffffffff) & (t[:, 1] == 0)][:, 2]
    return bool(np.any((code >= LETTERS[0]) & (code < LETTERS[1])))


def done_before(a, name: str, b: dict) -> tuple[dict, dict] | None:
    """La pasada de esta rama que ya esté en el disco (--resume): entera, más nueva que los paquetes, el guion y la construcción."""
    out = ROOT / "work" / "free" / a.build / (name + a.label)
    newer = [pathlib.Path(a.packs), ROOT / "tools" / "free_run.py", *(ROOT / "work" / "host" / a.build).glob("*.exe")]
    try:
        if (out / "result.json").stat().st_mtime <= max(p.stat().st_mtime for p in newer):
            return None
        result = json.loads((out / "result.json").read_text(encoding="utf-8"))
        video = json.loads((out / "stderr.txt").read_text(encoding="utf-8", errors="replace").strip().splitlines()[-1])
    except (OSError, ValueError, IndexError):
        return None
    same = (result.get("veredicto") == "termina" and result.get("codigo") == 0 and result.get("interrupciones") == b["hasta"]
            and pathlib.Path(result.get("guion") or "").name == pathlib.Path(b["guion"]).name
            and video.get("tramos_del_almacen") == [int(x) for x in a.store.split(",")]
            and video.get("comparadas", 0) > 0 and abs(video["comparadas"] * a.every - video["imagenes"]) < 2 * a.every)
    return (result, video) if same else None


def run(a, b: dict, language: str) -> dict:
    name = PREFIX + (f"{language}-" if language != "en" else "") + b["rama"]
    out = (ROOT / "work" / ("vcheck-b" + a.label) if a.packs else census_folder(language)) / name
    kept = out / "resultado.json"
    if kept.exists() and not a.again and not a.packs:
        old = json.loads(kept.read_text(encoding="utf-8"))
        if old["veredicto"] == "PASA" and (old["desde"], old["hasta"]) == (b["desde"], b["hasta"]) and (out / "casillas.bin").exists():
            return old
    out.mkdir(parents=True, exist_ok=True)
    tiles = out / ("faltan.bin" if a.packs else "casillas.bin")                # las casillas que faltan, o las vistas
    before = done_before(a, name, b) if a.packs and a.resume else None
    for f in [*out.glob("*.ppm"), tiles] if not before else []:
        f.unlink(missing_ok=True)
    extra = ["--vcheck", str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin"), "--vcheck-every", str(a.every), "--vcheck-ppm", str(out),
             "--vcheck-from", str(b["desde"])]
    extra += ["--vcheck-tiles", str(tiles)] + (["--vcheck-packs", a.packs, "--vcheck-store", a.store] if a.packs else [])
    if language != "en":
        extra += pokes(b["desde"], language)
    began = time.time()
    result, v = before or run_free(a.build, name + a.label if a.packs else name, b["hasta"], b["guion"], None, b["eeprom"], extra)
    good = (v.get("comparadas", 0) > 0 and result.get("veredicto") == "termina" and result.get("codigo") == 0
            and not (v["distintas_sin_faltar_nada"] or v["distintas_recien_cargado_el_paquete"]
                     or v["cambios_a_escena_sin_paquete"] or v["ordenes_raras_de_vdp1"] if a.packs
                     else v["distintas_con_prioridades_que_vdp2_si_da"])
            and not result.get("lecturas_del_rom_por_la_vista_que_no_esta") and not result.get("accesos_desconocidos_a_la_placa"))
    row = dict(nombre=name, idioma=language, **{k: b[k] for k in ("rama", "partida", "orden", "escena", "jugadores", "desde", "hasta")},
               veredicto="PASA" if good else "FALLA", ejecucion_libre=result.get("veredicto"), fallo=result.get("fallo", ""),
               codigo=result.get("codigo"), segundos=round(time.time() - began, 1), video=v)
    if a.packs:
        if tiles.exists() and not tiles.stat().st_size:
            tiles.unlink()
        try:
            out.rmdir()                                         # solo queda la carpeta si falta algo o hay imágenes que mirar
        except OSError:
            pass
        return row
    if not good:
        (out / "casillas.bin").unlink(missing_ok=True)          # una rama que falla no entra en los paquetes
    kept.write_text(json.dumps(row, indent=1, ensure_ascii=False), encoding="utf-8")
    return row


def missing(rows: list) -> tuple[int, int, float, int]:
    lost = sum(r["video"].get("faltas_de_objeto", 0) for r in rows)
    shown = lost + sum(r["video"].get("objetos_en_lista", 0) for r in rows)
    return lost, shown, 100 * lost / max(shown, 1), sum(r["video"].get("faltas_de_fondo", 0) for r in rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--languages", default="en,es,pt")
    ap.add_argument("--marks", choices=("todas", "jefes"), default="todas", help="jefes: solo las de después de un jefe y el final")
    ap.add_argument("--only", help="solo estas ramas (PARTIDA-INTERRUPCIÓN, sin «azar-»)")
    ap.add_argument("--unseen", type=int, default=0, help="con --packs: tantas ramas por jefe que no estén en el censo")
    ap.add_argument("--wait", type=int, default=3600)
    ap.add_argument("--boss-wait", type=int, default=4500)
    ap.add_argument("--end-wait", type=int, default=13000)
    ap.add_argument("--packs", help="PACKS.BIN: mide con el escritor de pantalla de la consola y esos paquetes")
    ap.add_argument("--store", help="con --packs: A,B, los bytes de los dos tramos del almacén de la consola que se imita")
    ap.add_argument("--saturn-build", type=pathlib.Path, help="con --packs: el almacén se toma del build.json de esta carpeta")
    ap.add_argument("--label", default="", help="con --packs: sufijo de la carpeta de resultados (work/vcheck-bSUFIJO)")
    ap.add_argument("--every", type=int, default=50, help="compara con el modelo de la placa una imagen de cada tantas")
    ap.add_argument("--build", default="f2-5-n900x")
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--again", action="store_true", help="repite las que ya estén hechas")
    ap.add_argument("--resume", action="store_true", help="con --packs: sigue una batería cortada con las pasadas que ya estén en el disco")
    a = ap.parse_args(argv)
    languages = a.languages.split(",")
    if set(languages) - set(LANGUAGES):
        sys.exit(f"--languages: {','.join(LANGUAGES)}")
    if a.packs and a.saturn_build:
        room = json.loads((a.saturn_build / "build.json").read_text(encoding="utf-8"))["almacen"]
        a.store = f"{room['ram_baja_bytes']},{room['cartucho_bytes']}"
    if a.packs and not a.store or a.unseen and not a.packs:
        sys.exit("--packs pide el tamaño del almacén (--store A,B o --saturn-build CARPETA), y --unseen es para medir con --packs")
    OUT.mkdir(parents=True, exist_ok=True)
    began, rows = time.time(), []
    trunk = branches(a)

    def go(jobs):
        jobs = sorted(jobs, key=lambda j: -j[0]["hasta"])       # las largas primero
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            for r in pool.map(lambda j: run(a, *j), jobs):
                rows.append(r)
                if r["veredicto"] != "PASA" or len(rows) % 50 == 0:
                    print(f"{len(rows)} hechas, {time.time() - began:.0f} s", r["nombre"] if r["veredicto"] != "PASA" else "", r["fallo"], flush=True)

    if a.unseen:
        go([(b, languages[n % len(languages)]) for n, b in enumerate(trunk)])
    else:
        others = [x for x in languages if x != "en"]
        if "en" in languages:
            go([(b, "en") for b in trunk])
        with_text, seen = [], collections.Counter()
        for b in trunk if others else []:
            if not is_boss(int(b["orden"], 16), int(b["escena"], 16)):
                if seen[b["orden"], b["escena"]] == OTHERS or not speaks(ROOT / "work" / "vcheck" / (PREFIX + b["rama"])):
                    continue
                seen[b["orden"], b["escena"]] += 1
            with_text.append(b)
        go([(b, x) for x in others for b in with_text])
    bad = [r["nombre"] for r in rows if r["veredicto"] != "PASA"]
    count = collections.Counter(r["idioma"] for r in rows)
    said = dict(veredicto="FALLA" if bad else "PASA", ramas=len(rows), por_idioma=dict(count), interrupciones=sum(r["hasta"] - r["desde"] for r in rows))
    if a.packs:
        groups = collections.defaultdict(list)
        for r in rows:
            groups[(r["escena"], r["orden"]) if a.marks == "jefes" or a.unseen else (r["escena"], "")].append(r)
        table = {}
        for (scene, code), g in sorted(groups.items()):
            lost, shown, pct, back = missing(g)
            worst = max(g, key=lambda r: missing([r])[2])
            table[f"{scene} {code}".strip()] = dict(ramas=len(g), faltan=lost, de=shown, pct=round(pct, 3), de_fondo=back,
                                                   la_peor=worst["nombre"], la_peor_pct=round(missing([worst])[2], 3))
            print(f"{scene} {code:4}  {len(g):4} ramas  faltan {lost:9} de {shown:10} ({pct:7.3f} %), de fondo {back:6}; "
                  f"la peor {missing([worst])[2]:6.2f} % {worst['nombre']}")
        lost, shown, pct, back = missing(rows)
        keys = ("imagenes", "comparadas", "distintas_sin_faltar_nada", "distintas_recien_cargado_el_paquete", "imagenes_con_casillas_que_faltan",
                "paquetes_cargados", "cambios_a_escena_sin_paquete", "casillas_sin_sitio_de_cache", "listas_recortadas",
                "imagenes_con_fondos_parecidos", "distintas_por_los_fondos_parecidos", "puntos_distintos_en_esas")
        said.update(paquetes=a.packs, almacen=a.store, faltan=lost, de=shown, pct=round(pct, 4), de_fondo=back,
                    **{k: sum(r["video"].get(k, 0) for r in rows) for k in keys})
        folder = ROOT / "work" / ("vcheck-b" + a.label)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / ("escenas-nuevas.json" if a.unseen else "escenas.json")).write_text(
            json.dumps(dict(said, construccion=a.build, una_de_cada=a.every, por_escena=table, detalle=rows), indent=1, ensure_ascii=False), encoding="utf-8")
    elif not a.only:
        (OUT / "resumen.json").write_text(json.dumps(dict(said, construccion=a.build, detalle=rows), indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(dict(said, segundos=round(time.time() - began)), ensure_ascii=False))
    print("ESCENAS SIN SALTAR:", "PASA" if not bad else "FALLA " + " ".join(bad[:12]))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
