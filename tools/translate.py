#!/usr/bin/env python3
"""Genera el C traducido de un mapa con su recibo; --check dice si lo generado sigue al día.

uso: translate.py --map NOMBRE [--variant abi|plain|host] [--dumps DIR]   genera work/lift/NOMBRE-VARIANTE y su recibo
     translate.py --check DIR [DIR ...]                              sale con 1 si algo cambió desde el recibo

Un recibo (receipt.json) guarda el sha256 del generador (translator/*.py), de las entradas (mapa, volcados del
programa, listas hechas con MAME), los ajustes y el sha256 de lo generado. Vale para un mapa (lo escribe
static_round.py) y para una traducción; el de la traducción encadena con el del mapa. Las compilaciones llaman
antes a --check y se niegan a usar un C que no salga del generador y de las entradas que hay ahora.
La traducción "host", la que llevan el PC y la consola, sale del programa con los cambios de translator/changes.txt
(tools/program_changes.py, que también deja su recibo); las otras dos, las de la batería contra MAME, del original.
Las rutas del recibo son relativas a la raíz del proyecto. Lo generado deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = ROOT / "work" / "dumps" / "batcir"                 # el programa de la placa
CHANGED = ROOT / "work" / "dumps" / "batcir-cambios"      # el de Saturn: con translator/changes.txt (tools/program_changes.py)
LISTS = ("roots.txt", "targets.txt", "overlaps.txt")


def sha(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def rel(path: pathlib.Path) -> str:
    return pathlib.Path(os.path.relpath(path.resolve(), ROOT)).as_posix()


def generator(names=None) -> dict:
    files = sorted((ROOT / "translator").glob("*.py"))
    return {rel(p): sha(p) for p in files if names is None or p.name in names}


def write_receipt(folder: pathlib.Path, kind: str, settings: dict, gen: dict, inputs: list, outputs: list) -> None:
    rec = dict(clase=kind, ajustes=settings, generador=gen,
               entradas={rel(p): sha(p) for p in inputs},
               salidas={name: sha(folder / name) for name in outputs})
    (folder / "receipt.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False), encoding="utf-8")


def check(folder: pathlib.Path, seen=None) -> list:
    """Lista de diferencias entre el recibo de una carpeta y lo que hay ahora (vacía = al día)."""
    seen = set() if seen is None else seen
    folder = folder.resolve()
    if folder in seen:
        return []
    seen.add(folder)
    path = folder / "receipt.json"
    if not path.exists():
        return [f"{rel(folder)}: sin recibo"]
    rec = json.loads(path.read_text(encoding="utf-8"))
    bad = []
    for group, base in (("generador", ROOT), ("entradas", ROOT), ("salidas", folder)):
        for name, digest in rec[group].items():
            p = base / name
            if not p.exists():
                bad.append(f"{rel(folder)}: falta {group} {name}")
            elif sha(p) != digest:
                bad.append(f"{rel(folder)}: ha cambiado {group} {name}")
    for name in rec["entradas"]:                      # cadena: el mapa y el programa cambiado de los que sale una traducción
        up = (ROOT / name).parent
        if up.resolve() != folder and (up / "receipt.json").exists():
            bad += [b for b in check(up, seen) if b not in bad]
    return bad


def dump_env(dumps: pathlib.Path, map_dir: pathlib.Path) -> dict:
    return dict(BC_OPCODES=str(dumps / "opcodes.bin"), BC_PROGRAM=str(dumps / "program.bin"),
                BC_CODEMASK=str(dumps / "codemask.bin"), LEARN_OUT=str(map_dir))


def map_receipt(map_dir: pathlib.Path, dumps: pathlib.Path, settings: dict) -> None:
    """Recibo de un mapa recién construido por static_round.py."""
    write_receipt(map_dir, "mapa", settings, generator({"learn_cfg68k.py"}),
                  [dumps / n for n in ("opcodes.bin", "program.bin", "codemask.bin")] + [ROOT / "translator" / n for n in LISTS],
                  ["cfg.json"])


def generate(name: str, variant: str, dumps: pathlib.Path | None = None) -> pathlib.Path:
    map_dir = ROOT / "work" / "static" / name
    out = ROOT / "work" / "lift" / f"{name}-{variant}"
    stale = check(map_dir)
    if stale:
        sys.exit("el mapa no está al día; reconstruye con static_round.py:\n  " + "\n  ".join(stale))
    dumps = dumps or (CHANGED if variant == "host" else BASE)
    if dumps == CHANGED and check(CHANGED):
        import program_changes
        program_changes.make(BASE, CHANGED)
    # abi: llamadas lógicas; plain: sin ellas; host: abi más las puertas del núcleo de tareas (fase 3).
    settings = dict(variante=variant, BC_CALL_ABI="0" if variant == "plain" else "1",
                    BC_KERNEL_ABI="1" if variant == "host" else "0",
                    **{k: os.environ[k] for k in sorted(os.environ) if k.startswith("BC_SPLIT")})
    (out / "receipt.json").unlink(missing_ok=True)          # sin recibo mientras se genera
    r = subprocess.run([sys.executable, "-u", str(ROOT / "translator" / "lift68k.py"), str(out), "mem"],
                       env=dict(os.environ, **dump_env(dumps, map_dir), BC_CALL_ABI=settings["BC_CALL_ABI"],
                                BC_KERNEL_ABI=settings["BC_KERNEL_ABI"]),
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(r.stdout[-1500:] + r.stderr[-3000:])
    print(variant, r.stdout.strip().splitlines()[-1][:300])
    write_receipt(out, "traduccion", settings, generator(),
                  [map_dir / "cfg.json"] + [dumps / n for n in ("opcodes.bin", "program.bin", "codemask.bin")],
                  ["lifted_mem.c", "aborts_mem.txt", "stats_mem.json"])
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map")
    ap.add_argument("--variant", choices=("abi", "plain", "host"), default="abi")
    ap.add_argument("--dumps", type=pathlib.Path, help="por defecto, el programa cambiado para host y el de la placa para las demás")
    ap.add_argument("--check", nargs="+", type=pathlib.Path)
    a = ap.parse_args(argv)
    if a.check:
        bad = [b for folder in a.check for b in check(folder)]
        for b in bad:
            print("NO AL DÍA:", b)
        if not bad:
            print("al día:", ", ".join(rel(f) for f in a.check))
        return 1 if bad else 0
    if not a.map:
        ap.error("--map o --check")
    generate(a.map, a.variant, a.dumps)
    return 0


if __name__ == "__main__":
    sys.exit(main())
