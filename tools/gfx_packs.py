#!/usr/bin/env python3
"""Paquetes de gráficos de Saturn, uno por escena (fase 4): PACKS.BIN.

uso: gfx_packs.py [--japanese] [--captures f3-2p-s12,...] [--out work/saturn/gfx] [--name PACKS.BIN] [--store-max N]
                    [--jobs N] [--lose-weight N] [--demo-weight N] [--scene-weight N] [--japanese-weight N]

Entrada: el censo de casillas por escena que deja la comprobación de vídeo (tools/video_check.py:
work/vcheck/CAPTURA/casillas.bin; la escena es nivel * 256 + zona) y los gráficos de la placa
(work/dumps/batcir/gfx.bin). Sin --captures entran todos los censos que haya en work/vcheck. Hay cuatro clases:
  - las partidas jugadas: las grabaciones de MAME (f3-*, f4-azar-*) y, sobre todo, las partidas enteras al azar del
    PC, con los cinco personajes y en los tres idiomas (tools/play_census.py: azar-*). Dicen qué se ve y cuánto;
  - las que se pierden a propósito en cada escena (tools/lose_census.py: pierde-*; y las grabaciones f4-pierde-*).
    Una imagen suya pesa --lose-weight veces lo que una de una partida jugada, para que no falte lo que sale al
    perder en un sitio donde las jugadas no pierden;
  - las escenas que se pueden saltar, vistas enteras (tools/scene_census.py: escena-*): lo que pasa después de cada jefe,
    las entradas de los niveles y el final del juego. Las partidas al azar pulsan siempre y se las saltan. Una imagen
    suya pesa --scene-weight veces;
  - la demostración (demo-*, de tools/demo_census.py; y las grabaciones f3-attract y f4-attract2). Pesa --demo-weight
    veces: es siempre la misma, así que su censo es exacto, y dura poco al lado de las partidas.
La demostración tiene paquetes propios, con varias escenas seguidas cada uno (runtime/bc_scene.h: D000 a D008). Los que
harían falta a media música se leen con el de delante y esperan en la consola al final de los tramos del almacén
(FOLLOWERS; runtime/bc_screen.h, bcs_held): aquí se comprueba que caben, en el disco que menos almacén tiene, ellos y las
casillas de las escenas que pasan mientras tanto. El final del juego (la oficina, los créditos y la lista de nombres)
también tiene el suyo (06F0).
Las letras de los diálogos van todas en todos los paquetes de jugar, haya visto el censo las que haya visto en cada escena:
lo que se dice depende del idioma y de qué personaje hable. Son las que usan los textos del programa (letters), 5 KB.
EL JAPONÉS tiene su archivo de paquetes (--japanese, en work/saturn/gfx-japon; en el disco, PACKSJ.BIN): sus letras son más de
quinientas, 50 KB, y en los paquetes de los demás idiomas dejarían fuera otras tantas casillas de personajes. Lleva los mismos
censos, que lo que se juega es igual, más los que están hechos en japonés (work/vcheck-ja), y no lleva la letra europea que el
japonés no usa. Una imagen de un censo en japonés pesa --japanese-weight veces lo que la misma en otro: son pocos, y de lo
que solo sale en japonés (letreros y nombres) no hay otros.
Los marcadores y los rótulos (el fondo 1) usan una letra que cabe entera: sus 1.536 casillas (BCS_FONT1) van en todos los
paquetes, las haya visto el censo o no, así que en ningún idioma puede faltar un texto; las del menú de la versión de Saturn
(runtime/bc_front.c) son de esa misma letra. Con ellas van las del rótulo de la tienda, que en Saturn no cabe con los espacios de
la placa: las letras son las del juego y aquí se corren unos puntos (shop_cells; runtime/bc_fit.h).
Cómo se han elegido los pesos, medido en partidas que los paquetes no habían visto: docs/fase4-capa-saturn.md,
sección 11.
POR PARTES (runtime/bc_screen.h y runtime/bc_scene.h). Los dibujos de una escena con los de los cinco personajes no caben en la
memoria de la consola. Como en una partida de dos solo hacen falta los de dos, cada escena de jugar va además sin los de ninguno
(clave 10000 + escena), y los de cada personaje, aparte, con lo suyo de todo el juego (clave 20000 + personaje). Para tres
personajes, cada uno lleva otra más corta, con lo que más sale de lo suyo (clave 60000 + personaje). El entero queda para cuatro:
lleva apuntado de quién es cada casilla del almacén, y la consola se salta las del que no juega; por eso puede llevar más de las que
caben. De qué personaje es una casilla lo dicen las partidas del censo por quién juega (tools/who_census.py,
work/census/personajes: azar-*): la que casi nunca sale si él no juega (owners). Pero hay sitios donde salen personajes que no
juega nadie: los cinco en el final del juego y en la clasificación, el Alien Green de después del jefe del nivel 4... Las partidas
se saltan esas escenas, así que en cuáles pasa, y cuánto, lo dicen además las ramas de scene_census.py y de lose_census.py
(who_census.py --rest: escena-* y pierde-*) y la demostración; ahí, sus casillas van también en la parte de la escena.
Sin el censo de las partidas no hay partes, y la consola carga siempre el entero, sin saltarse nada.
El peso decide el orden: qué casillas de objeto son fijas, cuáles van al almacén y cuáles se quedan fuera de una
consola con el almacén pequeño. Salida, en work/saturn/gfx: PACKS.BIN (va al disco) y packs.json (lo que lleva
cada paquete y lo que se ha quedado fuera).

Por escena, lo que el censo ha visto en ella, ya en el formato de Saturn (4 bits por punto, con el color 0 y el 15
cambiados: el transparente de la placa es el 15 y el de Saturn el 0):
  fondo 1   casillas de 8x8 (32 bytes): la letra entera, por código (en la placa cada una son dos dibujos, para las
            columnas pares y para las impares, y en toda la letra son iguales: se comprueba); y detrás las demás, con su
            clave, que es código * 2 + columna impar: las del rótulo de la tienda y las que el censo haya visto en
            cualquier escena que no sean de la letra (dos en todo el juego)
  fondo 2   caracteres de 16x16 de VDP2: cuatro casillas de 8x8 seguidas (128 bytes). Los iguales se comparten
  fondo 3   cada casilla de 32x32 son cuatro caracteres de 16x16; los iguales, también dados la vuelta, se comparten. Si aun así no
            caben todos, los que menos se notan se cambian por el que más se les parece
            De los fondos 2 y 3, en las escenas de jugar, van además las casillas que no se han visto y están en la misma fila de
            dibujos que alguna vista (filas de 16 y de 8 códigos): son las que les tocan al lado en el mapa de la escena
  objetos   casillas de 16x16 de VDP1, por filas (128 bytes). Las que no pintan nada no llevan datos: van
            marcadas para que la consola ni las mande a VDP1 ni las cuente como falta. Las más vistas son fijas
            (se cargan en VDP1); las siguientes van al almacén (la consola las guarda comprimidas, en la RAM baja
            y en lo que sobra del cartucho, y las sube a VDP1 cuando salen en pantalla): cada una son cuatro
            palabras de máscara (un bit por palabra de 16 bits de la casilla, la primera en el bit de más peso) y
            las palabras que no son cero. El paquete lleva hasta --store-max (por omisión, las que admite la
            tabla); cada consola se queda con las que le caben, las más vistas primero
Los límites son los de runtime/bc_screen.h (lo que cabe en la memoria de VDP2 y de VDP1). Si una escena no cabe,
se quedan fuera las casillas menos vistas, y packs.json dice cuántas y cuánto pesan (imágenes en las que salían),
y cuántas casillas del almacén se quedarían con distintos tamaños de almacén.

Formato (big-endian; cada paquete empieza en un sector de 2048 bytes):
  las claves: la escena, para un paquete entero; 10000 + escena, para la parte de una escena; 20000 + personaje, para la de uno, y
  60000 + personaje, para la recortada
  sector 0: "BCGP0009", u32 paquetes, u32 sectores en total; por paquete: u32 clave, u32 primer sector, u8 cuántos de
            los paquetes que van detrás se leen con él, u24 sectores
  paquete: cabecera de 128 bytes: "BCG8", u32 clave, n1, n2, c2, n3, c3, ns; u32 casillas de objeto fijas; u32
           casillas de objeto del almacén; u32 casillas que no pintan nada; cuatro u32 con lo que se ha quedado
           fuera de cada clase; u32 bytes de las casillas del almacén; u32 bytes del comprimido; u32 suma de lo
           que sigue a la cabecera hasta el final del último sector (girar un bit y sumar, como el resto del
           disco); u32 ventana con la que se ha comprimido (quien lo descomprime necesita esa o una mayor); u32, en la
           parte de una escena, los bytes de almacén del personaje que más ocupa; cinco u32, en un paquete entero, cuántas de las
           casillas del almacén son de cada personaje
           y, pegado a la cabecera, todo lo demás comprimido de un tirón (runtime/bc_unpack.h; lo comprime
           tools/host/bc_lzpack.c, que además lo descomprime y compara), con 275 bytes de relleno detrás. Lo
           que lleva, en este orden (la consola lo lee con una sola orden al lector y cada cosa va a su sitio
           según sale; el almacén va el último, y cuando ya no le cabe más deja de leer):
           tablas de los fondos: claves de las casillas del fondo 1 que no son de la letra (u32 * n1); códigos del fondo 2 (u16 * n2) y su carácter
           (u16 * n2; 0, en blanco); códigos del fondo 3 (u16 * n3, hasta múltiplo de 4) y sus cuatro
           caracteres (u16 * 4 * n3): el número en los 11 bits de abajo; bit 13: no es el suyo, sino el más parecido; bit 14: va
           dado la vuelta de lado; bit 15: de arriba abajo
           tabla de objetos: u32 * ns, en orden de código; los 17 bits de abajo: lo que va del código de la
           anterior al de esta (la primera, desde 0; así las rachas de códigos seguidos salen iguales y
           comprimidas no ocupan casi nada); bit 31: no pinta nada; bit 30: va en el almacén, y los bits 17 a 19, de qué
           personaje es (su número más uno; 0: de la escena); las demás son fijas, con datos en este orden
           casillas del fondo 1 (las de la letra y las n1); caracteres del fondo 2; caracteres del fondo 3; casillas de objeto fijas
           casillas de objeto del almacén, las más vistas primero, seguidas: u16 con su número (su puesto entre
           las del almacén, las de la escena delante y las de cada personaje detrás, y cada grupo en orden de código, que es como
           las cuenta la tabla de objetos) y la casilla con su máscara
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import os
import pathlib
import re
import struct
import subprocess
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
SECTOR = 2048
HEAD = 128                                          # BCS_PACK_HEAD
TOKEN = 275                                         # BCU_TOKEN: el relleno que el descompresor pide detrás
PARTS = ("tablas_de_fondos", "tabla_de_objetos", "fondo_1", "fondo_2", "fondo_3", "objetos_fijos", "almacen")
TEXEL = np.array([15, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 0], dtype=np.uint8)


def limits() -> dict:
    """Los límites, de runtime/bc_screen.h: una sola fuente."""
    text = (ROOT / "runtime" / "bc_screen.h").read_text(encoding="utf-8")
    out = {}
    for name in ("BCS_FONT1", "BCS_KEYS1", "BCS_MAX2", "BCS_MAX3", "BCS_QUAD_NEAR", "BCS_TILES2", "BCS_TILES3", "BCS_SPRITES", "BCS_PINNED", "BCS_WHOLE_MAX",
                 "BCS_CROWD_MAX", "BCS_STORE_MAX", "BCS_PEOPLE", "BCS_FIGHTER_MAX", "BCS_SHORT_MAX", "BCS_SHORT_BYTES", "BCS_KEY_PART",
                 "BCS_KEY_FIGHTER", "BCS_KEY_SHORT", "BCS_EMPTIES", "BCS_TABLE_ROOM", "BCS_PACK_HEAD", "BCS_RUNS"):
        m = re.search(rf"#define {name} (0x[0-9a-fA-F]+|\d+)u", text)
        if not m:
            sys.exit(f"no encuentro {name} en runtime/bc_screen.h")
        out[name] = int(m.group(1), 0)
    text = (ROOT / "runtime" / "bc_fit.h").read_text(encoding="utf-8")
    for name in ("BCE_DRAWN", "BCE_DRAWN_ROW", "BCE_WORD2", "BCE_WORD2_END", "BCE_WORD3", "BCE_WORD3_END"):
        m = re.search(rf"#define {name} (0x[0-9a-fA-F]+|\d+)u", text)
        if not m:
            sys.exit(f"no encuentro {name} en runtime/bc_fit.h")
        out[name] = int(m.group(1), 0)
    text = (ROOT / "runtime" / "bc_unpack.h").read_text(encoding="utf-8")
    m = re.search(r"#define BCU_LITERALS (\d+)u", text)
    if out["BCS_PEOPLE"] != len(FIGHTERS):
        sys.exit("los personajes no son los de runtime/bc_screen.h")
    if out["BCS_PACK_HEAD"] != HEAD or not m or int(m.group(1)) + 5 != TOKEN:
        sys.exit("la cabecera o el relleno de los paquetes no son los de runtime/bc_screen.h y runtime/bc_unpack.h")
    m = re.search(r"#define BCU_WINDOW (0x[0-9a-fA-F]+|\d+)u", text)
    if not m:
        sys.exit("no encuentro BCU_WINDOW en runtime/bc_unpack.h")
    out["BCU_WINDOW"] = int(m.group(1), 0)
    return out


def packer() -> pathlib.Path:
    """El compresor (tools/host/bc_lzpack.c), compilado en work/host/tools si no está al día."""
    import sem_audit
    sources = [ROOT / "tools" / "host" / "bc_lzpack.c", ROOT / "runtime" / "bc_unpack.h"]
    exe = ROOT / "work" / "host" / "tools" / "bc_lzpack.exe"
    if not exe.exists() or any(src.stat().st_mtime > exe.stat().st_mtime for src in sources):
        gcc = sem_audit.find_gcc(None)
        if not gcc:
            sys.exit("no encuentro gcc para compilar tools/host/bc_lzpack.c")
        exe.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run([gcc, "-O2", "-Wall", "-Wextra", "-I", str(ROOT / "runtime"), "-o", str(exe), str(sources[0])],
                           capture_output=True, text=True)
        if r.returncode:
            sys.exit(f"tools/host/bc_lzpack.c no compila:\n{r.stderr}")
    return exe


def squash(exe: pathlib.Path, work: pathlib.Path, key: int, parts: list) -> bytes:
    """Las partes de un paquete, comprimidas de un tirón (y comprobadas: bc_lzpack las descomprime y compara)."""
    plain, packed = work / f"{key:04x}.partes", work / f"{key:04x}.lz"
    plain.write_bytes(b"".join(parts))
    r = subprocess.run([str(exe), str(plain), str(packed), "--parts", ",".join(str(len(x)) for x in parts), "--skew", str(HEAD)],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"escena {key:04x}: el compresor falla: {r.stderr.strip()}")
    data = packed.read_bytes()
    plain.unlink()
    packed.unlink()
    return data


# Las clases de censo que no son de partidas jugadas, por cómo empiezan los nombres de sus carpetas, y cuántas veces
# pesa una imagen suya lo que una de una partida jugada.
LOSE, LOSE_WEIGHT = ("pierde-", "f4-pierde-"), 12
DEMO, DEMO_WEIGHT = ("demo-", "f3-attract", "f4-attract"), 48
SCENE, SCENE_WEIGHT = ("escena-",), 4
# La letra de los diálogos: casillas de objeto seguidas. Los textos del programa guardan el número de la casilla, una palabra
# por letra (los 16 bits de abajo).
FONT, FONT_RUN = (0x1af10, 0x1aff2), 4
# Los textos en japonés: las tablas de punteros por idioma del programa (vista de código; el primero de cada una es el japonés, y
# la de los diálogos lleva los de sus once escenas delante de los del inglés) y las casillas de su letra, más las de FONT que usen.
TEXT_TABLES, TALK_TABLES = (0x22870, 0x93c30, 0x93f42, 0x9606c, 0x96994, 0xa1642, 0xa2206), (0x9cabc, 0x9cb0c)
KANA = (0x10300, 0x10800)
JAPANESE, JAPANESE_WEIGHT = "vcheck-ja", 8
# El rótulo de la tienda: sus dos palabras del medio y los puntos que se corren a la derecha (runtime/bc_fit.h). Son de la letra
# grande del juego, de 16x16: cifras y letras seguidas desde 0x300, ocho por cada dos filas de dieciséis casillas.
SHOP_WORDS = (("YOUR", 5), ("UPGRADE", 3))
# Qué paquetes traen detrás los que siguen (tools/demo_census.py y runtime/bc_scene.h dicen qué lleva cada uno): la
# historia entera se lee al empezar, y el segundo personaje, con el primero. Los demás empiezan donde cambia la música.
FOLLOWERS = {0xD000: 2, 0xD003: 1}
INTRO_KEYS = (0xD001, 0xD002)                       # las partes de la presentación con frases en letra de diálogo
DEMO_KEYS = 0xD000                                  # BC_DEMO: de aquí en adelante, los paquetes de la demostración
ENDING = 0x06f0                                     # BC_ENDING: el final del juego
# Los tramos del almacén (RAM baja y cartucho) del disco que menos tiene, y algo menos por si crece el código. El de la RAM baja
# es el de las puertas, que llevan el guion en ella (612.064); el del cartucho, el de los discos con menú (626.688).
SMALLEST_STORE = (602112, 616448)


# La consola en la que se juega (work/saturn/jugar-menu*): con sus tramos se cuenta qué casillas cabrían por partes.
PLAY_STORE = (833440, 626688)
# Los personajes: su tramo de casillas de la ROM, por su número (FF826B). Dentro, una casilla es suya si de las imágenes en que
# sale, las que no juega él son menos de OWN; fuera de su tramo, si además ha salido en OWN_SEEN imágenes y ningún otro la acompaña
# tanto (OWN_OTHER). De las que el censo por quién juega no ha visto, son suyas las de su tramo.
FIGHTERS = ((0x0000, 0x1b80), (0x1b80, 0x3900), (0x3900, 0x4b80), (0x4b80, 0x6580), (0x6580, 0x8380))
OWN, OWN_SEEN, OWN_OTHER = 0.03, 50, 0.9
WHO = ROOT / "work" / "census" / "personajes"
OPENING = r"demo-\w\w"             # los censos de la demostración entera, sin echar monedas (tools/demo_census.py)


def object_rows(paths: list) -> np.ndarray:
    """(clave, código, imágenes) de las casillas de objeto de unos censos."""
    rows = [np.zeros((0, 3), np.int64)]
    for path in paths:
        a = np.fromfile(path, dtype="<u4").reshape(-1, 4).astype(np.int64)
        rows.append(a[(a[:, 0] != 0xffffffff) & (a[:, 1] == 0)][:, (0, 2, 3)])
    return np.concatenate(rows)


def owners(paths: list, others: list) -> tuple[np.ndarray, dict]:
    """De quién es cada casilla de objeto: el número del personaje, o -1 si no es de ninguno. Y, de las que son de alguno, las que
    alguna vez salen sin que él juegue: {escena: {código: qué parte de las veces que sale en ella}}.

    paths: el censo por quién juega de las partidas, que es lo único que dice de quién es cada una. others: lo que las partidas no
    enseñan, y cuenta solo para lo segundo: [(censos, cuánto pesa cada imagen suya, qué escena o None)]. La demostración sin tocar nada
    cuenta solo en la escena 0000: desde que se enciende hasta que empieza no juega nadie, y la clasificación enseña las figuras de
    los cinco; las partidas echan la moneda antes de llegar ahí."""
    size = 0x20000
    rows = object_rows(paths)
    people, code, count = rows[:, 0] >> 16, rows[:, 1], rows[:, 2]
    total, alone = np.zeros(size, np.int64), np.zeros((len(FIGHTERS), size), np.int64)     # imágenes en que sale; y sin cada uno
    np.add.at(total, code, count)
    for who in range(len(FIGHTERS)):
        other = (people >> who & 1) == 0
        np.add.at(alone[who], code[other], count[other])
    alone = alone / np.maximum(total, 1)
    second = np.sort(alone, axis=0)[1]                                  # el que la acompaña más después del primero
    out = np.full(size, -1, np.int64)
    inside = np.zeros(size, bool)
    for who, (first, last) in enumerate(FIGHTERS):
        inside[first:last] = True
        mine = alone[who] < OWN
        out[first:last][mine[first:last]] = who
    for who in range(len(FIGHTERS)):
        out[~inside & (total >= OWN_SEEN) & (alone[who] < OWN / 2) & (second > 1 - OWN_OTHER)] = who
    for more, weight, only in others:
        r = object_rows(more)
        rows = np.concatenate([rows, (r if only is None else r[r[:, 0] == only]) * (1, 1, weight)])
    people, scene, code, count = rows[:, 0] >> 16, rows[:, 0] & 0xffff, rows[:, 1], rows[:, 2]
    shared = {}
    owner = out[code]
    for key in np.unique(scene):
        here = (scene == key) & (owner >= 0)
        without = here & ((people >> np.maximum(owner, 0) & 1) == 0)
        every, some = np.zeros(size, np.int64), np.zeros(size, np.int64)
        np.add.at(every, code[here], count[here])
        np.add.at(some, code[without], count[without])
        shared[int(key)] = {int(c): some[c] / every[c] for c in np.nonzero(some)[0]}
    return out, shared


def letters() -> list:
    """Las casillas de la letra que usan los textos del programa: las que salen en tiras de FONT_RUN palabras o más, todas de
    la letra (sueltas también las hay en el código y en los datos, por casualidad)."""
    w = np.fromfile(ROOT / "work" / "dumps" / "batcir" / "program.bin", dtype=">u2").astype(np.int64) | 0x10000
    edges = np.flatnonzero(np.diff(np.concatenate([[False], (w >= FONT[0]) & (w < FONT[1]), [False]]).astype(np.int8)))
    return sorted({int(c) for a, b in zip(edges[::2], edges[1::2]) if b - a >= FONT_RUN for c in w[a:b]})


def japanese_letters() -> list:
    """Las casillas de la letra que usan los textos en japonés: las de los trozos del programa donde están."""
    data = (ROOT / "work" / "dumps" / "batcir" / "program.bin").read_bytes()
    code = (ROOT / "work" / "dumps" / "batcir" / "opcodes.bin").read_bytes()
    pointer = lambda at: struct.unpack_from(">I", code, at)[0]
    word = lambda at: struct.unpack_from(">H", data, at)[0]
    mine = {pointer(t) for t in TEXT_TABLES}
    rest = {pointer(t + 4 * n) for t in TEXT_TABLES for n in range(1, 6)} | {pointer(TALK_TABLES[1])}
    for at in range(TALK_TABLES[0], TALK_TABLES[1], 4):      # las escenas, hasta la primera casilla que no es un puntero
        if not min(mine) - 0x40000 < pointer(at) < pointer(TALK_TABLES[1]):
            break
        mine.add(pointer(at))
    out = set()
    for base in mine:
        # Delante van los sitios de los textos, contados desde el principio de la tabla: hasta el primero de ellos.
        first, at = 0x10000, base
        while at < base + first:
            if word(at):
                first = min(first, word(at))
            at += 2
        end = min(x for x in rest | mine if x > base)
        text = np.frombuffer(data[at:max(end, at)], dtype=">u2").astype(np.int64) | 0x10000
        out |= {int(c) for c in text if KANA[0] <= c < KANA[1] or FONT[0] <= c < FONT[1]}
    return sorted(out)


def census(paths, lose_weight: int = LOSE_WEIGHT, demo_weight: int = DEMO_WEIGHT, scene_weight: int = SCENE_WEIGHT,
           japanese_weight: int = JAPANESE_WEIGHT) -> dict:
    """Junta los censos: por escena, en cuántas imágenes ha salido cada casilla, contando cada imagen de una partida
    perdida a propósito lose_weight veces, cada una de la demostración demo_weight veces y cada una de las escenas que se
    pueden saltar scene_weight veces; y, si el censo está hecho en japonés, japanese_weight veces eso."""
    scenes: dict[int, dict] = {}
    sums: dict[tuple[int, int], np.ndarray] = {}            # (escena, clase de casilla) -> veces por casilla
    for path in paths:
        name = path.parent.name
        times = (lose_weight if name.startswith(LOSE) else demo_weight if name.startswith(DEMO)
                 else scene_weight if name.startswith(SCENE) else 1) * (japanese_weight if path.parent.parent.name == JAPANESE else 1)
        a = np.fromfile(path, dtype="<u4").reshape(-1, 4)
        for key, frames, first in a[a[:, 0] == 0xffffffff][:, 1:]:
            s = scenes.setdefault(int(key), dict(frames=0, captures=[], kinds=[{}, {}, {}, {}]))
            s["frames"] += int(frames)
            s["captures"].append(name)
        t = a[a[:, 0] != 0xffffffff].astype(np.int64)
        both = t[:, 0] * 4 + t[:, 1]
        for pair in np.unique(both).tolist():
            u = t[both == pair]                             # cada casilla sale una vez por censo, escena y clase
            total = sums.get((pair >> 2, pair & 3))
            if total is None or len(total) <= u[:, 2].max():
                bigger = np.zeros(int(u[:, 2].max()) + 0x4000, np.int64)
                if total is not None:
                    bigger[:len(total)] = total
                total = sums[(pair >> 2, pair & 3)] = bigger
            total[u[:, 2]] += u[:, 3] * times
    for (key, kind), total in sums.items():
        used = np.flatnonzero(total)
        scenes[key]["kinds"][kind] = dict(zip(used.tolist(), total[used].tolist()))
    return scenes


def texels(groups: np.ndarray) -> np.ndarray:
    """groups: (..., 4) bytes de la placa (cuatro planos de ocho puntos) -> (..., 8) puntos de Saturn."""
    bits = np.unpackbits(groups, axis=-1).reshape(groups.shape[:-1] + (4, 8))
    pens = bits[..., 0, :] | (bits[..., 1, :] << 1) | (bits[..., 2, :] << 2) | (bits[..., 3, :] << 3)
    return TEXEL[pens]


def nibbles(t: np.ndarray) -> np.ndarray:
    """(..., 2n) puntos -> (..., n) bytes, el de la izquierda en el medio byte alto."""
    return ((t[..., 0::2] << 4) | t[..., 1::2]).astype(np.uint8)


def char16(t: np.ndarray) -> bytes:
    """16x16 puntos -> carácter de VDP2 de 2x2 casillas: arriba izquierda, arriba derecha, abajo izquierda, abajo derecha."""
    return b"".join(nibbles(t[y:y + 8, x:x + 8]).tobytes() for y in (0, 8) for x in (0, 8))


def cell1(gfx: np.ndarray, key: int) -> bytes:
    code, odd = key >> 1, key & 1
    at = 0x800000 + code * 64 + (4 if odd else 0)
    groups = np.stack([gfx[at + y * 8:at + y * 8 + 4] for y in range(8)])
    return nibbles(texels(groups)).tobytes()


def points1(gfx: np.ndarray, code: int) -> np.ndarray:
    """Una casilla del fondo 1 en puntos, 8x8."""
    at = 0x800000 + code * 64
    return texels(np.stack([gfx[at + y * 8:at + y * 8 + 4] for y in range(8)]))


def shop_cells(gfx: np.ndarray, lim: dict) -> dict:
    """Las casillas del rótulo de la tienda que no son de la letra: clave -> casilla. Dos filas de BCE_DRAWN_ROW, desde la
    columna BCE_WORD2: cada palabra, en su sitio de la placa y corrida."""
    strip = np.zeros((16, 8 * lim["BCE_DRAWN_ROW"]), np.uint8)
    for (word, shift), first, last in zip(SHOP_WORDS, (lim["BCE_WORD2"], lim["BCE_WORD3"]), (lim["BCE_WORD2_END"], lim["BCE_WORD3_END"])):
        if 2 * len(word) != last - first:
            sys.exit("las palabras del rótulo de la tienda no son las de runtime/bc_fit.h")
        for n, letter in enumerate(word):
            i = 10 + ord(letter) - ord("A")
            code = 0x300 + (i & 7) * 2 + (i >> 3) * 0x20
            left = 8 * (first - lim["BCE_WORD2"]) + shift + 16 * n
            strip[:8, left:left + 16] = np.hstack([points1(gfx, code), points1(gfx, code + 1)])
            strip[8:, left:left + 16] = np.hstack([points1(gfx, code + 0x10), points1(gfx, code + 0x11)])
    return {(lim["BCE_DRAWN"] + half * lim["BCE_DRAWN_ROW"] + n) * 2: nibbles(strip[8 * half:8 * half + 8, 8 * n:8 * n + 8]).tobytes()
            for half in (0, 1) for n in range(lim["BCE_DRAWN_ROW"])}


def layer1(gfx: np.ndarray, seen: dict, lim: dict) -> tuple[list, bytes]:
    """Lo que llevan todos los paquetes del fondo 1: las claves de las que no son de la letra y las casillas, las de la letra
    delante. seen: las que ha visto el censo en todas las escenas."""
    font = b""
    for code in range(lim["BCS_FONT1"]):
        if cell1(gfx, 2 * code) != cell1(gfx, 2 * code + 1):
            sys.exit(f"la casilla {code:x} de la letra tiene dos dibujos: runtime/bc_screen.h (bcs_char1) cuenta con que no")
        font += cell1(gfx, 2 * code)
    more = shop_cells(gfx, lim)
    for code in {k >> 1 for k in seen}:
        if code >= lim["BCS_FONT1"] and 2 * code not in more:
            more[2 * code] = cell1(gfx, 2 * code)
            if cell1(gfx, 2 * code + 1) != more[2 * code]:
                more[2 * code + 1] = cell1(gfx, 2 * code + 1)
    if len(more) > lim["BCS_KEYS1"]:
        sys.exit(f"{len(more)} casillas del fondo 1 que no son de la letra: caben {lim['BCS_KEYS1']}")
    return sorted(more), font + b"".join(more[k] for k in sorted(more))


def tile2(gfx: np.ndarray, code: int) -> bytes:
    at = (0x10000 + code) * 128
    return char16(texels(gfx[at:at + 128].reshape(16, 2, 4)).reshape(16, 16))


def tile3(gfx: np.ndarray, code: int) -> list[np.ndarray]:
    """Los cuatro caracteres de una casilla del fondo 3, en puntos: los dos de arriba y los dos de abajo."""
    at = (0x4000 + code) * 512
    t = texels(gfx[at:at + 512].reshape(32, 4, 4)).reshape(32, 32)
    return [t[y:y + 16, x:x + 16] for y in (0, 16) for x in (0, 16)]


def turned(t: np.ndarray, how: int) -> np.ndarray:
    """Dado la vuelta: how, 1, de lado; 2, de arriba abajo; 3, las dos cosas."""
    return t[::-1 if how & 2 else 1, ::-1 if how & 1 else 1]


def beside(seen: dict, row: int, end: int) -> list:
    """Las casillas que no se han visto y están en la misma fila de dibujos (row códigos seguidos) que alguna vista."""
    return [c for k in sorted({c // row for c in seen}) for c in range(k * row, min(k * row + row, end)) if c not in seen]


def half_seen(seen: dict) -> list:
    """Las casillas de objeto que no se han visto y están en una fila de 16 en la que se ha visto la mitad o más, fuera de los tramos de
    los personajes. Es para el final del juego: enseña cosas al azar, y uno de los cinco retratos de la pantalla de la pared no había
    salido en ninguna partida del censo."""
    first, rows = FIGHTERS[-1][1], collections.Counter(c // 16 for c in seen)
    return [c for row in sorted(rows) if row * 16 >= first and rows[row] >= 8 for c in range(row * 16, row * 16 + 16) if c not in seen]


def nearest(chars: list, uses: list, room: int) -> dict:
    """Qué caracteres (de 16x16 puntos) se cambian por el que más se les parece para que queden room: número -> (número del que va en
    su lugar, cómo dado la vuelta, puntos que cambian). Se eligen los que menos puntos cambian en total, contando las veces que sale
    cada uno; el que sustituye a otro se queda siempre."""
    n = len(chars)
    if n <= room:
        return {}
    points = np.stack(chars)
    spread = lambda x: (x.reshape(len(x), -1, 1) == np.arange(16, dtype=np.uint8)).reshape(len(x), -1).astype(np.float32)
    mine, equal, how = spread(points), np.zeros((n, n), np.float32), np.zeros((n, n), np.uint8)
    for h in range(4):                              # puntos iguales de cada uno con cada uno de los demás en cada postura
        now = mine @ spread(np.stack([turned(x, h) for x in points])).T
        better = now > equal
        equal[better] = now[better]
        how[better] = h
    wrong = 256.0 - equal
    np.fill_diagonal(wrong, 1e9)
    order = np.argsort(wrong * np.array(uses, dtype=np.float64)[:, None], axis=None, kind="stable")
    gone, stays = {}, set()
    for at in order.tolist():
        a, b = divmod(at, n)
        if a in gone or a in stays or b in gone:
            continue
        gone[a] = (b, int(how[a, b]), int(wrong[a, b]))
        stays.add(b)
        if n - len(gone) == room:
            return gone
    sys.exit("los caracteres del fondo 3 no caben ni cambiando los parecidos")


def layer3(gfx: np.ndarray, seen: dict, more: list, lim: dict) -> tuple[dict, bytes, dict]:
    """El fondo 3 de un paquete: código -> sus cuatro caracteres como van en la tabla, los caracteres, y cuentas. more: casillas
    que no se han visto y van también si cabe todo sin cambiar nada."""
    if more:
        with_more = layer3(gfx, {**seen, **{c: 0 for c in more}}, [], lim)
        if not with_more[2]["cambiados_por_uno_parecido"] and len(with_more[0]) == len(seen) + len(more):
            return with_more
    codes = by_use(seen)[:lim["BCS_TILES3"]]
    number, chars, uses, quads = {}, [], [], {}
    for code in codes:
        quads[code] = []
        for t in tile3(gfx, code):
            if not t.any():
                quads[code].append((-1, 0))             # el 0 es el que va en blanco
                continue
            data, h = min((turned(t, h).tobytes(), h) for h in range(4))
            if data not in number:
                number[data] = len(chars)
                chars.append(turned(t, h))
                uses.append(0)
            uses[number[data]] += seen[code]
            quads[code].append((number[data], h))
    gone = nearest(chars, uses, lim["BCS_MAX3"])
    place = {n: 1 + k for k, n in enumerate(n for n in range(len(chars)) if n not in gone)}
    out = {}
    for code in codes:
        out[code] = []
        for n, h in quads[code]:
            near = n in gone
            if near:
                n, more, _ = gone[n]
                h ^= more
            out[code].append(0 if n < 0 else place[n] | (lim["BCS_QUAD_NEAR"] if near else 0) | h << 14)
    shown = 4 * sum(seen[code] for code in codes)
    about = dict(caracteres=len(place), caracteres_sin_compartir=4 * len(codes), distintos=len(chars), cambiados_por_uno_parecido=len(gone),
                 puntos_que_cambian_de_256_media=round(sum(g[2] for g in gone.values()) / max(len(gone), 1), 1),
                 puntos_que_cambian_de_256_como_mucho=max((g[2] for g in gone.values()), default=0),
                 parecidos_pct_de_apariciones=round(100.0 * sum(uses[n] for n in gone) / max(shown, 1), 3))
    return out, b"".join(char16(chars[n]) for n in place), about


def sprite(gfx: np.ndarray, code: int) -> bytes:
    at = code * 128
    return nibbles(texels(gfx[at:at + 128].reshape(16, 2, 4)).reshape(16, 16)).tobytes()


def squeeze(tile: bytes) -> bytes:
    """Una casilla de objeto como va en el almacén: máscara de sus 64 palabras y las que no son cero."""
    words = np.frombuffer(tile, dtype=">u2")
    return np.packbits(words != 0).tobytes() + words[words != 0].tobytes()


def unsqueeze(data: bytes) -> bytes:
    mask = np.unpackbits(np.frombuffer(data[:8], dtype=np.uint8)).astype(bool)
    words = np.zeros(64, dtype=">u2")
    words[mask] = np.frombuffer(data[8:8 + 2 * int(mask.sum())], dtype=">u2")
    return words.tobytes()


def pad(data: bytes) -> bytes:
    return data + b"\0" * (-len(data) % SECTOR)


def word_sum(data: bytes, s: int = 0) -> int:
    for (w,) in struct.iter_unpack(">I", data):
        s = (((s << 1) | (s >> 31)) + w) & 0xffffffff
    return s


def by_use(seen: dict) -> list:
    return sorted(seen, key=lambda k: (-seen[k], k))


POOLS = (400, 500, 600, 700, 800, 900, 1000)       # tamaños de almacén, en KiB, para los que packs.json da cuentas


def object_table(key: int, order: list, flag) -> list:
    """La tabla de objetos: por casilla, en orden de código, sus dos bits y lo que va del código anterior al suyo."""
    if order and order[-1] >= 0x20000:
        sys.exit(f"paquete {key:04x}: un código de objeto no cabe en 17 bits")
    return [flag(c) | (c - before) for c, before in zip(order, [0] + order[:-1])]


def pack_head(lim: dict, key: int, counts: tuple, cuts: list, store: int, packed: int, body: bytes, spare: int = 0,
              own: tuple = (0,) * len(FIGHTERS)) -> bytes:
    head = b"BCG8" + struct.pack(">I", key) + struct.pack(">9I", *counts) + struct.pack(">4I", *cuts)
    head += struct.pack(">5I", store, packed, word_sum(body), lim["BCU_WINDOW"], spare) + struct.pack(f">{len(own)}I", *own)
    return head + b"\0" * (HEAD - len(head))


def build_fighter(gfx: np.ndarray, who: int, seen: dict, lim: dict, exe: pathlib.Path, work: pathlib.Path, short: bool) -> tuple[bytes, dict]:
    """La parte de un personaje: solo casillas del almacén, las suyas de todas las escenas de jugar. short: la recortada, lo que más
    sale hasta llenar el sitio que tiene."""
    key = lim["BCS_KEY_FIGHTER"] + who + (lim["BCS_KEY_SHORT"] if short else 0)
    data = {code: sprite(gfx, code) for code in seen}
    drawn = [code for code in by_use(seen) if data[code] != b"\0" * 128]
    small = {code: squeeze(data[code]) for code in drawn}
    kept, used = [], 0
    for code in drawn[:lim["BCS_SHORT_MAX" if short else "BCS_FIGHTER_MAX"]]:
        used += len(small[code])
        if short and used > lim["BCS_SHORT_BYTES"]:
            break
        kept.append(code)
    order = sorted(kept)
    number = {code: n for n, code in enumerate(order)}
    store = b"".join(struct.pack(">H", number[code]) + small[code] for code in order)       # caben todas: van en orden de código
    parts = [b"", struct.pack(f">{len(order)}I", *object_table(key, order, lambda c: 0x40000000)), b"", b"", b"", b"", store]
    packed = squash(exe, work, key, parts)
    body = packed + b"\0" * TOKEN
    body += b"\0" * (-(HEAD + len(body)) % SECTOR)
    head = pack_head(lim, key, (0, 0, 0, 0, 0, len(order), 0, len(order), 0), [0, 0, 0, len(drawn) - len(kept)], len(store), len(packed), body)
    sizes = [len(small[code]) for code in order]
    weight = lambda codes: sum(seen[c] for c in codes)
    return head + body, dict(personaje=who, clase="recortada" if short else "personaje", sectores=(HEAD + len(body)) // SECTOR,
                             bytes_comprimidos=len(packed), bytes_sin_comprimir=sum(len(x) for x in parts), casillas=len(order),
                             casillas_bytes=sum(sizes), fuera=len(drawn) - len(kept),
                             fuera_pct_de_apariciones=round(100.0 * weight(drawn[len(kept):]) / max(weight(drawn), 1), 3))


def parts_room(infos: list, fighters: list, lim: dict, store: tuple) -> list:
    """Lo que no cabe de cada escena por partes en una consola con esos tramos de almacén (runtime/bc_screen.h, bcs_store_begin): con
    la peor pareja de personajes, el primero al final del primer tramo y el otro al final del segundo; y con tres recortados."""
    def left_out(info: dict, room: list) -> dict:
        if min(room) < 0:
            sys.exit(f"los personajes no caben en el almacén {store}")
        run = used = kept = 0
        for n in info["objetos"]["almacen_casillas_bytes"]:
            while run < 2 and used + n > room[run]:
                run, used = run + 1, 0
            if run == 2:
                break
            used, kept = used + n, kept + 1
        weights = info["objetos"]["almacen_pesos"]
        return dict(fuera=info["objetos"]["en_el_almacen"] - kept, fuera_pct=round(100.0 * sum(weights[kept:]) / max(info["objetos"]["peso"], 1), 4))

    size = [(f["casillas_bytes"] + 3) & ~3 for f in fighters]
    first = store[0] - 4 * lim["BCS_STORE_MAX"]
    report = []
    for info in infos:
        pairs = [dict(left_out(info, [first - size[a], store[1] - size[b]]), con=[a, b])
                 for a in range(len(size)) for b in range(len(size)) if a != b]
        report.append(dict(escena=info["escena"], casillas=info["objetos"]["en_el_almacen"], con_dos=max(pairs, key=lambda x: x["fuera"]),
                           con_tres=left_out(info, [first - lim["BCS_SHORT_BYTES"], store[1] - 2 * lim["BCS_SHORT_BYTES"]])))
    return report


def crowd_room(info: dict, lim: dict, store: tuple) -> dict:
    """Con cuatro personajes, lo que falta de un paquete entero en una consola con esos tramos de almacén (runtime/bc_screen.h,
    bcs_store_seats y bcs_store_feed): de media entre los cinco que pueden no estar, y con el que peor."""
    o, cases = info["objetos"], []
    for absent in range(len(FIGHTERS)):
        mine = [(size, n) for size, n, who in zip(o["almacen_casillas_bytes"], o["almacen_pesos"], o["almacen_de"]) if who != absent]
        run, used, kept = 0, 4 * len(mine), 0
        if len(mine) > lim["BCS_STORE_MAX"] or used > store[0]:
            sys.exit(f"escena {info['escena']}: sin el personaje {absent} quedan {len(mine)} casillas, y en la tabla no caben")
        for size, _ in mine:
            while run < len(store) and used + size > store[run]:
                run, used = run + 1, 0
            if run == len(store):
                break
            used, kept = used + size, kept + 1
        lost = sum(n for _, n in mine[kept:]) + sum(o["fuera_pesos"][who] for who in range(-1, len(FIGHTERS)) if who != absent)
        cases.append((100.0 * lost / max(o["peso"], 1), kept, absent))
    return dict(escena=info["escena"], se_quedan=min(c[1] for c in cases), fuera_pct=round(sum(c[0] for c in cases) / len(cases), 4),
                fuera_pct_como_mucho=round(max(cases)[0], 4), sin=max(cases)[2])


def build(gfx: np.ndarray, key: int, scene: dict, lim: dict, store_max: int, exe: pathlib.Path, work: pathlib.Path,
          keys1: list, cells1: bytes, texts: list, spare: int = 0, owned: dict | None = None, room: int = 0) -> tuple[bytes, dict]:
    """El paquete de una escena. owned: de qué personaje es cada casilla de objeto que es de alguno; con él la consola se salta las del
    que no juega (nunca son más de cuatro), y el paquete lleva las que hacen falta para que con cualquiera de menos se llene.
    spare y room, en la parte de una escena: lo que ocupa el personaje que más, y los bytes que hay para la escena y dos personajes. Si
    la escena no deja sitio para dos de esos, al entrar uno pisa lo que haya al final de un tramo, que no es lo que menos sale
    (runtime/bc_screen.h, bcs_store_begin). En la del título los personajes entran siempre después: lleva solo lo que deja ese sitio. En
    las demás, la cabecera pide el que queda."""
    k0, k1, k2, k3 = scene["kinds"]
    blank = b"\0" * 128
    playing = key & 0xffff < DEMO_KEYS
    seen2 = len(k2)
    if playing:
        k2 = {**k2, **{code: 0 for code in beside(k2, 16, 0x10000)}}
    weight = lambda seen, keys: sum(seen[k] for k in keys)
    # fondo 2: caracteres compartidos; el 0 es el que va en blanco
    chars2: dict[bytes, int] = {blank: 0}
    keep2: dict[int, int] = {}
    for code in by_use(k2):
        data = tile2(gfx, code)
        if data not in chars2:
            if len(chars2) > lim["BCS_MAX2"]:
                continue
            chars2[data] = len(chars2)
        if len(keep2) < lim["BCS_TILES2"]:
            keep2[code] = chars2[data]
    cut2 = set(k2) - set(keep2)
    keep3, chars3, about3 = layer3(gfx, k3, beside(k3, 8, 0x4000) if playing else [], lim)
    cut3 = set(k3) - set(keep3)
    # objetos: las que no pintan nada no llevan datos
    # La letra de los diálogos, aunque no se haya visto. También en las dos partes de la presentación que llevan frases:
    # en español y en portugués son otras (runtime/bc_machine.h, m_intro), con letras que los censos no han visto ahí.
    font = set(texts) if key < DEMO_KEYS or key & lim["BCS_KEY_PART"] or key in INTRO_KEYS else set()
    if key & 0xffff == ENDING:
        k0 = {**{code: 0 for code in half_seen(k0)}, **k0}
    k0 = {**{code: 0 for code in font}, **k0}
    data0 = {code: sprite(gfx, code) for code in k0}
    empty = {code for code, d in data0.items() if d == blank}
    drawn = [code for code in by_use(k0) if code not in empty]
    ranked = drawn[:lim["BCS_PINNED"]]                                   # las más vistas, fijas; detrás, la letra de los
    ranked += [code for code in drawn if code in font and code not in ranked]    # diálogos, para que quepa siempre
    first = set(ranked)
    ranked += [code for code in drawn if code not in first]
    pinned = set(ranked[:lim["BCS_PINNED"]])
    by_rank = ranked[lim["BCS_PINNED"]:lim["BCS_PINNED"] + store_max]    # las siguientes, al almacén, las más vistas primero
    if room:
        room -= 138 * lim["BCS_RUNS"]                                    # lo que se puede quedar sin usar al pasar de un tramo a otro
        need = sum(len(squeeze(data0[code])) for code in by_rank)
        while key & 0xffff == 0 and need > room - 2 * spare:
            need -= len(squeeze(data0[by_rank.pop()]))
        spare = min(spare, max(0, room - need) // 2 & ~3)
    whose = {code: (owned or {}).get(code, -1) for code in by_rank}      # de quién son: en la tabla caben las de cuatro y las de la escena
    while owned and len(by_rank) - min(sum(1 for c in by_rank if whose[c] == who) for who in range(len(FIGHTERS))) > lim["BCS_STORE_MAX"]:
        by_rank.pop()
    whose = {code: whose[code] for code in by_rank}
    own = tuple(sum(1 for c in by_rank if whose[c] == who) for who in range(len(FIGHTERS)))
    stored = {code: n for n, code in enumerate(sorted(by_rank, key=lambda c: (whose[c], c)))}      # su número
    store, sizes = [], []
    for code in by_rank:
        small = squeeze(data0[code])
        assert unsqueeze(small) == data0[code]
        store.append(struct.pack(">H", stored[code]) + small)
        sizes.append(len(small))
    store_bytes = sum(sizes)
    keep0 = pinned | set(stored)
    cut0 = set(drawn) - keep0
    listed_empty = set(sorted(empty, key=lambda c: (-k0[c], c))[:lim["BCS_EMPTIES"]])
    order0 = sorted(keep0 | listed_empty)
    table0 = object_table(key, order0, lambda c: 0x80000000 if c in listed_empty else 0x40000000 | whose[c] + 1 << 17 if c in stored else 0)
    # tablas
    c2, c3 = len(chars2) - 1, len(chars3) // 128
    codes2, codes3 = sorted(keep2), sorted(keep3)
    tables = struct.pack(f">{len(keys1)}I", *keys1)
    tables += struct.pack(f">{len(codes2)}H", *codes2) + struct.pack(f">{len(codes2)}H", *(keep2[c] for c in codes2))
    tables += struct.pack(f">{len(codes3)}H", *codes3)
    tables += b"\0" * (-len(tables) % 4)
    tables += b"".join(struct.pack(">4H", *keep3[c]) for c in codes3)
    if len(tables) > lim["BCS_TABLE_ROOM"]:
        sys.exit(f"escena {key:04x}: las tablas de los fondos no caben ({len(tables)} bytes)")
    parts = [tables, struct.pack(f">{len(order0)}I", *table0), cells1,
             b"".join(sorted(chars2, key=chars2.get)[1:]), chars3,
             b"".join(data0[c] for c in order0 if c in pinned), b"".join(store)]
    want = [4 * len(keys1) + 4 * len(codes2) + ((2 * len(codes3) + 3) & ~3) + 8 * len(codes3), 4 * len(order0),
            32 * (lim["BCS_FONT1"] + len(keys1)),
            128 * c2, 128 * c3, 128 * len(pinned), len(parts[6])]
    if [len(x) for x in parts] != want:
        sys.exit(f"escena {key:04x}: las partes no miden lo que dice la cabecera")
    packed = squash(exe, work, key, parts)
    body = packed + b"\0" * TOKEN
    body += b"\0" * (-(HEAD + len(body)) % SECTOR)
    cuts = [0, len(cut2), len(cut3), len(cut0)]
    head = pack_head(lim, key, (len(keys1), len(codes2), c2, len(codes3), c3, len(order0), len(pinned), len(stored), len(listed_empty)),
                     cuts, len(parts[6]), len(packed), body, spare, own)
    pct = lambda cut, seen: round(100.0 * weight(seen, cut) / max(weight(seen, seen), 1), 3)
    # Con un almacén de tantos KiB: lo ocupan la tabla de dónde está cada casilla (4 bytes por cada una que lleva el
    # paquete) y las casillas, por orden, hasta la primera que no cabe (runtime/bc_screen.h, bcs_store_feed; lo
    # que se pierde al pasar de un tramo de memoria a otro no se cuenta aquí).
    pools = {}
    for kib in POOLS:
        left, kept = kib * 1024 - 4 * len(by_rank), 0
        for size in sizes:
            if size > left:
                break
            left -= size
            kept += 1
        out = set(drawn) - pinned - set(by_rank[:kept])
        pools[str(kib)] = dict(se_quedan=kept, fuera=len(out), fuera_pct_de_apariciones=pct(out, {c: k0[c] for c in drawn}))
    info = dict(
        escena=f"{key & 0xffff:04x}", clase="escena" if key & lim["BCS_KEY_PART"] else "entera",
        nivel=key >> 8 & 0xff, zona=key & 0xff, imagenes=scene["frames"], capturas=sorted(set(scene["captures"])),
        sectores=(HEAD + len(body)) // SECTOR, sectores_sin_comprimir=1 + sum((len(x) + SECTOR - 1) // SECTOR for x in parts),
        bytes_sin_comprimir=sum(len(x) for x in parts), bytes_comprimidos=len(packed),
        partes_bytes=dict(zip(PARTS, (len(x) for x in parts))),
        fondo_1=dict(vistas=len(k1), llevadas=len(cells1) // 32, de_la_letra=lim["BCS_FONT1"], fuera=0, bytes=len(cells1)),
        fondo_2=dict(vistas=seen2, llevadas=len(keep2), caracteres=c2, fuera=len(cut2), fuera_pct_de_apariciones=pct(cut2, k2),
                     bytes=c2 * 128),
        fondo_3=dict(vistas=len(k3), llevadas=len(keep3), **about3, fuera=len(cut3), fuera_pct_de_apariciones=pct(cut3, k3), bytes=c3 * 128),
        objetos=dict(vistas=len(scene["kinds"][0]), que_no_pintan_nada=len(empty), llevadas=len(keep0), fijas=len(pinned),
                     de_la_letra_de_los_dialogos=len(font), de_ellas_no_vistas=len(font - set(scene["kinds"][0])),
                     en_el_almacen=len(stored), almacen_bytes=store_bytes, almacen_casillas_bytes=sizes,
                     almacen_pesos=[k0[code] for code in by_rank], almacen_de=[whose[code] for code in by_rank], peso=weight(k0, drawn),
                     fuera_pesos={who: sum(k0[code] for code in cut0 if (owned or {}).get(code, -1) == who) for who in range(-1, len(FIGHTERS))},
                     de_cada_personaje=list(own),
                     que_no_pintan_nada_en_la_tabla=len(listed_empty), sitio_que_se_pide_para_cada_personaje=spare,
                     con_un_almacen_de_kib=pools, fuera=len(cut0),
                     fuera_pct_de_apariciones=pct(cut0, {c: k0[c] for c in drawn}),
                     en_el_almacen_pct_de_apariciones=pct(set(stored), {c: k0[c] for c in drawn}),
                     bytes=len(pinned) * 128 + store_bytes,
                     bytes_de_todas_las_vistas=len(drawn) * 128))
    return head + body, info


def store_fits(info: dict, room: list) -> bool:
    """Si las casillas del almacén de un paquete caben todas en esos tramos, puestas como runtime/bc_screen.h
    (bcs_store_begin y bcs_store_feed)."""
    run, used = 0, 4 * info["objetos"]["en_el_almacen"]
    if used > room[0]:
        return False
    for size in info["objetos"]["almacen_casillas_bytes"]:
        while run < len(room) and used + size > room[run]:
            run, used = run + 1, 0
        if run == len(room):
            return False
        used += size
    return True


def check_followers(infos: list, store: tuple) -> list:
    """Que los paquetes que esperan en memoria caben con lo que hay mientras tanto. Devuelve cómo queda cada caso."""
    keys = [int(i["escena"], 16) for i in infos]
    report = []
    for key, more in FOLLOWERS.items():
        if key not in keys:
            continue
        at = keys.index(key)
        chain = infos[at:at + 1 + more]
        if [int(i["escena"], 16) for i in chain] != list(range(key, key + 1 + more)):
            sys.exit(f"detrás del paquete {key:04x} no van los que tienen que leerse con él")
        waits = {len(store) - more + n: i["sectores"] * SECTOR for n, i in enumerate(chain[1:])}       # tramo -> bytes
        for n, info in enumerate(chain):            # el que se carga sigue ocupando su sitio mientras se descomprime
            busy = {run: size for run, size in waits.items() if run >= len(store) - more + n - 1}
            room = [size - busy.get(run, 0) for run, size in enumerate(store)]
            if min(room) < 0 or not store_fits(info, room):
                sys.exit(f"con {more} paquetes esperando no cabe el almacén de la escena {info['escena']} en {store}: {room}")
            report.append(dict(escena=info["escena"], almacen_libre=room, almacen_usado=info["objetos"]["almacen_bytes"]
                               + 4 * info["objetos"]["en_el_almacen"], esperan={str(k): v for k, v in busy.items()}))
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--captures")
    ap.add_argument("--japanese", action="store_true", help="los paquetes de los textos en japonés")
    ap.add_argument("--out", type=pathlib.Path, help="por omisión, work/saturn/gfx; con --japanese, work/saturn/gfx-japon")
    ap.add_argument("--name", default="PACKS.BIN")
    ap.add_argument("--store-max", type=int, help="casillas del almacén que lleva cada paquete entero como mucho, si no dice de quién son")
    ap.add_argument("--crowd-max", type=int, help="y si lo dice, contando las que la consola se salta")
    ap.add_argument("--whole-only", action="store_true", help="sin las partes: solo los paquetes enteros")
    ap.add_argument("--who", type=pathlib.Path, default=WHO, help="carpeta del censo por quién juega (tools/who_census.py)")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2), help="paquetes que se hacen a la vez")
    ap.add_argument("--lose-weight", type=int, default=LOSE_WEIGHT,
                    help="una imagen de una partida perdida a propósito pesa como tantas de una partida jugada")
    ap.add_argument("--demo-weight", type=int, default=DEMO_WEIGHT,
                    help="una imagen de la demostración pesa como tantas de una partida jugada")
    ap.add_argument("--scene-weight", type=int, default=SCENE_WEIGHT,
                    help="una imagen de una escena que se puede saltar pesa como tantas de una partida jugada")
    ap.add_argument("--japanese-weight", type=int, default=JAPANESE_WEIGHT,
                    help="con --japanese: una imagen de un censo en japonés pesa como tantas de la misma clase en otro idioma")
    a = ap.parse_args(argv)
    if min(a.lose_weight, a.demo_weight, a.scene_weight, a.japanese_weight) < 1:
        sys.exit("--lose-weight, --demo-weight, --scene-weight y --japanese-weight: 1 o más")
    a.out = a.out or ROOT / "work" / "saturn" / ("gfx-japon" if a.japanese else "gfx")
    lim = limits()
    exe = packer()
    store_max = min(a.store_max, lim["BCS_WHOLE_MAX"]) if a.store_max is not None else lim["BCS_WHOLE_MAX"]
    crowd_max = a.crowd_max or lim["BCS_CROWD_MAX"]
    if a.captures:
        paths = [ROOT / "work" / "vcheck" / c / "casillas.bin" for c in a.captures.split(",")]
    else:
        paths = sorted((ROOT / "work" / "vcheck").glob("*/casillas.bin"))
        if a.japanese:
            paths += sorted((ROOT / "work" / JAPANESE).glob("*/casillas.bin"))
            if not any(p.parent.name.startswith("demo-ja") for p in paths):
                sys.exit("faltan los censos en japonés: demo_census.py --configs ja, scene_census.py --languages ja y play_census.py --language ja")
    paths = [p for p in paths if p.exists() and p.parent.name != "prueba"]
    if not paths:
        sys.exit("no hay censos: tools/video_check.py")
    scenes = census(paths, a.lose_weight, a.demo_weight, a.scene_weight, a.japanese_weight)
    texts = letters()
    if a.japanese:                                  # fuera la letra europea que el japonés no usa ni se le ha visto
        texts, european = japanese_letters(), texts
        theirs = census([p for p in paths if p.parent.parent.name == JAPANESE])
        for key, s in scenes.items():
            seen = theirs[key]["kinds"][0] if key in theirs else {}
            for code in european:
                if code not in texts and code not in seen:
                    s["kinds"][0].pop(code, None)
    everywhere1: dict[int, int] = {}                # el fondo 1 de todas las escenas juntas
    for s in scenes.values():
        for k, n in s["kinds"][1].items():
            everywhere1[k] = everywhere1.get(k, 0) + n
    gfx = np.fromfile(ROOT / "work" / "dumps" / "batcir" / "gfx.bin", dtype=np.uint8)
    keys1, cells1 = layer1(gfx, everywhere1, lim)
    # Por partes: cada escena de jugar sin lo de los personajes, y lo de cada uno, de todas ellas juntas.
    who_paths = [] if a.whole_only else sorted(a.who.glob("azar-*.bin"))
    who_scenes, who_lost = (sorted(a.who.glob(f"{kind[0]}*.bin")) for kind in (SCENE, LOSE))
    if who_paths and not (who_scenes and who_lost):
        sys.exit("falta el censo por quién juega de las escenas y de las partidas perdidas: tools/who_census.py --rest")
    stages, people, owned = {}, {}, {}
    if who_paths:
        owner, shared = owners(who_paths, [(who_scenes, a.scene_weight, None), (who_lost, a.lose_weight, None),
                                           ([p for p in paths if re.fullmatch(OPENING, p.parent.name)], a.demo_weight, 0)])
        people = {who: {} for who in range(len(FIGHTERS))}
        for key, s in scenes.items():
            if key >= DEMO_KEYS:
                continue
            common = {}
            for code, n in s["kinds"][0].items():
                if owner[code] < 0 or code in texts:
                    common[code] = n
                    continue
                without = shared.get(key, {}).get(code, 0)              # aquí sale también sin él: va además con la escena
                if without:
                    common[code] = max(1, round(n * without))
                people[int(owner[code])][code] = people[int(owner[code])].get(code, 0) + max(1, round(n * (1 - without)))
            stages[key] = dict(s, kinds=[common] + s["kinds"][1:])
            owned[key] = {code: int(owner[code]) for code in s["kinds"][0] if code not in common}
    if len(scenes) + len(stages) + 2 * len(people) > 168:
        sys.exit("demasiados paquetes para un sector de directorio")
    packs, infos, at = [], [], 1
    directory = b""
    a.out.mkdir(parents=True, exist_ok=True)
    work = a.out / "tmp-paquetes"
    work.mkdir(exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:         # lo que tarda es el compresor, que va aparte
        built = list(pool.map(lambda key: build(gfx, key, scenes[key], lim, crowd_max if key in owned else store_max, exe, work, keys1, cells1,
                                                texts, 0, owned.get(key)), sorted(scenes)))
        part_max = lim["BCS_STORE_MAX"] - 2 * lim["BCS_FIGHTER_MAX"]                          # BCS_STAGE_FIRST
        fought = list(pool.map(lambda who: build_fighter(gfx, who, people[who], lim, exe, work, False), sorted(people)))
        shorts = list(pool.map(lambda who: build_fighter(gfx, who, people[who], lim, exe, work, True), sorted(people)))
        spare = max([info["casillas_bytes"] + 3 & ~3 for _, info in fought], default=0)        # lo que ocupa el que más
        both = sum(PLAY_STORE) - 4 * lim["BCS_STORE_MAX"]
        staged = list(pool.map(lambda key: build(gfx, lim["BCS_KEY_PART"] + key, stages[key], lim, part_max, exe, work, keys1, cells1, texts,
                                                 spare, None, both), sorted(stages)))
    work.rmdir()
    waiting = check_followers([info for _, info in built], SMALLEST_STORE)
    room = parts_room([info for _, info in staged], [info for _, info in fought], lim, PLAY_STORE) if staged else []
    crowds = [crowd_room(info, lim, PLAY_STORE) for key, (_, info) in zip(sorted(scenes), built) if key in owned]
    parts_infos = [info for _, info in staged + fought + shorts]
    for _, info in built + staged:
        for name in ("almacen_casillas_bytes", "almacen_pesos", "almacen_de", "fuera_pesos", "peso"):
            del info["objetos"][name]
    for key, (blob, info) in zip(sorted(scenes), built):
        info["sectores_de_los_que_se_leen_con_el"] = 0
        directory += struct.pack(">3I", key, at, FOLLOWERS.get(key, 0) << 24 | len(blob) // SECTOR)
        at += len(blob) // SECTOR
        packs.append(blob)
        infos.append(info)
    by_key = {int(i["escena"], 16): i for i in infos}
    for key, more in FOLLOWERS.items():
        if key in by_key:
            by_key[key]["sectores_de_los_que_se_leen_con_el"] = sum(by_key[key + n]["sectores"] for n in range(1, more + 1))
    keys = [lim["BCS_KEY_PART"] + key for key in sorted(stages)] + [lim["BCS_KEY_FIGHTER"] + who for who in sorted(people)]
    keys += [lim["BCS_KEY_SHORT"] + lim["BCS_KEY_FIGHTER"] + who for who in sorted(people)]
    for key, (blob, info) in zip(keys, staged + fought + shorts):
        directory += struct.pack(">3I", key, at, len(blob) // SECTOR)
        at += len(blob) // SECTOR
        packs.append(blob)
    head = b"BCGP0009" + struct.pack(">2I", len(packs), at) + directory
    (a.out / a.name).write_bytes(pad(head) + b"".join(packs))
    total = dict(archivo=a.name, bytes=at * SECTOR, escenas=len(infos), paquetes_en_total=len(packs), censos=[p.parent.name for p in paths], limites=lim,
                 bytes_sin_comprimir=sum(i["bytes_sin_comprimir"] for i in infos), bytes_comprimidos=sum(i["bytes_comprimidos"] for i in infos),
                 casillas_del_almacen_por_paquete_como_mucho=store_max, casillas_de_fondo_1_vistas=len(everywhere1),
                 casillas_de_fondo_1_en_cada_paquete=len(cells1) // 32,
                 peso_de_una_imagen_en_imagenes_jugadas=dict(perder=a.lose_weight, demostracion=a.demo_weight, escenas=a.scene_weight,
                                                             **(dict(en_japones_por=a.japanese_weight) if a.japanese else {})),
                 textos_en_japones=a.japanese, casillas_de_la_letra=len(texts),
                 censos_en_japones=sum(1 for p in paths if p.parent.parent.name == JAPANESE),
                 censos_de_partidas_perdidas=sum(1 for p in paths if p.parent.name.startswith(LOSE)),
                 censos_de_la_demostracion=sum(1 for p in paths if p.parent.name.startswith(DEMO)),
                 censos_de_escenas_sin_saltar=sum(1 for p in paths if p.parent.name.startswith(SCENE)),
                 censos_de_partidas_jugadas=sum(1 for p in paths if not p.parent.name.startswith(LOSE + DEMO + SCENE)),
                 escenas_con_algo_fuera=sum(1 for i in infos if any(i[k]["fuera"] for k in ("fondo_1", "fondo_2", "fondo_3", "objetos"))),
                 paquetes_que_esperan_en_memoria=dict(almacen_mas_pequeno=SMALLEST_STORE, casos=waiting),
                 casillas_del_almacen_con_su_personaje_como_mucho=crowd_max if owned else 0,
                 censos_por_personajes=dict(partidas=len(who_paths), escenas=len(who_scenes), perdidas=len(who_lost)),
                 por_partes=dict(almacen=PLAY_STORE, lo_que_no_cabe=room, enteras_con_cuatro=crowds),
                 partes=parts_infos,
                 paquetes=infos)
    (a.out / (pathlib.Path(a.name).stem.lower() + ".json")).write_text(json.dumps(total, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"{'escena':6} {'imág.':>7} {'f1':>5} {'f2':>5}/{'car':<4} {'f3':>5}/{'car':<5} {'obj':>6} {'KB obj':>7} {'sect.':>5} {'antes':>5} | fuera: f1 f2 f3 obj (% de apariciones)")
    for i in infos:
        print(f"{i['escena']:6} {i['imagenes']:7} {i['fondo_1']['llevadas']:5} {i['fondo_2']['llevadas']:5}/{i['fondo_2']['caracteres']:<4} "
              f"{i['fondo_3']['llevadas']:5}/{i['fondo_3']['caracteres']:<5} {i['objetos']['llevadas']:6} "
              f"{i['objetos']['bytes_de_todas_las_vistas'] // 1024:7} {i['sectores']:5} {i['sectores_sin_comprimir']:5} | "
              f"{i['fondo_1']['fuera']} {i['fondo_2']['fuera']} {i['fondo_3']['fuera']} "
              f"{i['objetos']['fuera']} ({i['objetos']['fuera_pct_de_apariciones']} %)"
              + "".join(f"; con cuatro, {c['fuera_pct']} % (sin {c['sin']}, {c['fuera_pct_como_mucho']} %)" for c in crowds if c["escena"] == i["escena"]))
    for i in parts_infos:
        if i["clase"] == "escena":
            r = next(x for x in room if x["escena"] == i["escena"])
            two, three = r["con_dos"], r["con_tres"]
            print(f"{i['escena']:6} parte: obj {i['objetos']['llevadas']:6}, sect. {i['sectores']:4}; fuera {i['objetos']['fuera']} "
                  f"({i['objetos']['fuera_pct_de_apariciones']} %); no caben, con {two['con']}, {two['fuera']} ({two['fuera_pct']} %); con tres, "
                  f"{three['fuera']} ({three['fuera_pct']} %)")
        else:
            print(f"{i['clase']} {i['personaje']}: {i['casillas']} casillas, {i['casillas_bytes']} bytes, sect. {i['sectores']}; fuera {i['fuera']} "
                  f"({i['fuera_pct_de_apariciones']} %)")
    print(json.dumps({k: v for k, v in total.items() if k not in ("paquetes", "partes", "por_partes", "limites", "censos")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
