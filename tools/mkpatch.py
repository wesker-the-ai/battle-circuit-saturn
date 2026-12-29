#!/usr/bin/env python3
"""El parche público: el disco de Saturn sin nada de las ROM, y cómo ponerlo otra vez (docs/parcheador.md).

uso: mkpatch.py [--build work/saturn/jugar-menu-v25] [--title "Battle Circuit (v1.0.0)"] [--zips roms]
                [--out work/parche/battle-circuit-saturn-v1.0.0.patch] [--quick]

Entra un disco de tools/build_saturn.py hecho con el sonido y la música del modelo de la placa (tools/sound_board_run.py,
tools/sound_packs.py --board, tools/sound_tracks.py) y los zips del usuario. Sale un archivo que la página del parcheador
(tools/web) junta con los zips de quien la use para dar el mismo disco, byte a byte.

LO QUE LLEVA EL PARCHE. La pista de datos del disco (el .iso) con cada byte que sale de las ROM puesto a cero, y cómo
volver a ponerlo:

  BC.ROM       por cada byte, de qué vista del programa es (la de datos, la descifrada) o si es nuestro (los cambios de
               translator/changes.txt, la cabecera): una máscara
  REGION.BIN   se hace entero: qué direcciones cambian de una región a otra y por qué vista se leen
  PACKS.BIN    de cada paquete, nuestras dos tablas y de qué casilla de las ROM de gráficos sale cada una de las suyas
  PACKSJ.BIN   (tools/patch_packs.py); la página las monta y las comprime con el mismo compresor
  SOUND.BIN    de cada muestra, la orden que hay que mandar a la placa de sonido y cómo se recorta y se remuestrea
  SOUNDJ.BIN   (tools/sound_exact.py)
  A.BIN        el programa de la versión de Saturn. Lleva la traducción del programa del juego y algunas tablas suyas, y
  CODE.BIN     no se puede volver a hacer en una página (haría falta el traductor y un compilador): va entero combinado
               (XOR) con una secuencia que sale del programa del usuario, así que sin las ROM no es nada
  las pistas   no van: de cada una, la orden, lo que dura y el fundido (tools/sound_tracks.py)

Y nuestras tablas de filtros. Lo demás del disco (el arranque, el índice, NOCART.BIN, TEST.BIN, LIBYAUL.TXT) es nuestro o
de libyaul y va tal cual. Al acabar se busca en lo que queda sin cero cualquier tramo de 16 bytes que esté en las ROM
(fuera del arranque del disco, que es el de todos los discos de Saturn).

EL ARCHIVO: "BCSP", el largo del índice (32 bits, el byte bajo delante), el índice en JSON y, comprimido con DEFLATE sin
cabecera, el .iso con sus ceros seguido de las tablas (índice["aux"]: nombre -> dónde y cuánto).

LA COMPROBACIÓN. Con el parche recién hecho y los zips se vuelve a montar el disco aquí, con las mismas cuentas que hace la
página (las funciones de abajo, marcadas), y tiene que salir el .iso de entrada; y REGION.BIN, para las cuatro
combinaciones de juegos regionales, el de tools/region_file.py. Con --quick no se vuelven a comprimir los gráficos ni a
tocar los sonidos (se da por bueno lo que hay en el disco).

Deriva de las ROM solo en la medida dicha arriba; aun así se queda en work/ hasta que el usuario decida publicarlo.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import pathlib
import struct
import sys
import zlib

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.dont_write_bytecode = True
import gfx_packs  # noqa: E402
import patch_packs  # noqa: E402
import release_disc  # noqa: E402
import rom_sets  # noqa: E402
import sound_board_run  # noqa: E402
import sound_exact  # noqa: E402

SECTOR, PAGE = 2048, 0x10000
GAMES = ("batcir", "batcira", "batcirj")
COMBOS = ("", "a", "j", "aj")               # qué juegos regionales aporta el usuario, además del europeo
REGION_AT, GAP = 0xC0, 3
MASKED = ("A.BIN", "CODE.BIN")


def crc(data) -> str:
    return f"{zlib.crc32(bytes(data)) & 0xffffffff:08x}"


# ================= lo que repite la página (tools/web/bcpatch.js): solo enteros =================

def key_stream(code_view: bytes, count: int) -> np.ndarray:
    """count bytes de un xorshift de 128 bits sembrado con el CRC-32 de cada cuarto de la vista de código del juego."""
    quarter = len(code_view) // 4
    x, y, z, w = (zlib.crc32(code_view[i * quarter:(i + 1) * quarter]) & 0xffffffff for i in range(4))
    out = np.zeros((count + 3) // 4, dtype="<u4")
    for i in range(len(out)):
        t = (x ^ (x << 11)) & 0xffffffff
        x, y, z = y, z, w
        w = w ^ (w >> 19) ^ t ^ (t >> 8)
        out[i] = w
    return out.view(np.uint8)[:count]


def fill_masked(iso: bytearray, man: dict, code_view: bytes) -> None:
    total = sum(size for _, size in man["masked"])
    stream, at = key_stream(code_view, total), 0
    for where, size in man["masked"]:
        iso[where:where + size] = (np.frombuffer(iso[where:where + size], np.uint8) ^ stream[at:at + size]).tobytes()
        at += size


def fill_rom(iso: bytearray, man: dict, aux, data: bytes, code: bytes) -> None:
    mask, at = np.frombuffer(aux("rom_mask"), np.uint8), 0
    views = (None, np.frombuffer(data, np.uint8), np.frombuffer(code, np.uint8))
    for where, size, address in man["rom"]["segments"]:
        m = mask[at:at + size]
        part = np.frombuffer(iso[where:where + size], np.uint8).copy()
        for v in (1, 2):
            part[m == v] = views[v][address:address + size][m == v]
        iso[where:where + size] = part.tobytes()
        at += size


def region_file(man: dict, present: list) -> bytes:
    """present: [(datos, código)] del juego europeo y de los regionales que haya, en el orden de GAMES."""
    r = man["region"]
    where = [(a, v) for a, v in r["candidates"] if any(s[v][a] != present[0][v][a] for s in present)]
    runs = []
    for a, _ in where:
        if runs and a - (runs[-1][0] + runs[-1][1]) <= GAP:
            runs[-1][1] = a + 1 - runs[-1][0]
        else:
            runs.append([a, 1])
    view = dict(where)
    blob = b"BCRG0001" + struct.pack(">I", len(present)) + bytes(s[0][REGION_AT] for s in present).ljust(4, b"\0") + struct.pack(">I", len(runs))
    blob += b"".join(struct.pack(">II", *x) for x in runs)
    for s in present:
        for a, count in runs:
            for k in range(a, a + count):
                if k in view:
                    blob += bytes([s[view[k]][k]])
                else:
                    kind, value = r["image"][str(k)]
                    blob += bytes([value if kind == 0 else present[0][kind - 1][k]])
    assert len(blob) <= SECTOR
    return blob.ljust(SECTOR, b"\0")


def pack_plain(p: dict, pool: bytes, src: patch_packs.Sources) -> bytes:
    f = [pool[at:at + size] for at, size in p["f"]]
    undo = lambda b: (np.cumsum(np.frombuffer(b, ">u4").astype(np.int64)) & 0xffffffff).tolist()   # las diferencias van módulo 2^32
    codes = patch_packs.stored_codes(f[1])
    entry = dict(tables=f[0], objects=f[1], cells=undo(f[2]), chars2=undo(f[3]), chars3=undo(f[4]), pinned=undo(f[5]),
                 store=[(n, codes[n]) for n in np.frombuffer(f[6], ">u2").tolist()])
    return patch_packs.plain(entry, src)


def fill_packs(iso: bytearray, man: dict, aux, src: patch_packs.Sources, squash, jobs: int) -> None:
    pool = aux("packs_pool")

    def one(job):
        base, p = job
        data = pack_plain(p, pool, src)
        cuts = np.cumsum([0] + p["sizes"]).tolist()
        packed = squash(p["sector"] + base // SECTOR, [data[cuts[i]:cuts[i + 1]] for i in range(7)])
        if len(packed) != p["packed"]:
            sys.exit(f"un paquete de gráficos no mide comprimido lo que dice su cabecera (sector {p['sector']})")
        return base + p["sector"] * SECTOR + patch_packs.HEAD, packed

    jobs_list = [(f["at"], p) for f in man["packs"]["files"] for p in f["packs"]]
    with concurrent.futures.ThreadPoolExecutor(jobs) as workers:
        for at, packed in workers.map(one, jobs_list):
            iso[at:at + len(packed)] = packed


def fill_sound(iso: bytearray, man: dict, render) -> None:
    """render(sonido) -> la salida de un canal de la placa para ese sonido (enteros)."""
    made = {}
    for f in man["sound"]["files"]:
        for at, n in f["spots"]:
            if n not in made:
                op = man["sound"]["clips"][n]
                made[n] = sound_exact.clip(render(op["sonido"]), op)
            iso[f["at"] + at:f["at"] + at + len(made[n])] = made[n]
        if crc(iso[f["at"]:f["at"] + f["size"]]) != f["crc32"]:
            sys.exit(f"{f['name']}: no sale el del disco")


# ================= el parche =================

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", type=pathlib.Path, default=ROOT / "work" / "saturn" / "jugar-menu-v25")
    ap.add_argument("--title", default="Battle Circuit (v1.0.0)")
    ap.add_argument("--zips", type=pathlib.Path, default=ROOT / "roms")
    ap.add_argument("--image", type=pathlib.Path, default=ROOT / "work" / "saturn" / "image")
    ap.add_argument("--sound", type=pathlib.Path, default=ROOT / "work" / "saturn" / "sonido")
    ap.add_argument("--sound-japan", type=pathlib.Path, default=ROOT / "work" / "saturn" / "sonido-japon")
    ap.add_argument("--music", type=pathlib.Path, default=ROOT / "work" / "saturn" / "musica")
    ap.add_argument("--board", type=pathlib.Path, default=ROOT / "work" / "parche" / "sonido")
    ap.add_argument("--out", type=pathlib.Path, default=ROOT / "work" / "parche" / "battle-circuit-saturn-v1.0.0.patch")
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--jobs", type=int, default=8)
    a = ap.parse_args(argv)
    build = a.build.resolve()
    iso = (build / f"{build.name}.iso").read_bytes()
    files = {name: (sector * SECTOR, size) for name, sector, size in release_disc.files_of(iso)}
    sets = rom_sets.read(a.zips)
    if not all(rom_sets.has(sets, g) for g in GAMES):
        sys.exit("para hacer el parche hacen falta los tres juegos (batcir, batcira, batcirj)")
    views = {g: rom_sets.program(sets, g) for g in GAMES}
    data, code = (np.frombuffer(v, np.uint8) for v in views["batcir"])
    n = len(data)
    skeleton = bytearray(iso)
    aux_parts: dict[str, bytes] = {}
    roms = {}
    for g in GAMES:
        roms[g] = [dict(name=name, crc32=c, size=len(sets[c])) for name, c in rom_sets.SETS[g]["program"] + [rom_sets.SETS[g]["key"]]]
    for group, entries in rom_sets.COMMON.items():
        roms[group] = [dict(name=name, crc32=c, size=len(sets[c])) for name, c in entries]
    man = dict(format=1, title=a.title, iso_size=len(iso), roms=roms, files={k: list(v) for k, v in files.items()})

    # ---- BC.ROM
    at, size = files["BC.ROM"]
    rom = np.frombuffer(iso[at:at + size], np.uint8)
    if iso[at:at + 8] != b"BCROM005":
        sys.exit("BC.ROM no es BCROM005")
    blob_size, fix_size, two_count = struct.unpack_from(">III", iso, at + 16)
    two = list(iso[at + 28:at + 28 + two_count])
    packed_size, in_place = struct.unpack_from(">II", iso, at + 48)
    place = struct.unpack_from(f">{blob_size // PAGE}I", iso, at + 56)
    segments = [(at + 8, 8, 0)] + [(at + SECTOR + place[q], PAGE, q * PAGE) for q in range(len(place))]
    segments += [(at + SECTOR + packed_size + i * PAGE, PAGE, page << 16) for i, page in enumerate(two)]
    fix = at + SECTOR + packed_size + len(two) * PAGE
    while struct.unpack_from(">I", iso, fix)[0] != 0xffffffff:
        base, count = struct.unpack_from(">II", iso, fix)
        segments.append((fix + 8, count, base))
        fix += 8 + count
    masks, by_view = [], [0, 0, 0]
    for where, count, address in segments:
        part = np.frombuffer(iso[where:where + count], np.uint8)
        m = np.where(part == data[address:address + count], 1, np.where(part == code[address:address + count], 2, 0)).astype(np.uint8)
        masks.append(m)
        zero = np.frombuffer(skeleton[where:where + count], np.uint8).copy()
        zero[m != 0] = 0
        skeleton[where:where + count] = zero.tobytes()
        for v in range(3):
            by_view[v] += int((m == v).sum())
    aux_parts["rom_mask"] = np.concatenate(masks).tobytes()
    man["rom"] = dict(segments=[list(s) for s in segments])
    print(f"BC.ROM: {len(segments)} tramos; bytes de la vista de datos {by_view[1]}, de la de código {by_view[2]}, nuestros {by_view[0]}")

    # ---- REGION.BIN
    seen = np.load(a.image / "vistas.npz")
    as_data, as_code = (np.unpackbits(seen[k])[:n].astype(bool) for k in ("datos", "codigo"))
    every = [tuple(np.frombuffer(v, np.uint8) for v in views[g]) for g in GAMES]
    differ = [np.any([s[v] != every[0][v] for s in every], axis=0) for v in (0, 1)]
    cand_data, cand_code = as_data & differ[0], as_code & differ[1]
    cand_data[REGION_AT] = False
    if (cand_data & cand_code).any():
        sys.exit("un byte que cambia de una región a otra se lee por las dos vistas")
    candidates = sorted([(int(x), 0) for x in np.flatnonzero(cand_data)] + [(int(x), 1) for x in np.flatnonzero(cand_code)])
    image = np.fromfile(a.image / "program.bin", np.uint8)
    near = {}
    for x, _ in candidates:
        for k in range(max(0, x - GAP - 1), min(n, x + GAP + 2)):
            near[str(k)] = [1, 0] if image[k] == data[k] else [2, 0] if image[k] == code[k] else [0, int(image[k])]
    man["region"] = dict(at=files["REGION.BIN"][0], candidates=[list(c) for c in candidates], image=near)
    at, size = files["REGION.BIN"]
    skeleton[at:at + size] = bytes(size)
    print(f"REGION.BIN: {len(candidates)} bytes que cambian de una región a otra")

    # ---- los paquetes de gráficos
    lim = gfx_packs.limits()
    src = patch_packs.Sources(patch_packs.converted(rom_sets.graphics(sets)), lim)
    pool, pooled, packs = bytearray(), {}, []
    for name in ("PACKS.BIN", "PACKSJ.BIN"):
        at, size = files[name]
        entries = patch_packs.recipe(iso[at:at + size], src)
        listed = []
        for e in entries:
            f = []
            for field in patch_packs.FIELDS:
                b = patch_packs.fields(e)[field]
                if b not in pooled:
                    pooled[b] = len(pool)
                    pool += b
                f.append([pooled[b], len(b)])
            where, room = patch_packs.body_at(e)
            skeleton[at + where:at + where + room] = bytes(room)
            listed.append(dict(sector=e["sector"], sectors=e["sectors"], packed=e["packed"], sizes=e["sizes"], f=f))
        packs.append(dict(name=name, at=at, size=size, crc32=crc(iso[at:at + size]), packs=listed))
        print(f"{name}: {len(entries)} paquetes")
    aux_parts["packs_pool"] = bytes(pool)
    man["packs"] = dict(files=packs, shop=patch_packs.shop_recipe(src), font1=patch_packs.FONT1, drawn=lim["BCE_DRAWN"])

    # ---- el sonido
    board = {d["sonido"]: d for d in json.loads((a.board / "placa.json").read_text(encoding="utf-8"))["sonidos"]}
    clips, number, sound_files, renders = [], {}, [], {}
    for name, folder in (("SOUND.BIN", a.sound), ("SOUNDJ.BIN", a.sound_japan)):
        at, size = files[name]
        recipe = json.loads((folder / "receta.json").read_text(encoding="utf-8"))
        if hashlib.sha256(iso[at:at + size]).hexdigest() != recipe["sha256"]:
            sys.exit(f"{name} del disco no es el de {folder} (tools/sound_packs.py --board)")
        spots = []
        for where, i in recipe["sitios"]:
            op = recipe["muestras"][i]
            key = json.dumps(op, sort_keys=True)
            if key not in number:
                number[key] = len(clips)
                clips.append(op)
                renders[str(op["sonido"])] = dict(packet=board[op["sonido"]]["paquete"], seconds=board[op["sonido"]]["segundos"])
            count = op["count"] + (op["count"] & 1)
            skeleton[at + where:at + where + count] = bytes(count)
            spots.append([where, number[key]])
        sound_files.append(dict(name=name, at=at, size=size, crc32=crc(iso[at:at + size]), spots=spots))
    proto = sound_exact.prototype()
    aux_parts["clip_filter"] = proto.astype("<i2").tobytes()
    man["sound"] = dict(files=sound_files, clips=clips, renders=renders, boot_seconds=sound_board_run.BOOT,
                        zeros=sound_exact.ZEROS, per_zero=sound_exact.PER_ZERO, cut=[sound_exact.cut_of(w) for w in sorted({c["word"] for c in clips})],
                        words=sorted({c["word"] for c in clips}))
    print(f"sonido: {len(clips)} muestras de {len(renders)} sonidos")

    # ---- la música
    music = json.loads((a.music / "musica.json").read_text(encoding="utf-8"))
    if music["resumen"].get("hechas_por") != "tools/sound_tracks.py":
        sys.exit(f"las pistas de {a.music} no son las del modelo de la placa (tools/sound_tracks.py)")
    out = {}
    tracks = []
    for t in music["pistas"]:
        raw = (a.music / f"pista{t['pista']:02d}.raw").read_bytes()
        if hashlib.sha256(raw).hexdigest() != t["sha256"]:
            sys.exit(f"la pista {t['pista']} no es la de musica.json")
        out[f"Track {t['pista']:02d}"] = dict(size=len(raw), crc32=crc(raw))
        tracks.append(dict(track=t["pista"], orders=[[o["orden"], o["a_los_s"]] for o in t["ordenes"]], board_seconds=t["placa_s"],
                           frames=t["muestras"], fade=t["fundido"], pregap=t["silencio_previo_sectores"]))
    aux_parts["track_filter"] = (a.music / "filtro-44100.bin").read_bytes()
    aux_parts["knee"] = sound_exact.knee().astype("<i2").tobytes()
    man["tracks"] = dict(list=tracks, gain=sound_exact.GAIN, knee=sound_exact.KNEE, knee_step=sound_exact.KNEE_STEP,
                         boot_seconds=sound_board_run.BOOT)

    # ---- el programa de Saturn, combinado con la secuencia
    man["masked"] = [list(files[name]) for name in MASKED]
    fill_masked(skeleton, man, views["batcir"][1])

    # ---- lo que tiene que salir: la pista de datos de cada combinación y las de música
    region_at = files["REGION.BIN"][0]
    sectors = np.frombuffer(iso, np.uint8).reshape(-1, SECTOR)
    raw = np.concatenate([release_disc.encode(first, sectors[first:first + 4096]) for first in range(0, len(sectors), 4096)])
    out["Track 01"] = {}
    regions = {}
    for combo in COMBOS:
        present = [views["batcir"]] + [views[g] for g, letter in (("batcira", "a"), ("batcirj", "j")) if letter in combo]
        regions[combo] = region_file(man, present)
        lba = region_at // SECTOR
        raw[lba] = release_disc.encode(lba, np.frombuffer(regions[combo], np.uint8).reshape(1, SECTOR))[0]
        out["Track 01"][combo] = dict(size=raw.size, crc32=crc(raw.tobytes()))
    if regions["aj"] != iso[region_at:region_at + SECTOR]:
        sys.exit("REGION.BIN del disco no sale de la receta")
    man["out"] = out

    # ---- el archivo
    body = bytearray(skeleton)
    man["aux"] = {}
    for name, part in aux_parts.items():
        man["aux"][name] = [len(body), len(part)]
        body += part
    head = json.dumps(man, separators=(",", ":")).encode("utf-8")
    packer = zlib.compressobj(9, zlib.DEFLATED, -15)
    packed = packer.compress(bytes(body)) + packer.flush()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_bytes(b"BCSP" + struct.pack("<I", len(head)) + head + packed)
    print(f"{a.out.name}: {a.out.stat().st_size} bytes (índice {len(head)}, cuerpo {len(body)} -> {len(packed)})")

    # ---- la comprobación: del parche y los zips, el disco
    blob = a.out.read_bytes()
    count = struct.unpack_from("<I", blob, 4)[0]
    man2 = json.loads(blob[8:8 + count])
    body2 = zlib.decompress(blob[8 + count:], -15)
    aux = lambda name: body2[man2["aux"][name][0]:man2["aux"][name][0] + man2["aux"][name][1]]
    again = bytearray(body2[:man2["iso_size"]])
    fill_masked(again, man2, views["batcir"][1])
    fill_rom(again, man2, aux, *views["batcir"])
    at = man2["region"]["at"]
    again[at:at + SECTOR] = region_file(man2, [views[g] for g in GAMES])
    if a.quick:
        for name in ("PACKS.BIN", "PACKSJ.BIN", "SOUND.BIN", "SOUNDJ.BIN"):
            at, size = files[name]
            again[at:at + size] = iso[at:at + size]
    else:
        exe = gfx_packs.packer()
        work = ROOT / "work" / "parche" / "comprobacion"
        (work / "mono").mkdir(parents=True, exist_ok=True)
        fill_packs(again, man2, aux, src, lambda key, parts: gfx_packs.squash(exe, work, key, parts), a.jobs)
        board_files = sound_board_run.board(a.board, a.zips)

        def render(k: int) -> np.ndarray:
            r = man2["sound"]["renders"][str(k)]
            path = work / "mono" / f"{k:03d}.i32"
            sound_board_run.run(board_files, bytes.fromhex(r["packet"]), r["seconds"], mono=path)
            return np.fromfile(path, dtype="<i4").astype(np.int64)

        with concurrent.futures.ThreadPoolExecutor(a.jobs) as workers:
            rendered = dict(zip(man2["sound"]["renders"], workers.map(render, [int(k) for k in man2["sound"]["renders"]])))
        fill_sound(again, man2, lambda k: rendered[str(k)])
    if bytes(again) != iso:
        bad = np.flatnonzero(np.frombuffer(bytes(again), np.uint8) != np.frombuffer(iso, np.uint8))
        where = [name for name, (at, size) in files.items() if ((bad >= at) & (bad < at + size)).any()]
        sys.exit(f"LA COMPROBACIÓN FALLA: {len(bad)} bytes distintos, el primero en {int(bad[0]):x}; archivos: {where}")
    print("comprobación: del parche y los zips sale el .iso, byte a byte" + (" (gráficos y sonido, sin rehacer)" if a.quick else ""))
    # REGION.BIN de las otras combinaciones, contra tools/region_file.py
    import region_file as region_tool
    for combo in COMBOS:
        folders = [f"work/dumps/{g}" for g, letter in (("batcira", "a"), ("batcirj", "j")) if letter in combo]
        target = ROOT / "work" / "parche" / "regiones" / f"REGION-{combo or 'sola'}.BIN"
        region_tool.main(["--sets", ",".join(folders), "--image", str(a.image), "--out", str(target)])
        if target.read_bytes() != regions[combo]:
            sys.exit(f"REGION.BIN de la combinación '{combo}' no es el de tools/region_file.py")
    print("comprobación: REGION.BIN de las cuatro combinaciones es el de tools/region_file.py")

    # ---- lo que queda sin cero, ¿lleva algo de las ROM?
    def windows(b: np.ndarray, step: int) -> tuple:
        """Un número de 64 bits por cada ventana de 16 bytes que empieza cada step, y cuáles no son relleno."""
        count = (len(b) - 16) // step + 1
        idx = np.arange(count, dtype=np.int64) * step
        w = np.lib.stride_tricks.sliding_window_view(b, 16)[::step][:count]
        lo, hi = w[:, :8].copy().view("<u8").reshape(-1), w[:, 8:].copy().view("<u8").reshape(-1)
        rich = (np.diff(np.sort(w, axis=1), axis=1) != 0).sum(axis=1) >= 6
        return lo * np.uint64(0x9E3779B97F4A7C15) ^ hi, rich, idx

    sources = [data, code, np.frombuffer(rom_sets.graphics(sets), np.uint8), src.G, np.frombuffer(rom_sets.samples(sets), np.uint8),
               np.frombuffer(rom_sets.sound_program(sets), np.uint8)]
    known = []
    for s in sources:
        h, rich, _ = windows(s, 4)
        known.append(h[rich])
    known = np.unique(np.concatenate(known))
    left = np.frombuffer(bytes(skeleton), np.uint8)
    hits = 0
    for first in range(0, len(left), 1 << 22):
        part = left[first:first + (1 << 22) + 15]
        if len(part) < 16 or not part.any():
            continue
        h, rich, idx = windows(part, 1)
        found = idx[rich & np.isin(h, known)]
        found = found[first + found >= 16 * SECTOR]      # el arranque (IP.BIN) es de Sega y de libyaul: su «ALL RIGHTS RESERVED»
        hits += len(found)                              # está también, letra por letra, en el programa del juego
        for x in found[:3].tolist():
            where = next((name for name, (at, size) in files.items() if at <= first + x < at + size), "fuera de los archivos")
            print(f"  tramo de las ROM en {first + x:x} ({where})")
    print(f"tramos de 16 bytes de las ROM en lo que lleva el parche: {hits}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
