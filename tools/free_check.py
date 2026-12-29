#!/usr/bin/env python3
"""Compara la ejecución libre del PC (la máquina de Saturn) con las grabaciones de MAME, imagen a imagen (fase 4).

uso: free_check.py --build NOMBRE [--captures f3-attract,...] [--jobs N] [--stop N] [opciones de bc_free...]

La ejecución libre no puede ser igual a MAME byte a byte: la interrupción de vídeo no llega en el mismo punto (en
MAME cae donde cae; aquí, entre dos tareas y con el trabajo de la imagen hecho), así que las pilas y los registros
guardados difieren. Lo que sí tiene que coincidir, si la máquina y la regla de la interrupción son fieles, es lo
que el juego deja para cada imagen: la memoria de vídeo y de objetos al llegar la interrupción y el paquete de
sonido que entrega. Eso es lo que se compara, con las entradas que el programa leyó en MAME en cada interrupción.

Por grabación:
  1. bc_host contra MAME (con las dos vistas) apunta esas sumas por interrupción: --board, --frame-sums
  2. bc_free con la imagen única y el guion sacado de la grabación apunta las mismas: --frames
  3. se cuentan las interrupciones con la misma suma de vídeo y los paquetes de sonido iguales en la misma
     interrupción
No es una puerta de todo o nada (donde MAME interrumpió una imagen a medias las sumas pueden diferir un tiempo, y
una partida puede separarse del todo); dice hasta dónde hace el juego lo mismo. Escribe work/free/NOMBRE/mame.json.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import subprocess
import sys
import time

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable


def one(a, capture):
    info = json.loads((ROOT / "work" / "mame" / capture / "run.json").read_text(encoding="utf-8"))
    eeprom = str(ROOT / "work" / "nvram" / info["eeprom"] / "eeprom") if info.get("eeprom") else "-"
    n = min(int(info["interrupciones"]), a.stop or 1 << 30)
    host_dir = ROOT / "work" / "host" / a.build / "runs" / f"{capture}-sumas"
    host_dir.mkdir(parents=True, exist_ok=True)
    r1 = subprocess.run([PY, "-B", "tools/host_run.py", "--map", a.build, "--golden", capture, "--tag", "sumas", "--show", "0",
                         "--board", eeprom, "--frame-sums", str(host_dir / "sumas.bin"), "--max", str(n)],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
    free_dir = ROOT / "work" / "free" / a.build / f"{capture}-mame"
    r2 = subprocess.run([PY, "-B", "tools/free_run.py", "--build", a.build, "--from-capture", capture, "--stop", str(n),
                         "--tag", f"{capture}-mame", "--show", "0", "--frames", str(free_dir / "sumas.bin"), *a.rest],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
    try:
        host = json.loads(r1.stdout.strip().splitlines()[-1])
        free = json.loads(r2.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        return dict(grabacion=capture, error=(r1.stdout + r1.stderr + r2.stdout + r2.stderr)[-400:])
    m = np.frombuffer((host_dir / "sumas.bin").read_bytes(), ">u4").reshape(-1, 2)
    f = np.frombuffer((free_dir / "sumas.bin").read_bytes(), ">u4").reshape(-1, 2)
    k = min(len(m), len(f))
    same = m[:k, 0] == f[:k, 0]
    differ = np.flatnonzero(~same)
    # Tramo final igual: desde qué interrupción ya no vuelve a diferir.
    last_bad = int(differ[-1]) if differ.size else -1
    ms, fs = np.flatnonzero(m[:k, 1]), np.flatnonzero(f[:k, 1])
    sound_same = int(((m[:k, 1] == f[:k, 1]) & (m[:k, 1] != 0)).sum())
    seq_m, seq_f = m[ms, 1], f[fs, 1]
    q = min(len(seq_m), len(seq_f))
    seq_equal = int(np.argmax(seq_m[:q] != seq_f[:q])) if (seq_m[:q] != seq_f[:q]).any() else q
    return dict(grabacion=capture, interrupciones=k, mame=host.get("veredicto"), libre=free.get("veredicto"),
                video_iguales=int(same.sum()), video_distintas=int(differ.size),
                primera_distinta=int(differ[0]) if differ.size else None, ultima_distinta=last_bad if differ.size else None,
                sonido_mame=int(ms.size), sonido_libre=int(fs.size), sonido_iguales_en_su_interrupcion=sound_same,
                sonido_misma_secuencia_hasta=seq_equal,
                accesos_que_la_consola_haria_mal=int(free.get("accesos_por_registro_que_necesitan_el_modelo", 0))
                + int(free.get("lecturas_del_rom_por_la_vista_que_no_esta", 0)) + int(free.get("accesos_desconocidos_a_la_placa", 0)),
                interrupciones_por_pasadas_con_trabajo=free.get("interrupciones_por_pasadas_con_trabajo"),
                mas_instrucciones_sin_ceder=free.get("mas_instrucciones_sin_ceder"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True)
    ap.add_argument("--captures")
    ap.add_argument("--stop", type=int)
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) // 2 - 2))
    a, a.rest = ap.parse_known_args(argv)
    if a.captures:
        captures = a.captures.split(",")
    else:
        captures = sorted(p.name for p in (ROOT / "work" / "mame").glob("f3-*") if (p / "golden3.bin").exists())
    start = time.time()
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(lambda c: one(a, c), captures))
    print(f"{'grabación':13} {'interr.':>8} {'vídeo igual':>12} {'distintas':>9} {'primera':>8} {'última':>8} "
          f"{'sonido M/L':>12} {'iguales':>8} {'secuencia':>9} {'mal':>4}")
    for r in rows:
        if "error" in r:
            print(f"{r['grabacion']:13} ERROR {r['error']}")
            continue
        print(f"{r['grabacion']:13} {r['interrupciones']:>8} {r['video_iguales']:>12} {r['video_distintas']:>9} "
              f"{str(r['primera_distinta']):>8} {str(r['ultima_distinta']):>8} "
              f"{r['sonido_mame']:>6}/{r['sonido_libre']:<5} {r['sonido_iguales_en_su_interrupcion']:>8} "
              f"{r['sonido_misma_secuencia_hasta']:>9} {r['accesos_que_la_consola_haria_mal']:>4}  {r['libre']}")
    out = ROOT / "work" / "free" / a.build / "mame.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(dict(construccion=a.build, grabaciones=rows, segundos=round(time.time() - start)),
                              indent=1, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
