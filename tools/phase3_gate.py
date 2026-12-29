#!/usr/bin/env python3
"""Puerta de la fase 3: el juego traducido, en el PC, contra las capturas de MAME, peldaño a peldaño.

uso: phase3_gate.py --map NOMBRE [--only N] [--jobs N]

Comprueba, y deja escrito en work/host/NOMBRE/puerta.json:
  recibos     la traducción "host" está al día con su mapa y bc_host.exe es el que sale de esas fuentes (build.json)
  sitios      tools/host_sites.py: lo que el planificador nativo da por hecho del programa se cumple
  saltos      tools/tail_check.py: ninguna rutina con saltos de cola pasa la dirección de una variable local (lo
              que impediría al compilador convertirlos en saltos y haría crecer la pila nativa de una tarea)
  controles   tools/host_control.py: los fallos metidos a propósito se detectan todos
  escalera    cada captura de cada peldaño pasa entera por bc_host.exe (memoria, vídeo, objetos y entrada y salida
              iguales a MAME en todas las interrupciones) y además llega hasta donde dice el peldaño:
                1  modo demostración
                2  nivel 1 hasta pasar el jefe, con KO y continuar (un jugador)
                3  el juego entero hasta pasar el final (dos jugadores): los siete niveles, el tramo que sigue al
                   jefe final y el principio de otra partida
                4  otras partidas: dos jugadores, cuatro jugadores (también el juego entero), idiomas y regiones
                5  partidas que se pierden (un jugador sin créditos, con la demostración detrás; dos jugadores en
                   el nivel 3 y cuatro en el nivel 1, con créditos) y la demostración entera, dos vueltas
Sale con 0 si todo pasa. Las capturas se graban con tools/golden3_run.py (lista en CAPTURES, con sus órdenes).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import translate  # noqa: E402

PY = sys.executable
ENV = dict(os.environ, PYTHONIOENCODING="utf-8")     # los programas hijos escriben en UTF-8 y así se lee

# nombre de la captura -> opciones de golden3_run.py con que se grabó (para rehacerla) y qué es
CAPTURES = {
    "f3-attract": (["--last", "12000"], "demostración, 200 s"),
    "f3-1p-s11": (["--route", "work/routes/fuzz-1p-s11.txt", "--last", "90000"], "un jugador, 25 min"),
    "f3-2p-s24": (["--route", "work/routes/fuzz-2p-s24.txt", "--last", "220000"], "dos jugadores, 61 min"),
    "f3-2p-s12": (["--route", "work/routes/fuzz-2p-s12.txt", "--last", "90000"], "dos jugadores, 25 min"),
    "f3-2p-s14": (["--route", "work/routes/fuzz-2p-s14.txt", "--last", "90000"], "dos jugadores, 25 min"),
    "f3-4p-s23": (["--route", "work/routes/fuzz-4p-s23.txt", "--last", "220000", "--nvram", "4p"], "cuatro jugadores, 61 min"),
    "f3-es-s2": (["--route", "work/routes/fuzz-2p-s2.txt", "--last", "36000", "--nvram", "es"], "dos jugadores en español, 10 min"),
    "f3-pt-s2": (["--route", "work/routes/fuzz-2p-s2.txt", "--last", "36000", "--nvram", "pt"], "dos jugadores en portugués, 10 min"),
    "f3-jp-s2": (["--route", "work/routes/fuzz-2p-s2.txt", "--last", "36000", "--region-byte", "00"], "dos jugadores, región japonesa, 10 min"),
    "f3-as-s2": (["--route", "work/routes/fuzz-2p-s2.txt", "--last", "36000", "--region-byte", "02"], "dos jugadores, región asiática, 10 min"),
    # Fase 4: lo que las partidas de arriba no pisan. Las rutas de las que se pierden son una ruta de arriba cortada:
    # desde el corte no se pulsa nada (pierde-2p: fuzz-2p-s12 hasta la imagen 31217; pierde-4p: fuzz-4p-s23 hasta la 2502).
    "f4-attract2": (["--last", "28000"], "demostración, dos vueltas, 8 min"),
    "f4-pierde-1p": (["--route", "work/routes/pierde-1p.txt", "--last", "24000"], "un jugador sin créditos que pierde, 7 min"),
    "f4-pierde-2p": (["--route", "work/routes/pierde-2p.txt", "--last", "62000"], "dos jugadores que pierden en el nivel 3, 17 min"),
    "f4-pierde-4p": (["--route", "work/routes/pierde-4p.txt", "--last", "9100", "--nvram", "4p"], "cuatro jugadores que pierden en el nivel 1, 2,5 min"),
    # Alien Green desde el nivel 1, que ninguna de las de arriba lleva. Rutas de tools/play_census.py --route.
    "f4-azar-go": (["--route", "work/routes/azar-go.txt", "--last", "90000"], "dos jugadores, Alien Green y Pink Ostrich, 20 min"),
    "f4-azar-bg": (["--route", "work/routes/azar-bg.txt", "--last", "90000"], "dos jugadores, Cyber Blue y Alien Green, 20 min"),
}


def levels(result: dict) -> list:
    """Niveles por los que pasa la partida desde el primer crédito (0 = nivel 1), sin repetir seguidos."""
    return [int(item.split("@")[0]) for item in result.get("niveles", "").split() if "@" in item]


def reached_level_2(result: dict) -> str:
    seq = levels(result)
    if 0 not in seq or 1 not in seq[seq.index(0):]:
        return "no pasa del nivel 1"
    if result.get("ko_jugador1", 0) < 1:
        return "sin ningún KO del jugador 1"
    if result.get("creditos_usados", 0) < 2:
        return "sin continuar (menos de dos créditos gastados)"
    return ""


def zones(result: dict) -> list:
    """Pares (nivel, zona) por los que pasa la partida desde el primer crédito, con la interrupción en que empiezan."""
    out = []
    for item in result.get("zonas", "").split():
        if "@" in item and "." in item:
            pair, irq = item.split("@")
            out.append((int(pair.split(".")[0]), int(pair.split(".")[1]), int(irq)))
    return out


FINAL = (6, 4)      # nivel 7, zona 4: el tramo que sigue al jefe final (285 imágenes: huida, créditos); fase 1, sección 7


def whole_game(result: dict) -> str:
    """Los siete niveles en orden, el tramo final del nivel 7 y, después, otra partida: el final ha pasado."""
    seq = levels(result)
    want = list(range(7))
    if not any(seq[start:start + 7] == want for start in range(len(seq))):
        return "no recorre los siete niveles en orden: " + " ".join(map(str, seq[:24]))
    z = zones(result)
    at = next((k for k, (level, zone, _) in enumerate(z) if (level, zone) == FINAL), None)
    if at is None:
        return "llega al nivel 7 pero no al tramo final (lo que sigue al jefe final)"
    if not any(level == 0 for level, _, _ in z[at + 1:]):
        return "la captura acaba antes de empezar otra partida tras el final"
    return ""


def ending_at(result: dict):
    return next((irq for level, zone, irq in zones(result) if (level, zone) == FINAL), None)


def four_players(result: dict) -> str:
    if result.get("ajuste_cuatro_jugadores") != 1:
        return "la recreativa no está ajustada a cuatro jugadores"
    return whole_game(result)


def then_attract(result: dict) -> str:
    """Tras la partida vienen las escenas de la demostración: la 0.4 solo sale en ella, casi al final de la vuelta."""
    z = zones(result)
    if not z or (z[0][0], z[0][1]) != (0, 0):
        return "no empieza una partida en el nivel 1"
    if not any((level, zone) == (0, 4) for level, zone, _ in z[1:]):
        return "tras la partida no llega la demostración (no pasa por la escena 0.4)"
    return ""


def lost_in(level: int, four: bool = False):
    """La partida se queda en ese nivel (0 = nivel 1) hasta el final de la captura, con algún KO."""
    def check(result: dict) -> str:
        seq = levels(result)
        if not seq or seq[-1] != level:
            return f"no acaba en el nivel {level + 1}: " + " ".join(map(str, seq[-8:]))
        if result.get("ko_jugador1", 0) < 1:
            return "sin ningún KO del jugador 1"
        if four and result.get("ajuste_cuatro_jugadores") != 1:
            return "la recreativa no está ajustada a cuatro jugadores"
        return ""
    return check


def region(byte: int):
    return lambda result: "" if result.get("byte_de_region") == byte else f"byte de región {result.get('byte_de_region')}, se esperaba {byte}"


LADDER = [
    (1, "modo demostración limpio", [("f3-attract", None)]),
    (2, "nivel 1 hasta pasar el jefe, con KO y continuar", [("f3-1p-s11", reached_level_2)]),
    (3, "el juego entero hasta pasar el final", [("f3-2p-s24", whole_game)]),
    (4, "otras partidas: dos y cuatro jugadores, idiomas y regiones",
     [("f3-2p-s12", None), ("f3-2p-s14", None), ("f3-4p-s23", four_players), ("f3-es-s2", None), ("f3-pt-s2", None),
      ("f3-jp-s2", region(0)), ("f3-as-s2", region(2))]),
    (5, "partidas que se pierden y la demostración entera",
     [("f4-attract2", None), ("f4-pierde-1p", then_attract), ("f4-pierde-2p", lost_in(2)), ("f4-pierde-4p", lost_in(0, True))]),
    (6, "Alien Green desde el nivel 1, con otros dos", [("f4-azar-go", reached_level_2), ("f4-azar-bg", reached_level_2)]),
]


def run_golden(map_name: str, golden: str) -> dict:
    r = subprocess.run([PY, "-B", str(ROOT / "tools" / "host_run.py"), "--map", map_name, "--golden", golden, "--show", "0"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=ENV)
    try:
        result = json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        result = dict(veredicto="sin resultado: " + (r.stdout + r.stderr)[-300:])
    result["codigo"] = r.returncode
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--only", type=int, action="append", help="solo ese peldaño (se puede repetir)")
    ap.add_argument("--jobs", type=int, default=4)
    a = ap.parse_args(argv)
    start = time.time()
    host = ROOT / "work" / "host" / a.map
    report = dict(mapa=a.map, pasos={})
    ok = True

    def step(name, passed, detail):
        nonlocal ok
        ok = ok and passed
        report["pasos"][name] = dict(pasa=passed, detalle=detail)
        print(("PASA   " if passed else "NO PASA") + f"  {name}: {detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)}")

    # recibos
    stale = translate.check(ROOT / "work" / "lift" / f"{a.map}-host")
    build = json.loads((host / "build.json").read_text(encoding="utf-8")) if (host / "build.json").exists() else None
    if build is None:
        stale.append("falta build.json: construye con tools/build_host.py")
    else:
        for name, digest in build["entradas"].items():
            if translate.sha(ROOT / name) != digest:
                stale.append(f"ha cambiado {name} desde que se construyó bc_host.exe")
        if translate.sha(host / "bc_host.exe") != build["salida"]["bc_host.exe"]:
            stale.append("bc_host.exe no es el de build.json")
    step("recibos", not stale, "al día" if not stale else "; ".join(stale))

    r = subprocess.run([PY, "-B", str(ROOT / "tools" / "host_sites.py"), "--map", a.map], capture_output=True, text=True, encoding="utf-8", errors="replace", env=ENV)
    step("sitios", r.returncode == 0, r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-200:])

    r = subprocess.run([PY, "-B", str(ROOT / "tools" / "tail_check.py"), "--lift", str(ROOT / "work" / "lift" / f"{a.map}-host")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=ENV)
    step("saltos de cola", r.returncode == 0, r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-200:])

    r = subprocess.run([PY, "-B", str(ROOT / "tools" / "host_control.py"), "--map", a.map], capture_output=True, text=True, encoding="utf-8", errors="replace", env=ENV)
    step("controles", r.returncode == 0, r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-200:])

    # escalera
    wanted = [(n, title, items) for n, title, items in LADDER if not a.only or n in a.only]
    names = [g for _, _, items in wanted for g, _ in items]
    missing = [g for g in names if not (ROOT / "work" / "mame" / g / "golden3.bin").exists()]
    results = {}
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for g, res in zip([g for g in names if g not in missing], pool.map(lambda g: run_golden(a.map, g), [g for g in names if g not in missing])):
            results[g] = res
    covered = set()
    for n, title, items in wanted:
        rows, passed = [], True
        for g, need in items:
            if g in missing:
                rows.append(f"{g}: sin grabar (golden3_run.py --name {g} {' '.join(CAPTURES[g][0])})")
                passed = False
                continue
            res = results[g]
            why = "" if res.get("codigo") == 0 and res.get("veredicto") == "pasa" else f"{res.get('veredicto')} en la interrupción {res.get('interrupciones')}"
            if not why and need:
                why = need(res)
            passed = passed and not why
            rows.append(f"{g} ({CAPTURES[g][1]}): " + (why or f"{res['interrupciones']} interrupciones iguales, "
                                                       f"{res['banderas_comprobadas']} con banderas comprobadas") +
                        (f"; niveles {' '.join(str(x + 1) for x in levels(res))}" if levels(res) else "") +
                        (f"; final del juego en la interrupción {ending_at(res)}" if ending_at(res) is not None else ""))
            cover = host / "runs" / g / "cover.txt"
            if cover.exists():
                covered |= set(cover.read_text().split())
        step(f"peldaño {n}: {title}", passed, " | ".join(rows))
    report["capturas"] = results
    cfg = json.loads((ROOT / "work" / "static" / a.map / "cfg.json").read_text())
    in_map = sum(1 for x in covered if x in cfg["seen"])
    report["instrucciones_ejecutadas"] = dict(distintas=len(covered), del_mapa=in_map, mapa=len(cfg["seen"]))
    report["pasa"] = ok
    report["segundos"] = round(time.time() - start)
    (host / "puerta.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"instrucciones distintas ejecutadas en el comprobador: {len(covered)} ({in_map} de las {len(cfg['seen'])} del mapa)")
    print("PUERTA DE LA FASE 3:", "PASA" if ok else "NO PASA", f"({report['segundos']} s)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
