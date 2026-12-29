#!/usr/bin/env python3
"""Qué escribe en el chip de sonido cada orden del juego (fase 4): canales, muestras y qué órdenes suenan igual.

uso: sound_chip.py [--jobs 8] [--window 8] [--batch 24] [--only 0041,015e] [--add] [--out work/sonido]

Como tools/sound_catalog.py (MAME sin imagen, las órdenes del censo una a una con su orden más repetida), pero aquí
no se mide el sonido: se apunta lo que el programa de sonido (Z80) escribe en el QSound mientras suena cada orden
(tools/mame/sound_probe.lua, BC_SOUND_QS) y se resume.

Registros del QSound (16 canales, n de 0 a 15): 8n+1 dirección de la muestra, 8n+2 tono (0x1000: 24.038 muestras
por segundo), 8n+3 arranque, 8n+4 largo del bucle, 8n+5 final, 8n+6 volumen; el banco del canal n va en 8(n-1);
0x80+n posición entre altavoces (0x110 + posición, de 0 a 0x20); 0xba+n envío al eco; 0x93 realimentación del eco.

Salida: work/sonido/chip.json. Por orden: canales que usa, hasta cuándo escribe en ellos (lo que la orden los tiene
ocupados), las notas (cada arranque de una muestra: cuándo, canal, banco, dirección, final, bucle, tono, volumen),
eco, y una firma: el resumen de todo lo que escribe sin contar la
posición ni las repeticiones, y la misma firma sin decir en qué canal. Dos órdenes con la misma firma sin canal
suenan igual. Deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import hashlib
import json
import pathlib
import shutil
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import sound_catalog  # noqa: E402

CHANNELS = 16


def read_chip(path: pathlib.Path) -> dict[int, list[tuple[int, int, int]]]:
    """chip.txt -> por índice de orden, las escrituras (microsegundos, registro, dato)."""
    by: dict[int, list] = collections.defaultdict(list)
    for line in path.read_text().splitlines():
        i, us, reg, data = line.split()
        by[int(i)].append((int(us), int(reg, 16), int(data, 16)))
    return by


def describe(writes: list[tuple[int, int, int]]) -> dict:
    bank = [0] * CHANNELS
    state = [dict() for _ in range(CHANNELS)]
    notes = []                                    # cada arranque de muestra
    open_note: dict[int, dict] = {}
    echo, pan = {}, {}
    touched = set()                               # canales en los que escribe, suenen o no
    busy_us = 0                                   # última vez que escribe en una voz: hasta ahí la orden ocupa sus canales
    last_us: dict[int, int] = {}                  # lo mismo, canal por canal
    kept = []                                     # para la firma
    last = {}
    for us, reg, data in writes:
        if reg >= 0x100:
            continue                              # cambio de banco del Z80
        if 0x80 <= reg <= 0x8f:
            pan[reg - 0x80] = data - 0x110
            continue
        if last.get(reg) != data or (reg < 0x80 and reg & 7 == 3):
            kept.append((reg, data))
            last[reg] = data
        if reg < 0x80:
            n, r = reg >> 3, reg & 7
            if r == 0:
                bank[(n + 1) % CHANNELS] = data & 0x7f
                continue
            state[n][r] = data
            touched.add(n)
            busy_us = us
            last_us[n] = us
            note = open_note.get(n)
            if r == 3 and data & 0x8000:         # arranca la muestra con lo que haya puesto
                note = dict(ms=us // 1000, canal=n, banco=bank[n], direccion=state[n].get(1, 0), final=state[n].get(5, 0),
                            bucle=state[n].get(4, 0), tonos=[], volumenes=[])
                notes.append(note)
                open_note[n] = note
            elif note and r == 2 and data and data not in note["tonos"]:
                note["tonos"].append(data)
            elif note and r == 6 and data not in note["volumenes"]:
                note["volumenes"].append(data)
        elif 0xba <= reg <= 0xc9 and data:
            echo[reg - 0xba] = data
    notes = [x for x in notes if x["tonos"] and any(x["volumenes"])]        # sin tono o sin volumen no suena
    for x in notes:
        x["volumen_max"] = max(x["volumenes"])
        x["volumenes"] = len(x["volumenes"])
        x["tono"] = x["tonos"][0]
        x["tonos"] = len(x["tonos"])
    # por canal: su primera nota (cuándo y cuál) y hasta cuándo escribe la orden en él
    tracks = {}
    for x in notes:
        if str(x["canal"]) not in tracks:
            tracks[str(x["canal"])] = dict(empieza_ms=x["ms"], banco=x["banco"], direccion=x["direccion"],
                                           acaba_ms=last_us.get(x["canal"], 0) // 1000)
    firm = hashlib.sha256(repr(kept).encode()).hexdigest()[:16]
    # la misma firma sin decir en qué canal: los canales se numeran por orden de aparición
    order: dict[int, int] = {}
    loose = []
    for reg, data in kept:
        if reg < 0x80:
            n = ((reg >> 3) + 1) % CHANNELS if reg & 7 == 0 else reg >> 3
            loose.append((order.setdefault(n, len(order)), reg & 7, data))
        elif 0xba <= reg <= 0xc9:
            loose.append((order.setdefault(reg - 0xba, len(order)), 8, data))
        else:
            loose.append((-1, reg, data))
    loose_firm = hashlib.sha256(repr(loose).encode()).hexdigest()[:16]
    simple = len(notes) == 1 and notes[0]["tonos"] == 1
    return dict(escrituras=len(writes), canales=sorted({x["canal"] for x in notes}), canales_tocados=sorted(touched),
                ocupado_ms=busy_us // 1000, pistas=tracks, arranques=len(notes), notas=notes[:12],
                una_nota_de_tono_fijo=simple,
                muestras_distintas=len({(x["banco"], x["direccion"], x["final"]) for x in notes}),
                eco_canales=sorted(echo), eco_max=max(echo.values(), default=0),
                posicion={str(n): p for n, p in sorted(pan.items())}, firma=firm, firma_sin_canal=loose_firm)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs" / "batcir.yaml"))
    ap.add_argument("--census", type=pathlib.Path, default=ROOT / "work" / "census" / "sonido")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "sonido")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--window", type=float, default=8.0)
    ap.add_argument("--batch", type=int, default=24)
    ap.add_argument("--only")
    ap.add_argument("--add", action="store_true", help="solo las órdenes que falten en chip.json; lo demás se queda como está")
    a = ap.parse_args(argv)
    began = time.time()
    c = sound_catalog.cfg.load(a.config)
    packets, stop, times = sound_catalog.orders(a.census)
    codes = sorted(packets)
    if a.only:
        codes = [int(x, 16) for x in a.only.split(",")]
    kept = json.loads((a.out / "chip.json").read_text(encoding="utf-8"))["ordenes"] if a.add else []
    codes = [code for code in codes if f"{code:04x}" not in {e["numero"] for e in kept}]
    if a.add and not codes:
        print("no falta ninguna orden en chip.json")
        return 0
    # las que siguen sonando, las que no calla la orden de callar y las que duran más que el tramo van solas:
    # lo que suena de ellas ensuciaría lo apuntado de las siguientes (tools/sound_catalog.py dice cuáles son)
    catalog_path = a.out / "catalogo.json"
    if not catalog_path.exists():
        sys.exit("falta el catálogo: tools/sound_catalog.py")
    catalog = {int(e["numero"], 16): e for e in json.loads(catalog_path.read_text(encoding="utf-8"))["ordenes"]}
    missing = [f"{code:04x}" for code in codes if code not in catalog]
    if missing:
        sys.exit("no están en el catálogo: " + " ".join(missing))
    alone = [code for code in codes if catalog[code]["clase"] == "sigue" or catalog[code]["corto"].get("suena_tras_callar")
             or (catalog[code]["dura_s"] or 0) > a.window - 0.5]
    rest = [code for code in codes if code not in set(alone)]
    groups = [[code] for code in alone] + [rest[i:i + a.batch] for i in range(0, len(rest), a.batch)]

    def one(k: int) -> dict[int, dict]:
        group = groups[k]
        wav, marks = sound_catalog.run_batch(c, a.out, f"chip-{k:03d}", [packets[code] for code in group], stop,
                                             a.window, chip=True)
        by = read_chip(wav.parent / "chip.txt")
        found = {code: describe(by.get(i, [])) for i, code in enumerate(group, 1)}
        shutil.rmtree(wav.parent)
        return found

    result: dict[int, dict] = {}
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for found in pool.map(one, range(len(groups))):
            result.update(found)
    entries = [dict(numero=f"{code:04x}", veces_en_el_censo=times[code], orden=packets[code].hex(), igual_que=[], **result[code])
               for code in codes]
    entries = sorted(kept + entries, key=lambda e: e["numero"])
    same = collections.defaultdict(list)
    for e in entries:
        if e["arranques"]:
            same[e["firma_sin_canal"]].append(e["numero"])
    for e in entries:
        e["igual_que"] = [o for o in same.get(e["firma_sin_canal"], []) if o != e["numero"]]
    sounding = [e for e in entries if e["arranques"]]
    total = dict(ordenes=len(entries), medidas_solas=len(alone), arrancan_alguna_muestra=len(sounding),
                 firmas_distintas=len({e["firma"] for e in sounding}),
                 sonidos_distintos=len({e["firma_sin_canal"] for e in sounding}),
                 por_canales_usados=dict(sorted(collections.Counter(len(e["canales"]) for e in sounding).items())),
                 canal_mas_bajo=dict(sorted(collections.Counter(min(e["canales"]) for e in sounding).items())),
                 con_una_nota_de_tono_fijo=sum(e["una_nota_de_tono_fijo"] for e in sounding),
                 con_eco=sum(bool(e["eco_canales"]) for e in sounding), ventana_s=a.window,
                 segundos=round(time.time() - began, 1))
    (a.out / "chip.json").write_text(json.dumps(dict(resumen=total, ordenes=entries), indent=1, ensure_ascii=False),
                                     encoding="utf-8")
    print(json.dumps(total, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
