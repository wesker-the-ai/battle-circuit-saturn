#!/usr/bin/env python3
"""Construye el comprobador del PC (fase 3): C traducido (variante host) -> despachador -> bc_host.exe.

uso: build_host.py --map NOMBRE [--out work/host/NOMBRE] [--opt -O1] [--jobs N] [--chunks N] [--gcc RUTA]

Pasos (cada uno se salta si lo que produce sigue al día):
  1. traducción "host" del mapa (tools/translate.py: llamadas lógicas más las puertas del núcleo de tareas), con
     su recibo; si falta o no está al día, se genera
  2. el C traducido se parte en trozos de funciones enteras; en la cabecera de cada trozo, la marca de instrucción
     P(a) guarda las banderas antes de avisar al comprobador (así se pueden comparar con MAME en cada interrupción)
  3. despachador de saltos calculados: tabla ordenada de las entradas de código traducidas, menos las del
     planificador nativo
  4. gcc: trozos en paralelo, tools/host/bc_host.c y enlace; con los mismos trozos enlaza también bc_free.exe, la
     ejecución libre con la máquina de Saturn (tools/host/bc_free.c, tools/free_run.py)
Escribe build.json (qué entró y qué salió, con sha256). Todo queda en --out; deriva del ROM: se queda en work/.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import lift_opt  # noqa: E402
import sem_audit  # noqa: E402  (find_gcc)
import sh2_measure  # noqa: E402  (split_blocks)
import translate  # noqa: E402

# Entradas del planificador nativo (runtime/bc_kernel_body.h): ni se despachan ni las llama nadie por puntero.
NATIVE = set(range(0x1170, 0x129a)) | {0x12a4, 0x12bc, 0x12d2, 0x12ea, 0x131e, 0x1340, 0x1356, 0x136a}
P_HOOK = ("\n/* Comprobador del PC: antes de cada instrucción, banderas a la vista y aviso (tools/build_host.py). */\n"
          "#undef P\n#define P(a) do{CCOUT();irq_check(a);}while(0)\n")
# Lo que sigue va después de la cabecera del C traducido, así que solo cambia lo que hay en el cuerpo de las rutinas
# (y en el intérprete), no las funciones de la cabecera:
#  - los accesos a la placa por dirección fija (y todos los del intérprete) se marcan con bc_abs_*: en Saturn son los
#    únicos que pasan por el modelo de la placa; los que van por un registro de direcciones tocan la memoria sin más
#  - cada lectura del ROM avisa, si alguien lo pide (rom_watch), de por qué vista se lee: 0 datos, 1 relativa a PC
#    (o palabra de instrucción, en el intérprete). Con eso se construye y se vigila la imagen única de Saturn.
IO_HOOK = (
    "extern u32 bc_abs_r8(u32),bc_abs_r16(u32),bc_abs_r32(u32);extern void bc_abs_w8(u32,u32),bc_abs_w16(u32,u32),bc_abs_w32(u32,u32);\n"
    "#define IOR8(a) bc_abs_r8(a)\n#define IOR16(a) bc_abs_r16(a)\n#define IOR32(a) bc_abs_r32(a)\n"
    "#define IOW8(a,v) bc_abs_w8(a,v)\n#define IOW16(a,v) bc_abs_w16(a,v)\n#define IOW32(a,v) bc_abs_w32(a,v)\n"
    "extern u8 *rom_watch;extern void rom_read(u32,u32,u32);\n"
    "#define ROM_SEEN(a_,n,kind) do{if(rom_watch&&((a_)&0xffffffu)<0x400000u)rom_read((a_)&0xffffffu,n,kind);}while(0)\n"
    "#undef RD8\n#undef RD16\n#undef RD32\n#undef ROM32\n#undef OP8\n#undef OP16\n#undef OP32\n"
    "#define RD8(a) ({u32 a_=(u32)(a);ROM_SEEN(a_,1,0);(u8)host_rd8(a_);})\n"
    "#define RD16(a) ({u32 a_=(u32)(a);ROM_SEEN(a_,2,0);(u16)host_rd16(a_);})\n"
    "#define RD32(a) ({u32 a_=(u32)(a);ROM_SEEN(a_,4,0);host_rd32(a_);})\n"
    "#define ROM32(o) RD32(o)\n"
    "#define OP8(a) ({u32 a_=(u32)(a)&0x3fffffu;ROM_SEEN(a_,1,1);(u8)OPB[a_];})\n"
    "#define OP16(a) ({u32 a_=(u32)(a)&0x3fffffu;ROM_SEEN(a_,2,1);(u16)(((u32)OPB[a_]<<8)|OPB[(a_+1u)&0x3fffffu]);})\n"
    "#define OP32(a) ({u32 a_=(u32)(a)&0x3fffffu;ROM_SEEN(a_,4,1);lift_read32(OPB+a_);})\n"
    "extern int gfx_watch;extern void gfx_written(u32,u32);\n"
    "#define GFX_SEEN(a_,n) do{if(gfx_watch&&(((a_)>>18)&0x3fu)==0x24u)gfx_written((a_)&0xffffffu,n);}while(0)\n"
    "#undef WR8\n#undef WR16\n#undef WR32\n"
    "#define WR8(a,v) ({u32 a_=(u32)(a);GFX_SEEN(a_,1);host_wr8(a_,(v));})\n"
    "#define WR16(a,v) ({u32 a_=(u32)(a);GFX_SEEN(a_,2);host_wr16(a_,(v));})\n"
    "#define WR32(a,v) ({u32 a_=(u32)(a);GFX_SEEN(a_,4);host_wr32(a_,(v));})\n")
P_HOOK += IO_HOOK
# El código acortado (tools/lift_opt.py) lleva los registros y las banderas en variables: el aviso solo cuenta.
SHORT_HOOK = IO_HOOK + "#undef P\n#define P(a) irq_check(a)\n"
SHORT_HEADER = "runtime/bc_short.h"
HOST_SOURCES = ("tools/host/bc_host.c", "runtime/bc_kernel_body.h", "runtime/bc_kernel_mem.h",
                "tools/host/bc_picture.c", "tools/host/bc_picture.h", "runtime/bc_board.h", "runtime/bc_fix.h",
                "runtime/bc_gfxram.h")
HOST_OBJECTS = ("bc_host", "bc_picture")        # tools/host/<nombre>.c; se recompilan si cambia cualquier fuente de arriba
# Ejecución libre (fase 4): los mismos trozos, con la máquina de Saturn en lugar de la grabación de MAME.
FREE_SOURCES = ("tools/host/bc_free.c", "runtime/bc_machine.h", "runtime/bc_board.h", "runtime/bc_fix.h",
                "runtime/bc_sound.h",
                "runtime/bc_arith.h", "runtime/bc_kernel_body.h", "runtime/bc_kernel_mem.h", "tools/host/bc_vcheck.h",
                "runtime/bc_scene.h", "runtime/bc_front.h", "runtime/bc_gfxram.h", "runtime/bc_fit.h", "runtime/bc_pause.h")
# La portada de la versión de Saturn (el menú): se enlaza con la ejecución libre.
FRONT_SOURCES = ("runtime/bc_front.c", "runtime/bc_front.h")
# La imagen de Saturn en el PC (tools/host/bc_vcheck.c): se enlaza con la ejecución libre, junto al modelo de la placa.
VCHECK_SOURCES = ("tools/host/bc_vcheck.c", "tools/host/bc_vcheck.h", "runtime/bc_video.h", "runtime/bc_screen.h", "runtime/bc_unpack.h",
                  "runtime/bc_scene.h", "tools/host/bc_picture.h", "runtime/bc_gfxram.h", "runtime/bc_fit.h")
KEEP = {0xbe8}                                  # rutinas que el comprobador llama por su nombre (la interrupción de vídeo)


def sha_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def short_include() -> str:
    text = (ROOT / SHORT_HEADER).read_text(encoding="utf-8")
    return f"/* {SHORT_HEADER} {sha_text(text)} */\n#include \"{pathlib.Path(SHORT_HEADER).name}\"\n"


def joined_pages(image: pathlib.Path) -> str:
    """opt_joined (runtime/bc_short.h): qué páginas del 68000 tienen la siguiente detrás en la memoria de la consola."""
    info = json.loads((image / "image.json").read_text(encoding="utf-8"))
    moved = {int(k, 16): int(v, 16) for k, v in info["empaquetada"]["paginas_movidas"].items()}
    two = {int(x, 16) for x in info["paginas_con_dos_vistas"]}
    pages = info["bytes"] >> 16
    place = [moved.get(p, p << 16) for p in range(pages)]
    joined = [int(p + 1 < pages and p not in two and p + 1 not in two and place[p + 1] == place[p] + 0x10000) for p in range(256)]
    joined[0x90] = 1                            # la RAM de vídeo: 910000 va detrás de 900000 (saturn/bc_main.c, BC_SHORT)
    return "const unsigned char opt_joined[256]={" + ",".join(map(str, joined)) + "};\n"


def dispatcher(defined: set, missing: list, hybrid: bool = False, cache: int = 0, census: bool = False) -> str:
    """defined: las funciones que van traducidas. hybrid: lo que no esté en la tabla se interpreta (bc_interp).
    cache: entradas (potencia de dos) de una tabla que recuerda el resultado de las últimas búsquedas, también las que
    no encuentran nada; en Saturn la búsqueda por mitades falla la caché del procesador en casi cada paso.
    census: deja en bc_entry por qué entrada (su número más uno) va lo que se está ejecutando (bc_free.c, --entry-census)."""
    table = sorted(defined - NATIVE)
    out = ["typedef unsigned int u32;extern void f_badjump(u32),f_unhandled(u32),bc_interp(u32);\n"]
    out += [f"extern void f_{x:x}(void);\n" for x in table]
    out += [f"void f_{x:x}(void){{f_unhandled(0x{x:x}u);}}\n" for x in missing]
    out.append("static const struct{u32 key;void(*run)(void);}table[]={\n" + "".join(f"{{0x{x:x}u,f_{x:x}}},\n" for x in table)
               + "{0xffffffffu,0}};\n")
    out.append(f"static int {'search' if cache else 'find'}(u32 at){{unsigned low=0,high=sizeof table/sizeof table[0]-1;\n"
               "while(low<high){unsigned mid=(low+high)>>1;if(table[mid].key==at)return (int)mid;"
               "if(table[mid].key<at)low=mid+1;else high=mid;}\nreturn -1;}\n")
    if cache:
        if cache & (cache - 1):
            raise ValueError("cache: potencia de dos")
        # La clave guardada es la dirección más uno: el cero de .bss es "vacío".
        out.append(f"static struct{{u32 key;int at;}}seen[{cache}];\n"
                   f"static int find(u32 at){{unsigned h=(at>>1)&{cache - 1}u;if(seen[h].key==at+1u)return seen[h].at;\n"
                   "{int i=search(at);seen[h].key=at+1u;seen[h].at=i;return i;}}\n")
    run = "table[i].run()"
    if census:
        out.append("unsigned bc_entry;u32 bc_entry_key(unsigned e){return table[e-1u].key;}\n"
                   "static void enter(int i){unsigned before=bc_entry;bc_entry=(unsigned)i+1u;table[i].run();bc_entry=before;}\n")
        run = "enter(i)"
    if not hybrid:
        out.append("/* Saltos calculados: la dirección tiene que ser una entrada de código traducido (bus de 24 bits). */\n"
                   f"void f_dispatch(u32 a){{int i=find(a&0xffffffu);if(i>=0){run};else f_badjump(a);}}\n")
    else:
        # Para el intérprete (runtime/bc_interp.h, I_NATIVE_NEAR): un bit por cada 16 bytes del primer MiB con alguna
        # entrada traducida.
        if table and table[-1] >= 0x100000:
            raise ValueError("hay código traducido por encima del primer MiB: bc_native_map no llega")
        bits = bytearray(0x2000)
        for x in table:
            bits[x >> 7] |= 1 << ((x >> 4) & 7)
        out.append("const unsigned char bc_native_map[8192]={" + ",".join(map(str, bits)) + "};\n")
        # Las entradas del planificador nativo no se interpretan: solo se llega a ellas por trap o por la puerta de
        # 0x1170, que el intérprete conoce. Un salto calculado a otra es un error.
        kernel = sorted(NATIVE - {0x1170})
        out.append("static int kernel(u32 at){" + f"return at>0x{kernel[0] - 1:x}u&&at<=0x{kernel[-1]:x}u&&("
                   + "||".join(f"at==0x{x:x}u" for x in kernel if x >= 0x129a) + f"||at<0x129au);}}\n")
        out.append("/* Saltos calculados: una entrada de código traducido se ejecuta nativa; lo demás se interpreta. */\n"
                   f"void f_dispatch(u32 a){{u32 at=a&0xffffffu;int i=find(at);if(i>=0){run};"
                   "else if(kernel(at))f_badjump(a);else bc_interp(at);}\n"
                   "/* Para el intérprete: 0 si en esa dirección no hay rutina traducida. */\n"
                   f"int f_dispatch_try(u32 a){{int i=find(a&0xffffffu);if(i<0)return 0;{run};return 1;}}\n")
    out.append("/* Continuaciones tras un retorno que no vuelve a quien llamó: por ahora, cualquier entrada. */\n"
               "void f_dispatch_ret(u32 a){f_dispatch(a);}\n")
    return "".join(out)


def read_native(word: str, defined: set):
    """all: todo traducido (None). none: todo interpretado. Si no, archivo de direcciones en hexadecimal."""
    if word == "all":
        return None, 0
    if word == "none":
        return set(), 0
    wanted = set()
    for line in pathlib.Path(word).read_text().splitlines():
        for token in line.split("#")[0].split():
            wanted.add(int(token, 16))
    return wanted & defined, len(wanted - defined)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--out", type=pathlib.Path)
    ap.add_argument("--dumps", type=pathlib.Path, default=translate.CHANGED)
    ap.add_argument("--opt", default="-O1")
    ap.add_argument("--jobs", type=int, default=os.cpu_count() or 4)
    ap.add_argument("--chunks", type=int, default=48)
    ap.add_argument("--gcc")
    ap.add_argument("--native", default="all",
                    help="all (todo traducido), none (todo por el intérprete) o un archivo con las direcciones de las "
                         "funciones que van traducidas; con algo distinto de all hay que dar --out")
    ap.add_argument("--short", help="acortar el código traducido (tools/lift_opt.py): archivo con las entradas que quedan "
                                    "como función. Solo para bc_free.exe: la comparación con MAME, instrucción a "
                                    "instrucción, se hace con el C del traductor")
    ap.add_argument("--image", type=pathlib.Path, default=ROOT / "work" / "saturn" / "image",
                    help="con --short, la imagen de la que sale el reparto de páginas de la consola")
    ap.add_argument("--entry-census", action="store_true",
                    help="para bc_free.exe --entry-census: apunta por qué entrada va lo que se está ejecutando")
    a = ap.parse_args(argv)
    if a.native != "all" and not a.out:
        sys.exit("--native distinto de all necesita --out (para no pisar el comprobador de la fase 3)")
    if a.short and a.native in ("all", "none"):
        sys.exit("--short necesita en --native el archivo de las funciones que van traducidas")
    out = (a.out or ROOT / "work" / "host" / a.map).resolve()
    out.mkdir(parents=True, exist_ok=True)
    gcc = sem_audit.find_gcc(a.gcc)
    if not gcc:
        sys.exit("no encuentro gcc: pásalo con --gcc")
    lifted = ROOT / "work" / "lift" / f"{a.map}-host"
    if translate.check(lifted):
        translate.generate(a.map, "host", a.dumps)
    stale = translate.check(lifted)
    if stale:
        sys.exit("C traducido no al día:\n  " + "\n  ".join(stale))
    start = time.time()
    text = (lifted / "lifted_mem.c").read_text()
    header, blocks = sh2_measure.split_blocks(text)
    defined = {int(x, 16) for x in re.findall(r"^void f_([0-9a-f]+)\(void\)\{", text, re.M)}
    declared = {int(x, 16) for x in re.findall(r"^extern void f_([0-9a-f]+)\(void\);", header, re.M)}
    missing = sorted(declared - defined)
    sources = {}
    native, unknown = read_native(a.native, defined)
    stubs = []
    hook = P_HOOK
    short_info = None
    if a.short:
        short, short_info, _ = lift_opt.build(text, native, read_native(a.short, defined)[0], kernel=NATIVE)
        native, blocks = {r for r, _ in short}, [body for _, body in short]
        hook = SHORT_HOOK + short_include()
    if native is not None:
        # Las funciones fuera de `native` pierden el cuerpo. Las que el código traducido que queda (o el comprobador)
        # llama por su nombre se quedan en una línea que entra en el intérprete; a las demás se llega por f_dispatch.
        kept = []
        for b in blocks:
            if int(re.search(r"^void f_([0-9a-f]+)\(void\)\{", b, re.M)[1], 16) in native:
                kept.append(b)
        called = {int(x, 16) for x in re.findall(r"\bf_([0-9a-f]+)\(\)", "".join(kept))} | KEEP
        stubs = sorted((defined - native) & called)
        blocks = kept
        interp = (ROOT / "runtime" / "bc_interp.h").read_text(encoding="utf-8")
        sources["interp"] = (header + IO_HOOK + (short_include() if a.short else "") + f"/* bc_interp.h {sha_text(interp)} */\n#define BC_INTERP_STEP\n#include \"bc_interp.h\"\n"
                             + "".join(f"void f_{x:x}(void){{bc_interp(0x{x:x}u);}}\n" for x in stubs))
    per = max(1, -(-len(blocks) // a.chunks))
    for k in range(0, len(blocks), per):
        sources[f"chunk_{k // per:02d}"] = header + hook + "".join(blocks[k:k + per])
    sources["dispatch"] = dispatcher(defined if native is None else native, missing, native is not None, census=a.entry_census)
    if a.short:
        sources["dispatch"] += joined_pages(a.image)
    # -foptimize-sibling-calls: un salto del 68000 a la entrada de otra rutina (o de la suya) sale en C como
    # "f_x();return;". Sin convertirlo en salto, el bucle principal de una tarea apila un marco por vuelta y agota
    # la pila nativa (visto: tarea de 0x219CC, 360 bytes por imagen). bc_host vigila el máximo de pila por tarea.
    flags = [a.opt, "-foptimize-sibling-calls", "-fno-strict-aliasing", "-DHOST", "-DPREEMPT", "-w"]
    if a.entry_census:
        flags.append("-DBC_ENTRY_CENSUS")
    if a.short:
        flags.append("-DBC_SHORT")
    marks = out / "marks.json"
    done = json.loads(marks.read_text()) if marks.exists() else {}
    jobs = []
    for name, body in sources.items():
        digest = sha_text(" ".join(flags) + body)
        if done.get(name) != digest or not (out / f"{name}.o").exists():
            (out / f"{name}.c").write_text(body)
            jobs.append((name, out / f"{name}.c", digest))
    for old in out.glob("chunk_*.c"):                       # trozos de una partición anterior
        if old.stem not in sources:
            old.unlink()
            old.with_suffix(".o").unlink(missing_ok=True)
    host_digest = sha_text(" ".join(flags) + "".join((ROOT / p).read_text(encoding="utf-8") for p in HOST_SOURCES))
    for name in HOST_OBJECTS:
        if done.get(name) != host_digest or not (out / f"{name}.o").exists():
            jobs.append((name, ROOT / "tools" / "host" / f"{name}.c", host_digest))
    free_digest = sha_text(" ".join(flags) + "".join((ROOT / p).read_text(encoding="utf-8") for p in FREE_SOURCES))
    if done.get("bc_free") != free_digest or not (out / "bc_free.o").exists():
        jobs.append(("bc_free", ROOT / "tools" / "host" / "bc_free.c", free_digest))
    vcheck_digest = sha_text(" ".join(flags) + "".join((ROOT / p).read_text(encoding="utf-8") for p in VCHECK_SOURCES))
    if done.get("bc_vcheck") != vcheck_digest or not (out / "bc_vcheck.o").exists():
        jobs.append(("bc_vcheck", ROOT / "tools" / "host" / "bc_vcheck.c", vcheck_digest))
    front_digest = sha_text(" ".join(flags) + "".join((ROOT / p).read_text(encoding="utf-8") for p in FRONT_SOURCES))
    if done.get("bc_front") != front_digest or not (out / "bc_front.o").exists():
        jobs.append(("bc_front", ROOT / "runtime" / "bc_front.c", front_digest))

    def build(job):
        name, src, digest = job
        own = ["-O2" if x == a.opt else x for x in flags] if name in ("bc_picture", "bc_vcheck") else flags     # el dibujo, deprisa
        r = subprocess.run([gcc, *own, "-I", str(ROOT / "runtime"), "-I", str(ROOT / "tools" / "host"), "-c", str(src),
                            "-o", str(out / f"{name}.o")], capture_output=True, text=True)
        return name, digest, r.returncode, (r.stdout + r.stderr)[-3000:]

    failed = []
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for name, digest, rc, err in pool.map(build, jobs):
            if rc:
                failed.append(name)
                print(f"FALLO {name}:\n{err}")
            else:
                done[name] = digest
    marks.write_text(json.dumps(done, indent=0))
    if failed:
        return 1
    exe = out / "bc_host.exe"
    if a.short:
        exe.unlink(missing_ok=True)
    objects = [str(out / f"{name}.o") for name in sources] + [str(out / f"{name}.o") for name in HOST_OBJECTS]
    rsp = out / "objects.rsp"
    rsp.write_text("\n".join(o.replace("\\", "/") for o in objects))
    r = subprocess.run([gcc, f"@{rsp}", "-Wl,--stack,33554432", "-o", str(exe)], capture_output=True, text=True) if not a.short else None
    if r and r.returncode:
        print((r.stdout + r.stderr)[-4000:])
        return 1
    free_exe = out / "bc_free.exe"
    free_rsp = out / "objects-free.rsp"
    free_rsp.write_text("\n".join(str(out / f"{name}.o").replace("\\", "/") for name in [*sources, "bc_free", "bc_front", "bc_vcheck", "bc_picture"]))
    r = subprocess.run([gcc, f"@{free_rsp}", "-Wl,--stack,33554432", "-o", str(free_exe)], capture_output=True, text=True)
    if r.returncode:
        print((r.stdout + r.stderr)[-4000:])
        return 1
    info = dict(mapa=a.map, opciones=flags, funciones=len(defined),
                en_el_despachador=len((defined if native is None else native) - NATIVE),
                traducidas=len(defined) if native is None else len(native),
                interpretadas=0 if native is None else len(defined - native), entradas_al_interprete_por_nombre=len(stubs),
                pedidas_que_no_estan_en_el_mapa=unknown,
                sin_definir=[f"{x:x}" for x in missing], trozos=len(sources) - 1, compilados_ahora=len(jobs),
                segundos=round(time.time() - start),
                entradas={"work/lift/%s-host/lifted_mem.c" % a.map: translate.sha(lifted / "lifted_mem.c"),
                          **{p: translate.sha(ROOT / p) for p in sorted(set(HOST_SOURCES) | set(FREE_SOURCES) | set(FRONT_SOURCES))}},
                salida={p.name: translate.sha(p) for p in (exe, free_exe) if p.exists()})
    if short_info:
        info["acortado"] = dict(short_info, entradas_de=str(a.short), entradas_sha256=translate.sha(pathlib.Path(a.short)))
    (out / "build.json").write_text(json.dumps(info, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: info[k] for k in ("funciones", "traducidas", "interpretadas", "entradas_al_interprete_por_nombre",
                                           "pedidas_que_no_estan_en_el_mapa", "en_el_despachador", "sin_definir", "trozos",
                                           "compilados_ahora", "segundos")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
