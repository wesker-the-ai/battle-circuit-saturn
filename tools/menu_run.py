#!/usr/bin/env python3
"""Los recorridos de tools/menu_check.py en la consola emulada: la portada de Saturn con sus mandos de verdad (fase 4).

uso: menu_run.py --build work/saturn/NOMBRE [--only jugar,cuatro | --random byos-s1,by-s2-ja [--stop 20000]] [--jobs 6]
                 [--pc-build f2-5] [--shots] [--sheet] [--slack 1.6] [--strict] [--fifty] [--second [--stick]] [--vdp1]
                 [--ram IMAGEN|ceros] [--ram-start IMAGEN] [--tag ETIQUETA]

NOMBRE es un disco con la portada (tools/build_saturn.py, BC_MENU) y registro (M_LOG, REC_ROOM). Cada recorrido se hace con
tools/saturn_run.py: los mandos se pulsan en las mismas interrupciones que en el PC (contando reinicios) y entran por el
SMPC, un mando en cada puerto o, si hacen falta más de dos, un multitap en el puerto 1. Se comprueba que la consola da lo
mismo que el PC con lo que ella ha apuntado (sumas, imagen, sonido, memoria guardada), que a cada jugador le llega lo que
se pulsa en su mando y que la portada acaba como tiene que acabar (lo que espera tools/menu_check.py; ahí está también
qué es --random). Donde el recorrido guarda algo en la memoria de la consola, se enciende otra vez con ella y tiene que
leerlo. Además de los de menu_check están los de plugs, que solo tienen sentido aquí: los mandos enchufados de otras
maneras.

Con un disco de juego (M_NO_HASH), que ni suma ni apunta las entradas, no hay con qué comparar: solo se mira que llega al
final con lo que se le ha pedido puesto y se mide, con las casillas de objeto que faltan y la velocidad sin las cargas. Si
además lleva M_LOG=8192, que apunta la hora de cada interrupción, sale la velocidad de cada diez segundos.

--shots guarda la pantalla en las interrupciones que mira menu_check; --sheet las junta en NOMBRE/portada-N.png.
--slack: imágenes de emulador por interrupción que se dan de tope.
--strict: con el emulador que apunta los accesos a memoria que en una consola fallan (tools/saturn_run.py).
--fifty: en una consola europea, de 50 imágenes por segundo. Ahí la memoria de vídeo del final no tiene por qué ser la del PC: de los
barridos con dos interrupciones, la consola no hace los fondos de la segunda, y en lo que no se ve queda lo de antes. Lo que se
mira es la última imagen, punto por punto (last_picture).
--second: en Beetle Saturn, el otro emulador (tools/saturn_run.py). --stick: ahí, con mandos 3D, y las direcciones con su
palanca en vez de con la cruz. --vdp1: si VDP1 acaba de pintar cada imagen a tiempo (pintado_de_vdp1).
--ram, --ram-start: con la memoria sin borrar al encender y al arrancar el programa (tools/saturn_run.py, fase 6); también
al encender otra vez con lo guardado. --tag: se añade al nombre de cada recorrido y al del resumen (portada-ETIQUETA.json),
para no pisar los de siempre.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import subprocess
import sys

import numpy as np

import menu_check

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
KEY = {"R": 1, "L": 2, "D": 4, "U": 8, "A": 0x10, "B": 0x20, "C": 0x40, "X": 0x80, "Y": 0x100, "Z": 0x200, "l": 0x400, "r": 0x800, "S": 0x1000}
STICK = {"R": ">", "L": "<", "D": "v", "U": "^"}
LOADING = 2600                                  # imágenes desde que se enciende hasta que el juego arranca, con margen
LOAD, SPAN = 20, 600                            # en pace: barridos a partir de los que es una carga, e interrupciones por tramo (10 s)


def pad_lines(held: list, where: list, stick: bool = False) -> str:
    out = []
    for first, end, pad, bits in sorted(held):
        keys = "".join(STICK.get(k, k) if stick else k for k, b in KEY.items() if bits & b)
        out.append(f"{first} {end - 1} {where[pad]}{keys}")
    return "\n".join(out) + "\n"


def plugs() -> dict:
    """nombre -> (recorrido, dónde está el mando de cada jugador, qué hay enchufado, ratos de cada jugador sin su mando)"""
    four = menu_check.scenarios()["cuatro"]
    game = menu_check.random_game("byos-s3", 3200)
    out, back = game[1] - 2200, game[1] - 1200
    return {"multitap-en-el-2": (four, ["1", "p21", "p22", "p23"], "2:3F", []),
            "multitap-con-huecos": (four, ["p12", "p13", "p15", "p16"], "1:36", []),
            "dos-multitap": (four, ["p14", "p21", "p24", "p26"], "1:08,2:29", []),
            "desenchufar": (game, ["p11", "p12", "p13", "p14"], f"1:0F@{out}:0D@{back}:0F", [(1, out, back)])}


def timeline(blob: bytes, stop: int) -> np.ndarray:
    """Lo pulsado en cada mando en cada interrupción, de unos registros como los de --menu."""
    rec = np.frombuffer(blob[:len(blob) // 12 * 12], dtype=[("at", ">u4"), ("pad", ">u2", 4)])
    rec = rec[rec["at"] < stop]
    return rec["pad"][np.searchsorted(rec["at"], np.arange(stop), "right") - 1]


def launch(a, name: str, pads: str, stop: int, more: list, tap: str) -> tuple:
    folder, name = a.build / "mandos", name + "-segundo" * a.second + a.suffix
    folder.mkdir(exist_ok=True)
    (folder / f"{name}.txt").write_text(pads, encoding="ascii")
    cmd = [PY, "-B", str(ROOT / "tools" / "saturn_run.py"), "--build", str(a.build), "--pc-build", a.pc_build, "--tag", name, "--by-irq",
           "--pads", str(folder / f"{name}.txt"), "--stop", str(stop), "--frames", str(LOADING + int(stop * a.slack)), *more]
    if tap:
        cmd += ["--tap", tap]
    cmd += ["--strict"] * a.strict + ["--fifty"] * a.fifty + ["--second"] * a.second
    cmd += ["--vdp1"] * a.vdp1 + ["--sign-shots"] * a.sign_shots
    cmd += (["--ram", a.ram] if a.ram else []) + (["--ram-start", a.ram_start] if a.ram_start else [])
    if a.stick:
        cmd += ["--device", ",".join(f"{w}:3d" for w in (["p11", "p12", "p13", "p14"] if tap else ["1", "2"]))]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="cp1252", errors="replace", stdin=subprocess.DEVNULL)
    out = a.build / f"run-{name}"
    try:
        return json.loads((out / "resultado.json").read_text(encoding="utf-8")), out
    except (OSError, ValueError):
        return dict(veredicto="sin resultado", salida=(r.stdout + r.stderr)[-800:]), out


def last_picture(a, name: str, out: pathlib.Path, total: int, more: list) -> str:
    """La última imagen de una pasada a 50 contra el PC por partes (tools/frame_check.py): tiene que ser, punto por punto, los fondos
    de una de las dos últimas interrupciones con los objetos de una de ellas. Devuelve lo que no cuadra, o nada."""
    import shutil

    import frame_check
    store, cd = json.loads((a.build / "build.json").read_text(encoding="utf-8"))["almacen"], a.build / "cd"
    tag = f"ultima-{a.build.name}-{name}"
    pc, mine, wanted = ROOT / "work" / "vcheck" / tag, out / "pc-partes", range(max(total - 2, 1), total + 2)
    shutil.rmtree(pc, ignore_errors=True)
    mine.mkdir(exist_ok=True)
    language = more[more.index("--console-language") + 1] if "--console-language" in more else 0
    saved = out / "pc" / "al-encender.bin"
    # Dos interrupciones de más: los objetos de una lista salen con los fondos de la siguiente.
    frame_check.run(["tools/free_run.py", "--build", a.pc_build, "--menu", out / "guion-consola.bin", "--menu-out", mine, "--stop", total + 2, "--tag", tag, "--show", 0,
                     "--vcheck", "work/dumps/batcir/gfx.bin", "--vcheck-every", 1000000, "--vcheck-ppm", pc, "--vcheck-packs", cd / "PACKS.BIN",
                     "--vcheck-packs-japan", cd / "PACKSJ.BIN", "--vcheck-store", f"{store['ram_baja_bytes']},{store['cartucho_bytes']}", "--vcheck-parts",
                     "--vcheck-show", ",".join(map(str, wanted)), "--regions", cd / "REGION.BIN", "--saturn-sound", cd / "SOUND.BIN",
                     "--saturn-sound-japan", cd / "SOUNDJ.BIN", "--console-language", language, *(["--memory", saved] if saved.exists() else [])])
    have = {k: frame_check.Parts(pc / f"{k:06d}-partes.bin") for k in wanted if (pc / f"{k:06d}-partes.bin").exists()}
    shutil.rmtree(pc, ignore_errors=True)
    shots = sorted(out.glob("y_*.ppm"), key=lambda p: int(p.stem[2:]))
    if len(have) < 4 or not shots:
        return "no hay con qué mirar la última imagen"
    window = frame_check.Window([frame_check.picture(shots[-1])], have, [total - 1])
    wrong = min(window.cost(0, b, o)[0] for b in (total - 2, total - 1) for o in (total - 2, total - 1))
    return f"la última imagen no es la del PC: {wrong} puntos" if wrong else ""


def pace(out: pathlib.Path, hertz: float) -> dict:
    """La velocidad de la pelea, por la hora de cada interrupción. Solo si el disco las apunta todas (M_LOG=8192): lo
    que se descuenta son las cargas, que son los únicos saltos de más de LOAD barridos entre dos interrupciones."""
    at = out / "tiempos.bin"
    if not at.exists() or at.stat().st_size < 4 * 2000:
        return {}
    blanks = np.unwrap((np.fromfile(at, "<u4") >> 16).astype(np.float64), period=65536.0).astype(np.int64)
    step = np.diff(blanks)
    loads = np.flatnonzero(step > LOAD)
    step = np.where(step > LOAD, 1, step)
    runs = [step[i:i + SPAN] for i in range(0, step.size - SPAN + 1, SPAN)]
    speeds = [round(hertz * SPAN / int(r.sum()), 1) for r in runs]
    return dict(cargas_tras_la_interrupcion=[int(x) for x in loads], tramos_de=SPAN, velocidad_por_tramos=speeds)


def measure(a, name: str, got: dict, expect: dict) -> dict:
    """Lo que se puede mirar en un disco de juego."""
    video, front = got.get("video") or {}, (got.get("portada") or {}).get("consola") or {}
    bad = [] if got.get("fase") == "terminado" else [f"{got.get('fase')} {got.get('fallo', '')} {got.get('salida', '')}"]
    if front.get("fase") != expect["fase"]:
        bad.append(f"fase: {front.get('fase')}, y se esperaba {expect['fase']}")
    if a.strict and (got.get("accesos") or {}).get("fuera_de_su_sitio") != 0:
        bad.append(f"accesos fuera de su sitio: {got.get('accesos')}")
    if bad:
        return dict(nombre=name, pasa=False, motivos=bad)
    total, lost, listed = front["interrupciones_en_total"], video["faltas_de_objeto"], video["objetos_en_lista"]
    fields = got["velocidad"]["imagenes_del_juego"] - video["barridos_cargando_paquetes"]
    hertz = 49.92 if a.fifty else 59.94
    return dict(nombre=name, pasa=True, motivos=[], interrupciones=total, reinicios=front["reinicios"], mandos=got.get("mandos_vistos"),
                barridos_del_ultimo_reinicio=got["portada"].get("barridos_del_ultimo_reinicio"), segundos=got.get("segundos_del_emulador"),
                velocidad=round(hertz * total / max(fields, 1), 1), segundos_cargando=round(video["barridos_cargando_paquetes"] / hertz, 1),
                tarde_de_cada_100=round(100 * got["interrupciones_con_el_trabajo_acabado_tarde"] / max(got["interrupciones"], 1), 1),
                faltan_de_cada_100=round(100 * lost / max(lost + listed, 1), 3), **pace(a.build / f"run-{name}{'-segundo' * a.second}{a.suffix}", hertz))


def check(a, name: str, scenario: tuple) -> dict:
    away = []
    if len(scenario) == 4:
        scenario, where, tap, away = scenario
        pads, stop, expect, shots, more = scenario
    else:
        pads, stop, expect, shots, more = scenario
        tap = "1:3F" if any(pad > 1 for _, _, pad, _ in pads.held) else ""
        where = ["p11", "p12", "p13", "p14"] if tap else ["1", "2"]
    more = [x for i, x in enumerate(more) if x != "--unlock-test" and not (i and more[i - 1] == "--unlock-test")]   # eso lo lleva el disco
    extra = list(more) + (["--shots", ",".join(map(str, shots))] if a.shots else [])
    got, out = launch(a, name, pad_lines(pads.held, where, a.stick), stop, extra, tap)
    if a.plain:
        return measure(a, name, got, expect)
    bad = []
    if got.get("apunte_de_entradas_lleno"):         # el PC repite lo que apuntó la consola: si no cupo, no hay con qué comparar
        bad.append(f"la prueba no vale: el apunte de entradas de la consola se llenó ({got.get('cambios_de_entrada_apuntados')} cambios); hay que parar antes")
    if got.get("veredicto") != "IGUAL QUE EL PC":
        bad.append(f"{got.get('veredicto')} {got.get('fallo', '')} {got.get('salida', '')}".strip())
    if a.strict and (got.get("accesos") or {}).get("fuera_de_su_sitio") != 0:
        bad.append(f"accesos fuera de su sitio: {got.get('accesos')}")
    video, front = got.get("video") or {}, got.get("portada") or {}
    memory = video.get("memoria_contra_el_pc") or {}
    if a.fifty and memory:
        wrong = last_picture(a, name, out, (got.get("portada") or {}).get("consola", {}).get("interrupciones_en_total") or stop, extra)
        if wrong:
            bad.append(wrong)
    elif memory and not memory.get("igual"):
        bad.append("la memoria de vídeo no es la del PC: " + ", ".join(f"{k} {v['bytes_distintos']}" for k, v in memory.items()
                                                                        if isinstance(v, dict) and v["bytes_distintos"]))
    if got.get("sonido") and not got["sonido"]["igual_que_el_pc"]:
        bad.append(f"el sonido no es el del PC: {got['sonido']['contadores_distintos']}")
    if (out / "guion-consola.bin").exists():
        seen, asked = timeline((out / "guion-consola.bin").read_bytes(), stop), timeline(pads.blob(), stop).copy()
        for pad, first, end in away:
            asked[first:end, pad] = 0
        same = seen == asked                        # la consola mira los mandos una vez por barrido: un cambio puede llegar hasta tres después
        for late in range(1, 4):
            same[late:] |= seen[late:] == asked[:-late]
        good = 100 * same.mean(axis=0)
        if good.min() < 97:
            bad.append(f"a los jugadores no les llega lo que se pulsa: {good.round(1).tolist()} % del tiempo")
    state = {}
    if (out / "pc" / "estado.json").exists() and (out / "pc" / "ram.bin").exists():
        state = json.loads((out / "pc" / "estado.json").read_text(encoding="utf-8"))
        ram = (out / "pc" / "ram.bin").read_bytes()
        seen, want = menu_check.outcome(state, ram), menu_check.wanted(expect, *((a.build / "cd" / f).exists() for f in ("PACKSJ.BIN", "SOUNDJ.BIN")))
        for k, v in want.items():
            if seen[k] != v:
                bad.append(f"{k}: {seen[k]}, y se esperaba {v}")
        if (front.get("memoria") or {}).get("bytes_guardados"):         # encender otra vez con lo guardado
            again, where = launch(a, name + "-despues", "", 420, ["--bram", str(out / "memoria.bin")], "")
            if again.get("veredicto") != "IGUAL QUE EL PC":
                bad.append(f"al encender otra vez: {again.get('veredicto')} {again.get('salida', '')}")
            else:
                after = json.loads((where / "pc" / "estado.json").read_text(encoding="utf-8"))
                if after["ajustes"] != want["ajustes"]:
                    bad.append(f"leído al encender: {after['ajustes']}")
                if menu_check.table((where / "pc" / "ram.bin").read_bytes()) != menu_check.table(ram):
                    bad.append("la clasificación leída al encender no es la guardada")
    speed = got.get("velocidad") or {}
    return dict(nombre=name, pasa=not bad, motivos=bad, interrupciones=got.get("interrupciones"), reinicios=state.get("reinicios"),
                barridos_del_ultimo_reinicio=front.get("barridos_del_ultimo_reinicio"), entradas=got.get("cambios_de_entrada_apuntados"),
                mandos=got.get("mandos_vistos"), pila_de_tarea=got.get("pila_de_tarea_minimo_libre"),
                pila_principal=got.get("pila_principal_sin_tocar_desde_el_final_de_lo_enlazado"),
                velocidad=speed.get("interrupciones_por_segundo"), segundos=got.get("segundos_del_emulador"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True, type=pathlib.Path)
    ap.add_argument("--pc-build", default="f2-5")
    ap.add_argument("--only")
    ap.add_argument("--random")
    ap.add_argument("--stop", type=int, default=20000)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--shots", action="store_true")
    ap.add_argument("--sheet", action="store_true")
    ap.add_argument("--slack", type=float, default=1.6)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--fifty", action="store_true")
    ap.add_argument("--second", action="store_true")
    ap.add_argument("--stick", action="store_true")
    ap.add_argument("--vdp1", action="store_true")
    ap.add_argument("--sign-shots", action="store_true", help="con --second: capturas de cada letrero de carga (tools/saturn_run.py)")
    ap.add_argument("--ram")
    ap.add_argument("--ram-start")
    ap.add_argument("--tag")
    a = ap.parse_args(argv)
    menu_check.host_fresh(a.pc_build)
    a.build, a.shots = a.build.resolve(), a.shots or a.sheet
    a.suffix = f"-{a.tag}" if a.tag else ""
    others = plugs()
    if a.only and set(a.only.split(",")) & set(others):
        a.only, todo = [n for n in a.only.split(",") if n not in others], {n: others[n] for n in a.only.split(",") if n in others}
        todo = {**({n: menu_check.scenarios()[n] for n in a.only}), **todo}
    else:
        todo = {**menu_check.chosen(a), **(others if not a.only and not a.random else {})}
    macros = json.loads((a.build / "build.json").read_text(encoding="utf-8"))["opciones"]["macros"]
    a.plain = "M_NO_HASH" in macros
    # El mando de prueba del desbloqueo va compilado en el disco (BC_UNLOCK_TEST=N): cada recorrido, en el disco que le toca.
    knob = next((m.split("=", 1)[1].rstrip("uU") for m in macros if m.startswith("BC_UNLOCK_TEST=")), None)

    def wants(scenario):
        more = (scenario[0] if len(scenario) == 4 else scenario)[4]
        return more[more.index("--unlock-test") + 1] if "--unlock-test" in more else None
    left = [k for k in todo if wants(todo[k]) != knob]
    if left:
        print(f"no se hacen en este disco (BC_UNLOCK_TEST={knob}): {', '.join(left)}")
        todo = {k: v for k, v in todo.items() if k not in left}
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        results = list(pool.map(lambda k: check(a, k, todo[k]), todo))
    for r in results:
        more = f"{r['faltan_de_cada_100']} % de objetos que faltan, {r['tarde_de_cada_100']} % tarde" if a.plain and r["pasa"] else ""
        print(f"{'pasa ' if r['pasa'] else 'FALLA'} {r['nombre']:26} {r.get('interrupciones') or 0:6} interrupciones {r.get('reinicios') or 0} reinicios "
              f"({r.get('barridos_del_ultimo_reinicio')} barridos) {r.get('mandos')} mandos {r.get('velocidad')}/s {r.get('segundos')} s  {more}"
              f"{'; '.join(r['motivos'])}")
    (a.build / f"portada{'-segundo' * a.second}{a.suffix}.json").write_text(json.dumps(results, indent=1, ensure_ascii=False), encoding="utf-8")
    if a.sheet:
        items = [f"{r['nombre']} {p.stem[2:]}={p}" for r in results for p in sorted((a.build / f"run-{r['nombre']}{'-segundo' * a.second}{a.suffix}").glob("y_*.ppm"),
                                                                                  key=lambda p: int(p.stem[2:]))]
        for n in range(0, len(items), 40):
            subprocess.run([PY, "-B", str(ROOT / "tools" / "contact_sheet.py"), str(a.build / f"portada-{n // 40}.png"), "--cols", "8",
                            "--scale", "0.5", *items[n:n + 40]], check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    good = sum(r["pasa"] for r in results)
    print(f"{good} de {len(results)} recorridos pasan en la consola emulada")
    return 0 if good == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
