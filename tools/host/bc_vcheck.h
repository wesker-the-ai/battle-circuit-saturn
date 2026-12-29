/* La imagen que dará Saturn contra la de la placa, en la ejecución libre del PC (tools/host/bc_vcheck.c).
 * Todo lo que se le pasa es memoria de la máquina en ese momento: no lleva ningún dato del juego. */
#ifndef BC_VCHECK_H
#define BC_VCHECK_H
#include <stdio.h>
/* gfx_path: la región de gráficos (work/dumps/batcir/gfx.bin). check_every: se compara una imagen de cada tantas
 * (las casillas se cuentan en todas). ppm_dir: si no es 0, carpeta donde dejar las primeras imágenes distintas.
 * show: si no es 0, números de interrupción separados por comas cuya imagen de Saturn se guarda en ppm_dir (es la
 * que tiene que dar la consola en esa interrupción). packs: si no es 0, el archivo de paquetes de gráficos
 * (PACKS.BIN): la comprobación pasa a ser la de la memoria de vídeo, con la misma fuente que la consola
 * (runtime/bc_screen.h), y al cerrar deja en ppm_dir final-saturn.ppm, lo que queda en pantalla al parar.
 * store0 y store1: con packs, los bytes de los dos tramos del almacén de casillas de objeto de la consola que se
 * quiere imitar (lo que queda de su RAM baja, múltiplo de 4, y lo que queda de su cartucho: build.json).
 * packs_japan: si no es 0, el otro archivo de paquetes, el de los textos en japonés (vcheck_set).
 * Devuelve 0, -1 si no puede leer los gráficos, -2 si no puede leer los paquetes o -3 si el almacén no vale. */
int vcheck_open(const char *gfx_path, unsigned check_every, const char *ppm_dir, const char *show, const char *packs,
                const char *packs_japan, unsigned store0, unsigned store1);
/* Qué archivo de paquetes toca: 1, el japonés (si se ha dado); 0, el otro. Se cambia cuando el juego vuelve a verse.
 * Devuelve el que está abierto. */
unsigned vcheck_set(unsigned japanese);
/* Los rótulos de las cargas de gráficos, como en la consola (runtime/bc_scene.h, bc_sign). vcheck_ram: la RAM del juego
 * (FF0000), que hace falta para saber cuál toca; sin ella no se cuentan. vcheck_signs: cuántas veces ha salido NOW LOADING
 * (0) o PLEASE WAIT (1). vcheck_load_log: una línea por carga (interrupción, "graficos", la escena, la que había, si lo que se
 * ve no cambia y el rótulo). */
void vcheck_ram(const unsigned char *ram);
unsigned vcheck_signs(unsigned wait);
unsigned vcheck_squash(unsigned what);  /* el letrero encogido (runtime/bc_screen.h, BCS_SQUASH): 0, imágenes; 1 y 2, la primera y la última interrupción */
void vcheck_load_log(FILE *to);
/* El juego ha escrito la base de la paleta: la placa la copia. io: los 0x200 bytes de 804000. */
void vcheck_palette(const unsigned char *gfxram, const unsigned char *io);
/* En cada interrupción, antes de que corra su rutina. shown: el banco de objetos que se ve. scene: la clave de la
 * escena que tiene el juego (runtime/bc_scene.h, bc_scene_key), para el censo de casillas y para los paquetes. who: los
 * personajes que juegan (bc_who), para saber qué paquetes hacen falta. */
void vcheck_frame(unsigned irq, const unsigned char *gfxram, const unsigned char *io, const unsigned char *shown,
                  const unsigned char *objout, unsigned scene, unsigned who);
/* Para empezar a mirar a media partida: se llama en la interrupción anterior a la primera que se mira, con lo
 * mismo que vcheck_frame. Sin paquetes deja apuntada la lista de objetos del borrado, como hace vcheck_frame al
 * acabar. Con paquetes carga además el de la escena y escribe la pantalla, para que la primera imagen que se mira
 * tenga debajo lo que tendría en la consola. Ni compara ni cuenta esa imagen. */
void vcheck_latch(unsigned irq, const unsigned char *gfxram, const unsigned char *io, const unsigned char *shown,
                  const unsigned char *objout, unsigned scene, unsigned who);
/* El menú de la versión de Saturn (runtime/bc_front.h), solo con paquetes. Se llama antes de cada vcheck_frame: grid,
 * la rejilla del menú (0: no hay), qué se ve del juego (0, el juego; 1, la última imagen, quieta; 2, nada) y si va
 * oscurecido. Con la rejilla puesta o el juego sin verse no se compara nada con la placa: solo se guardan las imágenes
 * que se pidan. vcheck_again: el juego se ha reiniciado (runtime/bc_scene.h, bc_scene_again). */
void vcheck_front(const unsigned short *grid, unsigned cover, unsigned dim);
void vcheck_again(void);
/* De las imágenes de show, además, cada una por partes: los fondos, los objetos y los colores (tools/frame_check.py). */
void vcheck_parts(void);
void vcheck_by_who(void);                    /* sin paquetes: el censo, por escena y por quién juega (la clave, who << 16 | scene) */
void vcheck_skip(unsigned n);                /* una de cada n listas de objetos, a voleo, no se manda, y la siguiente va en su sitio */
/* Sin paquetes: un apunte por imagen mirada, en el orden de la máquina: u32 interrupción, u16 escena, u16 casillas
 * de objeto en la lista, u16 casillas de objeto distintas, u16 casillas distintas del fondo 1. Devuelve 0 o -1. */
int vcheck_log(const char *path);
/* tiles_path: si no es 0, el censo de casillas por escena. summary: una línea JSON. */
void vcheck_close(const char *tiles_path, FILE *summary);
#endif
