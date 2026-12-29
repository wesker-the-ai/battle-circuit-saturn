#!/usr/bin/env python3
"""Imágenes seguidas de la consola emulada contra las del PC, una a una (fase 4).

uso: frame_check.py --build work/saturn/NOMBRE --capture f3-2p-s12 [--at 5600,6500,7400] [--count 58] [--fifty] [--second]
                    [--pc-build f2-5-n900x] [--frames 11000]
     frame_check.py --build work/saturn/NOMBRE --every 2000 --frames 232000 [--first 1500] [--count 4] ...
     frame_check.py --build work/saturn/DISCO_CON_MENU --game byos-s1 --stop 40000 --every 400 [--first 1200] [--count 4] ...

NOMBRE es un disco con imagen y con la grabación --capture dentro, que apunte la hora de cada interrupción (M_LOG). La
comparación de siempre (tools/saturn_run.py --video-ref) mira la última imagen; aquí se guardan --count imágenes seguidas
desde la que sale en cada interrupción de --at, tal como salen por el televisor del emulador. El PC deja las suyas por partes
(tools/host/bc_vcheck.c, parts_out): los fondos de cada interrupción, lo que pinta VDP1 con su lista de objetos y los
colores. Cada imagen de la consola tiene que ser, punto por punto, los fondos de una interrupción b con los objetos de otra o:

    normal              o = b - 1: el retraso de una imagen que los objetos llevan también en la placa
    repetida            en ese barrido no ha entrado nada nuevo (la interrupción ha acabado tarde): los fondos de antes, y VDP1,
                        que cambia de imagen en cada barrido, enseña ya los objetos de b
    objetos tarde       los objetos de la imagen de antes, o los de o = b - 2: la lista ha acabado de subir pasado el borrado,
                        y VDP1 ha pintado otra vez la anterior
    otra pareja         las demás: se dicen una a una
    partida             ninguna pareja da esa imagen: es un fallo

Los colores son los que dejó la interrupción b. En una repetida, y en una consola de 50 cuando un barrido lleva dos
interrupciones, pueden ser ya los de la siguiente, o estar a medio cambiar: se cuentan aparte, y tienen que ser, color por
color, de alguna de las interrupciones de al lado.

En una consola de 60 cada imagen es de la interrupción siguiente a la anterior, o una repetida. En una europea (--fifty) se ven
cinco de cada seis: de las dos que lleva uno de cada cinco barridos salen los fondos de la primera y los objetos de la segunda,
y la imagen siguiente es otra vez una pareja normal (saturn/bc_main.c, pace_part). Con --second, en Beetle Saturn en vez de en Ymir (tools/saturn_run.py).

Deja work/saturn/NOMBRE/imagenes-60.json o -50.json (con --second, segundo-60.json o -50). Código 0 si no hay ninguna partida
ni ninguna pareja rara.

--every es otra manera de mirar: --count imágenes seguidas cada tantas, por toda la partida, en una sola pasada del emulador
(--every, --first y --frames en imágenes; con --game, que es una partida al azar de las de tools/menu_run.py, en interrupciones).
La grabación o el guion los sabe el disco. Las ventanas en las que se está leyendo el disco se saltan: ahí se ve NOW LOADING. Lo que
el PC no hace es dejar fuera casillas de objeto cuando VDP1 no da abasto (saturn/bc_main.c, objects_drawn): esas imágenes salen
partidas, y se dejan en run-*/raras (la de la consola, la del PC y dónde no casan), para mirarlas. La primera imagen de cada
ventana queda en run-*/muestra. El resultado, en anchura-*.json; el código es 0 si no hay ninguna partida ni ninguna rara.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import shutil
import subprocess
import sys

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
W, H = 352, 224
SLACK = 7                                           # interrupciones de más que se piden al PC por delante y por detrás
NORMAL, REPEATED, LATE, ODD, TORN = "normales", "repetidas", "con_los_objetos_tarde", "otra_pareja", "partidas"


def run(cmd: list) -> None:
    r = subprocess.run([sys.executable, "-B", *map(str, cmd)], cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True)
    if r.returncode not in (0, 1):
        sys.exit((r.stdout + r.stderr).decode("cp1252", "replace")[-1500:])


def picture(path: pathlib.Path) -> np.ndarray:
    """Una imagen del emulador, en colores de 15 bits como los de la memoria de color."""
    head = path.read_bytes().split(b"\n", 3)
    w, h = map(int, head[1].split())
    p = np.frombuffer(head[3], np.uint8, w * h * 3).reshape(h * w, 3).astype(np.uint16) >> 3
    return p[:, 0] | p[:, 1] << 5 | p[:, 2] << 10


class Parts:
    """Lo que deja el PC de una interrupción: sus fondos, los objetos de la lista anterior y los colores con los que sale."""

    def __init__(self, path: pathlib.Path) -> None:
        raw, n = path.read_bytes(), W * H
        self.level = np.frombuffer(raw, np.uint8, 8)
        dim = raw[8]
        self.priority = np.frombuffer(raw, np.uint8, n, 16)
        self.ground = np.frombuffer(raw, "<u2", n, 16 + n)
        self.objects = np.frombuffer(raw, "<u2", n, 16 + 3 * n)
        colours = np.frombuffer(raw, "<u2", 0x800, 16 + 5 * n).astype(np.uint16)
        self.colours = np.zeros(0x801, np.uint16)       # el último, el de un punto sin nada
        self.colours[:0x800] = colours
        if dim:                                     # con el menú: todo menos su plano, con el color restado
            parts = [np.clip(((colours >> k & 31).astype(int) << 3) - dim, 0, 255) >> 3 for k in (0, 5, 10)]
            dark = (parts[0] | parts[1] << 5 | parts[2] << 10).astype(np.uint16)
            keep = np.arange(0x800) >> 9 == 1
            self.colours[:0x800] = np.where(keep, colours, dark)


def composed(ground: Parts, objects: np.ndarray) -> np.ndarray:
    """Los índices de color de una imagen con los fondos (y las prioridades) de una y lo que ha pintado VDP1 de otra."""
    level = ground.level[objects >> 13]
    front = (objects != 0) & (level != 0) & (level >= ground.priority)
    out = np.where(front, objects & 0x7ff, ground.ground)
    return np.where(out == 0xffff, 0x800, out)


def clock(out: pathlib.Path) -> tuple:
    """La hora de cada interrupción, en barridos, y lo que hay que sumarle para tener la imagen del emulador."""
    got = json.loads((out / "resultado.json").read_text(encoding="utf-8"))
    start = next(x["imagen"] for x in got["cambios_de_fase"] if x["fase"] == 4)
    return np.fromfile(out / "tiempos.bin", "<u4") >> 16, start - got["velocidad"]["carga_imagenes"] + 2


class Window:
    """Una ventana de imágenes seguidas: qué fondos y qué objetos lleva cada una."""

    def __init__(self, seen: list, have: dict, guess: list) -> None:
        self.seen, self.have, self.guess = seen, have, guess
        self.memory: dict = {}

    def cost(self, n: int, b: int, o: int) -> tuple:
        """(cuánto falta para que la imagen n sea la de los fondos b y los objetos o, si los colores son otros)"""
        key = (n, b, o)
        if key not in self.memory:
            self.memory[key] = self.compare(self.seen[n], b, o)
        return self.memory[key]

    def compare(self, seen: np.ndarray, b: int, o: int) -> tuple:
        ground = self.have[b]
        index = composed(ground, self.have[o + 1].objects)
        bad = int((ground.colours[index] != seen).sum())
        if not bad:
            return 0, False
        table = np.zeros(0x801, np.uint16)
        table[index] = seen                         # con otros colores: cada índice, siempre el mismo, y de los de al lado
        if (table[index] != seen).any():
            return bad, True
        used = np.unique(index)
        near = np.zeros(len(used), bool)
        for k in range(b - 2, b + 3):
            if k in self.have:
                near |= self.have[k].colours[used] == table[used]
        return (0, True) if near.all() else (bad, True)

    def follow(self) -> list:
        """El camino que menos falla: en cada imagen, los fondos siguen o avanzan y los objetos nunca van hacia atrás."""
        def pairs(n: int):
            return [(b, o) for b in range(self.guess[n] - 2, self.guess[n] + 5) for o in range(b - 4, b + 1)
                    if b in self.have and o + 1 in self.have]

        def kind(b: int, o: int, before) -> tuple:
            same = before is not None and before[0] == b
            if o == b - 1 and not same:
                return 0, NORMAL
            if same and o == b:
                return 0, REPEATED
            if o == b - 2 or o == (b - 3 if before is None else before[1]):
                return 1, LATE
            return 20, ODD

        best: dict = {}
        ways = []
        for n in range(len(self.seen)):
            now: dict = {}
            for pair in pairs(n):
                bad, recoloured = self.cost(n, *pair)
                own = 1000 + min(bad, 100000) / 1000 if bad else 0.1 * recoloured
                if not n:
                    now[pair] = (own + kind(*pair, None)[0], None)
                    continue
                options = [(best[p][0] + kind(*pair, p)[0] + 0.01 * abs(pair[0] - p[0] - 1) + own, p) for p in best
                           if 0 <= pair[0] - p[0] <= 2 and pair[1] >= p[1]]
                if options:
                    now[pair] = min(options)
            ways.append(now)
            best = now
        pair = min(best, key=lambda p: best[p][0])
        path = [pair]
        for now in reversed(ways[1:]):
            path.append(pair := now[pair][1])
        path.reverse()
        out = []
        for n, pair in enumerate(path):
            bad, recoloured = self.cost(n, *pair)
            name = TORN if bad else kind(*pair, path[n - 1] if n else None)[1]
            out.append((name, *pair, bad, bool(recoloured and not bad)))
        return out


def rgb(colours: np.ndarray) -> np.ndarray:
    """Colores de 15 bits, para guardarlos en un archivo de imagen."""
    five = np.stack([colours & 31, colours >> 5 & 31, colours >> 10 & 31], -1).astype(np.uint8)
    return (five << 3 | five >> 2).reshape(H, W, 3)


def spread(a, build: pathlib.Path, info: dict, store: str, tag: str) -> int:
    """--every: ventanas repartidas por toda una partida."""
    from PIL import Image
    test, console = info["prueba"], ["tools/saturn_run.py", "--build", build, "--pc-build", a.pc_build, "--no-music"]
    windows, skipped, play = [], 0, []
    if a.game:
        import menu_check
        import menu_run
        pads, stop, _, _, more = menu_check.random_game(a.game, a.stop)
        many = any(pad > 1 for _, _, pad, _ in pads.held)
        at = [x for s in range(a.first, stop - a.count - SLACK, a.every) for x in range(s, s + a.count)]
        how = argparse.Namespace(build=build, second=a.second, pc_build=a.pc_build, slack=1.6, strict=False, fifty=a.fifty, vdp1=True, stick=False)
        got, out = menu_run.launch(how, f"anchura-{a.game}{'-50' * a.fifty}", menu_run.pad_lines(pads.held, ["p11", "p12", "p13", "p14"] if many else ["1", "2"]),
                                   stop, [*more, "--no-music", "--shots", ",".join(map(str, at))], "1:3F" if many else "")
        if got.get("apunte_de_entradas_lleno") or not got.get("cambios_de_entrada_apuntados"):
            sys.exit(f"{build.name} no ha apuntado todos los mandos ({got.get('cambios_de_entrada_apuntados')} cambios) y el PC no puede repetir la "
                     f"partida: hace falta un disco con más REC_ROOM, o una partida más corta; {got.get('salida', '')}")
        for k in range(0, len(at), a.count):
            names = [(x, out / f"y_{x:05d}.ppm") for x in at[k:k + a.count]]
            names = [(x, p) for x, p in names if p.exists()]            # en una europea hay interrupciones que no estrenan imagen
            if names:
                windows.append(([p for _, p in names], [x - 2 for x, _ in names]))
        play = ["--menu", out / "guion-consola.bin", "--menu-out", out / "pc-partes", "--regions", build / "cd" / "REGION.BIN",
                "--vcheck-packs-japan", build / "cd" / "PACKSJ.BIN", "--console-language", 0]
        (out / "pc-partes").mkdir(exist_ok=True)
        last = got.get("portada", {}).get("consola", {}).get("interrupciones_en_total", stop)
    else:
        at = [f for s in range(a.first, a.frames - a.count - 2, a.every) for f in range(s, s + a.count)]
        run([*console, "--frames", a.frames, *["--fifty"] * a.fifty, *["--second"] * a.second, "--clock", "--vdp1", "--tag", f"{tag}-anchura", "--shots", ",".join(map(str, at))])
        out = build / f"run-{tag}-anchura"
        times = np.fromfile(out / "barridos.bin", "<i4")
        times = times[times >= 0] + 2                                   # lo mismo que tiempos.bin más zero (clock)
        waits = [(int(times[i]) - 3, int(times[i + 1]) + 3) for i in np.flatnonzero(np.diff(times) > 45)]
        for k in range(0, len(at), a.count):
            frames = at[k:k + a.count]
            guess = [int(np.searchsorted(times, f, "left")) - 1 for f in frames]
            if guess[0] <= SLACK or guess[-1] >= len(times) - SLACK or any(x <= frames[-1] and frames[0] <= y for x, y in waits):
                skipped += 1
                continue
            windows.append(([out / f"y_{f:05d}.ppm" for f in frames], guess))
        play = ["--from-capture", test["grabacion"]] if test.get("grabacion") else ["--script", test["guion"], *(["--eeprom", test["eeprom"]] if test.get("eeprom") else [])]
        last = len(times)
    strange, sample = out / "raras", out / "muestra"
    for folder in (strange, sample):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
    name = f"anchura-{build.name}-{tag}{'-' + a.game if a.game else ''}"
    pc = ROOT / "work" / "vcheck" / name
    rows, group = [], 180                                               # ventanas por pasada del PC: guarda 4.096 imágenes como mucho
    for first in range(0, len(windows), group):
        some = windows[first:first + group]
        wanted = sorted({k for _, g in some for k in range(max(g[0] - SLACK, 1), g[-1] + SLACK + 2)})
        shutil.rmtree(pc, ignore_errors=True)
        run(["tools/free_run.py", "--build", a.pc_build, *play, "--stop", min(wanted[-1] + 2, last), "--tag", name, "--show", 0, "--vcheck", "work/dumps/batcir/gfx.bin",
             "--vcheck-every", 1000000, "--vcheck-ppm", pc, "--vcheck-packs", build / "cd" / "PACKS.BIN", "--vcheck-store", store, "--vcheck-parts",
             "--vcheck-show", ",".join(map(str, wanted))])
        for paths, guess in some:
            have = {k: Parts(pc / f"{k:06d}-partes.bin") for k in range(max(guess[0] - SLACK, 1), guess[-1] + SLACK + 2) if (pc / f"{k:06d}-partes.bin").exists()}
            seen = [picture(p) for p in paths]
            if len(have) < 3:
                skipped += 1
                continue
            for p, shown, (what, b, o, bad, recoloured) in zip(paths, seen, Window(seen, have, guess).follow()):
                rows.append(dict(imagen=int(p.stem[2:]), que=what, fondos=b, objetos=o, puntos=bad, otros_colores=recoloured))
                if what in (ODD, TORN) and len(list(strange.iterdir())) < 200:
                    right = have[b].colours[composed(have[b], have[o + 1].objects)]
                    Image.fromarray(np.hstack([rgb(shown), rgb(right), rgb(np.where(shown != right, 0x7fff, 0).astype(np.uint16))])).save(strange / f"{p.stem[2:]}.png")
            Image.fromarray(rgb(seen[0])).save(sample / f"{guess[0] + 1:06d}.png")
    shutil.rmtree(pc, ignore_errors=True)
    count = {k: sum(1 for x in rows if x["que"] == k) for k in (NORMAL, REPEATED, LATE, ODD, TORN)}
    result = dict(disco=build.name, partida=a.game, imagenes=len(rows), ventanas=len(windows), saltadas_por_estar_cargando=skipped, hasta_la_interrupcion=last, **count,
                  con_colores_de_la_de_al_lado=sum(x["otros_colores"] for x in rows), raras=[x for x in rows if x["que"] in (ODD, TORN)], todas=rows)
    (build / f"anchura-{'segundo-' * a.second}{50 if a.fifty else 60}{'-' + a.game if a.game else ''}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    if not a.keep:
        for path in out.glob("[yv]_*.*"):
            path.unlink()
    print(f"{len(windows)} ventanas en {last} interrupciones ({skipped} saltadas): {len(rows)} imágenes: {count[NORMAL]} normales, {count[REPEATED]} repetidas, "
          f"{count[LATE]} con los objetos tarde, {count[ODD]} con otra pareja, {count[TORN]} partidas; con colores de la de al lado {result['con_colores_de_la_de_al_lado']}")
    print(json.dumps(result["raras"][:12], ensure_ascii=False))
    good = not count[ODD] and not count[TORN] and rows
    print("VALE" if good else "HAY QUE MIRARLAS")
    return 0 if good else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True, type=pathlib.Path)
    ap.add_argument("--capture")
    ap.add_argument("--every", type=int, help="ventanas por toda la partida, cada tantas imágenes (con --game, interrupciones)")
    ap.add_argument("--first", type=int, default=1500)
    ap.add_argument("--game", help="con --every y un disco con menú: una partida al azar, byos-s1")
    ap.add_argument("--stop", type=int, default=20000)
    ap.add_argument("--at", default="5600,6500,7400")
    ap.add_argument("--count", type=int)
    ap.add_argument("--fifty", action="store_true")
    ap.add_argument("--second", action="store_true")
    ap.add_argument("--pc-build", default="f2-5-n900x")
    ap.add_argument("--frames", type=int, default=11000)
    ap.add_argument("--keep", action="store_true", help="no borrar las imágenes al acabar")
    a = ap.parse_args(argv)
    if not a.every and not a.capture:
        ap.error("--capture hace falta, si no es con --every")
    a.count = a.count or (4 if a.every else 58)
    build, at = a.build.resolve(), sorted(int(x) for x in a.at.split(","))
    info = json.loads((build / "build.json").read_text(encoding="utf-8"))
    store = ",".join(str(x) for x in info["almacen"].values())
    hertz = 50 if a.fifty else 60
    tag = "segundo-" * a.second + ("europea" if a.fifty else "sesenta")
    if a.every:
        return spread(a, build, info, store, tag)
    console = ["tools/saturn_run.py", "--build", build, "--pc-build", a.pc_build, "--no-music", "--frames", a.frames,
               *["--fifty"] * a.fifty, *["--second"] * a.second]
    # La primera pasada solo dice a qué hora va cada interrupción; con eso se sabe qué imágenes guardar y cuáles pedirle al PC.
    run([*console, "--tag", f"{tag}-hora"])
    times, zero = clock(build / f"run-{tag}-hora")
    # La imagen f sale con los fondos de la última interrupción dada antes del borrado con el que empieza.
    windows = {x: range(int(times[x]) + zero, int(times[x]) + zero + a.count) for x in at}
    guess = {x: [int(np.searchsorted(times, f - zero, "left")) - 1 for f in w] for x, w in windows.items()}
    wanted = sorted({k for g in guess.values() for k in range(max(g[0] - SLACK, 1), g[-1] + SLACK + 2)})
    if len(wanted) > 4096:
        sys.exit("demasiadas imágenes: el PC guarda 4.096 en una pasada (tools/host/bc_vcheck.c)")
    pc, name = ROOT / "work" / "vcheck" / f"partes-{build.name}-{tag}", f"partes-{build.name}-{tag}"
    shutil.rmtree(pc, ignore_errors=True)

    def reference() -> None:
        run(["tools/free_run.py", "--build", a.pc_build, "--from-capture", a.capture, "--stop", wanted[-1] + 2, "--tag", name, "--show", 0,
             "--vcheck", "work/dumps/batcir/gfx.bin", "--vcheck-every", 1000000, "--vcheck-ppm", pc, "--vcheck-packs", "work/saturn/gfx/PACKS.BIN",
             "--vcheck-store", store, "--vcheck-parts", "--vcheck-show", ",".join(map(str, wanted))])

    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        for job in [pool.submit(reference),
                    pool.submit(run, [*console, "--tag", f"{tag}-imagenes", "--shots", ",".join(str(f) for w in windows.values() for f in w)])]:
            job.result()
    out = build / f"run-{tag}-imagenes"
    if (clock(out)[0] != times).any():
        sys.exit("las dos pasadas del emulador no han ido al mismo ritmo")
    result, good = [], True
    for first, window in windows.items():
        have = {k: Parts(pc / f"{k:06d}-partes.bin") for k in range(max(guess[first][0] - SLACK, 1), guess[first][-1] + SLACK + 2)}
        found = Window([picture(out / f"y_{f:05d}.ppm") for f in window], have, guess[first]).follow()
        count = {k: sum(1 for x in found if x[0] == k) for k in (NORMAL, REPEATED, LATE, ODD, TORN)}
        rare = [dict(imagen=f, que=x[0], fondos=x[1], objetos=x[2], puntos=x[3]) for f, x in zip(window, found) if x[0] in (ODD, TORN)]
        good = good and not rare
        result.append(dict(desde=first, imagenes=len(window), **count, con_colores_de_la_de_al_lado=sum(x[4] for x in found), raras=rare,
                           todas=[dict(imagen=f, que=x[0], fondos=x[1], objetos=x[2], otros_colores=x[4]) for f, x in zip(window, found)]))
    (build / f"{'segundo' if a.second else 'imagenes'}-{hertz}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    for r in result:
        print(f"desde {r['desde']}: {r['imagenes']} imágenes seguidas: {r[NORMAL]} normales, {r[REPEATED]} repetidas, {r[LATE]} con los objetos tarde, "
              f"{r[ODD]} con otra pareja, {r[TORN]} partidas ({r['con_colores_de_la_de_al_lado']} con colores de la de al lado) {r['raras'][:4]}")
    if not a.keep:
        shutil.rmtree(pc, ignore_errors=True)
        for path in out.glob("[yv]_*.*"):
            path.unlink()
    print("VALE" if good else "NO VALE")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
