#!/usr/bin/env python3
"""Ejecución libre del PC (fase 4): el programa traducido desde el arranque con la máquina de Saturn.

uso: free_run.py --build NOMBRE --stop N [--script GUION | --from-capture CAPTURA] [--eeprom ARCHIVO] [--tag ETIQUETA]
                 [--image work/saturn/image] [opciones de bc_free...]

Pasa work/host/NOMBRE/bc_free.exe (tools/build_host.py) con la imagen única (tools/saturn_image.py), vigilando
cada lectura del ROM contra las dos vistas de la placa. Las entradas salen de un guion por número de interrupción
(formato en runtime/bc_machine.h). --from-capture lo saca de una grabación de MAME: lo que el programa leyó de los
mandos y del puerto de sistema en cada interrupción (work/free/guiones/CAPTURA.bin). El juego no tiene por qué
seguir a la grabación (la interrupción no llega en el mismo punto), pero las entradas son de una partida real.

Deja en work/free/NOMBRE/ETIQUETA: registro.bin (cabecera y sumas por interrupción: lo que se compara con Saturn),
rom.bin (por qué vista se leyó cada byte del ROM: lo recoge tools/saturn_image.py la próxima vez), result.json y
stderr.txt. Código 0 si termina sin nada que la consola no vería.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import struct
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent


def script_from_capture(capture: str) -> pathlib.Path:
    """Entradas por interrupción de una grabación: lo leído en 804000, 804010 y 804020 tras cada marca V."""
    out = ROOT / "work" / "free" / "guiones" / f"{capture}.bin"
    src = ROOT / "work" / "mame" / capture / "golden3.bin.io.txt"
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    now = [0xffff, 0xffff, 0xffff]
    last, irq, records = None, -1, []
    where = {"804000": 0, "804010": 1, "804020": 2}
    with open(src, encoding="ascii", errors="replace") as f:
        for line in f:
            if line[0] == "V":
                if irq >= 0 and tuple(now) != last:
                    records.append((irq, *now))
                    last = tuple(now)
                irq += 1
                continue
            if irq < 0 or line[0] == "w":
                continue
            address, data, mask = line.split()
            if address in where:
                i, d, m = where[address], int(data, 16), int(mask, 16)
                now[i] = (now[i] & ~m | d & m) & 0xffff
                if i == 2:
                    now[2] |= 1                 # el bit 0 es la salida de la EEPROM: lo pone el modelo
    if irq >= 0 and tuple(now) != last:
        records.append((irq, *now))
    blob = b"".join(struct.pack(">IHHHH", n, a, b, c, 0) for n, a, b, c in records) + b"\xff" * 12
    out.write_bytes(blob)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True)
    ap.add_argument("--stop", type=int, required=True)
    ap.add_argument("--script", type=pathlib.Path)
    ap.add_argument("--from-capture")
    ap.add_argument("--eeprom")
    ap.add_argument("--tag")
    ap.add_argument("--image", type=pathlib.Path, default=ROOT / "work" / "saturn" / "image")
    ap.add_argument("--views", type=pathlib.Path, default=ROOT / "work" / "dumps" / "batcir-cambios")
    ap.add_argument("--show", type=int, default=40)
    a, rest = ap.parse_known_args(argv)
    if "--vcheck-ppm" in rest[:-1]:                 # la carpeta de imágenes del comprobador de vídeo: que exista
        pathlib.Path(rest[rest.index("--vcheck-ppm") + 1]).mkdir(parents=True, exist_ok=True)
    exe = ROOT / "work" / "host" / a.build / "bc_free.exe"
    if not exe.exists():
        sys.exit(f"falta {exe}: tools/build_host.py")
    info = json.loads((a.image / "image.json").read_text(encoding="utf-8"))
    script = a.script
    if a.from_capture:
        script = script_from_capture(a.from_capture)
        run = ROOT / "work" / "mame" / a.from_capture / "run.json"
        nv = json.loads(run.read_text(encoding="utf-8")).get("eeprom") if run.exists() else None
        if nv and not a.eeprom:
            a.eeprom = str(ROOT / "work" / "nvram" / nv / "eeprom")
    tag = a.tag or (a.from_capture or (script.stem if script else "sin-entradas")) + f"-{a.stop}"
    out = ROOT / "work" / "free" / a.build / tag
    out.mkdir(parents=True, exist_ok=True)
    cmd = [str(exe), "--image", str(a.image / "opcodes.bin"), "--data-view", str(a.image / "program.bin"),
           "--two-view", ",".join(info["paginas_con_dos_vistas"]), "--vectors", info["vectores"],
           "--code-fix", str(a.image / "fix.bin"), "--views", str(a.views / "program.bin"), str(a.views / "opcodes.bin"),
           "--stop", str(a.stop), "--out", str(out / "registro.bin"), "--rom-census", str(out / "rom.bin"), *rest]
    if script:
        cmd += ["--script", str(script)]
    if a.eeprom:
        cmd += ["--eeprom", a.eeprom]
    start = time.time()
    with open(out / "stderr.txt", "w", encoding="utf-8", errors="replace") as err:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=err, text=True, errors="replace")
    lines = (out / "stderr.txt").read_text(encoding="utf-8", errors="replace").splitlines()
    for line in lines[:a.show]:
        print(line)
    try:
        result = json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        result = dict(veredicto="sin resultado", salida_cruda=r.stdout[-400:])
    result.update(codigo=r.returncode, segundos=round(time.time() - start, 1), guion=str(script) if script else None,
                  eeprom=a.eeprom, imagen=info["sha256"])
    (out / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
