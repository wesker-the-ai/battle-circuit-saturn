#!/usr/bin/env python3
"""Traduce a C un mapa estático y mide el tamaño en SH-2, en las variantes pedidas.

uso: lift_measure.py --map NOMBRE --toolchain GNU_SH [--variants plain-Os,abi-Os,abi-O2,plain-O2]

Lee work/static/NOMBRE/cfg.json; escribe work/lift/NOMBRE-{plain,abi}/lifted_mem.c y work/sh2/NOMBRE-VARIANTE/sizes.json.
plain = llamadas de C directas y banderas según uso; abi = convención de llamadas lógicas de The Punisher
(pila del 68000 emulada, retorno comprobado y las cinco banderas vivas en cada frontera).
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import translate  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--toolchain", required=True)
    ap.add_argument("--variants", default="plain-Os,abi-Os")
    ap.add_argument("--dumps", type=pathlib.Path, default=ROOT / "work" / "dumps" / "batcir")
    ap.add_argument("--jobs", default="6")
    a = ap.parse_args(argv)
    cfg = ROOT / "work" / "static" / a.map
    env = dict(os.environ, BC_OPCODES=str(a.dumps / "opcodes.bin"), BC_PROGRAM=str(a.dumps / "program.bin"),
               BC_CODEMASK=str(a.dumps / "codemask.bin"), LEARN_OUT=str(cfg))
    done = set()
    for variant in a.variants.split(","):
        kind, opt = variant.split("-")
        lifted = ROOT / "work" / "lift" / f"{a.map}-{kind}"
        if kind not in done:
            translate.generate(a.map, kind, a.dumps)       # traduce y deja el recibo
            done.add(kind)
        stale = translate.check(lifted)
        if stale:                                          # no se compila un C que no corresponde al generador actual
            sys.exit("C traducido no al día:\n  " + "\n  ".join(stale))
        r = subprocess.run([sys.executable, str(ROOT / "tools" / "sh2_measure.py"), "--lifted", str(lifted / "lifted_mem.c"),
                            "--cfg", str(cfg / "cfg.json"), "--toolchain", a.toolchain, "--out",
                            str(ROOT / "work" / "sh2" / f"{a.map}-{variant}"), f"--opt=-{opt}", "--jobs", a.jobs],
                           capture_output=True, text=True)
        print(variant, (r.stdout.strip().splitlines() or [r.stderr[-800:]])[-1])
    return 0


if __name__ == "__main__":
    sys.exit(main())
