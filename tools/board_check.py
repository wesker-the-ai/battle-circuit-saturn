#!/usr/bin/env python3
"""Valida el modelo de la placa (runtime/bc_board.h) contra las grabaciones de MAME y dice por dónde accede el
programa a cada dirección de la placa (fase 4).

uso: board_check.py --map NOMBRE [--captures f3-attract,...] [--jobs N]

Por cada grabación de la fase 3 pasa el comprobador del PC con el modelo de la placa a la sombra (bc_host --board,
con la EEPROM con que se grabó) y el censo de accesos (--io-sites). Después junta los censos y mira, en el C
traducido, si cada instrucción accede por dirección fija (en Saturn pasa por el modelo: IOR/IOW) o a través de un
registro de direcciones (en Saturn toca la memoria de la página, sin avisar a nadie). Eso lo dice el propio
comprobador: tools/build_host.py marca en la compilación los accesos por dirección fija.

Pasa si en todas las grabaciones el comprobador pasa, ninguna lectura del modelo difiere de la de MAME (las esperas
de la EEPROM se cuentan aparte), los bancos de objetos del modelo son iguales a los de MAME en todas las
interrupciones, no hay accesos a direcciones que el modelo no tiene y ninguna escritura que el modelo tiene que ver
(SIDE_EFFECTS) llega por un registro de direcciones.
Escribe work/host/NOMBRE/placa.json y work/host/NOMBRE/placa-sitios.txt. De paso deja en la carpeta de cada pasada
(runs/GRABACION-placa/rom.bin) por qué vista se leyó cada byte del ROM, que es lo que usa tools/saturn_image.py.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import json
import os
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
# Escrituras de las que el modelo tiene que enterarse en el momento: EEPROM, banco de objetos y base de la paleta.
SIDE_EFFECTS = {0x804040: "EEPROM y monedas", 0x8040e0: "banco de objetos", 0x80410a: "base de la paleta"}
NAMES = {0x400000: "salida de objetos", 0x618020: "RAM de sonido (resto de 618xxx)", 0x619000: "RAM de sonido (619xxx)",
         0x700000: "RAM de objetos por 700000", 0x708000: "RAM de objetos por 708000", 0x70a000: "repeticiones de 708000",
         0x660000: "RAM de ampliación", 0x804000: "mandos 1 y 2", 0x804010: "mandos 3 y 4", 0x804020: "sistema y EEPROM",
         0x804030: "volumen", 0x804040: "EEPROM y monedas", 0x8040a0: "8040A0", 0x8040b2: "8040B2", 0x8040e0: "banco de objetos"}


def name_of(address: int) -> str:
    if address in NAMES:
        return NAMES[address]
    if 0x804100 <= address < 0x804140:
        return f"CPS-A +{address - 0x804100:02X}"
    if 0x804140 <= address < 0x804180:
        return f"CPS-B +{address - 0x804140:02X}"
    if 0x618000 <= address < 0x61a000:
        return f"RAM de sonido {address:06X}"
    return f"{address:06X}"


def one(a, capture):
    info = json.loads((ROOT / "work" / "mame" / capture / "run.json").read_text(encoding="utf-8"))
    eeprom = str(ROOT / "work" / "nvram" / info["eeprom"] / "eeprom") if info.get("eeprom") else "-"
    sites = ROOT / "work" / "host" / a.map / "runs" / f"{capture}-placa" / "sitios.txt"
    sites.parent.mkdir(parents=True, exist_ok=True)
    cmd = [PY, "-B", "tools/host_run.py", "--map", a.map, "--golden", capture, "--tag", "placa", "--show", "0",
           "--board", eeprom, "--io-sites", str(sites), "--rom-census", str(sites.parent / "rom.bin")]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        return dict(grabacion=capture, error=(r.stdout + r.stderr)[-300:])
    keys = ("veredicto", "interrupciones", "placa_lecturas", "placa_distintas", "placa_esperas_de_la_eeprom",
            "placa_objetos_distintos", "placa_accesos_desconocidos", "eeprom_lecturas", "eeprom_escrituras",
            "eeprom_borrados", "segundos")
    row = dict(grabacion=capture, eeprom=info.get("eeprom") or "vacía", sitios=str(sites), **{k: res.get(k) for k in keys})
    row["pasa"] = bool(r.returncode == 0 and row["veredicto"] == "pasa" and row["placa_lecturas"]
                       and not row["placa_distintas"] and not row["placa_objetos_distintos"]
                       and not row["placa_accesos_desconocidos"])
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--captures")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) - 4))
    a = ap.parse_args(argv)
    if a.captures:
        captures = a.captures.split(",")
    else:
        captures = sorted(p.name for p in (ROOT / "work" / "mame").glob("f3-*") if (p / "golden3.bin").exists())
    start = time.time()
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(lambda c: one(a, c), captures))
    print(f"{'grabación':14} {'EEPROM':7} {'lecturas':>9} {'distintas':>9} {'esperas':>8} {'objetos':>8} {'descon.':>8} {'EEPROM l/e/b':>16}")
    for r in rows:
        if "error" in r:
            print(f"{r['grabacion']:14} ERROR {r['error']}")
            continue
        print(f"{r['grabacion']:14} {r['eeprom']:7} {r['placa_lecturas']:>9} {r['placa_distintas']:>9} "
              f"{r['placa_esperas_de_la_eeprom']:>8} {r['placa_objetos_distintos']:>8} {r['placa_accesos_desconocidos']:>8} "
              f"{r['eeprom_lecturas']:>6}/{r['eeprom_escrituras']}/{r['eeprom_borrados']}  {'pasa' if r['pasa'] else 'NO PASA'}")
    # Censo de sitios: (pc, dirección, clase, bytes) -> veces, sumando las grabaciones.
    census = collections.Counter()
    for r in rows:
        p = pathlib.Path(r.get("sitios", ""))
        if "error" in r or not p.exists():
            continue
        for line in p.read_text().split("\n"):
            f = line.split()
            if len(f) == 6:
                census[(int(f[0], 16), int(f[1], 16), f[2], int(f[3]), f[5])] += int(f[4])
    by_address = collections.defaultdict(lambda: dict(fija=0, registro=0, sitios_fija=set(), sitios_registro=set()))
    lines = []
    for (pc, address, kind, size, how), count in sorted(census.items(), key=lambda x: (x[0][1], x[0][2], x[0][0])):
        d = by_address[(address, kind)]
        d[how] += count
        d["sitios_" + how].add(pc)
        lines.append(f"{address:06x} {kind} {size} {pc:06x} {how} {count}")
    out_dir = ROOT / "work" / "host" / a.map
    (out_dir / "placa-sitios.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    table, bad_side = [], []
    print(f"\n{'dirección':34} {'':2} {'por dirección fija':>22} {'por registro':>22}")
    for (address, kind), d in sorted(by_address.items()):
        row = dict(direccion=f"{address:06x}", nombre=name_of(address), clase="lectura" if kind == "r" else "escritura",
                   por_direccion_fija=d["fija"], sitios_fija=len(d["sitios_fija"]),
                   por_registro=d["registro"], sitios_registro=sorted(f"{x:06x}" for x in d["sitios_registro"]))
        table.append(row)
        print(f"{name_of(address):34} {kind:2} {d['fija']:>12} en {len(d['sitios_fija']):>3} sit. {d['registro']:>12} en {len(d['sitios_registro']):>3} sit.")
        if kind == "w" and address in SIDE_EFFECTS and d["registro"]:
            bad_side.append(row)
    for row in bad_side:
        print(f"ESCRITURA CON EFECTO POR REGISTRO: {row['nombre']} en {row['sitios_registro']}")
    ok = bool(rows) and all(r.get("pasa") for r in rows) and not bad_side
    report = dict(mapa=a.map, pasa=ok, grabaciones=rows, direcciones=table,
                  escrituras_con_efecto_por_registro=bad_side, segundos=round(time.time() - start))
    (out_dir / "placa.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print("MODELO DE LA PLACA: " + ("PASA" if ok else "NO PASA") + f" ({report['segundos']} s)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
