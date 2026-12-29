#!/usr/bin/env python3
"""Comprueba la convergencia de un mapa estático de código (fase 2 del kit) y la contrasta con lo ejecutado en MAME.

uso: map_check.py --cfg CFG.json [--lifted lifted_mem.c] [--runs work/mame/A/exec ...] [--list] [--json SALIDA.json]

Estático: cortes del recorrido (instrucción ilegible, solape, tabla de saltos sin reconocer), instrucciones que
empiezan dentro de otra, cuánto del mapa sale solo de candidatas (barrido y punteros) y, con --lifted, funciones
llamadas que no existen e instrucciones que el traductor no sabe emitir.
Dinámico (por cada grabación con censo): instrucciones ejecutadas fuera del mapa, destinos de saltos calculados
que no son entrada de función y destinos de tabla que el mapa no tiene en esa tabla.
Sale con código 1 si queda algo sin resolver en el nivel seguro o en lo ejecutado.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys

import capstone

MD = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_M68K_000 | capstone.CS_MODE_BIG_ENDIAN)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", required=True, type=pathlib.Path)
    ap.add_argument("--opcodes", type=pathlib.Path, default=pathlib.Path("work/dumps/batcir/opcodes.bin"))
    ap.add_argument("--lifted", type=pathlib.Path)
    ap.add_argument("--runs", nargs="*", type=pathlib.Path, default=[])
    ap.add_argument("--list", action="store_true", help="lista cada corte con su instrucción")
    ap.add_argument("--json", type=pathlib.Path)
    a = ap.parse_args(argv)
    rom = a.opcodes.read_bytes()
    d = json.loads(a.cfg.read_text())
    seen = {int(k, 16): v for k, v in d["seen"].items()}
    funcs = set(d["funcs"])
    tables = {int(k, 16): set(v) for k, v in d["tables"].items()}
    cand = set(d.get("candidate_only", []))
    vectors = {int(k, 16) for k, v in d.get("roots", {}).items() if v.startswith("vec")}

    def dis(addr):
        i = next(MD.disasm(rom[addr:addr + 12], addr, 1), None)
        return f"{i.mnemonic} {i.op_str}" if i else "(no se descodifica)"

    out: dict = {}
    # ---- estático ----
    inner, owners = set(), {}
    for addr, n in seen.items():
        for k in range(addr + 2, addr + n, 2):
            inner.add(k)
            owners.setdefault(k, []).append(addr)
    out["instrucciones"] = len(seen)
    out["bytes"] = sum(seen.values())
    out["entradas"] = len(funcs)
    out["solo_de_candidatas"] = dict(instrucciones=len(cand), bytes=sum(seen[x] for x in cand if x in seen))
    out["empiezan_dentro_de_otra"] = sum(1 for x in seen if x in inner)
    kinds: dict[str, list] = {}
    for p in d.get("problems", []):
        kinds.setdefault(("" if p.get("tier", 0) == 0 else "candidata_") + p["kind"], []).append(p)
    out["cortes"] = {k: len(v) for k, v in sorted(kinds.items())}
    reg_sites = d.get("unresolved_sites", [])
    out["saltos_por_registro"] = dict(seguros=sum(1 for s in reg_sites if s.get("tier", 0) == 0),
                                      candidatos=sum(1 for s in reg_sites if s.get("tier", 0) != 0))
    if a.lifted:
        text = a.lifted.read_text()
        defs = set(re.findall(r"^void f_([0-9a-z]+)\(void\)\{", text, re.M))
        refs = set(re.findall(r"\bf_([0-9a-f]+)\(\)", text))
        # trap #n del juego: servicios del núcleo de tareas; los pone el runtime (fase 3), no el traductor
        traps = sorted(set(re.findall(r"\bf_(trap\d+)\(\)", text)), key=lambda x: int(x[4:]))
        missing = sorted(refs - defs)
        unh = sorted(set(re.findall(r"UNHANDLED\(0x([0-9a-f]+)\)", text)), key=lambda x: int(x, 16))
        out["traducido"] = dict(funciones=len(defs), llamadas_a_funciones_que_no_existen=missing,
                                servicios_del_nucleo=traps,
                                instrucciones_sin_emitir=unh, sysreg=text.count("SYSREG();"), rte=text.count("RTE();"),
                                despachos=text.count("DISPATCH("), badjump=text.count("BADJUMP("))
    # ---- dinámico ----
    runs = {}
    tot_out, tot_tgt, tot_tab, tot_odd = set(), {}, {}, {}
    pc_sites, rts_sites, calls, computed = {}, set(), set(), set()
    for addr in seen:
        i = next(MD.disasm(rom[addr:addr + 12], addr, 1), None)
        if i is None:
            continue
        mn = i.mnemonic.split(".")[0]
        if mn == "rts":
            rts_sites.add(addr)
        elif mn in ("jsr", "bsr"):
            calls.add(addr + i.size)          # dirección de retorno de una llamada
        if mn in ("jmp", "jsr") and not re.fullmatch(r"\$[0-9a-f]+(\.[lw]|\(pc\))?", i.op_str.strip()):
            computed.add(addr)
            m = re.search(r"\$([0-9a-f]+)\(pc,\s*[ad]\d\.([wl])", i.op_str)
            if m:
                pc_sites[addr] = int(m[1], 16)
                if m[2] != "w":
                    out.setdefault("indices_largos", []).append(f"{addr:x}")
    out["saltos_calculados"] = dict(por_tabla=len(pc_sites), por_registro=len(computed) - len(pc_sites),
                                    por_tabla_sin_tabla=sum(1 for s, t in pc_sites.items() if t not in tables))
    seen_sites = set()
    for run in a.runs:
        name = run.parent.name
        executed = {int(l.split()[0], 16) for l in (run / "exec-final.txt").read_text().splitlines()}
        outside = sorted(x for x in executed if x not in seen and x != 0)
        bad_t, bad_tab, odd, pairs, rets = {}, {}, {}, 0, 0
        tg = run / "targets.txt"
        if tg.exists():
            for line in tg.read_text().splitlines():
                s, t, n = line.split()
                s, t = int(s, 16), int(t, 16)
                if t in vectors:              # la interrupción entra entre dos instrucciones: no es un salto
                    continue
                if s in rts_sites:            # un retorno normal vuelve a la instrucción que sigue a una llamada
                    rets += 1
                    if t not in calls:
                        odd.setdefault(s, set()).add(t)
                    continue
                pairs += 1
                seen_sites.add(s)
                if s in pc_sites and pc_sites[s] in tables:
                    if t not in tables[pc_sites[s]]:
                        bad_tab.setdefault(s, set()).add(t)
                elif t not in funcs:
                    bad_t.setdefault(s, set()).add(t)
        runs[name] = dict(ejecutadas=len(executed), fuera_del_mapa=len(outside), parejas_sitio_destino=pairs,
                          destinos_que_no_son_entrada=sum(len(v) for v in bad_t.values()),
                          destinos_fuera_de_su_tabla=sum(len(v) for v in bad_tab.values()),
                          retornos=rets, retornos_raros=sum(len(v) for v in odd.values()),
                          ejecutadas_solo_de_candidatas=len(executed & cand))
        tot_out |= set(outside)
        for acc, src in ((tot_tgt, bad_t), (tot_tab, bad_tab), (tot_odd, odd)):
            for s, v in src.items():
                acc.setdefault(s, set()).update(v)
    out["grabaciones"] = runs
    out["sitios_calculados_vistos"] = dict(vistos=len(seen_sites & computed), de=len(computed),
                                           nunca_ejecutados=len(computed - seen_sites) if seen_sites else None)
    out["ejecutado_fuera_del_mapa"] = [f"{x:x}" for x in sorted(tot_out)]
    out["destinos_que_no_son_entrada"] = {f"{s:x}": sorted(f"{t:x}" for t in v) for s, v in sorted(tot_tgt.items())}
    out["destinos_fuera_de_su_tabla"] = {f"{s:x}": sorted(f"{t:x}" for t in v) for s, v in sorted(tot_tab.items())}
    out["retornos_raros"] = dict(sitios=len(tot_odd), parejas=sum(len(v) for v in tot_odd.values()),
                                 nota="rts que no vuelve tras una llamada: asunto del núcleo de tareas, fase 3")
    out["_retornos_raros_detalle"] = {f"{s:x}": sorted(f"{t:x}" for t in v) for s, v in sorted(tot_odd.items())}

    print(json.dumps({k: v for k, v in out.items() if k != "grabaciones" and not k.startswith("_")}, indent=1, ensure_ascii=False))
    for name, r in runs.items():
        print(f"  {name}: {json.dumps(r, ensure_ascii=False)}")
    if a.list:
        for kind, items in sorted(kinds.items()):
            print(f"-- {kind} ({len(items)})")
            for p in items:
                after = p.get("after")
                extra = f"   tras {after:x}: {dis(after)}" if after is not None else ""
                print(f"   {p['address']:06x}  {dis(p['address'])}{extra}")
    hard = [k for k, v in out["cortes"].items() if not k.startswith("candidata_") and v]
    tr = out.get("traducido", {})
    # Un solape se explica si la instrucción, o todas las que la contienen, están en overlaps.txt (vistas en MAME).
    ov = set(d.get("overlaps", []))
    unexplained = sorted(x for x in seen if x in inner and x not in ov and any(o not in ov for o in owners[x]))
    out["solapes_verdaderos"] = [f"{x:x}" for x in sorted(ov)]
    out["solapes_sin_explicar"] = [f"{x:x}" for x in unexplained]
    failed = bool(hard or unexplained or tot_out or tot_tgt or tot_tab
                  or out["saltos_calculados"]["por_tabla_sin_tabla"] or out.get("indices_largos")
                  or tr.get("llamadas_a_funciones_que_no_existen") or tr.get("instrucciones_sin_emitir"))
    out["convergencia"] = "queda algo sin resolver" if failed else "limpia"
    print("solapes verdaderos:", out["solapes_verdaderos"], "| sin explicar:", len(unexplained))
    print("CONVERGENCIA:", out["convergencia"])
    if a.json:
        a.json.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
