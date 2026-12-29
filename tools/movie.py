#!/usr/bin/env python3
"""Vídeo con sonido de una pasada en el emulador, para ver y oír el juego sin encenderlo (fase 4).

uso: movie.py --build work/saturn/NOMBRE --out work/capturas/ALGO.mp4 --frames N [--from F] [--tag T] [--quality C]
              [--ffmpeg PROGRAMA] [-- argumentos de tools/saturn_run.py]

Lanza tools/saturn_run.py con Ymir, el que está ajustado al ritmo de una consola, en su versión que graba
(deps/ymir-consola/video): cada imagen que saca va directa al codificador. El sonido es el que sale del SCSP del emulador,
efectos y pistas de CD, y entra a la vez que la imagen: los dos se cuentan desde que se enciende la consola.

La imagen va a 59,94 por segundo, como la de la consola, y con la forma que tiene en un televisor de 4:3. Ningún vídeo de
aquí dice cómo va en una consola: dice cómo va en el emulador.

El codificador es ffmpeg, el que haya: --ffmpeg, «ffmpeg» en work/local.json o el del PATH. Si puede, usa el de la tarjeta
gráfica (--encoder h264_nvenc), que no le quita tiempo al procesador.

Lo que sale lleva imágenes y sonido del juego: se queda en work/ y no se publica.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time
import wave

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
RATE = "60000/1001"
SIZE = (352, 224)
SHAPE = "scale=1408:896:flags=neighbor,scale=1280:960:flags=area:out_color_matrix=bt709:out_range=tv,setsar=1,format=yuv420p"
COLOURS = ["-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv"]


def encoder(name: str, quality: int) -> list:
    if name == "h264_nvenc":
        return ["-c:v", name, "-preset", "p5", "-rc", "vbr", "-cq", str(quality), "-b:v", "0"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(quality), "-threads", "4"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True, type=pathlib.Path)
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--frames", required=True, type=int)
    ap.add_argument("--from", dest="first", type=int, default=690, help="la primera imagen; antes solo está el logotipo de la consola")
    ap.add_argument("--tag", default="video")
    ap.add_argument("--quality", type=int, default=21, help="menos es mejor y ocupa más")
    ap.add_argument("--encoder", choices=("h264_nvenc", "libx264"), default="libx264")
    ap.add_argument("--ffmpeg")
    ap.add_argument("rest", nargs="*", help="detrás de --, para tools/saturn_run.py")
    a = ap.parse_args(argv)
    local = json.loads((ROOT / "work" / "local.json").read_text(encoding="utf-8"))
    ffmpeg = a.ffmpeg or local.get("ffmpeg") or shutil.which("ffmpeg")
    if not ffmpeg or not pathlib.Path(ffmpeg).exists():
        sys.exit("falta ffmpeg: --ffmpeg PROGRAMA, o «ffmpeg» en work/local.json")
    run, out = a.build.resolve() / f"run-{a.tag}", a.out.resolve()
    silent, began = out.with_suffix(".sin-sonido.mkv"), time.time()
    silent.unlink(missing_ok=True)
    order = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{SIZE[0]}x{SIZE[1]}", "-framerate", RATE, "-i", "-",
             "-vf", SHAPE, *encoder(a.encoder, a.quality), *COLOURS, str(silent)]
    env = dict(os.environ, YFILM='"' + subprocess.list2cmdline(order) + '"', YFILMFROM=str(a.first))      # las comillas de fuera son para cmd
    with open(run.parent / f"salida-{a.tag}.txt", "wb") as said:
        emulator = subprocess.run([PY, "-B", str(ROOT / "tools" / "saturn_run.py"), "--build", str(a.build), "--tag", a.tag, "--frames", str(a.frames), "--wav", *a.rest],
                                  env=env, stdin=subprocess.DEVNULL, stdout=said, stderr=subprocess.STDOUT)
    if "FILM 0" not in (run / "yrun.txt").read_text(encoding="utf-8", errors="replace") or not silent.exists():
        sys.exit(f"no hay vídeo: mira {run / 'yrun.txt'} (saturn_run {emulator.returncode})")
    with wave.open(str(run / "sonido.wav"), "rb") as w:
        length = w.getnframes() / w.getframerate()
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(silent), "-ss", f"{a.first * 1001 / 60000:.6f}", "-i", str(run / "sonido.wav"),
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", str(out)], check=True, stdin=subprocess.DEVNULL)
    silent.unlink()
    for old in run.glob("*.wav"):
        old.unlink()
    print(json.dumps(dict(video=out.name, segundos=round(length - a.first * 1001 / 60000, 1), mega=round(out.stat().st_size / 1e6, 1), saturn_run=emulator.returncode,
                          ha_tardado=round(time.time() - began)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
