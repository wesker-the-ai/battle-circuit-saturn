#!/usr/bin/env python3
"""La portada de la versión de Saturn (runtime/bc_front.h: Game Start, Options), comprobada en el PC.

uso: menu_check.py [--build f2-5] [--packs work/saturn/gfx/PACKS.BIN] [--packs-japan work/saturn/gfx-japon/PACKS.BIN]
                   [--sound work/saturn/sonido/SOUND.BIN] [--sound-japan work/saturn/sonido-japon/SOUND.BIN]
                   [--regions work/saturn/regions/REGION.BIN]
                   [--only NOMBRE,... | --random byos-s1,by-s2-ja [--stop 20000]] [--jobs 6] [--pictures] [--sheet]

Juega varios recorridos con la portada (tools/free_run.py --menu, con los mandos de un guion) y mira en cada uno:
  - que se acaba donde toca: ajustes, fase, reinicios, créditos y quién juega (los bytes de la RAM que se dicen);
  - que sin la portada sale la misma partida: con las entradas que ella le dio al juego en su última ejecución, su EEPROM
    y sus cambios en el programa (idioma, voces, región, letreros, clasificación), la ejecución normal da las mismas sumas
    en todas las interrupciones;
  - que lo que se guarda en la memoria de la consola se lee igual en otra ejecución, y que los reinicios no borran la
    clasificación;
  - que nada se lee por la vista que la consola no lleva, y que con el menú delante no falta ninguna casilla de fondo;
  - que los gráficos y las muestras puestos al acabar son los del idioma de los textos y los de las voces elegidas;
  - en la prueba de sonido, que suena lo que dice la tabla de SOUND.BIN y que al dejarla vuelve la música que hubiera;
  - la pausa (cuántas ha habido, si ha cambiado el rótulo LIMIT TIME y que el juego no se entera), el FREE PLAY escondido
    y su desbloqueo (con --unlock-test de bc_free, que hace como si se acabara de pasar el juego en regla).
Antes de los recorridos compila y pasa dos pruebas sueltas: la lectura de mandos (tools/host/pads_test.c) y la portada con
una RAM de juego de mentira (tools/host/front_test.c).
Con --random, en vez de los recorridos, partidas al azar que entran por el menú (random_game): los personajes, la semilla
y, si se quiere, el idioma (es, pt, ja; en japonés, también con sus voces). Tres o cuatro letras son tres o cuatro mandos.

--pictures guarda las imágenes de cada recorrido en work/menu-check/NOMBRE; --sheet, además, una hoja con todas.

Escribe work/menu-check/result.json. Código 0 si todos pasan.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import shutil
import struct
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
OUT = ROOT / "work" / "menu-check"
# La voz del título (orden 0050) cuenta como una prueba de sonido: una cada vez que el menú se abre sobre el título
# recién puesto (runtime/bc_front.c, TITLE_SOUND). Dos en «arcade-y-vuelta», que vuelve al menú tras el reinicio.
SAID = 1
KEYS = {"r": 1, "l": 2, "d": 4, "u": 8, "A": 0x10, "B": 0x20, "C": 0x40, "X": 0x80, "Y": 0x100, "Z": 0x200, "L": 0x400, "R": 0x800,
        "S": 0x1000}                                # los bits de runtime/bc_front.h
PHASES = ("arranque", "demostracion", "titulo", "menu", "empezando", "jugando", "acabando")
CREDITS, PLAYING, IN = 0xff5863, 0xff58a3, 0xff58a4  # créditos del primer jugador (los demás, de 2 en 2), y quién juega
DEFAULTS = dict(dificultad=3, vidas=5, vida_extra=7, creditos=4, jugadores=0, idioma=0, voces=0, region=4, botones=[0, 1, 2],
                free_play_abierto=0, stage_select_abierto=0)
OPEN = 600                                          # aquí se pulsa Start en la demostración; 160 después, el menú está abierto
STORE = "833440,626688"                             # el almacén del disco de jugar (build.json)
SCORES_RAM, SCORES_ROM, SCORES = 0x482, 0x210ce, 280   # la clasificación: runtime/bc_machine.h


class Pads:
    """Un guion de mandos: pulsaciones una detrás de otra, por mando."""

    def __init__(self):
        self.held, self.at = [], OPEN

    def tap(self, text: str, pad: int = 0, hold: int = 3, gap: int = 6) -> "Pads":
        """'d d r A': una pulsación detrás de otra; juntas, a la vez ('ABCS'); un número, esperar."""
        for word in text.split():
            if word.isdigit():
                self.at += int(word)
                continue
            self.held.append((self.at, self.at + hold, pad, sum(KEYS[k] for k in word)))
            self.at += hold + gap
        return self

    def chord(self, keep: str, word: str, pad: int = 0, lead: int = 8, hold: int = 4, gap: int = 6) -> "Pads":
        """word con keep pulsado desde antes y hasta después: chord('LR', 'r') es el FREE PLAY escondido."""
        self.held.append((self.at, self.at + 2 * lead + hold, pad, sum(KEYS[k] for k in keep)))
        self.held.append((self.at + lead, self.at + lead + hold, pad, sum(KEYS[k] for k in word)))
        self.at += 2 * lead + hold + gap
        return self

    def hold(self, keep: str, text: str, pad: int = 0, lead: int = 8) -> "Pads":
        """Las pulsaciones de text con keep pulsado todo el rato: hold('LR', 'u d u d') es el gesto del modo ARCADE."""
        first = self.at
        self.at += lead
        self.tap(text, pad)
        self.held.append((first, self.at + lead, pad, sum(KEYS[k] for k in keep)))
        self.at += lead + 6
        return self

    def every(self, step: int, count: int, word: str, pad: int = 0) -> "Pads":
        self.held += [(self.at + step * n, self.at + step * n + 4, pad, sum(KEYS[k] for k in word)) for n in range(count)]
        self.at += step * count
        return self

    def blob(self) -> bytes:
        """Los registros de --menu: la interrupción y lo que hay pulsado en cada mando, uno por cambio."""
        turns, down, last, out = {0: []}, [[0] * 16 for _ in range(4)], None, []
        for first, end, pad, bits in self.held:
            if first < end:
                turns.setdefault(first, []).append((pad, bits, 1))
                turns.setdefault(end, []).append((pad, bits, -1))
        for n in sorted(turns):
            for pad, bits, step in turns[n]:
                for k in range(16):
                    down[pad][k] += step * (bits >> k & 1)
            now = [sum(1 << k for k in range(16) if keys[k]) for keys in down]
            if now != last:
                out.append(struct.pack(">I4H", n, *now))
                last = now
        return b"".join(out) + b"\xff" * 12


def table(ram: bytes) -> bytes:
    return ram[SCORES_RAM:SCORES_RAM + SCORES]


def outcome(state: dict, ram: bytes) -> dict:
    """En qué ha quedado una ejecución con la portada: lo que miran aquí y en tools/menu_run.py."""
    return dict(fase=PHASES[state["fase"]], menu=state["menu"], reinicios=state["reinicios"], ajustes=state["ajustes"],
                creditos=[ram[(CREDITS & 0xffff) + 2 * p] for p in range(4)], jugando=ram[IN & 0xffff],
                clasificacion="de fábrica" if table(ram) == FACTORY else "propia",
                graficos_japoneses=state["paquetes_japoneses"], muestras_japonesas=state["voces_japonesas"],
                pausa=state["pausa"], pausas=state["pausas"], pausas_con_rotulo=state["pausas_con_rotulo"],
                desbloqueos=state["desbloqueos"], aviso=state["aviso"], pantalla=state["pantalla"], fila=state["fila"],
                pruebas_de_sonido=state["pruebas_de_sonido"], voces_del_titulo=state.get("voces_del_titulo", 0), pruebas_de_sonido_calladas=state["pruebas_de_sonido_calladas"],
                creditos_del_menu=state["creditos_del_menu"], arcade=state.get("arcade", 0), pagina_de_niveles=state.get("pagina_de_niveles", 0),
                sound_set=state.get("sound_set", 0), sonidos_de=state.get("sonidos_de", 0),
                nivel_elegido=state.get("nivel_elegido", 0), nivel=ram[0x5934], zona=ram[0x5d2e], modo=ram[0x581d],
                niveles_puestos=len(state.get("niveles_puestos", [])))


def wanted(expect: dict, packs: bool, sound: bool) -> dict:
    """Lo que tiene que quedar. packs y sound: si están los archivos de los textos en japonés y de las voces japonesas."""
    settings = {**DEFAULTS, **expect.get("ajustes", {})}
    return {**{k: v for k, v in expect.items() if k != "ajustes"}, "ajustes": settings,
            "graficos_japoneses": int(packs and settings["idioma"] == 3), "muestras_japonesas": int(sound and settings["voces"] == 1)}


FACTORY = (ROOT / "work" / "dumps" / "batcir" / "program.bin").read_bytes()[SCORES_ROM:SCORES_ROM + SCORES]


def saved(settings: dict) -> dict:
    """Esos ajustes, como quedan guardados en la memoria de la consola: FREE PLAY sin abrir no se guarda."""
    hidden = settings["creditos"] == 0 and not settings["free_play_abierto"]
    return {**settings, "creditos": DEFAULTS["creditos"] if hidden else settings["creditos"]}


def opened() -> Pads:
    return Pads().tap("S 151")


def scenarios() -> dict:
    """nombre -> (mandos, hasta qué interrupción, qué tiene que quedar, qué imágenes, más opciones de bc_free)"""
    out = {}

    def add(name, pads, stop, expect, shots=(), more=()):
        out[name] = (pads, stop, expect, sorted(set(shots) | {stop - 1}), list(more))

    # Sin tocar nada: la demostración, y ni un crédito.
    add("demostracion", Pads(), 6000, dict(fase="demostracion", reinicios=0, creditos=[0, 0, 0, 0], voces_del_titulo=0, pruebas_de_sonido=0), range(600, 6000, 600))
    # Start con la demostración ya avanzada: el juego tiene que cargar su título (NOW LOADING), y la voz del título suena
    # después de la carga, no antes (v0.4.8; el usuario la oía antes del letrero).
    for when in (2500, 6000):
        p = Pads().tap(f"{when} S 600")
        add(f"menu-desde-la-demo-{when}", p, p.at, dict(fase="menu", menu=1, reinicios=0), [p.at - 560, p.at - 520, p.at - 480, p.at - 400, p.at - 300])
    p = opened()
    add("menu-abierto", p, p.at + 300, dict(fase="menu", menu=1, reinicios=0, creditos=[1, 0, 0, 0]), [640, 700, p.at])
    # Un minuto sin tocar nada, o B: vuelve la demostración, desde el principio.
    p = opened()
    add("menu-quieto", p, p.at + 4500, dict(fase="demostracion", reinicios=1, menu=0, creditos=[0, 0, 0, 0]))
    p = opened().tap("B")
    add("menu-cerrado", p, p.at + 700, dict(fase="demostracion", reinicios=1, menu=0, creditos=[0, 0, 0, 0]), [p.at + 200, p.at + 400])
    # Jugar tal cual, con el segundo que entra en la elección de personaje.
    p = opened().tap("S")
    add("jugar", p, p.at + 900, dict(fase="jugando", reinicios=0, jugando=1, creditos=[3, 4, 0, 0]), [p.at + 20, p.at + 60, p.at + 150, p.at + 400])
    p = opened().tap("S 150").tap("S 100", pad=1)
    add("jugar-dos", p, p.at + 600, dict(fase="jugando", reinicios=0, jugando=3, creditos=[3, 3, 0, 0]), [p.at])
    # Quien elige Game Start es quien empieza: aquí, el segundo mando.
    p = opened().tap("S", pad=1)
    add("empieza-el-segundo", p, p.at + 600, dict(fase="jugando", jugando=2, creditos=[4, 3, 0, 0]), [p.at + 200])
    # Un crédito cada uno y no continuar: se acaba, y los créditos del otro no dejan el juego en el título.
    p = opened().tap("d A d d d l l l B u S 200").every(40, 8, "A")
    add("fin-de-partida", p, p.at + 8000, dict(fase="demostracion", creditos=[0, 0, 0, 0], ajustes=dict(creditos=1)),
        range(p.at + 4400, p.at + 8000, 400))
    # Continuar gasta uno; sin límite no se gastan.
    p = opened().tap("S 200").every(40, 8, "A").tap("3800").every(400, 5, "S")
    add("continuar", p, p.at + 200, dict(fase="jugando", jugando=1, creditos=[2, 4, 0, 0]))
    p = opened().tap("d A d d d r r r r r").chord("LR", "r").tap("B u S 200").every(40, 8, "A").tap("3800").every(400, 5, "S")
    add("sin-limite", p, p.at + 200, dict(fase="jugando", jugando=1, creditos=[9, 9, 0, 0], ajustes=dict(creditos=0)))
    # Todos los ajustes que el juego lee al encender, y el reinicio que no se ve: jugando enseguida y esperando.
    change = "d A r d r d r d d r d r d r d r 12 B"
    want = dict(dificultad=4, vidas=1, vida_extra=0, jugadores=1, idioma=1, voces=1, region=2)
    p = opened().tap(change + " u S")
    add("ajustes-y-jugar", p, p.at + 900, dict(fase="jugando", reinicios=1, jugando=1, creditos=[3, 4, 4, 4], ajustes=want), [p.at + 10, p.at + 300])
    p = opened().tap(change + " 300 u S")
    add("ajustes-y-esperar", p, p.at + 900, dict(fase="jugando", reinicios=1, jugando=1, creditos=[3, 4, 4, 4], ajustes=want),
        [p.at - 320, p.at - 300, p.at - 200, p.at - 40, p.at + 300])
    # De vuelta en las opciones mientras reinicia, y otro cambio encima.
    p = opened().tap("d A r B 6 A r B 6 A r B 400 u S")
    add("reinicios-seguidos", p, p.at + 700, dict(fase="jugando", jugando=1, ajustes=dict(dificultad=6)), [p.at - 380, p.at - 100])
    # Cuatro jugadores: entran todos.
    p = opened().tap("d A d d d d r B 200 u S 120").tap("S", 1).tap("S", 2).tap("S 60", 3)
    add("cuatro", p, p.at + 700, dict(fase="jugando", reinicios=1, jugando=15, creditos=[3, 3, 3, 3], ajustes=dict(jugadores=1)),
        [p.at, p.at + 600])
    # Con dos jugadores, los mandos tercero y cuarto no entran.
    p = opened().tap("S 150").tap("S", 2).tap("S 60", 3)
    add("dos-con-cuatro-mandos", p, p.at + 300, dict(fase="jugando", jugando=1, creditos=[3, 4, 0, 0]))
    # A + B + C + Start en la partida: derecho al menú.
    p = opened().tap("S 900").tap("ABCS", hold=6)
    add("al-menu-desde-la-partida", p, p.at + 400, dict(fase="menu", menu=1, reinicios=1, creditos=[1, 0, 0, 0]), [p.at + 100, p.at + 300])
    # Lo mismo desde otro nivel (el 3, por STAGE SELECT): el juego arranca otra vez y carga los gráficos del título (NOW
    # LOADING); la voz del título, después de esa carga (v0.4.8: el usuario la oía justo antes del letrero).
    p = opened().tap("d A R Y L X A B R 30 d d 30 A 200").every(40, 8, "A").tap("2600").tap("ABCS", hold=6)
    add("al-menu-desde-el-nivel-3", p, p.at + 600, dict(fase="menu", menu=1, reinicios=1),
        [p.at + 40, p.at + 80, p.at + 120, p.at + 160, p.at + 200, p.at + 300])
    # Los botones: el especial en Z y el golpe en X (el salto se queda en C).
    p = opened().tap("d A R d l d l l l l 6 B u S 300").every(40, 6, "Z").every(40, 6, "X")
    add("botones", p, p.at + 400, dict(fase="jugando", reinicios=0, ajustes=dict(botones=[5, 3, 2])), [p.at])
    # La prueba de sonido: la tercera música, dos efectos, corriendo la lista con el botón puesto, y otra música al irse.
    p = opened().tap("d A R d d d d r r A 60 d r A 40 r A 40")
    p.tap("r", hold=78).tap("A 60 u r A 60 B 60 u S")
    add("prueba-de-sonido", p, p.at + 500, dict(fase="jugando", reinicios=0, jugando=1), [p.at - 330, p.at - 170, p.at - 120])
    # La memoria: guardar unos ajustes, cambiarlos y leerlos.
    p = opened().tap("d A r r R u u A 6 L d l l R u u r A 6 B 300")
    add("memoria", p, p.at, dict(fase="menu", menu=1, ajustes=dict(dificultad=5)), [p.at - 330, p.at - 310])
    # Una partida con puntos, su puesto en la clasificación y dos reinicios detrás: el puesto sigue ahí.
    p = opened().tap("d A d d d l l l B u S 200").every(40, 8, "A").tap("900").every(12, 150, "A")
    q = Pads()
    q.held, q.at = list(p.held), p.at + 9000
    add("puesto", p, q.at - 100, dict(fase="demostracion", reinicios=0, clasificacion="propia", ajustes=dict(creditos=1)),
        range(p.at, q.at, 500))
    q.tap("S 151 B 1200 S 151 d A r B 400")
    add("puesto-y-reinicios", q, q.at, dict(fase="menu", menu=1, reinicios=2, clasificacion="propia", ajustes=dict(creditos=1, dificultad=4)))
    # FREE PLAY ESCONDIDO (fase 6, como en The Punisher). Sin el gesto, CREDITS da la vuelta del 9 al 1, por los dos lados.
    p = opened().tap("d A d d d " + "r " * 12 + "l " * 9 + "B")
    add("creditos-sin-el-gesto", p, p.at + 60, dict(fase="menu", menu=1, reinicios=0, creditos_del_menu=7))
    # Con el gesto (L y R pulsados y derecha, en el 9) sale; guardado sin haberlo abierto, no se guarda: al encender, los de fábrica.
    p = opened().tap("d A d d d r r r r r").chord("LR", "r").tap("R u u A 6 B 200")
    add("sin-limite-no-se-guarda", p, p.at, dict(fase="menu", menu=1, creditos_del_menu=0), [p.at - 150])
    # El desbloqueo, con el mando de prueba (a la llamada 300 de la partida, como si se acabara de pasar el juego en regla):
    # se guarda solo, y al acabar la partida el menú se abre con el aviso, que suena y no hace caso a los botones.
    p = opened().tap("d A d d d l l l B u S 200").every(40, 8, "A").tap("6700 A 40 S")
    add("desbloqueo-aviso", p, p.at + 50, dict(fase="menu", menu=1, reinicios=0, desbloqueos=1, aviso=2, pruebas_de_sonido=1 + SAID,
                                               pruebas_de_sonido_calladas=0, ajustes=dict(creditos=1, free_play_abierto=1)),
        [p.at - 60, p.at], more=["--unlock-test", "300"])
    # Y ya abierto es un valor más de CREDITS, después del 9, que se guarda como los demás y con el que se juega.
    p = opened().tap("d A d d d l l l B u S 200").every(40, 8, "A").tap("7200 d A d d d " + "r " * 9 + "R u u A 6 B u S 300")
    add("desbloqueo", p, p.at, dict(fase="jugando", reinicios=0, desbloqueos=1, aviso=0, creditos=[9, 9, 0, 0],
                                    ajustes=dict(creditos=0, free_play_abierto=1)), [p.at - 400], more=["--unlock-test", "300"])
    # EL MODO ARCADE (fase 6, como en The Punisher). En las opciones, con L y R pulsados, arriba y abajo seis veces: queda
    # puesto y suena. Game Start cierra el menú y el juego vuelve a su demostración, sin créditos; L y R echan monedas a
    # cada uno y Start, con crédito, empieza.
    gesture = "u d " * 6
    p = opened().tap("d A").hold("LR", gesture)
    noted = p.at + 30
    p.tap("60 B u S 900 L L 20").tap("R 60", 1)
    coined = p.at - 10
    p.tap("S 300")
    add("arcade", p, p.at, dict(fase="jugando", reinicios=1, arcade=1, jugando=1, creditos=[1, 1, 0, 0], pruebas_de_sonido=1 + SAID,
                                pruebas_de_sonido_calladas=0), [noted, coined - 60, coined])
    # Las monedas son las de la placa: el juego las cuenta él, y no pasa de nueve créditos por muchas que entren.
    p = opened().tap("d A").hold("LR", gesture).tap("60 B u S 900 " + "L " * 12 + "150")
    add("arcade-nueve", p, p.at, dict(fase="demostracion", reinicios=1, arcade=1, jugando=0, creditos=[9, 0, 0, 0]), [p.at - 100])
    # En plena partida también entran; y en pausa esperan: la del segundo jugador se cuenta al seguir.
    p = opened().tap("d A").hold("LR", gesture).tap("60 B u S 900 L 60 S 200").every(40, 8, "A").tap("1100 S 100").tap("R 100", 1).tap("S 200")
    add("arcade-pausa", p, p.at, dict(fase="jugando", reinicios=1, arcade=1, jugando=1, creditos=[0, 1, 0, 0], pausa=0, pausas=1,
                                      pausas_con_rotulo=1), [p.at - 250])
    # Quitarlo después: el juego arranca otra vez al dar a Game Start, y la partida es la de siempre, con los créditos del menú.
    p = opened().tap("d A").hold("LR", gesture).tap("60 B u S 900 S 200 d A").hold("LR", gesture).tap("60 B u S 600")
    add("arcade-y-vuelta", p, p.at, dict(fase="jugando", reinicios=2, arcade=0, jugando=1, creditos=[3, 4, 0, 0], pruebas_de_sonido=2 + 2 * SAID))
    # Con cuatro jugadores, cada mando tiene su ranura.
    p = opened().tap("d A d d d d r").hold("LR", gesture).tap("60 B 300 u S 900").tap("L 30", 2).tap("R 30", 3).tap("L 60", 3).tap("S 300", 3)
    add("arcade-cuatro", p, p.at, dict(fase="jugando", arcade=1, jugando=8, creditos=[0, 0, 1, 1], ajustes=dict(jugadores=1)), [p.at - 320])
    # Sin crédito, Start abre el menú como siempre; y con el gesto a medias (once pulsaciones, o soltando) no pasa nada.
    p = opened().tap("d A").hold("LR", gesture).tap("60 B u S 900 S 200")
    add("arcade-sin-monedas", p, p.at, dict(fase="menu", menu=1, arcade=1, creditos=[1, 0, 0, 0]))
    p = opened().tap("d A").hold("LR", "u d " * 5 + "u").hold("LR", "d").hold("LR", "u d u u " + "d u " * 5).tap("B u S 400")
    add("arcade-a-medias", p, p.at, dict(fase="jugando", reinicios=0, arcade=0, jugando=1, creditos=[3, 4, 0, 0], pruebas_de_sonido=SAID))
    # Puesto y quitado: como si nada, y ha sonado dos veces.
    p = opened().tap("d A").hold("LR", gesture).tap("200").hold("LR", gesture)
    noted = p.at + 30
    p.tap("60 B u S 400")
    add("arcade-quitado", p, p.at, dict(fase="jugando", reinicios=0, arcade=0, jugando=1, creditos=[3, 4, 0, 0], pruebas_de_sonido=2 + SAID),
        [noted])
    # STAGE SELECT (fase 6, como en The Punisher). R Y L X A B R en las opciones abre la página; el nivel elegido es en el
    # que empieza la partida, después de la elección de personaje de siempre.
    for level in range(7):
        p = opened().tap("d A R Y L X A B R 30 " + "d " * level + "30")
        page = p.at - 10
        p.tap("A 200").every(40, 8, "A").tap("2600")
        add(f"stage-select-{level + 1}", p, p.at,
            dict(fase="jugando", reinicios=0, pagina_de_niveles=1, nivel_elegido=level, nivel=level, niveles_puestos=int(level > 0), jugando=1,
                 creditos=[3, 4, 0, 0], pruebas_de_sonido=1 + SAID, ajustes=dict(stage_select_abierto=0)),
            [page, p.at - 1980, p.at - 1900, p.at - 1400, p.at - 900, p.at - 400])
    # El bonus de la rueda con que abre el nivel 5 es otro modo del juego (38h) y también se juega: Start es la pausa.
    p = opened().tap("d A R Y L X A B R 30 d d d d 30 A 200").every(40, 8, "A").tap("1500 S 200")
    add("pausa-en-el-bonus", p, p.at, dict(fase="jugando", nivel=4, jugando=1, pausa=1, pausas=1, pausas_con_rotulo=3), [p.at - 300, p.at - 100])
    # SOUND SET (v0.4.8): la prueba de sonido con los sonidos de una zona, como van en ella. A la derecha, la primera zona
    # (el nivel 1); se cargan sus muestras y la fila SOUNDS ofrece las suyas; al salir del menú vuelven las del título.
    p = opened().tap("d A R u u u r r 200 u A 60")
    add("sound-set", p, p.at, dict(fase="menu", menu=1, sound_set=2, sonidos_de=0x0100, pruebas_de_sonido=1 + SAID, pruebas_de_sonido_calladas=0), [p.at - 100])
    p = opened().tap("d A R u u u l 200 u A 60 B 300")          # a la izquierda, la última zona; y al salir, las del título otra vez
    add("sound-set-y-salir", p, p.at, dict(fase="menu", menu=1, sound_set=0, sonidos_de=0), [p.at - 330])
    # La segunda partida seguida, sin que el juego arranque otra vez por medio: el nivel se le pone igual. Un crédito cada
    # uno y no continuar; después, Start abre el menú y Game Start empieza la otra.
    # La espera es larga (18.000) porque lo que dura la primera partida depende de en qué imagen cae cada pulsación: en
    # Beetle, con los discos v19, al primer jugador no lo mata nadie y cae cuando se le acaba el tiempo, hacia la
    # interrupción 14.900; con 9.000 y con 13.000 aún se jugaba y el Start la dejaba en pausa.
    # Desde la v0.4.7 la página es una lista y la fila empieza la partida; GAME START, la segunda, es desde el nivel 1.
    p = opened().tap("d A d d d l l l R Y L X A B R 30 d d 30 A 200").every(40, 8, "A").tap("18000 S 151 S 200").every(40, 8, "A").tap("1500")
    add("stage-select-dos-partidas", p, p.at, dict(fase="jugando", reinicios=0, nivel_elegido=0, nivel=0, niveles_puestos=1, jugando=1,
                                                   creditos=[0, 1, 0, 0], ajustes=dict(creditos=1)), [p.at - 1700, p.at - 800])
    # La secuencia hecha con calma, a segundo y medio largo por botón, como con el mando en la mano y el papel delante:
    # tiene que abrir igual (en la v0.4.5 el plazo era de un segundo y al usuario, en su consola, la B lo sacaba de las
    # opciones; 2026-12-28).
    p = opened().tap("d A R 100 Y 100 L 100 X 100 A 100 B 100 R 30 d 30")
    page = p.at - 10
    p.tap("A 200").every(40, 8, "A").tap("2600")
    add("stage-select-despacio", p, p.at,
        dict(fase="jugando", reinicios=0, pagina_de_niveles=1, nivel_elegido=1, nivel=1, niveles_puestos=1, jugando=1,
             creditos=[3, 4, 0, 0], pruebas_de_sonido=1 + SAID, ajustes=dict(stage_select_abierto=0)), [page])
    # La secuencia mal hecha (muy despacio, o con otro botón por medio) no abre nada, y A y B hacen lo suyo.
    p = opened().tap("d A R Y L X 190 A 20 d A R Y L Z X A B R 30 r r 30").tap("B u S 400")
    add("stage-select-mal", p, p.at, dict(pagina_de_niveles=0, nivel_elegido=0, nivel=0, pruebas_de_sonido=SAID))
    # Pasarse el juego en HARDEST (con el mando de prueba) abre las dos cosas, y la página queda ya en las opciones.
    p = opened().tap("d A r r r r d d d l l l B 400 u S 200").every(40, 8, "A").tap("6900")
    add("desbloqueo-hardest", p, p.at + 50, dict(fase="menu", menu=1, desbloqueos=1,
                                                 ajustes=dict(dificultad=7, creditos=1, free_play_abierto=1, stage_select_abierto=1)),
        range(p.at - 2100, p.at - 900, 150), more=["--unlock-test", "300"])

    # LA PAUSA (fase 6, como en The Punisher). Start de quien juega, con el tramo en marcha: se para, y el rótulo LIMIT TIME
    # pasa a decir PAUSE; con otro Start sigue. El juego no llega a ver ninguno de los dos.
    playing = lambda: opened().tap("S 200").every(40, 8, "A").tap("1100")
    p = playing().tap("S 300 S 200")
    add("pausa", p, p.at, dict(fase="jugando", reinicios=0, jugando=1, creditos=[3, 4, 0, 0], pausa=0, pausas=1, pausas_con_rotulo=1),
        [p.at - 400, p.at - 100])
    # Sin tocar nada, el juego acaba sacando su cuenta atrás (TIME): la pausa también la cambia por PAUSE (v0.4.8).
    # (En el nivel 6, por STAGE SELECT: en el 1 hay LIMIT TIME y en los primeros los enemigos acaban antes con quien no se mueve.)
    p = opened().tap("d A R Y L X A B R 30 d d d d d 30 A 200").every(40, 8, "A").tap("10800 S 200")
    add("pausa-sin-tocar-nada", p, p.at, dict(fase="jugando", nivel=5, pausa=1, pausas=1, pausas_con_rotulo=3), [p.at - 2000, p.at - 100])
    # Mientras nadie pulse, parado se queda: lo último que se ve es la pausa, con su rótulo.
    p = playing().tap("S 300")
    add("pausa-puesta", p, p.at, dict(fase="jugando", jugando=1, creditos=[3, 4, 0, 0], pausa=1, pausas=1, pausas_con_rotulo=1), [p.at - 200])
    # El Start de quien no está en pantalla no es la pausa: entra, con su crédito. Ya dentro, el suyo para; y sigue con el de cualquiera.
    p = playing().tap("S 60", pad=1).every(40, 8, "A", pad=1).tap("300").tap("S 200", pad=1).tap("S 100")
    add("pausa-entra-el-otro", p, p.at, dict(fase="jugando", jugando=3, creditos=[3, 3, 0, 0], pausa=0, pausas=1, pausas_con_rotulo=1))
    # De la pausa saca también quien no juega, y a él además le llega al juego: entra.
    p = playing().tap("S 120").tap("S 60", pad=1).every(40, 8, "A", pad=1).tap("300")
    add("pausa-la-quita-el-otro", p, p.at, dict(fase="jugando", jugando=3, creditos=[3, 3, 0, 0], pausa=0, pausas=1, pausas_con_rotulo=1))
    # A + B + C + Start en pausa: al menú, y la pausa se quita.
    p = playing().tap("S 120").tap("ABCS", hold=6)
    add("pausa-y-al-menu", p, p.at + 400, dict(fase="menu", menu=1, reinicios=1, pausa=0, pausas=1, creditos=[1, 0, 0, 0]), [p.at + 300])
    # Con dos jugadores, los mandos tercero y cuarto ni paran la partida ni la sacan de la pausa.
    p = playing().tap("S 60", pad=2).tap("S 60", pad=3).tap("S 120").tap("S 60", pad=2).tap("S 60", pad=3)
    add("pausa-mandos-de-mas", p, p.at, dict(fase="jugando", jugando=1, creditos=[3, 4, 0, 0], pausa=1, pausas=1))
    # Con cuatro, para el tercero y sigue el cuarto.
    p = opened().tap("d A d d d d r B 200 u S 120").tap("S", 1).tap("S", 2).tap("S 2700", 3).tap("S 200", 2).tap("S 100", 3)
    add("pausa-de-cuatro", p, p.at, dict(fase="jugando", reinicios=1, jugando=15, creditos=[3, 3, 3, 3], pausa=0, pausas=1,
                                         pausas_con_rotulo=1, ajustes=dict(jugadores=1)), [p.at - 200])
    # La prueba de sonido después de un reinicio de los que no se ven (en la 0.4.1 se quedaba muda): una música y un efecto.
    p = opened().tap("d A r B 400 A R d d d d r A 60 d r A 60 B 60")
    add("sonido-tras-reinicio", p, p.at, dict(fase="menu", menu=1, reinicios=1, pruebas_de_sonido=2 + SAID, pruebas_de_sonido_calladas=0,
                                              ajustes=dict(dificultad=4)))
    # La presentación: el letrero verde que no cabe, que la consola encoge (runtime/bc_screen.h, BCS_SQUASH), y las cinco
    # frases en letra blanca, que con la consola en español salen en español (runtime/bc_machine.h, m_intro).
    add("letrero-encogido", Pads(), 2060, dict(fase="demostracion", reinicios=0, creditos=[0, 0, 0, 0]), [2000, 2040])
    # El mismo letrero con la consola en español, y la escena que va justo antes de «It's me!!»: las caras con el texto
    # que pasa por arriba. Es toda de objetos, con los tres fondos apagados, y hasta la v0.4.6 la consola la dejaba en
    # negro (tools/lit_check.py compara lo que se ve con la imagen del PC).
    add("letrero-en-espanol", Pads(), 2060, dict(fase="demostracion", reinicios=0, ajustes=dict(idioma=1), creditos=[0, 0, 0, 0]),
        [2000, 2040], more=["--console-language", "3"])
    add("escena-de-objetos", Pads(), 3830, dict(fase="demostracion", reinicios=0, creditos=[0, 0, 0, 0]), [3780, 3800])
    add("frases-en-espanol", Pads(), 4100, dict(fase="demostracion", reinicios=0, ajustes=dict(idioma=1), creditos=[0, 0, 0, 0]),
        [2700, 2800, 2900, 4000], more=["--console-language", "3"])
    # La consola en otro idioma, sin nada guardado: ese es el de fábrica.
    p = opened().tap("S")
    add("consola-en-espanol", p, p.at + 600, dict(fase="jugando", reinicios=0, ajustes=dict(idioma=1)), more=["--console-language", "3"])
    add("consola-japonesa", p, p.at + 600, dict(fase="jugando", reinicios=0, ajustes=dict(idioma=3, voces=1, region=0)),
        more=["--console-language", "5"])
    # Los cuatro idiomas en la partida, y las otras dos regiones con sus voces.
    for name, keys, settings in (("espanol", "r", dict(idioma=1)), ("portugues", "r r", dict(idioma=2)), ("japones", "l", dict(idioma=3)),
                                 ("japon", "l d r d l", dict(idioma=3, voces=1, region=0)), ("asia", "d d r", dict(region=2))):
        p = opened().tap(f"d A d d d d d {keys} B 200 u S 200").every(60, 30, "A")
        add(name, p, p.at + 300, dict(fase="jugando", reinicios=1, jugando=1, ajustes=settings), range(p.at - 1700, p.at + 200, 300))
    # La página STAGE SELECT con los rótulos de los niveles en cada idioma (v0.4.7): salen del programa, en el idioma
    # elegido en el menú aunque aún no se haya salido de las opciones; en japonés, en inglés.
    for name, keys in (("ingles", ""), ("espanol", "r"), ("portugues", "r r"), ("japones", "l")):
        p = opened().tap(f"d A d d d d d {keys} R Y L X A B R 30 d d 30")
        add(f"niveles-en-{name}", p, p.at, dict(pagina_de_niveles=1), [p.at - 10])
    return out


def random_game(spec: str, stop: int) -> tuple:
    """Un recorrido más: una partida al azar de tools/play_census.py que entra por el menú, con créditos sin límite (el
    FREE PLAY escondido). stop: llamadas a la portada desde que se elige Game Start. Cada jugador pulsa además Start cada
    poco, para continuar; mientras juega, ese Start pone y quita la pausa: la partida está parada más o menos la mitad del
    tiempo."""
    import play_census
    who, seed, language = (spec.split("-") + ["en"])[:3]
    row = {"en": ("", 0), "es": ("r", 1), "pt": ("r r", 2), "ja": ("l", 3)}[language]
    p = opened().tap("d A d d d r r r r r").chord("LR", "r")
    p.tap(f"d {'r' if len(who) > 2 else ''} d {row[0]} d {'r' if language == 'ja' else ''} B 200 u")
    first = p.at
    p.tap("S")
    pads, ports = play_census.inputs(who, int(seed.removeprefix("s")), play_census.JOIN + 40 + stop)
    move = first - play_census.JOIN - 40 + 40           # el juego empieza algo después de Game Start
    for n, keys in enumerate(pads):
        for f in range(play_census.JOIN + 40 + 45 * n if n else play_census.JOIN + 400, len(keys), 250 if n else 400):
            for k in range(f, min(f + 4, len(keys))):
                keys[k] |= KEYS["S"]
        begin = play_census.JOIN
        for f in range(play_census.JOIN + 1, len(keys) + 1):
            if f == len(keys) or keys[f] != keys[begin]:
                if keys[begin]:
                    p.held.append((begin + move, f + move, n, keys[begin]))
                begin = f
    settings = dict(creditos=0, jugadores=int(len(who) > 2), idioma=row[1], voces=int(language == "ja"))
    return p, first + stop, dict(fase="jugando", ajustes=settings), [first + stop - 1], []


def chosen(a) -> dict:
    """Los recorridos que se piden."""
    if a.random:
        return {f"azar-{spec}": random_game(spec, a.stop) for spec in a.random.split(",")}
    todo = scenarios()
    names = a.only.split(",") if a.only else list(todo)
    if set(names) - set(todo):
        sys.exit(f"no hay recorridos {sorted(set(names) - set(todo))}; hay {', '.join(todo)}")
    return {k: todo[k] for k in names}


def tested(a, log: pathlib.Path) -> list:
    """La prueba de sonido, por lo que el PC ha escrito en las voces y pedido al CD (--saturn-sound-log): lo mismo que sale de
    leer aquí la tabla de la escena del título, y en el mismo orden."""
    lines = [x.split() for x in log.read_text(encoding="utf-8").splitlines()]
    first = [x for x in lines if x[1] == "escena" and int(x[0]) < OPEN + 150][-1]
    table = a.sound.read_bytes()[int(first[3]) * 2048:]
    rows = {n: at for at in range(0x10, 0x10 + 48 * int.from_bytes(table[6:8], "big"), 48) for n in [int.from_bytes(table[at:at + 2], "big")]}
    word = lambda n, at: int.from_bytes(table[rows[n] + at:rows[n] + at + 2], "big")
    kind = lambda n: word(n, 2) & 7
    music = [n for n in sorted(rows) if kind(n) in (2, 3)]
    same = lambda n: 0x100 <= n < 0x400 and n & 0xff in rows and (word(n, 8), word(n, 10)) == (word(n & 0xff, 8), word(n & 0xff, 10))
    sound = [n for n in sorted(rows) if kind(n) == 0 and not same(n)]
    disc = lambda x: int(x[3]) if x[2] == "pista" else 0      # 0: la pausa; el juego calla la del título al poner el crédito
    title = [disc(x) for x in lines if x[1] == "cd" and x[2] != "nivel" and int(x[0]) < OPEN + 150][-1]
    run = 2 + 1 + (78 - 30) // 4                    # dos toques, el que corre la lista y lo que corre sola
    want = [("cd", word(music[2], 4)), ("cd", title), *(("voz", (word(sound[k], 8) & 15) << 16 | word(sound[k], 10)) for k in (1, 2, run)),
            ("cd", word(music[3], 4)), ("cd", title)]
    got, high = [], 0
    for x in lines:
        if not OPEN + 170 < int(x[0]) < OPEN + 740:
            continue
        if x[1] == "cd" and x[2] != "nivel":
            got.append(("cd", disc(x)))
        elif len(x) == 4 and x[2] == "00" and not int(x[3], 16) & 0x1800:
            high = int(x[3], 16) & 15
        elif len(x) == 4 and x[2] == "02":
            got.append(("voz", high << 16 | int(x[3], 16)))
    return [] if got == want else [f"la prueba de sonido toca {got}, y se esperaba {want}"]


def run(a, name: str, extra: list, tag: str) -> tuple:
    cmd = [PY, "-B", str(ROOT / "tools" / "free_run.py"), "--build", a.build, "--tag", tag, "--show", "0", *extra]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="cp1252", errors="replace", stdin=subprocess.DEVNULL)
    folder = ROOT / "work" / "free" / a.build / tag
    try:
        result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        result = dict(veredicto="sin resultado", salida=(r.stdout + r.stderr)[-600:])
    return result, folder


def check(a, name: str, scenario: tuple) -> dict:
    pads, stop, expect, shots, more = scenario
    folder = OUT / name
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    (folder / "mandos.bin").write_bytes(pads.blob())
    extra = [*more, "--stop", str(stop), "--menu", str(folder / "mandos.bin"), "--menu-out", str(folder), "--ram-out", str(folder / "ram.bin"),
             "--vcheck", str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin"), "--vcheck-every", "1000000", "--vcheck-packs", str(a.packs),
             "--vcheck-store", STORE, "--vcheck-ppm", str(folder), "--load-log", str(folder / "cargas.txt")]
    extra += ["--vcheck-packs-japan", str(a.packs_japan)] if a.packs_japan.exists() else []
    extra += ["--saturn-sound", str(a.sound)] if a.sound.exists() else []
    extra += ["--saturn-sound-japan", str(a.sound_japan)] if a.sound.exists() and a.sound_japan.exists() else []
    extra += ["--saturn-sound-log", str(folder / "sonido.txt")] if name == "prueba-de-sonido" and a.sound.exists() else []
    if a.pictures:
        extra += ["--vcheck-show", ",".join(map(str, shots))]
    regions = ["--regions", str(a.regions)] if a.regions.exists() else []
    menu, where = run(a, name, extra + regions, f"portada-{name}")
    bad = []
    if menu.get("codigo") != 0:
        return dict(nombre=name, pasa=False, motivos=[f"con la portada: {menu.get('veredicto')} {menu.get('fallo', '')}"], resultado=menu)
    state, ram = json.loads((folder / "estado.json").read_text(encoding="utf-8")), (folder / "ram.bin").read_bytes()
    got, want = outcome(state, ram), wanted(expect, a.packs_japan.exists(), a.sound.exists() and a.sound_japan.exists())
    for k, v in want.items():
        if got[k] != v:
            bad.append(f"{k}: {got[k]}, y se esperaba {v}")
    if menu["lecturas_del_rom_por_la_vista_que_no_esta"]:
        bad.append("lee el ROM por la vista que la consola no lleva")
    lines = (where / "stderr.txt").read_text(encoding="utf-8", errors="replace").splitlines()
    video = next((json.loads(x) for x in lines if x.startswith('{"imagenes"')), {})
    if video.get("faltas_con_el_menu"):
        bad.append(f"faltan {video['faltas_con_el_menu']} casillas de fondo con el menú delante")
    if name == "prueba-de-sonido" and a.sound.exists():
        bad += tested(a, folder / "sonido.txt")
    # Lo mismo sin la portada.
    extra = ["--stop", str(state["interrupciones"]), "--script", str(folder / "guion.bin"), "--eeprom", str(folder / "eeprom.bin"),
             "--language", str(state["idioma"]), "--voices", str(state["voces"]), "--region", str(state["region"]),
             "--scores", str(folder / "clasificacion.bin")]
    extra += [] if state.get("arrancado_con_monedas") else ["--signs"]      # con el modo ARCADE, los INSERT COIN del programa
    for at, level in state.get("niveles_puestos", []):     # el nivel del STAGE SELECT, que no va en el guion: en su interrupción
        extra += ["--poke", f"{at},ff5934,{level:02x}"]
    plain, _ = run(a, name, extra + regions, f"portada-{name}-sin")
    for k in ("interrupciones", "suma_encadenada", "suma_completa", "suma_final", "instrucciones", "paquetes_de_sonido", "suma_del_sonido"):
        if k == "suma_final" and state["pausa"]:        # parado en pausa: en la RAM de vídeo del juego queda el rótulo PAUSE
            continue
        if k != "instrucciones" and plain.get(k) != menu.get(k):
            bad.append(f"sin la portada, {k}: {plain.get(k)}, y con ella {menu.get(k)}")
    # Lo guardado en la memoria de la consola, leído al encender: los mismos ajustes y la misma clasificación.
    if (folder / "memoria.bin").exists():
        kept = OUT / name / "despues"
        kept.mkdir()
        (kept / "nada.bin").write_bytes(b"\xff" * 12)
        run(a, name, ["--stop", "500", "--menu", str(kept / "nada.bin"), "--menu-out", str(kept), "--ram-out", str(kept / "ram.bin"),
                      "--memory", str(folder / "memoria.bin"), *regions], f"portada-{name}-despues")
        after = json.loads((kept / "estado.json").read_text(encoding="utf-8"))
        if after["ajustes"] != saved(want["ajustes"]):
            bad.append(f"leído al encender: {after['ajustes']}")
        if table((kept / "ram.bin").read_bytes()) != table(ram):
            bad.append("la clasificación leída al encender no es la guardada")
    return dict(nombre=name, pasa=not bad, motivos=bad, interrupciones_en_total=state["interrupciones_en_total"],
                interrupciones=state["interrupciones"], entradas=state["entradas"], queda=got, faltas_de_fondo=video.get("faltas_de_fondo"),
                sumas={k: menu.get(k) for k in ("suma_encadenada", "suma_completa")})


TRACE = ROOT / "work" / "fase6" / "pausa" / "final-w.bin"    # una partida entera hasta el final (bc_free --watch): docs/fase6-consola.md


def loose(source: str, flags: list, args: list) -> bool:
    """Compila una prueba suelta de tools/host y la lanza."""
    import sem_audit
    gcc, exe = pathlib.Path(sem_audit.find_gcc(None)), OUT / (pathlib.Path(source).stem + ".exe")
    env = dict(os.environ, PATH=str(gcc.parent) + os.pathsep + os.environ["PATH"])
    OUT.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([str(gcc), "-O2", "-Wall", "-Wextra", "-Werror", *flags, "-o", str(exe), str(ROOT / "tools" / "host" / source)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if r.returncode == 0:
        r = subprocess.run([str(exe), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    print((r.stdout + r.stderr).strip())
    return r.returncode == 0


def pads_check() -> bool:
    """La lectura de mandos de la consola (saturn/bc_pads.h) con un SMPC de mentira: tools/host/pads_test.c."""
    return loose("pads_test.c", [], [])


def front_check() -> bool:
    """La portada, el rótulo de la pausa y la regla de los letreros de carga, sueltos: tools/host/front_test.c. Si está la
    traza de una partida entera, con ella."""
    return loose("front_test.c", ["-Wno-implicit-fallthrough", "-Wno-unused-function"], [str(TRACE)] if TRACE.exists() else [])


def host_fresh(build: str) -> None:
    """Se para si el programa del PC (work/host/BUILD) no está hecho con las fuentes de ahora: build.json apunta la
    huella de cada una. Pasó el 27-12-2026: la portada había cambiado, bc_free.exe era el de la víspera y las pruebas
    del menú en la consola emulada salían todas con el sonido distinto del PC."""
    import hashlib
    info = ROOT / "work" / "host" / build / "build.json"
    if not info.exists():
        sys.exit(f"no está {info}: tools/build_host.py")
    old = [p for p, digest in json.loads(info.read_text(encoding="utf-8")).get("entradas", {}).items()
           if not p.startswith("work/") and hashlib.sha256((ROOT / p).read_bytes()).hexdigest() != digest]
    if old:
        sys.exit(f"work/host/{build} no está hecho con las fuentes de ahora ({', '.join(old)}): tools/build_host.py")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", default="f2-5")
    ap.add_argument("--packs", type=pathlib.Path, default=ROOT / "work" / "saturn" / "gfx" / "PACKS.BIN")
    ap.add_argument("--packs-japan", type=pathlib.Path, default=ROOT / "work" / "saturn" / "gfx-japon" / "PACKS.BIN")
    ap.add_argument("--sound", type=pathlib.Path, default=ROOT / "work" / "saturn" / "sonido" / "SOUND.BIN")
    ap.add_argument("--sound-japan", type=pathlib.Path, default=ROOT / "work" / "saturn" / "sonido-japon" / "SOUND.BIN")
    ap.add_argument("--regions", type=pathlib.Path, default=ROOT / "work" / "saturn" / "regions" / "REGION.BIN")
    ap.add_argument("--only")
    ap.add_argument("--random")
    ap.add_argument("--stop", type=int, default=20000)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--pictures", action="store_true")
    ap.add_argument("--sheet", action="store_true")
    a = ap.parse_args(argv)
    host_fresh(a.build)
    a.packs, a.regions, a.pictures = a.packs.resolve(), a.regions.resolve(), a.pictures or a.sheet
    a.packs_japan, a.sound, a.sound_japan = a.packs_japan.resolve(), a.sound.resolve(), a.sound_japan.resolve()
    todo, pads = chosen(a), pads_check() and front_check()
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        results = list(pool.map(lambda k: check(a, k, todo[k]), todo))
    for r in results:
        print(f"{'pasa ' if r['pasa'] else 'FALLA'} {r['nombre']:26} {r.get('interrupciones_en_total', 0):6} interrupciones "
              f"{r.get('entradas', 0):4} entradas  {'; '.join(r['motivos'])}")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "result.json").write_text(json.dumps(dict(compilacion=a.build, recorridos=results), indent=1, ensure_ascii=False), encoding="utf-8")
    if a.sheet:
        items = [f"{r['nombre']} {int(p.name[:6])}={p}" for r in results for p in sorted((OUT / r["nombre"]).glob("[0-9]*-saturn.ppm"))]
        for n in range(0, len(items), 40):
            subprocess.run([PY, "-B", str(ROOT / "tools" / "contact_sheet.py"), str(OUT / f"hoja-{n // 40}.png"), "--cols", "8", "--scale", "0.5",
                            *items[n:n + 40]], check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
    good = sum(r["pasa"] for r in results)
    print(f"{good} de {len(results)} recorridos pasan")
    return 0 if pads and good == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
