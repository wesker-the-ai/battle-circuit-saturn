#!/usr/bin/env python
"""Recursive-descent code map of the private decrypted avspu program, plus style census.

usage: learn_cfg68k.py build     writes E:/AvP/learning/cfg.json (ROM-derived, stays on this PC)
       learn_cfg68k.py style     compiled-C versus hand-assembly census over reachable code
Roots: reset/IRQ/trap vectors, plus any extra roots listed in E:/AvP/learning/roots.txt.
Follows branches, calls, and pc-relative jump tables. Dispatch through RAM or through object
fields cannot be followed, so reachable is a lower bound; unresolved sites are counted.
"""
import collections
import json
import os
import pathlib
import re
import struct
import sys

import capstone

DEPS = pathlib.Path(os.environ.get(
    "AVP_DEPS", r"C:\Game Dev\BrooklynBangoutX\AvPSaturnCapabilityTest-playable-loop-pivot\.deps"))
BASE = DEPS / "mame" / "actorprobe"
OP = pathlib.Path(os.environ["BC_OPCODES"]).read_bytes()      # vista de codigo, descifrada
PR = pathlib.Path(os.environ["BC_PROGRAM"]).read_bytes()      # vista de datos
MASKB = pathlib.Path(os.environ["BC_CODEMASK"]).read_bytes() if os.environ.get("BC_CODEMASK") else None
_INSN = {}
OUT = pathlib.Path(os.environ.get("LEARN_OUT", r"E:\AvP\learning"))
MD = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_M68K_000 | capstone.CS_MODE_BIG_ENDIAN)
ROM_END = len(OP)
CODE_END = int(os.environ.get("BC_CODE_END", "200000"), 16)
COND = {"beq", "bne", "bcc", "bcs", "bhi", "bls", "bge", "blt", "bgt", "ble", "bpl", "bmi", "bvc", "bvs",
        "bhs", "blo"}


def _ea_ext(mode, reg, imm):
    """Bytes de palabras de extension de un operando; imm = lo que ocupa un inmediato en esa instruccion."""
    if mode in (5, 6):
        return 2
    if mode == 7:
        return {0: 2, 1: 4, 2: 2, 3: 2, 4: imm}.get(reg, 0)
    return 0


def brief_ok(a):
    """68000: la palabra de extension de un operando indexado es breve y lleva los bits 10-8 a cero.
    Con escala o en formato completo es una forma de 68020: ningun ensamblador de 68000 la emite."""
    w = be16(a)
    line, mode, reg = w >> 12, (w >> 3) & 7, w & 7
    if line in (1, 2, 3):                                   # move: origen y luego destino
        eas = [(mode, reg, 2), ((w >> 6) & 7, (w >> 9) & 7, 2 + _ea_ext(mode, reg, 4 if line == 2 else 2))]
    elif line == 0:
        if w & 0x100:                                       # operacion de bit con registro, o movep
            pre = 0
        elif (w >> 9) & 7 == 4:                             # operacion de bit con numero inmediato
            pre = 2
        else:                                               # ori andi subi addi eori cmpi
            pre = 4 if (w >> 6) & 3 == 2 else 2
        eas = [(mode, reg, 2 + pre)]
    elif line == 4:
        if (w & 0xffc0) == 0x4e40:                          # trap link unlk move-usp reset nop stop rte rts trapv rtr
            eas = []
        elif (w & 0xfb80) == 0x4880 and mode != 0:          # movem: la mascara de registros va delante
            eas = [(mode, reg, 4)]
        else:
            eas = [(mode, reg, 2)]
    elif line in (6, 7, 10, 15):
        eas = []
    elif line == 14:                                        # desplazamientos: solo la forma de memoria lleva operando
        eas = [(mode, reg, 2)] if (w & 0xc0) == 0xc0 else []
    else:
        eas = [(mode, reg, 2)]
    for mode, reg, off in eas:
        if (mode == 6 or (mode == 7 and reg == 3)) and a + off + 2 <= ROM_END and be16(a + off) & 0x0700:
            return False
    return True


def _hex_tokens(name):
    """Tokens hexadecimales de un archivo junto al mapeador; # abre un comentario hasta el fin de la linea."""
    p = pathlib.Path(__file__).parent / name
    if not p.exists():
        return []
    return [[int(x, 16) for x in line.split("#")[0].split()] for line in p.read_text(encoding="utf-8").splitlines()]


# Fiabilidad de cada clase de raiz candidata (menor = mas fiable).
RANK = {"scan_abs": 1, "scan_bsr": 2, "auto": 3, "scan_table_op": 4, "scan_table_pr": 5}


class _Layer:
    """Capa de prueba sobre un dict o un set: lo nuevo va a la capa hasta que se confirma (commit) o se tira."""

    def __init__(self, base):
        self.base, self.top, self.zero = base, {}, None

    def __contains__(self, k):
        return k in self.top or k in self.base

    def __getitem__(self, k):
        if k in self.top:
            return self.top[k]
        if k in self.base:
            return self.base[k]
        if self.zero is not None:
            return self.zero
        raise KeyError(k)

    def __setitem__(self, k, v):
        self.top[k] = v

    def get(self, k, default=None):
        return self[k] if k in self else default

    def setdefault(self, k, v):
        if k not in self:
            self.top[k] = v
        return self[k]

    def add(self, k):
        self.top[k] = True

    def update(self, ks):
        for k in ks:
            self.top[k] = True

    def commit(self):
        if isinstance(self.base, set):
            self.base.update(self.top)
        else:
            for k, v in self.top.items():
                self.base[k] = v


# overlaps.txt: instrucciones que empiezan dentro de otra y aun asi se ejecutan en MAME (solapes verdaderos).
OVERLAPS = {x for row in _hex_tokens("overlaps.txt") for x in row}
# targets.txt: "sitio destino" de saltos calculados vistos en MAME.
TARGETS = {}
for _row in _hex_tokens("targets.txt"):
    if len(_row) >= 2:
        TARGETS.setdefault(_row[0], set()).add(_row[1])


def insn(a):
    if a < 0 or a + 2 > ROM_END or a & 1:
        return None
    if a in _INSN:
        return _INSN[a]
    r = None
    for i in MD.disasm(OP[a:a + 12], a, 1):
        # CPS-2: solo se ejecuta lo que el ROM guarda cifrado; el resto, leido como codigo, es ruido
        if (MASKB is None or all(MASKB[k >> 1] == 1 for k in range(a, a + i.size, 2))) and brief_ok(a):
            r = i
    _INSN[a] = r
    return r


def be16(a):
    return struct.unpack(">H", OP[a:a + 2])[0]


def sbe16(a):
    return struct.unpack(">h", OP[a:a + 2])[0]


def hexval(s):
    m = re.search(r"\$([0-9a-f]+)", s)
    return int(m.group(1), 16) if m else None


def base(m):
    return m.split(".")[0]


def plausible(a):
    i = insn(a)
    return i is not None


def table_offsets(t, limit=256):
    """Word-offset table relative to its own start. Ends at the lowest target or a bad entry."""
    out, low = [], ROM_END
    p = t
    while p < low and len(out) < limit:
        v = sbe16(p)
        tgt = t + v
        if v == 0 and p == t:          # index 0 unused (guarded by the caller): the table still follows
            p += 2
            continue
        if v == 0 or tgt & 1 or tgt < 0x400 or tgt >= ROM_END or not plausible(tgt):
            break
        out.append(tgt)
        if v > 0:                      # a backward target is legal and says nothing about where the table ends
            low = min(low, tgt)
        p += 2
    return out


def table_longs(t, limit=256):
    out, p = [], t
    while len(out) < limit:
        v = struct.unpack(">I", OP[p:p + 4])[0]
        if v == 0 or v & 1 or v >= ROM_END or not plausible(v):
            break
        out.append(v)
        p += 4
    return out


def vectors():
    roots = {}
    for n in [1, 2, 3, 4, 5, 6, 7, 8, 9] + list(range(24, 32)) + list(range(32, 48)):
        v = struct.unpack(">I", PR[n * 4:n * 4 + 4])[0]
        if 0 < v < ROM_END and not v & 1:
            roots[v] = f"vec{n}"
    return roots


def validates(a, cap=500):
    """Linear decode from a must reach a terminator with no undecodable word."""
    n = 0
    while n < cap:
        i = insn(a)
        if i is None or i.mnemonic.startswith("dc."):
            return False
        if base(i.mnemonic) in ("rts", "rte", "rtr", "bra", "jmp"):
            return True
        a += i.size
        n += 1
    return False


def walk(root, seen_i, interior):
    """Direct flow only from root. Returns its instruction map, or None if it collides with accepted code."""
    out = {}
    work = [root]
    while work:
        a = work.pop()
        while a not in out and a not in seen_i:
            if a in interior and a not in OVERLAPS:
                return None
            i = insn(a)
            if i is None or i.mnemonic.startswith("dc."):
                return None
            for k in range(a + 2, a + i.size, 2):
                if k in seen_i and k not in OVERLAPS and a not in OVERLAPS:
                    return None
            out[a] = i.size
            m = base(i.mnemonic)
            ops = i.op_str
            if m in ("bra", "bsr") or m in COND or m.startswith("db"):
                t = hexval(ops.split(",")[-1])
                if t is not None:
                    work.append(t)
            elif m in ("jsr", "jmp") and re.fullmatch(r"\$[0-9a-f]+(\.[lw]|\(pc\))?", ops.strip()):
                work.append(hexval(ops))
            if m in ("bra", "jmp", "rts", "rte", "rtr", "stop", "illegal"):
                break
            a += i.size
    return out


def filter_roots(certain, scanned):
    """Boundary rule: a scanned root must not overlap code already accepted. A bad split never joins the target list."""
    seen_i, interior = {}, set()
    def accept(w):
        for a, n in w.items():
            seen_i[a] = n
            if a in OVERLAPS:
                continue
            for k in range(a + 2, a + n, 2):
                interior.add(k)
    for r in certain:
        w = walk(r, seen_i, interior)
        if w:
            accept(w)
    kept, dropped = {}, 0
    order = sorted(scanned, key=lambda r: (0 if "abs" in scanned[r] else 1 if "bsr" in scanned[r] else 2, r))
    for r in order:
        w = walk(r, seen_i, interior)
        if w is None:
            dropped += 1
            continue
        accept(w)
        kept[r] = scanned[r]
    print(f"scan roots kept {len(kept)}, dropped for overlap {dropped}")
    return kept


def scan_roots():
    """Raw scan of the encrypted-region opcode image for call/jump absolutes and pointer tables.
    Accepts a target only if linear decode from it terminates cleanly. Tier: scan, not proof."""
    roots = {}
    for p in range(0, CODE_END - 6, 2):
        w = be16(p)
        if w in (0x4eb9, 0x4ef9):
            v = struct.unpack(">I", OP[p + 2:p + 6])[0]
            if 0x400 <= v < CODE_END and not v & 1 and validates(v):
                roots[v] = "scan_abs"
        if w in (0x6100,):
            v = p + 2 + sbe16(p + 2)
            if 0x400 <= v < CODE_END and not v & 1 and validates(v) and validates(p + 4):
                roots[v] = "scan_bsr"
    # long pointer tables of 3+ code targets, in either image
    for img, name in ((OP, "op"), (PR, "pr")):
        p = 0x400
        while p < ROM_END - 12:
            run = []
            q = p
            while q < ROM_END - 4:
                v = struct.unpack(">I", img[q:q + 4])[0]
                if MASKB is not None and ((MASKB[q >> 1] == 1) != (name == "op") or (MASKB[(q + 2) >> 1] == 1) != (name == "op")):
                    break          # una tabla se lee por la vista en la que esta guardada
                if not (0x400 <= v < CODE_END) or v & 1 or not validates(v):
                    break
                run.append(v)
                q += 4
            if len(run) >= 3:
                for v in run:
                    roots[v] = "scan_table_" + name
                p = q
            else:
                p += 2
    return roots


def build(depth=0):
    roots = vectors()
    auto = set()
    if (OUT / "roots_auto.txt").exists() and depth:
        auto = {int(x, 16) for x in (OUT / "roots_auto.txt").read_text().split()}
    # Task entries in code are found as lea/move pointers; add immediates that look like code on demand
    extra = pathlib.Path(__file__).parent / "roots.txt"
    if extra.exists():
        for line in extra.read_text().split():
            roots[int(line, 16)] = "extra"
    # Niveles de evidencia. Seguras (0): vectores y raices de roots.txt, puestas a mano o vistas ejecutandose
    # en MAME. Candidatas (1): barrido del ROM y punteros que parecen codigo. Lo seguro se recorre entero
    # antes que cualquier candidata, y ninguna instruccion puede pisar otra ya aceptada. Las candidatas
    # entran de una en una, de la clase mas fiable a la menos fiable, y cada una entra entera o no entra:
    # si algo de lo que alcanza pisa codigo aceptado o no se descodifica, se descarta todo lo suyo.
    certain = list(roots)
    cand = scan_roots() if os.environ.get("BC_SCAN") == "1" else {}
    for v in auto:
        cand.setdefault(v, "auto")
    for v in certain:
        cand.pop(v, None)
    order = sorted(cand, key=lambda r: (RANK.get(cand[r], 9), r))
    kept, dropped = {}, []
    interior, tier_of, problems = set(), {}, []
    func_entries = set(roots)
    seen = {}
    unresolved = collections.Counter()
    unresolved_sites = []
    tables = {}
    code_tables = set()
    leas = {}
    for tier, work in [(0, list(certain))] + [(1, [r]) for r in order]:
        mark, mark_sites = len(problems), len(unresolved_sites)
        if tier:
            root = work[0]
            if root in interior:
                dropped.append(dict(root=root, kind=cand[root], why="inside"))
                continue
            if root in seen:
                kept[root] = cand[root]
                func_entries.add(root)
                continue
            base_ = (seen, interior, tier_of, func_entries, tables, code_tables, leas, unresolved)
            seen, interior, tier_of, func_entries, tables, code_tables, leas, unresolved = (_Layer(x) for x in base_)
            unresolved.zero = 0
        while work and not (tier and len(problems) > mark):
            a = work.pop()
            prev = []
            while a not in seen:
                i = insn(a)
                if i is None:
                    unresolved["undecodable" if tier == 0 else "candidate_undecodable"] += 1
                    problems.append(dict(address=a, kind="undecodable", tier=tier, after=prev[-1].address if prev else None))
                    break
                if a not in OVERLAPS and (a in interior or any(k in seen and k not in OVERLAPS for k in range(a + 2, a + i.size, 2))):
                    unresolved["overlap" if tier == 0 else "candidate_overlap"] += 1
                    problems.append(dict(address=a, kind="overlap", tier=tier, after=prev[-1].address if prev else None))
                    break
                m, ops = base(i.mnemonic), i.op_str
                seen[a] = i.size
                tier_of[a] = tier
                if a not in OVERLAPS:
                    interior.update(range(a + 2, a + i.size, 2))
                nxt = a + i.size
                stop = False
                if m in ("bra", "bsr", "jsr", "jmp") or m in COND or m.startswith("db"):
                    pcidx = re.search(r"\$([0-9a-f]+)\(pc,\s*([ad]\d)", ops)
                    target = None
                    if m in ("bra", "bsr") or m in COND or m.startswith("db"):
                        target = hexval(ops.split(",")[-1])
                    elif re.fullmatch(r"\$[0-9a-f]+(\.[lw])?", ops.strip()):
                        target = hexval(ops)
                    elif re.fullmatch(r"\$[0-9a-f]+\(pc\)", ops.strip()):
                        target = hexval(ops)
                    if target is not None:
                        work.append(target)
                        if m in ("bsr", "jsr", "jmp"):
                            func_entries.add(target)
                    elif pcidx:
                        t = int(pcidx.group(1), 16)
                        pr = prev[-1] if prev else None
                        if pr is not None and f"${t:x}(pc" in pr.op_str and pr.mnemonic.startswith("move.w"):
                            tg = table_offsets(t)      # move.w T(pc,dn),dm; jmp T(pc,dm)
                        else:
                            tg = table_code(a, i.size, t)   # tabla hecha de instrucciones: cada entrada es codigo
                            code_tables.add(t)
                        tg = tg + [x for x in sorted(TARGETS.get(a, ())) if x not in tg]   # destinos vistos en MAME
                        if tg:
                            tables[t] = tables.get(t, []) + [x for x in tg if x not in tables.get(t, [])]
                            work.extend(tg)
                            func_entries.update(tg) if m == "jsr" else None
                        else:
                            unresolved["pc_table_empty"] += 1
                            problems.append(dict(address=a, kind="pc_table_empty", tier=tier, mnemonic=i.mnemonic, operands=ops))
                    else:
                        r = table_from_prev(prev, ops)
                        if r:
                            tables[r[0]] = r[1]
                            work.extend(r[1])
                            func_entries.update(r[1])
                        else:
                            unresolved[f"{m}_indirect"] += 1
                            unresolved_sites.append(dict(address=a, mnemonic=i.mnemonic, operands=ops, tier=tier))
                    if m in ("bra", "jmp"):
                        stop = True
                elif m in ("rts", "rte", "rtr", "stop", "illegal"):
                    stop = True
                elif False: # AvP-specific task-exit trap assumption disabled
                    stop = True          # task exit traps do not return
                # code pointers loaded into registers (task entries, callbacks)
                if m in ("lea", "move", "movea", "pea"):
                    v = hexval(ops.split(",")[0])
                    if v is not None and "#" in ops.split(",")[0] and 0x400 <= v < ROM_END and not v & 1 and i.size >= 6:
                        leas[v] = a
                    if m == "pea" and v is not None and "(pc)" in ops and 0x400 <= v < ROM_END and not v & 1:
                        work.append(v)
                        func_entries.add(v)
                    if m == "lea" and v is not None and 0x400 <= v < ROM_END:
                        leas.setdefault(v, a)
                prev.append(i)
                prev = prev[-4:]
                if stop:
                    break
                a = nxt
        if tier:
            layers = (seen, interior, tier_of, func_entries, tables, code_tables, leas, unresolved)
            seen, interior, tier_of, func_entries, tables, code_tables, leas, unresolved = base_
            if len(problems) > mark:
                dropped.append(dict(root=root, kind=cand[root], why=problems[mark]["kind"], at=problems[mark]["address"]))
                del problems[mark:]
                del unresolved_sites[mark_sites:]
            else:
                for layer in layers:
                    layer.commit()
                kept[root] = cand[root]
                func_entries.add(root)
    roots.update(kept)
    print(f"scan roots kept {len(kept)}, dropped for overlap {len(dropped)}")
    # Second and later passes: follow validated immediate/lea code pointers, as scan tier
    followed = [v for v in leas if v not in seen and validates(v)]
    if set(followed) - auto and depth < 12 and os.environ.get("BC_FOLLOW_POINTERS") == "1":
        (OUT / "roots_auto.txt").write_text(" ".join(f"{v:x}" for v in sorted(set(followed) | auto)))
        return build(depth + 1)
    # Ultima entrada de una tabla de instrucciones: lo que sigue a la ultima ranura, si el mapa ya lo tiene como codigo.
    table_tails = []
    for t, (e, site) in sorted(TABLE_TAIL.items()):
        if t in tables and e in seen and e not in tables[t]:
            tables[t].append(e)
            table_tails.append(e)
            if base(insn(site).mnemonic) == "jsr":
                func_entries.add(e)
    insns = sum(1 for _ in seen)
    size = sum(seen.values())
    print(f"reachable: {insns} instructions, {size} bytes; functions {len(func_entries)}; tables {len(tables)}")
    print("unresolved:", dict(unresolved))
    print(f"immediate/lea ROM pointers not yet followed: {sum(1 for v in leas if v not in seen)}")
    json.dump(dict(unresolved_sites=unresolved_sites, problems=problems, unresolved=dict(unresolved),
                   candidate_only=sorted(k for k, t in tier_of.items() if t), code_tables=sorted(code_tables),
                   overlaps=sorted(k for k in OVERLAPS if k in seen), dropped_roots=dropped, table_tails=table_tails, roots={f"{k:x}": v for k, v in roots.items()}, seen={f"{k:x}": v for k, v in seen.items()}, funcs=sorted(func_entries),
                   tables={f"{k:x}": v for k, v in tables.items()},
                   leas={f"{k:x}": v for k, v in leas.items()}),
              open(OUT / "cfg.json", "w"))


TABLE_TAIL = {}


def table_code(a, size, t, limit=512):
    """jmp|jsr T(pc,dn.w) sobre una tabla hecha de instrucciones: cada entrada T+4k es codigo (bra.w, jmp abs.w,
    rts). Devuelve las direcciones de las entradas. La tabla acaba al llegar al destino mas bajo de sus saltos o en
    la primera ranura que no es un salto; la ultima ranura puede ser corta (bra.s, rts o nop pegados a ese destino)
    o larga (jmp abs.l). Lo que sigue a la ultima ranura de cuatro bytes es la ultima entrada: el juego entra ahi
    con el indice siguiente (visto en MAME en 17662, 1bafa, 7f518...). Si es el destino mas bajo es codigo seguro y
    se anade ya; si no, queda apuntado en TABLE_TAIL y solo se anade al final si el mapa lo tiene como codigo."""
    out, low, closed = [], ROM_END, False
    p = t + 4 if a < t < a + size else t          # T dentro del propio salto: el indice 0 no se usa
    while len(out) < limit and p < low and p + 4 <= ROM_END:
        if insn(p) is None:
            break
        w0, w1 = be16(p), be16(p + 2)
        if w0 == 0x6000 and not w1 & 1:                                  # bra.w
            tgt = p + 2 + sbe16(p + 2)
            if tgt > p:
                low = min(low, tgt)
            step = 4
        elif w0 == 0x4ef8 and not w1 & 1:                                # jmp abs.w
            step = 4
        elif w0 == 0x4ef9 and p + 6 <= min(low, ROM_END) and not be16(p + 4) & 1 and (w1 << 16 | be16(p + 4)) < ROM_END \
                and insn(w1 << 16 | be16(p + 4)) is not None:            # jmp abs.l: ultima ranura, larga
            step = 6
        elif w0 >> 8 == 0x60 and w0 & 0xff not in (0, 0xff) and not w0 & 1:   # bra.s
            tgt = p + 2 + ((w0 & 0xff) ^ 0x80) - 0x80
            if tgt > p:
                low = min(low, tgt)
            step = 4 if w1 == 0x4e71 and p + 2 < low else 2
        elif w0 in (0x4e75, 0x4e71):                                     # rts o nop
            step = 4 if w1 in (0x4e75, 0x4e71) and p + 2 < low else 2
        else:
            break
        if step == 2 and p + 2 != low:
            break                                                        # ranura corta que no cierra la tabla: no es ranura
        out.append(p)
        if step != 4:
            closed = True
            break
        p += 4
    if out and not closed and len(out) < limit and p + 2 <= ROM_END:
        if p == low:
            out.append(p)                 # tras la ultima ranura esta el destino mas bajo: es la ultima entrada
        elif p < low:
            TABLE_TAIL[t] = (p, a)        # codigo o datos: se decide al final del mapa
    return out


def table_bra(t, limit=256):
    """jmp T(pc,dn) where T holds bra instructions."""
    out, p = [], t
    while len(out) < limit:
        i = insn(p)
        if i is None or base(i.mnemonic) not in ("bra", "jmp"):
            break
        v = hexval(i.op_str)
        if v is None:
            break
        out.append(v)
        p += i.size
    return out


def table_from_prev(prev, ops):
    """movea.l T(pc,dn),an / lea T,an + movea.l (an,dn),am ; jmp|jsr (am)"""
    r = re.search(r"\(a(\d)\)", ops)
    if not r:
        return None
    for p in reversed(prev):
        m = re.search(r"\$([0-9a-f]+)\(pc,\s*[ad]\d[^)]*\),\s*a" + r.group(1), p.op_str)
        if m and p.mnemonic.startswith("movea.l"):
            t = int(m.group(1), 16)
            tg = table_longs(t)
            return (t, tg) if tg else None
    return None


def style():
    d = json.load(open(OUT / "cfg.json"))
    addrs = sorted(int(k, 16) for k in d["seen"])
    funcs = set(d["funcs"])
    c = collections.Counter()
    prevm = None
    calls = 0
    after = 0
    ctop = collections.Counter()
    a5abs = 0
    for a in addrs:
        i = insn(a)
        m, ops = base(i.mnemonic), i.op_str
        c[m] += 1
        if m == "link":
            c["#link"] += 1
        if m == "movem":
            if "-(a7)" in ops:
                c["#movem_push"] += 1
        if prevm in ("jsr", "bsr"):
            calls += 1
            if (m in ("addq", "adda", "lea") and ops.rstrip().endswith("a7")) or "(a7)" in ops and m == "lea":
                after += 1
        if m in ("jsr", "bsr") and re.fullmatch(r"\$[0-9a-f]+\(pc\)", ops.strip()):
            nxt = insn(a + i.size)
            c["#jsr_pc"] += 1
            if nxt and base(nxt.mnemonic) == "nop":
                c["#jsr_pc_nop"] += 1
        if m == "jmp" and re.fullmatch(r"\$[0-9a-f]+\(pc\)", ops.strip()):
            nxt = insn(a + i.size)
            if nxt and base(nxt.mnemonic) == "nop":
                c["#jmp_pc_nop"] += 1
        if "(a5)" in ops:
            a5abs += 1
        prevm = m
    # fall-through entries: a call target directly preceded by a non-terminator
    fall = 0
    for f in funcs:
        for back in (2, 4, 6):
            if d["seen"].get(f"{f - back:x}") == back:
                i = insn(f - back)
                if base(i.mnemonic) not in ("rts", "rte", "bra", "jmp", "rtr"):
                    fall += 1
                break
    # results returned in condition codes: conditional branch directly after a call
    ccret = 0
    pushes = 0
    prev2 = None
    for a in addrs:
        i = insn(a)
        m = base(i.mnemonic)
        if prev2 in ("jsr", "bsr") and m in COND:
            ccret += 1
        if prev2 in ("jsr", "bsr") and m == "tst" and i.op_str.startswith("d0"):
            c["#tst_d0_after_call"] += 1
        if m in ("move", "pea") and i.op_str.rstrip().endswith("-(a7)"):
            pushes += 1
        prev2 = m
    print(f"cond branch directly after call {ccret}; tst d0 after call {c['#tst_d0_after_call']}; single pushes {pushes}")
    # tail jumps into the middle of another function's body
    print(f"instructions {len(addrs)} functions {len(funcs)}")
    print(f"link {c['link']}  unlk {c['unlk']}  movem-push {c['#movem_push']}")
    print(f"calls {calls}  stack cleanup right after call {after}")
    print(f"a5-relative operands {a5abs}")
    print(f"jsr pc-rel {c['#jsr_pc']}  of those followed by nop {c['#jsr_pc_nop']}; jmp pc-rel+nop {c['#jmp_pc_nop']}")
    print(f"call targets entered by fall-through {fall} of {len(funcs)}")
    print("top:", c.most_common(25))


if __name__ == "__main__":
    {"build": build, "style": style}[sys.argv[1]]()
