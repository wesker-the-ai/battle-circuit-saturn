#!/usr/bin/env python3
"""Saca de MAME las imágenes de una grabación de la fase 3, para comparar con el modelo de vídeo del PC (fase 4).

uso: picture_run.py --capture f3-attract [--every 20] [--burst 3] [--first 0] [--no-crc] [--gfx] [--timeout S] [--dry-run]

Repite la grabación CAPTURA (misma ruta, EEPROM y palabras cambiadas, leídas de su run.json) con
tools/mame/pictures.lua y guarda, cada `every` fotogramas, `burst` imágenes seguidas (--every 0: ninguna), más la
suma CRC-32 de la imagen de todos los fotogramas (crcs.bin; --no-crc para no anotarla).
Con --gfx vuelca además la región de gráficos de MAME a work/dumps/batcir/gfx.bin (16 MB; hace falta una vez).

Salida: work/mame/v4-<nombre sin f3->/{pics.bin, crcs.bin, run.json, stdout.txt}. No pisa una carpeta que ya exista.
Las imágenes y los gráficos derivan del juego: se quedan en work/.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cps2saturn" / "tools"))
sys.dont_write_bytecode = True          # el clon del kit se queda como está
import cfg  # noqa: E402
import mame_golden_run  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(ROOT / "configs" / "batcir.yaml"))
    ap.add_argument("--capture", required=True)
    ap.add_argument("--every", type=int, default=20)
    ap.add_argument("--burst", type=int, default=3)
    ap.add_argument("--first", type=int, default=0)
    ap.add_argument("--last", help="último fotograma (por omisión, el de la grabación)")
    ap.add_argument("--name", help="nombre de la carpeta de salida (por omisión v4-<grabación sin f3->)")
    ap.add_argument("--gfx", action="store_true")
    ap.add_argument("--no-crc", action="store_true")
    ap.add_argument("--timeout", type=int, default=40000)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    src = ROOT / "work" / "mame" / a.capture
    info = json.loads((src / "run.json").read_text(encoding="utf-8"))
    os.environ.pop("CPS2SAT_NVRAM_BASELINE", None)
    if info.get("eeprom"):
        os.environ["CPS2SAT_NVRAM_BASELINE"] = str(ROOT / "work" / "nvram" / info["eeprom"])
    c = cfg.load(a.config)
    root = pathlib.Path(cfg.get(c, "paths.work") or ".") / "mame"
    name = a.name or "v4-" + a.capture.replace("f3-", "", 1)
    last = a.last or info["ultima_imagen"]
    cmd, env, out = mame_golden_run.build(c, name, root, info.get("ruta"), last, None, False, 400000)
    assert cmd[-2] == "-autoboot_script", cmd[-2:]
    env.pop("CPS2SAT_OUT", None)
    env["BC_PIC_DIR"] = out.as_posix()
    env["BC_PIC_EVERY"] = f"{a.every},{a.burst},{a.first}"
    if not a.no_crc:
        env["BC_PIC_CRC"] = "1"
    if a.gfx:
        env["BC_PIC_GFX"] = (ROOT / "work" / "dumps" / "batcir" / "gfx.bin").as_posix()
    pics = ROOT / "tools" / "mame" / "pictures.lua"
    pokes = info.get("palabras_cambiadas") or {}
    if pokes:
        cmd[-1] = str(ROOT / "tools" / "mame" / "poke_then.lua")
        env["BC_POKE"] = ",".join(f"{k}={v}" for k, v in sorted(pokes.items()))
        env["BC_THEN"] = pics.as_posix()
    else:
        cmd[-1] = str(pics)
    if a.dry_run:
        for k, v in env.items():
            print(f"{k}={v}")
        print(" ".join(f'"{x}"' if " " in x else x for x in cmd))
        return 0
    if out.exists():
        sys.exit(f"{out} ya existe: no se pisa")
    out.mkdir(parents=True)
    mame_golden_run.seed(c, out)
    start = time.time()
    with open(out / "stdout.txt", "w") as log:
        r = subprocess.run(cmd, env=dict(os.environ, **env), stdout=log, stderr=subprocess.STDOUT, timeout=a.timeout)
    pic, crc = out / "pics.bin", out / "crcs.bin"
    text = (out / "stdout.txt").read_text(errors="replace")
    report = dict(nombre=name, grabacion=a.capture, ruta=info.get("ruta"), eeprom=info.get("eeprom"),
                  palabras_cambiadas=pokes, ultima_imagen=last, cada=a.every, racha=a.burst, desde=a.first,
                  salida=r.returncode, bytes=pic.stat().st_size if pic.exists() else 0,
                  imagenes=(pic.stat().st_size // (24 + 384 * 224 * 4)) if pic.exists() else 0,
                  sumas=(crc.stat().st_size // 16) if crc.exists() else 0,
                  palabras_bien_leidas=text.count("leido bien"), segundos=round(time.time() - start))
    (out / "run.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False))
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
