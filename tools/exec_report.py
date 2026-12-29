#!/usr/bin/env python3
"""Resume censos de ejecución (tools/mame/exec_tap.lua) frente a un mapa estático de código.

uso: exec_report.py --cfg CFG.json [--sizes sizes.json ...] [--idle LO-HI] [--out DIR] [--segments] RUN [RUN ...]

RUN es la carpeta exec de una grabación. Para cada una y para la unión: instrucciones y bytes ejecutados, cuántos
caen fuera del mapa estático, funciones tocadas con sus bytes de 68000 y de SH-2 (según cada sizes.json de
sh2_measure.py), destinos de saltos calculados que el mapa no conoce y trabajo por imagen sin contar la espera.
Con --out escribe report.json, roots_dynamic.txt (raíces nuevas para el mapa) y touched.txt (funciones tocadas).
Una función va de su entrada a la entrada siguiente del mapa.
"""
from __future__ import annotations

import argparse
import bisect
import json
import pathlib
import re
import statistics
import sys

import capstone

MD = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_M68K_000 | capstone.CS_MODE_BIG_ENDIAN)


def read_counts(path: pathlib.Path) -> dict[int, int]:
    out = {}
    for line in path.read_text().splitlines():
        a, n = line.split()
        out[int(a, 16)] = int(n)
    return out


def pct(values, q):
    if not values:
        return 0
    s = sorted(values)
    return s[min(len(s) - 1, int(q * len(s)))]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cfg", required=True, type=pathlib.Path)
    ap.add_argument("--sizes", type=pathlib.Path, action="append", default=[])
    ap.add_argument("--opcodes", type=pathlib.Path, default=pathlib.Path("work/dumps/batcir/opcodes.bin"))
    ap.add_argument("--idle", default="1170-11be")
    ap.add_argument("--out", type=pathlib.Path)
    ap.add_argument("--segments", action="store_true", help="tabla por tramos entre volcados")
    ap.add_argument("runs", nargs="+", type=pathlib.Path)
    a = ap.parse_args(argv)
    rom = a.opcodes.read_bytes()
    d = json.loads(a.cfg.read_text())
    seen = {int(k, 16): v for k, v in d["seen"].items()}
    funcs = sorted(d["funcs"])
    fset = set(funcs)
    vectors = {int(k, 16) for k, v in d.get("roots", {}).items() if v.startswith("vec")}
    order = sorted(seen)
    fbytes = {}
    for addr in order:
        k = bisect.bisect_right(funcs, addr) - 1
        if k >= 0:
            fbytes[funcs[k]] = fbytes.get(funcs[k], 0) + seen[addr]
    sizes = [(p.parent.name, json.loads(p.read_text())["funciones"]) for p in a.sizes]
    if sizes:                                   # el traductor añade entradas (código compartido): cuentan como funciones
        funcs = sorted(set(funcs) | {int(k, 16) for k in sizes[0][1]})
        fset = set(funcs)
        fbytes = {}
        for addr in order:
            k = bisect.bisect_right(funcs, addr) - 1
            if k >= 0:
                fbytes[funcs[k]] = fbytes.get(funcs[k], 0) + seen[addr]
    idle_lo, idle_hi = (int(x, 16) for x in a.idle.split("-"))
    tables = {int(k, 16): set(v) for k, v in d["tables"].items()}
    site_kind: dict[int, tuple] = {}

    def kind_of(site):
        """('pc', T) salto por tabla relativa a PC; ('reg',) salto por registro; ('rts',) retorno; ('otro',)."""
        if site not in site_kind:
            i = next(MD.disasm(rom[site:site + 12], site, 1), None)
            m = i.mnemonic.split(".")[0] if i else ""
            pc = re.search(r"\$([0-9a-f]+)\(pc,", i.op_str) if i else None
            site_kind[site] = ("rts",) if m == "rts" else ("pc", int(pc[1], 16)) if pc and m in ("jmp", "jsr") else \
                ("reg",) if m in ("jmp", "jsr") else ("otro",)
        return site_kind[site]

    def after_call(t):
        """El destino de un rts normal es la instrucción que sigue a una llamada."""
        for k in (2, 4, 6):
            if seen.get(t - k) == k:
                i = next(MD.disasm(rom[t - k:t - k + 12], t - k, 1), None)
                if i is not None and i.mnemonic.split(".")[0] in ("jsr", "bsr"):
                    return True
        return False

    def owner(addr):
        k = bisect.bisect_right(funcs, addr) - 1
        return funcs[k] if k >= 0 else None

    def size_of(addr):
        if addr in seen:
            return seen[addr]
        i = next(MD.disasm(rom[addr:addr + 12], addr, 1), None)
        return i.size if i else 2

    def summary(executed: set[int]) -> dict:
        inside = executed & seen.keys()
        outside = sorted(executed - seen.keys())
        touched = {owner(x) for x in inside} - {None}
        out = dict(instrucciones=len(executed), bytes=sum(size_of(x) for x in executed),
                   fuera_del_mapa=len(outside), bytes_fuera=sum(size_of(x) for x in outside),
                   funciones=len(touched), bytes_68000_funciones=sum(fbytes.get(f, 0) for f in touched))
        for name, table in sizes:
            out[f"sh2_{name}"] = sum(table.get(f"{f:x}", 0) for f in touched)
        return out, touched, outside

    report, union, union_targets = {}, set(), {}
    odd_returns: dict[int, set] = {}
    rts_sites, rts_pairs = set(), 0
    for run in a.runs:
        name = run.parent.name
        dumps = sorted(run.glob("exec-[0-9]*.txt"))
        final = read_counts(run / "exec-final.txt")
        final.pop(0, None)                     # CURPC vale 0 antes de la primera instrucción: no es código
        executed = set(final)
        union |= executed
        r, touched, _ = summary(executed)
        # trabajo por imagen: lecturas de código que no son del bucle de espera
        rows = [tuple(map(int, l.split()))[:4] for l in (run / "frames.txt").read_text().splitlines() if l.count(" ") in (3, 5)]
        full = [tuple(map(int, l.split())) for l in (run / "frames.txt").read_text().splitlines() if l.count(" ") == 5]
        if full:
            work = [x[4] - x[5] for x in full]
            r["trabajo_instrucciones"] = dict(media=round(statistics.fmean(work)), p50=pct(work, .5), p95=pct(work, .95),
                                              p99=pct(work, .99), max=max(work), total_media=round(statistics.fmean(x[4] for x in full)))
        busy = [t - i for _, t, i, _ in rows]
        fetch_busy = sum(n for pc, n in final.items() if not idle_lo <= pc <= idle_hi)
        exec_busy = sum(n / max(1, size_of(pc) // 2) for pc, n in final.items() if not idle_lo <= pc <= idle_hi)
        r["imagenes"] = len(rows)
        r["lecturas_por_instruccion"] = round(fetch_busy / exec_busy, 3) if exec_busy else 0
        r["trabajo_lecturas"] = dict(media=round(statistics.fmean(busy)), p50=pct(busy, .5), p95=pct(busy, .95),
                                     p99=pct(busy, .99), max=max(busy), total_media=round(statistics.fmean(t for _, t, _, _ in rows)))
        worst = sorted(rows, key=lambda x: x[2] - x[1])[:5]
        r["imagenes_mas_cargadas"] = [f for f, _, _, _ in worst]
        tg = run / "targets.txt"
        new_t = set()
        if tg.exists():
            for line in tg.read_text().splitlines():
                s, t, n = line.split()
                s, t = int(s, 16), int(t, 16)
                if t in vectors:
                    continue
                k = kind_of(s)
                if k[0] == "rts":              # retornos: solo interesan los que no vuelven tras una llamada
                    rts_sites.add(s)
                    rts_pairs += 1
                    if not after_call(t):
                        odd_returns.setdefault(s, set()).add(t)
                    continue
                union_targets.setdefault(s, set()).add(t)
                if (k[0] == "pc" and k[1] in tables and t not in tables[k[1]]) or (not (k[0] == "pc" and k[1] in tables) and t not in fset):
                    new_t.add((s, t))
        r["destinos_calculados_nuevos"] = len(new_t)
        if a.segments:
            seg, prev, prev_touched = [], {}, set()
            for p in dumps + [run / "exec-final.txt"]:
                cur = read_counts(p)
                active = {pc for pc, n in cur.items() if n != prev.get(pc, 0)}
                t_now = {owner(x) for x in active if x in seen} - {None}
                t_all = {owner(x) for x in cur if x in seen} - {None}
                seg.append(dict(hasta=p.stem.split("-")[1], funciones_activas=len(t_now),
                                bytes_activos=sum(fbytes.get(f, 0) for f in t_now),
                                funciones_acumuladas=len(t_all), nuevas=len(t_all - prev_touched)))
                prev, prev_touched = cur, t_all
            r["tramos"] = seg
        report[name] = r
    r, touched, outside = summary(union)
    report["union"] = r
    def falls_through(addr):
        i = next(MD.disasm(rom[addr:addr + 12], addr, 1), None)
        return i is not None and i.mnemonic.split(".")[0] not in ("bra", "jmp", "rts", "rte", "rtr", "stop")

    # raíz nueva: instrucción ejecutada fuera del mapa a la que no se llega cayendo desde la anterior
    starts = [x for x in outside if not any((x - k) in union and size_of(x - k) == k and falls_through(x - k)
                                            for k in (2, 4, 6, 8, 10))]
    # Destinos de saltos calculados. Por tabla relativa a PC: si no está en la tabla va a targets (el mapa se lo
    # suma a la tabla). Por registro, o sin tabla: tiene que ser entrada de función, así que va a las raíces.
    new_targets, new_pairs = set(), set()
    for s, ts in union_targets.items():
        k = kind_of(s)
        for t in ts:
            if k[0] == "pc" and k[1] in tables:
                if t not in tables[k[1]]:
                    new_pairs.add((s, t))
            elif t not in fset:
                new_targets.add(t)
    new_targets = sorted(new_targets)
    # Raíces candidatas (barrido, punteros) que se han visto ejecutándose: pasan a ser seguras.
    cand_kinds = ("scan_abs", "scan_bsr", "auto", "scan_table_op", "scan_table_pr")
    promoted = sorted(int(k, 16) for k, v in d.get("roots", {}).items() if v.startswith(cand_kinds) and int(k, 16) in union)
    r["raices_candidatas_ejecutadas"] = len(promoted)
    r["raices_nuevas"] = len(set(starts) | set(new_targets))
    r["destinos_fuera_de_su_tabla"] = len(new_pairs)
    r["sitios_con_destinos"] = len(union_targets)
    r["retornos"] = dict(sitios_rts=len(rts_sites), parejas=rts_pairs, sitios_con_retorno_raro=len(odd_returns),
                         retornos_raros=sum(len(v) for v in odd_returns.values()))
    for name, rr in report.items():
        seg = rr.pop("tramos", None)
        print(name, json.dumps(rr, ensure_ascii=False))
        if seg:
            for s in seg:
                print("   ", json.dumps(s, ensure_ascii=False))
    if a.out:
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
        (a.out / "roots_dynamic.txt").write_text(" ".join(f"{x:x}" for x in sorted(set(starts) | set(new_targets))) + "\n", encoding="ascii")
        (a.out / "roots_executed.txt").write_text(" ".join(f"{x:x}" for x in promoted) + "\n", encoding="ascii")
        (a.out / "touched.txt").write_text(" ".join(f"{x:x}" for x in sorted(touched)) + "\n", encoding="ascii")
        (a.out / "targets.json").write_text(json.dumps({f"{s:x}": sorted(f"{t:x}" for t in ts) for s, ts in sorted(union_targets.items())}, indent=0), encoding="ascii")
        (a.out / "targets_dynamic.txt").write_text("".join(f"{s:x} {t:x}\n" for s, t in sorted(new_pairs)), encoding="ascii")
        (a.out / "returns_odd.json").write_text(json.dumps({f"{s:x}": sorted(f"{t:x}" for t in ts) for s, ts in sorted(odd_returns.items())}, indent=0), encoding="ascii")
    return 0


if __name__ == "__main__":
    sys.exit(main())
