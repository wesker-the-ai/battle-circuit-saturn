"""Censo de los registros de vídeo de la placa en las grabaciones de la fase 3 (MAME).

Lee el registro de entrada y salida de cada grabación (`golden3.bin.io.txt`) y cuenta, por registro de la placa
(página 0x8040xx de CPS-2 y registros CPS-A y CPS-B en 0x8041xx), qué valores escribe el juego, cuántas veces y en
qué interrupción por primera vez. Sirve para saber qué tiene que hacer la capa de vídeo de Saturn y qué no usa
nunca este juego.

    python tools/video_census.py --out work/census/video f3-attract f3-2p-s24 ...

Salida: `video.json` en --out y un resumen por pantalla. Solo direcciones y valores de registros de la placa.
"""
import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

CPS_A = {0x00: "base de objetos (CPS-1)", 0x02: "base del fondo 1", 0x04: "base del fondo 2",
         0x06: "base del fondo 3", 0x08: "base de la tabla de líneas", 0x0a: "base de la paleta",
         0x0c: "fondo 1 x", 0x0e: "fondo 1 y", 0x10: "fondo 2 x", 0x12: "fondo 2 y", 0x14: "fondo 3 x",
         0x16: "fondo 3 y", 0x18: "estrellas 1 x", 0x1a: "estrellas 1 y", 0x1c: "estrellas 2 x",
         0x1e: "estrellas 2 y", 0x20: "inicio de la tabla de líneas", 0x22: "control de vídeo"}
CPS_B = {0x26: "control de capas", 0x28: "máscara de prioridad 0", 0x2a: "máscara de prioridad 1",
         0x2c: "máscara de prioridad 2", 0x2e: "máscara de prioridad 3", 0x30: "control de paleta"}


def name(addr):
    if 0x804100 <= addr < 0x804140:
        return "CPS-A +%02x %s" % (addr - 0x804100, CPS_A.get(addr - 0x804100, ""))
    if 0x804140 <= addr < 0x804180:
        return "CPS-B +%02x %s" % (addr - 0x804140, CPS_B.get(addr - 0x804140, ""))
    return ""


def census(path, table, scroll):
    irq = 0
    last = {}
    with open(path, "r", encoding="ascii") as f:
        for line in f:
            if line[0] == "V":
                irq += 1
                continue
            if not line.startswith("w 804"):
                continue
            _, off, data, mask = line.split()
            off, data, mask = int(off, 16), int(data, 16), int(mask, 16)
            key = (off, mask)
            last[off] = data
            if off in (0x80410c, 0x80410e, 0x804110, 0x804112, 0x804114, 0x804116):
                s = scroll[off]
                s[0] = min(s[0], data)
                s[1] = max(s[1], data)
                s[2] += 1
                continue
            t = table[key]
            e = t.get(data)
            if e is None:
                t[data] = [1, irq]
            else:
                e[0] += 1
    return irq


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("captures", nargs="+")
    ap.add_argument("--out", default="work/census/video")
    a = ap.parse_args()
    out = ROOT / a.out
    out.mkdir(parents=True, exist_ok=True)
    report = {"grabaciones": {}}
    union = defaultdict(lambda: defaultdict(lambda: [0, None]))
    for cap in a.captures:
        table = defaultdict(dict)
        scroll = defaultdict(lambda: [0xffff, 0, 0])
        irqs = census(ROOT / "work" / "mame" / cap / "golden3.bin.io.txt", table, scroll)
        rep = {"interrupciones": irqs, "registros": {}, "desplazamientos": {}}
        for (off, mask), vals in sorted(table.items()):
            rep["registros"]["%06x/%04x" % (off, mask)] = {
                "%04x" % v: e for v, e in sorted(vals.items(), key=lambda kv: -kv[1][0])[:64]}
            rep["registros"]["%06x/%04x" % (off, mask)]["__distintos"] = len(vals)
            for v, e in vals.items():
                u = union[(off, mask)][v]
                u[0] += e[0]
                if u[1] is None:
                    u[1] = "%s@%d" % (cap, e[1])
        for off, s in sorted(scroll.items()):
            rep["desplazamientos"]["%06x" % off] = {"min": s[0], "max": s[1], "escrituras": s[2]}
        report["grabaciones"][cap] = rep
        print("%-12s %7d interrupciones, %d registros escritos" % (cap, irqs, len(table)), flush=True)
    report["union"] = {}
    print()
    for (off, mask), vals in sorted(union.items()):
        ordered = sorted(vals.items(), key=lambda kv: -kv[1][0])
        report["union"]["%06x/%04x" % (off, mask)] = {"%04x" % v: e for v, e in ordered[:256]}
        shown = ", ".join("%04x x%d" % (v, e[0]) for v, e in ordered[:10])
        more = "" if len(ordered) <= 10 else " ... (%d valores)" % len(ordered)
        print("%06x máscara %04x  %-38s %s%s" % (off, mask, name(off), shown, more))
    (out / "video.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    print("\nescrito", (out / "video.json").relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
