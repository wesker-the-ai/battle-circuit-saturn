#!/usr/bin/env python3
"""Ejecuta un disco de pruebas de Saturn en Ymir con tiempos de consola y lo compara con el PC (fase 4).

uso: saturn_run.py --build work/saturn/NOMBRE [--frames N] [--shots LISTA] [--plain] [--pc-build f2-5] [--tag ETIQUETA]
                     [--profile DESDE:HASTA] [--segment 1000] [--strict] [--fifty] [--second [--device 1:3d,...]] [--vdp1]
                     [--bad-cd ARCHIVO+SECTOR:VECES[:CLASE],...] [--ram IMAGEN|ceros] [--ram-start IMAGEN]
                     [--bram IMAGEN] [--stop N] [--tap 1:3F] [--console-language N] [--by-irq]      (con la portada)

--shots 90000,91000 guarda la pantalla en esas imágenes del emulador (y_N.ppm en la carpeta de la pasada), además de
la del final, que es la que se compara.

Pasos:
  1. lanza deps/ymir-consola/yrun.exe con el disco de tools/build_saturn.py durante --frames imágenes; con los
     ajustes de tiempos de consola del LEEME de esa carpeta, salvo --plain (emulador sin frenar)
  2. al acabar, el lanzador vuelca la RAM alta y la baja; de ahí salen, por los símbolos del programa, el bloque de
     diagnóstico (bc_diag), la cabecera del registro (m_head) y las tablas por interrupción (sumas de la RAM del
     juego, ventanas del planificador y hora)
  3. la misma prueba en el PC: tools/free_run.py con las mismas entradas y la misma parada (se ejecuta si no está)
  4. compara interrupción a interrupción: mismas sumas y mismas ventanas; y las cabeceras: sonido, EEPROM, etc. La
     biblioteca, además, tiene que haber tenido sitio para todo lo que ha pedido (saturn/bc_alloc.c)
  5. velocidad: imágenes de consola que ha tardado el juego y ciclos de SH-2 por instrucción del 68000 (las
     instrucciones las cuenta el PC), en total y por tramos de --segment interrupciones
  6. con --profile DESDE:HASTA (imágenes de consola contadas desde que el juego arranca, sin la carga): dónde está
     el procesador principal en ese tramo (muestras del contador de programa, por zona y por función), aciertos y
     fallos de caché y ciclos de bus por zona de memoria. Lo mide el propio emulador (YSTART, YPROF, YMEMPROF); no
     cambia el programa.

Con --strict se usa el emulador estricto (deps/ymir-consola/estricto): apunta los accesos a memoria que en una consola paran
el procesador y en el emulador no (16 bits en dirección impar, 32 en una que no es múltiplo de 4), y con qué anchos se
lee y se escribe cada aparato. Si nuestro código hace alguno, la pasada no vale.

Con --bad-cd se usa el emulador cuyo lector falla (deps/ymir-consola/lector): ese sector de ese archivo del disco no se lee
hasta que se ha intentado VECES veces, y cada fallo deja al lector como diga la CLASE (e, i, r o s: están allí). También vale
un número de sector del disco en lugar de ARCHIVO+SECTOR, para las pistas de música. El juego tiene que recuperarse solo y
salir igual que en el PC. En lector.txt quedan los fallos y las órdenes que ha mandado el programa después de cada uno.

Con --ram la consola se enciende con esa memoria (tools/ram_image.py) en lugar de con ceros, que es lo que ponen los
emuladores y no lo que hay en una consola: se usa el lanzador de deps/ymir-consola/encendido (o --ram de brun.py), que la
escribe antes de que la BIOS ejecute nada. Tiene que salir todo igual que en el PC. Deja además sumas.bin (por imagen, la
suma de lo que se ve y de lo que se oye, y por qué interrupción va el juego) y memoria-final.bin (toda la memoria al
acabar): tools/ram_check.py los compara con los de la misma pasada encendida con ceros, que se pide con --ram ceros.
La BIOS borra las dos RAM al encender, así que de esa memoria al programa le llega la del cartucho y parte de las de vídeo
y sonido. Con --ram-start se pone otra (tools/ram_image.py --start) en el instante en que empieza el programa del disco: lo
que se encuentra si lo arranca un lector de tarjetas, que no pasa por ese borrado. Las dos opciones se pueden dar juntas.

Con --fifty la consola es europea, de 50 imágenes por segundo: el juego hace seis interrupciones cada cinco barridos
(saturn/bc_main.c, pace_blank) y tiene que salir lo mismo que en el PC, y a la misma velocidad que en una de 60.

Con --second se usa Beetle Saturn (Mednafen; deps/beetle-saturn/brun.py), un emulador que no tiene nada que ver con Ymir y
que va a su propio ritmo, sin ajustar. Se compara lo mismo. El SH-2 se para en los accesos fuera de su sitio, como en una
consola. No sirve con --plain, --profile ni --strict. --device enchufa otros aparatos (deps/beetle-saturn/brun.py): el mando
3D con su palanca, un ratón...

--vdp1 mira en cada imagen si VDP1 acabó de pintar la anterior a tiempo (vdp1.bin, y pintado_de_vdp1 en el resultado): si no
llega, faltan en ella los objetos del final de la lista. En Ymir (con el lanzador del multitap) dice además cuántos ciclos
gastó, con la velocidad ajustada a la consola, y si se le cambió alguna orden mientras la pintaba.

Con un disco con la portada (BC_MENU), la consola apunta los cuatro mandos desde que se enciende y el PC repite la
sesión entera con ellos (tools/host/bc_free.c, --menu), reinicios incluidos: se comparan las sumas desde el último
reinicio, en qué ha quedado la portada, las memorias de vídeo y lo guardado en la memoria de la consola. Se lanza con
deps/ymir-consola/yrun-bc.exe, el mismo emulador con multitap, y acaba en cuanto acaba el juego (--frames es el tope).
  --bram: con qué memoria se enciende (una copia: el original no se toca); sin él, vacía. La que queda, memoria.bin
  --stop: la interrupción en la que se para (contando reinicios) en lugar de la que diga el disco
  --tap PUERTO:CONECTORES: multitap en ese puerto con mandos en esos conectores (máscara hexadecimal)
  --console-language: el idioma puesto en la consola (0 inglés, 3 español, 5 japonés)
  --by-irq: las líneas de --pads y los números de --shots van por interrupciones (contando reinicios), no por imágenes
  --shots-by-frame: con --by-irq, los números de --shots van por imágenes del emulador (solo Ymir). Hace falta para ver
            lo que hay en pantalla durante una carga, en la que no pasa ninguna interrupción del juego.
Escribe NOMBRE/run-ETIQUETA/resultado.json. Código 0 si la consola termina y coincide en todo con el PC.
La BIOS es la del usuario (work/local.json); no se copia.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import struct
import subprocess
import sys
import time

import numpy as np

import backup_memory

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
YRUN = ROOT / "deps" / "ymir-consola" / "yrun.exe"
LOAD_FRAMES = 20                                                # más de esto en una interrupción es una carga del disco
YRUN_MENU = ROOT / "deps" / "ymir-consola" / "yrun-bc.exe"      # deps/ymir-consola/multitap/build-bc.cmd
YRUN_BAD = ROOT / "deps" / "ymir-consola" / "yrun-lector.exe"           # deps/ymir-consola/lector/hazlo.py
YRUN_STRICT = ROOT / "deps" / "ymir-consola" / "yrun-estricto.exe"      # deps/ymir-consola/estricto/hazlo.py
YRUN_FILM = ROOT / "deps" / "ymir-consola" / "yrun-video.exe"            # deps/ymir-consola/video/hazlo.py; lo pide tools/movie.py con YFILM
YRUN_POWER = ROOT / "deps" / "ymir-consola" / "yrun-encendido.exe"       # deps/ymir-consola/encendido/hazlo.py
BRUN = ROOT / "deps" / "beetle-saturn" / "brun.py"                      # el segundo emulador
# Ajuste de tiempos de consola (deps/ymir-consola/LEEME.md): el mismo de The Punisher.
CONSOLE = {"YSLOW": "15", "YFILLR": "7,58,80", "YV1PIX": "250", "YCONT": "200",
           "YBUS": "6000000,7FFFFFF,8,1,8,1,8,1;200000,2FFFFF,8,6,8,6,15,11;2000000,4FFFFFF,53,38,53,38,52,38"}
D = dict(magic=0, phase=1, error=2, value=3, text=4, progress=5, blanks=6, began=7, ended=8, stack_free=9, cd_again=10,
         tasks=11, fault_pc=12, fault_kind=13, code_bytes=14, image_bytes=15, stop=16, script_bytes=17, kernel_sp=18,
         task_stack=19, twos=20, fix_spans=21, final_sum=22, script_loads=23, late=24, pads=25, rec_bytes=26, rec_full=27,
         video=28, packs=29, no_pack=30, miss_bg=31, miss_spr=32, cut=33, names=34, listed=35, pal_copies=36, colours=37,
         load_blanks=38, scene=39, queue_full=40, flush_late=41, slave_waits=42, slave_again=43,
         objects_late=44, v1_longs=45, v1_dmas=46, uploads=47, uploads_max=48, cache_full=49, store_kept=50, store_bytes=51,
         snd_orders=52, snd_loads=64, snd_load_blanks=65, cd_commands=66, cd_status=67, cd_again_play=68,
         cd_rests=69, cd_error=70, cd_looks=71, cd_playing=72, cd_orders=73, cd_resumed=74, cd_from_top=75, cd_gave_up=76,
         cd_resume_at=77, scene_waits=78, store_room=79, held_packs=80, menu_total=81, menu_restarts=82, menu_state=83,
         menu_memory=84, menu_blanks=85, menu_sets=86, cart=87, load_again=88, cram_late=89, slave_off=90, fifty=91,
         regs_late=92, links_late=93, links_early=94, v1_short=95, v1_most=96, links_skipped=97,
         packs_read=98, packs_mid=99, pauses=100, pause_signs=101, unlocks=102, signs_loading=103, signs_wait=104, wait_blanks=105)
D_COUNT = 106
D_REPORT = 98                                   # los que guarda el disco del informe en cada copia, si su build.json no lo dice
CART_KINDS = ("el de Sega", "el de la BIOS", "el de SAROO")        # a qué ritmo se lee el cartucho (saturn/bc_cart.h)
SAVE_NAME = "BATTCIRCUIT"                       # el archivo de la memoria de la consola (saturn/bc_main.c)
MENU_PHASES = ("arrancando", "demostracion", "titulo", "menu", "empezando", "jugando", "acabando")
# Los pasos de una carga de escena que apunta la consola con -DBC_LOAD_LOG (saturn/bc_main.c), en su orden. El 0 es
# el de antes de leer el paquete de un tirón (cada parte, con su orden al lector); el 1, el de ahora.
LOAD_STEPS = {
    0: ("cabecera", "almacen", "tablas_de_fondos", "tabla_de_objetos", "fondo_1", "fondo_2", "fondo_3", "objetos_fijos",
        "final_del_paquete", "directorio_de_sonido", "tabla_de_sonido", "muestras", "final_del_sonido", "otro"),
    1: ("cabecera", "tablas_de_fondos", "tabla_de_objetos", "fondo_1", "fondo_2", "fondo_3", "objetos_fijos", "almacen",
        "final_del_paquete", "directorio_de_sonido", "sonido", "otro", "final_del_sonido", "otro_mas"),
}
# Los contadores de runtime/bc_sound.h, en su orden: en la consola desde snd_orders; en el PC, con estos nombres.
SOUND_STATS = ("ordenes", "arrancadas", "no_entran", "desconocidas", "sin_muestra", "cortadas", "musicas", "de_sistema",
               "perdidas", "dejadas_para_la_siguiente", "no_hacen_nada", "suma_de_escrituras")
# Lo que mide el disco del informe (saturn/bc_report.h, REPORT), en su orden: detrás de cuatro copias de los contadores.
REPORT_FIELDS = (("cargas", 3), ("barridos_de_carga", 3), ("carga_mas_larga", 3), ("barridos_al_llegar_a_cada_mil", 40), ("costes", 19),
                 ("avisos_al_segundo_sh2", 3), ("ultimo_barrido", 1), ("barridos_de_todas_las_cargas", 1), ("guion_leido", 1), ("idioma_de_la_consola", 1))
REPORT_COSTS = ("linea_alta", "linea_baja", "linea_cartucho", "leer_alta", "leer_baja", "leer_cartucho", "escribir_alta", "escribir_baja", "escribir_cartucho",
                "linea_alta_con_el_otro_en_la_alta", "linea_alta_con_el_otro_en_el_cartucho", "linea_del_cartucho_con_el_otro_en_la_alta",
                "vdp1_16", "vdp1_32", "vdp1_dma", "vdp2_16", "vdp2_32", "casilla_de_vdp1", "casilla_por_escritura")
WATCH = ("ff5934", "ff5d2e", "ff5863")          # nivel (0 = nivel 1), zona dentro del nivel, créditos
HEAD = ("magic", "irqs", "chain", "state", "fail_value", "fail_code", "windows", "busy_irqs", "sound_packets", "sound_chain",
        "io_unknown", "ee_writes", "ee_erases", "ee_reads", "full_chain", "kernel_begins", "cold")
PHASES = {0: "sin arrancar", 1: "arrancado", 2: "archivos encontrados", 3: "cargado", 4: "en marcha", 5: "terminado", 6: "parado por un fallo"}
CLOCKS = {False: (28636360, 59.94), True: (28437500, 49.92)}   # SH-2 (352 puntos por línea) e imágenes por segundo; True: europea
M_LOG = 32768                                # lo que cabe en el registro si la construcción no dice otra cosa (M_LOG=N)


def vdp1_orders(vram: bytes) -> list:
    """Lo que VDP1 va a pintar: sus órdenes, desde la 0 y siguiendo los saltos, con los 128 bytes de la casilla de cada una en vez
    de su dirección (y sin los enlaces, que solo dicen por dónde se sigue)."""
    seen, at = [], 0
    for _ in range(2048):
        order = struct.unpack(">16H", vram[at * 32:at * 32 + 32])
        if order[0] & 0x8000:
            return seen
        if not order[0] & 0x4000:                        # no es de las que se saltan
            tile = vram[order[4] * 8:order[4] * 8 + 128] if order[0] & 15 == 0 else b""
            seen.append((order[0] & 0x8FFF, *order[2:4], *order[5:14], tile))
        at = order[1] >> 2 if (order[0] >> 12) & 3 == 1 else at + 1
    return []


def video_compare(out: pathlib.Path, ref: pathlib.Path) -> dict:
    """La memoria de vídeo que deja el emulador contra la que deja el PC con la misma fuente (bc_vcheck.c). En la de VDP1, si alguna
    lista de objetos no se ha mandado porque la siguiente iba en su sitio, las casillas de la caché están en otro orden que en el
    PC: entonces lo que se compara es lo que va a pintar."""
    result = {}
    pairs = (("vdp2", out / "vdp2-vram-cram.bin", 0, 0x80000, ref / "final-vram2.bin"),
             ("color", out / "vdp2-vram-cram.bin", 0x80000, 0x1000, ref / "final-cram.bin"),
             ("vdp1", out / "vdp1-vram.bin", 0, 0x80000, ref / "final-vram1.bin"))
    for name, got, at, size, want in pairs:
        if not got.exists() or not want.exists():
            result[name] = "falta el volcado"
            continue
        a = np.frombuffer(got.read_bytes(), np.uint8, size, at)
        b = np.frombuffer(want.read_bytes(), np.uint8, size)
        if name == "vdp2":                   # la última palabra es el color del fondo de la pantalla: lo pone la consola
            a, b = a[:-2], b[:-2]
        bad = np.nonzero(a != b)[0]
        result[name] = dict(bytes_distintos=int(len(bad)), primero=f"{int(bad[0]):05x}" if len(bad) else None,
                            ultimo=f"{int(bad[-1]):05x}" if len(bad) else None)
    if isinstance(result["vdp1"], dict) and result["vdp1"]["bytes_distintos"]:
        a, b = (vdp1_orders((d / n).read_bytes()) for d, n in ((out, "vdp1-vram.bin"), (ref, "final-vram1.bin")))
        result["vdp1"].update(ordenes=len(a), ordenes_en_el_pc=len(b), pinta_lo_mismo=bool(a) and a == b)
    result["igual"] = all(isinstance(v, dict) and (not v["bytes_distintos"] or v.get("pinta_lo_mismo", False)) for v in result.values())
    return result


def ppm_compare(got: pathlib.Path, want: pathlib.Path) -> dict:
    """La captura del emulador contra la imagen que el PC dice que tiene que quedar (final-saturn.ppm)."""
    def load(p):
        head = p.read_bytes().split(b"\n", 3)
        w, h = (int(x) for x in head[1].split())
        return np.frombuffer(head[3], np.uint8, w * h * 3).reshape(h, w, 3)
    a, b = load(got), load(want)
    if a.shape != b.shape:
        return dict(tamano_de_la_captura=list(a.shape[:2]), tamano_esperado=list(b.shape[:2]))
    bad = ((a >> 3) != (b >> 3)).any(axis=2)
    return dict(tamano=list(a.shape[:2]), puntos_distintos=int(bad.sum()), puntos_con_color=int((a >> 3).any(axis=2).sum()))


def second_run(cue: pathlib.Path, out: pathlib.Path, a, env: dict, symbols: dict, shots: str):
    """La misma pasada en Beetle Saturn, con lo que iba en las variables de entorno del otro lanzador. Devuelve su salida
    con las líneas que se leen de la del otro."""
    phase = f"{symbols['_bc_diag'] + 4 * D['phase']:x}"
    cmd = [PY, "-B", str(BRUN), "--cue", str(cue), "--out", str(out), "--frames", str(a.frames), "--shots=" + shots, "--pads", str(out / "pad.txt"),
           "--watch", f"{phase}:1", "--end", f"{phase}:5:30,{phase}:6:300", "--region", "eu" if a.fifty else "na", "--language", str(a.console_language)]
    if a.by_irq:
        cmd += ["--clock", f"{symbols['_bc_diag'] + 4 * D['menu_total']:x}", "--pads-from", f"{phase}:4"]
    elif a.pads:
        cmd += ["--pads-from", f"{phase}:4"]
    for option, name in (("--tap", "YTAP"), ("--poke", "YPOKEW"), ("--sample", "YSAMPLE")):
        if env.get(name):
            cmd += [option, env[name]]
    if a.bram:
        cmd += ["--bram", str(a.bram)]
    if a.wav:
        cmd.append("--wav")
    if a.device:
        cmd += ["--device", a.device]
    if a.sign_shots:
        cmd += ["--shot-on", ",".join(f"{symbols['_bc_diag'] + 4 * D[name]:x}:{delays}" for name, delays in
                                      (("signs_loading", "3/40"), ("signs_wait", "3/40"), ("packs", "1/2/3/4/5/6/7/8/10/14")))]
    if a.vdp1:
        cmd += ["--vdp1", f"{symbols['_bc_diag'] + 4 * D['menu_total']:x}" if a.by_irq else f"{symbols['_m_head'] + 4 * HEAD.index('irqs'):x}"]
    if a.ram:
        cmd += ["--sums", env["YSUMS"], "--sums-word", env["YSUMSW"], "--ram-out", env["YRAMOUT"]] + (["--ram", env["YRAM"]] if "YRAM" in env else [])
        if a.ram_start:
            cmd += ["--ram-start", env["YRAMSTART"]]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    if not (out / "resumen.json").exists():
        return r
    got = json.loads((out / "resumen.json").read_text(encoding="utf-8"))
    lines = [f"PEEK {frame} = {value[0]}" for frame, value in got["cambios"]] + [f"END emu {got['imagenes']}"]
    if got["mandos_desde"]:
        lines.append(f"START emu {got['mandos_desde']}")
    r.stdout += "\n" + "\n".join(lines) + "\n"
    return r


def drawing_ymir(path: pathlib.Path, room: float) -> dict:
    """Lo mismo con el apunte de Ymir (YV1LOG, deps/ymir-consola/multitap/yrun-bc.cpp). room: ciclos que hay por imagen."""
    seen = np.fromfile(path, dtype=[("frame", "<u4"), ("irqs", "<u4"), ("cycles", "<u4"), ("cut", "<u2"), ("mixed", "<u2"),
                                   ("written", "<u4")])
    still = np.flatnonzero(seen["irqs"] == 0)
    seen = seen[int(still[-1]) + 2 if len(still) else 0:]
    tell = lambda rows: [dict(imagen=int(r["frame"]), interrupcion=int(r["irqs"]), ciclos=int(r["cycles"]), escrituras=int(r["written"])) for r in rows[:20]]
    cut, mixed = seen[seen["cut"] > 0], seen[seen["mixed"] > 0]
    share = seen["cycles"] / room
    wrote = seen["written"]
    return dict(imagenes=len(seen), a_medias=len(cut), con_ordenes_cambiadas_mientras_pinta=len(mixed), primeras=tell(cut), primeras_cambiadas=tell(mixed),
                escrituras_mientras_pinta=dict(imagenes=int((wrote > 0).sum()), media=round(float(wrote.mean()), 1), maximo=int(wrote.max())) if len(seen) else None,
                ocupado=dict(media=round(float(share.mean()), 3), p99=round(float(np.percentile(share, 99)), 3), maximo=round(float(share.max()), 3))
                if len(seen) else None)


def drawing(path: pathlib.Path) -> dict:
    """Cuántas imágenes ha dejado VDP1 a medias (vdp1.bin, de brun.py): las que al enseñarlas no estaban acabadas. Cuentan
    desde la primera interrupción del juego, sin la imagen en la que cae."""
    seen = np.fromfile(path, dtype=[("frame", "<u4"), ("irqs", "<u4"), ("edsr", "u1"), ("busy", "u1"), ("last", "<u2")])
    still = np.flatnonzero(seen["irqs"] == 0)                       # el contador, a cero hasta que el programa arranca
    seen = seen[int(still[-1]) + 2 if len(still) else 0:]
    cut = np.flatnonzero((seen["edsr"][1:] & 1) == 0)               # la imagen cut se quedó a medias
    slow = (seen["edsr"] & 2) == 0                                  # al empezar el borrado seguía pintando
    order = np.maximum(seen["last"].astype(np.int64) // 4 - 1, 0) % 722    # LOPR va de ocho en ocho bytes; dos listas de 722
    return dict(imagenes=len(seen), a_medias=len(cut), acabadas_ya_en_el_borrado=int(slow.sum()) - len(cut),
                primeras=[dict(imagen=int(seen["frame"][i]), interrupcion=int(seen["irqs"][i]), orden=int(order[i])) for i in cut[:20]])


def pc_reference(build: str, test: dict, tag: str | None = None, force: bool = False,
                 sound: pathlib.Path | None = None, extra: list | None = None) -> pathlib.Path:
    """El registro del PC para la misma prueba; se ejecuta si falta o si no se hizo con este programa, esta imagen y
    este SOUND.BIN (se guarda su huella al lado: las fechas de los archivos no valen si el reloj del equipo se mueve).
    force: siempre (el guion es el que acaba de apuntar la consola). sound: el SOUND.BIN del disco, para que el PC
    pase las órdenes por la misma regla de sonido y dé sus contadores. extra: más opciones de bc_free (la portada)."""
    stop = test["interrupciones"]
    tag = tag or (test["grabacion"] or (pathlib.Path(test["guion"]).stem if test["guion"] else "sin-entradas")) + f"-{stop}"
    if sound:
        tag += "-sonido"
    out = ROOT / "work" / "free" / build / tag
    exe = ROOT / "work" / "host" / build / "bc_free.exe"
    image = ROOT / "work" / "saturn" / "image" / "image.json"
    log = out / "registro.bin"
    if force and log.exists():
        log.unlink()
    mark = hashlib.sha256()
    for part in (exe, image, sound):
        if part:
            mark.update(hashlib.sha256(part.read_bytes()).digest())
    mark.update(json.dumps([stop, test.get("grabacion"), test.get("guion"), test.get("eeprom")]).encode())
    made_with = out / "hecho-con.txt"
    if not log.exists() or not made_with.exists() or made_with.read_text(encoding="ascii") != mark.hexdigest():
        out.mkdir(parents=True, exist_ok=True)
        if log.exists():
            log.unlink()
        cmd = [PY, "-B", "tools/free_run.py", "--build", build, "--stop", str(stop), "--show", "0", "--tag", tag,
               "--watch", ",".join(WATCH), str(out / "watch.bin")]
        if test["grabacion"]:
            cmd += ["--from-capture", test["grabacion"]]
        elif test["guion"]:
            cmd += ["--script", test["guion"]]
            if test["eeprom"]:
                cmd += ["--eeprom", test["eeprom"]]
        if sound:
            cmd += ["--saturn-sound", str(sound), "--saturn-sound-log", str(out / "escrituras.txt")]
            if sound.with_name("SOUNDJ.BIN").exists():
                cmd += ["--saturn-sound-japan", str(sound.with_name("SOUNDJ.BIN"))]
        subprocess.run([*cmd, *(extra or [])], cwd=ROOT, capture_output=True, text=True)
        if log.exists():
            made_with.write_text(mark.hexdigest(), encoding="ascii")
    if not log.exists():
        sys.exit(f"no hay registro del PC para la prueba ({out})")
    return out


def region_of(address: int) -> str:
    a = address & 0x07FFFFFF
    return ("BIOS" if a < 0x00100000 else "RAM baja" if 0x00200000 <= a < 0x00300000 else "cartucho" if 0x02000000 <= a < 0x05000000
            else "RAM alta" if 0x06000000 <= a < 0x06100000 else "otros")


def profile(out: pathlib.Path, symbols: dict, stderr: str, first: int, last: int) -> dict:
    """Resume el perfil del emulador: muestras del contador de programa del procesador principal y ciclos de bus."""
    import bisect
    import re
    listing = out.parent / "functions.json"
    if listing.exists():
        table = sorted((a & 0x07FFFFFF, name, size) for a, size, name in json.loads(listing.read_text()))
    else:
        table = sorted((v & 0x07FFFFFF, k, 0) for k, v in symbols.items() if not k.startswith("___") and k[1:2] != "L")
    starts = [x[0] for x in table]
    by_region, by_function, total = {}, {}, 0
    path = out / f"prof_{first}_{last}.txt"
    if path.exists():
        for line in path.read_text().splitlines():
            f = line.split()
            if len(f) != 3 or f[0] != "M":
                continue
            pc, n = int(f[1], 16) & 0x07FFFFFF, int(f[2])
            total += n
            region = region_of(pc)
            by_region[region] = by_region.get(region, 0) + n
            at = bisect.bisect_right(starts, pc) - 1
            name = table[at][1] if at >= 0 and region in ("cartucho", "RAM alta") else region
            if at >= 0 and table[at][2] and pc >= table[at][0] + table[at][2]:
                name = "(tras " + name + ")"
            by_function[name] = by_function.get(name, 0) + n
    pct = lambda n: round(100.0 * n / total, 2) if total else 0.0
    translated = sum(n for name, n in by_function.items() if name.startswith("_f_") and name[3:4].isdigit() or
                     name.startswith("_f_") and all(c in "0123456789abcdef" for c in name[3:]))
    memory, cache = [], {}
    for line in stderr.splitlines():
        m = re.match(r"MEM master region ([0-9a-f]+): cycles (\d+) accesses (\d+)", line)
        if m:
            memory.append((int(m[1], 16), int(m[2]), int(m[3])))
        m = re.match(r"master: ifetch hit (\d+) miss (\d+) \| data hit (\d+) miss\(fill\) (\d+) uncached-miss (\d+)", line)
        if m:
            cache = dict(zip(("codigo_aciertos", "codigo_fallos", "datos_aciertos", "datos_fallos", "datos_sin_cache"), map(int, m.groups())))
    zones = {}
    for address, cycles, accesses in memory:
        z = zones.setdefault(region_of(address), [0, 0])
        z[0] += cycles
        z[1] += accesses
    frames = last - first
    return dict(imagenes=[first, last], muestras=total, por_zona_pct={k: pct(v) for k, v in sorted(by_region.items(), key=lambda kv: -kv[1])},
                codigo_traducido_pct=pct(translated),
                cache=cache,
                ciclos_de_bus_por_zona={k: dict(ciclos=v[0], accesos=v[1], ciclos_por_acceso=round(v[0] / v[1], 1) if v[1] else None)
                                        for k, v in sorted(zones.items(), key=lambda kv: -kv[1][0])},
                paginas_del_cartucho_mas_caras=[dict(pagina=f"{a:07x}", ciclos=c, accesos=n) for a, c, n in memory
                                                if region_of(a) == "cartucho"][:12],
                funciones=[dict(funcion=k, pct=pct(v)) for k, v in sorted(by_function.items(), key=lambda kv: -kv[1])[:60]])


def strict_report(log: pathlib.Path, build: pathlib.Path) -> dict:
    """Lo que ha apuntado el emulador estricto: los accesos fuera de su sitio, los nuestros con la función en la que están, y
    los anchos con los que se ha usado cada zona de los aparatos."""
    import bisect
    import re
    lines = log.read_text().splitlines() if log.exists() else []
    if lines[:1] != ["STRICT"]:
        return dict(falta="el emulador estricto no ha dejado su apunte")
    table = sorted((a & 0x07FFFFFF, name) for a, size, name in json.loads((build / "functions.json").read_text()))
    starts, ours, bios, use = [x[0] for x in table], [], 0, {}
    for line in lines[1:]:
        m = re.match(r"(READ|WRITE) SH2-([MS]) PC=([0-9A-F]{8}) addr=([0-9A-F]{8}) (\d+)-bit$", line)
        if m:
            pc = int(m[3], 16) & 0x07FFFFFF
            if pc < 0x00100000:
                bios += 1
                continue
            k = bisect.bisect_right(starts, pc) - 1
            ours.append(dict(clase=m[1], procesador=m[2], pc=m[3], direccion=m[4], bits=int(m[5]), funcion=table[k][1] if k >= 0 else None))
            continue
        m = re.match(r"USE programa (READ|WRITE) (\d+) ([0-9A-F]+) (\d+)$", line)
        if m:
            zone = int(m[3], 16)
            if not (0x00200000 <= zone < 0x00300000 or 0x06000000 <= zone):     # la RAM de la consola admite todos
                use.setdefault(f"{zone:07x}", {})[f"{'lee' if m[1] == 'READ' else 'escribe'}_{m[2]}"] = int(m[4])
    return dict(fuera_de_su_sitio=len(ours), de_la_bios=bios, lista=ours[:200], anchos_por_zona=dict(sorted(use.items())))


def main_stack_free(high: bytes, info: dict) -> int:
    """Bytes que siguen con la marca que pone el programa entre el final de lo enlazado y la pila principal."""
    at = int(info["ram_alta"]["final"], 16) - 0x06000000 + 64
    n = 0
    while at + n < len(high) and high[at + n] == 0xa5:
        n += 1
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True, type=pathlib.Path)
    ap.add_argument("--frames", type=int, default=6000)
    ap.add_argument("--shots", default="-1")
    ap.add_argument("--plain", action="store_true", help="sin el ajuste de tiempos de consola")
    ap.add_argument("--pc-build", default="f2-5")
    ap.add_argument("--tag")
    ap.add_argument("--keep-dumps", action="store_true")
    ap.add_argument("--profile")
    ap.add_argument("--segment", type=int, default=1000)
    ap.add_argument("--pads", type=pathlib.Path)
    ap.add_argument("--wav", action="store_true",
                    help="guarda lo que sale del SCSP del emulador (sonido.wav) y la hora de cada interrupción "
                         "(tiempos.bin, que también sale con --by-irq), para tools/sound_listen.py")
    ap.add_argument("--clock", action="store_true", help="la hora de cada interrupción de la partida (barridos.bin), también sin --wav")
    ap.add_argument("--no-music", action="store_true",
                    help="con el disco sin las pistas de audio (NOMBRE-datos.cue): los efectos solos")
    ap.add_argument("--cue", type=pathlib.Path, help="el mismo disco en su forma final: el .cue de tools/release_disc.py")
    ap.add_argument("--bram", type=pathlib.Path, help="con la portada: la memoria de la consola con la que se enciende")
    ap.add_argument("--stop", type=int)
    ap.add_argument("--tap")
    ap.add_argument("--console-language", type=int, default=0)
    ap.add_argument("--by-irq", action="store_true")
    ap.add_argument("--shots-by-frame", action="store_true", help="con --by-irq, las capturas van por imágenes del emulador")
    ap.add_argument("--fifty", action="store_true", help="en una consola europea, de 50 imágenes por segundo")
    ap.add_argument("--strict", action="store_true", help="con el emulador que apunta los accesos que en una consola fallan")
    ap.add_argument("--bad-cd", default="", help="con el emulador cuyo lector falla: ARCHIVO+SECTOR:VECES[:CLASE],...")
    ap.add_argument("--second", action="store_true", help="con Beetle Saturn en vez de Ymir")
    ap.add_argument("--sign-shots", action="store_true",
                    help="con --second: capturas con cada letrero de carga que sale (s_IMAGEN_0_N.ppm, NOW LOADING; s_IMAGEN_1_N.ppm, PLEASE WAIT; "
                         "a las 3 y a las 40 imágenes) y de las imágenes de después de cada carga (s_IMAGEN_2_N.ppm)")
    ap.add_argument("--ram", help="la memoria con la que se enciende: una imagen de tools/ram_image.py, o «ceros»")
    ap.add_argument("--ram-start", help="la memoria que se pone al empezar el programa del disco: una imagen de tools/ram_image.py --start")
    ap.add_argument("--device", default="", help="con --second, otros aparatos en los mandos: 1:3d,2:raton")
    ap.add_argument("--vdp1", action="store_true", help="si VDP1 acaba de pintar cada imagen a tiempo")
    ap.add_argument("--video-ref", type=pathlib.Path,
                    help="carpeta con lo que deja el PC al acabar en la misma interrupción (free_run.py --vcheck-packs "
                         "--vcheck-ppm CARPETA): final-vram2.bin, final-vram1.bin, final-cram.bin y final-saturn.ppm")
    a = ap.parse_args(argv)
    if a.ram_start and not a.ram:
        a.ram = "ceros"
    if a.second and (a.strict or a.profile or a.plain):
        sys.exit("--second no va con --strict, --profile ni --plain")
    if a.bad_cd and (a.second or a.strict):
        sys.exit("--bad-cd no va con --second ni --strict")
    if a.ram and (a.strict or a.bad_cd or a.profile):
        sys.exit("--ram no va con --strict, --bad-cd ni --profile")
    build = a.build.resolve()
    info = json.loads((build / "build.json").read_text(encoding="utf-8"))
    symbols = json.loads((build / "symbols.json").read_text())
    macros = info["opciones"]["macros"]
    video, menu = "BC_VIDEO" in macros, "BC_MENU" in macros
    hertz = CLOCKS[a.fifty][1]
    cycles_per_frame = CLOCKS[a.fifty][0] / hertz
    log_room = next((int(m.split("=", 1)[1].rstrip("uU")) for m in macros if m.startswith("M_LOG=")), M_LOG)
    local = json.loads((ROOT / "work" / "local.json").read_text(encoding="utf-8"))
    bios = pathlib.Path(local["bios"])
    if not bios.exists() or not YRUN.exists():
        sys.exit("falta la BIOS (work/local.json) o deps/ymir-consola/yrun.exe")
    music = bool(info.get("musica")) and not a.no_music
    cue = a.cue.resolve() if a.cue else build / (f"{build.name}.cue" if music or not info.get("musica") else f"{build.name}-datos.cue")
    tag = a.tag or (("llano" if a.plain else "consola") + ("-sin-musica" if info.get("musica") and a.no_music else ""))
    out = build / f"run-{tag}"
    out.mkdir(exist_ok=True)
    for old in out.glob("*"):
        if old.is_file():
            old.unlink()
    (out / "pad.txt").write_text(a.pads.read_text(encoding="ascii") if a.pads else "")
    env = dict(os.environ, YDUMP=str(out / "high.bin"), YDUMPLW=str(out / "low.bin"),
               YPEEK=f"{symbols['_bc_diag'] + 4 * D['phase']:x}")
    if not a.plain:
        env.update(CONSOLE)
    if a.fifty:
        env.update(YPAL="1")
    shots, memory, saved_before = a.shots, out / "memoria.bin", None
    if menu:
        if a.bram:
            memory.write_bytes(a.bram.read_bytes())
            saved_before = backup_memory.files(memory.read_bytes()).get(SAVE_NAME)
        env.update(YBRAM=str(memory),                                   # si no existe, el emulador la crea vacía
                   YLANG=str(a.console_language),
                   YENDW=f"{symbols['_bc_diag'] + 4 * D['phase']:x}:5:30,{symbols['_bc_diag'] + 4 * D['phase']:x}:6:300")
        if a.stop:
            env.update(YPOKEW=f"{symbols['_bc_diag'] + 4 * D['phase']:x}:4:{symbols['_menu_stop']:x}:{a.stop:08x}")
        if a.tap:
            env.update(YTAP=a.tap)
        if a.by_irq and not a.shots_by_frame:
            env.update(YSHOTG="1")
    if video:
        env.update(YDUMPV1=str(out / "vdp1-vram.bin"), YDUMPVR=str(out / "vdp2-vram-cram.bin"), YDUMPV2=str(out / "vdp2-regs.bin"))
        last = str(a.frames - 2)                                        # la imagen que queda al final
        if not (menu and a.by_irq):                                     # la última la guarda solo, al acabar
            shots = last if shots == "-1" else f"{shots},{last}"
    if a.wav:
        env.update(YWAV=str(out / "sonido.wav"))
    if a.wav or a.clock:
        # al acabar cada imagen del emulador: la cuenta de interrupciones (la consola solo apunta la hora de las primeras
        # M_LOG, y tools/sound_listen.py necesita la de todas) y los contadores del lector de CD (cuándo se para la
        # música para leer datos y cuándo se sigue)
        env.update(YSAMPLE=f"1;{symbols['_m_head'] + 4 * HEAD.index('irqs'):x}:4;"
                           f"{symbols['_bc_diag'] + 4 * D['cd_rests']:x}:{4 * (D['cd_resume_at'] - D['cd_rests'] + 1):x}")
    if a.pads and not a.by_irq:
        env.update(YSTART=f"{symbols['_bc_diag'] + 4 * D['phase']:x}:4")     # el mando cuenta imágenes de juego
    if a.profile:
        first, last = (int(x) for x in a.profile.split(":"))
        env.update(YPROF=f"{first}:{last}", YMEMPROF="1", YSTART=f"{symbols['_bc_diag'] + 4 * D['phase']:x}:4")
    if a.strict:
        if not YRUN_STRICT.exists():
            sys.exit(f"falta {YRUN_STRICT} (deps/ymir-consola/estricto/hazlo.py)")
        env.update(YSTRICT=str(out / "estricto.txt"), YSTRICTMAIN=f"{symbols['_main']:x}")
    if a.bad_cd:
        if not YRUN_BAD.exists():
            sys.exit(f"falta {YRUN_BAD} (deps/ymir-consola/lector/hazlo.py)")
        bad = []
        for one in a.bad_cd.split(","):
            where, _, rest = one.partition(":")
            name, _, sector = where.rpartition("+")
            if name and name not in info["disco"]["archivos"]:
                sys.exit(f"--bad-cd: el disco no lleva {name}")
            bad.append(f"{150 + int(sector) + (info['disco']['archivos'][name]['sector'] if name else 0)}:{rest or 1}")
        env.update(YCDBAD=",".join(bad), YCDLOG=str(out / "lector.txt"))
    if a.ram:
        if not YRUN_POWER.exists():
            sys.exit(f"falta {YRUN_POWER} (deps/ymir-consola/encendido/hazlo.py)")
        env.update(YSUMS=str(out / "sumas.bin"), YSUMSW=f"{symbols['_m_head'] + 4 * HEAD.index('irqs'):x}", YRAMOUT=str(out / "memoria-final.bin"))
        env.update(YCARTKEEP="1", YSNDKEEP="1")     # el cambio de reloj no borra el cartucho ni la RAM de sonido: en una consola tampoco
        if a.ram != "ceros":
            env.update(YRAM=str(pathlib.Path(a.ram).resolve()))
        if a.ram_start:
            import ram_image                        # que no pise lo cargado: la imagen se hace para cada disco
            loaded = 0x06004000 + (info["disco"]["archivos"]["A.BIN"]["bytes"] + 15 & ~15)
            if any(at < loaded and at + len(data) > 0x06000000 for at, data in ram_image.read(pathlib.Path(a.ram_start)).items()):
                sys.exit(f"--ram-start: esa imagen pisa el programa cargado de este disco (acaba en {loaded:08X}); hazla con tools/ram_image.py --start {a.build}")
            env.update(YRAMSTART=str(pathlib.Path(a.ram_start).resolve()), YRAMSTARTPC=f"{symbols['_start']:x}")
    if a.vdp1 and not a.second:
        env.update(YV1LOG=f"{symbols['_bc_diag'] + 4 * D['menu_total'] if a.by_irq else symbols['_m_head'] + 4 * HEAD.index('irqs'):x}:{out / 'vdp1.bin'}")
    start = time.time()
    if a.second:
        r = second_run(cue, out, a, env, symbols, "-1" if menu and a.by_irq and shots == "-1" else shots)
    else:
        r = subprocess.run([str(YRUN_POWER if a.ram else YRUN_FILM if "YFILM" in env else YRUN_STRICT if a.strict else YRUN_BAD if a.bad_cd else YRUN_MENU if menu or a.fifty or a.vdp1 else YRUN), str(bios), str(cue), str(a.frames), shots,
                            str(out / "pad.txt"), str(out), *([f"{symbols['_bc_diag'] + 4 * D['menu_total']:x}"] if a.by_irq else [])], env=env,
                           capture_output=True, text=True, errors="replace")
    seconds = time.time() - start
    (out / "yrun.txt").write_text(r.stdout[-20000:] + "\n--- stderr ---\n" + r.stderr[-20000:], encoding="utf-8", errors="replace")
    if not (out / "high.bin").exists() or not (out / "low.bin").exists():
        print(r.stdout[-1500:], r.stderr[-1500:])
        sys.exit("el emulador no ha dejado los volcados")
    high, low = (out / "high.bin").read_bytes(), (out / "low.bin").read_bytes()

    def words(address, count, kind=">u4"):
        blob, base = (high, 0x06000000) if address >= 0x06000000 else (low, 0x00200000)
        return np.frombuffer(blob, kind, count, address - base)

    # Los discos de antes llevan menos campos: detrás de bc_diag viene otra cosa.
    after = min(v for v in symbols.values() if v > symbols["_bc_diag"])
    have = min(D_COUNT, (after - symbols["_bc_diag"]) // 4)
    diag = words(symbols["_bc_diag"], have).tolist() + [0] * (D_COUNT - have)
    head = dict(zip(HEAD, words(symbols["_m_head"], len(HEAD)).tolist()))
    text = ""
    if diag[D["text"]] and 0x06000000 <= diag[D["text"]] < 0x06100000:
        at = diag[D["text"]] - 0x06000000
        text = high[at:high.index(b"\0", at)].decode("latin-1", "replace")
    phases = [line.split() for line in r.stdout.splitlines() if line.startswith("PEEK")]
    n = min(head["irqs"], log_room)
    sat_hash = words(symbols["_m_log_hash"], n)
    sat_windows = words(symbols["_m_log_windows"], n, ">u2")
    sat_time = words(symbols["_m_log_time"], n) if "_m_log_time" in symbols else None
    if sat_time is not None:
        np.asarray(sat_time, dtype="<u4").tofile(out / "tiempos.bin")     # barrido (16 bits altos) y contador, por interrupción
    if (a.wav or a.clock) and (out / "samples.bin").exists():
        # samples.bin: por imagen, su número (desde que arranca el juego si hay mandos), la cuenta de interrupciones y
        # los contadores del lector, de cd_rests a cd_resume_at
        cd_words = D["cd_resume_at"] - D["cd_rests"] + 1
        seen = np.fromfile(out / "samples.bin", dtype=np.dtype([("frame", "<i4"), ("irqs", ">u4"), ("cd", ">u4", (cd_words,))]))
        since = next((int(line.split()[2]) for line in r.stdout.splitlines() if line.startswith("START emu")), 0)
        zero = np.flatnonzero(seen["irqs"] == 0)        # antes de que el programa ponga la cuenta a cero ahí hay cualquier cosa
        seen = seen[int(zero[-1]) if len(zero) else 0:]
        at = np.searchsorted(seen["irqs"], np.arange(1, head["irqs"] + 1), side="left")
        # barridos.bin: por interrupción, la imagen del emulador en la que se dio (-1: no se ha visto)
        np.where(at < len(seen), seen["frame"][np.minimum(at, len(seen) - 1)] + since, -1).astype("<i4").tofile(out / "barridos.bin")

        def moments(name: str) -> list:
            """Las imágenes en las que sube un contador del lector, con las interrupciones dadas hasta entonces."""
            column = seen["cd"][:, D[name] - D["cd_rests"]].astype(np.int64)
            return [dict(imagen=int(seen["frame"][i]) + since, interrupciones=int(seen["irqs"][i]),
                         sector=int(seen["cd"][i, D["cd_resume_at"] - D["cd_rests"]]))
                    for i in (np.flatnonzero(np.diff(column) > 0) + 1).tolist()]

        # lector.json: cuándo se ha parado el lector para leer datos y cuándo ha seguido la música (sector: desde cuál)
        (out / "lector.json").write_text(json.dumps(dict(
            paradas_para_leer=[dict(imagen=m["imagen"], interrupciones=m["interrupciones"]) for m in moments("cd_rests")],
            seguidas_donde_iba=moments("cd_resumed"),
            vueltas_a_empezar=[dict(imagen=m["imagen"], interrupciones=m["interrupciones"]) for m in moments("cd_from_top")],
            dejadas_por_no_sonar=[dict(imagen=m["imagen"], interrupciones=m["interrupciones"]) for m in moments("cd_gave_up")]),
            ensure_ascii=False), encoding="utf-8")
        (out / "samples.bin").unlink()
    result = dict(disco=build.name, ajuste="ninguno" if a.plain else CONSOLE, imagenes_emuladas=a.frames, segundos_del_emulador=round(seconds),
                  fase=PHASES.get(diag[D["phase"]], str(diag[D["phase"]])), error_de_carga=f"{diag[D['error']]:x}", fallo=text,
                  valor_del_fallo=f"{diag[D['value']]:x}", excepcion_sh2=dict(pc=f"{diag[D['fault_pc']]:08x}", clase=diag[D["fault_kind"]]),
                  cambios_de_fase=[dict(imagen=int(p[1]), fase=int(p[3], 16)) for p in phases if len(p) >= 4],
                  interrupciones=head["irqs"], pedidas=a.stop or diag[D["stop"]], relecturas_del_cd=diag[D["cd_again"]],
                  sectores_cargados_en_el_cartucho=diag[D["progress"]], barridos=diag[D["blanks"]],
                  tareas_creadas=diag[D["tasks"]], pila_de_tarea=diag[D["task_stack"]],
                  pila_de_tarea_minimo_libre=diag[D["stack_free"]],
                  pila_principal_al_entrar_al_planificador=f"{diag[D['kernel_sp']]:08x}",
                  pila_principal_sin_tocar_desde_el_final_de_lo_enlazado=main_stack_free(high, info),
                  tramos_del_interprete=diag[D["fix_spans"]], cabecera={k: f"{v:08x}" for k, v in head.items()},
                  suma_final=f"{diag[D['final_sum']]:08x}", tramos_del_guion_leidos=diag[D["script_loads"]],
                  con_ritmo="BC_PACED" in info.get("opciones", {}).get("macros", []),
                  interrupciones_con_el_trabajo_acabado_tarde=diag[D["late"]])
    # Lo que solo tiene que pasar en una consola: en el emulador, todo a cero (salvo que el disco lo provoque).
    cart = diag[D["cart"]]
    result["consola"] = dict(ritmo_del_cartucho=CART_KINDS[cart & 0xff] if cart & 0xff < len(CART_KINDS) else cart & 0xff,
                             pruebas_del_cartucho_falladas=cart >> 8 & 0xff, identificador_del_cartucho=f"{cart >> 16 & 0xff:02x}",
                             cargas_repetidas=diag[D["load_again"]], colores_fuera_del_borrado=diag[D["cram_late"]],
                             segundo_sh2_apagado=diag[D["slave_off"]],
                             imagenes_por_segundo=round(hertz), barridos_con_dos_interrupciones=diag[D["fifty"]])
    trouble = ((diag[D["load_again"]] or diag[D["cd_again"]]) and "BC_RETRY_TEST" not in macros and not a.bad_cd
               or diag[D["slave_off"]] and not any(m.startswith("BC_SLAVE_TEST") for m in macros))
    if a.ram:                                       # con qué memoria se ha encendido, y si ha quedado puesta
        import ram_image

        def held(lines: list, path: str) -> tuple:
            """Por zona, lo puesto y lo que tenía que quedar; y si ha quedado todo. Los colores, recién encendida la consola
            y mientras no se le diga otra cosa, son 2 KB que se ven dos veces: de una imagen que lleva las dos mitades distintas
            (una memoria sucia) queda la de arriba en las dos, y eso es lo que tiene que leerse."""
            image, rows = ram_image.read(pathlib.Path(path)), []
            for _, at, size, same in lines:
                data = np.frombuffer(image.get(int(at, 16), b""), np.uint8)
                twice = int(2048 + (data[:2048] == data[2048:]).sum()) if int(at, 16) == 0x05F00000 and len(data) == 4096 else int(size)
                rows.append(dict(direccion=at, bytes=int(size), puestos=int(same), esperados=twice if int(same) == twice else int(size)))
            return rows, len(rows) == len(image) and all(z["puestos"] == z["esperados"] for z in rows)

        placed = [line.split() for line in r.stdout.splitlines() if line.startswith("RAM ") and len(line.split()) == 4]
        zones, whole = held(placed, a.ram) if a.ram != "ceros" else ([], True)
        result["encendido"] = dict(memoria=a.ram, sha256=None if a.ram == "ceros" else hashlib.sha256(pathlib.Path(a.ram).read_bytes()).hexdigest(), zonas=zones)
        trouble = trouble or not whole
        if a.ram_start:                             # y la que se ha puesto al empezar el programa del disco
            placed = [line.split() for line in r.stdout.splitlines() if line.startswith("RAMS ") and len(line.split()) == 4]
            when = next((int(line.split()[1]) for line in r.stdout.splitlines() if line.startswith("RAMSTART ")), None)
            zones, whole = held(placed, a.ram_start)
            result["encendido"]["al_arrancar"] = dict(memoria=a.ram_start, sha256=hashlib.sha256(pathlib.Path(a.ram_start).read_bytes()).hexdigest(),
                                                      imagen=when, zonas=zones)
            trouble = trouble or when is None or not whole
    if a.strict:
        result["accesos"] = strict_report(out / "estricto.txt", build)
        trouble = trouble or result["accesos"].get("fuera_de_su_sitio") != 0
    if a.bad_cd:
        lines = (out / "lector.txt").read_text(errors="replace").splitlines() if (out / "lector.txt").exists() else []
        result["lector_que_falla"] = dict(pedido=a.bad_cd, fallos=sum(x.startswith("FALLA") for x in lines),
                                          ultima_orden_rechazada=f"{diag[D['cd_error']]:08x}", orden_de_tocar_repetida=diag[D["cd_again_play"]])
        trouble = trouble or not lines
    if a.vdp1:
        result["pintado_de_vdp1"] = drawing(out / "vdp1.bin") if a.second else drawing_ymir(out / "vdp1.bin", cycles_per_frame)
    refused = 0
    if "_bc_alloc_used" in symbols:                 # la reserva de memoria de la biblioteca (saturn/bc_alloc.c)
        refused = words(symbols["_bc_alloc_failed"], 1).tolist()[0]
        result["reserva_de_la_biblioteca"] = dict(usada=words(symbols["_bc_alloc_used"], 1).tolist()[0], peticiones_sin_sitio=refused)
    if "_bc_load_log" in symbols:                   # -DBC_LOAD_LOG: los pasos de cada carga de escena
        count, steps = words(symbols["_bc_load_log"], 2).tolist()
        layout, steps = steps >> 8, steps & 0xff
        table = words(symbols["_bc_load_log"] + 8, count * (2 + steps)).reshape(count, 2 + steps).tolist()
        loads = []
        for row in table:
            marks, before = {}, (0, 0, 0)
            for name, value in zip(LOAD_STEPS[layout], row[2:]):
                if not value:
                    continue
                now = (value >> 20, (value >> 14) & 63, value & 0x3fff)
                marks[name] = dict(barridos=now[0] - before[0], ordenes_al_lector=now[1] - before[1], sectores=now[2] - before[2])
                before = now
            loads.append(dict(escena=f"{row[0]:04x}", empieza_en_el_barrido=row[1], barridos=before[0], ordenes_al_lector=before[1],
                              sectores=before[2], pasos=marks))
        result["cargas_de_escena"] = loads
    if "_REPORT" in symbols:                        # el disco del informe: lo que ha medido y lo que cuenta de cada parte
        at, report = symbols["_REPORT"], {}
        size = info.get("contadores", D_REPORT)
        copies = words(at, 4 * size).reshape(4, size).tolist()
        at += 16 * size
        for name, count in REPORT_FIELDS:
            report[name] = words(at, count).tolist()
            at += 4 * count
        report["costes"] = {k: v / 10 for k, v in zip(REPORT_COSTS, report["costes"])}
        report["partes"] = [{k: b[D[k]] - a[D[k]] for k in ("blanks", "late", "v1_short", "miss_spr", "listed", "links_late", "links_skipped", "cram_late",
                                                           "regs_late", "cd_again", "cd_again_play", "uploads", "load_again")} for a, b in (copies[:2], copies[2:])]
        result["informe"] = report
    done = diag[D["phase"]] == 5
    # Lo mismo en el PC. Con mandos, las entradas son las que la consola ha apuntado.
    test, pads = dict(info["prueba"]), "BC_PADS" in info.get("opciones", {}).get("macros", [])
    if pads:
        rec_bytes = diag[D["rec_bytes"]]
        script = out / "guion-consola.bin"
        script.write_bytes((bytes(words(symbols["_REC"], rec_bytes, "u1")) if rec_bytes else b"") + b"\xff" * 12)
        test.update(grabacion=None, guion=None if menu else str(script), interrupciones=diag[D["menu_total"]] if menu else head["irqs"])
        result.update(mandos_vistos=diag[D["pads"]], cambios_de_entrada_apuntados=rec_bytes // 12,
                      apunte_de_entradas_lleno=bool(diag[D["rec_full"]]))
    sound = None
    if info.get("sonido"):                          # el del disco, no el de work/saturn/sonido, que puede haber cambiado
        sound = build / "cd" / "SOUND.BIN"
        if hashlib.sha256(sound.read_bytes()).hexdigest() != info["sonido"]["sha256"]:
            sys.exit(f"{sound} no es el que apunta build.json")
    extra = []
    if menu:
        theirs_at = out / "pc"
        theirs_at.mkdir(exist_ok=True)
        for old in theirs_at.glob("*"):
            old.unlink()
        store = info["almacen"]
        extra = ["--menu", str(script), "--menu-out", str(theirs_at), "--vcheck", str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin"),
                 "--vcheck-every", "1000000", "--vcheck-packs", str(build / "cd" / "PACKS.BIN"),
                 "--vcheck-store", f"{store['ram_baja_bytes']},{store['cartucho_bytes']}", "--vcheck-ppm", str(theirs_at)]
        extra += ["--ram-out", str(theirs_at / "ram.bin"), "--console-language", str(a.console_language)]
        knob = next((m.split("=", 1)[1].rstrip("uU") for m in macros if m.startswith("BC_UNLOCK_TEST=")), None)
        if knob:                                    # el disco de prueba del desbloqueo: en el PC, a la misma llamada
            extra += ["--unlock-test", knob]
        if any(m.startswith("BC_REPORT=") for m in macros):             # el disco del informe no pausa
            extra += ["--no-pause"]
        if (build / "cd" / "PACKSJ.BIN").exists():
            extra += ["--vcheck-packs-japan", str(build / "cd" / "PACKSJ.BIN")]
        if info.get("regiones"):
            extra += ["--regions", str(build / "cd" / "REGION.BIN")]
        if saved_before:
            (theirs_at / "al-encender.bin").write_bytes(saved_before["datos"])
            extra += ["--memory", str(theirs_at / "al-encender.bin")]
        a.video_ref = a.video_ref or theirs_at
    ref_dir = pc_reference(a.pc_build, test, tag=f"consola-{build.name}-{tag}" if pads else None, force=pads, sound=sound, extra=extra)
    ref = (ref_dir / "registro.bin").read_bytes()
    ref_head = dict(zip(HEAD, struct.unpack(f">{len(HEAD)}I", ref[:4 * len(HEAD)])))
    ref_n = ref_head["irqs"]
    ref_hash = np.frombuffer(ref, ">u4", ref_n, 4 * len(HEAD))
    ref_windows = np.frombuffer(ref, ">u2", ref_n, 4 * len(HEAD) + 4 * ref_n)
    ref_result = json.loads((ref_dir / "result.json").read_text(encoding="utf-8"))
    if (ref_dir / "watch.bin").exists():
        seen = np.frombuffer((ref_dir / "watch.bin").read_bytes(), np.uint8)
        seen = seen[:len(seen) // len(WATCH) * len(WATCH)].reshape(-1, len(WATCH))
        if len(seen):
            level = seen[:, 0]
            changes = [0] + (np.flatnonzero(np.diff(level)) + 1).tolist()
            result["partida"] = dict(nivel_al_final=int(level[-1]) + 1, zona_al_final=int(seen[-1, 1]), creditos_al_final=int(seen[-1, 2]),
                                     niveles=[dict(desde_la_interrupcion=int(i), nivel=int(level[i]) + 1) for i in changes][:40])
    ref_instr = None
    if len(ref) >= 4 * len(HEAD) + 10 * ref_n:
        ref_instr = np.unwrap(np.frombuffer(ref, ">u4", ref_n, 4 * len(HEAD) + 6 * ref_n).astype(np.float64), period=2.0 ** 32).astype(np.int64)
    k = min(n, ref_n)
    hashing = bool(sat_hash[:k].any()) if k else True
    bad_hash = np.flatnonzero(sat_hash[:k] != ref_hash[:k]) if hashing else np.zeros(0, int)
    bad_windows = np.flatnonzero(sat_windows[:k] != ref_windows[:k])
    same_head = {f: head[f] == ref_head[f] for f in HEAD if f not in ("magic", "state", "fail_value", "fail_code")
                 and (hashing or f not in ("chain", "full_chain"))}
    result.update(pc=dict(registro=str(ref_dir.relative_to(ROOT)), interrupciones=ref_n, veredicto=ref_result.get("veredicto"),
                          instrucciones=ref_result.get("instrucciones")),
                  comparadas=k, con_sumas=hashing, sumas_distintas=int(bad_hash.size),
                  primera_suma_distinta=int(bad_hash[0]) if bad_hash.size else None,
                  ventanas_distintas=int(bad_windows.size), primera_ventana_distinta=int(bad_windows[0]) if bad_windows.size else None,
                  cabecera_igual=same_head)
    final_same = None
    if ref_result.get("suma_final") and done:
        final_same = ref_result["suma_final"] == f"{diag[D['final_sum']]:08x}"
        result["suma_final_igual"] = final_same
    equal = (done and head["irqs"] == ref_n and not bad_hash.size and not bad_windows.size and all(same_head.values())
             and final_same is not False and not refused and not trouble)
    # Los rótulos de las cargas (NOW LOADING y PLEASE WAIT): las mismas veces cada uno que en el PC, si el PC los ha contado
    # (con los paquetes del disco: --vcheck-packs) y el disco los cuenta.
    signs = ref_result.get("letreros")
    if have > D["wait_blanks"]:
        mine = dict(now_loading=diag[D["signs_loading"]], please_wait=diag[D["signs_wait"]])
        same_signs = None if not signs else all(signs.get(k) == v for k, v in mine.items())
        equal = equal and same_signs is not False
        result["letreros"] = dict(igual_que_el_pc=same_signs, consola=mine, pc=signs,
                                  barridos_de_las_cargas_de_graficos_con_please_wait=diag[D["wait_blanks"]])
    if menu:
        # En qué ha quedado la portada, y lo guardado: lo mismo que en el PC.
        state = diag[D["menu_state"]]
        mine = dict(interrupciones_en_total=diag[D["menu_total"]], reinicios=diag[D["menu_restarts"]], fase=state & 0xff,
                    menu=(state >> 8) & 1, se_ve=(state >> 16) & 0xff, paquetes_japoneses=diag[D["menu_sets"]] & 1,
                    voces_japonesas=diag[D["menu_sets"]] >> 8)
        if have > D["unlocks"]:                                         # la pausa y el FREE PLAY escondido (fase 6)
            mine.update(pausa=(state >> 24) & 1, aviso=(state >> 26) & 3, pausas=diag[D["pauses"]],
                        pausas_con_rotulo=diag[D["pause_signs"]], desbloqueos=diag[D["unlocks"]])
        theirs = json.loads((theirs_at / "estado.json").read_text(encoding="utf-8")) if (theirs_at / "estado.json").exists() else {}
        same_menu = all(theirs.get(k) == v for k, v in mine.items())
        if have > D["unlocks"]:
            mine["free_play_abierto"] = (state >> 25) & 1
            theirs["free_play_abierto"] = (theirs.get("ajustes") or {}).get("free_play_abierto")
            same_menu = same_menu and mine["free_play_abierto"] == theirs["free_play_abierto"]
            for key, bit in (("stage_select_abierto", 28), ("arcade", 29)):      # los trucos (fase 6)
                mine[key] = (state >> bit) & 1
                theirs[key] = (theirs.get("ajustes") or {}).get(key, theirs.get(key, 0))
                same_menu = same_menu and mine[key] == theirs[key]
        now = backup_memory.files(memory.read_bytes()).get(SAVE_NAME) if memory.exists() else None
        want = (theirs_at / "memoria.bin").read_bytes() if (theirs_at / "memoria.bin").exists() else None
        same_memory = (now["datos"] if now else None) == want
        equal = equal and same_menu and same_memory
        result["portada"] = dict(igual_que_el_pc=same_menu, consola={**mine, "fase": MENU_PHASES[mine["fase"]] if mine["fase"] < 7 else mine["fase"]},
                                 pc={k: theirs.get(k) for k in mine}, ajustes_en_el_pc=theirs.get("ajustes"),
                                 barridos_del_ultimo_reinicio=diag[D["menu_blanks"]],
                                 memoria=dict(ultima_respuesta=f"{diag[D['menu_memory']]:x}", bytes_guardados=len(now["datos"]) if now else 0,
                                              igual_que_el_pc=same_memory))
    # Velocidad.
    if diag[D["ended"]] > diag[D["began"]] and head["irqs"]:
        frames, irqs = diag[D["ended"]] - diag[D["began"]], diag[D["menu_total"]] if menu else head["irqs"]
        speed = dict(imagenes_del_juego=frames, interrupciones_por_segundo=round(irqs / (frames / hertz), 1),
                     carga_imagenes=diag[D["began"]])
        if done and head["irqs"] == ref_n and ref_result.get("instrucciones"):
            speed["ciclos_de_sh2_por_instruccion_del_68000"] = round(frames * cycles_per_frame / ref_result["instrucciones"], 1)
            speed["instrucciones_del_68000_por_segundo"] = round(ref_result["instrucciones"] / (frames / hertz))
        if sat_time is not None and n > 1:
            blanks = np.unwrap((sat_time >> 16).astype(np.float64), period=65536.0).astype(np.int64)
            per = np.diff(blanks)
            # el arranque (hasta la primera interrupción) va aparte: es código que se ejecuta una vez
            if not (menu and diag[D["menu_restarts"]]):
                speed.update(imagenes_hasta_la_primera_interrupcion=int(blanks[0] - diag[D["began"]]))
            speed.update(imagenes_por_interrupcion=dict(media=round(float(per.mean()), 3), maximo=int(per.max()),
                                                        sin_pasar_imagen=int((per == 0).sum()), una=int((per == 1).sum()),
                                                        dos=int((per == 2).sum()), tres_o_mas=int((per >= 3).sum())))
            # Las cargas del disco (una interrupción que dura más de LOAD_FRAMES imágenes) son otra cosa que ir despacio.
            loads = per >= LOAD_FRAMES
            speed.update(cargas_del_disco=dict(veces=int(loads.sum()), imagenes=int(per[loads].sum())))
            if (~loads).any() and per[~loads].sum():
                speed["interrupciones_por_segundo_sin_cargas"] = round(float((~loads).sum() / (per[~loads].sum() / hertz)), 1)
            segments = []
            if ref_instr is not None and not bad_windows.size:
                # Por tramos: la consola da las imágenes y el PC las instrucciones del 68000 de las mismas interrupciones.
                for i in range(0, k - 1, a.segment):
                    j = min(i + a.segment, k - 1)
                    f, ins = int(blanks[j] - blanks[i]), int(ref_instr[j] - ref_instr[i])
                    of_loads = int(per[i:j][loads[i:j]].sum())
                    if ins > 0 and j > i:
                        segments.append(dict(desde=i, hasta=j, imagenes=f, de_ellas_cargando=of_loads, instrucciones=ins,
                                             instrucciones_por_interrupcion=round(ins / (j - i)),
                                             interrupciones_por_segundo=round((j - i) / (f / hertz), 1) if f else None,
                                             sin_cargas=round((j - i) / ((f - of_loads) / hertz), 1) if f > of_loads else None,
                                             ciclos_por_instruccion=round(f * cycles_per_frame / ins, 1)))
            if ref_instr is not None and "_m_log_coarse" in symbols and head["irqs"] > log_room and done and head["irqs"] == ref_n:
                # Ejecución más larga que el registro: la hora cada 256 interrupciones (m_log_coarse).
                count = (head["irqs"] - 1) // 256 + 1
                coarse = words(symbols["_m_log_coarse"], count).astype(np.int64)
                step = max(1, round(a.segment / 256))
                segments = []
                for i in range(0, count - 1, step):
                    j = min(i + step, count - 1)
                    f, ins = int(coarse[j] - coarse[i]), int(ref_instr[256 * j] - ref_instr[256 * i])
                    if ins > 0:
                        segments.append(dict(desde=256 * i, hasta=256 * j, imagenes=f, instrucciones=ins,
                                             instrucciones_por_interrupcion=round(ins / (256 * (j - i))),
                                             interrupciones_por_segundo=round(256 * (j - i) / (f / hertz), 1) if f else None,
                                             ciclos_por_instruccion=round(f * cycles_per_frame / ins, 1)))
            if segments:
                speed["tramos"] = segments
                timed = [x for x in segments if x["interrupciones_por_segundo"]]
                if timed:
                    speed["tramo_mas_lento"] = min(timed, key=lambda x: x["interrupciones_por_segundo"])
                    speed["tramo_mas_cargado"] = max(segments, key=lambda x: x["instrucciones_por_interrupcion"])
        result["velocidad"] = speed
    if a.profile:
        result["perfil"] = profile(out, symbols, r.stderr, first, last)
    if video:
        seen = dict(imagenes_preparadas=diag[D["video"]], cargas_de_graficos=diag[D["packs"]],
                    cargas_a_mitad_de_una_escena=diag[D["packs_mid"]], paquetes_cargados=diag[D["packs_read"]] or diag[D["packs"]],
                    paquetes_que_esperaban_en_memoria=diag[D["held_packs"]],
                    barridos_cargando_paquetes=diag[D["load_blanks"]], cambios_a_escena_sin_paquete=diag[D["no_pack"]],
                    escena=f"{diag[D['scene']]:04x}", faltas_de_fondo=diag[D["miss_bg"]], faltas_de_objeto=diag[D["miss_spr"]],
                    objetos_recortados=diag[D["cut"]], nombres_escritos=diag[D["names"]], objetos_en_lista=diag[D["listed"]],
                    copias_de_paleta=diag[D["pal_copies"]], colores_cambiados=diag[D["colours"]],
                    nombres_escritos_antes_del_borrado=diag[D["queue_full"]],
                    imagenes_que_han_llegado_antes_que_el_borrado=diag[D["flush_late"]],
                    esperas_al_segundo_sh2=diag[D["slave_waits"]], avisos_repetidos_al_segundo_sh2=diag[D["slave_again"]],
                    listas_de_objetos_mandadas_con_los_avisos=diag[D["links_early"]],
                    listas_de_objetos_mandadas_en_el_borrado=diag[D["objects_late"]],
                    listas_de_objetos_que_se_ven_una_imagen_tarde=diag[D["links_late"]],
                    listas_de_objetos_que_no_hace_falta_mandar=diag[D["links_skipped"]],
                    imagenes_con_los_registros_fuera_del_borrado=diag[D["regs_late"]],
                    imagenes_que_vdp1_no_ha_acabado=diag[D["v1_short"]], casillas_de_objeto_por_imagen_como_mucho=diag[D["v1_most"]],
                    palabras_largas_a_vdp1_por_dma=diag[D["v1_longs"]], transferencias_a_vdp1=diag[D["v1_dmas"]],
                    casillas_subidas_del_almacen=diag[D["uploads"]], subidas_de_una_vez_como_mucho=diag[D["uploads_max"]],
                    casillas_sin_sitio_de_cache=diag[D["cache_full"]],
                    casillas_en_el_almacen_del_ultimo_paquete=diag[D["store_kept"]],
                    bytes_del_almacen_del_ultimo_paquete=diag[D["store_bytes"]], almacen_bytes=diag[D["store_room"]],
                    almacen_como_dice_la_construccion=diag[D["store_room"]] == sum(info.get("almacen", {}).values()),
                    interrupciones_con_un_cambio_de_nivel_a_medias=diag[D["scene_waits"]])
        last_shot = sorted(out.glob("y_*.ppm"), key=lambda p: int(p.stem[2:]))
        if last_shot:
            seen["captura"] = last_shot[-1].name
        if a.video_ref:
            seen["memoria_contra_el_pc"] = video_compare(out, a.video_ref)
            if last_shot and (a.video_ref / "final-saturn.ppm").exists():
                seen["captura_contra_el_pc"] = ppm_compare(last_shot[-1], a.video_ref / "final-saturn.ppm")
        result["video"] = seen
    if sound:
        mine = {name: diag[D["snd_orders"] + i] for i, name in enumerate(SOUND_STATS)}
        theirs = ref_result.get("sonido_de_saturn") or {}
        different = [name for name in SOUND_STATS if mine[name] != theirs.get(name)]
        status = diag[D["cd_status"]]
        cd_theirs = (theirs.get("cd_pistas") or 0) + (theirs.get("cd_pausas") or 0)
        if diag[D["cd_orders"]] != cd_theirs:
            different.append("ordenes_de_musica_al_cd")
        result["sonido"] = dict(
            igual_que_el_pc=not different and head["irqs"] == ref_n, contadores_distintos=different, consola=mine,
            pc={name: theirs.get(name) for name in SOUND_STATS},
            cargas_de_escena=diag[D["snd_loads"]], cargas_de_escena_en_el_pc=theirs.get("cargas_de_escena"),
            barridos_cargando_sonido=diag[D["snd_load_blanks"]],
            cd=dict(ordenes_del_juego=diag[D["cd_orders"]], ordenes_del_juego_en_el_pc=cd_theirs,
                    ordenes_mandadas_al_lector=diag[D["cd_commands"]], repeticiones_de_tocar=diag[D["cd_again_play"]],
                    ultimo_estado=status >> 8, ultima_pista=status & 0xFF,
                    musica_parada_para_leer=diag[D["cd_rests"]], seguida_donde_iba=diag[D["cd_resumed"]],
                    ultimo_sector_desde_el_que_sigue=diag[D["cd_resume_at"]], vuelta_a_empezar_tras_una_carga=diag[D["cd_from_top"]],
                    dejada_por_no_sonar=diag[D["cd_gave_up"]], ultima_lectura_rechazada=f"{diag[D['cd_error']]:x}",
                    miradas_con_musica_pedida=diag[D["cd_looks"]], de_ellas_tocando_la_pista=diag[D["cd_playing"]]))
    result["imagenes_del_emulador"] = next((int(line.split()[2]) for line in r.stdout.splitlines() if line.startswith("END emu")), a.frames)
    result["veredicto"] = ("IGUAL QUE EL PC" if equal else "no ha terminado" if not done and diag[D["phase"]] == 4
                           else "PARADO" if diag[D["phase"]] == 6 else "DISTINTO DEL PC" if done else "no ha llegado a arrancar el juego")
    (out / "resultado.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    if not a.keep_dumps:
        (out / "high.bin").unlink()
        (out / "low.bin").unlink()
    show = {k: result[k] for k in ("veredicto", "fase", "interrupciones", "pedidas", "comparadas", "sumas_distintas", "primera_suma_distinta",
                                   "ventanas_distintas", "primera_ventana_distinta", "fallo", "valor_del_fallo", "error_de_carga",
                                   "pila_de_tarea_minimo_libre", "tareas_creadas", "segundos_del_emulador", "consola")}
    show["velocidad"] = {k: v for k, v in (result.get("velocidad") or {}).items() if k != "tramos"} or None
    if a.strict:
        show["accesos"] = {k: v[:6] if k == "lista" else v for k, v in result["accesos"].items()}
    if a.vdp1:
        show["pintado_de_vdp1"] = result["pintado_de_vdp1"]
    if a.profile:
        show["perfil"] = {k: v for k, v in result["perfil"].items() if k != "funciones"}
    show["cabecera_distinta"] = [f for f, same in same_head.items() if not same]
    if video:
        show["video"] = result["video"]
    if sound:
        show["sonido"] = result["sonido"]
    if "letreros" in result:
        show["letreros"] = result["letreros"]
    if menu:
        show["portada"] = result["portada"]
    print(json.dumps(show, ensure_ascii=False))
    return 0 if equal else 1


if __name__ == "__main__":
    sys.exit(main())
