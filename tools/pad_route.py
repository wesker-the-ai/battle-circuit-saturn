#!/usr/bin/env python3
"""Un guion de entradas de la placa convertido en pulsaciones de mando de Saturn para el emulador (fase 4).

El guion (work/free/guiones/NOMBRE.bin, el que usa tools/free_run.py) dice qué palabras de entrada ve el juego
desde cada interrupción. Aquí se deshace el reparto de botones de saturn/bc_main.c (BC_PADS) y sale el archivo de
mando del lanzador de Ymir (deps/ymir-consola: líneas "desde hasta PUERTO+botones", en imágenes de juego):

    derecha R, izquierda L, abajo D, arriba U, golpe A, salto B, empezar S, moneda Z

La imagen de juego de cada pulsación es su interrupción más --offset (lo que tarda el arranque del juego hasta su
primera interrupción). No hace falta que cuadre: la consola apunta lo que el juego ha visto de verdad en cada
interrupción y el PC repite la partida con ese apunte (tools/saturn_run.py).

Solo dos mandos: el lanzador conecta uno en cada puerto. Si el guion mueve los jugadores 3 y 4, se avisa y se
quedan fuera.

uso: pad_route.py --script GUION.bin --out MANDO.txt [--stop N] [--offset 62]
"""
import argparse
import json
import pathlib
import struct
import sys

LETTERS = ((0x01, "R"), (0x02, "L"), (0x04, "D"), (0x08, "U"), (0x10, "A"), (0x20, "B"))


def pad_state(in0: int, in2: int, player: int) -> str:
    """Los botones de mando que dan esas palabras de entrada al jugador (0 o 1)."""
    bits = (~in0 >> (8 * player)) & 0xFF
    keys = "".join(letter for mask, letter in LETTERS if bits & mask)
    if not in2 >> (8 + player) & 1:
        keys += "S"
    if not in2 >> (12 + player) & 1:
        keys += "Z"
    return keys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", required=True, type=pathlib.Path)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--stop", type=int, default=1 << 30)
    ap.add_argument("--offset", type=int, default=62)
    a = ap.parse_args(argv)
    raw = a.script.read_bytes()
    records = []
    for i in range(0, len(raw) - 11, 12):
        irq, in0, in1, in2 = struct.unpack(">IHHH", raw[i:i + 10])
        if irq >= 0xFFFFFFFE or irq >= a.stop:
            break
        records.append((irq, in0, in1, in2))
    if not records:
        sys.exit("el guion no tiene entradas antes de --stop")
    end = min(a.stop, records[-1][0] + 600)
    lines, left_out, third_button = [], 0, 0
    for player in range(2):
        runs = []                                   # [desde, hasta, botones], fundiendo los tramos iguales
        for k, (irq, in0, in1, in2) in enumerate(records):
            until = (records[k + 1][0] if k + 1 < len(records) else end) - 1
            keys = pad_state(in0, in2, player)
            if runs and runs[-1][2] == keys and runs[-1][1] == irq - 1:
                runs[-1][1] = until
            else:
                runs.append([irq, until, keys])
        lines += [f"{first + a.offset} {last + a.offset} {player + 1}{keys}" for first, last, keys in runs if keys and last >= first]
    for irq, in0, in1, in2 in records:
        left_out += (in1 != 0xFFFF) or (in2 & 0xCC00) != 0xCC00
        third_button += (in0 & 0x4040) != 0x4040
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")
    print(json.dumps(dict(guion=str(a.script), registros=len(records), ultima_interrupcion=records[-1][0], lineas=len(lines),
                          registros_con_jugadores_3_y_4_que_quedan_fuera=left_out,
                          registros_con_un_tercer_boton_que_queda_fuera=third_button, salida=str(a.out)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
