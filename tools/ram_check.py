#!/usr/bin/env python3
"""Compara pasadas de un mismo disco encendidas con memorias distintas (fase 6): con ceros, que es como encienden los
emuladores, y con lo que puede haber en una consola (tools/ram_image.py).

uso: ram_check.py --build work/saturn/NOMBRE --ref ETIQUETA [--twin ETIQUETA] --runs ETIQUETA,... [--json SALIDA]

Las pasadas ya están hechas con tools/saturn_run.py --ram y --ram-start (carpetas NOMBRE/run-ETIQUETA; con qué memorias, lo
dice su resultado.json). --ref es la de ceros; --twin, otra igual, para ver que el emulador repite lo mismo de una vez a otra
(si no, no se puede comparar nada). De cada una de --runs:
  - su veredicto contra el PC y si la memoria quedó puesta entera al encender
  - por imagen, si se ve y se oye lo mismo que en la de ceros (sumas.bin). Lo de antes de que arranque el programa del disco
    es cosa de la BIOS y se cuenta aparte: no depende de nosotros. Cuándo arranca lo dicen las pasadas con --ram-start (la
    imagen en la que se puso la memoria; hasta ahí todas las pasadas de un emulador son la misma); si no hay ninguna, se
    toma dieciséis imágenes antes de que el programa diga que ha llegado a main
  - con --ram-start, lo que se ve en la imagen en que se pone la memoria y en las dos siguientes se cuenta aparte también:
    la pantalla sigue encendida como la dejó la BIOS y enseña lo que se acaba de poner en las memorias de vídeo, hasta que
    el programa la apaga. Si la memoria puesta no lleva las de vídeo, ahí no puede cambiar nada, y si cambia es un fallo
  - la memoria al acabar (memoria-final.bin), zona por zona: bytes distintos de los de la pasada de ceros y, de esos, los que
    siguen como se pusieron (nadie los ha escrito: no pasa nada mientras nadie los lea) y los que tienen otro valor
    (alguien ha escrito algo que salía de la memoria sin borrar). Esto último solo se distingue bien con las memorias al
    azar: con una toda igual (ff, aa), lo copiado de un sitio sin escribir vale lo mismo que lo que había donde se copia
Código 0 si todas salen igual que la de ceros contra el PC, con la memoria puesta, desde que arranca el programa se ve y se
oye lo mismo, y al acabar no hay ni un byte escrito con otro valor.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys

import numpy as np

import ram_image

ROOT = pathlib.Path(__file__).resolve().parent.parent


def sums(folder: pathlib.Path) -> np.ndarray:
    return np.fromfile(folder / "sumas.bin", "<u4").reshape(-1, 5)


def spans(index: np.ndarray, limit: int = 6) -> list:
    """Los tramos seguidos de una lista de números de fila."""
    if not len(index):
        return []
    cut = np.nonzero(np.diff(index) > 1)[0]
    return [[int(a), int(b)] for a, b in zip(np.r_[index[0], index[cut + 1]], np.r_[index[cut], index[-1]])][:limit]


def started(result: dict, runs: list) -> int:
    """La imagen en la que empieza el programa del disco: la que dicen las pasadas con --ram-start; si no hay, dieciséis antes
    de que el programa diga que ha llegado a main (la fase 1; el arranque de la biblioteca son de dos a catorce imágenes,
    según el emulador). Lo anterior es cosa de la BIOS."""
    told = [r["encendido"]["al_arrancar"]["imagen"] for r in runs if r["encendido"].get("al_arrancar")]
    if told:
        if len(set(told)) != 1:
            sys.exit(f"las pasadas no arrancan el programa en la misma imagen: {sorted(set(told))}")
        return told[0]
    first = next((c["imagen"] for c in result["cambios_de_fase"] if c["fase"] == 1), 0)
    return max(0, first - 16)


SHOWN = 2               # imágenes, después de la de poner la memoria, en las que la pantalla puede enseñar todavía lo puesto


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True, type=pathlib.Path)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--twin")
    ap.add_argument("--runs", default="")
    ap.add_argument("--json", type=pathlib.Path)
    a = ap.parse_args(argv)
    build = a.build.resolve()
    ref_dir = build / f"run-{a.ref}"
    ref, ref_result = sums(ref_dir), json.loads((ref_dir / "resultado.json").read_text(encoding="utf-8"))
    ref_memory = ram_image.read(ref_dir / "memoria-final.bin")
    tags = [tag for tag in a.runs.split(",") if tag]
    results = {tag: json.loads((build / f"run-{tag}" / "resultado.json").read_text(encoding="utf-8")) for tag in tags}
    begin = started(ref_result, list(results.values()))
    out = dict(disco=build.name, referencia=dict(etiqueta=a.ref, veredicto=ref_result["veredicto"], imagenes=len(ref), interrupciones=ref_result["interrupciones"],
                                                 el_programa_manda_desde_la_imagen=begin), pasadas=[])
    good = True
    if a.twin:
        twin = sums(build / f"run-{a.twin}")
        same = twin.shape == ref.shape and bool((twin == ref).all())
        twin_memory = ram_image.read(build / f"run-{a.twin}" / "memoria-final.bin")
        same_memory = all(twin_memory[at] == ref_memory[at] for at in ref_memory)
        out["el_emulador_repite_lo_mismo"] = dict(etiqueta=a.twin, imagenes_y_sonido=same, memoria_final=same_memory)
        good = good and same and same_memory
    for tag in tags:
        folder = build / f"run-{tag}"
        result = results[tag]
        got = sums(folder)
        n = min(len(ref), len(got))
        on, at_start = result["encendido"], result["encendido"].get("al_arrancar")
        placed = (on["zonas"] if on["memoria"] != "ceros" else []) + (at_start["zonas"] if at_start else [])
        row = dict(etiqueta=tag, al_encender=pathlib.Path(on["memoria"]).name, al_arrancar=pathlib.Path(at_start["memoria"]).name if at_start else None,
                   puesta_al_arrancar_en_la_imagen=at_start["imagen"] if at_start else None,
                   veredicto=result["veredicto"], interrupciones=result["interrupciones"],
                   memoria_puesta=bool(placed) and all(z.get("esperados", z["bytes"]) == z["puestos"] for z in placed), imagenes=len(got))
        if not (ref[:n, 0] == got[:n, 0]).all():
            sys.exit(f"{tag}: las imágenes no llevan los mismos números que las de la referencia")
        video = bool(at_start) and any(int(z["direccion"], 16) in ram_image.VIDEO for z in at_start["zonas"])
        for name, column in (("imagen", 1), ("sonido", 2), ("tamano", 3), ("interrupcion", 4)):
            differ = ref[:n, 0][ref[:n, column] != got[:n, column]].astype(np.int64)       # los números de imagen, no de fila
            shown = (differ >= begin) & (differ <= begin + SHOWN) if video and name == "imagen" else np.zeros(len(differ), bool)
            after = (differ >= begin) & ~shown
            row[f"{name}_distinta_antes_del_programa"] = int((differ < begin).sum())
            if name == "imagen" and at_start:
                row["imagen_distinta_al_poner_la_memoria"] = int(shown.sum())
            row[f"{name}_distinta_con_el_programa"] = int(after.sum())
            if after.any():
                row[f"{name}_tramos_con_el_programa"] = spans(differ[after])
            if (differ < begin).any():
                row[f"{name}_tramos_antes"] = spans(differ[differ < begin])
        image = ram_image.overlay(ram_image.read(pathlib.Path(on["memoria"])) if on["memoria"] != "ceros" else None,
                                  ram_image.read(pathlib.Path(at_start["memoria"])) if at_start else None)
        memory = ram_image.compare(ref_memory, ram_image.read(folder / "memoria-final.bin"), image)
        row["memoria_final"] = memory
        row["bytes_escritos_con_otro_valor"] = sum(z["escritos_con_otro_valor"] for z in memory)
        fine = (result["veredicto"] == ref_result["veredicto"] and result["interrupciones"] == ref_result["interrupciones"] and row["memoria_puesta"]
                and len(got) == len(ref) and not row["imagen_distinta_con_el_programa"] and not row["sonido_distinta_con_el_programa"]
                and not row["tamano_distinta_con_el_programa"] and not row["interrupcion_distinta_con_el_programa"]
                and not row["bytes_escritos_con_otro_valor"])
        row["pasa"] = fine
        good = good and fine
        out["pasadas"].append(row)
    out["pasa"] = good
    if a.json:
        a.json.parent.mkdir(parents=True, exist_ok=True)
        a.json.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "pasadas"}, ensure_ascii=False))
    for row in out["pasadas"]:
        print(json.dumps({k: v for k, v in row.items() if k != "memoria_final"}, ensure_ascii=False))
        for z in row["memoria_final"]:
            print("   ", json.dumps(z, ensure_ascii=False))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
