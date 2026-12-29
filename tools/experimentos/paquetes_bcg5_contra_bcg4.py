#!/usr/bin/env python3
"""Comprueba que los paquetes de gráficos comprimidos (BCG5, directorio BCGP0006) llevan exactamente lo mismo que
los de antes de comprimir (BCG4, directorio BCGP0005), escena por escena (fase 4, 23 de diciembre de 2026).

Es una prueba hecha una vez, al cambiar el formato: el archivo antiguo (work/saturn/gfx/PACKS-bcg4.BIN) salió de
las fuentes de antes y con las de ahora ya no se puede rehacer. Se guarda porque es una segunda lectura del
formato, escrita aparte a partir de su descripción (runtime/bc_unpack.h y tools/gfx_packs.py): el descompresor de
aquí no comparte código con el de la consola.

De cada paquete mira: la cabecera (los mismos números que el antiguo), la ventana, lo que ocupa el comprimido, la
suma, el relleno de detrás, los sectores, y que cada parte descomprimida (tablas de fondos, tabla de objetos,
fondos 1, 2 y 3, casillas fijas y almacén) sea byte a byte la sección antigua. La tabla de objetos va ahora en
diferencias de código: se deshacen antes de comparar.

uso: paquetes_bcg5_contra_bcg4.py NUEVO ANTIGUO
"""
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
SECTOR = 2048


def unpack(data, at, total, window):
    """Lo que sale del comprimido que empieza en at: (bytes, dónde acaba, la copia más lejana, testigos)."""
    out = bytearray()
    far = 0
    tokens = 0
    while len(out) < total:
        t = data[at]; at += 1
        n, m = t >> 4, t & 15
        if n == 15:
            n += data[at]; at += 1
        out += data[at:at + n]; at += n
        tokens += 1
        if len(out) >= total:
            break
        d = data[at]; at += 1
        if d & 0x80:
            off, length = d - 0x7f, m + 3
        else:
            off = (d << 8) | data[at]; at += 1
            length = m + 4
            if off == 0:
                assert m == 0, "testigo sin copia con M distinto de 0"
                continue
            assert off < window, f"distancia {off} con ventana {window}"
            far = max(far, off)
        if m == 15:
            length += data[at]; at += 1
        assert off <= len(out), "copia de antes del principio"
        start = len(out) - off
        if off >= length:
            out += out[start:start + length]
        else:
            for i in range(length):
                out.append(out[start + i])
    assert len(out) == total, (len(out), total)
    return bytes(out), at, far, tokens


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    new = open(sys.argv[1], "rb").read()
    old = open(sys.argv[2], "rb").read()
    sys.path.insert(0, str(ROOT / "tools"))
    import gfx_packs
    assert new[:8] == b"BCGP0006" and old[:8] == b"BCGP0005", (new[:8], old[:8])
    n_new, total_new = struct.unpack(">2I", new[8:16])
    n_old, total_old = struct.unpack(">2I", old[8:16])
    assert n_new == n_old, (n_new, n_old)
    assert total_new * SECTOR == len(new) and total_old * SECTOR == len(old)
    same = 0
    far_max = 0
    window = 0
    for i in range(n_new):
        key, first, sectors = struct.unpack(">3I", new[16 + 12 * i:28 + 12 * i])
        okey, ofirst, osectors = struct.unpack(">3I", old[16 + 12 * i:28 + 12 * i])
        assert key == okey
        p = new[first * SECTOR:(first + sectors) * SECTOR]
        o = old[ofirst * SECTOR:(ofirst + osectors) * SECTOR]
        assert p[:4] == b"BCG5" and o[:4] == b"BCG4"
        hk, n1, n2, c2, n3, c3, ns, nd, ne, nv = struct.unpack(">10I", p[4:44])
        cuts = struct.unpack(">4I", p[44:60])
        store, packed, total, window = struct.unpack(">4I", p[60:76])
        assert not any(p[76:128]), "cabecera con algo detrás de la ventana"
        ok, on1, on2, oc2, on3, oc3, ons = struct.unpack(">7I", o[4:32])
        osec = struct.unpack(">7I", o[32:60])
        ocuts = struct.unpack(">4I", o[60:76])
        osum, ond, one, onv = struct.unpack(">4I", o[76:92])
        assert (hk, n1, n2, c2, n3, c3, ns, nd, ne, nv, cuts) == (ok, on1, on2, oc2, on3, oc3, ons, ond, one, onv, ocuts) and hk == key
        sizes = [4 * n1 + 4 * n2 + ((2 * n3 + 3) & ~3) + 8 * n3, 4 * ns, 32 * n1, 128 * c2, 128 * c3, 128 * nd, store]
        plain, end, far, tokens = unpack(p, 128, sum(sizes), window)
        far_max = max(far_max, far)
        assert end - 128 == packed, (end - 128, packed)
        assert len(p) - end >= 275 and not any(p[end:]), "relleno"
        assert sectors == (128 + packed + 275 + SECTOR - 1) // SECTOR, "sectores de más"
        assert gfx_packs.word_sum(p[128:]) == total, "suma"
        # las secciones antiguas: almacén, tablas, tabla de objetos, fondo 1, fondo 2, fondo 3, fijas
        at = SECTOR
        olds = []
        for s in osec:
            olds.append(o[at:at + s * SECTOR]); at += s * SECTOR
        assert at == len(o)
        order = [olds[1], olds[2], olds[3], olds[4], olds[5], olds[6], olds[0]]
        at = 0
        for part, (size, was) in enumerate(zip(sizes, order)):
            assert len(was) == (size + SECTOR - 1) // SECTOR * SECTOR, (hex(key), part, len(was), size)
            now = plain[at:at + size]
            if part == 1:                       # la tabla de objetos va ahora en diferencias de código
                code = 0
                back = []
                for e in struct.unpack(f">{ns}I", now):
                    assert not e & 0x3ffe0000, "bits de más en la tabla de objetos"
                    code += e & 0x1ffff
                    back.append((e & 0xc0000000) | code)
                now = struct.pack(f">{ns}I", *back)
            assert now == was[:size], (hex(key), part)
            assert not any(was[size:]), (hex(key), part, "relleno antiguo")
            at += size
        same += 1
    print(f"{same} de {n_new} paquetes: lo mismo que los antiguos; ventana {window}, la copia más lejana {far_max}")


if __name__ == "__main__":
    main()
