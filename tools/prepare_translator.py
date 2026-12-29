#!/usr/bin/env python3
"""Prepara el traductor de Battle Circuit a partir del traductor adaptado del proyecto The Punisher.

uso: prepare_translator.py --from CARPETA_TRADUCTOR_PUNISHER [--tools CARPETA_TOOLS_PUNISHER] --out translator

Lee learn_cfg68k.py, lift68k.py, punisher_call_abi.py y, con --tools, punisher_split_abi.py y
punisher_kernel_abi.py (no los modifica) y escribe copias adaptadas a CPS-2 y a
Battle Circuit, con un registro de procedencia (hash de cada origen y lista de cambios). Cada cambio exige que el
texto original aparezca exactamente una vez: si el origen cambia, falla en vez de adaptar a ciegas.
Los archivos de origen derivan de cps2saturn (licencia MIT, se copia junto a la salida).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import sys

CHANGES: list[str] = []


def once(text: str, before: str, after: str, why: str) -> str:
    if text.count(before) != 1:
        raise SystemExit(f"el origen ha cambiado: se esperaba una sola vez {before[:70]!r} ({text.count(before)})")
    CHANGES.append(why)
    return text.replace(before, after, 1)


def mapper(text: str) -> str:
    text = once(text, 'OP = pathlib.Path(os.environ["PUNISHER_PROGRAM"]).read_bytes()\nPR = OP\n',
                'OP = pathlib.Path(os.environ["BC_OPCODES"]).read_bytes()      # vista de codigo, descifrada\n'
                'PR = pathlib.Path(os.environ["BC_PROGRAM"]).read_bytes()      # vista de datos\n'
                'MASKB = pathlib.Path(os.environ["BC_CODEMASK"]).read_bytes() if os.environ.get("BC_CODEMASK") else None\n'
                '_INSN = {}\n',
                "mapa: dos vistas del programa (codigo descifrado y datos) y mascara de palabras cifradas")
    text = once(text, 'CODE_END = 0x100000', 'CODE_END = int(os.environ.get("BC_CODE_END", "200000"), 16)',
                "mapa: fin del codigo 0x200000 (rango cifrado de CPS-2)")
    text = once(text,
                '    if a < 0 or a + 2 > ROM_END or a & 1:\n        return None\n'
                '    for i in MD.disasm(OP[a:a + 12], a, 1):\n        return i\n    return None\n',
                '    if a < 0 or a + 2 > ROM_END or a & 1:\n        return None\n'
                '    if a in _INSN:\n        return _INSN[a]\n'
                '    r = None\n'
                '    for i in MD.disasm(OP[a:a + 12], a, 1):\n'
                '        # CPS-2: solo se ejecuta lo que el ROM guarda cifrado; el resto, leido como codigo, es ruido\n'
                '        if MASKB is None or all(MASKB[k >> 1] == 1 for k in range(a, a + i.size, 2)):\n'
                '            r = i\n'
                '    _INSN[a] = r\n'
                '    return r\n',
                "mapa: una instruccion solo vale si todas sus palabras son contenido cifrado; cache de instrucciones")
    text = once(text,
                '                v = struct.unpack(">I", img[q:q + 4])[0]\n'
                '                if not (0x400 <= v < CODE_END) or v & 1 or not validates(v):\n',
                '                v = struct.unpack(">I", img[q:q + 4])[0]\n'
                '                if MASKB is not None and ((MASKB[q >> 1] == 1) != (name == "op") or (MASKB[(q + 2) >> 1] == 1) != (name == "op")):\n'
                '                    break          # una tabla se lee por la vista en la que esta guardada\n'
                '                if not (0x400 <= v < CODE_END) or v & 1 or not validates(v):\n',
                "mapa: el barrido de tablas de punteros exige que la tabla este en la vista por la que se lee")
    text = once(text, 'if os.environ.get("PUNISHER_SCAN") == "1":', 'if os.environ.get("BC_SCAN") == "1":',
                "mapa: variable BC_SCAN")
    text = once(text, 'os.environ.get("PUNISHER_FOLLOW_POINTERS") == "1"', 'os.environ.get("BC_FOLLOW_POINTERS") == "1"',
                "mapa: variable BC_FOLLOW_POINTERS")
    # Las dos reglas que tools/build_host_check.py de The Punisher aplica al mapa antes de traducir.
    rule = 'if m in ("bsr", "jsr"):\n                        func_entries.add(target)'
    text = once(text, rule, rule.replace('("bsr", "jsr")', '("bsr", "jsr", "jmp")'),
                "mapa: el destino de un JMP directo es entrada de funcion (regla de build_host_check.py)")
    lea = '                if m == "lea" and v is not None and 0x400 <= v < ROM_END:\n'
    text = once(text, lea,
                '                if m == "pea" and v is not None and "(pc)" in ops and 0x400 <= v < ROM_END and not v & 1:\n'
                '                    work.append(v)\n                    func_entries.add(v)\n' + lea,
                "mapa: PEA de una direccion de codigo relativa a PC es un retorno apilado (regla de build_host_check.py)")
    # ---- fase 2: falso codigo fuera del mapa ----
    text = once(text, 'def insn(a):\n', BRIEF_OK + '\n\ndef insn(a):\n',
                "mapa: una instruccion cuya palabra de extension indexada lleva escala o formato completo (68020) no es "
                "codigo de 68000: son datos leidos como codigo")
    text = once(text,
                '        if MASKB is None or all(MASKB[k >> 1] == 1 for k in range(a, a + i.size, 2)):\n            r = i\n',
                '        if (MASKB is None or all(MASKB[k >> 1] == 1 for k in range(a, a + i.size, 2))) and brief_ok(a):\n'
                '            r = i\n',
                "mapa: insn() aplica la regla de las palabras de extension")
    text = once(text,
                '        auto = {int(x, 16) for x in (OUT / "roots_auto.txt").read_text().split()}\n'
                '        roots.update({v: "auto" for v in auto})\n',
                '        auto = {int(x, 16) for x in (OUT / "roots_auto.txt").read_text().split()}\n',
                "mapa: los punteros que parecen codigo (auto) dejan de ser raices seguras")
    text = once(text,
                '    if os.environ.get("BC_SCAN") == "1":\n'
                '        roots.update(filter_roots(list(roots), scan_roots()))\n'
                '    work = list(roots)\n',
                '    # Niveles de evidencia. Seguras (0): vectores y raices de roots.txt, puestas a mano o vistas ejecutandose\n'
                '    # en MAME. Candidatas (1): barrido del ROM y punteros que parecen codigo. Lo seguro se recorre entero\n'
                '    # antes que cualquier candidata, y ninguna instruccion puede pisar otra ya aceptada. Las candidatas\n'
                '    # entran de una en una, de la clase mas fiable a la menos fiable, y cada una entra entera o no entra:\n'
                '    # si algo de lo que alcanza pisa codigo aceptado o no se descodifica, se descarta todo lo suyo.\n'
                '    certain = list(roots)\n'
                '    cand = scan_roots() if os.environ.get("BC_SCAN") == "1" else {}\n'
                '    for v in auto:\n'
                '        cand.setdefault(v, "auto")\n'
                '    for v in certain:\n'
                '        cand.pop(v, None)\n'
                '    order = sorted(cand, key=lambda r: (RANK.get(cand[r], 9), r))\n'
                '    kept, dropped = {}, []\n'
                '    interior, tier_of, problems = set(), {}, []\n',
                "mapa: raices por niveles de evidencia; las candidatas (barrido y punteros) entran por orden de "
                "fiabilidad y cada una entera o nada, sin pisar codigo aceptado")
    text = once(text,
                '            i = insn(a)\n'
                '            if i is None:\n'
                '                unresolved["undecodable"] += 1\n'
                '                break\n'
                '            m, ops = base(i.mnemonic), i.op_str\n'
                '            seen[a] = i.size\n',
                '            i = insn(a)\n'
                '            if i is None:\n'
                '                unresolved["undecodable" if tier == 0 else "candidate_undecodable"] += 1\n'
                '                problems.append(dict(address=a, kind="undecodable", tier=tier, after=prev[-1].address if prev else None))\n'
                '                break\n'
                '            if a not in OVERLAPS and (a in interior or any(k in seen and k not in OVERLAPS for k in range(a + 2, a + i.size, 2))):\n'
                '                unresolved["overlap" if tier == 0 else "candidate_overlap"] += 1\n'
                '                problems.append(dict(address=a, kind="overlap", tier=tier, after=prev[-1].address if prev else None))\n'
                '                break\n'
                '            m, ops = base(i.mnemonic), i.op_str\n'
                '            seen[a] = i.size\n'
                '            tier_of[a] = tier\n'
                '            if a not in OVERLAPS:\n'
                '                interior.update(range(a + 2, a + i.size, 2))\n',
                "mapa: el recorrido principal no acepta una instruccion que pise otra, salvo los solapes verdaderos de "
                "overlaps.txt (vistos ejecutandose en MAME); anota donde se corta")
    # ---- fase 2: tablas hechas de instrucciones, destinos vistos en MAME y solapes verdaderos ----
    text = once(text, 'def insn(a):\n', INPUTS + '\n\ndef insn(a):\n',
                "mapa: lee targets.txt (destinos de saltos calculados vistos en MAME) y overlaps.txt (solapes verdaderos)")
    text = once(text,
                '                    else:\n'
                '                        tg = [t2 for t2 in table_bra(t)]\n'
                '                    if tg:\n'
                '                        tables[t] = tg\n',
                '                    else:\n'
                '                        tg = table_code(a, i.size, t)   # tabla hecha de instrucciones: cada entrada es codigo\n'
                '                        code_tables.add(t)\n'
                '                    tg = tg + [x for x in sorted(TARGETS.get(a, ())) if x not in tg]   # destinos vistos en MAME\n'
                '                    if tg:\n'
                '                        tables[t] = tables.get(t, []) + [x for x in tg if x not in tables.get(t, [])]\n',
                "mapa: una tabla de saltos hecha de instrucciones (bra.w, jmp, rts) se guarda por sus entradas, que son "
                "codigo del mapa, y no por los destinos de sus bra; se le suman los destinos vistos en MAME")
    text = once(text, '    tables = {}\n    leas = {}\n', '    tables = {}\n    code_tables = set()\n    leas = {}\n',
                "mapa: recuerda que tablas son de instrucciones")
    text = once(text, 'def table_bra(t, limit=256):\n', TABLE_CODE + '\n\ndef table_bra(t, limit=256):\n',
                "mapa: table_code(), extension de una tabla de instrucciones")
    text = once(text,
                '    for a, n in w.items():\n            seen_i[a] = n\n            for k in range(a + 2, a + n, 2):\n'
                '                interior.add(k)\n',
                '    for a, n in w.items():\n            seen_i[a] = n\n            if a in OVERLAPS:\n                continue\n'
                '            for k in range(a + 2, a + n, 2):\n                interior.add(k)\n',
                "mapa: un solape verdadero no bloquea a las candidatas")
    text = once(text,
                '            if a in interior:\n                return None\n',
                '            if a in interior and a not in OVERLAPS:\n                return None\n',
                "mapa: filtro de candidatas, solapes verdaderos (1)")
    text = once(text,
                '            for k in range(a + 2, a + i.size, 2):\n                if k in seen_i:\n                    return None\n',
                '            for k in range(a + 2, a + i.size, 2):\n                if k in seen_i and k not in OVERLAPS and a not in OVERLAPS:\n'
                '                    return None\n',
                "mapa: filtro de candidatas, solapes verdaderos (2)")
    text = once(text,
                '                        unresolved["pc_table_empty"] += 1\n',
                '                        unresolved["pc_table_empty"] += 1\n'
                '                        problems.append(dict(address=a, kind="pc_table_empty", tier=tier, mnemonic=i.mnemonic, operands=ops))\n',
                "mapa: anota la direccion de cada salto por tabla sin tabla reconocida")
    text = once(text,
                '                        unresolved_sites.append(dict(address=a, mnemonic=i.mnemonic, operands=ops))\n',
                '                        unresolved_sites.append(dict(address=a, mnemonic=i.mnemonic, operands=ops, tier=tier))\n',
                "mapa: cada salto por registro anota su nivel de evidencia")
    text = once(text,
                '    json.dump(dict(unresolved_sites=unresolved_sites, ',
                '    json.dump(dict(unresolved_sites=unresolved_sites, problems=problems, unresolved=dict(unresolved),\n'
                '                   candidate_only=sorted(k for k, t in tier_of.items() if t), code_tables=sorted(code_tables),\n'
                '                   overlaps=sorted(k for k in OVERLAPS if k in seen), dropped_roots=dropped, table_tails=table_tails, ',
                "mapa: cfg.json guarda los cortes, el recuento sin resolver, que instrucciones solo salen de candidatas, "
                "que tablas son de instrucciones y que solapes verdaderos se han usado")
    text = once(text, '    insns = sum(1 for _ in seen)\n', TAIL_PASS + '    insns = sum(1 for _ in seen)\n',
                "mapa: la entrada que sigue a la ultima ranura de una tabla de instrucciones (jmp abs.l como ranura final, "
                "o codigo directo) tambien es entrada de la tabla")
    text = once(text, '    if followed and depth < 6 and ', '    if set(followed) - auto and depth < 12 and ',
                "mapa: sigue punteros hasta que no aparece ninguno nuevo (antes paraba a las seis vueltas y repetia "
                "vueltas con los ya descartados)")
    # El recorrido principal pasa a hacerse dos veces: primero desde lo seguro, luego desde las candidatas aceptadas.
    start = '    while work:\n        a = work.pop()\n        prev = []\n'
    end = '    # Second and later passes: follow validated immediate/lea code pointers, as scan tier\n'
    if text.count(start) != 1 or text.count(end) != 1:
        raise SystemExit("el origen ha cambiado: no encuentro el recorrido principal del mapa")
    i, j = text.index(start), text.index(end)
    body = "".join(("    " + l if l.strip() else l) for l in text[i:j].splitlines(keepends=True))
    head = "        while work:\n"
    if not body.startswith(head):
        raise SystemExit("el origen ha cambiado: el recorrido principal no empieza como se esperaba")
    body = "        while work and not (tier and len(problems) > mark):\n" + body[len(head):]
    text = text[:i] + LOOP_HEAD + body + LOOP_TAIL + text[j:]
    CHANGES.append("mapa: recorrido principal por niveles: primero todo lo seguro; despues cada candidata como una "
                   "prueba que se confirma entera o se descarta entera")
    return text


LOOP_HEAD = '''    for tier, work in [(0, list(certain))] + [(1, [r]) for r in order]:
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
'''

LOOP_TAIL = '''        if tier:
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
'''


BRIEF_OK = '''def _ea_ext(mode, reg, imm):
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
'''


INPUTS = '''def _hex_tokens(name):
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
'''


TABLE_CODE = '''TABLE_TAIL = {}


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
        elif w0 == 0x4ef9 and p + 6 <= min(low, ROM_END) and not be16(p + 4) & 1 and (w1 << 16 | be16(p + 4)) < ROM_END \\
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
'''

TAIL_PASS = '''    # Ultima entrada de una tabla de instrucciones: lo que sigue a la ultima ranura, si el mapa ya lo tiene como codigo.
    table_tails = []
    for t, (e, site) in sorted(TABLE_TAIL.items()):
        if t in tables and e in seen and e not in tables[t]:
            tables[t].append(e)
            table_tails.append(e)
            if base(insn(site).mnemonic) == "jsr":
                func_entries.add(e)
'''


def lifter(text: str) -> str:
    text = once(text,
                'return c is not None and (0x800000 <= c < 0x810000 or 0xf18000 <= c < 0xf1a000 or 0xf1c000 <= c < 0xf1c008 or 0xf1e000 <= c < 0xf20000)',
                'return c is not None and (0x400000 <= c < 0x410000 or 0x618000 <= c < 0x61a000 or 0x800000 <= c < 0x810000 or 0x660000 <= c < 0x664000)',
                "traductor: rangos de entrada y salida de CPS-2")
    text = once(text, 'const < 0x180000', 'const < 0x380000', "traductor: programa de 0x380000 bytes")
    text = once(text, 'from punisher_call_abi import install\ninstall(globals())\n',
                'if __import__("os").environ.get("BC_CALL_ABI", "1") == "1":\n'
                '    from call_abi import install\n    install(globals())\n'
                '    if __import__("os").environ.get("BC_KERNEL_ABI", "0") == "1":\n'
                '        from kernel_abi import install as install_kernel\n        install_kernel(globals())\n'
                'if (pathlib.Path(__file__).parent / "split_abi.py").exists():\n'
                '    from split_abi import install as install_split\n    install_split(globals())\n',
                "traductor: la convencion de llamadas logicas se puede quitar con BC_CALL_ABI=0; con BC_KERNEL_ABI=1 se "
                "instalan ademas las puertas del nucleo de tareas (kernel_abi, fase 3); el codigo compartido "
                "se emite una vez (split_abi, BC_SPLIT=0 lo quita)")
    # ---- fase 2 ----
    text = once(text,
                '            if t0 in SEEN and cfg.insn(t0) is not None and cfg.insn(t0).mnemonic.startswith(("bra", "jmp", "b")) '
                'and not cfg.insn(t0).mnemonic.startswith("btst"):',
                '            if False:   # el mapa guarda ya todas las tablas por destinos: el indice vale destino menos tabla',
                "traductor: toda tabla de saltos relativa a PC se emite por destinos (caso = destino - tabla); las "
                "entradas de una tabla de instrucciones son codigo del mapa, tambien las que caen fuera de la tabla")
    text = once(text,
                '    if m in ("addq", "subq") and re.search(r",\\s*a[0-7]$", i.op_str):\n        defs = set()\n',
                '    if m in ("addq", "subq") and re.search(r",\\s*a[0-7]$", i.op_str):\n        defs = set()\n'
                '    if m in ("lsl", "lsr", "asl", "asr", "roxl", "roxr") and re.match(r"d[0-7],", i.op_str):\n'
                '        defs = defs - {"x"}      # cuenta en un registro: si vale cero X no cambia, asi que no la mata\n',
                "traductor: un desplazamiento con la cuenta en un registro no da por escrita la bandera X (con cuenta "
                "cero no cambia); antes la vida de banderas podia dejar X sin calcular en la instruccion anterior")
    text = once(text,
                '    code = []\n    for a in order:\n        i = body[a]\n        m0 = i.mnemonic\n',
                '    # Instrucciones solapadas (una entrada a mitad de otra instruccion): el C va en orden de direccion, asi que\n'
                '    # la que sigue en la lista puede no ser la sucesora; entonces hace falta un salto explicito.\n'
                '    follower = dict(zip(order, order[1:]))\n'
                '    for a in order:\n'
                '        nxt = a + body[a].size\n'
                '        if nxt in body and nxt in succ[a] and follower.get(a) != nxt:\n'
                '            labels.add(nxt)\n'
                '    code = []\n    for a in order:\n        i = body[a]\n        m0 = i.mnemonic\n',
                "traductor: etiquetas para las sucesoras de instrucciones solapadas")
    text = once(text,
                '        if nxt not in body and succ[a] and nxt in succ[a]:\n'
                '            code.append(f"{{CCOUT();f_{nxt:x}();return;}}")\n',
                '        if nxt not in body and succ[a] and nxt in succ[a]:\n'
                '            code.append(f"{{CCOUT();f_{nxt:x}();return;}}")\n'
                '        elif nxt in body and nxt in succ[a] and follower.get(a) != nxt:\n'
                '            code.append(f"goto L{nxt:x};")\n'
                '            stats["overlap_gotos"] += 1\n',
                "traductor: tras una instruccion cuya sucesora no es la siguiente en direccion, salto explicito")
    # ---- fase 3: banderas que Motorola da por indefinidas y el chip (y MAME 0.289) deja de una forma concreta ----
    text = once(text,
                'f"{{u32 v={h}({d.read()},{s.read()},&fx);" + d.write("v") + "if((u8)v)fz=0;fc=fx;}"',
                'f"{{u32 v={h}({d.read()},{s.read()},fx);" + d.write("v") + "if((u8)v)fz=0;fx=(v>>9)&1;fc=fx;fn=(v>>7)&1;fv=(v>>8)&1;}"',
                "traductor: abcd y sbcd dejan N y V como el 68000 de verdad (N es el bit alto del resultado y V el "
                "desbordamiento de la correccion decimal); antes no las tocaban y la comprobacion del PC vio la "
                "diferencia con MAME en una interrupcion tras un abcd. f_abcd y f_sbcd reciben X por valor y devuelven "
                "el byte, V en el bit 8 y X en el bit 9")
    text = once(text,
                'f"{{int ov=0;{r}=f_div{m[3]}({r},{s.read()},&ov);fv=ov;fc=0;if(!ov){{fz=(u16){r}==0;fn=(s16){r}<0;}}}}"',
                'f"{{unsigned long long t=f_div{m[3]}({r},{s.read()});int ov=(int)(t>>32);{r}=(u32)t;fv=ov;fc=0;'
                'if(!ov){{fz=(u16){r}==0;fn=(s16){r}<0;}}" + ("else{fz=0;fn=1;}" if m == "divu" else "") + "}"',
                "traductor: un divu que desborda deja N puesta y Z quitada, como el 68000 de MAME; antes no las tocaba "
                "(el juego no tiene ningun divs, que sigue sin modelar ese caso). f_divu y f_divs devuelven el "
                "desbordamiento en el bit 32 del resultado")
    # Ninguna funcion auxiliar recibe la direccion de una variable local: con una direccion pasada, gcc no convierte
    # en salto la llamada final de la rutina ("f_x();return;") y un bucle de saltos de cola gastaria pila nativa.
    text = once(text,
                'extern u32 f_roxl(u32,int,int,int*);\n'
                '#define ROXL8(o,n) ((u8)f_roxl(o,n,8,&fx))\n'
                '#define ROXL16(o,n) ((u16)f_roxl(o,n,16,&fx))\n'
                '#define ROXL32(o,n) f_roxl(o,n,32,&fx)\n'
                '#define ROXR8(o,n) ((u8)f_roxl(o,n,-8,&fx))\n'
                '#define ROXR16(o,n) ((u16)f_roxl(o,n,-16,&fx))\n'
                '#define ROXR32(o,n) f_roxl(o,n,-32,&fx)\n',
                'extern unsigned long long f_roxl(u32,int,int,int);\n'
                '#define ROXL8(o,n) ({unsigned long long t_=f_roxl(o,n,8,fx);fx=(int)(t_>>32);(u8)t_;})\n'
                '#define ROXL16(o,n) ({unsigned long long t_=f_roxl(o,n,16,fx);fx=(int)(t_>>32);(u16)t_;})\n'
                '#define ROXL32(o,n) ({unsigned long long t_=f_roxl(o,n,32,fx);fx=(int)(t_>>32);(u32)t_;})\n'
                '#define ROXR8(o,n) ({unsigned long long t_=f_roxl(o,n,-8,fx);fx=(int)(t_>>32);(u8)t_;})\n'
                '#define ROXR16(o,n) ({unsigned long long t_=f_roxl(o,n,-16,fx);fx=(int)(t_>>32);(u16)t_;})\n'
                '#define ROXR32(o,n) ({unsigned long long t_=f_roxl(o,n,-32,fx);fx=(int)(t_>>32);(u32)t_;})\n',
                "traductor: f_roxl recibe X por valor y la devuelve en el bit 32 (ninguna funcion auxiliar recibe la "
                "direccion de una variable local, para que gcc convierta en salto todas las llamadas finales)")
    text = once(text,
                'extern u32 f_abcd(u32,u32,int*),f_sbcd(u32,u32,int*);extern u32 f_divu(u32,u32,int*),f_divs(u32,u32,int*);',
                'extern u32 f_abcd(u32,u32,int),f_sbcd(u32,u32,int);extern unsigned long long f_divu(u32,u32),f_divs(u32,u32);',
                "traductor: prototipos de f_abcd, f_sbcd, f_divu y f_divs sin punteros")
    return text


def split_abi(text: str) -> str:
    text = once(text, "    KERNEL_END=0xaa6                    # the native kernel and the vectors keep their shape\n",
                "    KERNEL_END=int(os.environ.get('BC_SPLIT_FLOOR','400'),16)   # los vectores conservan su forma\n",
                "reparto: fuera el limite del nucleo de The Punisher (0xaa6); suelo configurable")
    CHANGES.append("reparto: variables PUNISHER_SPLIT* pasan a BC_SPLIT*")
    return text.replace("PUNISHER_SPLIT", "BC_SPLIT")


def call_abi(text: str) -> str:
    text = once(text, "            unwind=f'if({sp}==call_sp+4u)return;' if target==0x4e24 else ''\n", "            unwind=''\n",
                "llamadas: fuera la excepcion de la rutina 4E24 de The Punisher")
    text = once(text,
                "            if target==0x357ac:\n"
                "                unwind=f'if({sp}==call_sp+4u&&punisher_lift_return_pc==RD32(call_sp))return;'\n", "",
                "llamadas: fuera la excepcion de la rutina 357AC de The Punisher")
    text = once(text,
                "        if m=='jmp' and '(pc,' in i.op_str:\n            ops=g['split_ops'](i.op_str)\n",
                "        if m=='jmp' and '(pc,' in i.op_str:\n"
                "            known=re.search(r'\\$([0-9a-f]+)\\(pc,',i.op_str)\n"
                "            if known and int(known[1],16) in g['TABLES']:\n"
                "                # Tabla de saltos conocida: switch dentro de la funcion (asi lo emite punisher_flags_abi).\n"
                "                return original_emit(fn,a,i,m,sz,all_flags,ccret,entry)\n"
                "            ops=g['split_ops'](i.op_str)\n",
                "llamadas: una tabla de saltos conocida se emite como switch dentro de la funcion; sin esto sus destinos "
                "quedaban fuera del codigo compilado")
    text = once(text,
                "#define OP8(a) RD8(a)\n#define OP16(a) RD16(a)\n#define OP32(a) punisher_page_read32((u32)(a))\n",
                "/* CPS-2: lo relativo a PC se lee de la vista de codigo descifrada (OPB), no de la de datos. */\n"
                "#define OP8(a) (*(const volatile u8*)(OPB+((u32)(a)&0x3fffffu)))\n"
                "#define OP16(a) ((u16)(((u32)OP8(a)<<8)|OP8((u32)(a)+1u)))\n"
                "#define OP32(a) punisher_read32(OPB+((u32)(a)&0x3fffffu))\n",
                "llamadas: las lecturas relativas a PC vuelven a la vista de codigo descifrada; la cabecera de The Punisher "
                "(CPS-1, una sola vista) las llevaba a la de datos y en CPS-2 leian palabras cifradas (lo detecta la "
                "bateria de semantica: 13 formas)")
    CHANGES.append("llamadas: nombres punisher_* pasan a lift_*")
    return text.replace("punisher_lift_return_pc", "lift_return_pc").replace("punisher_", "lift_")


KERNEL_DOC = '''"""Puertas del nucleo de tareas para el traductor (fase 3): entrada al planificador, trap y registro de estado.

Se instala despues de call_abi cuando BC_KERNEL_ABI=1. El planificador de tareas de la recreativa (0x1170..0x1379)
no se traduce: entra en las tareas con RTE y pilas de usuario, asi que lo pone el entorno de ejecucion en nativo
(runtime/bc_kernel_body.h). El codigo traducido llega a el solo por estas puertas:

  0x1170           caer en el planificador            -> lift_kernel()
  trap #n          crear, salir, cancelar, dormir...  -> lift_trap(n, direccion_de_retorno)
  operaciones SR   mascara de interrupciones y modo   -> lift_sr_*()

Las banderas se guardan (CCOUT) antes de cada puerta y se recargan despues, porque el nucleo guarda y repone el SR
de la tarea. Adaptado de tools/punisher_kernel_abi.py del proyecto The Punisher. No contiene codigo del ROM.
"""'''


def kernel_abi(text: str) -> str:
    if not text.startswith('"""') or text.count('"""') < 2:
        raise SystemExit("el origen ha cambiado: punisher_kernel_abi.py no empieza por su descripcion")
    text = text[text.index('"""', 3) + 3:]
    text = once(text, "KERNEL_ENTRY=0x884\n", "KERNEL_ENTRY=0x1170\n",
                "nucleo: el planificador de Battle Circuit empieza en 0x1170 (el de The Punisher, en 0x884)")
    text = once(text,
                "# Callees that add to their own return address (addq.l #n,(a7)) so the\n"
                "# caller skips the instruction after the call. One site in the whole map.\n"
                "# Listed only so the skipped-to address becomes a function entry.\n"
                "SKIP_RETURN={0x9c8a0:6}\n",
                "# Rutinas que suman a su propia direccion de retorno (addq.l #n,(a7)) para que quien llama se salte la\n"
                "# instruccion siguiente. En el mapa de Battle Circuit no hay ninguna (tools/host_sites.py lo comprueba).\n"
                "SKIP_RETURN={}\n",
                "nucleo: fuera la rutina 9C8A0 de The Punisher; Battle Circuit no tiene rutinas que cambien su retorno")
    text = once(text,
                "#define HOST_IO(a) ((((u32)(a)>>16)&0xff)==0x80||(((u32)(a)>>16)&0xff)==0xf1)\n",
                "/* CPS-2: salida de objetos 0x40, RAM compartida con el sonido 0x61, RAM de ampliacion 0x66, RAM de objetos\n"
                "   0x70 (dos bancos) y registros 0x80. Todo eso pasa por IOR/IOW, que es donde el comprobador lo modela. */\n"
                "#define HOST_PAGE(a) (((u32)(a)>>16)&0xff)\n"
                "#define HOST_IO(a) (HOST_PAGE(a)==0x80||HOST_PAGE(a)==0x70||HOST_PAGE(a)==0x61||HOST_PAGE(a)==0x40||HOST_PAGE(a)==0x66)\n",
                "nucleo: paginas de entrada y salida de CPS-2 para los accesos por registro (antes 0x80 y 0xf1 de CPS-Dash)")
    text = once(text, "extern void punisher_kernel(void);\n",
                "extern void punisher_kernel(void);\n"
                "/* Regla general de retorno: la pone el entorno de ejecucion (en The Punisher la emitia el modulo de\n"
                "   banderas, que aqui todavia no se usa). 1: quien llama tiene que volver tambien. */\n"
                "extern int punisher_ret(u32 call_sp,u32 next);extern void f_dispatch_ret(u32);\n",
                "nucleo: la cabecera declara la regla de retorno, que aqui pone el entorno de ejecucion")
    CHANGES.append("nucleo: nombres punisher_* pasan a lift_*")
    CHANGES.append("nucleo: descripcion del modulo reescrita para Battle Circuit")
    return KERNEL_DOC + text.replace("punisher_lift_return_pc", "lift_return_pc").replace("punisher_", "lift_")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", required=True, type=pathlib.Path)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--tools", type=pathlib.Path, help="carpeta tools del proyecto The Punisher, para punisher_split_abi.py")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for name, new, fn in (("learn_cfg68k.py", "learn_cfg68k.py", mapper), ("lift68k.py", "lift68k.py", lifter),
                          ("punisher_call_abi.py", "call_abi.py", call_abi)):
        raw = (a.src / name).read_bytes()
        hashes[name] = hashlib.sha256(raw).hexdigest()
        text = fn(raw.decode("utf-8-sig").replace("\r\n", "\n"))
        compile(text, new, "exec")
        (a.out / new).write_text(text, encoding="utf-8")
    if a.tools:                                   # módulo de tamaño del propio proyecto The Punisher (sin código de ROM)
        raw = (a.tools / "punisher_split_abi.py").read_bytes()
        hashes["tools/punisher_split_abi.py"] = hashlib.sha256(raw).hexdigest()
        text = split_abi(raw.decode("utf-8-sig").replace("\r\n", "\n"))
        compile(text, "split_abi.py", "exec")
        (a.out / "split_abi.py").write_text(text, encoding="utf-8")
        raw = (a.tools / "punisher_kernel_abi.py").read_bytes()      # puertas del núcleo de tareas (fase 3)
        hashes["tools/punisher_kernel_abi.py"] = hashlib.sha256(raw).hexdigest()
        text = kernel_abi(raw.decode("utf-8-sig").replace("\r\n", "\n"))
        compile(text, "kernel_abi.py", "exec")
        (a.out / "kernel_abi.py").write_text(text, encoding="utf-8")
    lic = a.src / "LICENSE.cps2saturn"
    if lic.exists():
        (a.out / "LICENSE.cps2saturn").write_bytes(lic.read_bytes())
    upstream = {}
    prov = a.src / "adapter_provenance.json"
    if prov.exists():
        upstream = json.loads(prov.read_text(encoding="utf-8")).get("upstream_sha256", {})
    for name in ("roots.txt", "targets.txt", "overlaps.txt"):   # las listas hechas con MAME sobreviven a cada preparación
        if not (a.out / name).exists():
            (a.out / name).write_text("", encoding="ascii")
    (a.out / "adapter_provenance.json").write_text(json.dumps({
        "origen": "traductor adaptado del proyecto The Punisher (release/translator), que deriva de cps2saturn",
        "sha256_origen": hashes,
        "sha256_cps2saturn_segun_origen": upstream,
        "placa": "CPS-2", "juego": "batcir", "bytes_programa": 0x380000,
        "cambios": CHANGES,
        "limites": "El mapa estatico es una cota inferior, no una prueba de cobertura de la partida.",
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"traductor preparado en {a.out} ({len(CHANGES)} cambios)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
