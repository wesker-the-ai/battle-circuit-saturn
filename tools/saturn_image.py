#!/usr/bin/env python3
"""Imagen única del programa para Saturn (fase 4).

uso: saturn_image.py [--map f2-5] [--dumps work/dumps/batcir-cambios] [--out work/saturn/image] [--two-view-pages 0]

En la placa el programa tiene dos vistas: la de código (descifrada: lo que ejecuta el 68000 y lo que lee relativo a
PC) y la de datos (lo que lee como datos). En Saturn no caben las dos (3,5 MB cada una en un cartucho de 4 MB), así
que va una sola imagen. Sale del programa con los cambios de translator/changes.txt (tools/program_changes.py). Cada
byte lleva la vista por la que se lee:

  1. leído como dato en alguna ejecución                         -> vista de datos
  2. leído relativo a PC en alguna ejecución, o en una tabla que
     el juego lee así y que la fase 0 había tomado por datos     -> vista de código
  3. byte de una instrucción de una función del mapa             -> vista de código (para el intérprete)
  4. lo demás: como en merged.bin (clasificación por regiones de la fase 0)

LAS TABLAS ENTERAS. El juego lee muchas tablas con índice relativas a PC, (d8,PC,Xn), y una ejecución solo usa unas
entradas. Casi siempre da igual: la clasificación de la fase 0 ya las tiene por código. Donde las tenía por datos y
una ejecución ha leído alguna entrada relativa a PC, las demás son lo mismo: la tabla entera, de su base a lo
siguiente que se sabe que es otra cosa (una instrucción del mapa, el destino de un LEA o un byte leído como dato), va
con la vista de código. Son dos tablas de 32 entradas de 8 bytes, en 9a3e4 y 9a576; una partida al azar
(tools/play_census.py) leyó una entrada que ninguna grabación había usado y la imagen llevaba la otra vista.

1 y 2 salen de los censos del PC: el comprobador contra MAME anota por qué vista lee cada byte del ROM al pasar las
grabaciones (tools/board_check.py: work/host/MAPA/runs/GRABACION-placa/rom.bin) y la ejecución libre hace lo mismo
(tools/free_run.py: work/free/*/*/rom.bin). Un byte leído de las dos formas con vistas distintas no tiene arreglo
en una sola imagen: se avisa y no se escribe nada.

Donde 1 pisa una instrucción (el juego lee su propio código como dato), la imagen lleva el dato. El código
traducido no necesita esas instrucciones; el intérprete sí, cuando las ejecuta, y las toma de unos tramos aparte
(fix.bin, formato en runtime/bc_fix.h): bloques de 64 bytes de la vista de código alrededor de cada byte pisado.

PÁGINAS CON LAS DOS VISTAS (--two-view-pages). Las lecturas de código como dato vienen de punteros que no apuntan
a donde deberían, y no se pueden enumerar: solo se conocen las que salen en alguna ejecución. Hay una clase
entera que sí se puede cubrir: los punteros cortos de los objetos (MOVEA.W), que cuando no son negativos caen en
los primeros 32 KiB del ROM. Para esas páginas de 64 KiB la consola lleva las dos vistas completas: la tabla de
páginas (lecturas de datos) apunta a una copia con la vista de datos y la imagen lleva la de código. Cuesta
64 KiB por página; por defecto, la página 0.

Los vectores de arranque se leen de la vista de código y van aparte, en image.json y en la cabecera de BC.ROM.

LA IMAGEN EMPAQUETADA. En la memoria de la consola las lecturas van por una tabla de páginas de 64 KiB, así que
cada página puede estar donde convenga. El disco lleva la imagen con las páginas colocadas de modo que compartan
el relleno: cuando una acaba en un tramo de un solo valor y otra empieza con ese mismo valor, se solapan lo que
dé el más corto de los dos (dos páginas que son todo relleno acaban en la misma ventana). Lo que se ahorra queda
libre en el cartucho. Nada cambia de contenido: cada página se lee, byte a byte, igual que antes, y aquí se
comprueba antes de escribir. Las primeras páginas (IN_PLACE) no se mueven y van seguidas: el intérprete toma de
ahí las instrucciones y el código traducido sus lecturas relativas a PC, sin pasar por la tabla. Todo el código
está en las páginas 0x00 a 0x0d y una lectura relativa a PC con desplazamiento o índice de 16 bits no pasa de la
0x0e; con índice de 32 bits puede ir a cualquier parte: el intérprete lee por la tabla lo que caiga más allá
(runtime/bc_interp.h, BC_OP_END) y tools/build_saturn.py no deja traducir una función que lo haga.

Lo que escribe (todo deriva del ROM: se queda en work/):
  opcodes.bin   la imagen: lo que ve el código (OPB) y, salvo en las páginas con dos vistas, también los datos
  program.bin   lo que ve la tabla de páginas: igual que opcodes.bin salvo en las páginas con dos vistas
  fix.bin       los tramos de instrucciones para el intérprete
  BC.ROM        para el disco: cabecera, imagen empaquetada, páginas de datos y tramos
  vistas.npz    por qué vista se lee cada byte (datos y codigo, un bit por byte del programa): lo usa tools/region_file.py
  image.json    resumen

La prueba de que vale: el comprobador contra MAME con esta carpeta como --dumps tiene que pasar las mismas
grabaciones que con las dos vistas de la placa:
    tools/host_all.py --build NOMBRE --dumps work/saturn/image
Fuera de lo ya visto manda la regla 4; la ejecución libre del PC vigila cada lectura contra las dos vistas.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import pathlib
import re
import struct
import sys

import capstone
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
MAGIC = b"BCROM005"
PAGE = 0x10000
IN_PLACE = 15           # páginas que van seguidas y en su sitio desde el principio: 0x00 a 0x0e (saturn/bc_main.c)


def words_sum(data: bytes, s: int = 0) -> int:
    """Suma de palabras de 32 bits big-endian: girar un bit y sumar (la misma de saturn/bc_main.c)."""
    words = np.frombuffer(data + bytes(-len(data) % 4), ">u4")
    for w in words.tolist():
        s = (((s << 1) | (s >> 31)) + w) & 0xffffffff
    return s

LONGEST = 10            # bytes de la instrucción más larga del 68000
TABLE = 4096            # tope del largo de una tabla leída con índice de 16 bits
MARGIN = 16             # bytes de más al final de cada tramo (runtime/bc_fix.h, BC_FIX_MARGIN)


def runs(mask):
    idx = np.flatnonzero(mask)
    if not idx.size:
        return []
    cut = np.flatnonzero(np.diff(idx) > 1)
    starts = np.concatenate(([idx[0]], idx[cut + 1]))
    ends = np.concatenate((idx[cut], [idx[-1]])) + 1
    return list(zip(starts.tolist(), ends.tolist()))


def edge_runs(data) -> tuple:
    """El tramo de un solo valor con que empieza y con que acaba: (valor, largo) y (valor, largo)."""
    a = np.frombuffer(data, np.uint8)
    other = np.flatnonzero(a != a[0])
    head = (int(a[0]), int(other[0]) if other.size else len(a))
    other = np.flatnonzero(a != a[-1])
    tail = (int(a[-1]), len(a) - 1 - int(other[-1]) if other.size else len(a))
    return head, tail


def pack_pages(blob: bytes, in_place: int) -> tuple:
    """Coloca las páginas de 64 KiB compartiendo el relleno de sus extremos.

    Las in_place primeras forman una cadena que no se mueve; cada una de las demás empieza como cadena propia. Se
    unen de dos en dos, siempre las dos que más se solapan (el final de una con el principio de otra, los dos del
    mismo valor), hasta que ninguna se solapa. Devuelve los bytes, en sectores enteros, y dónde queda cada página."""
    count = len(blob) // PAGE
    chains = [dict(data=bytearray(blob[:in_place * PAGE]), pages=[(q, q * PAGE) for q in range(in_place)])]
    chains += [dict(data=bytearray(blob[q * PAGE:(q + 1) * PAGE]), pages=[(q, 0)]) for q in range(in_place, count)]
    while True:
        ends = [edge_runs(c["data"]) for c in chains]
        best = (0, 0, 0)
        for i in range(len(chains)):
            for j in range(1, len(chains)):         # delante de la cadena que no se mueve no va nada
                if i != j and ends[i][1][0] == ends[j][0][0]:
                    k = min(ends[i][1][1], ends[j][0][1]) & ~2047   # por sectores enteros: cada página, en múltiplo de 2048
                    if k > best[0]:
                        best = (k, i, j)
        k, i, j = best
        if not k:
            break
        base = len(chains[i]["data"]) - k
        chains[i]["data"] += chains[j]["data"][k:]
        chains[i]["pages"] += [(q, base + at) for q, at in chains[j]["pages"]]
        del chains[j]
    packed, place = bytearray(), [0] * count
    for c in [chains[0]] + sorted(chains[1:], key=lambda c: min(q for q, _ in c["pages"])):
        for q, at in c["pages"]:
            place[q] = len(packed) + at
        packed += c["data"]
    packed += bytes(-len(packed) % 2048)
    for q in range(count):
        if place[q] % 4 or bytes(packed[place[q]:place[q] + PAGE]) != blob[q * PAGE:(q + 1) * PAGE]:
            sys.exit(f"la página {q:x} no queda igual en la imagen empaquetada")
    return bytes(packed), place


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", default="f2-5")
    ap.add_argument("--dumps", type=pathlib.Path, default=ROOT / "work" / "dumps" / "batcir-cambios")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "saturn" / "image")
    ap.add_argument("--two-view-pages", default="0", help="páginas de 64 KiB (en hex, separadas por comas) con las dos vistas; - ninguna")
    a = ap.parse_args(argv)
    raw_op = (a.dumps / "opcodes.bin").read_bytes()
    merged = np.frombuffer((a.dumps / "merged.bin").read_bytes(), np.uint8).copy()
    program = np.frombuffer((a.dumps / "program.bin").read_bytes(), np.uint8)
    opcodes = np.frombuffer(raw_op, np.uint8)
    n = len(merged)
    census = sorted((ROOT / "work" / "host" / a.map / "runs").glob("*-placa/rom.bin"))
    census += sorted((ROOT / "work" / "free").glob("*/*/rom.bin"))
    two = sorted({int(x, 16) for x in a.two_view_pages.split(",")} if a.two_view_pages != "-" else [])
    if not census:
        sys.exit("falta el censo de vistas: tools/board_check.py --map " + a.map)
    def union(files) -> np.ndarray:
        got = np.zeros(0x400000, np.uint8)
        for f in files:
            got |= np.fromfile(f, np.uint8)
        return got

    with concurrent.futures.ThreadPoolExecutor(12) as ex:      # son miles de censos de 4 MB: a la vez
        seen = np.bitwise_or.reduce(list(ex.map(union, [census[i::12] for i in range(12)])))[:n]
    as_data, as_code, differ = (seen & 1) > 0, (seen & 2) > 0, program != opcodes
    read_as_data = as_data.copy()
    for page in two:                       # ahí los datos se leen de su propia copia: la imagen es toda de código
        as_data[page << 16:(page + 1) << 16] = False
    clash = as_data & as_code & differ
    if clash.any():
        print("bytes leídos por las dos vistas con contenido distinto:", [f"{x:x}-{y:x}" for x, y in runs(clash)[:20]])
        return 1
    # Bytes de instrucción de cada función del mapa: las marcas P(dirección) del C traducido, con el largo que da
    # el desensamblador sobre la vista de código.
    lifted = ROOT / "work" / "lift" / f"{a.map}-host" / "lifted_mem.c"
    md = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_M68K_000 | capstone.CS_MODE_BIG_ENDIAN)
    md.detail = True
    tables, pointed = set(), set()          # bases de tablas leídas relativas a PC con índice; destinos de LEA y PEA
    start = re.compile(r"^void f_([0-9a-f]+)\(void\)\{")
    mark = re.compile(r"P\(0x([0-9a-f]+)u\);")
    static_code = np.zeros(n, bool)
    sizes, name, unknown = {}, None, 0
    with open(lifted, encoding="utf-8") as f:
        for line in f:
            m = start.match(line)
            if m:
                name = int(m[1], 16)
            if name is None:
                continue
            for m in mark.finditer(line):
                at = int(m[1], 16)
                if at not in sizes:
                    ins = next(md.disasm(raw_op[at:at + 12], at, 1), None)
                    sizes[at] = ins.size if ins else 2
                    unknown += ins is None
                    for o in ins.operands if ins else ():
                        if o.type != capstone.m68k.M68K_OP_MEM:
                            continue
                        verb = ins.mnemonic.split(".")[0]
                        if o.address_mode == capstone.m68k.M68K_AM_PCI_DISP and verb in ("lea", "pea"):
                            pointed.add(at + 2 + int.from_bytes(raw_op[at + 2:at + 4], "big", signed=True))
                        elif (o.address_mode == capstone.m68k.M68K_AM_PCI_INDEX_8_BIT_DISP
                              and verb not in ("lea", "pea", "jmp", "jsr")):
                            words = 2 if verb == "movem" or ins.operands[0].type == capstone.m68k.M68K_OP_IMM else 1
                            ext = at + 2 * words
                            tables.add(ext + int.from_bytes(raw_op[ext + 1:ext + 2], "big", signed=True))
                static_code[at:at + sizes[at]] = True
    # Las tablas enteras: la fase 0 las tenía por datos y alguna ejecución ha leído una entrada relativa a PC.
    stops = static_code | as_data
    stops[[t for t in pointed if 0 <= t < n]] = True
    stop_at = np.append(np.flatnonzero(stops), n)
    whole = np.zeros(n, bool)
    for base in sorted(t for t in tables if 0 <= t < n and not stops[t]):
        end = min(int(stop_at[np.searchsorted(stop_at, base)]), base + TABLE)
        if (as_code[base:end] & (merged[base:end] != opcodes[base:end])).any():
            whole[base:end] = True
    unread = whole & ~as_code
    as_code = as_code | whole
    image = merged.copy()
    rule3 = static_code & ~as_data & (image != opcodes)
    image[static_code & ~as_data] = opcodes[static_code & ~as_data]
    rule2 = as_code & (image != opcodes)
    image[as_code] = opcodes[as_code]
    rule1 = as_data & (image != program)
    image[as_data] = program[as_data]
    # Instrucciones pisadas por la regla 1 con contenido distinto del código: van aparte, para el intérprete. Una
    # instrucción que toque el byte x empieza entre x-LONGEST y x: se marcan los bloques de 64 bytes de ese tramo.
    stepped = static_code & as_data & differ
    blocks = set()
    for x in np.flatnonzero(stepped).tolist():
        blocks.update(range(max(0, x - LONGEST) >> 6, (x >> 6) + 1))
    fix, spans, run = b"", [], []
    for b in sorted(blocks) + [None]:
        if run and (b is None or b != run[-1] + 1):
            base, size = run[0] << 6, (len(run) << 6) + MARGIN
            fix += struct.pack(">II", base, size) + raw_op[base:base + size]
            spans.append(f"{base:x}+{size:x}")
            run = []
        if b is not None:
            run.append(b)
    fix += b"\xff\xff\xff\xff"
    vectors = struct.unpack(">II", raw_op[:8])
    a.out.mkdir(parents=True, exist_ok=True)
    blob = image.tobytes()
    data_view = bytearray(blob)
    pages = b""
    for page in two:
        data_view[page << 16:(page + 1) << 16] = program[page << 16:(page + 1) << 16].tobytes()
        pages += program[page << 16:(page + 1) << 16].tobytes()
    (a.out / "opcodes.bin").write_bytes(blob)
    (a.out / "program.bin").write_bytes(data_view)
    (a.out / "fix.bin").write_bytes(fix)
    np.savez_compressed(a.out / "vistas.npz", datos=np.packbits(read_as_data), codigo=np.packbits(as_code))
    # Para el disco, todo big-endian y por sectores de 2048 bytes: un sector de cabecera (marca; pila y entrada del
    # arranque; bytes de la imagen sin empaquetar; bytes de los tramos; cuántas páginas con dos vistas y sus números,
    # hasta 8, un byte cada uno; sumas de la imagen empaquetada, de las páginas y de los tramos; bytes de la imagen
    # empaquetada; cuántas páginas van seguidas y en su sitio; dónde empieza cada página en la imagen empaquetada,
    # un u32 por página), la imagen empaquetada, las páginas de datos (64 KiB cada una, en ese orden) y los
    # tramos. Lo lee saturn/bc_main.c.
    if len(two) > 8 or any(page >= IN_PLACE for page in two):
        sys.exit(f"como mucho 8 páginas con dos vistas, y entre las {IN_PLACE} primeras")
    if len(blob) % PAGE or len(fix) % 4 or len(blob) // PAGE < IN_PLACE:
        sys.exit("la imagen no ocupa páginas enteras o los tramos no son palabras enteras")
    if static_code[IN_PLACE * PAGE - PAGE:].any() or as_code[IN_PLACE * PAGE - PAGE:].any():
        sys.exit(f"hay código o lecturas relativas a PC más allá de la página {IN_PLACE - 2:x}: IN_PLACE se queda corto")
    packed, place = pack_pages(blob, IN_PLACE)
    head = (MAGIC + struct.pack(">IIIII", vectors[0], vectors[1], len(blob), len(fix), len(two)) + bytes(two).ljust(8, b"\0")
            + struct.pack(">IIIII", words_sum(packed), words_sum(pages), words_sum(fix), len(packed), IN_PLACE)
            + struct.pack(f">{len(place)}I", *place))
    if len(head) > 2048:
        sys.exit("la tabla de páginas no cabe en el sector de cabecera")
    (a.out / "BC.ROM").write_bytes(head.ljust(2048, b"\0") + packed + pages + fix + bytes(-len(fix) % 2048))
    info = dict(mapa=a.map, bytes=n, sha256=hashlib.sha256(blob).hexdigest(), vectores=f"{vectors[0]:x}:{vectors[1]:x}",
                censos=[f"{f.parent.parent.name}/{f.parent.name}" for f in census],
                paginas_con_dos_vistas=[f"{x:x}" for x in two],
                empaquetada=dict(bytes=len(packed), ahorro_bytes=n - len(packed), sha256=hashlib.sha256(packed).hexdigest(),
                                 paginas_en_su_sitio=IN_PLACE,
                                 paginas_movidas={f"{q:x}": f"{at:x}" for q, at in enumerate(place) if at != q * PAGE}),
                bytes_leidos_como_dato=int(as_data.sum()), bytes_leidos_relativos_a_pc=int((as_code & ~unread).sum()),
                tablas_enteras=dict(bytes_sin_leer=int(unread.sum()), tramos=[f"{x:x}-{y:x}" for x, y in runs(whole)]),
                bytes_de_instruccion_en_el_mapa=int(static_code.sum()), instrucciones_sin_desensamblar=unknown,
                cambios_sobre_merged=dict(
                    regla_1_dato_donde_habia_codigo=dict(bytes=int(rule1.sum()), tramos=[f"{x:x}-{y:x}" for x, y in runs(rule1)]),
                    regla_2_relativo_a_pc_donde_habia_dato=dict(bytes=int(rule2.sum()), tramos=[f"{x:x}-{y:x}" for x, y in runs(rule2)]),
                    regla_3_instruccion_donde_habia_dato=dict(bytes=int(rule3.sum()), tramos=len(runs(rule3)))),
                bytes_distintos_de_la_vista_de_datos=int((image != program).sum()),
                bytes_distintos_de_la_vista_de_codigo=int((image != opcodes).sum()),
                instrucciones_que_van_aparte=dict(bytes_pisados=int(stepped.sum()), tramos=spans, bytes_del_archivo=len(fix)))
    (a.out / "image.json").write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
    c = info["cambios_sobre_merged"]
    print(f"imagen: {n} bytes; sobre merged.bin: {c['regla_1_dato_donde_habia_codigo']['bytes']} bytes pasan a dato, "
          f"{c['regla_2_relativo_a_pc_donde_habia_dato']['bytes']} a código por lecturas relativas a PC, "
          f"{c['regla_3_instruccion_donde_habia_dato']['bytes']} a código por ser instrucciones del mapa "
          f"({c['regla_3_instruccion_donde_habia_dato']['tramos']} tramos); tablas que van enteras: "
          f"{' '.join(info['tablas_enteras']['tramos']) or 'ninguna'} ({info['tablas_enteras']['bytes_sin_leer']} bytes sin leer aún)")
    print(f"instrucciones que van aparte para el intérprete: {int(stepped.sum())} bytes pisados, {len(spans)} tramos, "
          f"{len(fix)} bytes; instrucciones que el desensamblador no reconoce: {unknown}")
    print(f"empaquetada: {len(packed)} bytes ({n - len(packed)} menos); páginas que cambian de sitio: "
          f"{sum(1 for q, at in enumerate(place) if at != q * PAGE)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
