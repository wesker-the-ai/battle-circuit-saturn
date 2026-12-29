#!/usr/bin/env python3
"""Sitios del mapa que le importan al núcleo de tareas nativo y al comprobador del PC (fase 3).

uso: host_sites.py --map NOMBRE [--dumps work/dumps/batcir] [--out ARCHIVO.json]

Recorre todas las instrucciones del mapa (work/static/NOMBRE/cfg.json) y apunta las que tocan a mano la pila o la
dirección de retorno, el registro de estado, el puntero de pila de usuario y los trap. Después comprueba lo que
runtime/bc_kernel_body.h y translator/kernel_abi.py dan por hecho; si algo no se cumple, lo dice y sale con 1:

  - no hay rutinas que sumen a su propia dirección de retorno (addq #n,(a7)): SKIP_RETURN está vacío
  - fuera del planificador nativo (0x1170..0x1379) nadie usa MOVE USP ni RTE, salvo el manejador de la interrupción
    de vídeo y el RTE suelto de los vectores sin uso
  - cada trap #n aparece una sola vez, y es uno de los que atiende el núcleo (0-6, 8 y 15) o el 7 de los errores
  - no hay STOP, RESET, RTR, TRAPV, CHK ni TAS
  - fuera del planificador, el registro de estado solo se escribe en el arranque (0xAA4 y 0x116C)

Solo imprime direcciones y cuentas; no copia instrucciones del ROM. La salida deriva del juego: se queda en work/.
"""
from __future__ import annotations

import argparse
import collections
import json
import pathlib
import re
import sys

import capstone

ROOT = pathlib.Path(__file__).resolve().parent.parent
KERNEL = range(0x1170, 0x137a)               # planificador y servicios de trap, nativos
TRAPS_SERVED = {0, 1, 2, 3, 4, 5, 6, 8, 15}
TRAP_ERROR = 7
SR_WRITES_OUTSIDE = {0xaa4, 0x116c}          # arranque: máscara 6 antes de las pruebas y modo supervisor antes del planificador
RTE_OUTSIDE = {0x172, 0xd48}                 # vector sin uso y fin del manejador de la interrupción de vídeo


def scan(cfg: dict, opcodes: bytes) -> dict:
    md = capstone.Cs(capstone.CS_ARCH_M68K, capstone.CS_MODE_M68K_000 | capstone.CS_MODE_BIG_ENDIAN)
    kinds = collections.defaultdict(list)
    for a in sorted(int(k, 16) for k in cfg["seen"]):
        i = next(md.disasm(opcodes[a:a + 12], a, 1), None)
        if i is None:
            kinds["sin desensamblar"].append(a)
            continue
        m = i.mnemonic.split(".")[0]
        ops = i.op_str.replace(" ", "")
        parts = re.split(r"[,()]", ops)
        if re.search(r"(?<![$0-9a-f])a7(?![0-9a-f])", ops):
            if m in ("addq", "subq", "addi", "subi", "add", "sub") and re.search(r",\(a7\)$", ops):
                kinds["suma a la direccion de retorno"].append(a)
            elif m in ("addq", "subq", "adda", "suba", "lea", "addi", "subi") and ops.endswith(",a7"):
                kinds[f"ajuste de a7 ({m})"].append(a)
            elif m in ("move", "movea") and ops.endswith(",a7"):
                kinds["carga de a7"].append(a)
            elif re.search(r",\(a7\)$|,\$[0-9a-f]+\(a7\)$", ops) and m not in ("tst", "cmp", "cmpi", "btst"):
                kinds[f"escribe en la pila sin apilar ({m})"].append(a)
            elif m in ("link", "unlk", "exg"):
                kinds[m].append(a)
        if m == "pea":
            kinds["pea"].append(a)
        if m == "trap":
            kinds[f"trap {int(ops.lstrip('#$'), 16)}"].append(a)
        if m in ("stop", "reset", "rtr", "trapv", "chk", "tas", "illegal"):
            kinds[m].append(a)
        if m == "rte":
            kinds["rte"].append(a)
        if "usp" in parts:
            kinds["move usp"].append(a)
        if "sr" in parts:
            kinds["escribe sr" if ops.endswith("sr") else "lee sr"].append(a)
        if "ccr" in parts:
            kinds["ccr"].append(a)
    return kinds


def verify(kinds: dict) -> list:
    bad = []

    def outside(name, allowed=()):
        return [a for a in kinds.get(name, []) if a not in KERNEL and a not in allowed]

    if kinds.get("suma a la direccion de retorno"):
        bad.append("hay rutinas que cambian su direccion de retorno: " + " ".join(f"{a:x}" for a in kinds["suma a la direccion de retorno"]))
    for name, allowed in (("move usp", ()), ("rte", RTE_OUTSIDE), ("escribe sr", SR_WRITES_OUTSIDE), ("lee sr", ())):
        hits = outside(name, allowed)
        if hits:
            bad.append(f"{name} fuera del planificador: " + " ".join(f"{a:x}" for a in hits))
    for name in ("stop", "reset", "rtr", "trapv", "chk", "tas", "illegal"):
        if kinds.get(name):
            bad.append(f"{name}: " + " ".join(f"{a:x}" for a in kinds[name]))
    for name, sites in kinds.items():
        if not name.startswith("trap "):
            continue
        n = int(name.split()[1])
        if n not in TRAPS_SERVED and n != TRAP_ERROR:
            bad.append(f"trap {n} sin servicio en el nucleo: " + " ".join(f"{a:x}" for a in sites))
        elif len(sites) != 1:
            bad.append(f"trap {n} aparece {len(sites)} veces: " + " ".join(f"{a:x}" for a in sites))
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--dumps", type=pathlib.Path, default=ROOT / "work" / "dumps" / "batcir")
    ap.add_argument("--out", type=pathlib.Path)
    a = ap.parse_args(argv)
    cfg = json.loads((ROOT / "work" / "static" / a.map / "cfg.json").read_text())
    kinds = scan(cfg, (a.dumps / "opcodes.bin").read_bytes())
    for name in sorted(kinds):
        sites = kinds[name]
        print(f"{len(sites):5d}  {name:42s} " + " ".join(f"{x:x}" for x in sites[:12]) + (" ..." if len(sites) > 12 else ""))
    bad = verify(kinds)
    out = a.out or ROOT / "work" / "host" / a.map / "sites.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dict(mapa=a.map, sitios={k: [f"{x:x}" for x in v] for k, v in sorted(kinds.items())},
                                   incumplido=bad), indent=1, ensure_ascii=False), encoding="utf-8")
    for b in bad:
        print("NO SE CUMPLE:", b)
    print("comprobaciones:", "FALLAN" if bad else "se cumplen")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
