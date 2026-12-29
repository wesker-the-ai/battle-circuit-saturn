#!/usr/bin/env python3
"""Puerta de la fase 2 del kit (traductor) en una sola orden.

uso: phase2_gate.py --map NOMBRE [--runs DIR ...] [--attract DIR] [--skip-audit]

Pasa (salida 0) solo si se cumple todo:
  recibos         el mapa y sus dos traducciones salen del generador y de las entradas que hay ahora;
  convergencia    el mapa no tiene cortes ni tablas sin resolver, el C no llama a funciones que no existan ni deja
                  instrucciones sin emitir, y en las grabaciones de MAME (la del modo demostración es obligatoria)
                  nada se ejecuta fuera del mapa ni salta por una tabla a un destino que la tabla no tenga;
  semántica       la batería no encuentra diferencias con el 68000 de MAME, en las dos variantes;
  generador malo  cada defecto metido a propósito en el generador hace fallar la batería, en las dos variantes.

Sin --runs usa todas las grabaciones de work/mame que tengan censo de ejecución terminado.
Escribe work/audit/NOMBRE-puerta.json. Tarda unos 15 minutos (las dos variantes van a la vez).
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
sys.path.insert(0, str(ROOT / "tools"))
import translate  # noqa: E402

VARIANTS = ("plain", "abi")


def run(args, log: pathlib.Path) -> int:
    with open(log, "w", encoding="utf-8") as f:
        return subprocess.run([sys.executable, "-u", *map(str, args)], cwd=ROOT, stdout=f, stderr=subprocess.STDOUT).returncode


def audit(name: str, variant: str) -> dict:
    """Batería buena y, después, la del generador malo (comparten casos y referencia)."""
    out = ROOT / "work" / "audit" / f"{name}-{variant}"
    out.mkdir(parents=True, exist_ok=True)
    base = [ROOT / "tools" / "sem_audit.py", "--map", ROOT / "work" / "static" / name, "--variant", variant, "--out", out]
    r = dict(variante=variant)
    r["semantica_salida"] = run(base + ["--show", "60"], out / "gate_good.log")
    rep = out / "report.json"
    if rep.exists():
        d = json.loads(rep.read_text(encoding="utf-8"))
        r.update({k: d.get(k) for k in ("formas_del_mapa", "formas_probadas", "instrucciones_del_mapa",
                                        "instrucciones_de_formas_probadas", "no_probadas", "unidades", "tramos", "saltos",
                                        "casos", "comparados", "no_validos_memoria", "sin_traducir", "formas_que_fallan")})
    r["generador_malo_salida"] = run(base + ["--bad", "all"], out / "gate_bad.log")
    rep = out / "report_bad.json"
    if rep.exists():
        d = json.loads(rep.read_text(encoding="utf-8"))
        r["defectos"] = {k: v["formas_que_fallan"] for k, v in d["defectos"].items()}
        r["defectos_no_detectados"] = d["no_detectados"]
    return r


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", required=True)
    ap.add_argument("--runs", nargs="*", type=pathlib.Path)
    ap.add_argument("--attract", type=pathlib.Path, default=ROOT / "work" / "mame" / "f2-attract" / "exec")
    ap.add_argument("--skip-audit", action="store_true", help="solo recibos y convergencia")
    a = ap.parse_args(argv)
    t0 = time.time()
    map_dir = ROOT / "work" / "static" / a.map
    lifts = [ROOT / "work" / "lift" / f"{a.map}-{v}" for v in VARIANTS]
    out = ROOT / "work" / "audit"
    out.mkdir(parents=True, exist_ok=True)
    res = dict(mapa=a.map)

    stale = [b for folder in [map_dir] + lifts for b in translate.check(folder)]
    res["recibos"] = dict(pasa=not stale, no_al_dia=stale)

    runs = a.runs if a.runs else sorted(p.parent for p in (ROOT / "work" / "mame").glob("*/exec/exec-final.txt"))
    runs = [p.resolve() for p in runs]
    attract = a.attract.resolve()
    have_attract = attract in runs and (attract / "exec-final.txt").exists()
    check_json = out / f"{a.map}-convergencia.json"
    code = run([ROOT / "tools" / "map_check.py", "--cfg", map_dir / "cfg.json", "--lifted", lifts[1] / "lifted_mem.c",
                "--runs", *runs, "--json", check_json], out / f"{a.map}-convergencia.log")
    conv = dict(pasa=code == 0 and have_attract, salida=code, grabaciones=len(runs), demostracion=have_attract)
    if check_json.exists():
        d = json.loads(check_json.read_text(encoding="utf-8"))
        g = d.get("grabaciones", {})
        conv.update(instrucciones=d.get("instrucciones"), cortes=len(d.get("cortes", {})),
                    saltos_por_registro=d.get("saltos_por_registro"), saltos_calculados=d.get("saltos_calculados"),
                    sitios_calculados_vistos=d.get("sitios_calculados_vistos"),
                    ejecutado_fuera_del_mapa=sum(v.get("fuera_del_mapa", 0) for v in g.values()),
                    destinos_que_no_son_entrada=sum(v.get("destinos_que_no_son_entrada", 0) for v in g.values()),
                    destinos_fuera_de_su_tabla=sum(v.get("destinos_fuera_de_su_tabla", 0) for v in g.values()),
                    demostracion_detalle=g.get(attract.parent.name))
    res["convergencia"] = conv

    if a.skip_audit:
        res["semantica"] = res["generador_malo"] = dict(pasa=None, nota="no ejecutada (--skip-audit)")
    else:
        with concurrent.futures.ThreadPoolExecutor(len(VARIANTS)) as ex:
            au = list(ex.map(lambda v: audit(a.map, v), VARIANTS))
        res["semantica"] = dict(pasa=all(x["semantica_salida"] == 0 and x.get("formas_que_fallan") == 0 for x in au),
                                variantes={x["variante"]: {k: v for k, v in x.items() if not k.startswith(("defectos", "generador"))} for x in au})
        res["generador_malo"] = dict(pasa=all(x["generador_malo_salida"] == 0 and x.get("defectos") and not x.get("defectos_no_detectados") for x in au),
                                     variantes={x["variante"]: dict(defectos=x.get("defectos"), no_detectados=x.get("defectos_no_detectados")) for x in au})
    parts = ("recibos", "convergencia", "semantica", "generador_malo")
    done = [k for k in parts if res[k]["pasa"] is not None]
    res["completa"] = len(done) == len(parts)
    res["pasa"] = all(res[k]["pasa"] for k in done)
    res["segundos"] = round(time.time() - t0)
    (out / f"{a.map}-puerta.json").write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")

    word = {True: "PASA", False: "FALLA", None: "sin ejecutar"}
    print(f"recibos:        {word[res['recibos']['pasa']]}" + "".join(f"\n    {b}" for b in stale))
    print(f"convergencia:   {word[conv['pasa']]}  ({conv['grabaciones']} grabaciones; demostración {'sí' if have_attract else 'NO ESTÁ'}; "
          f"fuera del mapa {conv.get('ejecutado_fuera_del_mapa')}, destinos fuera de su tabla {conv.get('destinos_fuera_de_su_tabla')}, "
          f"cortes {conv.get('cortes')})")
    if not a.skip_audit:
        for x in au:
            print(f"semántica {x['variante']:5s}: {word[x['semantica_salida'] == 0]}  ({x.get('formas_probadas')} de {x.get('formas_del_mapa')} formas, "
                  f"{x.get('comparados')} casos comparados, {x.get('formas_que_fallan')} formas con diferencias)")
        for x in au:
            n = len(x.get("defectos") or {})
            print(f"generador malo {x['variante']:5s}: {word[x['generador_malo_salida'] == 0]}  ({n - len(x.get('defectos_no_detectados') or [])} de {n} defectos detectados)")
    print(f"PUERTA DE LA FASE 2{'' if res['completa'] else ' (parcial, sin la batería)'}: {word[res['pasa']]}  "
          f"({res['segundos']} s; {(out / (a.map + '-puerta.json')).relative_to(ROOT).as_posix()})")
    return 0 if res["pasa"] else 1


if __name__ == "__main__":
    sys.exit(main())
