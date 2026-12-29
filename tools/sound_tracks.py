#!/usr/bin/env python3
"""Las pistas de música del disco, tocadas por el modelo de la placa de sonido en enteros (docs/parcheador.md).

uso: sound_tracks.py [--zips roms] [--music work/saturn/musica-mame] [--board work/parche/sonido] [--out work/saturn/musica]
                     [--jobs 8] [--only 2,17]

Hasta la v0.4.9 las pistas eran grabaciones de MAME (tools/sound_music.py). Aquí cada una sale del modelo de la placa
(tools/host/sound_board.c), al que se le manda la misma orden dos segundos después de encenderlo; su salida, a 312500/13
muestras por segundo, pasa a 44.100 con tools/host/sound_resample.c y una tabla nuestra (filtro-44100.bin), y de ahí a la
pista con tools/sound_exact.py: por tres, los picos doblados, el final apagándose. Todo con enteros: es lo que repite la
página del parcheador.

Lo que dura cada pista no se vuelve a medir: es lo que decidió tools/sound_music.py sobre las grabaciones (musica.json:
la entrada, las vueltas del bucle y el fundido, o lo que suena una sintonía). El programa de sonido es el mismo y cuenta
el tiempo igual.

Escribe en --out: pistaNN.raw (con los dos segundos de silencio delante, como las de antes), filtro-44100.bin y
musica.json (lo que lee tools/build_saturn.py y la receta del parcheador: por pista, las órdenes, los segundos de placa,
las muestras y el fundido; y cuánto se parece a la de antes). Deriva de las ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import math
import pathlib
import struct
import subprocess
import sys
import zlib
from fractions import Fraction

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import sem_audit  # noqa: E402
import sound_board_run  # noqa: E402
import sound_exact  # noqa: E402

RATE = 44100
SECTOR = 2352
PREGAP = 150
FRAME_S = 1 / 59.637
WITH = {"002e": ((1, "002f"),)}             # como tools/sound_music.py: la orden que el juego pide siempre con esa música
PHASES, TAPS = 64, 32


def filter_table() -> bytes:
    """La tabla de tools/host/sound_resample.c: un seno cardinal con ventana de Kaiser, cortado a 0,45 de la frecuencia
    más baja de las dos, en PHASES + 1 filas de TAPS coeficientes de 14 bits (cada fila suma 16.384)."""
    ratio = Fraction(RATE * 2496, 60000000)
    up, down = ratio.numerator, ratio.denominator
    taps = int(math.ceil(TAPS * max(1.0, down / up) / 2) * 2)
    cut = 0.45 * min(1.0, up / down) * 2
    rows = []
    for phase in range(PHASES + 1):
        k = np.arange(taps) - (taps // 2 - 1) - phase / PHASES
        u = np.clip(1 - (k / (taps / 2)) ** 2, 0, None)
        h = cut * np.sinc(cut * k) * np.i0(8.0 * np.sqrt(u)) / np.i0(8.0) * (np.abs(k) < taps / 2)
        q = np.round(h / h.sum() * 16384).astype(int)
        q[np.argmax(np.abs(q))] += 16384 - q.sum()
        rows.append(q)
    return b"PRSF" + struct.pack("<HHII", PHASES, taps, up, down) + b"".join(struct.pack(f"<{taps}h", *r) for r in rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zips", type=pathlib.Path, default=ROOT / "roms")
    ap.add_argument("--music", type=pathlib.Path, default=ROOT / "work" / "saturn" / "musica-mame",
                    help="las pistas grabadas de MAME (tools/sound_music.py): de ahí sale lo que dura cada una")
    ap.add_argument("--catalog", type=pathlib.Path, default=ROOT / "work" / "sonido" / "catalogo.json")
    ap.add_argument("--board", type=pathlib.Path, default=ROOT / "work" / "parche" / "sonido")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "saturn" / "musica")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--only")
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    files = sound_board_run.board(a.board, a.zips)
    exe = a.board / "sound_resample.exe"
    source = ROOT / "tools" / "host" / "sound_resample.c"
    if not exe.exists() or source.stat().st_mtime > exe.stat().st_mtime:
        r = subprocess.run([sem_audit.find_gcc(None), "-O2", "-w", "-o", str(exe), str(source)], capture_output=True, text=True)
        if r.returncode:
            sys.exit("tools/host/sound_resample.c no compila:\n" + r.stderr)
    table = a.out / "filtro-44100.bin"
    table.write_bytes(filter_table())
    old = json.loads((a.music / "musica.json").read_text(encoding="utf-8"))
    catalog = {e["numero"]: e for e in json.loads(a.catalog.read_text(encoding="utf-8"))["ordenes"]}
    only = {int(x) for x in a.only.split(",")} if a.only else None

    def one(t: dict) -> dict:
        code, number = t["orden"], t["pista"]
        sectors = t["bytes"] // SECTOR - PREGAP
        if t["una_vez"]:
            fade = int(0.05 * RATE)
            frames = round(t["suena_s"] * 100) * 441 + RATE // 2
        else:
            fade = int(t["fundido_s"] * RATE)
            loop = t["bucle"]
            frames = int(round((loop["entrada_us"] + loop["vueltas_en_la_pista"] * loop["periodo_us"]) * RATE / 1e6)) + fade
        if -(-frames * 4 // SECTOR) != sectors:          # la grabación se acababa antes: lo que mide la pista de antes
            frames = sectors * SECTOR // 4
        seconds = math.ceil(frames / RATE) + 2
        raw, at44 = a.out / f"placa{number:02d}.raw", a.out / f"placa{number:02d}-44.raw"
        cmd = [str(files["exe"]), "--program", str(files["program"]), "--samples", str(files["samples"]), "--dsp", str(files["dsp"]),
               "--packet", catalog[code]["orden"], "--seconds", str(seconds), "--boot", repr(sound_board_run.BOOT), "--raw", str(raw)]
        orders = [dict(orden=catalog[code]["orden"], a_los_s=0.0)]
        for frame, other in WITH.get(code, ()):
            cmd += ["--then", catalog[other]["orden"], "--after", repr(round(frame * FRAME_S, 6))]
            orders.append(dict(orden=catalog[other]["orden"], a_los_s=round(frame * FRAME_S, 6)))
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode or '"packet_taken":1' not in r.stdout:
            sys.exit(f"el modelo de la placa falla con la música {code}: {r.stdout} {r.stderr}")
        r = subprocess.run([str(exe), str(table), str(raw), str(at44)], capture_output=True, text=True)
        if r.returncode:
            sys.exit(f"sound_resample falla con la música {code}: {r.stderr}")
        raw.unlink()
        pcm = np.fromfile(at44, dtype="<i2", count=frames * 2).reshape(-1, 2)
        at44.unlink()
        sound, bent = sound_exact.track(pcm, frames, fade)
        data = bytes(PREGAP * SECTOR) + sound
        (a.out / f"pista{number:02d}.raw").write_bytes(data)
        # contra la pista de antes: los primeros 20 segundos, buscando el desfase, y el nivel de toda ella
        k = min(frames, RATE * 20)
        was = np.fromfile(a.music / f"pista{number:02d}.raw", dtype="<i2", offset=PREGAP * SECTOR).reshape(-1, 2).astype(np.float64)
        now = np.frombuffer(sound, dtype="<i2").reshape(-1, 2).astype(np.float64)
        best = (0.0, 0)
        for shift in range(-800, 801, 4):
            p = was[max(0, shift):k + min(0, shift), 0]
            q = now[max(0, -shift):k - max(0, shift), 0]
            d = math.sqrt(float((p * p).sum()) * float((q * q).sum()))
            alike = float((p * q).sum()) / d if d else 0.0
            if alike > best[0]:
                best = (alike, shift)
        m = min(len(was), len(now))
        block = RATE // 10
        ea = np.sqrt((was[:m // block * block, 0].reshape(-1, block) ** 2).mean(axis=1))
        eb = np.sqrt((now[:m // block * block, 0].reshape(-1, block) ** 2).mean(axis=1))
        return dict(pista=number, orden=code, ordenes=orders, una_vez=t["una_vez"], placa_s=seconds, muestras=frames, fundido=fade,
                    segundos=round(len(sound) / 4 / RATE, 2), silencio_previo_sectores=PREGAP, bytes=len(data), crc32=f"{zlib.crc32(sound) & 0xffffffff:08x}",
                    sha256=hashlib.sha256(data).hexdigest(), muestras_dobladas=bent,
                    contra_la_de_antes=dict(mismos_bytes=len(data) == t["bytes"], parecido_20_s=round(best[0], 4), desfase_muestras=best[1],
                                            envolvente_entera=round(float(np.corrcoef(ea, eb)[0, 1]), 4),
                                            nivel=round(float(np.sqrt((now[:m] ** 2).mean() / max((was[:m] ** 2).mean(), 1e-9))), 4)))

    todo = [t for t in old["pistas"] if only is None or t["pista"] in only]
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        done = list(pool.map(one, todo))
    report = a.out / "musica.json"
    kept = {d["pista"]: d for d in json.loads(report.read_text(encoding="utf-8"))["pistas"]} if only is not None and report.exists() else {}
    kept.update({d["pista"]: d for d in done})
    tracks = [kept[k] for k in sorted(kept)]
    c = [t["contra_la_de_antes"] for t in tracks]
    summary = dict(pistas=len(tracks), primera_pista=2, ganancia=sound_exact.GAIN, arranque_s=sound_board_run.BOOT, frecuencia=RATE,
                   segundos=round(sum(t["segundos"] for t in tracks), 1), bytes=sum(t["bytes"] for t in tracks),
                   silencio_previo_sectores=PREGAP, hechas_por="tools/sound_tracks.py", muestras_dobladas=sum(t["muestras_dobladas"] for t in tracks),
                   contra_las_de_antes=dict(todas_miden_lo_mismo=all(x["mismos_bytes"] for x in c),
                                            parecido_minimo=min(x["parecido_20_s"] for x in c),
                                            envolvente_minima=min(x["envolvente_entera"] for x in c),
                                            nivel=[min(x["nivel"] for x in c), max(x["nivel"] for x in c)]))
    report.write_text(json.dumps(dict(resumen=summary, pistas=tracks), indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))
    for t in tracks:
        x = t["contra_la_de_antes"]
        print(t["pista"], t["orden"], t["segundos"], x["parecido_20_s"], x["desfase_muestras"], x["envolvente_entera"], x["nivel"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
