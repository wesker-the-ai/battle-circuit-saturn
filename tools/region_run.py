#!/usr/bin/env python3
"""Arranca en MAME un set, o la base con unas palabras del programa cambiadas en memoria; graba golden e imágenes.

uso: region_run.py --config C --name NOMBRE [--set SET] [--as SET | --region-byte HEX] [--last N] [--snap F,F,...]
                   [--route RUTA]

  --set SET          arranca ese set en vez del de la configuración (la referencia de una región)
  --as SET           arranca la base y le pone, en memoria, las palabras en que SET difiere de ella (según --dumps)
  --region-byte HEX  arranca la base y cambia solo el byte de región (--region-addr, por defecto 0xc0)
  --snap F,F,...     guarda además una imagen de MAME en esas imágenes de la ejecución
  --route RUTA       reproduce un archivo de ruta del kit (entradas)
  --exec-census      añade el censo de ejecución (tools/mame/exec_tap.lua); salida en NOMBRE/exec
  --exec-marks F,..  imágenes en las que el censo vuelca su acumulado
  --exec-sites ARCH  direcciones de saltos calculados cuyos destinos anota el censo
  --exec-idle LO-HI  instrucciones del bucle de espera, para contarlas aparte

Salida en paths.work/mame/NOMBRE, con la misma orden y el mismo entorno que mame_golden_run.py del kit.
No escribe en ningún ROM. Lanzar desde la raíz del proyecto.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import pathlib
import subprocess
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
KIT = ROOT / "cps2saturn" / "tools"
sys.path.insert(0, str(KIT))
import cfg  # noqa: E402
import mame_golden_run  # noqa: E402


def words(dumps: pathlib.Path, name: str) -> tuple[np.ndarray, np.ndarray]:
    d = dumps / name
    return (np.frombuffer((d / "program.bin").read_bytes(), dtype=">u2"),
            np.frombuffer((d / "opcodes.bin").read_bytes(), dtype=">u2"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--set")
    ap.add_argument("--as", dest="as_set")
    ap.add_argument("--region-byte", type=lambda s: int(s, 16))
    ap.add_argument("--region-addr", type=lambda s: int(s, 16), default=0xc0)
    ap.add_argument("--dumps", type=pathlib.Path, default=pathlib.Path("work/dumps"))
    ap.add_argument("--last", type=int, default=3000)
    ap.add_argument("--maxirq", type=int, default=30000)
    ap.add_argument("--snap")
    ap.add_argument("--route")
    ap.add_argument("--timeout", type=int, default=3000)
    ap.add_argument("--exec-census", action="store_true")
    ap.add_argument("--exec-marks")
    ap.add_argument("--exec-sites")
    ap.add_argument("--exec-idle")
    ap.add_argument("--exec-data", action="store_true", help="censo de lecturas de datos del ROM por bloques de 256 bytes")
    ap.add_argument("--exec-detail", help="LO-HI: imágenes de las que se guarda el recuento por separado")
    ap.add_argument("--scroll-census", metavar="DIR_NIVEL",
                    help="censo de casillas de los fondos por nivel (tools/mame/scroll_tap.lua); DIR_NIVEL = dirección "
                         "hex del byte de nivel, p. ej. ff5934, o \"nivel,zona\" (ff5934,ff5d2e) para tenerlo por zona; "
                         "salida en NOMBRE/scroll.txt")
    a = ap.parse_args(argv)

    c = cfg.load(a.config)
    base = cfg.get(c, "game.set")
    root = pathlib.Path(cfg.get(c, "paths.work") or ".") / "mame"
    cmd, env, out = mame_golden_run.build(c, a.name, root, a.route, str(a.last), None, True, a.maxirq)
    if out.exists():
        sys.exit(f"{out} existe: no se sobrescribe")
    if a.set:
        cmd[1] = a.set

    pokes: dict[int, int] = {}
    if a.as_set:
        pr, op = words(a.dumps, base)
        rpr, rop = words(a.dumps, a.as_set)
        diff = np.flatnonzero((pr != rpr) & (op != rop))
        if diff.size > 64:
            sys.exit(f"{a.as_set} difiere de {base} en {diff.size} palabras: no es un cambio de región")
        pokes = {int(i) * 2: int(rpr[i]) for i in diff}
    if a.region_byte is not None:
        pr, _ = words(a.dumps, base)
        addr = a.region_addr & ~1
        old = pokes.get(addr, int(pr[addr // 2]))
        pokes[addr] = (old & 0xff00 | a.region_byte) if a.region_addr & 1 else (old & 0x00ff | a.region_byte << 8)

    then = [KIT / "mame" / "golden.lua"]
    if a.snap:
        then.append(ROOT / "tools" / "mame" / "snap_frames.lua")
        env["BC_SNAP_FRAMES"] = a.snap
        env["BC_SNAP_LAST"] = str(a.last)
        cmd += ["-snapshot_directory", str(out / "snap")]
    if a.exec_census:
        then.append(ROOT / "tools" / "mame" / "exec_tap.lua")
        env["BC_EXEC_OUT"] = (out / "exec").as_posix()
        env["BC_EXEC_LAST"] = "0"
        env["BC_EXEC_MARKS"] = a.exec_marks or ""
        env["BC_EXEC_SITES"] = a.exec_sites or ""
        env["BC_EXEC_IDLE"] = a.exec_idle or ""
        env["BC_EXEC_DATA"] = "1" if a.exec_data else "0"
        env["BC_EXEC_SCROLL"] = "1" if a.exec_data else "0"
        env["BC_EXEC_DETAIL"] = a.exec_detail or ""
    if a.scroll_census:
        then.append(ROOT / "tools" / "mame" / "scroll_tap.lua")
        env["BC_SCROLL_OUT"] = (out / "scroll.txt").as_posix()
        env["BC_SCROLL_STAGE"] = a.scroll_census
    cmd[cmd.index("-autoboot_script") + 1] = str(ROOT / "tools" / "mame" / "poke_then.lua")
    env["BC_POKE"] = ",".join(f"{k:x}={v:04x}" for k, v in sorted(pokes.items()))
    env["BC_THEN"] = ";".join(p.as_posix() for p in then)

    out.mkdir(parents=True)
    if a.exec_census:
        (out / "exec").mkdir()
    mame_golden_run.seed(c, out)
    with open(out / "stdout.txt", "w") as log:
        r = subprocess.run(cmd, env=dict(os.environ, **env), stdout=log, stderr=subprocess.STDOUT, timeout=a.timeout)
    g = out / "golden.bin"
    io = out / "golden.bin.io.txt"
    digest = hashlib.sha256(g.read_bytes()).hexdigest()[:16] if g.exists() else "-"
    irqs = io.read_text().count("V\n") if io.exists() else 0
    poked = (out / "stdout.txt").read_text(errors="replace").count("BC_POKE")
    bad = "MAL" in (out / "stdout.txt").read_text(errors="replace")
    print(f"{a.name}: set {cmd[1]}, palabras cambiadas {poked}{' (LECTURA MAL)' if bad else ''}, salida {r.returncode}, "
          f"IRQ {irqs}, golden {g.stat().st_size if g.exists() else 0} bytes sha256 {digest}")
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
