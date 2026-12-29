#!/usr/bin/env python3
"""Que los marcadores y los rótulos, recolocados para Saturn, se ven enteros (fase 4).

uso: hud_check.py [--build f2-5-n900x] [--games N] [--jobs N] [--only nombre,...] [--out ARCHIVO]

La placa enseña 48 columnas de letras y Saturn 44: runtime/bc_fit.h mete hacia dentro lo que está pegado a los bordes. Aquí se
pasan las 16 grabaciones de MAME y N partidas al azar de las que ya hay en work/vcheck y work/vcheck-ja (repartidas por
idioma y por número de jugadores; 0, solo las grabaciones) y en cada pantalla distinta se mira lo que sale, no cómo se ha
hecho (tools/host/bc_free.c, --fit-check):
  se_pierde          una casilla que pinta algo en la placa y no se ve en Saturn
  sale_dos_veces     una que se ve dos veces
  queda_pegada       dos cosas que en la placa van separadas y aquí no
  mitades_distintas  una que pasa de columna par a impar, o al revés, y tiene dos dibujos distintos
  otro_color         una letra del rótulo de la tienda que no lleva los colores de la primera
  nombre_cortado     un nombre de la pantalla de elegir personaje (son objetos) que no se ve entero, o que la regla no conoce
  letra_cortada      una letra de los textos hechos de objetos (diálogos, títulos, tienda y fichas) que en la placa se ve
                     entera y aquí no. No se miran los nombres del final, que cruzan la pantalla de lado a lado
  letra_encima       una letra de la tienda que tapa la flecha, el dinero o el precio de al lado
De la tienda se miran además todos los textos que hay en el ROM, en los cuatro sitios en los que pueden salir.
Tiene que salir que no hay ninguno. La única excepción es a propósito: los INSERT COIN del ajuste de cuatro jugadores, que
ocupan once columnas justas de las once que le tocan a cada uno, pierden el espacio (fila 20 de la portada).
Devuelve 1 si hay algún otro caso."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import lose_census  # noqa: E402

GFX = ROOT / "work" / "dumps" / "batcir" / "gfx.bin"
CAPTURES = ("f3-attract,f3-1p-s11,f3-2p-s12,f3-2p-s14,f3-2p-s24,f3-4p-s23,f3-as-s2,f3-es-s2,f3-jp-s2,f3-pt-s2,"
            "f4-attract2,f4-pierde-1p,f4-pierde-2p,f4-pierde-4p,f4-azar-go,f4-azar-bg").split(",")
TIGHT = {("queda_pegada", 20, 7 + 12 * n, "43") for n in range(4)}         # la C de COIN, detrás de INSERT


def games() -> list:
    """Las partidas al azar que hay: nombre, interrupciones, guion, memoria de ajustes, opciones, idioma y jugadores."""
    out = []
    for base in ("vcheck-ja", "vcheck"):
        for path in sorted((ROOT / "work" / base).glob("azar-*/resultado.json")):
            script = path.parent / "guion.bin"
            if not script.exists():
                continue
            own = first = json.loads(path.read_text(encoding="utf-8"))
            while first.get("sigue_a", "").startswith("azar"):
                first = json.loads((path.parent.parent / first["sigue_a"] / "resultado.json").read_text(encoding="utf-8"))
            lang, players = "ja" if base == "vcheck-ja" else first.get("idioma", "en"), len(first["jugadores"])
            settings, more = lose_census.language(lang) if lang != "en" else (
                lose_census.eeprom_of(first["sigue_a"]) if first.get("sigue_a") else None, [])
            out.append((base[7:] + own["nombre"], own["interrupciones"], script, lose_census.FOUR if players > 2 else settings,
                        more, lang, players))
    return out


def spread(found: list, many: int) -> list:
    """many partidas, repartidas entre las clases que hay (idioma y jugadores) y, dentro de cada una, por toda la lista."""
    kinds: dict[tuple, list] = {}
    for g in found:
        kinds.setdefault((g[5], g[6]), []).append(g)
    out: list = []
    order = sorted(kinds, key=lambda k: len(kinds[k]))
    for n, kind in enumerate(order):
        share = min(len(kinds[kind]), -(-(many - len(out)) // (len(order) - n)))
        out += [kinds[kind][i * len(kinds[kind]) // share] for i in range(share)] if share else []
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", default="f2-5-n900x")
    ap.add_argument("--games", type=int, default=60)
    ap.add_argument("--jobs", type=int, default=10)
    ap.add_argument("--only", help="nombres de grabaciones o de partidas, con comas")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "census" / "textos.json")
    a = ap.parse_args(argv)
    todo = [(c, json.loads((ROOT / "work" / "mame" / c / "run.json").read_text(encoding="utf-8"))["interrupciones"], c, None, [], "", 0)
            for c in CAPTURES]
    found = games()
    todo += found if a.only else spread(found, a.games)
    if a.only:
        todo = [t for t in todo if t[0] in a.only.split(",")]
    work = a.out.parent / "textos"
    work.mkdir(parents=True, exist_ok=True)

    def one(job):
        name, stop, source, settings, more, _, _ = job
        part = work / (name + ".json")
        part.unlink(missing_ok=True)
        script = source if isinstance(source, pathlib.Path) else None
        r, _ = lose_census.run_free(a.build, "textos-" + name, stop, script, None if script else source, settings,
                                    ["--fit-check", str(GFX), str(part)] + more)
        if r.get("codigo") != 0 or not part.exists():
            return name, dict(fallo=str(r.get("fallo") or r.get("codigo")))
        return name, json.loads(part.read_text(encoding="utf-8"))

    start, results = time.time(), {}
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for name, r in pool.map(one, sorted(todo, key=lambda t: -t[1])):
            results[name] = r
    cases: dict[tuple, dict] = {}
    for name, r in results.items():
        for kind, irq, scene, row, col, code, times in r.get("casos", []):
            c = cases.setdefault((kind, row, col, code), dict(veces=0, partidas=0, primera=[name, irq, scene]))
            c["veces"] += times
            c["partidas"] += 1
    bad = {k: v for k, v in cases.items() if k not in TIGHT}
    failed = {n: r["fallo"] for n, r in results.items() if "fallo" in r}
    short = [n for n, r in results.items() if r.get("casos_sin_sitio")]
    shop = {r.get("textos_de_la_tienda") for n, r in results.items() if "fallo" not in r}      # los mismos en todas, y alguno
    total = lambda key: sum(r.get(key, 0) for r in results.values())
    ok = not bad and not failed and not short and bool(results) and len(shop) == 1 and min(shop) > 0
    summary = dict(veredicto="PASA" if ok else "FALLA", construccion=a.build, grabaciones_y_partidas=len(results), segundos=round(time.time() - start),
                   pantallas_distintas=total("pantallas"), grupos_de_filas=total("grupos"), recolocados=total("grupos_recolocados"),
                   imagenes_con_la_capa_movida_de_lado=total("imagenes_con_la_capa_movida_de_lado"),
                   pantallas_de_elegir=total("pantallas_de_elegir"), objetos_de_nombres=total("objetos_de_nombres"),
                   letras_de_los_textos=total("letras"), textos_de_la_tienda_por_sitios=max(shop, default=0),
                   espacios_de_insert_coin_que_se_quitan=sum(v["veces"] for k, v in cases.items() if k in TIGHT),
                   casos_distintos=len(bad), no_han_acabado=failed)
    a.out.write_text(json.dumps(dict(summary, partidas=[t[0] for t in todo], casos=[[*k, v] for k, v in sorted(cases.items())]),
                                indent=1, ensure_ascii=False), encoding="utf-8")
    for k, v in sorted(bad.items(), key=lambda kv: -kv[1]["veces"])[:20]:
        print(*k, v)
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
