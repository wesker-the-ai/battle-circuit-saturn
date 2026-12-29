#!/usr/bin/env python3
"""Reescribe el C traducido para que el SH-2 lo ejecute con menos trabajo (fase 4).

El traductor (translator/, comprobado contra MAME en las fases 2 y 3) da una función de C por cada entrada de código,
con los registros del 68000 en memoria (R->d[0]...), las banderas guardadas y recogidas en cada paso de una función a
otra, y una búsqueda en la tabla de páginas en cada acceso a memoria. Es fiel y fácil de comprobar, pero en el SH-2
cada instrucción del 68000 sale por unos 24 ciclos. Aquí se parte de ese mismo texto y se escribe otro C que hace lo
mismo:

  - los trozos que solo se alcanzan saltando desde otra función se unen a ella: el salto pasa a ser un goto y las
    banderas se quedan en variables. Quedan como funciones solo las entradas de verdad (--roots)
  - los registros del 68000 van en variables de C. Se leen de R cuando hacen falta y se escriben en R, solo los que
    han cambiado y solo la parte que ha cambiado, antes de llamar o volver
  - una escritura de 8 o 16 bits en un registro no conserva el resto si nadie lo va a leer
  - las banderas se guardan al salir solo si alguien puede leerlas después: se calcula sobre todas las funciones del
    mapa, también las que van por el intérprete (que es el mismo código del 68000)
  - cada registro de direcciones lleva al lado un puntero ya resuelto (q0...q7), que se mueve con él. Se vuelve a
    calcular cuando el registro cambia de otra manera o da un salto de más de REACH bytes. Es exacto salvo que el
    registro pase a otra página del 68000 que en la memoria de la consola no vaya seguida; en el PC lo vigila cada
    acceso (opt_cross)
  - A5 vale siempre FF8000 y A7 apunta siempre a la RAM: también lo vigila el PC en cada acceso

Los avisos P(dirección) de cada instrucción se conservan, en el mismo orden: el PC sigue contando y siguiendo las
instrucciones. Los registros y las banderas no están a la vista en ellos: la comparación instrucción a instrucción con
MAME se hace con el C del traductor (tools/build_host.py sin --short) y este se compara con aquel (tools/lift_fuzz.py,
función a función con entradas al azar, y tools/free_run.py, partidas enteras).

Lo usan tools/build_saturn.py y tools/build_host.py con --short ARCHIVO, un archivo de direcciones: las entradas que
quedan como función. Suelto, dice cuánto sale:

uso: lift_opt.py --native LISTA --roots ENTRADAS [--map f2-5] [--show DIRECCIÓN]...
"""
from __future__ import annotations

import argparse
import collections
import functools
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REACH = 1024                                    # lo más que se mueve de una vez, o se aleja un acceso, un puntero resuelto
# Rutinas que recorren memoria pasando por páginas que en la consola no van seguidas: en ellas cada vuelta de un bucle
# calcula sus punteros otra vez. Se sabe por el PC, que comprueba cada acceso (runtime/bc_short.h): solo lo hace la
# prueba de memoria del arranque, que pasa por toda la RAM de vídeo (900000-92FFFF).
WALKS = {0xABA}
FLAGS = "znvcx"
ALLF = 31
B0, B1, HI, FULL = 1, 2, 4, 7                   # partes de un registro de datos: byte bajo, segundo byte, mitad alta

LINE = re.compile(r"(?:(L[0-9a-f]+):;)?(?:P\(0x([0-9a-f]+)u\);)?(.*)", re.S)
TAIL = r"CCOUT\(\);f_([0-9a-f]+)\(\);return;"
TAIL_ = r"CCOUT\(\);f_[0-9a-f]+\(\);return;"
RE_GOTO = re.compile(r"\{?goto (L[0-9a-f]+);\}?")
RE_IF_GOTO = re.compile(r"\{if\((.*)\)goto (L[0-9a-f]+);\}")
RE_IF_TAIL = re.compile(r"\{if\((.*)\)\{" + TAIL + r"\}\}")
RE_TAIL = re.compile(r"\{" + TAIL + r"\}")
RE_SWITCH = re.compile(r"\{switch\(\(s16\)(d\d)\)\{((?:case -?\d+:(?:goto L[0-9a-f]+;|" + TAIL_ + r"))+)default:BADJUMP\((0x[0-9a-f]+u?)\);\}\}")
RE_CASE = re.compile(r"case (-?\d+):(?:goto (L[0-9a-f]+);|" + TAIL + r")")
RE_DB = re.compile(r"\{if\((!0|!fz)\)\{((d\d)=\(\3&0xffff0000u\)\|\(u16\)\(\3-1\);)if\(\(u16\)\3!=0xffff\)(?:goto (L[0-9a-f]+);|\{" + TAIL + r"\})\}\}")
RE_CALL = re.compile(r"\{\{(?:u32 call_target=(.*?);)?u32 call_sp=a7;a7-=4;WR32\(a7,(0x[0-9a-f]+u)\);CCOUT\(\);(?:f_([0-9a-f]+)\(\)|DISPATCH\(call_target\));"
                     r"if\(lift_return_pc!=\2&&lift_ret\(call_sp,\2\)\)return;CCAFTER\(\);\}\}")
RE_DTAIL = re.compile(r"\{CCOUT\(\);DISPATCH\(([^;]*)\);CCAFTER\(\);return;\}")
# Un JMP calculado con la vuelta apilada a mano: al volver se sigue por la función de esa dirección.
RE_JUMP = re.compile(r"\{CCOUT\(\);DISPATCH\(([^;]*)\);CCAFTER\(\);(if\(lift_return_pc!=0x[0-9a-f]+u\)\{BADJUMP\(lift_return_pc\);return;\})"
                     r"CCOUT\(\);f_([0-9a-f]+)\(\);CCAFTER\(\);return;\}")
RE_RET = re.compile(r"\{lift_return_pc=RD32\(a7\);a7\+=4;CCOUT\(\);return;\}")
RE_BARE = re.compile(r"\{CCOUT\(\);return;\}")
RE_GATE = re.compile(r"\{CCOUT\(\);(lift_trap\(\d+,0x[0-9a-f]+u\)|lift_sr_write\(.*\));CCAFTER\(\);\}")
RE_ODD = re.compile(r"goto|return|CCOUT|CCAFTER|lift_|DISPATCH|SYSREG|BADJUMP|UNHANDLED|RTE|\bf_[0-9a-f]+\(\)")
RE_REG = re.compile(r"\b([da])([0-7])\b")
RE_FLAG = re.compile(r"\bf([znvcx])\b")


class Line:
    __slots__ = ("label", "pc", "body", "kind", "at", "succ", "exits", "cases", "freads", "fkills", "fpass",
                 "ups", "writes", "kills", "home")

    def __init__(self, label, pc, body):
        self.label, self.pc, self.body, self.kind, self.at = label, pc, body, None, {}

    def copy(self):
        x = Line(self.label, self.pc, self.body)
        x.kind, x.at = self.kind, dict(self.at)
        return x


def classify(body: str) -> tuple[str, dict]:
    m = RE_GOTO.fullmatch(body)
    if m:
        return "goto", dict(to=m[1])
    m = RE_IF_TAIL.fullmatch(body)
    if m:
        return "if", dict(cond=m[1], tail=int(m[2], 16))
    m = RE_IF_GOTO.fullmatch(body)
    if m:
        return "if", dict(cond=m[1], to=m[2])
    m = RE_TAIL.fullmatch(body)
    if m:
        return "tail", dict(tail=int(m[1], 16))
    m = RE_SWITCH.fullmatch(body)
    if m:
        cases = [(int(k), to or None, int(f, 16) if f else None) for k, to, f in RE_CASE.findall(m[2])]
        return "switch", dict(reg=m[1], cases=cases, bad=m[3])
    m = RE_DB.fullmatch(body)
    if m:
        return "db", dict(cond=m[1], step=m[2], reg=m[3], to=m[4], tail=int(m[5], 16) if m[5] else None)
    m = RE_CALL.fullmatch(body)
    if m:
        return "call", dict(target=m[1], next=m[2], call=int(m[3], 16) if m[3] else None)
    m = RE_DTAIL.fullmatch(body)
    if m:
        return "dtail", dict(target=m[1])
    m = RE_JUMP.fullmatch(body)
    if m:
        return "gate", dict(target=m[1], what=f"DISPATCH(call_target);{m[2]}", then=int(m[3], 16))
    if RE_RET.fullmatch(body):
        return "ret", {}
    if RE_BARE.fullmatch(body):
        return "bare", {}
    m = RE_GATE.fullmatch(body)
    if m:
        return "gate", dict(what=m[1])
    if body in ("{SYSREG();}",):
        return "gate", dict(what="SYSREG()")
    if RE_ODD.search(body):
        return "odd", {}
    return "plain", {}


def parse(text: str) -> dict[int, list[Line]]:
    """Todas las funciones del C traducido, línea a línea."""
    out = {}
    for name, body in re.findall(r"^void f_([0-9a-f]+)\(void\)\{(.*?)^\}", text, re.M | re.S):
        lines = []
        for raw in body.split("\n")[1:]:
            if not raw or raw == "{CCAFTER();}":
                continue
            m = LINE.fullmatch(raw)
            line = Line(m[1], int(m[2], 16) if m[2] else None, simplify(m[3]))
            line.kind, line.at = classify(line.body)
            lines.append(line)
            if line.at.get("then") is not None:
                lines.append(Line(None, None, f"{{CCOUT();f_{line.at['then']:x}();return;}}"))
                lines[-1].kind, lines[-1].at = classify(lines[-1].body)
        out[int(name, 16)] = lines
    return out


def simplify(body: str) -> str:
    """Un desplazamiento de cuenta fija no tiene el caso de cero posiciones."""
    m = re.search(r"\bint n=(\d+);", body)
    if m and int(m[1]):
        body = re.sub(r"if\(n\)\{(fc=[^;]*;fx=fc;)\}else fc=0;", r"\1", body)
        body = re.sub(r"\bfc=n\?(.*?):0;", r"fc=\1;", body)
    return body


# ---- banderas ----

@functools.lru_cache(maxsize=None)
def flag_effects(body: str) -> tuple[int, int]:
    """(las que lee antes de ponerlas, las que pone siempre) de una línea sin saltos."""
    reads = kills = 0
    for s in body.split(";"):
        maybe = re.match(r"[{}]*if\(", s) is not None
        s = s.lstrip("{}")
        if re.search(r"\bROX[LR]\d+\(", s):
            reads |= 16 & ~kills
            kills |= 16
        m = re.match(r"(?:if\(.*?\)(?:\{)?|else )?f([znvcx])=(?!=)", s)
        rest = s
        if m:
            rest = s[:m.start(1) - 1] + s[m.end():]
        for f in RE_FLAG.findall(rest):
            reads |= (1 << FLAGS.index(f)) & ~kills
        if m and not maybe and not s.startswith("else"):
            kills |= 1 << FLAGS.index(m[1])
    # "if(n){fc=..;fx=fc;}else fc=0;" con n variable: fc se pone siempre; fx, no.
    m = re.search(r"if\(n\)\{fc=[^;]*;fx=fc;\}else fc=0;", body)
    if m:
        r, k = flag_effects(body[:m.start()])
        kills = k | 8
        reads = r
        for f in RE_FLAG.findall(re.sub(r"\bf[cx]=", "", body[m.start():m.end()]).replace("fc;", "")):
            reads |= (1 << FLAGS.index(f)) & ~k
        rest = flag_effects(body[m.end():])
        reads |= rest[0] & ~kills
        kills |= rest[1]
    return reads, kills


def cond_flags(cond: str) -> int:
    v = 0
    for f in RE_FLAG.findall(cond):
        v |= 1 << FLAGS.index(f)
    return v


def flag_liveness(functions: dict[int, list[Line]]) -> dict[int, int]:
    """Banderas que se pueden leer después de entrar en cada función. Punto fijo sobre todo el mapa.

    A la vuelta de una función se dan por leídas todas: puede haberla llamado cualquiera por una dirección calculada, y
    también código que no está en el mapa, que solo ve el intérprete. Lo mismo a la entrada del destino de un salto o
    de una llamada por dirección calculada. En el PC, quien leyera una bandera que se ha dejado sin guardar se delata
    (CCDEAD, runtime/bc_short.h)."""
    entry = {f: 0 for f in functions}
    users = collections.defaultdict(set)                    # quién mira la entrada de cada una
    plan = {}
    for f, lines in functions.items():
        index = {x.label: i for i, x in enumerate(lines) if x.label}
        nodes = []
        for i, x in enumerate(lines):
            k, at = x.kind, x.at
            reads = kills = 0
            succ, tails = [i + 1] if i + 1 < len(lines) else [], []
            if k == "plain":
                reads, kills = flag_effects(x.body)
            elif k == "goto":
                succ = [index[at["to"]]]
            elif k in ("if", "db"):
                reads = cond_flags(at["cond"])
                if at.get("to"):
                    succ.append(index[at["to"]])
                else:
                    tails = [at["tail"]]
            elif k == "tail":
                succ, tails = [], [at["tail"]]
            elif k == "switch":
                succ = [index[to] for _, to, _ in at["cases"] if to]
                tails = [t for _, _, t in at["cases"] if t is not None]
            elif k == "call" and at["call"] is not None:
                succ, tails = [], [at["call"]]              # lo que venga detrás ya está contado a la vuelta de la llamada
            elif k == "bare":
                succ = []                                   # un RTE: las banderas salen de la pila
            elif k in ("call", "dtail", "gate", "ret"):
                reads, succ = ALLF, []
            else:
                raise ValueError(f"f_{f:x}: forma desconocida: {x.body}")
            nodes.append((reads, kills, succ, tails))
            for t in tails:
                users[t].add(f)
        plan[f] = nodes
    work = collections.deque(functions)
    queued = set(work)
    while work:
        f = work.popleft()
        queued.discard(f)
        nodes = plan[f]
        live = [0] * len(nodes)
        changed = True
        while changed:
            changed = False
            for i in range(len(nodes) - 1, -1, -1):
                reads, kills, succ, tails = nodes[i]
                out = 0
                for j in succ:
                    out |= live[j]
                for t in tails:
                    out |= entry.get(t, ALLF)
                new = reads | (out & ~kills)
                if new != live[i]:
                    live[i] = new
                    changed = True
        new = live[0] if nodes else ALLF
        if new != entry[f]:
            entry[f] = new
            for g in users[f]:
                if g not in queued:
                    queued.add(g)
                    work.append(g)
    return entry


# ---- registros ----

def reg_bit(kind: str, n: int, lanes: int = FULL) -> int:
    return lanes << (3 * (int(n) + (8 if kind == "a" else 0)))


def split_statements(body: str) -> list[str]:
    """Las sentencias sueltas de una línea, sin las llaves de fuera. Una sentencia compuesta (if) va entera."""
    out, depth, start = [], 0, 0
    i = 0
    n = len(body)
    while i < n:
        c = body[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and c in "{};":
            piece = body[start:i]
            if c == ";" or piece:
                if piece.startswith("if(") and c == "{":
                    # if(...){...}[else ...;]
                    j, d = i, 0
                    while True:
                        d += {"{": 1, "}": -1}.get(body[j], 0)
                        j += 1
                        if not d:
                            break
                    if body.startswith("else", j):
                        j = body.index(";", j) + 1
                    out.append(body[start:j])
                    i = start = j
                    continue
                out.append(piece + (";" if c == ";" else ""))
            start = i + 1
        i += 1
    if body[start:]:
        out.append(body[start:])
    return [s for s in out if s and s != ";"]


def read_lanes(s: str, m: re.Match) -> int:
    before, after = s[:m.start()], s[m.end():]
    if m[1] == "a":
        return FULL
    if before.endswith("(u8)"):
        return B0
    if before.endswith(("(u16)", "(s16)")):
        return B0 | B1
    if before.endswith("(u16)(") and after.startswith("-1)"):
        return B0 | B1
    if re.match(r"&(7|15|31|63)\)", after):
        return B0
    return FULL


RE_SET = re.compile(r"([da])([0-7])(=|\+=|-=)(?!=)")
RE_PART = re.compile(r"d([0-7])=\(d\1&(0xffff0000u|0xffffff00u)\)\|")


@functools.lru_cache(maxsize=None)
def reg_effects(stmt: str) -> tuple[int, int, int]:
    """(partes que lee, partes que escribe, partes que deja como estaban porque escribe solo un pedazo) de una sentencia."""
    m = RE_PART.match(stmt)
    if m:
        lanes = B0 | B1 if m[2] == "0xffff0000u" else B0
        writes = reg_bit("d", m[1], lanes)
        keeps = reg_bit("d", m[1], FULL & ~lanes)
        rest = stmt[m.end():]
        reads = 0
    else:
        keeps = 0
        m = RE_SET.match(stmt)
        if m:
            writes = reg_bit(m[1], m[2])
            reads = 0 if m[3] == "=" else reg_bit(m[1], m[2])
            rest = stmt[m.end():]
        else:
            writes = reads = 0
            rest = stmt
            if re.search(r"(?<![=!<>&|+\-*/^])\b[da][0-7](=|\+=|-=)(?!=)", stmt):
                raise ValueError("sentencia que escribe un registro sin empezar por él: " + stmt)
    for r in RE_REG.finditer(rest):
        reads |= reg_bit(r[1], r[2], read_lanes(rest, r))
    return reads, writes, keeps


# ---- unión de trozos ----

class Merged:
    """Una entrada con todos los trozos que se alcanzan desde ella saltando."""

    def __init__(self, root, lines, parts):
        self.root, self.lines, self.parts = root, lines, parts


def tail_targets(lines):
    for x in lines:
        if x.kind in ("if", "tail", "db") and x.at.get("tail") is not None:
            yield x.at["tail"]
        elif x.kind == "switch":
            for _, _, t in x.at["cases"]:
                if t is not None:
                    yield t


def merge(root: int, functions, native: set, roots: set, small: int) -> Merged:
    """Une a `root` los trozos traducidos que no son entrada, y las entradas pequeñas (hasta `small` líneas)."""
    order, seen = [root], {root}
    i = 0
    while i < len(order):
        for t in tail_targets(functions[order[i]]):
            if t in seen or t not in native or t not in functions:
                continue
            if t in roots and len(functions[t]) > small:
                continue
            if any(x.kind == "odd" for x in functions[t]):
                continue
            seen.add(t)
            order.append(t)
        i += 1
    lines = []
    for f in order:
        tag = f"_{f:x}"
        first = Line(f"T_{f:x}", None, "")
        first.kind = "mark"
        lines.append(first)
        for x in functions[f]:
            y = x.copy()
            y.label = x.label + tag if x.label else None
            at = y.at
            if at.get("to"):
                at["to"] += tag
            if at.get("tail") is not None and at["tail"] in seen:
                at["to"], at["tail"] = f"T_{at['tail']:x}", None
                if y.kind == "tail":
                    y.kind = "goto"
            if y.kind == "switch":
                at["cases"] = [(k, to + tag, None) if to else (k, f"T_{t:x}", None) if t in seen else (k, None, t)
                               for k, to, t in at["cases"]]
            lines.append(y)
        end = Line(None, None, "")
        end.kind = "end"                                    # por si el código llega al final de la función
        lines.append(end)
    return Merged(root, lines, order)


# ---- reescritura de una función ----

def bits_regs(bits: int):
    """(clase, número, partes) de cada registro con alguna parte marcada."""
    n = 0
    while bits:
        lanes = bits & 7
        if lanes:
            yield ("a" if n >= 8 else "d"), n & 7, lanes
        bits >>= 3
        n += 1


def widen(bits: int) -> int:
    """Lo que hay que tener en la variable para poder escribir en R las partes cambiadas `bits`."""
    out = 0
    for kind, n, lanes in bits_regs(bits):
        out |= reg_bit(kind, n, FULL if lanes & HI else (B0 | B1) if lanes & B1 else B0)
    return out


class Rewriter:
    def __init__(self, merged: Merged, entry_flags: dict, const_a5: bool = True):
        self.m = merged
        self.entry_flags = entry_flags
        L = self.lines = merged.lines
        index = {x.label: i for i, x in enumerate(L) if x.label}
        # Si la función no toca A5, vale FF8000: es un número, no un registro que haya que leer (en el PC se comprueba).
        self.const_a5 = const_a5 and not any(re.search(r"\ba5[-+]?=(?!=)", x.body or "") for x in L)
        for i, x in enumerate(L):
            fall = i + 1
            at = x.at
            x.succ = []
            if x.kind in ("plain", "mark", "gate", "call"):
                x.succ = [fall]
            elif x.kind == "goto":
                x.succ = [index[at["to"]]]
            elif x.kind in ("if", "db"):
                x.succ = [fall] + ([index[at["to"]]] if at.get("to") else [])
            elif x.kind == "switch":
                x.succ = [index[to] for _, to, _ in at["cases"] if to]
        reach, todo = {0}, [0]
        while todo:
            for s in L[todo.pop()].succ:
                if s not in reach:
                    reach.add(s)
                    todo.append(s)
        self.reach = reach
        self.pred = collections.defaultdict(list)
        for i in reach:
            for s in L[i].succ:
                self.pred[s].append(i)
        self.index = index
        self.walks = any(x.pc in WALKS for x in L)
        self.prepare()

    # Cada línea da una lista de sentencias; antes de salir (llamar, volver, saltar a otra función) hay que escribir en R.
    def prepare(self):
        self.stmts = {}
        for i in self.reach:
            x = self.lines[i]
            at = x.at
            k = x.kind
            if k == "plain":
                body = x.body
                body = re.sub(r"HOSTREAD\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\);", "", body)
                s = split_statements(body)
            elif k == "call":
                s = ([f"u32 call_target={at['target']};"] if at["target"] else []) + ["u32 call_sp=a7;", "a7-=4;", f"WR32(a7,{at['next']});"]
            elif k == "ret":
                s = ["lift_return_pc=RD32(a7);", "a7+=4;"]
            elif k == "db":
                s = [at["step"]] if at["cond"] == "!0" else []
            elif k == "dtail" or at.get("target"):
                s = [f"u32 call_target={at['target']};"]
            else:
                s = []
            self.stmts[i] = s

    def effects(self, i):
        """(leídas antes de escribirse, escritas, que se quedan como estaban) de la línea entera."""
        ups = writes = 0
        for s in self.stmts[i]:
            r, w, _ = reg_effects(s)
            ups |= r & ~writes
            writes |= w
        if self.const_a5:
            ups &= ~reg_bit("a", 5)
        x = self.lines[i]
        if x.kind == "switch":
            ups |= reg_bit("d", x.at["reg"][1], B0 | B1)
        if x.kind == "db":
            if x.at["cond"] != "!0":
                ups |= reg_bit("d", x.at["reg"][1], B0 | B1)
        return ups, writes

    def run(self) -> str:
        L, reach, order = self.lines, sorted(self.reach), None
        eff = {i: self.effects(i) for i in reach}
        # 1. Qué partes pueden haber cambiado respecto de R al llegar a cada línea.
        dirty = {i: 0 for i in reach}
        out = {}
        for i in reach:
            w = eff[i][1]
            if L[i].kind == "db" and L[i].at["cond"] != "!0":
                w |= reg_bit("d", L[i].at["reg"][1], B0 | B1)
            out[i] = w
        cleans = {i for i in reach if L[i].kind in ("call", "gate")}
        todo = collections.deque(reach)
        while todo:
            i = todo.popleft()
            o = 0 if i in cleans else dirty[i] | out[i]
            for s in L[i].succ:
                if o & ~dirty[s]:
                    dirty[s] |= o
                    todo.append(s)
        flush = {}
        for i in reach:
            k = L[i].kind
            leaves = k in ("call", "gate", "ret", "bare", "dtail", "tail", "end", "odd") or (k in ("if", "db") and L[i].at.get("tail") is not None) \
                or k == "switch"
            flush[i] = (dirty[i] | out[i]) if leaves else 0
        # 2. Qué partes se van a leer después de cada línea.
        live = {i: 0 for i in reach}
        after = {i: 0 for i in reach}
        todo = collections.deque(reversed(reach_list := reach))
        inq = set(reach_list)
        demand = {i: widen(flush[i]) for i in reach}
        while todo:
            i = todo.popleft()
            inq.discard(i)
            o = 0
            for s in L[i].succ:
                o |= live[s]
            after[i] = o
            ups, w = eff[i]
            if i in cleans:                                 # después de una llamada todo se vuelve a leer de R
                n = ups | (demand[i] & ~w)
            else:
                n = ups | ((o | demand[i]) & ~w)
            if n != live[i]:
                live[i] = n
                for p in self.pred[i]:
                    if p not in inq:
                        inq.add(p)
                        todo.append(p)
        # 3. Cuándo se lee cada registro de R: lo más tarde posible, siguiendo desde la entrada y desde cada llamada
        #    mientras el camino no se junte con otro.
        load_before = collections.defaultdict(set)          # antes de la línea
        load_edge = collections.defaultdict(set)            # al saltar de una línea a otra
        load_after = collections.defaultdict(set)           # detrás de la línea (tras una llamada)
        joins = {i for i in reach if len(self.pred[i]) + (i == 0) > 1}

        def regs(bits):
            return {(k, n) for k, n, _ in bits_regs(bits)}

        def go(start, pending):
            stack = [(start, pending)]
            while stack:
                i, pend = stack.pop()
                ups, w = eff[i]
                touch = regs(ups) | regs(demand[i])
                keep = self.keeps_live(i, after[i] | demand[i])
                need = pend & (touch | keep)
                load_before[i] |= need
                pend = pend - need
                if i in cleans:
                    continue
                pend = {r for r in pend if not (reg_bit(*r) & w)}
                step(i, pend, stack)

        def step(i, pend, stack):
            for s in L[i].succ:
                p = pend & regs(live[s])
                if s in joins:
                    if p:
                        load_edge[(i, s)] |= p
                else:
                    stack.append((s, p))

        if 0 in joins:
            load_edge[(-1, 0)] |= regs(live[0])
        else:
            go(0, regs(live[0]))
        for i in sorted(cleans):
            stack = []
            step(i, regs(after[i]), stack)
            for s, p in stack:
                go(s, p)
        self.eff, self.dirty, self.flush, self.live, self.after = eff, dirty, flush, live, after
        self.load_before, self.load_edge, self.joins, self.cleans, self.demand = load_before, load_edge, joins, cleans, demand
        # 4. Banderas vivas dentro de la función unida.
        self.flag_pass()
        # 5. Punteros resueltos.
        self.pointer_pass()
        return self.emit()

    def keeps_live(self, i, live_after):
        """Registros de los que esta línea escribe un pedazo y cuyo resto se lee después: la variable tiene que tenerlo."""
        out = set()
        L = self.stmts[i]
        need = live_after
        for s in reversed(L):
            r, w, k = reg_effects(s)
            for kind, n, lanes in bits_regs(k & need):
                out.add((kind, n))
            need = r | (need & ~w)
        x = self.lines[i]
        if x.kind == "db" and x.at["cond"] != "!0":
            n = int(x.at["reg"][1])
            if live_after & reg_bit("d", n):
                out.add(("d", n))
        return out

    def exit_flags(self, tail):
        return self.entry_flags.get(tail, ALLF)

    def flag_pass(self):
        L = self.lines
        self.flive = {i: 0 for i in self.reach}
        self.fafter = {i: 0 for i in self.reach}
        changed = True
        order = sorted(self.reach, reverse=True)
        while changed:
            changed = False
            for i in order:
                x = L[i]
                k, at = x.kind, x.at
                o = 0
                for s in x.succ:
                    o |= self.flive[s]
                self.fafter[i] = o
                if k == "plain":
                    r, kill = flag_effects(x.body)
                    n = r | (o & ~kill)
                elif k == "call":
                    n = self.exit_flags(at["call"]) if at["call"] is not None else ALLF
                elif k in ("gate", "odd", "dtail", "end", "ret", "bare"):
                    n = ALLF
                else:
                    n = o
                    if k in ("if", "db"):
                        n |= cond_flags(at["cond"])
                    if at.get("tail") is not None:
                        n |= self.exit_flags(at["tail"])
                    if k == "switch":
                        for _, _, t in at["cases"]:
                            if t is not None:
                                n |= self.exit_flags(t)
                if n != self.flive[i]:
                    self.flive[i] = n
                    changed = True

    # ---- punteros ----
    def walk(self, i, valid, emit=False, events=None):
        """Sigue las sentencias de la línea. valid: registros con el puntero resuelto; queda al día. Con emit devuelve
        las sentencias reescritas. events: lista donde apuntar los usos y pérdidas de punteros, en orden."""
        x = self.lines[i]
        out = []
        env = {}                                            # variables de la línea: (registro, distancia al registro)
        S = self.stmts[i]
        lives = [0] * (len(S) + 1)                          # partes vivas después de cada sentencia
        lives[len(S)] = self.demand[i] if i in self.cleans else self.after[i] | self.demand[i]
        for j in range(len(S) - 1, -1, -1):
            r, w, _ = reg_effects(S[j])
            lives[j] = r | (lives[j + 1] & ~w)

        def note(*what):
            if events is not None:
                events.append(what)

        def place(expr):
            """(registro, desplazamiento) si la dirección es un registro (o una copia suya) más una constante."""
            e = strip_parens(expr)
            m = re.fullmatch(r"([A-Za-z_]\w*)(?:\+\((-?\d+)\))?", e)
            if not m:
                return None
            k = int(m[2] or 0)
            if re.fullmatch(r"a[0-7]", m[1]):
                return int(m[1][1]), k
            if m[1] in env:
                n, d = env[m[1]]
                return n, d + k
            return None

        def access(s):
            """Reescribe los accesos a memoria de una sentencia."""
            res, at, pre = [], 0, []
            for m in re.finditer(r"\b(RD|WR)(8|16|32)\(", s):
                if m.start() < at:
                    raise ValueError("accesos anidados: " + s)
                close = matching(s, m.end() - 1)
                args = split_args(s[m.end():close])
                addr, size = args[0], m[2]
                value = args[1] if m[1] == "WR" else None
                if value is not None and re.search(r"\b(RD|WR)(8|16|32)\(", value):
                    value, more = access(value)
                    pre += more
                name = ("MR" if m[1] == "RD" else "MW") + size
                tail = "" if value is None else "," + value
                p = place(addr)
                if p is not None and p[0] == 5 and self.const_a5:
                    new = f"A5{name}({p[1]}{tail})"
                elif p is None or abs(p[1]) > REACH:
                    new = f"{'G' if fixed(addr) is None else 'C'}{name}({addr}{tail})"
                else:
                    n, d = p
                    note("use", n)
                    if n not in valid:
                        pre.append(f"{'QSETS' if n == 7 else 'QSET'}(q{n},a{n});")
                        valid.add(n)
                    new = f"{name}(q{n},{d},a{n}{tail})"
                res.append(s[at:m.start()] + new)
                at = close + 1
            res.append(s[at:])
            return "".join(res), pre

        def lost(n):
            for v in [v for v, (r, _) in env.items() if r == n]:
                env.pop(v)

        for j, s in enumerate(S):
            text, pre = access(s)
            extra = ""
            m = re.match(r"a([0-7])(=|\+=|-=)(.*);$", s, re.S)
            if m:
                n, op, rhs = int(m[1]), m[2], m[3]
                c = src = None
                if op != "=":
                    if re.fullmatch(r"\d+", rhs):
                        c = int(rhs) * (1 if op == "+=" else -1)
                else:
                    p = place(rhs)
                    if p is not None and p[0] == n:
                        c = p[1]
                    elif p is not None and p[0] not in (5, 7) and n != 7:
                        src = p
                if c is not None and abs(c) <= REACH:       # se mueve un poco: el puntero, con él
                    for v, (r, d) in env.items():
                        if r == n:
                            env[v] = (n, d - c)
                    if n in valid and c:
                        extra = f"QADD(q{n},{c});"
                elif src is not None and abs(src[1]) <= REACH and src[0] in valid:
                    lost(n)
                    note("copy", n, src[0])
                    extra = f"QCOPY(q{n},q{src[0]},{src[1]});"
                    valid.add(n)
                else:
                    lost(n)
                    note("copy", n, src[0]) if src is not None and abs(src[1]) <= REACH else note("kill", n)
                    valid.discard(n)
            else:
                m = re.match(r"u32 p=(.*?),b=(.*?);$", s)
                if m:
                    found = [(v, place(e)) for v, e in (("p", m[1]), ("b", m[2]))]
                else:
                    m = re.match(r"(?:u32 )?([a-z]\w*)(=|\+=|-=)([^;]*);$", s)
                    found = []
                    if m and not RE_REG.fullmatch(m[1]) and m[1][0] != "f":
                        if m[2] == "=":
                            found = [(m[1], place(m[3]))]
                        elif m[1] in env and re.fullmatch(r"\d+", m[3]):
                            n, d = env[m[1]]
                            found = [(m[1], (n, d + int(m[3]) * (1 if m[2] == "+=" else -1)))]
                        else:
                            found = [(m[1], None)]
                for v, p in found:
                    env.pop(v, None)
                    if p is not None:
                        env[v] = p
            if "IOW" in s:                                  # puede cambiar el banco de objetos, y con él una página
                note("clear")
                valid.clear()
            if not emit:
                continue
            m = RE_PART.match(text)
            if m:
                n = int(m[1])
                lanes = B0 | B1 if m[2] == "0xffff0000u" else B0
                if not (lives[j + 1] >> (3 * n)) & FULL & ~lanes:
                    text = f"d{n}=" + text[m.end():]        # nadie va a leer el resto: no hace falta conservarlo
            if self.const_a5:
                text = re.sub(r"\ba5\b", "A5", text)
            out += pre + [text] + ([extra] if extra else [])
        if i in self.cleans:
            note("clear")
            valid.clear()
        return out

    def pointer_pass(self):
        """Dónde vale cada puntero al llegar a cada línea, y en qué pasos de una línea a otra hay que calcularlo para que
        valga (antes de un bucle, por ejemplo)."""
        L, reach = self.lines, sorted(self.reach)
        events = {}
        for i in reach:
            events[i] = []
            self.walk(i, set(), events=events[i])
        want = {i: frozenset() for i in reach}              # punteros que se usarán antes de perderse
        todo = collections.deque(reversed(reach))
        inq = set(reach)
        while todo:
            i = todo.popleft()
            inq.discard(i)
            w = set()
            for s in L[i].succ:
                w |= want[s]
            for e in reversed(events[i]):
                if e[0] == "use":
                    w.add(e[1])
                elif e[0] == "kill":
                    w.discard(e[1])
                elif e[0] == "clear":
                    w.clear()
                elif e[1] in w:
                    w.discard(e[1])
                    w.add(e[2])
            if w != want[i]:
                want[i] = frozenset(w)
                for p in self.pred[i]:
                    if p not in inq:
                        inq.add(p)
                        todo.append(p)
        rank = {i: k for k, i in enumerate(reach)}

        def after(i, v):
            v = set(v)
            for e in events[i]:
                if e[0] == "use":
                    v.add(e[1])
                elif e[0] == "kill":
                    v.discard(e[1])
                elif e[0] == "clear":
                    v.clear()
                elif e[2] in v:
                    v.add(e[1])
                else:
                    v.discard(e[1])
            return v

        valid = {i: {n for n in want[i] if n == 7 or not self.walks} if i in self.joins else None for i in reach}
        changed = True
        while changed:
            changed = False
            for i in reach:                                 # las que no son unión dependen de una sola anterior
                if i not in self.joins:
                    valid[i] = None
            pending = [i for i in reach if i in self.joins or i == 0]
            if 0 not in self.joins:
                valid[0] = set()
            out = {}
            while pending:
                i = pending.pop()
                out[i] = after(i, valid[i])
                for s in L[i].succ:
                    if s not in self.joins and valid[s] is None:
                        valid[s] = out[i] & want[s]
                        pending.append(s)
            for j in self.joins:
                if j not in self.reach:
                    continue
                edges = [out[p] for p in self.pred[j]] + ([set()] if j == 0 else [])
                loop = any(rank[p] >= rank[j] for p in self.pred[j])
                for n in list(valid[j]):
                    without = sum(n not in e for e in edges)
                    if without == len(edges) or without > 2 and not loop:
                        valid[j].discard(n)
                        changed = True
        self.valid = valid
        self.set_edge = collections.defaultdict(set)
        for j in self.joins:
            for p in self.pred[j]:
                self.set_edge[(p, j)] |= valid[j] - out[p]
            if j == 0:
                self.set_edge[(-1, 0)] |= valid[j]

    # ---- texto ----
    def loads(self, regs):
        return "".join(f"{k}{n}=R->{k}[{n}];" for k, n in sorted(regs))

    def stores(self, bits):
        out = ""
        for k, n, lanes in bits_regs(bits):
            out += (f"R->{k}[{n}]={k}{n};" if lanes & HI else f"SDW({n},d{n});" if lanes & B1 else f"SDB({n},d{n});")
        return out

    def flags_out(self, bits):
        dead = ALLF & ~bits
        return "".join(f"R->cc{f}=f{f};" for j, f in enumerate(FLAGS) if bits >> j & 1) + (f"CCDEAD({dead});" if dead else "")

    def flags_in(self, bits):
        return "".join(f"f{f}=CCGET(R->cc{f});" for j, f in enumerate(FLAGS) if bits >> j & 1)

    def emit(self):
        L = self.lines
        out = []
        used = {0}
        targets = set()
        for i in self.reach:
            for s in L[i].succ:
                if s != i + 1 or L[i].kind in ("if", "db", "switch"):
                    targets.add(s)

        def edge(i, s):
            """Lo que hay que leer de R al pasar de una línea a otra."""
            return self.loads(self.load_edge.get((i, s), ())) + "".join(
                f"{'QSETS' if n == 7 else 'QSET'}(q{n},a{n});" for n in sorted(self.set_edge.get((i, s), ())))

        def leave(i, tail):
            return self.stores(self.flush[i]) + self.flags_out(self.exit_flags(tail)) + f"f_{tail:x}();return;"

        body = []
        head = edge(-1, 0)
        for i in sorted(self.reach):
            x = L[i]
            k, at = x.kind, x.at
            t = ""
            if x.label and i in targets:
                t += f"{x.label}:;"
            if x.pc is not None:
                t += f"P(0x{x.pc:x}u);"
            if self.load_before.get(i):
                t += self.loads(self.load_before[i])
            s = self.walk(i, set(self.valid[i]), emit=True)
            text = "".join(s)
            nxt = i + 1
            falls = nxt in x.succ
            if k == "plain":
                t += "{" + text + "}" if text else ""
            elif k == "goto":
                to = x.succ[0]
                e = edge(i, to)
                t += e + (f"goto {at['to']};" if to != nxt or nxt not in self.reach else "")
                falls = False
            elif k == "if":
                if at.get("to"):
                    e = edge(i, x.succ[1])
                    t += f"if({at['cond']})" + (f"{{{e}goto {at['to']};}}" if e else f"goto {at['to']};")
                else:
                    t += f"if({at['cond']}){{{leave(i, at['tail'])}}}"
            elif k == "tail":
                t += "{" + leave(i, at["tail"]) + "}"
            elif k == "switch":
                n = at["reg"][1]
                t += f"switch((s16){at['reg']}){{"
                groups = collections.OrderedDict()
                for key, to, tail in at["cases"]:
                    groups.setdefault((to, tail), []).append(key)
                for (to, tail), keys in groups.items():
                    t += "".join(f"case {key}:" for key in keys)
                    t += (edge(i, self.index[to]) + f"goto {to};") if to else leave(i, tail)
                t += f"default:{self.stores(self.flush[i])}BADJUMP({at['bad']});return;}}"
            elif k == "db":
                n = int(at["reg"][1])
                alive = ((self.after[i] | self.demand[i]) >> (3 * n)) & HI
                if at["cond"] == "!0":
                    t += "{" + text + "}"
                    cond = f"(u16)d{n}!=0xffff"
                else:
                    step = f"d{n}=(d{n}&0xffff0000u)|(u16)(d{n}-1)" if alive else f"d{n}=(u16)(d{n}-1)"
                    cond = f"{at['cond']}&&({step},(u16)d{n}!=0xffff)"
                if at.get("to"):
                    e = edge(i, x.succ[1])
                    t += f"if({cond})" + (f"{{{e}goto {at['to']};}}" if e else f"goto {at['to']};")
                else:
                    t += f"if({cond}){{{leave(i, at['tail'])}}}"
            elif k == "call":
                go = f"f_{at['call']:x}();" if at["call"] is not None else "DISPATCH(call_target);"
                need = self.exit_flags(at["call"]) if at["call"] is not None else ALLF
                t += ("{" + text + self.stores(self.flush[i]) + self.flags_out(need) + go
                      + f"if(lift_return_pc!={at['next']}&&lift_ret(call_sp,{at['next']}))return;"
                      + self.flags_in(self.fafter[i]) + "}")
            elif k == "gate":
                t += "{" + text + self.stores(self.flush[i]) + self.flags_out(ALLF) + at["what"] + ";" + self.flags_in(self.fafter[i]) + "}"
            elif k == "ret":
                t += "{" + text + self.stores(self.flush[i]) + self.flags_out(ALLF) + "return;}"
            elif k == "bare":
                t += "{" + self.stores(self.flush[i]) + self.flags_out(ALLF) + "return;}"
            elif k == "dtail":
                t += "{" + text + self.stores(self.flush[i]) + self.flags_out(ALLF) + "DISPATCH(call_target);return;}"
            elif k == "end":
                t += "{" + self.stores(self.flush[i]) + "return;}"
            elif k == "odd":
                raise ValueError(f"f_{self.m.root:x}: forma desconocida: {x.body}")
            if falls:
                t += edge(i, nxt)
                if nxt not in self.reach:
                    raise ValueError("la línea siguiente no se alcanza")
            if t:
                body.append(t)
        text = head + self.flags_in(self.flive[0]) + "\n" + "\n".join(body)
        names = sorted({f"{k}{n}" for k, n in RE_REG.findall(text)})
        ptrs = sorted(set(re.findall(r"\bq[0-7]\b", text)))
        decl = ""
        if names:
            decl += "u32 " + ",".join(names) + ";"
        if ptrs:
            decl += "".join(f"QP {p};" for p in ptrs)
        decl += "int fz=0,fn=0,fc=0,fv=0,fx=0;"
        return f"void f_{self.m.root:x}(void){{{decl}{text}\n}}\n"


def strip_parens(e: str) -> str:
    while e.startswith("(") and e.endswith(")") and matching(e, 0) == len(e) - 1:
        e = e[1:-1]
    return e


def matching(s: str, i: int) -> int:
    """Dónde se cierra el paréntesis que se abre en i."""
    d = 0
    for j in range(i, len(s)):
        if s[j] == "(":
            d += 1
        elif s[j] == ")":
            d -= 1
            if not d:
                return j
    raise ValueError("paréntesis sin cerrar: " + s)


def split_args(s: str) -> list[str]:
    out, d, start = [], 0, 0
    for j, c in enumerate(s):
        if c == "(":
            d += 1
        elif c == ")":
            d -= 1
        elif c == "," and not d:
            out.append(s[start:j])
            start = j + 1
    out.append(s[start:])
    return out


def fixed(addr: str):
    m = re.fullmatch(r"\(*0x([0-9a-f]+)u\)*", addr)
    return int(m[1], 16) if m else None


def build(text: str, native: set, roots: set, small: int = 6, spare: int = 60, kernel=frozenset()):
    """(bloques reescritos, información, uniones). text: el C traducido entero. native: las funciones que van traducidas.
    roots: a cuáles se puede entrar desde fuera (por el despachador o por su nombre). small: una entrada de hasta
    tantas líneas se copia allí desde donde se salta a ella. spare: un trozo compartido por varias entradas se copia en
    cada una solo si no pasa de tantas líneas de más; si pasa, queda como función. kernel: las que hace el planificador
    nativo, que nunca se ejecutan como código traducido."""
    functions = {f: lines for f, lines in parse(text).items() if f not in kernel}
    entry = flag_liveness(functions)
    native = {f for f in native if f in functions}
    roots = {f for f in roots if f in native}
    while True:                                             # a lo que se llama por su nombre hay que poder llamarlo
        merged = {r: merge(r, functions, native, roots, small) for r in sorted(roots)}
        called = set()
        for m in merged.values():
            called.update(x.at["call"] for x in m.lines if x.kind == "call")
            called.update(tail_targets(m.lines))
        called = (called & native) - roots
        if not called:
            copies = collections.Counter(p for m in merged.values() for p in m.parts)
            extra = {p: (n - 1) * len(functions[p]) for p, n in copies.items() if n > 1 and p not in roots}
            most = max(extra.values(), default=0)
            if most <= spare:
                break
            called = {p for p, n in extra.items() if n > max(spare, most // 2)}
        roots |= called
    blocks = [(r, Rewriter(merged[r], entry).run()) for r in sorted(merged)]
    used = {p for m in merged.values() for p in m.parts}
    info = dict(entradas=len(roots), traducidas=len(used), sin_usar=len(native - used), lineas=sum(len(m.lines) for m in merged.values()),
                trozos_unidos=sum(len(m.parts) for m in merged.values()))
    return blocks, info, merged


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", default="f2-5")
    ap.add_argument("--native", required=True)
    ap.add_argument("--roots", required=True)
    ap.add_argument("--small", type=int, default=6)
    ap.add_argument("--spare", type=int, default=60)
    ap.add_argument("--out", type=pathlib.Path, help="escribir aquí el C reescrito, sin cabecera")
    ap.add_argument("--show", action="append", default=[])
    a = ap.parse_args(argv)
    read = lambda p: {int(w, 16) for l in pathlib.Path(p).read_text().splitlines() for w in l.split("#")[0].split()[:1]}
    text = (ROOT / "work" / "lift" / f"{a.map}-host" / "lifted_mem.c").read_text()
    sys.path.insert(0, str(ROOT / "tools"))
    import build_host
    blocks, info, _ = build(text, read(a.native), read(a.roots), a.small, a.spare, build_host.NATIVE)
    print(json.dumps(info, ensure_ascii=False))
    if a.out:
        a.out.write_text("".join(t for _, t in blocks), newline="\n")
    for r, t in blocks:
        if f"{r:x}" in a.show:
            print(t)
    return 0


if __name__ == "__main__":
    sys.exit(main())
