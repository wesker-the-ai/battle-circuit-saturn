#!/usr/bin/env python3
"""El reparto de vídeo de Saturn contra el modelo de la placa, sobre las partidas grabadas (fase 4).

uso: video_check.py [--build f2-5] [--captures f3-2p-s12,...] [--every 1] [--jobs 5] [--show CAPTURA:N,N,...]
     video_check.py --packs work/saturn/gfx/PACKS.BIN (--saturn-build work/saturn/NOMBRE | --store A,B) [--label SUFIJO] [...]

Pasa la ejecución libre del PC (tools/free_run.py) con --vcheck en cada partida: en cada interrupción reparte el
vídeo como lo hará la consola (runtime/bc_video.h: tres planos de casillas puestos al día solo en la ventana que
se ve, objetos como casillas sueltas en orden, un número de prioridad de VDP2 por plano y por clase de objeto, 352
columnas) y compara la imagen que saldría con la del modelo de la placa (tools/host/bc_picture.c, validado contra
MAME). Deja en work/vcheck/CAPTURA: resultado.json, casillas.bin (censo de casillas por escena: de ahí salen los
paquetes de gráficos, tools/gfx_packs.py) y, si hay imágenes distintas, las doce primeras en PPM.

PASA si en ninguna partida hay una imagen distinta con prioridades que VDP2 sí puede dar, ni un control de capas
raro, ni más casillas de objeto de las que caben en la lista.

Con --packs pasa la otra comprobación: el escritor de pantalla de la consola (runtime/bc_screen.h, el mismo
código) sobre una memoria de VDP1 y de VDP2 simuladas, con los paquetes de gráficos de verdad, y un VDP1 y un
VDP2 pequeños que pintan lo que hay en esa memoria. Deja los resultados en work/vcheck-b/CAPTURA. PASA si no hay
ninguna imagen distinta a la que no le falte ninguna casilla del paquete (salvo las de prioridades que VDP2 no
puede dar igual), ni recién cargado un paquete, ni escena sin paquete, ni orden rara de VDP1, ni más de una de cada
mil listas de objetos recortada: a cada una se le deja lo que VDP1 tiene tiempo de pintar (BCS_LIST_TILES), y lo que
no cabe es lo de debajo. Las imágenes distintas porque falta una casilla en el paquete se cuentan: son el límite de memoria.
Las casillas de objeto del almacén que se quedan dependen de lo que mida el almacén de cada consola (lo que le
queda de RAM baja y de cartucho): --saturn-build lo toma de build.json, o --store da los dos tramos en bytes.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
PY = sys.executable
# Las mismas longitudes que las ejecuciones de carga (tools/free_load.py): no añaden lecturas nuevas del ROM.
LENGTHS = {"f3-attract": 11940, "f3-1p-s11": 89940, "f3-2p-s12": 89940, "f3-2p-s14": 89940, "f3-2p-s24": 219940,
           "f3-4p-s23": 219940, "f3-as-s2": 35940, "f3-es-s2": 35940, "f3-jp-s2": 35940, "f3-pt-s2": 35940}
# Las de la fase 4: partidas que se pierden (un jugador sin créditos, con la demostración entera detrás; dos
# jugadores en el nivel 3; cuatro jugadores en el nivel 1) y la demostración, dos vueltas. Sus ejecuciones libres
# no leen nada del ROM por la vista que la imagen única no lleva (tools/free_run.py lo cuenta en cada pasada).
LENGTHS.update({"f4-attract2": 27940, "f4-pierde-1p": 23940, "f4-pierde-2p": 61940, "f4-pierde-4p": 9040})
# Y dos partidas con Alien Green desde el nivel 1 (con Pink Ostrich y con Cyber Blue), que ninguna de las otras lleva.
LENGTHS.update({"f4-azar-go": 89940, "f4-azar-bg": 89940})


def one(build: str, capture: str, every: int, show: str | None, packs: str | None = None,
        scene_census: str | None = None, store: str | None = None, label: str = "") -> dict:
    out = ROOT / "work" / (("vcheck-b" if packs else "vcheck") + label) / capture
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.ppm"):
        old.unlink()
    tag = f"vcheck-{'b-' if packs else ''}{capture}{label}"
    cmd = [PY, "-B", str(ROOT / "tools" / "free_run.py"), "--build", build, "--from-capture", capture,
           "--stop", str(LENGTHS[capture]), "--tag", tag, "--show", "0",
           "--vcheck", str(ROOT / "work" / "dumps" / "batcir" / "gfx.bin"), "--vcheck-every", str(every),
           "--vcheck-ppm", str(out)]
    cmd += ["--vcheck-packs", packs, "--vcheck-store", store] if packs else ["--vcheck-tiles", str(out / "casillas.bin")]
    if show:
        cmd += ["--vcheck-show", show]
    if scene_census:                                # de paso, qué bloques de la imagen del programa lee cada escena
        pathlib.Path(scene_census).mkdir(parents=True, exist_ok=True)
        cmd += ["--scene-census", str(pathlib.Path(scene_census) / f"{capture}.bin")]
    start = time.time()
    r = subprocess.run(cmd, capture_output=True, text=True, errors="replace")
    run = ROOT / "work" / "free" / build / tag
    video = None
    for line in (run / "stderr.txt").read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith('{"imagenes"'):
            video = json.loads(line)
    free = json.loads((run / "result.json").read_text(encoding="utf-8"))
    # Una imagen distinta con prioridades que VDP2 sí puede dar es un fallo del reparto. Las que salen con
    # prioridades que no puede dar igual (un fondo de abajo tapa un objeto que va por encima de un fondo de más
    # arriba) son un límite conocido: se cuentan y se enseñan, no hacen fallar la comprobación.
    if packs:
        ok = bool(video) and free.get("veredicto") == "termina" and not video["distintas_sin_faltar_nada"] \
            and not video["distintas_recien_cargado_el_paquete"] and not video["cambios_a_escena_sin_paquete"] \
            and not video["ordenes_raras_de_vdp1"] and video["listas_recortadas"] * 1000 <= video["imagenes"]
    else:
        ok = bool(video) and free.get("veredicto") == "termina" and not video["distintas_con_prioridades_que_vdp2_si_da"] \
            and not video["control_de_capas_raro"] and not video["imagenes_con_mas_de_1024_casillas_de_objeto"]
    result = dict(captura=capture, veredicto="PASA" if ok else "FALLA", ejecucion_libre=free.get("veredicto"),
                  interrupciones=free.get("interrupciones"), segundos=round(time.time() - start, 1), video=video,
                  codigo=r.returncode)
    (out / "resultado.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", default="f2-5")
    ap.add_argument("--captures")
    ap.add_argument("--every", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=5)
    ap.add_argument("--show", action="append", default=[], help="CAPTURA:N,N,... imágenes de Saturn que guardar")
    ap.add_argument("--packs", help="PACKS.BIN: comprueba el escritor de pantalla con los paquetes de gráficos")
    ap.add_argument("--store", help="con --packs: A,B, los bytes de los dos tramos del almacén de casillas de objeto "
                                    "de la consola que se imita (RAM baja y cartucho)")
    ap.add_argument("--saturn-build", type=pathlib.Path,
                    help="con --packs: carpeta de una construcción de Saturn; el almacén se toma de su build.json")
    ap.add_argument("--label", default="", help="con --packs: sufijo de la carpeta de resultados (work/vcheck-bSUFIJO), "
                                                "para no pisar los de otro tamaño de almacén")
    ap.add_argument("--scene-census", help="carpeta: guarda por partida qué bloques de la imagen lee cada escena "
                                           "(con una construcción híbrida como la de la consola; tools/page_census.py)")
    a = ap.parse_args(argv)
    captures = a.captures.split(",") if a.captures else list(LENGTHS)
    store = a.store
    if a.packs and a.saturn_build:
        room = json.loads((a.saturn_build / "build.json").read_text(encoding="utf-8"))["almacen"]
        store = f"{room['ram_baja_bytes']},{room['cartucho_bytes']}"
    if a.packs and not store:
        sys.exit("--packs pide el tamaño del almacén: --store A,B o --saturn-build CARPETA")
    shows = dict(s.split(":", 1) for s in a.show)
    start = time.time()
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        results = list(pool.map(lambda c: one(a.build, c, a.every, shows.get(c), a.packs, a.scene_census, store, a.label), captures))
    if a.packs:
        keys = ("imagenes", "comparadas", "distintas", "distintas_sin_faltar_nada",
                "distintas_sin_faltar_nada_con_prioridades_que_vdp2_no_da_igual", "distintas_con_casillas_que_faltan",
                "distintas_recien_cargado_el_paquete", "imagenes_con_casillas_que_faltan", "faltas_de_fondo",
                "imagenes_con_fondos_parecidos", "distintas_por_los_fondos_parecidos", "puntos_distintos_en_esas",
                "faltas_de_objeto", "objetos_recortados", "listas_recortadas", "nombres_escritos", "objetos_en_lista", "paquetes_cargados",
                "cambios_a_escena_sin_paquete", "ordenes_raras_de_vdp1", "nombres_escritos_antes_del_borrado",
                "casillas_subidas_del_almacen",
                "casillas_sin_sitio_de_cache", "imagenes_con_subidas", "imagenes_con_mas_de_32_subidas")
        most = ("objetos_en_la_lista_mas_larga", "subidas_en_la_peor_imagen", "sitios_de_cache_ocupados_como_mucho",
                "casillas_en_el_almacen_como_mucho", "bytes_del_almacen_como_mucho")
        total = dict(veredicto="PASA" if all(r["veredicto"] == "PASA" for r in results) else "FALLA",
                     construccion=a.build, una_de_cada=a.every, paquetes=a.packs, almacen=store,
                     **{k: sum(r["video"][k] for r in results if r["video"]) for k in keys},
                     **{k: max((r["video"][k] for r in results if r["video"]), default=0) for k in most},
                     segundos=round(time.time() - start, 1), partidas=results)
        if not a.captures:
            (ROOT / "work" / ("vcheck-b" + a.label) / "resumen.json").write_text(json.dumps(total, indent=1, ensure_ascii=False),
                                                                                 encoding="utf-8")
        for r in results:
            v = r["video"] or {}
            print(f"{r['captura']:12} {r['veredicto']:5} comparadas {v.get('comparadas', 0):7} distintas {v.get('distintas', 0):6} "
                  f"sin faltar nada {v.get('distintas_sin_faltar_nada', 0)} "
                  f"(prioridades no exactas {v.get('distintas_sin_faltar_nada_con_prioridades_que_vdp2_no_da_igual', 0)}) "
                  f"con faltas {v.get('imagenes_con_casillas_que_faltan', 0):6} faltas fondo {v.get('faltas_de_fondo', 0):6} "
                  f"objeto {v.get('faltas_de_objeto', 0):8} paquetes {v.get('paquetes_cargados', 0):3}  {r['segundos']} s")
        print(json.dumps({k: v for k, v in total.items() if k != "partidas"}, ensure_ascii=False))
        return 0 if total["veredicto"] == "PASA" else 1
    total = dict(veredicto="PASA" if all(r["veredicto"] == "PASA" for r in results) else "FALLA",
                 construccion=a.build, una_de_cada=a.every,
                 imagenes=sum(r["video"]["imagenes"] for r in results if r["video"]),
                 comparadas=sum(r["video"]["comparadas"] for r in results if r["video"]),
                 distintas=sum(r["video"]["distintas"] for r in results if r["video"]),
                 distintas_con_prioridades_que_vdp2_si_da=sum(r["video"]["distintas_con_prioridades_que_vdp2_si_da"]
                                                              for r in results if r["video"]),
                 imagenes_con_prioridades_que_vdp2_no_da_igual=sum(r["video"]["prioridades_que_vdp2_no_da_igual"]
                                                                   for r in results if r["video"]),
                 mas_casillas_de_objeto_en_una_imagen=max((r["video"]["mas_casillas_de_objeto_en_una_imagen"]
                                                           for r in results if r["video"]), default=0),
                 segundos=round(time.time() - start, 1), partidas=results)
    if not a.captures:
        (ROOT / "work" / "vcheck" / "resumen.json").write_text(json.dumps(total, indent=1, ensure_ascii=False), encoding="utf-8")
    for r in results:
        v = r["video"] or {}
        print(f"{r['captura']:12} {r['veredicto']:5} imágenes {v.get('imagenes', 0):7} comparadas {v.get('comparadas', 0):7} "
              f"distintas {v.get('distintas', 0):5} (con prioridades exactas {v.get('distintas_con_prioridades_que_vdp2_si_da', 0)}) "
              f"prioridades no exactas {v.get('prioridades_que_vdp2_no_da_igual', 0):5} "
              f"casillas de objeto, máximo {v.get('mas_casillas_de_objeto_en_una_imagen', 0):4} "
              f"escenas {v.get('escenas', 0):3}  {r['segundos']} s")
    print(json.dumps({k: v for k, v in total.items() if k != "partidas"}, ensure_ascii=False))
    return 0 if total["veredicto"] == "PASA" else 1


if __name__ == "__main__":
    sys.exit(main())
