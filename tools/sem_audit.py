#!/usr/bin/env python3
"""Batería de semántica del traductor 68000 -> C (fase 2 del kit), con el 68000 de MAME como referencia.

uso: sem_audit.py --map work/static/MAPA [--variant plain|abi] [--out work/audit/NOMBRE] [--sites 4] [--cases 12]
                  [--blocks 1500] [--bad DEFECTO|all] [--list-bad] [--seed N]

Cada forma distinta de instrucción del mapa (mnemónico, tamaño y clase de cada operando) se prueba en hasta --sites
sitios reales del juego: la instrucción se traduce sola, con todas las banderas vivas, y se ejecuta con registros,
banderas y RAM al azar. La misma instrucción se ejecuta en MAME (tools/mame/sem_ref.lua) en su dirección real y se
comparan d0-d7, a0-a7, X N Z V C, la dirección a la que llega y los bytes de memoria que cambian. Además se prueban
--blocks tramos rectos de 2 a 6 instrucciones con la vida de banderas que calcula el traductor (lo que no se ve
probando instrucciones sueltas). Los saltos se prueban por la dirección a la que llegan.

Son formas aparte las que usan el mismo registro en sus dos operandos (solapes de predecremento y postincremento,
add.w d0,d0) y los bytes por la pila. Los casos mezclan valores al azar con valores límite (cero, bordes del signo,
los dos operandos iguales), también en los operandos de memoria. Las instrucciones que nombran memoria que en MAME
es memoria normal aunque no sea RAM de trabajo (RAM de vídeo 0x900000, memoria añadida 0x660000, salida de objetos
0x400000) se prueban igual, con su contenido puesto por el caso. No se prueban las del núcleo (SR, USP, rte, trap)
ni las que nombran registros de entrada y salida de verdad: eso es de la comprobación en el PC de la fase 3.
La referencia detiene al procesador con una palabra parcheada en cada salida; el banco de pruebas pone la misma
palabra en su copia del código, así que una lectura relativa al PC que caiga ahí lee lo mismo en los dos lados.

--bad pone un defecto con nombre en el generador (en memoria, sin tocar translator/): la batería tiene que
detectarlo. Con "all" prueba todos y sale con 0 solo si los detecta todos.
Sale con 0 si no hay ninguna forma que falle (sin --bad). Todo lo que escribe deriva del ROM: va a work/.
"""
from __future__ import annotations

import argparse
import collections
import glob
import hashlib
import importlib.util
import json
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
ALLF = set("zncvx")
VALS = [0, 1, 2, 7, 8, 16, 31, 32, 33, 0xff, 0x80, 0x7f, 0xffff, 0x8000, 0x7fff, 0xffffffff, 0x80000000, 0x7fffffff, 0x10000]
CONTROL = {"bra", "bsr", "jsr", "jmp", "rts"}
KERNEL = {"rte", "rtr", "trap", "stop", "reset", "illegal", "trapv"}
BYTE_OPS = {"btst", "bset", "bclr", "bchg", "abcd", "sbcd", "nbcd", "tas", "movep"}
NO_BLOCK = {"divu", "divs", "abcd", "sbcd", "nbcd"}
RAM_LO, RAM_HI = 0xff1000, 0xffe000
SPIN = 0x37ff00
# Memoria auxiliar: direcciones fuera de la RAM de trabajo que en MAME son memoria normal (salida de objetos, memoria
# añadida, RAM de vídeo). Las instrucciones que las nombran se prueban sueltas, con su contenido puesto por el caso.
AUX = ((0x400000, 0x40000c), (0x660000, 0x664000), (0x900000, 0x930000))


def load_lifter(map_dir: pathlib.Path, variant: str, dumps: pathlib.Path):
    os.environ.update(BC_OPCODES=str(dumps / "opcodes.bin"), BC_PROGRAM=str(dumps / "program.bin"),
                      BC_CODEMASK=str(dumps / "codemask.bin"), LEARN_OUT=str(map_dir),
                      BC_CALL_ABI="1" if variant == "abi" else "0", BC_SPLIT="0")
    keep = sys.argv
    sys.argv = ["lift68k", "sin_uso", "mem", "0"]
    spec = importlib.util.spec_from_file_location("lift68k", ROOT / "translator" / "lift68k.py")
    lf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lf)
    sys.argv = keep
    return lf


# ---------------------------------------------------------------- defectos con nombre (generador congelado malo)
def _wrap(lf, name, edit):
    orig = getattr(lf, name)
    setattr(lf, name, lambda *a, **k: edit(orig(*a, **k), *a))


def bad_nz32(lf):
    """N se calcula siempre sobre 32 bits (falla en operaciones de byte y de palabra)."""
    lf.nz = lambda size, v: f"fz=(({lf.CT[size]})({v}))==0;fn=((s32)({v}))<0;"


def bad_sin_x(lf):
    """Las sumas y restas no actualizan X."""
    _wrap(lf, "emit_arith", lambda s, *a: s.replace("fx=fc;", ""))


def bad_byte_pisa(lf):
    """Escribir un byte o una palabra en un registro de datos borra la parte alta."""
    orig = lf.reg_write

    def rw(fn, r, size, v):
        if size == 4 or r[0] == "a":
            return orig(fn, r, size, v)
        fn.reg(r)
        return f"{r}=(({lf.CT[size]})({v}));"
    lf.reg_write = rw


def bad_sin_extension(lf):
    """Una palabra que va a un registro de direcciones no extiende el signo."""
    def edit(s, fn, a, i, m, *rest):
        return s.replace("(s32)(s16)", "(u16)") if m in ("movea", "adda", "suba", "cmpa", "move") and re.search(r",\s*a[0-7]$", i.op_str) else s
    _wrap(lf, "emit", edit)


def bad_indice_sin_signo(lf):
    """El índice de palabra de un operando indexado no extiende el signo."""
    def edit(s, fn, a, i, m, *rest):
        return s.replace("(s32)(s16)", "(u32)(u16)") if re.search(r",\s*[da][0-7]\.w\)", i.op_str) else s
    _wrap(lf, "emit", edit)


def bad_acarreo_resta(lf):
    """El acarreo de la resta se da también cuando los operandos son iguales."""
    _wrap(lf, "emit_arith", lambda s, *a: s.replace("fc=o<s;", "fc=o<=s;"))


def bad_desborde_suma(lf):
    """La suma nunca marca desbordamiento."""
    _wrap(lf, "emit_arith", lambda s, *a: re.sub(r"fv=\(\(s(8|16|32)\)\(\(o\^v\)&\(s\^v\)\)\)<0;", "fv=0;", s))


def bad_movem_palabra(lf):
    """movem.w a registros no extiende el signo."""
    _wrap(lf, "emit_movem", lambda s, *a: s.replace("(u32)(s32)(s16)", "(u32)(u16)"))


def bad_desplazamiento_grande(lf):
    """Un desplazamiento aritmético a la derecha de 32 bits o más no se satura (da la vuelta a la cuenta).
    Es el único desplazamiento con la cuenta en un registro que usa este juego (asr.l dn,dm)."""
    old = "#define ASR32(o,n) ((u32)((s32)(o)>>((n)>31?31:(n))))"
    assert old in lf.HEADER, old
    lf.HEADER = lf.HEADER.replace(old, "#define ASR32(o,n) ((u32)((s32)(o)>>((n)&31)))")


def bad_predecremento_byte(lf):
    """El predecremento de un byte resta dos."""
    def edit(s, fn, a, i, m, *rest):
        return re.sub(r"(a[0-6])-=1;", r"\1-=2;", s) if "-(a" in i.op_str else s
    _wrap(lf, "emit", edit)


def bad_cond_hi(lf):
    """La condición HI no mira Z."""
    lf.COND["hi"] = "(!fc)"


def bad_dbcc_fin(lf):
    """dbcc termina al llegar a cero en vez de a -1."""
    def edit(s, fn, a, i, m, *rest):
        return s.replace("!=0xffff)", "!=0)") if m.startswith("db") else s
    _wrap(lf, "emit", edit)


def bad_bcd_sin_nv(lf):
    """abcd y sbcd no actualizan N ni V (lo que hacía el traductor antes de la fase 3)."""
    def edit(s, fn, a, i, m, *rest):
        return s.replace("fn=(v>>7)&1;fv=(v>>8)&1;", "") if m in ("abcd", "sbcd") else s
    _wrap(lf, "emit", edit)


def bad_divu_desborda(lf):
    """Un divu que desborda no toca N ni Z (lo que hacía el traductor antes de la fase 3)."""
    def edit(s, fn, a, i, m, *rest):
        return s.replace("else{fz=0;fn=1;}", "") if m == "divu" else s
    _wrap(lf, "emit", edit)


BAD ={k[4:]: v for k, v in list(globals().items()) if k.startswith("bad_")}


# ---------------------------------------------------------------- formas y unidades
def shape(op: str) -> str:
    if op.startswith("#"):
        return "imm"
    if re.fullmatch(r"d[0-7]", op):
        return "d"
    if re.fullmatch(r"a[0-7]", op):
        return "a"
    if op in ("sr", "ccr", "usp"):
        return op
    if op.endswith(")+"):
        return "(a)+"
    if op.startswith("-("):
        return "-(a)"
    if "(pc" in op:
        return "pcx" if "," in op else "pc"
    if "," in op:
        return "ix"
    if "(a" in op:
        return "d(a)" if op[0] != "(" else "(a)"
    if op.endswith(".w"):
        return "abs.w"
    if op.endswith(".l"):
        return "abs.l"
    return "lista" if "/" in op or "-" in op else "?"


ORDER = [f"d{n}" for n in range(8)] + [f"a{n}" for n in range(8)]


def regs_of(op: str) -> set:
    """Registros que nombra un operando; las listas de movem, desplegadas (d0-d3/a0)."""
    out = set()
    for part in re.sub(r"\$[0-9a-f]+", "", op).split("/"):      # sin los números ($d0 no es el registro d0)
        m = re.fullmatch(r"([ad][0-7])-([ad][0-7])", part.strip())
        if m:
            out.update(ORDER[ORDER.index(m[1]):ORDER.index(m[2]) + 1])
        else:
            out.update(re.findall(r"\b([ad][0-7])\b", part))
    return out


def is_cond(lf, m):
    return (m[0] == "b" and m[1:] in lf.FLAGS_OF) or m.startswith("db")


def classify(lf, i):
    """(forma, None) si la instrucción se puede probar suelta; (None, motivo) si no."""
    m0 = i.mnemonic
    m = m0.split(".")[0]
    ops = lf.split_ops(i.op_str)
    if m in KERNEL or any(o in ("sr", "usp") for o in ops) or ("ccr" in ops and not ops[0].startswith("#")):
        return None, "nucleo"
    if m == "nop":
        return None, "nop"
    aux = False
    for o in ops:
        mm = re.fullmatch(r"\$([0-9a-f]+)\.([wl])", o)
        if mm:
            v = int(mm[1], 16)
            if mm[2] == "w" and v >= 0x8000:
                v |= 0xff0000
            v &= 0xffffff
            if not (v >= 0xff0000 or v < 0x380000):
                if m == "movem" or not any(lo <= v and v + 4 <= hi for lo, hi in AUX):
                    return None, "entrada_salida"
                aux = True
    key = m0 + " " + ",".join(shape(o) for o in ops)
    # Formas aparte, para que se prueben siempre que el juego las use: el mismo registro en los dos operandos
    # (move.l (a0)+,(a0)+, add.w d0,d0, movem con su registro base en la lista) y los bytes por la pila (a7 va de 2 en 2).
    if len(ops) == 2 and regs_of(ops[0]) & regs_of(ops[1]):
        key += " [mismo registro]"
    if m0.endswith(".b") and any(o in ("(a7)+", "-(a7)") for o in ops):
        key += " [byte por a7]"
    if m in CONTROL or is_cond(lf, m):
        return (key, "control") if not aux else (None, "entrada_salida")
    return key, ("aux" if aux else None)


def control_unit(lf, a, i, variant):
    """Salidas de un salto, o None si ese sitio no se puede probar. Devuelve (salidas, modo)."""
    m = i.mnemonic.split(".")[0]
    nxt = a + i.size
    ops = lf.split_ops(i.op_str)

    def clear(t):                                  # la palabra que se parchea en una salida no puede pisar la instrucción
        return t % 2 == 0 and (t + 2 <= a or t >= nxt) and t < SPIN
    if is_cond(lf, m):
        t = lf.cfg.hexval(ops[-1])
        return ([nxt, t], "cond") if clear(t) and t != nxt else None
    if m == "bra":
        t = lf.cfg.hexval(ops[0])
        return ([t], "goto") if clear(t) else None
    direct = re.fullmatch(r"\$[0-9a-f]+(\.[lw]|\(pc\))?", ops[0]) if ops else None
    if m in ("bsr", "jsr", "rts") and variant != "abi":
        return None                                # sin convención de llamadas no se lleva la pila del 68000
    if m == "rts":
        return ([SPIN], "rts")
    if direct:
        t = lf.cfg.hexval(ops[0])
        return ([t], "call") if clear(t) and t < 0x380000 else None
    pc = re.fullmatch(r"\$([0-9a-f]+)\(pc,\s*d([0-7])\.w\)", ops[0])
    if pc:
        tg = [t for t in lf.TABLES.get(int(pc[1], 16), []) if clear(t) and -0x8000 <= t - int(pc[1], 16) < 0x8000]
        return (tg, "table") if tg else None
    if re.fullmatch(r"(-?\$[0-9a-f]+)?\(a[0-6](,\s*d[0-7]\.w)?\)", ops[0]):
        return ([SPIN], "reg")
    return None


def gen_case(rng, lf, unit):
    insns = unit["insns"]
    d = [rng.choice(VALS) if rng.random() < .6 else rng.getrandbits(32) for _ in range(8)]
    ar = [RAM_LO + 2 * rng.randrange((RAM_HI - RAM_LO) // 2) for _ in range(8)]
    reg = {"d": d, "a": ar}
    fixed, pokes = set(), {}

    def target(byte):
        t = RAM_LO + rng.randrange(RAM_HI - RAM_LO)
        return t if byte and rng.random() < .5 else t & ~1

    def index(kind, n, wide, span, even):
        if (kind, n) in fixed:
            v = reg[kind][n]
            return (v ^ 0x80000000) - 0x80000000 if wide else ((v & 0xffff) ^ 0x8000) - 0x8000
        idx = rng.randrange(-span, span)
        if even:
            idx &= ~1
        reg[kind][n] = idx & 0xffffffff if wide else (rng.getrandbits(16) << 16) | (idx & 0xffff)
        fixed.add((kind, n))
        return idx

    def ea(op):
        """Dirección efectiva de un operando de memoria con los registros ya elegidos (None si no es de RAM)."""
        mm = re.fullmatch(r"\((a[0-7])\)\+?", op)
        if mm:
            return ar[int(mm[1][1])] & 0xffffff
        mm = re.fullmatch(r"-\((a[0-7])\)", op)
        if mm:
            return (ar[int(mm[1][1])] - 2) & 0xffffff
        mm = re.fullmatch(r"(-?\$[0-9a-f]+)?\(a([0-7])(?:,\s*([da])([0-7])\.([wl]))?\)", op)
        if mm:
            idx = index(mm[3], int(mm[4]), mm[5] == "l", 1, False) if mm[3] else 0
            return (ar[int(mm[2])] + (lf.num(mm[1]) if mm[1] else 0) + idx) & 0xffffff
        mm = re.fullmatch(r"\$([0-9a-f]+)\.([wl])", op)
        if mm:
            v = int(mm[1], 16)
            return (v | 0xff0000 if mm[2] == "w" and v >= 0x8000 else v) & 0xffffff
        return None

    for i in insns:
        m0 = i.mnemonic
        m = m0.split(".")[0]
        byte = m0.endswith(".b") or m in BYTE_OPS or (m[0] == "s" and m[1:] in lf.COND)
        for op in lf.split_ops(i.op_str):
            mm = re.fullmatch(r"\((a[0-7])\)\+|-\((a[0-7])\)", op)
            if mm:
                r = int((mm[1] or mm[2])[1])
                if ("a", r) not in fixed:
                    ar[r] = target(byte and r != 7)
                    fixed.add(("a", r))
                continue
            mm = re.fullmatch(r"(-?\$[0-9a-f]+)?\(a([0-7])(?:,\s*([da])([0-7])\.([wl]))?\)", op)
            if mm:
                disp = lf.num(mm[1]) if mm[1] else 0
                b = int(mm[2])
                idx = index(mm[3], int(mm[4]), mm[5] == "l", 0x700, False) if mm[3] else 0
                if ("a", b) not in fixed:
                    ar[b] = (target(byte) - disp - idx) & 0xffffffff
                    fixed.add(("a", b))
                continue
            mm = re.fullmatch(r"\$([0-9a-f]+)\(pc,\s*([da])([0-7])\.([wl])\)", op)
            if mm and m not in ("jmp", "jsr"):
                # La lectura no puede caer en la palabra de salida que parchea la referencia.
                x, e, key = int(mm[1], 16), unit["exits"][0], (mm[2], int(mm[3]))
                if key not in fixed:
                    for _ in range(50):
                        idx = rng.randrange(-0x40, 0x40) & ~1
                        if not (e - 4 < x + idx < e + 2):
                            break
                    reg[key[0]][key[1]] = idx & 0xffffffff if mm[4] == "l" else (rng.getrandbits(16) << 16) | (idx & 0xffff)
                    fixed.add(key)
    i = insns[0]
    m = i.mnemonic.split(".")[0]
    ops = lf.split_ops(i.op_str)
    if len(insns) == 1 and m in ("divu", "divs"):          # sin división por cero: es una excepción
        if re.fullmatch(r"d[0-7]", ops[0]):
            k = int(ops[0][1])
            if not d[k] & 0xffff:
                d[k] |= rng.randrange(1, 0x10000)
        else:
            t = ea(ops[0])
            if t is not None and t >= 0xff0000:
                v = rng.randrange(1, 0x10000)
                pokes[t], pokes[t + 1] = v >> 8, v & 0xff
    m0 = i.mnemonic
    size = 1 if (m0.endswith(".b") or m in BYTE_OPS or (m[0] == "s" and m[1:] in lf.COND)) else 4 if m0.endswith(".l") else 2
    if unit["kind"] == "ins":
        # Memoria auxiliar: el caso pone siempre lo que la instrucción lee o pisa, en palabras enteras.
        for op in ops:
            t = ea(op)
            if t is not None and any(lo <= t < hi for lo, hi in AUX):
                lo, n = t & ~1, ((t + size + 1) & ~1) - (t & ~1)
                v = rng.choice(VALS) if rng.random() < .5 else rng.getrandbits(8 * n)
                for k in range(n):
                    pokes[lo + k] = (v >> (8 * (n - 1 - k))) & 0xff
    if unit["kind"] == "ins" and m not in ("divu", "divs"):
        # Valores límite donde al azar casi nunca caen: operandos de memoria a cero o en el borde del signo, y los
        # dos operandos iguales (resultado cero en restas y comparaciones).
        dregs = [int(o[1]) for o in ops if re.fullmatch(r"d[0-7]", o)]
        if len(dregs) == 2 and dregs[0] != dregs[1] and ("d", dregs[1]) not in fixed and rng.random() < .15:
            d[dregs[1]] = d[dregs[0]]
        same = rng.choice(VALS) if rng.random() < .3 else None      # el mismo valor en todos los operandos de memoria
        for op in ops:
            mm = re.fullmatch(r"-\(a([0-7])\)", op)
            t = (ar[int(mm[1])] - (2 if size == 1 and mm[1] == "7" else size)) & 0xffffff if mm else ea(op)
            if t is None or not 0xff0000 <= t <= 0x1000000 - size or rng.random() >= .6:
                continue
            v = same if same is not None else d[dregs[0]] if dregs and rng.random() < .35 else rng.choice(VALS)
            for k in range(size):
                pokes[t + k] = (v >> (8 * (size - 1 - k))) & 0xff
    exits = unit["exits"]
    mode = unit.get("mode")
    if mode == "table":                                     # índice de una entrada real de la tabla
        pc = re.fullmatch(r"\$([0-9a-f]+)\(pc,\s*d([0-7])\.w\)", ops[0])
        t = rng.choice(unit["targets"])
        d[int(pc[2])] = (rng.getrandbits(16) << 16) | ((t - int(pc[1], 16)) & 0xffff)
        exits = [t]
    elif mode == "rts":                                     # la dirección de retorno está en la pila
        slot = SPIN + 8 * rng.randrange(1, 8)
        for k in range(4):
            pokes[(ar[7] & 0xffffff) + k] = (slot >> (24 - 8 * k)) & 0xff
        exits = [SPIN + 8 * k for k in range(8)]
    elif mode == "reg":                                     # salto por registro: se le apunta a un hueco de espera
        slot = SPIN + 8 * rng.randrange(1, 8)
        mm = re.fullmatch(r"(-?\$[0-9a-f]+)?\(a([0-6])(?:,\s*d([0-7])\.w)?\)", ops[0])
        idx = 0
        if mm[3]:
            idx = rng.randrange(-0x700, 0x700) & ~1
            d[int(mm[3])] = (rng.getrandbits(16) << 16) | (idx & 0xffff)
        ar[int(mm[2])] = (slot - (lf.num(mm[1]) if mm[1] else 0) - idx) & 0xffffffff
        exits = [SPIN + 8 * k for k in range(8)]
    if mode == "cond" and m.startswith("db") and rng.random() < .3:
        k = int(ops[0][1])
        d[k] = (d[k] & 0xffff0000) | rng.choice([0, 0, 1, 0xffff])   # el contador cerca del final
    return d, ar, rng.randrange(32), pokes, exits


def lift_unit(lf, unit, idx):
    """C de una unidad: void u_IDX(void). Lanza la misma excepción que el traductor si no sabe emitirla."""
    addrs, insns = unit["addrs"], unit["insns"]
    live, out = [None] * len(insns), set(ALLF)
    for j in reversed(range(len(insns))):                   # vida de banderas como en lift(): todas vivas al salir
        live[j] = set(out)
        u, df = lf.uses_defs(insns[j])
        out = u | (out - df)
    fn = lf.Fn(addrs[0])
    mode = unit.get("mode")
    labels = []
    if mode in ("cond", "goto"):
        labels = [unit["exits"][-1]]
    elif mode == "table":
        labels = list(unit["targets"])
    lf._targets[addrs[0]] = set(labels)                     # destinos "dentro de la función": salen como goto
    parts = []
    for j, (a, i) in enumerate(zip(addrs, insns)):
        m0 = i.mnemonic
        m = m0.split(".")[0]
        sz = {"b": 1, "w": 2, "l": 4}.get(m0.split(".")[1] if "." in m0 else "", None)
        parts.append("{" + lf.emit(fn, a, i, m, sz, live[j], set(), addrs[0]) + "}")
    end = addrs[-1] + insns[-1].size
    body = "".join(parts) + f"CCOUT();audit_pc=0x{end:x}u;return;"
    body += "".join(f"L{t:x}:;CCOUT();audit_pc=0x{t:x}u;return;" for t in labels)
    defs = "".join(f"#define {r} (R->{r[0]}[{r[1]}])\n" for r in sorted(fn.regs))
    und = "".join(f"#undef {r}\n" for r in sorted(fn.regs))
    return defs + f"void u_{idx}(void){{int fz=R->ccz,fn=R->ccn,fc=R->ccc,fv=R->ccv,fx=R->ccx;{body}}}\n" + und


def pc_clash(insns, e):
    """Una lectura relativa a PC de dirección fija que cae en la palabra parcheada de la salida e."""
    return any(e - 4 < int(x, 16) < e + 2 for i in insns for x in re.findall(r"\$([0-9a-f]+)\(pc\)", i.op_str))


def build_units(lf, rng, sites_per_form, nblocks, variant):
    forms, skipped, covered = collections.defaultdict(list), collections.Counter(), collections.Counter()
    order = sorted(lf.SEEN)
    info = {}
    for a in order:
        i = lf.cfg.insn(a)
        if i is None:
            skipped["no_se_lee"] += 1
            continue
        key, why = classify(lf, i)
        info[a] = (i, key, why)
        if key is None:
            skipped[why] += 1
        else:
            forms[key].append(a)
    units = []
    for key, sites in sorted(forms.items()):
        got = 0
        for a in rng.sample(sites, len(sites)):
            if got >= sites_per_form:
                break
            i, _, why = info[a]
            unit = dict(kind="ins", key=key, addrs=[a], insns=[i], exits=[a + i.size])
            if why != "control" and pc_clash([i], a + i.size):
                continue
            if why == "control":
                c = control_unit(lf, a, i, variant)
                if c is None:
                    continue
                unit.update(kind="ctl", mode=c[1], exits=c[0], targets=c[0])
            units.append(unit)
            got += 1
        (covered if got else skipped)["formas" if got else "forma_sin_sitio_probable"] += 1
        if got:
            covered["instrucciones"] += len(sites)
    plain = [a for a in order if a in info and info[a][2] is None and info[a][0].mnemonic.split(".")[0] not in NO_BLOCK]
    ok = set(plain)
    tries = 0
    while nblocks and tries < nblocks * 20 and sum(1 for u in units if u["kind"] == "blk") < nblocks:
        tries += 1
        a, n = rng.choice(plain), rng.randint(2, 6)
        addrs = []
        while len(addrs) < n and a in ok:
            addrs.append(a)
            a += info[a][0].size
        if len(addrs) >= 2 and not pc_clash([info[x][0] for x in addrs], a):
            units.append(dict(kind="blk", key="tramo", addrs=addrs, insns=[info[x][0] for x in addrs],
                              exits=[addrs[-1] + info[addrs[-1]][0].size]))
    return units, dict(skipped), dict(covered), len(forms)


# ---------------------------------------------------------------- ejecución
def find_gcc(arg):
    if arg:
        return arg
    hits = glob.glob(os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages\BrechtSanders.WinLibs*\mingw64\bin\gcc.exe"))
    return hits[0] if hits else shutil.which("gcc")


def run_host(gcc, out, tag, source, dumps):
    c = out / f"audit_{tag}.c"
    c.write_text(source, encoding="utf-8")
    exe = out / f"audit_{tag}.exe"
    for cmd in ([gcc, "-DHOST", "-DLIFT_TEST", "-w", "-O1", "-fno-strict-aliasing", "-c", str(c), "-o", str(out / f"audit_{tag}.o")],
                [gcc, "-w", "-O1", str(ROOT / "tools" / "sem_audit_main.c"), str(out / f"audit_{tag}.o"), "-o", str(exe)]):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            sys.exit("no compila:\n" + r.stderr[-3000:])
    with open(out / f"host_{tag}.txt", "w") as f:
        r = subprocess.run([str(exe), str(out / "ram.bin"), str(dumps / "program.bin"), str(dumps / "opcodes.bin"),
                            str(out / "cases.txt")], stdout=f)
    if r.returncode:
        sys.exit(f"el banco de pruebas ha salido con {r.returncode}")
    return out / f"host_{tag}.txt"


def run_reference(out, mame, rompath):
    lua = ROOT / "tools" / "mame" / "sem_ref.lua"
    key = hashlib.sha256((out / "cases.txt").read_bytes() + (out / "ram.bin").read_bytes() + lua.read_bytes()).hexdigest()
    ref, mark = out / "ref.txt", out / "ref.key"
    if ref.exists() and mark.exists() and mark.read_text() == key:
        return ref, True
    cmd = [str(mame), "batcir", "-rompath", str(rompath), "-video", "none", "-sound", "none", "-nothrottle",
           "-skip_gameinfo", "-autoboot_delay", "0", "-keyboardprovider", "none", "-mouseprovider", "none",
           "-joystickprovider", "none", "-lightgunprovider", "none", "-nvram_directory", str(out / "mame" / "nvram"),
           "-cfg_directory", str(out / "mame" / "cfg"), "-state_directory", str(out / "mame" / "sta"),
           "-autoboot_script", str(lua)]
    env = dict(os.environ, BC_SEM_CASES=(out / "cases.txt").as_posix(), BC_SEM_OUT=ref.as_posix(),
               BC_SEM_RAM=(out / "ram.bin").as_posix(), BC_SEM_SPIN=f"{SPIN:x}")
    with open(out / "mame.txt", "w") as log:
        r = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=1800, cwd=ROOT)
    log_text = (out / "mame.txt").read_text(errors="replace")
    if r.returncode or not ref.exists() or "BC_SEM ERROR" in log_text or "LUA ERROR" in log_text:
        sys.exit(f"MAME ha salido con {r.returncode}; mira {out / 'mame.txt'}:\n" + log_text[-600:])
    mark.write_text(key)
    return ref, False


def parse(path):
    res = {}
    for line in open(path):
        head, _, mem = line.partition("|")
        p = head.split()
        res[p[0]] = dict(st=p[1], pc=p[2], reg=[int(x, 16) for x in p[3:19]], cc=int(p[19], 16), mark=p[20],
                         mem={int(x.split(":")[0], 16): int(x.split(":")[1], 16) for x in mem.split()})
    return res


def compare(units, cases, host, ref):
    tot, bad, ex, stats = collections.Counter(), collections.Counter(), {}, collections.Counter()
    for cid, ui, d, ar, cc, pokes, exits in cases:
        u = units[ui]
        key = u["key"]
        r, h = ref.get(f"{cid:x}"), host.get(f"{cid:x}")
        if r is None or h is None:
            stats["sin_resultado"] += 1
            continue
        if r["mark"] == "w":
            stats["no_validos_memoria"] += 1
            continue
        if r["st"].startswith("x"):
            stats["no_validos_excepcion"] += 1
            continue
        if h["st"] == "sin_traducir":
            stats["sin_traducir"] += 1
            continue
        tot[key] += 1
        stats["comparados"] += 1
        m = u["insns"][0].mnemonic.split(".")[0] if len(u["insns"]) == 1 else ""
        # Se comparan las cinco banderas también donde Motorola las da por indefinidas (N y V tras abcd y sbcd, N y Z
        # tras un divu que desborda): el traductor hace lo que el 68000 de MAME. La única excepción es un divs que
        # desborda, sin modelar (el juego no tiene ningún divs).
        mask = 31
        if m == "divs" and r["cc"] & 2:
            mask = 0b10011
        hpc = int(h["pc"], 16)
        rpc = exits[int(r["st"])] if int(r["st"]) < len(exits) else -1
        why = []
        if h["st"] != "ok":
            why.append("el C se para: " + h["st"])
        if h["st"] == "ok" and hpc != rpc:
            why.append(f"llega a {hpc:x}, MAME a {rpc:x}")
        diff = [(k, h["reg"][k], r["reg"][k]) for k in range(16) if h["reg"][k] != r["reg"][k]]
        if diff:
            why.append("registros " + ", ".join(f"{'da'[k >> 3]}{k & 7} C={hv:x} MAME={rv:x}" for k, hv, rv in diff[:3]))
        if (h["cc"] ^ r["cc"]) & mask:
            why.append(f"banderas XNZVC entrada {cc:05b} C={h['cc']:05b} MAME={r['cc']:05b}")
        if h["mem"] != r["mem"]:
            delta = sorted(set(h["mem"].items()) ^ set(r["mem"].items()))[:4]
            why.append("RAM " + ", ".join(f"{k:x}:{v:x}" for k, v in delta))
        if why:
            bad[key] += 1
            stats["fallan"] += 1
            if key not in ex or (key == "tramo" and len(ex.get("_tramos", [])) < 8):
                text = "; ".join(f"{x.mnemonic} {x.op_str}" for x in u["insns"])
                item = dict(sitio=f"{u['addrs'][0]:x}", instruccion=text, que=why,
                            entrada=dict(d=[f"{x:x}" for x in d], a=[f"{x:x}" for x in ar]))
                ex.setdefault(key, item)
                if key == "tramo":
                    ex.setdefault("_tramos", []).append(item)
    return tot, bad, ex, stats


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", type=pathlib.Path, required=True)
    ap.add_argument("--variant", choices=("plain", "abi"), default="abi")
    ap.add_argument("--out", type=pathlib.Path)
    ap.add_argument("--dumps", type=pathlib.Path, default=pathlib.Path("work/dumps/batcir"))
    ap.add_argument("--sites", type=int, default=4)
    ap.add_argument("--cases", type=int, default=12)
    ap.add_argument("--blocks", type=int, default=1500)
    ap.add_argument("--seed", type=int, default=68000)
    ap.add_argument("--bad")
    ap.add_argument("--list-bad", action="store_true")
    ap.add_argument("--gcc")
    ap.add_argument("--mame", type=pathlib.Path, default=ROOT / "deps" / "mame0289" / "mame.exe")
    ap.add_argument("--rompath", type=pathlib.Path, default=ROOT / "roms")
    ap.add_argument("--show", type=int, default=40, help="cuántas formas que fallan se listan")
    a = ap.parse_args(argv)
    if a.list_bad:
        for k, v in BAD.items():
            print(f"{k}: {v.__doc__}")
        return 0
    out = a.out or pathlib.Path("work/audit") / f"{a.map.name}-{a.variant}"
    (out / "mame").mkdir(parents=True, exist_ok=True)
    gcc = find_gcc(a.gcc)
    if not gcc:
        sys.exit("no encuentro gcc: pásalo con --gcc")
    lf = load_lifter(a.map, a.variant, a.dumps)
    rng = random.Random(a.seed)
    units, skipped, covered, nforms = build_units(lf, rng, a.sites, a.blocks, a.variant)
    ram = bytes(rng.randrange(256) if k % 3 else 0 for k in range(0x10000))
    (out / "ram.bin").write_bytes(ram)
    cases, lines = [], []
    for ui, u in enumerate(units):
        for _ in range(a.cases if u["kind"] != "blk" else max(2, a.cases // 3)):
            d, ar, cc, pokes, exits = gen_case(rng, lf, u)
            cid = len(cases)
            cases.append((cid, ui, d, ar, cc, pokes, exits))
            lines.append(" ".join(f"{x:x}" for x in [cid, ui, u["addrs"][0], len(exits)] + exits + d + ar + [cc, len(pokes)]
                                  + [y for k in sorted(pokes) for y in (k, pokes[k])]))
    (out / "cases.txt").write_text("\n".join(lines) + "\n", encoding="ascii")
    ref_path, cached = run_reference(out, a.mame, a.rompath)
    ref = parse(ref_path)

    def one(tag, lifter):
        src, calls, failed = [lifter.HEADER, "extern u32 audit_pc;extern void audit_reach(u32);\n"], set(), 0
        names = []
        for ui, u in enumerate(units):
            try:
                t = lift_unit(lifter, u, ui)
            except (ValueError, TypeError, AttributeError, KeyError, IndexError):
                failed += 1
                names.append("0")
                continue
            calls |= set(re.findall(r"\bf_([0-9a-f]+)\(\)", t))
            src.append(t)
            names.append(f"u_{ui}")
        stubs = "".join(f"void f_{c}(void){{audit_reach(0x{c}u);}}\n" for c in sorted(calls))
        proto = "".join(f"void u_{ui}(void);\n" for ui, n in enumerate(names) if n != "0")
        text = src[0] + src[1] + stubs + proto + "".join(src[2:]) + \
            "typedef void(*VF)(void);\nconst VF ITAB[]={" + ",".join(names) + "};\nconst int NUNITS=" + str(len(names)) + ";\n"
        host = parse(run_host(gcc, out, tag, text, a.dumps))
        tot, bad, ex, stats = compare(units, cases, host, ref)
        return tot, bad, ex, stats, failed

    base = dict(mapa=str(a.map), variante=a.variant, formas_del_mapa=nforms, formas_probadas=covered.get("formas", 0),
                instrucciones_del_mapa=len(lf.SEEN), instrucciones_de_formas_probadas=covered.get("instrucciones", 0),
                no_probadas=skipped, unidades=len(units), tramos=sum(1 for u in units if u["kind"] == "blk"),
                saltos=sum(1 for u in units if u["kind"] == "ctl"), casos=len(cases), referencia_reutilizada=cached,
                generador={p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16] for p in sorted((ROOT / "translator").glob("*.py"))},
                referencia_sha256=hashlib.sha256(ref_path.read_bytes()).hexdigest()[:16])
    if a.bad:
        names = list(BAD) if a.bad == "all" else [a.bad]
        result, missed = {}, []
        for name in names:
            bad_lf = load_lifter(a.map, a.variant, a.dumps)
            BAD[name](bad_lf)
            tot, bad, ex, stats, failed = one("bad", bad_lf)
            n = sum(1 for k in bad if bad[k])
            result[name] = dict(defecto=BAD[name].__doc__, formas_que_fallan=n, casos_que_fallan=stats["fallan"],
                                ejemplo=next(iter(sorted(k for k in bad if bad[k])), None))
            print(f"defecto {name}: formas que fallan {n}, casos {stats['fallan']}" + ("" if n else "   <-- NO DETECTADO"))
            if not n:
                missed.append(name)
        (out / "report_bad.json").write_text(json.dumps(dict(base, defectos=result, no_detectados=missed), indent=1, ensure_ascii=False), encoding="utf-8")
        print("GENERADOR MALO:", "detectado en todos los defectos" if not missed else f"sin detectar: {missed}")
        return 1 if missed else 0
    tot, bad, ex, stats, failed = one("good", lf)
    fbad = sorted((k for k in bad if bad[k]), key=lambda k: -bad[k])
    rep = dict(base, sin_traducir=failed, **{k: v for k, v in stats.items()}, formas_que_fallan=len(fbad),
               fallos={k: dict(casos=f"{bad[k]}/{tot[k]}", ejemplo=ex.get(k)) for k in fbad}, tramos_que_fallan=ex.get("_tramos", []))
    (out / "report.json").write_text(json.dumps(rep, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in rep.items() if k not in ("fallos", "tramos_que_fallan", "generador")}, ensure_ascii=False))
    for k in fbad[:a.show]:
        e = ex.get(k, {})
        print(f"  {k}: {bad[k]}/{tot[k]}  {e.get('sitio')} {e.get('instruccion')} -> {e.get('que')}")
    print("SEMÁNTICA:", "sin diferencias" if not fbad else f"{len(fbad)} formas con diferencias")
    return 1 if fbad else 0


if __name__ == "__main__":
    sys.exit(main())
