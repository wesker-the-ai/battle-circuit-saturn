/* La RAM de vídeo de la placa (900000-92FFFF) por bancos de 16 KiB: los que usa Battle Circuit y los que no (fase 4).
 *
 *   904000  fondo 1                         91C000  paleta y tabla de líneas
 *   90C000  fondo 2, y 910000 el otro       92C000  una tabla que se descomprime al arrancar
 *   914000  fondo 3, y 918000 el otro
 *
 * A los otros cinco (900000, 908000, 920000, 924000 y 928000) solo los toca la prueba de memoria del arranque, que
 * mira cada palabra y la deja como estaba (rutina 9E0; el censo de escrituras, tools/host/bc_free.c --gfx-census). La
 * consola pone ahí otras cosas: detrás de cada mapa grande, lo que hay escrito de él en la pantalla (saturn/bc_main.c).
 * El PC protege esos bancos en cuanto llega la primera interrupción, así que una ejecución que allí termina no los
 * lee ni los escribe. */
#ifndef BC_GFXRAM_H
#define BC_GFXRAM_H
#define BCG_BANK_COUNT 12u
#define BCG_BANK 0x4000u
#define BCG_USED(bank) ((0x08fau>>(bank))&1u)   /* bank: (dirección - 900000) >> 14; a partir del 12 no hay memoria */
/* Un banco de ceros en la suma de runtime/bc_machine.h: 16777619 elevado a las 4.096 palabras que tiene. Así la suma de
 * toda la RAM de vídeo es la misma leyendo esos bancos o sin leerlos. */
#define BCG_ZEROS 0x8cfa4001u
#endif
