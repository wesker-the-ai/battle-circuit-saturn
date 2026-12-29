"""Que una captura de la consola emulada no esté en negro donde el PC pinta algo.

uso: lit_check.py IMAGEN_DEL_PC.ppm CAPTURA.ppm [CAPTURA.ppm ...]

Cuenta los puntos con color de la imagen del PC (tools/menu_check.py --pictures, NOMBRE/final-saturn.ppm) y los de cada
captura (tools/menu_run.py --shots). Pasa si cada captura tiene al menos el 90 % de los del PC. Hace falta porque las
pruebas comparan memorias y sumas, no lo que sale por pantalla: hasta la v0.4.6 la escena de la presentación que es toda
de objetos salía en negro en los dos emuladores y en la consola sin que nada fallara.
"""
import sys


def lit(path):
    data = open(path, "rb").read()
    parts = data.split(None, 4)
    width, height = int(parts[1]), int(parts[2])
    px = data[-width * height * 3:]
    return sum(1 for i in range(0, len(px), 3) if px[i] | px[i + 1] | px[i + 2]), width * height


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    want, total = lit(sys.argv[1])
    print(f"PC: {want} puntos con color de {total}")
    bad = want * 10 < total          # la referencia tiene que pintar algo
    for path in sys.argv[2:]:
        have, _ = lit(path)
        ok = have * 10 >= want * 9
        bad |= not ok
        print(("pasa  " if ok else "FALLA ") + f"{path}: {have} puntos con color")
    print("FALLA" if bad else "PASA")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
