#!/usr/bin/env python3
"""Compara la imagen de la placa que dibuja el PC con la de MAME, en todas las grabaciones (fase 4).

uso: picture_check.py --map NOMBRE [--captures f3-attract,f3-1p-s11,...] [--jobs N] [--every 200] [--burst 2]
                      [--census] [--keep-going]

Por cada grabación de la fase 3 (por omisión, todas las f3-* de work/mame/):
  1. si no están ya, saca de MAME sus imágenes (tools/picture_run.py): la suma CRC-32 de la imagen de todos los
     fotogramas y, cada `every` fotogramas, `burst` imágenes enteras;
  2. pasa la grabación por el comprobador del PC (tools/host_run.py) con el dibujo de la placa encendido
     (tools/host/bc_picture.c): cada fotograma se dibuja con la memoria que el comprobador ya ha visto igual a la de
     MAME y se compara, por la suma todos y píxel a píxel los guardados.
Con --census guarda además, por interrupción, lo que usa el vídeo (work/census/video/<grabación>.txt), para
tools/video_usage.py.

Pasa si en todas las grabaciones: el comprobador pasa, no hay sumas ni imágenes distintas ni sumas incoherentes, y
se ha comparado al menos el 99 % de los fotogramas. Escribe work/host/NOMBRE/imagenes.json.

Escrituras a medias (HALFWAY): la placa dibuja en el instante del borrado vertical y el 68000 toma la interrupción
al acabar la instrucción en curso. Si esa instrucción escribía en la RAM de vídeo, la imagen de MAME es de antes de
la escritura y la memoria que el comprobador compara, de después. Esos fotogramas se dibujan con la palabra de antes
(bc_host --pic-patch) y tienen que salir exactos como los demás; se cuentan aparte. Cómo se encontró el único que
hay, en docs/fase4-capa-saturn.md.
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

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
# grabación -> "fotograma:dirección:palabra de antes" (la instrucción de 0x8e87e, que borra una casilla del fondo 1)
HALFWAY = {"f3-4p-s23": "219639:9071a8:015d"}


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT)
    return r.returncode, r.stdout, r.stderr


def one(a, capture):
    name = "v4-" + capture.replace("f3-", "", 1)
    folder = ROOT / "work" / "mame" / name
    row = dict(grabacion=capture)
    if not (folder / "crcs.bin").exists():
        if folder.exists():
            return dict(row, error=f"{folder} existe pero sin crcs.bin: bórrala y repite")
        code, out, err = run([PY, "-B", "tools/picture_run.py", "--capture", capture, "--every", str(a.every),
                              "--burst", str(a.burst)])
        if code:
            return dict(row, error=f"picture_run salió con {code}: {(out + err)[-300:]}")
    info = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    extra = []
    if a.census:
        census = ROOT / "work" / "census" / "video"
        census.mkdir(parents=True, exist_ok=True)
        extra = ["--video-log", str(census / f"{capture}.txt")]
    if capture in HALFWAY:
        extra += ["--pic-patch", HALFWAY[capture]]
    code, out, err = run([PY, "-B", "tools/host_run.py", "--map", a.map, "--golden", capture, "--tag", "v4", "--show", "0",
                          "--gfx", str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin"),
                          "--pics", str(folder / "pics.bin"), "--crcs", str(folder / "crcs.bin"),
                          "--pic-out", str(ROOT / "work" / "host" / a.map / "runs" / f"{capture}-v4"), *extra])
    try:
        res = json.loads(out.strip().splitlines()[-1])
    except (IndexError, ValueError):
        return dict(row, error=f"host_run sin resultado (código {code}): {(out + err)[-300:]}")
    keys = ("veredicto", "interrupciones", "fotogramas_de_mame", "sumas_comparadas", "sumas_distintas",
            "sumas_incoherentes", "imagenes_guardadas", "imagenes_comparadas", "imagenes_distintas", "pixeles_distintos",
            "sin_interrupcion_propia", "sin_comparar", "control_de_capas_raro", "pantalla_girada",
            "paleta_fuera_de_la_ram", "imagenes_con_palabra_cambiada", "segundos", "ejecutable", "captura")
    row.update({k: res.get(k) for k in keys})
    row["imagenes_de_mame"] = dict(carpeta=f"work/mame/{name}", fotogramas=info.get("sumas"), guardadas=info.get("imagenes"))
    compared = row.get("sumas_comparadas") or 0
    total = row.get("fotogramas_de_mame") or 0
    row["pasa"] = bool(code == 0 and row.get("veredicto") == "pasa" and total and compared >= 0.99 * total
                       and not row.get("sumas_distintas") and not row.get("imagenes_distintas")
                       and not row.get("sumas_incoherentes") and (row.get("imagenes_comparadas") or 0) > 0)
    return row


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--captures")
    ap.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 4) - 4))
    ap.add_argument("--every", type=int, default=200)
    ap.add_argument("--burst", type=int, default=2)
    ap.add_argument("--census", action="store_true")
    a = ap.parse_args(argv)
    if a.captures:
        captures = a.captures.split(",")
    else:
        captures = sorted(p.name for p in (ROOT / "work" / "mame").glob("f3-*") if (p / "golden3.bin").exists())
    start = time.time()
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        rows = list(pool.map(lambda c: one(a, c), captures))
    total = dict(fotogramas=0, comparados=0, distintos=0, guardadas=0, pixel_a_pixel=0, pixeles_distintos=0, a_medias=0)
    print(f"{'grabación':14} {'fotogramas':>10} {'comparados':>10} {'distintos':>9} {'píxel a píxel':>13} {'distintas':>9} {'sin int.':>8}  ")
    for r in rows:
        if "error" in r:
            print(f"{r['grabacion']:14} ERROR: {r['error']}")
            continue
        print(f"{r['grabacion']:14} {r['fotogramas_de_mame']:>10} {r['sumas_comparadas']:>10} {r['sumas_distintas']:>9} "
              f"{r['imagenes_comparadas']:>13} {r['imagenes_distintas']:>9} {r['sin_interrupcion_propia']:>8}  "
              f"{'pasa' if r['pasa'] else 'NO PASA'}")
        total["fotogramas"] += r["fotogramas_de_mame"]
        total["comparados"] += r["sumas_comparadas"]
        total["distintos"] += r["sumas_distintas"]
        total["guardadas"] += r["imagenes_guardadas"]
        total["pixel_a_pixel"] += r["imagenes_comparadas"]
        total["pixeles_distintos"] += r["pixeles_distintos"]
        total["a_medias"] += r.get("imagenes_con_palabra_cambiada") or 0
    ok = all(r.get("pasa") for r in rows) and bool(rows)
    report = dict(mapa=a.map, pasa=ok, total=total, grabaciones=rows, segundos=round(time.time() - start))
    out = ROOT / "work" / "host" / a.map / "imagenes.json"
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"total: {total['fotogramas']} fotogramas, {total['comparados']} comparados por la suma, {total['distintos']} distintos; "
          f"{total['pixel_a_pixel']} imágenes píxel a píxel, {total['pixeles_distintos']} píxeles distintos; "
          f"{total['a_medias']} dibujados con una escritura a medias deshecha")
    print("IMAGEN DE LA PLACA: " + ("PASA" if ok else "NO PASA") + f" ({report['segundos']} s)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
