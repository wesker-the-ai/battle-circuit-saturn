#!/usr/bin/env python3
"""Las voces japonesas, y los sonidos del tercer y el cuarto jugador (fase 4): las órdenes que los censos no piden.

uso: sound_voices.py [--build f2-5-n900x] [--jobs 10] [--again]

El programa lleva dos juegos de voces: cinco tablas de órdenes, cada una con su mitad japonesa y su mitad de exportación, y
unas cuantas órdenes sueltas (translator/changes.txt, «voces»). Los censos de sonido están hechos con las de exportación.
Aquí se repiten unas partidas del censo (las quince de una semilla y las que llegan al final del juego) con las japonesas
(--voices 0 de tools/host/bc_free.c): la partida es la misma y las órdenes van una a una, así que se ve qué número sustituye
a cuál y cuántas veces. Tiene que cuadrar con las tablas del programa.

Las voces de los personajes van por jugador: el número del primero, más 0x100 por cada puesto. Con cuatro jugadores
salen también las del tercero y el cuarto, y las que ninguna partida haya pedido se sacan de las de los otros dos.

Hay más sonidos que dependen de quién juega: el módulo de sonido del programa los lee de unas tablas con un índice (el jugador,
el jugador y su personaje, o la clase de enemigo). Un censo solo ve las entradas que le tocan: el del tercer jugador
eligiendo a Cyber Blue no salía, porque en ninguna partida del censo era él. De las tablas que se usan se cogen todas.
Y hay sonidos con dos números, que el programa da por turno para que no se corten entre sí: si un censo solo ha visto uno,
va también el otro.

Deja en work/census/sonido-voces:
  voces.json   cambia: {orden de exportación: {orden japonesa: veces}}, contando también las que en alguna parte del juego no
               cambian; solo_japonesas y solo_de_exportacion: las que no se piden con el otro ajuste
  faltan.bin   como un censo: una vez cada orden que ningún censo pide, copiada de la que le corresponde con otro número. De
               ahí la coge tools/sound_catalog.py --add
Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import numpy as np  # noqa: E402
import sound_catalog  # noqa: E402
import sound_play  # noqa: E402  (counted_games, read, STILL)
from sound_lose import replay as run_game  # noqa: E402

OUT = ROOT / "work" / "census" / "sonido-voces"
GAMES = [f"azar-{who}-s1" for who in "b,y,g,o,s,by,bg,bo,bs,yg,yo,ys,go,gs,os".split(",")]
# Las tablas del programa (vista de código): dónde empiezan y cuántas órdenes tiene cada mitad, la japonesa delante. Las
# sueltas: la instrucción que carga cada una (move.w #orden, d0), la japonesa y la de exportación.
TABLES = ((0x1225a, 20), (0x12398, 20), (0x12406, 5), (0x12610, 20), (0x12678, 5))
SINGLES = ((0x12c16, 0x12c22), (0x1344e, 0x1345a), (0x13462, 0x1346e))
ROUTINES = ((0x131fe, 0x131ea), (0x1307e, 0x1308e))         # las dos escenas que llaman a una rutina u otra
VOICES = 0xa0                                               # desde aquí, el número (sin el jugador) es de un personaje
# Las tablas que el módulo de sonido lee con un índice (move.w tabla(pc,d0.w), d0): dónde empiezan y cuántas órdenes tienen,
# menos las dos de la música. Las de 4 van por jugador; las de 20 y 40, por personaje y jugador; las de 72, por enemigo.
INDEXED = ((0x11bee, 4), (0x121c8, 20), (0x1225a, 40), (0x122c4, 20), (0x12306, 20), (0x12348, 20), (0x12398, 40), (0x12406, 10),
           (0x12434, 20), (0x12476, 20), (0x124b8, 20), (0x124fa, 20), (0x1253c, 20), (0x1257e, 20), (0x12610, 40), (0x12678, 10),
           (0x12768, 4), (0x12780, 4), (0x127c0, 4), (0x127d8, 4), (0x127f0, 4), (0x12826, 20), (0x1285e, 4), (0x1289e, 4),
           (0x128ca, 4), (0x128e2, 4), (0x128fa, 4), (0x12912, 4), (0x1292a, 4), (0x1296a, 4), (0x12a4e, 4), (0x12b96, 4),
           (0x1324a, 72), (0x132ea, 72), (0x133b6, 4), (0x136de, 10))


def program_pairs() -> list[tuple[int, int]]:
    """(japonesa, de exportación) de cada sitio del programa que elige."""
    code = (ROOT / "work" / "dumps" / "batcir" / "opcodes.bin").read_bytes()
    word = lambda at: struct.unpack_from(">H", code, at)[0]
    out = [(word(at + 2 * k), word(at + 2 * (n + k))) for at, n in TABLES for k in range(n)]
    for mine, theirs in SINGLES:
        if (word(mine), word(theirs)) != (0x303c, 0x303c):
            sys.exit(f"en {mine:05x} o {theirs:05x} no hay un move.w #orden, d0")
        out.append((word(mine + 2), word(theirs + 2)))

    def loads(at: int) -> list[int]:                        # las órdenes que carga una rutina, hasta su salto final
        end = next(a for a in range(at, at + 0x20, 2) if word(a) == 0x6000)
        return [word(a + 2) for a in range(at, end, 2) if word(a) == 0x303c]
    for mine, theirs in ROUTINES:
        out += list(zip(loads(mine), loads(theirs), strict=True))
    return out


SOUND_MODULE = (0x11956, 0x13800)                           # donde están las rutinas que piden sonidos


def indexed_orders(packets: dict) -> dict[int, int]:
    """{orden de una tabla que ningún censo pide: la pedida que tiene más cerca en ella}. Una tabla de la que no se pide nada
    no se usa."""
    code = (ROOT / "work" / "dumps" / "batcir" / "opcodes.bin").read_bytes()
    out: dict[int, int] = {}
    for at, n in INDEXED:
        table = struct.unpack_from(f">{n}H", code, at)
        if max(table) >= 0x600:
            sys.exit(f"la tabla de {at:05x} no es de {n} órdenes")
        known = [k for k, x in enumerate(table) if x in packets]
        for k, x in enumerate(table):
            if x not in packets and known:
                out.setdefault(x, table[min(known, key=lambda j: abs(j - k))])
    return out


def paired_orders(packets: dict) -> dict[int, int]:
    """{número que ningún censo pide: el que se da por turno con él}. En el programa: move.w #uno,d0; not.b interruptor; beq
    a pedirlo; move.w #otro,d0."""
    code = (ROOT / "work" / "dumps" / "batcir" / "opcodes.bin").read_bytes()
    word = lambda at: struct.unpack_from(">H", code, at)[0]
    out: dict[int, int] = {}
    for at in range(*SOUND_MODULE, 2):
        if word(at) == word(at + 12) == 0x303C and word(at + 4) == 0x462D and word(at + 8) == 0x6700:
            one, other = word(at + 2), word(at + 14)
            for x, y in ((one, other), (other, one)):
                if x not in packets and y in packets:
                    out[x] = y
    return out


def replay(a, game: dict) -> tuple[str, collections.Counter]:
    """Las parejas (la del censo, la que sale con las voces japonesas) de una partida."""
    path = OUT / f"{game['partida']}.bin"
    if not path.exists() or a.again:
        run = run_game(a.build, f"voces-{game['partida']}", game["guion"], game["hasta"], game["eeprom"], path, ["--voices", "0"])
        if run.get("veredicto") != "termina":
            path.unlink(missing_ok=True)
            sys.exit(f"{game['partida']}: {run.get('veredicto')} {run.get('fallo', '')}")
    _, irq0, _, code0 = sound_play.read(sound_play.COUNTED / path.name)
    _, irq1, _, code1 = sound_play.read(path)
    late = irq1 >= game["desde"]
    irq1, code1 = irq1[late], code1[late]
    if len(code0) != len(code1) or (irq0 != irq1).any():
        sys.exit(f"{game['partida']}: con las otras voces no es la misma partida")
    return game["partida"], collections.Counter(zip(code0.tolist(), code1.tolist()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build", default="f2-5-n900x")
    ap.add_argument("--jobs", type=int, default=10)
    ap.add_argument("--again", action="store_true")
    a = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    games = {g["partida"]: g for g in sound_play.counted_games()}
    names = list(dict.fromkeys(GAMES + sound_play.STILL.split(",")))
    seen: collections.Counter = collections.Counter()
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for _, found in pool.map(lambda n: replay(a, games[n]), names):
            seen += found
    pairs = program_pairs()
    allowed = {(theirs, mine) for mine, theirs in pairs}
    strange = sorted((x, y) for x, y in seen if x != y and (x, y) not in allowed)
    if strange:
        sys.exit("cambian y no están en las tablas del programa: " + " ".join(f"{x:04x}>{y:04x}" for x, y in strange))
    changes: dict[int, dict] = {}
    for theirs in sorted({t for m, t in pairs if m != t}):
        got = {y: n for (x, y), n in sorted(seen.items()) if x == theirs}
        # las que no han salido en estas partidas, como dicen las tablas, a partes iguales
        changes[theirs] = got or {m: 1 for m, t in sorted(set(pairs)) if t == theirs}
    exported = {t for _, t in pairs} | {t for t, by in changes.items() if t in by}
    japanese = {m for m, _ in pairs}
    only_japanese = sorted(japanese - exported)
    only_exported = sorted(t for t, by in changes.items() if t not in by and t not in japanese)
    # lo que ningún censo pide: las japonesas, las voces de personaje de los puestos en los que no han salido y lo que
    # falta de las tablas por jugador y de las parejas que van por turno
    packets, _, _ = sound_catalog.orders(ROOT / "work" / "census" / "sonido", voices=False)
    voices = {code & 0xff for code in packets if code < 0x400 and code & 0xff >= VOICES}
    partner = {m: t for m, t in pairs if m in only_japanese}
    for code in sorted(p << 8 | v for p in range(4) for v in voices):
        partner.setdefault(code, next(p << 8 | v for v in (code & 0xff,) for p in range(4) if p << 8 | v in packets))
    for code, source in {**indexed_orders(packets), **paired_orders(packets)}.items():
        partner.setdefault(code, source)
    records = []
    for code in sorted(set(partner) - set(packets)):
        source = partner[code]
        while source not in packets:                        # una de exportación del tercero o el cuarto que tampoco ha salido
            source -= 0x100
        data = bytearray(packets[source])
        data[0], data[1] = code >> 8, code & 0xff
        wide = bytearray(b"\xff" * 32)
        wide[1::2] = data + b"\x00"
        records.append(bytes(8) + bytes(wide))
    (OUT / "faltan.bin").write_bytes(b"".join(records))
    codes = lambda xs: [f"{x:04x}" for x in xs]
    out = dict(partidas=names, ordenes=sum(seen.values()), cambian=sum(n for (x, y), n in seen.items() if x != y),
               cambia={f"{t:04x}": {f"{m:04x}": n for m, n in by.items()} for t, by in changes.items()},
               solo_japonesas=codes(only_japanese), solo_de_exportacion=codes(only_exported),
               que_ningun_censo_pide=len(records))
    (OUT / "voces.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k not in ("partidas", "cambia")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
