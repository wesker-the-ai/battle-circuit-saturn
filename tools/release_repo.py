#!/usr/bin/env python3
"""La carpeta que se publica en GitHub (docs/parcheador.md): release/.

uso: release_repo.py [--patch work/parche/battle-circuit-saturn-v1.0.0.patch] [--out release]

Copia a --out el código del proyecto (configs, runtime, saturn, tools, translator) y, en docs/, la página del
parcheador (tools/web) con el parche. README.md, LICENSE, NOTICE y .gitignore de --out se escriben a mano y no se tocan.
No copia nada de work/ ni de roms/ (derivan de las ROM), ni la salida del traductor, ni las notas de desarrollo
(docs/*.md, STATUS.md). Al acabar repasa lo copiado: ningún archivo que no sea de texto salvo el parche, ninguna ruta de
esta máquina, y ningún archivo de más de 1 MiB salvo el parche.
"""
from __future__ import annotations

import argparse
import pathlib
import re
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CODE = ("configs", "runtime", "saturn", "tools", "translator")
KEEP = ("README.md", "LICENSE", "NOTICE", ".gitignore", ".git")
SKIP_DIRS = ("__pycache__",)
SKIP_SUFFIX = (".pyc", ".exe", ".o", ".bin", ".zip")
PRIVATE = re.compile(r"Usuario\\|Usuario/|Adri[aá]n|gmail|[A-Z]:[\\/](Users|Juegos|Documents)|AppData", re.I)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--patch", type=pathlib.Path, default=ROOT / "work" / "parche" / "battle-circuit-saturn-v1.0.0.patch")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "release")
    a = ap.parse_args(argv)
    out = a.out.resolve()
    if ROOT not in out.parents:
        sys.exit("la carpeta de salida tiene que estar dentro del proyecto")
    out.mkdir(exist_ok=True)
    for child in out.iterdir():                       # lo de la vez anterior, menos lo escrito a mano y el .git
        if child.name not in KEEP:
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    count = 0
    for name in CODE:
        for f in sorted((ROOT / name).rglob("*")):
            if f.is_dir() or f.suffix in SKIP_SUFFIX or any(p in SKIP_DIRS for p in f.parts):
                continue
            to = out / f.relative_to(ROOT)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, to)
            count += 1
    docs = out / "docs"
    docs.mkdir()
    for f in sorted((ROOT / "tools" / "web").iterdir()):
        shutil.copyfile(f, docs / f.name)
    shutil.copyfile(a.patch, docs / a.patch.name)
    shutil.copyfile(out / "NOTICE", docs / "NOTICE.txt")
    (docs / ".nojekyll").write_bytes(b"")
    bad = []
    for f in sorted(out.rglob("*")):
        if f.is_dir() or ".git" in f.relative_to(out).parts[:1]:
            continue
        data, rel = f.read_bytes(), f.relative_to(out).as_posix()
        if f.suffix == ".patch" and f.parent == docs:
            continue
        if len(data) > 1 << 20:
            bad.append(f"{rel}: {len(data)} bytes")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            bad.append(f"{rel}: no es texto UTF-8")
            continue
        if "\0" in text:
            bad.append(f"{rel}: lleva bytes nulos")
        m = PRIVATE.search(text)
        if m:
            bad.append(f"{rel}: ruta o dato de esta máquina ({m.group(0)!r})")
    total = sum(f.stat().st_size for f in out.rglob("*") if f.is_file() and ".git" not in f.relative_to(out).parts[:1])
    print(f"{out.relative_to(ROOT)}: {count} archivos de código, docs/ con la página y el parche; {total} bytes en total")
    for b in bad:
        print("REVISAR:", b)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
