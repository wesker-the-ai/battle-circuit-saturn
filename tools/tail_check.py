#!/usr/bin/env python3
"""Saltos de cola del C traducido: ¿puede alguna rutina hacer crecer la pila nativa en un bucle?

uso: tail_check.py --lift work/lift/NOMBRE-VARIANTE [--show N]

Un salto del 68000 a la entrada de una rutina sale en C como "f_x();return;". El compilador lo convierte en un
salto (-foptimize-sibling-calls, incluido en -O2 y -Os) y entonces no gasta pila. Hay un caso en que gcc no puede:
cuando la rutina tiene una variable local cuya dirección se pasa a una función: gcc da por hecho que la llamada
final podría usar esa variable y la deja como llamada normal. Si esa rutina está en un ciclo de saltos de cola, cada
vuelta apila un marco y la pila nativa de la tarea acaba agotándose (pasó en la fase 3 con la tarea de 0x219CC antes
de activar la optimización). Por eso el traductor no pasa nunca la dirección de una variable local (las ayudas
f_abcd, f_sbcd, f_roxl, f_divu y f_divs devuelven en bits altos lo que antes devolvían por puntero).

Este programa lee lifted_mem.c y comprueba que sigue siendo así: sale con 1 si alguna rutina con saltos de cola
pasa la dirección de una variable local. Para cada una que encuentre dice además si puede volver a sí misma:
  ciclo         vuelve a sí misma por saltos de cola directos: la pila crecería sin parar
  por despacho  solo podría volver a través de un salto calculado (f_dispatch)
  sin ciclo     no vuelve: un marco de más como mucho, sin crecimiento
No sustituye a mirar el binario de Saturn: comprueba la causa conocida, en el C.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

FUNC = re.compile(r"(?m)^(?=void f_[0-9a-f]+\(void\)\{)")
TAIL = re.compile(r"\bf_([0-9a-f]+)\(\);(?:CCAFTER\(\);)?return;")
INDIRECT = re.compile(r"\bDISPATCH\([^;]*\);(?:CCAFTER\(\);)?return;")
ADDRESS = re.compile(r"(?<=[(,=])&([a-z_]\w*)")
LOCAL = re.compile(r"\b(?:int|u8|u16|u32|u64|s8|s16|s32)\s+([a-z_]\w*)")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--lift", type=pathlib.Path, required=True)
    ap.add_argument("--show", type=int, default=12)
    a = ap.parse_args(argv)
    text = (a.lift / "lifted_mem.c").read_text()
    header, *funcs = FUNC.split(text)
    # Macros de la cabecera que toman la dirección de una bandera: usarlas cuenta igual que escribir &fx.
    macros = {m[1]: m[2] for m in re.finditer(r"(?m)^#define (\w+)\([^)]*\) .*?&(f[zncvx])\b", header)}
    uses = re.compile(r"\b(" + "|".join(map(re.escape, macros)) + r")\(") if macros else None
    edges, indirect, taken = {}, set(), {}
    for body in funcs:
        name = re.match(r"void f_([0-9a-f]+)", body)[1]
        edges[name] = set(TAIL.findall(body))
        if INDIRECT.search(body):
            indirect.add(name)
        local = set(LOCAL.findall(body)) | {"fz", "fn", "fc", "fv", "fx"}
        addr = set(ADDRESS.findall(body)) & local
        if uses:
            addr |= {macros[m] for m in uses.findall(body)}
        if addr:
            taken[name] = sorted(addr)

    def reach(start):
        """Rutinas a las que se llega desde start siguiendo solo saltos de cola directos."""
        seen, todo = set(), list(edges[start])
        while todo:
            f = todo.pop()
            if f in seen or f not in edges:
                continue
            seen.add(f)
            todo.extend(edges[f])
        return seen

    rows, cycles, through = [], 0, 0
    for name, addr in sorted(taken.items(), key=lambda kv: int(kv[0], 16)):
        if not edges[name] and name not in indirect:
            continue
        seen = reach(name)
        if name in seen:
            kind = "ciclo"
            cycles += 1
        elif name in indirect or seen & indirect:
            kind = "por despacho"
            through += 1
        else:
            kind = "sin ciclo"
        rows.append(dict(rutina=name, variables=addr, saltos_de_cola=len(edges[name]), alcanza=len(seen), clase=kind))
    out = dict(rutinas=len(funcs), con_saltos_de_cola=sum(1 for f in edges if edges[f] or f in indirect),
               saltos_de_cola_directos=len(TAIL.findall(text)), saltos_de_cola_calculados=len(INDIRECT.findall(text)),
               con_direccion_de_variable_local=len(taken), de_ellas_con_saltos_de_cola=len(rows),
               en_ciclo=cycles, ciclo_solo_por_despacho=through, detalle=rows)
    (a.lift / "tail_check.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    for r in rows[:a.show]:
        print(f"  f_{r['rutina']}: dirección de {','.join(r['variables'])}; {r['saltos_de_cola']} saltos de cola; {r['clase']}")
    print(json.dumps({k: v for k, v in out.items() if k != "detalle"}, ensure_ascii=False))
    if not rows:
        print(f"saltos de cola: {out['saltos_de_cola_directos']} directos y {out['saltos_de_cola_calculados']} calculados; "
              "ninguna rutina pasa la dirección de una variable local")
    else:
        print(f"saltos de cola: {len(rows)} rutinas con saltos de cola pasan la dirección de una variable local "
              f"({cycles} en un ciclo, {through} solo a través de un salto calculado)")
    return 1 if rows else 0


if __name__ == "__main__":
    sys.exit(main())
