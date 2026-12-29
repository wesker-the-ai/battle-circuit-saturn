#!/usr/bin/env python3
"""Construye el disco de pruebas de Saturn (fase 4): el arranque de la lógica, con libyaul.

uso: build_saturn.py --out work/saturn/NOMBRE [--map f2-5] [--native none|ARCHIVO] --stop N
                     [--capture GRABACION | --script GUION] [--eeprom ARCHIVO] [--define MACRO]... [--opt=-Os]
                     [--ram-code LISTA]... [--ram-budget BYTES] [--task-stack BYTES]
                     [--mem32 words|bytes] [--dispatch-cache 512]
                     [--toolchain GNU_SH] [--image work/saturn/image] [--jobs N]
                     [--packs PACKS.BIN] [--packs-japan PACKS.BIN] [--sound SOUND.BIN] [--sound-japan SOUND.BIN]
                     [--music CARPETA | --no-music] [--copy-music]
                     [--regions REGION.BIN | --no-regions] [--warnings NOCART.BIN]
                     [--short LISTA] [--title TEXTO] [--disc-version V0.000] [--disc-date AAAAMMDD]

Qué entra:
  - el C traducido del mapa (variante host: work/lift/MAPA-host), sin -DHOST: cabecera de Saturn
  - --native: las funciones que van traducidas (archivo de direcciones); el resto, por el intérprete
    (runtime/bc_interp.h). none: todo interpretado. Todo traducido no cabe en el cartucho junto a la imagen.
  - --ram-code: de las traducidas, las que van a la RAM alta en lugar de al cartucho, por orden de preferencia
    (varias listas: primero las de la primera), hasta --ram-budget bytes de SH-2. El código que se lee del cartucho
    es varias veces más lento de traer que el de la RAM alta.
    Las rutinas auxiliares del traductor que queden en los trozos van siempre a la RAM alta, y los pedazos que el
    compilador separa de una función (f_X.part.N) van con ella.
  - --short: el código traducido, acortado (tools/lift_opt.py): menos funciones y más cortas, con las entradas de esa lista
    (tools/short_entries.py). Así cabe todo en la RAM alta.
  - --mem32 words (por omisión): los accesos de 32 bits pasan por saturn/bc_mem.c (una copia en RAM alta, por
    palabras). bytes: los del traductor (byte a byte, una copia por trozo), para comparar.
  - --dispatch-cache N: entradas de la caché de saltos calculados (0: sin ella)
  - saturn/bc_main.c, saturn/bc_co.S, saturn/bc_mem.c y runtime/ (la máquina común con la ejecución libre del PC)
  - la imagen única del programa (tools/saturn_image.py): BC.ROM
  - la prueba: --stop interrupciones, con las entradas de una grabación de MAME (--capture, las mismas que usa
    tools/free_run.py --from-capture) o de un guion, y la EEPROM inicial
Qué sale, todo en --out (deriva del ROM: se queda en work/):
  cd/A.BIN      programa de RAM alta (06004000)      cd/CODE.BIN  código traducido del cartucho (02400000; detrás
                                                                  va la imagen empaquetada, y lo que sobre es
                                                                  almacén de casillas de objeto)
  cd/BC.ROM     el programa del juego                cd/TEST.BIN  la prueba
  NOMBRE.iso y NOMBRE.cue, symbols.json (para leer la memoria desde fuera) y build.json (tamaños medidos; en
  "almacen", los dos tramos del almacén de casillas de objeto de este disco: lo que le queda de RAM baja y de
  cartucho. El PC lo imita con esos números: tools/video_check.py --saturn-build, tools/free_run.py --vcheck-store)
Con -DBC_VIDEO el disco lleva, si existen, cd/NOCART.BIN (tools/cart_screens.py): las pantallas que avisan de que falta el
cartucho de RAM. Si no están, el aviso sale con letras propias (saturn/bc_panel.h).
Con -DBC_SOUND el disco lleva además cd/SOUND.BIN (tools/sound_packs.py) y, detrás de la pista de datos, las pistas
de audio de la música (tools/sound_music.py: --music, por omisión work/saturn/musica), una por orden de música, con
el número que la tabla de SOUND.BIN manda tocar. La hoja de pistas las nombra donde están (ruta relativa), sin
copiarlas: son cientos de megas. --copy-music las copia a --out para que la carpeta valga sola. --no-music: disco
sin pistas de audio (la música no suena). Con música sale además NOMBRE-datos.cue: el mismo disco sin las pistas
de audio (tools/saturn_run.py --no-music), para probar los efectos solos.
Con -DBC_MENU el juego lleva la portada (runtime/bc_front.c, con su código en el cartucho): los mandos pasan por ella y de
la prueba solo cuenta cuándo parar. El disco lleva entonces, si existen, cd/REGION.BIN (tools/region_file.py: sale solo si
se han aportado los juegos de las otras regiones; sin él no hay fila REGION), cd/PACKSJ.BIN (los gráficos con los textos en
japonés: tools/gfx_packs.py --japanese) y cd/SOUNDJ.BIN (las voces japonesas: tools/sound_packs.py --japanese).

El compilador es el sh-elf-gcc con libyaul que ya está en la máquina (el de The Punisher); solo se lee de su
carpeta. Su ruta se da con --toolchain o en work/local.json ({"toolchain": "...", "bios": "..."}).
La receta de enlazado y de la cabecera de arranque sigue la de tools/build_boot.py de The Punisher.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))
import build_host  # noqa: E402  (dispatcher, read_native, NATIVE, KEEP)
import lift_opt  # noqa: E402
import free_run  # noqa: E402  (script_from_capture)
import saturn_iso  # noqa: E402
import sh2_measure  # noqa: E402  (split_blocks)
import translate  # noqa: E402

HIGH = 0x06004000
CART = 0x02400000
CART_BYTES = 0x400000
CART_LINK_ROOM = 0x100000   # tope de enlazado del código del cartucho; lo que cuenta es que quepa con la imagen
BOOT_SIGN_GFX = ROOT / "work" / "dumps" / "batcir" / "gfx.bin"      # de donde salen las letras del rótulo de arranque
MASTER_STACK = 0x060ff000
SLAVE_STACK = 0x06001e00
STACK_MARGIN = 0x4000                # entre el final de lo enlazado y la pila principal (lo que baja de verdad lo mide saturn_run.py)
RUNTIME_SOURCES = ("saturn/bc_main.c", "saturn/bc_co.S", "saturn/bc_mem.c", "saturn/bc_alloc.c")
# Se añade a la cabecera del C traducido (como IO_HOOK en build_host.py): los accesos de 32 bits de Saturn. Las
# rutinas byte a byte del traductor quedan sin usar y el compilador no las emite. OP16 y OP32 leen de la vista de
# código (lo relativo a PC), que está en el cartucho, en dirección par.
SATURN_MEM = (
    "/* Saturn: accesos de 32 bits por palabras, con una sola copia en la RAM alta (saturn/bc_mem.c). */\n"
    "#undef RD32\n#undef WR32\n#undef ROM32\n#undef RAM32\n#undef RAMW32\n#undef OP16\n#undef OP32\n"
    "extern u32 bc_rd32(u32);extern void bc_wr32(u32,u32);\n"
    "#define RD32(a) bc_rd32((u32)(a))\n"
    "#define WR32(a,v) bc_wr32((u32)(a),(v))\n"
    "#define ROM32(o) bc_rd32((u32)(o))\n"
    "#define RAM32(o) (((u32)RAM16(o)<<16)|RAM16((o)+2))\n"
    "#define RAMW32(o,v) do{u32 v_=(v);RAM16(o)=(u16)(v_>>16);RAM16((o)+2)=(u16)v_;}while(0)\n"
    "#define OP16(a) (*(const volatile u16*)(OPB+((u32)(a)&0x3fffffu)))\n"
    "#define OP32(a) ({u32 a_=(u32)(a);((u32)OP16(a_)<<16)|OP16(a_+2u);})\n")
RUNTIME_HEADERS = ("runtime/bc_machine.h", "runtime/bc_board.h", "runtime/bc_fix.h", "runtime/bc_arith.h",
                   "runtime/bc_sound.h",
                   "runtime/bc_kernel_body.h", "runtime/bc_kernel_mem.h", "runtime/bc_video.h", "runtime/bc_screen.h",
                   "runtime/bc_unpack.h", "runtime/bc_scene.h", "runtime/bc_gfxram.h", "runtime/bc_fit.h",  # los que incluyen bc_screen.h y bc_main.c
                   "runtime/bc_front.h", "runtime/bc_pause.h", "saturn/bc_pads.h", "saturn/bc_panel.h", "saturn/bc_cart.h",
                   "saturn/bc_report.h")
FRONT_SOURCE = "runtime/bc_front.c"         # solo con BC_MENU


def local_paths() -> dict:
    f = ROOT / "work" / "local.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def words_sum(data: bytes, s: int = 0) -> int:
    data += bytes(-len(data) % 4)
    for (w,) in struct.iter_unpack(">I", data):
        s = (((s << 1) | (s >> 31)) + w) & 0xffffffff
    return s


def sha(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_file(stop: int, script: pathlib.Path | None, eeprom: pathlib.Path | None) -> tuple[bytes, int]:
    """TEST.BIN: un sector (marca, interrupciones, bytes del guion, si hay EEPROM, la EEPROM) y el guion."""
    blob = b""
    if script:
        raw = script.read_bytes()
        records = [raw[i:i + 12] for i in range(0, len(raw) - 12, 12)]
        blob = b"".join(r for r in records if int.from_bytes(r[:4], "big") < stop) + b"\xff" * 12
    saved = eeprom.read_bytes() if eeprom else bytes(128)
    if len(saved) != 128:
        sys.exit("la EEPROM tiene que ser de 128 bytes")
    head = b"BCT1" + struct.pack(">III", stop, len(blob), 1 if eeprom else 0) + saved
    return head.ljust(2048, b"\0") + blob + bytes(-len(blob) % 2048), len(blob)


def linker_script(toolchain: pathlib.Path) -> str:
    """El de libyaul, con la RAM baja y el cartucho: el código traducido se enlaza en su dirección del cartucho."""
    text = (toolchain / "sh-elf" / "lib" / "ldscripts" / "yaul.x").read_text()
    memory = "LENGTH = 0x000FC000"
    if text.count(memory) != 1 or text.count("SECTIONS\n{") != 1 or text.count("  .text :") != 1:
        sys.exit("yaul.x no es el que esta herramienta conoce")
    text = text.replace(memory, memory + "\n  low (Wx) : ORIGIN = 0x00200000, LENGTH = 0x00100000"
                                         f"\n  cart (Wx) : ORIGIN = 0x{CART:08x}, LENGTH = 0x{CART_LINK_ROOM:08x}")
    text = text.replace("SECTIONS\n{", "SECTIONS\n{\n  .cart 0x%08x : { *chunk_*.o(.text .text.* .rodata .rodata.*) *(.cart_data)"
                                       " *bc_front.o(.text .text.* .rodata .rodata.*)"
                                       " . = ALIGN(4); ___cart_code_end = .; } > cart\n" % CART)
    text = text.replace("  .text :", f"  .text 0x{HIGH:08x} :", 1)
    if text.count("     *(.text)\n") != 1:
        sys.exit("yaul.x: no encuentro la regla de .text")
    text = text.replace("     *(.text)\n", "     *(.text)\n     *(.hot.*)\n")
    at = text.rfind("}")
    text = text[:at] + "  .low 0x00200000 (NOLOAD) : { *(.low_bss) . = ALIGN(4); ___low_end = .; } > low\n" + text[at:]
    # Las secciones que siguen a .cart irían a la última región usada: se fijan a la RAM alta.
    text, pinned = re.subn(r"(\n  \.(?:text 0x%08x|rodata|data|bss) :\n  \{.*?\n  \})" % HIGH, lambda m: m[1] + " > ram", text, flags=re.S)
    if pinned != 4:
        sys.exit("yaul.x: no encuentro las cuatro secciones de la RAM alta")
    return text


def op_reach(body: str) -> int | None:
    """Hasta dónde llegan las lecturas relativas a PC de una función traducida (dirección del último byte más uno), o
    None si alguna no tiene cota: las formas que conoce son una dirección fija y una base más un índice de 16 bits."""
    reach = 0
    for m in re.finditer(r"\bOP(8|16|32)\(", body):
        depth, at = 1, m.end()
        while depth:
            depth += {"(": 1, ")": -1}.get(body[at], 0)
            at += 1
        arg = body[m.end():at - 1]
        fixed = re.fullmatch(r"\(?0x([0-9a-f]+)u\)?", arg)
        indexed = re.fullmatch(r"\(0x([0-9a-f]+)u\+\(s32\)\(s16\)d[0-7]\)", arg)
        if not fixed and not indexed:
            return None
        reach = max(reach, int((fixed or indexed)[1], 16) + (0x7fff if indexed else 0) + int(m[1]) // 8)
    return reach


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--map", default="f2-5")
    ap.add_argument("--native", default="none")
    ap.add_argument("--stop", type=int, required=True)
    ap.add_argument("--capture")
    ap.add_argument("--script", type=pathlib.Path)
    ap.add_argument("--eeprom", type=pathlib.Path)
    ap.add_argument("--define", action="append", default=[])
    ap.add_argument("--opt", default="-Os")
    ap.add_argument("--short", help="acortar el código traducido (tools/lift_opt.py): archivo con las entradas que quedan como función "
                                    "(tools/short_entries.py). --native sigue diciendo qué funciones del mapa pueden ir traducidas")
    ap.add_argument("--ram-code", type=pathlib.Path, action="append", default=[])
    ap.add_argument("--ram-budget", type=int, default=0)
    ap.add_argument("--task-stack", type=int)
    ap.add_argument("--mem32", choices=("words", "bytes"), default="words")
    ap.add_argument("--dispatch-cache", type=int, default=512)
    ap.add_argument("--toolchain", type=pathlib.Path)
    ap.add_argument("--image", type=pathlib.Path, default=ROOT / "work" / "saturn" / "image")
    ap.add_argument("--packs", type=pathlib.Path, default=ROOT / "work" / "saturn" / "gfx" / "PACKS.BIN",
                    help="los paquetes de gráficos (tools/gfx_packs.py); van al disco si se define BC_VIDEO")
    ap.add_argument("--packs-japan", type=pathlib.Path, default=ROOT / "work" / "saturn" / "gfx-japon" / "PACKS.BIN",
                    help="los de los textos en japonés; van al disco, si existen, con BC_MENU y BC_VIDEO")
    ap.add_argument("--sound", type=pathlib.Path, default=ROOT / "work" / "saturn" / "sonido" / "SOUND.BIN",
                    help="las muestras y la tabla de sonido (tools/sound_packs.py); van al disco si se define BC_SOUND")
    ap.add_argument("--sound-japan", type=pathlib.Path, default=ROOT / "work" / "saturn" / "sonido-japon" / "SOUND.BIN",
                    help="lo mismo con las voces japonesas; va al disco, si existe, con BC_MENU y BC_SOUND")
    ap.add_argument("--regions", type=pathlib.Path, default=ROOT / "work" / "saturn" / "regions" / "REGION.BIN",
                    help="las regiones que ofrece el menú (tools/region_file.py); va al disco, si existe, con BC_MENU")
    ap.add_argument("--no-regions", action="store_true", help="con BC_MENU, disco solo con la región europea")
    ap.add_argument("--warnings", type=pathlib.Path, default=ROOT / "work" / "saturn" / "avisos" / "NOCART.BIN",
                    help="los avisos de que falta el cartucho (tools/cart_screens.py); van al disco, si existen, con BC_VIDEO")
    ap.add_argument("--title", help="el título de la cabecera del disco, hasta 112 letras (por omisión, BATTLE CIRCUIT; el de los "
                                    "discos de pruebas lo dice)")
    ap.add_argument("--disc-version", default="V1.000")
    ap.add_argument("--disc-date", default="20261229")
    ap.add_argument("--volume", help="el nombre del volumen ISO 9660 (por omisión, BATTLE_CIRCUIT con la portada; BC_PRUEBA en los "
                                     "discos de pruebas). Con él, el título va también en los campos de editor y aplicación")
    ap.add_argument("--music", type=pathlib.Path, default=ROOT / "work" / "saturn" / "musica",
                    help="las pistas de audio de la música (tools/sound_music.py); solo con -DBC_SOUND")
    ap.add_argument("--no-music", action="store_true", help="con -DBC_SOUND, disco sin pistas de audio")
    ap.add_argument("--copy-music", action="store_true", help="copiar las pistas a --out en lugar de nombrarlas donde están")
    ap.add_argument("--chunks", type=int, default=16)
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    a = ap.parse_args(argv)
    out = a.out.resolve()
    if ROOT / "work" not in out.parents:
        sys.exit("--out tiene que estar dentro de work/ (lo que sale deriva del ROM)")
    toolchain = a.toolchain or (pathlib.Path(local_paths()["toolchain"]) if local_paths().get("toolchain") else None)
    if not toolchain or not (toolchain / "bin" / "sh-elf-gcc.exe").exists():
        sys.exit("no encuentro sh-elf-gcc: --toolchain o work/local.json")
    toolchain = toolchain.resolve()
    out.mkdir(parents=True, exist_ok=True)
    start = time.time()
    lib = toolchain / "sh-elf" / "lib"
    cc = toolchain / "bin" / "sh-elf-gcc.exe"
    objcopy = toolchain / "bin" / "sh-elf-objcopy.exe"
    env = dict(os.environ, PATH=str(toolchain / "bin") + os.pathsep + os.environ["PATH"])

    def run(args, **more):
        return subprocess.run([str(x) for x in args], cwd=out, env=env, capture_output=True, text=True, **more)

    # 1. Fuentes del juego: trozos traducidos, intérprete con las entradas por nombre, despachador.
    lifted = ROOT / "work" / "lift" / f"{a.map}-host"
    stale = translate.check(lifted)
    if stale:
        sys.exit("C traducido no al día (tools/build_host.py lo regenera):\n  " + "\n  ".join(stale))
    text = (lifted / "lifted_mem.c").read_text()
    header, blocks = sh2_measure.split_blocks(text)
    if a.mem32 == "words":
        for macro in ("RD32", "WR32", "ROM32", "RAM32", "RAMW32", "OP16", "OP32", "RAM16"):
            if not re.search(r"^#define %s\(" % macro, header, re.M):
                sys.exit(f"la cabecera del C traducido no define {macro}: SATURN_MEM no vale")
        header += SATURN_MEM
    defined = {int(x, 16) for x in re.findall(r"^void f_([0-9a-f]+)\(void\)\{", text, re.M)}
    declared = {int(x, 16) for x in re.findall(r"^extern void f_([0-9a-f]+)\(void\);", header, re.M)}
    missing = sorted(declared - defined)
    native, unknown = build_host.read_native(a.native, defined)
    if native is None:
        sys.exit("todo traducido no cabe en el cartucho: --native none o un archivo de direcciones")
    short_info = None
    if a.short:
        roots, _ = build_host.read_native(a.short, defined)
        short, short_info, _ = lift_opt.build(text, native, roots, kernel=build_host.NATIVE)
        native, blocks = {r for r, _ in short}, [body for _, body in short]
    kept = [b for b in blocks if int(re.search(r"^void f_([0-9a-f]+)\(void\)\{", b, re.M)[1], 16) in native]
    # La imagen va empaquetada y solo sus primeras páginas van seguidas desde OPB (tools/saturn_image.py): las
    # lecturas relativas a PC del código traducido tienen que caer ahí. El intérprete sí sabe ir más lejos.
    image_info = json.loads((a.image / "image.json").read_text(encoding="utf-8"))
    if "empaquetada" not in image_info:
        sys.exit(f"{a.image}: la imagen no está empaquetada; hay que rehacerla (tools/saturn_image.py)")
    op_end = image_info["empaquetada"]["paginas_en_su_sitio"] << 16
    far = [re.search(r"^void (f_[0-9a-f]+)\(void\)\{", b, re.M)[1] for b in kept if (op_reach(b) is None or op_reach(b) > op_end)]
    if far:
        sys.exit(f"funciones con lecturas relativas a PC que pueden pasar de {op_end:x}: no se pueden traducir, "
                 f"hay que quitarlas de --native: {' '.join(far)}")
    a.define.append(f"BC_OP_END=0x{op_end:08x}u")
    if a.short:
        a.define.append("BC_SHORT")
    called = {int(x, 16) for x in re.findall(r"\bf_([0-9a-f]+)\(\)", "".join(kept))} | build_host.KEEP
    stubs = sorted((defined - native) & called)
    interp = (ROOT / "runtime" / "bc_interp.h").read_text(encoding="utf-8")
    sources = {"interp": header + f"/* bc_interp.h {build_host.sha_text(interp)} */\n#define BC_OP_END 0x{op_end:08x}u\n"
                         + "#include \"bc_interp.h\"\n"
                         + "".join(f"void f_{x:x}(void){{bc_interp(0x{x:x}u);}}\n" for x in stubs),
               "dispatch": build_host.dispatcher(native, missing, True, a.dispatch_cache)}
    per = max(1, -(-len(kept) // a.chunks))
    for k in range(0, len(kept), per):
        sources[f"chunk_{k // per:02d}"] = header + (build_host.short_include() if a.short else "") + "".join(kept[k:k + per])
    for old in out.glob("chunk_*.c"):
        if old.stem not in sources:
            old.unlink()
            old.with_suffix(".o").unlink(missing_ok=True)

    # 2. Compilar. -ffixed-r14: r14 es R en todo. -foptimize-sibling-calls (va con -Os y -O2): un salto del 68000 a
    # otra rutina no deja un marco en la pila nativa.
    common = ["-m2", "-mb", "-ffixed-r14", "-ffunction-sections", "-fdata-sections", "-fno-strict-aliasing"]
    if a.task_stack:
        a.define.append(f"TASK_STACK={a.task_stack}u")
    # El NOW LOADING del arranque con la letra alta del juego (tools/boot_sign.py): una cabecera hecha aquí, con los gráficos
    # del usuario, que se queda en la carpeta del disco (work/). Sin los gráficos, la pantalla de arranque usa su letra.
    sign = ""
    if "BC_VIDEO" in a.define and BOOT_SIGN_GFX.exists():
        import numpy as np
        import boot_sign
        sign = boot_sign.header(np.fromfile(BOOT_SIGN_GFX, dtype=np.uint8))
        (out / "bc_boot_sign.h").write_text(sign, encoding="utf-8", newline="\n")
        a.define.append("BC_BOOT_SIGN")
    runtime = [*common, "-O2", "-std=gnu99", "-ffreestanding", "-fno-builtin", "-Werror=implicit-function-declaration",
               "-I", ROOT / "runtime", "-I", out, "-I", toolchain / "sh-elf" / "include" / "yaul", *[f"-D{d}" for d in a.define]]
    game = [*common, "-w", "-I", ROOT / "runtime"]
    menu = "BC_MENU" in a.define
    headers_digest = "".join(build_host.sha_text((ROOT / p).read_text(encoding="utf-8")) for p in RUNTIME_HEADERS) + build_host.sha_text(sign)
    jobs = []
    for name, body in sources.items():
        flags = [*game, "-O2"] if name in ("interp", "dispatch") else [*game, a.opt]
        jobs.append((name, out / f"{name}.c", flags, build_host.sha_text(" ".join(map(str, flags)) + body), body))
    for rel in (*RUNTIME_SOURCES, *([FRONT_SOURCE] if menu else [])):
        src = ROOT / rel
        jobs.append((src.stem, src, runtime, build_host.sha_text(" ".join(map(str, runtime)) + src.read_text(encoding="utf-8")
                                                                 + headers_digest), None))
    marks_file = out / "marks.json"
    marks = json.loads(marks_file.read_text()) if marks_file.exists() else {}

    def build(job):
        name, src, flags, digest, body = job
        if marks.get(name) == digest and (out / f"{name}.o").exists():
            return name, digest, 0, "", False
        if body is not None:
            src.write_text(body, newline="\n")
        r = run([cc, *flags, "-c", src, "-o", out / f"{name}.o"])
        return name, digest, r.returncode, (r.stdout + r.stderr)[-3000:], True

    failed, compiled = [], 0
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for name, digest, rc, err, did in pool.map(build, jobs):
            compiled += did
            if rc:
                failed.append(name)
                print(f"FALLO {name}:\n{err}")
            else:
                marks[name] = digest
                if err.strip():
                    print(f"avisos de {name}:\n{err}")
    marks_file.write_text(json.dumps(marks, indent=0))
    if failed:
        return 1

    # 3. Enlazar: RAM alta (A.BIN) y cartucho (CODE.BIN).
    (out / "boot.ld").write_text(linker_script(toolchain))
    objects = [out / f"{name}.o" for name, *_ in jobs]
    ram_code = None
    if a.ram_code and a.ram_budget:
        # Las funciones elegidas cambian de sección (.text.f_X -> .hot.f_X): la regla del cartucho ya no las coge y
        # van con el programa de la RAM alta.
        objdump = toolchain / "sh-elf" / "bin" / "objdump.exe"
        chunks = [o for o in objects if o.name.startswith("chunk_")]
        # Las secciones de código de los trozos: .text.f_X (una función del juego), .text.f_X.part.N (un pedazo que el
        # compilador ha separado de ella: va donde vaya la función) y las demás (rutinas auxiliares de la cabecera,
        # una copia por trozo: siempre a la RAM alta, porque las llama todo el mundo).
        sizes, family, helpers = {}, {}, {}
        for o in chunks:
            for line in run([objdump, "-h", o]).stdout.splitlines():
                f = line.split()
                if len(f) < 7 or not f[0].isdigit() or not f[1].startswith(".text."):
                    continue
                m = re.fullmatch(r"\.text\.(f_[0-9a-f]+)(\..+)?", f[1])
                if m:
                    parent = ".text." + m[1]
                    sizes[parent] = sizes.get(parent, 0) + int(f[2], 16)
                    family.setdefault(parent, set()).add(f[1])
                else:
                    helpers[f[1]] = helpers.get(f[1], 0) + int(f[2], 16)
        chosen, used, seen = [], sum(helpers.values()), set()
        for listing in a.ram_code:
            for token in re.sub(r"#.*", "", listing.read_text(encoding="utf-8")).split():
                section = ".text.f_%x" % int(token, 16)
                if section in seen or section not in sizes or used + sizes[section] > a.ram_budget:
                    continue
                seen.add(section)
                chosen.append(section)
                used += sizes[section]
        renames = sorted(helpers) + sorted(x for c in chosen for x in family[c])
        (out / "ram_code.rsp").write_text("\n".join(f"--rename-section {x}=.hot{x[5:]}" for x in renames) + "\n")
        moved = []
        for o in chunks:
            r = run([objcopy, "@ram_code.rsp", o, out / f"ram_{o.name}"])
            if r.returncode:
                print((r.stdout + r.stderr)[-2000:])
                return 1
            moved.append(out / f"ram_{o.name}")
        objects = [o for o in objects if o not in chunks] + moved
        ram_code = dict(funciones=len(chosen), bytes=used, presupuesto=a.ram_budget, de=len(sizes), bytes_de_todas=sum(sizes.values()),
                        rutinas_auxiliares={k[6:]: v for k, v in sorted(helpers.items())},
                        pedazos_separados=sum(len(v) - 1 for v in family.values()))
    (out / "objects.rsp").write_text("\n".join(str(o).replace("\\", "/") for o in objects))
    r = run([cc, "-m2", "-mb", "-nostdlib", "-static", "-T", out / "boot.ld", "-L", lib, lib / "crt0.o", lib / "init.o",
             "@objects.rsp", f"-Wl,--defsym=___master_stack=0x{MASTER_STACK:08x}", f"-Wl,--defsym=___slave_stack=0x{SLAVE_STACK:08x}",
             "-Wl,--gc-sections", "-Wl,-Map,boot.map", "-lyaul", "-lgcc", "-o", "boot.elf"])
    if r.returncode:
        print((r.stdout + r.stderr)[-4000:])
        return 1
    for cmd in ([objcopy, "-O", "binary", "-R", ".cart", "boot.elf", "A.BIN"], [objcopy, "-O", "binary", "-j", ".cart", "boot.elf", "CODE.BIN"]):
        r = run(cmd)
        if r.returncode:
            print((r.stdout + r.stderr)[-2000:])
            return 1
    nm = run([toolchain / "sh-elf" / "bin" / "nm.exe", "-n", "boot.elf"]).stdout
    symbols = {x.split()[2]: int(x.split()[0], 16) for x in nm.splitlines() if len(x.split()) == 3}
    (out / "symbols.json").write_text(json.dumps(symbols, indent=0))
    # Para el perfil (tools/saturn_run.py --profile): símbolos de código con su tamaño.
    sized = run([toolchain / "sh-elf" / "bin" / "nm.exe", "-n", "-S", "boot.elf"]).stdout
    functions = []
    for x in sized.splitlines():
        f = x.split()
        if len(f) == 4 and f[2] in "tT":
            functions.append([int(f[0], 16), int(f[1], 16), f[3]])
        elif len(f) == 3 and f[1] in "tT":
            functions.append([int(f[0], 16), 0, f[2]])
    (out / "functions.json").write_text(json.dumps(functions))
    sections = {}
    for line in run([toolchain / "sh-elf" / "bin" / "objdump.exe", "-h", "boot.elf"]).stdout.splitlines():
        f = line.split()
        if len(f) >= 7 and f[0].isdigit():
            sections[f[1]] = dict(bytes=int(f[2], 16), direccion=f"{int(f[3], 16):08x}")
    code = (out / "CODE.BIN").read_bytes() if (out / "CODE.BIN").exists() else b""
    binary = bytearray((out / "A.BIN").read_bytes())
    end, low_end = symbols["___end"], symbols["___low_end"]
    if len(binary) >= 0x100000 or end > MASTER_STACK - STACK_MARGIN:
        sys.exit(f"la RAM alta no deja sitio a la pila principal: lo enlazado acaba en {end:08x}")
    # El cartucho: el código traducido en sectores enteros, la imagen empaquetada detrás y, detrás, lo que quede.
    packed_bytes = image_info["empaquetada"]["bytes"]
    cart_free = CART_BYTES - (-(-len(code) // 2048) * 2048 + packed_bytes)
    if symbols["___cart_code_end"] - CART != len(code) or cart_free < 0:
        sys.exit(f"el código traducido ({len(code)} bytes) y la imagen ({packed_bytes}) no caben en el cartucho: sobran {-cart_free}")
    if low_end > 0x00300000:
        sys.exit(f"la RAM baja se desborda: {low_end:08x}")
    # Lo que CODE.BIN tiene que sumar una vez cargado, y el código de A.BIN, que en marcha no cambia: es lo que mira el aviso
    # de un fallo (bc_load_sums y panel_report en saturn/bc_main.c).
    at = symbols["_bc_load_sums"] - HIGH
    if bytes(binary[at:at + 24]) != struct.pack(">6I", 0x53554d30, 0, 0, 0, 0, 0):
        sys.exit("bc_load_sums no está donde A.BIN debería tenerlo")
    if sections[".text"]["direccion"] != f"{HIGH:08x}":
        sys.exit("el código de la RAM alta no empieza al principio de A.BIN")
    text_bytes = sections[".text"]["bytes"] & ~3
    binary[at:at + 24] = struct.pack(">6I", 0x53554d31, len(code), words_sum(code), text_bytes, words_sum(bytes(binary[:text_bytes])), 0)
    (out / "A.BIN").write_bytes(bytes(binary))

    # 4. Cabecera de arranque.
    ipdir = toolchain / "share" / "yaul" / "ip"
    ip = (ipdir / "ip.sx").read_text()
    # Aparatos: J, el mando; T, el multitap. Regiones: las cuatro de las que ip.sx lleva su texto; una consola de otra
    # (de las que casi no hay) lo busca en la cabecera, no lo encuentra y rechaza el disco aunque su letra esté.
    title = a.title or ("BATTLE CIRCUIT" if menu else "BATTLE CIRCUIT PRUEBA DE LOGICA")
    if len(title) > 112 or not re.fullmatch(r"[A-Z0-9 /:.,-]+", title) or not re.fullmatch(r"V\d\.\d{3}", a.disc_version) or not re.fullmatch(r"\d{8}", a.disc_date):
        sys.exit("--title (hasta 112 letras mayúsculas, números y signos), --disc-version (V0.000) o --disc-date (AAAAMMDD) no valen")
    values = {"VERSION": a.disc_version, "RELEASE_DATE": a.disc_date, "AREAS": "JTUE".ljust(10),
              "PERIPHERALS": ("JT" if menu else "J").ljust(16),
              "TITLE": title.ljust(112), "MASTER_STACK_ADDR": f"0x{MASTER_STACK:08x}",
              "SLAVE_STACK_ADDR": f"0x{SLAVE_STACK:08x}", "1ST_READ_ADDR": f"0x{HIGH:08x}", "1ST_READ_SIZE": "0"}
    for key, value in values.items():
        ip = ip.replace("$" + key, value)
    (out / "ip.S").write_text(ip)
    for cmd in ([cc, "-m2", "-mb", "-c", "ip.S", "-Wa,-I" + str(ipdir), "-o", "ip.o"],
                [cc, "-m2", "-mb", "-nostdlib", "-T", lib / "ldscripts" / "ip.x", "ip.o", "-o", "IP.BIN"]):
        r = run(cmd)
        if r.returncode:
            print((r.stdout + r.stderr)[-2000:])
            return 1

    # 5. El disco.
    script, eeprom = a.script, a.eeprom
    if a.capture:
        script = free_run.script_from_capture(a.capture)
        info = ROOT / "work" / "mame" / a.capture / "run.json"
        nv = json.loads(info.read_text(encoding="utf-8")).get("eeprom") if info.exists() else None
        if nv and not eeprom:
            eeprom = ROOT / "work" / "nvram" / nv / "eeprom"
    test, script_bytes = test_file(a.stop, script, eeprom)
    cd = out / "cd"
    if cd.exists():
        shutil.rmtree(cd)
    cd.mkdir()
    (cd / "A.BIN").write_bytes(bytes(binary))
    (cd / "CODE.BIN").write_bytes(code)
    shutil.copyfile(a.image / "BC.ROM", cd / "BC.ROM")
    (cd / "TEST.BIN").write_bytes(test)
    packs = warnings = None
    if "BC_VIDEO" in a.define and a.warnings.exists():
        shutil.copyfile(a.warnings, cd / "NOCART.BIN")
        warnings = dict(archivo=str(a.warnings), sha256=sha(a.warnings))
    if "BC_VIDEO" in a.define:
        if not a.packs.exists():
            sys.exit(f"faltan los paquetes de gráficos: {a.packs} (tools/gfx_packs.py)")
        shutil.copyfile(a.packs, cd / "PACKS.BIN")
        packs = dict(archivo=str(a.packs), bytes=a.packs.stat().st_size, sha256=sha(a.packs))
        if menu and a.packs_japan.exists():
            shutil.copyfile(a.packs_japan, cd / "PACKSJ.BIN")
            packs["japon"] = dict(archivo=str(a.packs_japan), bytes=a.packs_japan.stat().st_size, sha256=sha(a.packs_japan))
    sound = None
    if "BC_SOUND" in a.define:
        if not a.sound.exists():
            sys.exit(f"falta el sonido: {a.sound} (tools/sound_packs.py)")
        shutil.copyfile(a.sound, cd / "SOUND.BIN")
        sound = dict(archivo=str(a.sound), bytes=a.sound.stat().st_size, sha256=sha(a.sound))
        if menu and a.sound_japan.exists():
            shutil.copyfile(a.sound_japan, cd / "SOUNDJ.BIN")
            sound["japon"] = dict(archivo=str(a.sound_japan), bytes=a.sound_japan.stat().st_size, sha256=sha(a.sound_japan))
    regions = None
    if menu and a.regions.exists() and not a.no_regions:
        shutil.copyfile(a.regions, cd / "REGION.BIN")
        regions = dict(archivo=str(a.regions), sha256=sha(a.regions),
                       regiones=json.loads(a.regions.with_suffix(".json").read_text(encoding="utf-8"))["regiones"])
    licence = toolchain.parent / "libyaul" / "LICENSE"
    if licence.exists():
        shutil.copyfile(licence, cd / "LIBYAUL.TXT")
    name = out.name
    volume = a.volume or ("BATTLE_CIRCUIT" if menu else None)
    if volume and not re.fullmatch(r"[A-Z0-9_]{1,32}", volume):
        sys.exit("--volume: hasta 32 letras mayúsculas, números y _")
    layout = (saturn_iso.make_iso(cd, out / "IP.BIN", out / f"{name}.iso", volume=volume, label=title, date=a.disc_date) if volume
              else saturn_iso.make_iso(cd, out / "IP.BIN", out / f"{name}.iso"))
    cue = f'FILE "{name}.iso" BINARY\n  TRACK 01 MODE1/2048\n    INDEX 01 00:00:00\n'
    music = None
    if "BC_SOUND" in a.define and not a.no_music:
        # las pistas de audio: un fichero por pista, que empieza con sus dos segundos de silencio (índice 0) y sigue
        # con la música (índice 1), como el disco final de The Punisher. Con PREGAP (el silencio fuera del fichero)
        # el emulador se salta los dos primeros segundos de cada fichero.
        recipe = a.music / "musica.json"
        if not recipe.exists():
            sys.exit(f"falta la música: {recipe} (tools/sound_music.py), o --no-music")
        tracks = sorted(json.loads(recipe.read_text(encoding="utf-8"))["pistas"], key=lambda t: t["pista"])
        if [t["pista"] for t in tracks] != list(range(2, 2 + len(tracks))):
            sys.exit(f"{recipe}: las pistas no van seguidas desde la 2")
        table = a.sound.parent / "sonido.json"
        if table.exists():
            wanted = {m["pista"] for m in json.loads(table.read_text(encoding="utf-8"))["resumen"]["musica"]["ordenes"]}
            if wanted - {t["pista"] for t in tracks}:
                sys.exit(f"la tabla de sonido manda tocar pistas que no están en {recipe}: {sorted(wanted - {t['pista'] for t in tracks})}")
        for t in tracks:
            source = a.music / f"pista{t['pista']:02d}.raw"
            if not source.exists() or source.stat().st_size != t["bytes"] or t["bytes"] % 2352:
                sys.exit(f"{source}: no está o no mide lo que dice {recipe}")
            gap = t.get("silencio_previo_sectores", 0)
            if not gap:
                sys.exit(f"{recipe}: las pistas no llevan su silencio previo; hay que rehacerlas (tools/sound_music.py)")
            if a.copy_music:
                shutil.copyfile(source, out / source.name)
                named = source.name
            else:
                named = os.path.relpath(source, out).replace(os.sep, "/")
            cue += (f'FILE "{named}" BINARY\n  TRACK {t["pista"]:02d} AUDIO\n    INDEX 00 00:00:00\n'
                    f'    INDEX 01 {gap // 4500:02d}:{gap // 75 % 60:02d}:{gap % 75:02d}\n')
        music = dict(carpeta=str(a.music), copiadas=a.copy_music, pistas=len(tracks), primera=tracks[0]["pista"],
                     sectores=sum(t["bytes"] for t in tracks) // 2352, segundos=round(sum(t["segundos"] for t in tracks), 1),
                     de_ellos_de_silencio_previo=sum(t["silencio_previo_sectores"] for t in tracks),
                     receta_sha256=sha(recipe),
                     sectores_del_disco=layout["sectores"] + sum(t["bytes"] // 2352 for t in tracks) if "sectores" in layout else None)
        (out / f"{name}-datos.cue").write_text(cue[:cue.index('FILE "', 1)])      # el mismo disco sin la música
    (out / f"{name}.cue").write_text(cue)
    info = dict(mapa=a.map, funciones=len(defined), traducidas=len(native), interpretadas=len(defined - native),
                entradas_al_interprete_por_nombre=len(stubs), pedidas_que_no_estan_en_el_mapa=unknown,
                opciones=dict(juego=a.opt, macros=a.define, accesos_de_32_bits=a.mem32, cache_del_despachador=a.dispatch_cache),
                ram_alta=dict(programa_bytes=len(binary), final=f"{end:08x}", libre_hasta_la_pila=MASTER_STACK - end,
                              secciones={k: v for k, v in sections.items() if k in (".text", ".rodata", ".data", ".bss")}),
                ram_baja=dict(final=f"{low_end:08x}", usada=low_end - 0x00200000, libre=0x00300000 - low_end),
                cartucho=dict(codigo_bytes=len(code), imagen_bytes=packed_bytes, imagen_sin_empaquetar_bytes=image_info["bytes"],
                              libre_bytes=cart_free),
                # Los dos tramos del almacén de casillas de objeto (saturn/bc_main.c, con BC_VIDEO): lo que queda de la
                # RAM baja detrás de lo enlazado, desde un múltiplo de 32, y lo que queda del cartucho. Con estos
                # números imita el PC a esta consola (tools/video_check.py --saturn-build).
                almacen=dict(ram_baja_bytes=0x00300000 - ((low_end + 31) & ~31), cartucho_bytes=cart_free),
                contadores=int(re.search(r"\bD_COUNT=(\d+)", (ROOT / "saturn" / "bc_main.c").read_text(encoding="utf-8")).group(1)),
                codigo_traducido_en_ram_alta=ram_code, codigo_acortado=short_info and dict(short_info, entradas_de=a.short),
                prueba=dict(interrupciones=a.stop, grabacion=a.capture, guion=str(script) if script else None,
                            guion_bytes=script_bytes, eeprom=str(eeprom) if eeprom else None),
                cabecera=dict(titulo=title, version=a.disc_version, fecha=a.disc_date),
                imagen=image_info["sha256"], paquetes_de_graficos=packs, sonido=sound, regiones=regions, avisos_del_cartucho=warnings,
                musica=music, disco=layout, iso_sha256=sha(out / f"{name}.iso"),
                compilados_ahora=compiled, segundos=round(time.time() - start),
                entradas={**{p: translate.sha(ROOT / p) for p in (*RUNTIME_SOURCES, *RUNTIME_HEADERS, "runtime/bc_interp.h",
                                                                  *([FRONT_SOURCE] if menu else []))},
                          f"work/lift/{a.map}-host/lifted_mem.c": translate.sha(lifted / "lifted_mem.c")})
    (out / "build.json").write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: info[k] for k in ("traducidas", "interpretadas", "codigo_traducido_en_ram_alta", "ram_alta", "ram_baja", "cartucho", "almacen", "prueba",
                                           "compilados_ahora", "segundos")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
