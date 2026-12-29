/* La pantalla de Saturn de Battle Circuit: lo que se escribe en la memoria de VDP2 y de VDP1 (fase 4).
 *
 * Una sola fuente para la consola (saturn/bc_main.c, con BC_VIDEO) y para el comprobador del PC
 * (tools/host/bc_vcheck.c), que la pasa sobre una memoria de vídeo de mentira, dibuja con ella como dibujan VDP1 y
 * VDP2 y compara el resultado con la imagen de la placa. Aquí está todo lo que se puede equivocar sin tocar el
 * aparato: dónde va cada cosa, qué nombre de patrón corresponde a cada casilla, las órdenes de VDP1, la paleta.
 * La consola añade solo los registros (con libyaul), la carga del disco y el momento de cada escritura.
 *
 * REPARTO DE VDP2 (512 KiB en cuatro bancos; los accesos por banco son los de bcs_cycles):
 *   A0  00000  nombres del fondo 1 (NBG2, casillas de 8x8, un plano de 64x64)            16 KiB
 *       04000  nombres del fondo 3 (NBG1, caracteres de 16x16, plano de 64x64)           16 KiB
 *       08000  casillas del fondo 1 (la primera, en blanco)                              64 KiB
 *       18000  nombres del rótulo de las cargas (NBG2, en lugar de los del fondo 1)      16 KiB
 *   A1  20000  nombres del fondo 2 (NBG0, caracteres de 16x16, plano de 64x64)           16 KiB
 *       24000  caracteres del fondo 2 (el primero, en blanco)                           111 KiB
 *       3FC00  tabla de desplazamiento por líneas del fondo 2 (224 líneas)
 *   B0  40000  caracteres del fondo 3 (el primero, en blanco), hasta 7FF80               256 KiB
 *   B1  7FFFE  color del fondo de la pantalla
 * El fondo 3 de la placa (casillas de 32x32, 2048 puntos de lado) va como cuatro caracteres de 16x16 por casilla
 * en un plano de 1024 puntos que da la vuelta: solo se escribe la ventana que se ve (bcv_cells).
 * Nombres de patrón de dos palabras: giros, paleta de 7 bits (página de la placa * 32 + paleta) y carácter.
 *
 * REPARTO DE VDP1 (512 KiB):
 *   00000  orden 0: recorte a la pantalla y salto a la lista en uso
 *   00020  lista A y, detrás, lista B: coordenadas locales, BCS_LIST_TILES sitios de casilla y final. Las
 *          casillas se ponen de atrás adelante, pegadas al final, y la orden de coordenadas salta a la primera
 *   0B500  casillas de objeto de 16x16 (128 bytes cada una), BCS_SPRITES: las fijas y, detrás, la caché
 * Cada casilla de objeto es un sprite normal de 16 colores en modo de banco de color: el punto que queda en la
 * memoria de imagen es prioridad de la placa (3 bits altos), paleta (5 bits) y color (4 bits). VDP2 lo lee como
 * sprite de tipo 1: sus ocho registros de prioridad dan a cada prioridad de la placa el número que toca en esa
 * imagen (bcs_regs), y el color sale de la memoria de color 0 a 511.
 * La lista se escribe en la que no se usa y se enlaza al acabar: VDP1 la dibuja en la imagen siguiente, que es
 * el retraso de una imagen que los objetos llevan también en la placa.
 *
 * CUÁNDO. Lo que cambia la imagen de los fondos entra todo a la vez, en el borrado vertical: los nombres de patrón
 * y la tabla de líneas se apuntan (bcs_frame), bcs_ready dice que la imagen está entera y bcs_flush los escribe; la
 * consola lo llama en el borrado, con los registros y el color. Mientras se prepara una imagen la anterior puede seguir
 * esperando: el borrado escribe las enteras y no toca lo de la que está a medias. Las órdenes de VDP1 se componen en
 * memoria normal (bcs_objects_put) y después pasan de una vez, con las casillas que les falten, a la lista que VDP1 no
 * está leyendo (bcs_objects_run): en la consola, por DMA (BCS_VRAM1_PUT).
 *
 * LO QUE CUESTA. En la consola la RAM baja es lenta y lo que no está en la caché del SH-2 se paga por líneas de 16
 * bytes. Por eso lo que se repasa en cada imagen (lo escrito en cada casilla de los planos, la copia de la paleta)
 * va aparte, en BcScreenHot y en shadow1 y shadow2, que la consola pone en la RAM alta, y guardado en el mismo orden
 * que la memoria de la placa: se compara de corrido, cuatro bytes de una vez (BCS_SAME).
 *
 * COLOR. Memoria de color en modo 1 (2.048 colores de 5 bits por canal): la misma posición que en la paleta de
 * la placa (página 0 objetos, 1 a 3 fondos), con el color 0 y el 15 de cada paleta cambiados (BCV_CRAM).
 *
 * PAQUETES DE GRÁFICOS (tools/gfx_packs.py -> PACKS.BIN). Uno por escena (nivel y zona) y nueve para la demostración,
 * que lleva los suyos (runtime/bc_scene.h dice cuál toca): las casillas que el censo ha visto en ella, ya en el
 * formato de Saturn, y las tablas para encontrarlas. Si una casilla no está, se pinta en blanco y se cuenta (miss_bg,
 * miss_spr). Las casillas de objeto que no pintan nada (relleno de los bloques) van marcadas en la tabla y ni se
 * mandan a VDP1 ni cuentan como falta. En el disco van comprimidos (runtime/bc_unpack.h) y se leen de un tirón: la
 * carga (bcs_pack_feed) es la misma en la consola y en el PC. Algunos se leen por adelantado y esperan en memoria
 * (bcs_held).
 *
 * CASILLAS DE OBJETO. Las más vistas de la escena son fijas: se cargan en VDP1 con el paquete (BCS_PINNED). Las
 * siguientes van al almacén (BcsStore): memoria de la consola donde esperan comprimidas, y de donde suben a los
 * sitios de caché de VDP1 (BCS_CACHE) cuando salen en pantalla. El almacén son tramos de memoria que da quien
 * incluye esto (en la consola, lo que queda de la RAM baja y lo que queda del cartucho); el paquete trae las
 * casillas por orden de más a menos vistas y se guardan las que caben.
 *
 * POR PARTES. Las casillas de los cinco personajes no caben a la vez en la memoria, así que cada escena de juego está dos veces
 * en PACKS.BIN. Por partes: la de la escena (BCS_KEY_PART), sin las casillas de ninguno, y aparte la de cada personaje
 * (BCS_KEY_FIGHTER), con las suyas de todo el juego. Con uno o dos en juego se cargan la de la escena y las de esos dos: caben
 * todas, y al cambiar de escena los personajes siguen en memoria y solo hay que leer la otra. Con tres es igual, pero la parte de
 * cada uno es la recortada (BCS_KEY_SHORT): solo lo suyo que más se ve. Y entera, para cuatro, que ni recortados caben así: lleva
 * apuntado de quién es cada casilla, y al cargarla se saltan las del que no juega; de las demás se quedan las más vistas en esa
 * escena. Quién decide cuál toca: runtime/bc_scene.h (bc_need).
 *
 * LOS TEXTOS. El fondo 1 lleva los marcadores y los rótulos, y la placa los pega a los bordes de sus 384 puntos: en el plano
 * se recolocan para que se vean enteros (bcs_text, con la regla de runtime/bc_fit.h). La letra del juego (BCS_FONT1) va entera
 * en todos los paquetes, así que no puede faltar ninguna; las del rótulo de la tienda que hubo que hacer van con ella.
 *
 * LOS RÓTULOS DE LAS CARGAS, NOW LOADING y PLEASE WAIT, tienen su plano aparte (bcs_sign), con las letras del juego: mientras se
 * carga un paquete la consola enseña NBG2 con ese plano, desplazado para que se vea el que toca, y nada más: negro (o, si la
 * carga es de las de en medio de una escena y el rótulo es PLEASE WAIT, la imagen que había, quieta, debajo; NOW LOADING va
 * siempre sobre negro). Las letras no se mueven de sitio de un paquete a otro. En la primera carga aparece en cuanto llegan.
 *
 * EL MENÚ (runtime/bc_front.h) es una rejilla de 44 por 28 casillas que ocupa la pantalla en el sitio del fondo 1, por
 * delante de todo: sus letras son las del juego, y todos los paquetes las llevan. Debajo sigue viéndose el juego, tal
 * cual u oscurecido; si se está reiniciando, la última imagen que se vio (o nada).
 *
 * Quien incluye este archivo define antes u8, u16, u32 y, en la consola, BCS_VRAM como volatile. */
#ifndef BC_SCREEN_H
#define BC_SCREEN_H
#include "bc_video.h"
#include "bc_unpack.h"
#include "bc_fit.h"
#ifndef BCS_VRAM
#define BCS_VRAM
#endif
typedef BCS_VRAM u16 bcs_word;
/* Delante de lo que solo corre al cargar un paquete, una vez o unas pocas: la consola lo compila para que ocupe poco. */
#ifndef BCS_SELDOM
#define BCS_SELDOM
#endif
/* Y delante de lo que solo corre una vez, al preparar la pantalla (bcs_init): la consola lo pone donde menos estorba. */
#ifndef BCS_ONCE
#define BCS_ONCE BCS_SELDOM
#endif
/* Una casilla de objeto que sale en pantalla y no está cargada, o de un fondo (layer: 1 a 3; las del 1, código * 2 + columna
 * impar): se cuenta siempre, y el PC además apunta cuál es. */
#ifndef BCS_MISSED
#define BCS_MISSED(code) ((void)0)
#endif
#ifndef BCS_MISSED_BG
#define BCS_MISSED_BG(layer,code) ((void)0)
#endif
/* Dos palabras seguidas de la memoria de vídeo de una vez (p: la primera, en dirección múltiplo de 4). En la
 * consola es una sola escritura de 32 bits: al bus le cuesta lo mismo que una de 16. */
#ifndef BCS_LONG_STORE
#define BCS_LONG_STORE(p,v) ((p)[0]=(u16)((v)>>16),(p)[1]=(u16)(v))
#endif
/* BCS_VRAM1_PUT(vram1,to,from,bytes): bytes (múltiplo de 4) de palabras largas, desde from, a la memoria de VDP1 a
 * partir del byte to. En la consola, por DMA (saturn/bc_main.c). */
#ifndef BCS_VRAM1_PUT
#define BCS_VRAM1_PUT(vram1,to,from,bytes) do{bcs_word *t_=(vram1)+((to)>>1);const u32 *f_=(from);u32 n_=(bytes)>>2;\
    for(;n_;n_--,t_+=2,f_++)BCS_LONG_STORE(t_,*f_);}while(0)
#endif
/* BCS_SAME(p,was,n): cuántas de las n palabras largas de la memoria de la placa que hay desde p (múltiplo de 4) son
 * iguales, seguidas desde la primera, a las de was. En la consola, en ensamblador (saturn/bc_co.S). */
#ifndef BCS_SAME
static u32 bcs_same(const u8 *p,const u32 *was,u32 n)
{
    u32 i=0;
    while(i<n&&BCV_LONG(p+4u*i)==was[i])i++;
    return i;
}
#define BCS_SAME(p,was,n) bcs_same(p,was,n)
#endif

#define BCS_NAMES1 0x00000u
#define BCS_NAMES3 0x04000u
#define BCS_CELLS1 0x08000u
#define BCS_SIGN   0x18000u
#define BCS_NAMES2 0x20000u
#define BCS_CHARS2 0x24000u
#define BCS_LINES  0x3fc00u
#define BCS_CHARS3 0x40000u
#define BCS_BACK   0x7fffeu
#define BCS_MAX1 2047u            /* casillas del fondo 1 que caben (sin la que va en blanco) */
#define BCS_FONT1 1536u           /* de ellas, las primeras: la letra entera del juego, por su código (0 a 5FF) */
#define BCS_KEYS1 128u            /* y las demás que lleve el paquete, que se buscan en una tabla, como mucho */
#define BCS_MAX2 887u             /* caracteres del fondo 2 */
#define BCS_MAX3 2045u            /* caracteres del fondo 3 */
#define BCS_TILES2 2048u          /* casillas distintas del fondo 2 en la tabla (pueden compartir carácter) */
#define BCS_TILES3 1536u
/* Un carácter del fondo 3 como va en la tabla de un paquete: su número y, en el sitio que tienen en el nombre de patrón, si va dado
 * la vuelta de lado (BCS_QUAD_X) y de arriba abajo (BCS_QUAD_Y). BCS_QUAD_NEAR: no es el suyo, que no cabía, sino el más parecido:
 * a la consola le da igual, y el PC lo cuenta aparte (tools/host/bc_vcheck.c). */
#define BCS_QUAD_CHAR 0x7ffu
#define BCS_QUAD_NEAR 0x2000u
#define BCS_QUAD_X 0x4000u
#define BCS_QUAD_Y 0x8000u
/* Sitios de casilla de objeto en cada lista. Cuántas pinta VDP1 en una imagen depende de lo deprisa que vaya: al ritmo del
 * emulador ajustado a la consola (deps/ymir-consola/LEEME.md), cada una son 708 ciclos, 656 de pintarla y el resto de leer su
 * orden; en una imagen de 60 por segundo hay 477.750, que dan para 675. Si se le pide más de lo que puede, la imagen se queda a
 * medias y faltan las de encima, los personajes. Así que el programa mira lo que tarda y pone solo las que caben, entre
 * BCS_LIST_LEAST y todas (saturn/bc_main.c, objects_drawn y objects_timely): si hay más, se quedan fuera las de debajo. */
#define BCS_LIST_TILES 720u
#define BCS_LIST_LEAST 240u
#define BCS_LIST_A 0x20u
#define BCS_LIST_BYTES ((BCS_LIST_TILES+2u)*32u)
#define BCS_LIST_B (BCS_LIST_A+BCS_LIST_BYTES)
#define BCS_TEXTURES 0xb500u
#define BCS_SPRITES 3734u         /* casillas de objeto que caben en la memoria de VDP1 */
/* De ellas, las fijas, las más vistas de la escena; y las que se van llenando con las del almacén según salen en pantalla. Subir
 * una cuesta unos 800 ciclos del procesador y 1.400 de VDP1, si está pintando: con 512 de caché, cuatro jugadores subían 10,5 por
 * imagen, y una de cada cien pasaba de cien; con estas, 5,2, y una de cada quinientas. Con más fijas de menos ya se gana poco. */
#define BCS_PINNED 2302u
#define BCS_CACHE 1432u
#define BCS_STORE_MAX 20096u      /* casillas del almacén que caben en la tabla: las de cada personaje, en su sitio, y las de la escena */
#define BCS_WHOLE_MAX 17149u      /* las que lleva un paquete entero como mucho, si no dice de quién son; */
#define BCS_CROWD_MAX 21698u      /* y si lo dice, contando las que se saltan */
#define BCS_PEOPLE 5u             /* personajes que hay */
#define BCS_FIGHTERS 4u           /* sitios para ellos: dos enteros, tres recortados o los cuatro de un paquete entero */
#define BCS_FIGHTER_MAX 5504u     /* casillas que lleva la parte de uno como mucho */
#define BCS_SHORT_MAX 3664u       /* y la recortada, */
#define BCS_SHORT_BYTES 276480u   /* que en el almacén tiene un sitio de este tamaño, ocupe lo que ocupe */
#define BCS_STAGE_FIRST (2u*BCS_FIGHTER_MAX)     /* la primera de la escena, si va por partes; delante, las de los personajes */
#define BCS_KEY_PART 0x10000u     /* clave de la parte de una escena: esto más la escena */
#define BCS_KEY_FIGHTER 0x20000u  /* clave de la parte de un personaje: esto más su número; */
#define BCS_KEY_SHORT 0x40000u    /* y la recortada, esto más */
#define BCS_EMPTIES 64u           /* casillas de objeto que no pintan nada que lleva la tabla como mucho */
#define BCS_STORED 0x4000u        /* sitio de una casilla del almacén: BCS_STORED + su número */
#define BCS_EMPTY 0xfffeu         /* sitio de una casilla de objeto que no pinta nada: ni se manda ni falta */
#define BCS_HASH 1024u            /* cadenas para buscar una casilla del almacén en la caché (potencia de 2) */
#define BCS_RUNS 2u               /* tramos de memoria del almacén */
#define BCS_ROOM_TILES 16u        /* casillas del almacén que pasan juntas a VDP1 como mucho */
#define BCS_QUEUE 4096u           /* nombres de patrón que pueden esperar al borrado vertical */
#define BCS_QUEUE_HOT 256u        /* de ellos, los que se apuntan en BcScreenHot */
#define BCS_TABLE_ROOM 0x6000u    /* lo más que ocupan las tablas de los fondos de un paquete, redondeado a sectores */
#define BCS_PACK_HEAD 128u        /* bytes de la cabecera de un paquete, al principio de su primer sector */
#define BCS_PACK_PARTS 7u         /* partes de un paquete, en el orden en que salen al descomprimirlo */
#define BCS_PACK_ROOM 288u        /* sitio que hay que dejar delante de las tandas de un paquete, si va en varias */
typedef char bcs_room_lists[BCS_LIST_B+BCS_LIST_BYTES<=BCS_TEXTURES?1:-1];
typedef char bcs_room_pack[BCS_PACK_ROOM>=BCU_TOKEN&&!(BCS_PACK_ROOM&31u)?1:-1];
typedef char bcs_room_textures[BCS_TEXTURES+BCS_SPRITES*128u<=0x80000u?1:-1];
typedef char bcs_room_cells1[BCS_CELLS1+(BCS_MAX1+1u)*32u<=BCS_SIGN&&BCS_FONT1+BCS_KEYS1<=BCS_MAX1?1:-1];
typedef char bcs_room_sign[BCS_SIGN+0x4000u<=BCS_NAMES2&&!(BCS_SIGN&0x3fffu)?1:-1];
typedef char bcs_room_chars2[BCS_CHARS2+(BCS_MAX2+1u)*128u<=BCS_LINES?1:-1];
typedef char bcs_room_chars3[BCS_CHARS3+(BCS_MAX3+1u)*128u<=0x7ff80u&&BCS_MAX3<=BCS_QUAD_CHAR?1:-1];
typedef char bcs_room_tables[4u*BCS_KEYS1+4u*BCS_TILES2+((2u*BCS_TILES3+3u)&~3u)+8u*BCS_TILES3<=BCS_TABLE_ROOM?1:-1];
typedef char bcs_room_slots[BCS_PINNED+BCS_CACHE==BCS_SPRITES&&BCS_PINNED<=BCS_STORED&&BCS_STORED+BCS_STORE_MAX<=BCS_EMPTY&&
                            BCS_CACHE<0xffffu&&!(BCS_HASH&(BCS_HASH-1u))?1:-1];
typedef char bcs_room_fighters[BCS_STAGE_FIRST<BCS_STORE_MAX&&BCS_WHOLE_MAX<=BCS_STORE_MAX&&!((BCS_FIGHTER_MAX|BCS_SHORT_MAX)&7u)&&
                               3u*BCS_SHORT_MAX<=BCS_STAGE_FIRST&&BCS_RUNS==2u&&BCS_FIGHTERS==4u&&BCS_PEOPLE<=7u?1:-1];

/* Accesos de VDP2 por banco, de T0 a T7 (F: nada; E: el procesador). Es el patrón sin reducción del kit
 * (cps2saturn, saturn/gfx/sat_vdp2_cycles.h, probado en consola con AvP) sin la cuarta capa:
 *   A0  nombres de NBG2 en T0 y de NBG1 en T2, casillas de NBG2 en T4, procesador en T7
 *   A1  nombres de NBG0 en T0, casillas de NBG0 en T2, procesador en T7
 *   B0 y B1  casillas de NBG1 en T0, procesador de T4 a T7 */
static const u8 bcs_cycles[4][8]={
    {0x2,0xf,0x1,0xf,0x6,0xf,0xf,0xe},
    {0x0,0xf,0x4,0xf,0xf,0xf,0xf,0xe},
    {0x5,0xf,0xf,0xf,0xe,0xe,0xe,0xe},
    {0x5,0xf,0xf,0xf,0xe,0xe,0xe,0xe}};

/* Lo que se repasa en cada imagen, además de lo escrito en los planos de los fondos 1 y 2 (BcScreen.shadow1 y shadow2). */
typedef struct{
    u32 shadow3[32u*32u];         /* lo escrito en el plano del fondo 3 (código << 16 | atributos), por casilla del
                                   * plano de Saturn: (columna & 31) * 32 + (fila & 31) */
    u32 pal[0x400];               /* las cuatro páginas de paleta de la placa, como se copiaron la última vez: dos
                                   * colores en cada palabra, el primero en los bits altos */
    u16 cram[0x800];              /* copia de la memoria de color de Saturn: se sube en el borrado vertical */
    u32 cram_dirty[4];            /* grupos de 16 colores por subir (bit g de la palabra g/32) */
    u16 line_now[BCV_H];          /* lo que hay en la tabla de líneas */
    u16 line_buf[2][BCV_H];       /* la que le toca, y sitio para hacer la siguiente (BcScreen.lines_at) */
    u32 queue[BCS_QUEUE_HOT][2];  /* los primeros nombres apuntados: casi siempre, todos (BcScreen.queue) */
}BcScreenHot;
#define BCS_SHADOW 0x4000u        /* lo que mide lo escrito en el plano del fondo 1 o en el del 2, en bytes */
/* Los objetos. En la consola lo lleva el segundo SH-2 y va en la RAM alta: lo que ese procesador lee o escribe
 * en la RAM baja o en VDP1 se lo cobra el bus al principal. */
typedef struct{
    /* Las casillas del paquete, por clases y cada clase en orden de código. El código tiene 17 bits: los 9 de más
     * peso eligen un grupo y de cada casilla se guarda solo el byte bajo (una tabla con el código entero de cada
     * una no cabría en la RAM alta). pin_at[g] y sto_at[g]: la primera casilla del grupo g en pin_lo y en sto_lo
     * (el [512], dónde acaban). El sitio de una fija es su puesto en pin_lo; el número de una del almacén, su
     * puesto en sto_lo. Delante van las de los personajes, las del sitio k desde from[k] y con su tabla, who_at[k], y detrás,
     * desde stage, las de la escena. */
    u16 pin_at[513],sto_at[513],who_at[BCS_FIGHTERS][513];
    u32 from[BCS_FIGHTERS],stage;
    u32 seats;                       /* sitios de personaje que hay */
    u32 each;                        /* por partes, los números de cada uno: BCS_FIGHTER_MAX si son dos, BCS_SHORT_MAX si son tres; entera, 0 */
    u8 seat[BCS_PEOPLE];             /* entera: el sitio de cada personaje (NO_SEAT: no juega, y sus casillas no se guardan) */
    u8 pin_lo[BCS_PINNED],sto_lo[BCS_STORE_MAX];
    u8 kept[(BCS_STORE_MAX+7u)>>3];  /* bit n: la casilla n del almacén está guardada (ha cabido: bcs_store_feed) */
    u32 empty[BCS_EMPTIES],nempty;   /* códigos de las que no pintan nada, en orden */
    u32 npin,gpin,tcode;             /* mientras llega la tabla: cuántas fijas van, hasta qué grupo está apuntado y el código de la */
    u32 nsto[BCS_FIGHTERS+1],gsto[BCS_FIGHTERS+1];     /* última entrada; y las del almacén, igual: las de cada sitio y las de la escena */
    /* la caché: sitios de VDP1 (los BCS_CACHE que siguen a las fijas) con casillas del almacén */
    u16 head[BCS_HASH];           /* para buscar una casilla del almacén en la caché: el primer sitio de la cadena de
                                   * las que tienen su número & (BCS_HASH-1) (FFFF: ninguno) */
    u16 next[BCS_CACHE];          /* el sitio siguiente de la misma cadena (FFFF: es el último) */
    u16 owner[BCS_CACHE];         /* casilla del almacén que hay en cada sitio de caché (FFFF: ninguna) */
    u16 stamp[BCS_CACHE];         /* número de la lista en que se usó por última vez */
    u32 now,hand;                 /* número de lista, y por dónde va la busca de sitio */
    u32 uploads;                  /* subidas apuntadas: las hace bcs_objects_run, antes de enlazar la lista */
    u32 upload[BCS_LIST_TILES];   /* sitio de caché << 16 | casilla del almacén: como mucho, una por casilla de la lista */
    u32 room[BCS_ROOM_TILES][32]; /* por donde pasan esas casillas, descomprimidas */
    u32 list;                     /* la lista de VDP1 que toca: 0 la A, 1 la B */
    u32 count;                    /* casillas que lleva: las count últimas de tile */
    u32 tile[BCS_LIST_TILES][8];  /* sus órdenes, como van en VDP1: cada una son 32 bytes, y los 16 últimos no cambian */
    u32 miss_spr;                 /* casillas de objeto que no estaban en el paquete (no se pintan) */
    u32 cut_tiles;                /* casillas de objeto que no han cabido en la lista */
    u32 sprites_listed;
    u32 uploaded;                 /* casillas subidas del almacén a VDP1 */
    u32 cache_full;               /* casillas sin pintar por no quedar sitio de caché libre (los usados en esta lista
                                   * o en la anterior no se tocan: VDP1 puede estar pintándolos) */
}BcsSprites;
typedef struct{
    u8 on[3];                     /* NBG0 (fondo 2), NBG1 (fondo 3) y NBG2 (fondo 1): se ve */
    u8 priority[3];               /* su número de prioridad */
    u16 scx[3],scy[3];            /* su desplazamiento */
    u8 lines;                     /* NBG0 con desplazamiento por líneas */
    u8 sprite[8];                 /* número de prioridad de cada prioridad de objeto de la placa */
    u8 dim;                       /* lo que se le quita a cada componente (de 255) de todo lo que no es NBG2 */
    u8 squash;                    /* el letrero de la presentación que no cabe (BCS_SQUASH): partido entre NBG0 y NBG1 */
}BcsRegs;
/* EL LETRERO QUE NO CABE (fase 6). De los cuatro letreros verdes de la presentación, uno mide 359 puntos de ancho, de la
 * columna 14 a la 372 de la placa, y Saturn enseña 352: se le cortaban tres por la izquierda y cinco por la derecha. Va
 * solo en el fondo 2, siempre en el mismo sitio (BCS_SQUASH_SX, BCS_SQUASH_SY), y así se le conoce.
 * Hasta la v0.4.5 la consola encogía NBG0 a lo ancho (ZMCTL). Los dos emuladores lo pintaban; la consola del usuario,
 * con dos repartos de turnos distintos, dejaba la pantalla en negro (v0.4.3 y v0.4.5). Desde la v0.4.6 no se encoge
 * nada: el letrero se parte por el hueco entre dos palabras de su primera línea y cada trozo se arrima hacia dentro. El
 * trozo de la izquierda (y toda la segunda línea, que cabe) lo pinta NBG0, BCS_SPLIT_LEFT puntos más a la derecha; el
 * de la derecha lo pinta NBG1, que en esa escena no se usa, mirando el mismo plano y las mismas casillas
 * BCS_SPLIT_RIGHT puntos más a la izquierda. Una ventana (W0: de BCS_SPLIT_X al borde derecho, hasta la línea
 * BCS_SPLIT_Y) deja a cada uno su parte. El hueco de 19 puntos se queda en 19 - LEFT - RIGHT. Es cosa de los registros de
 * la consola (saturn/bc_main.c, video_regs): scx no cambia, y la imagen que hace el PC (tools/host/bc_vcheck.c) no lo hace. */
#define BCS_SQUASH_SX 0xffb8u
#define BCS_SQUASH_SY 0x01f0u
#define BCS_SPLIT_LEFT 2u         /* el letrero empieza en la columna 14 de la placa y la pantalla en la 16 */
#define BCS_SPLIT_RIGHT 5u        /* acaba en la 372 y la pantalla en la 367 */
#define BCS_SPLIT_X 165u          /* en pantalla: el hueco va de la 157 a la 175; arrimados, de la 160 a la 170 */
#define BCS_SPLIT_Y 105u          /* la primera línea del letrero va de la 77 a la 101; la segunda, de la 109 a la 132 */
typedef char bcs_split_fits[14u+BCS_SPLIT_LEFT>=16u&&372u-BCS_SPLIT_RIGHT<=367u&&157u+BCS_SPLIT_LEFT<BCS_SPLIT_X&&175u-BCS_SPLIT_RIGHT>=BCS_SPLIT_X?1:-1];
/* La rejilla del menú: 0, casilla en blanco; BCS_GRID_KEEP, la que tenga el juego; si no, su código, con el bit
 * BCS_GRID_LIT si va con el color de lo elegido. Los números son los de runtime/bc_front.h. */
#define BCS_GRID_COLS 44u
#define BCS_GRID_ROWS 28u
#define BCS_GRID_KEEP 0xffffu
#define BCS_GRID_LIT 0x8000u
#define BCS_GRID_PALETTE 30u      /* paletas de la página del fondo 1 que usa: esta y la siguiente, la de lo elegido */
#define BCS_GRID_BLANK 0xfffffffeu    /* lo que se apunta como escrito en una casilla en blanco de la rejilla */
#define BCS_DIM 136u
enum{BCS_SEEN,BCS_STILL,BCS_BLACK};   /* cover: se ve el juego; se queda la última imagen; no se ve nada */
enum{BCS_PLANE_NONE,BCS_PLANE_TEXT,BCS_PLANE_GRID,BCS_PLANE_MAP};   /* plane1: nada que valga; los textos del juego; la
                                   * rejilla del menú; el mapa del juego tal cual */
typedef char bcs_room_grid[BCS_GRID_COLS==BCE_SEEN&&BCE_AROUND<=32u?1:-1];
typedef struct{
    bcs_word *vram2,*vram1;       /* memoria de vídeo de VDP2 y de VDP1, en palabras */
    BcScreenHot *hot;
    u32 *shadow1,*shadow2;        /* el mapa de los fondos 1 y 2 de la placa, como estaba la última vez que se miró y en su
                                   * mismo orden (BCS_SHADOW bytes cada uno). En el del 2 es lo escrito en su plano; en el del
                                   * 1, no: los textos se recolocan (bcs_text) */
    u8 *window;                   /* la ventana del descompresor (BCU_ROOM bytes): solo se usa en bcs_pack_feed, y
                                   * puede ser memoria de shadow1 y shadow2, que se olvida al acabar */
    BcsSprites *spr;
    /* el paquete de gráficos cargado */
    u32 key,loaded,n1,n2,n3,ns;
    u32 keys1[BCS_KEYS1];         /* fondo 1, las que no son de la letra: código * 2 + columna impar, en orden */
    u16 codes2[BCS_TILES2],char2[BCS_TILES2];       /* fondo 2: códigos en orden y carácter de cada uno (0: en blanco) */
    u16 codes3[BCS_TILES3],quad3[BCS_TILES3*4u];    /* fondo 3: códigos y sus cuatro caracteres (los dos de arriba y los dos de
                                                     * abajo, de izquierda a derecha), con BCS_QUAD_* */
    /* lo que espera al borrado vertical. ready, sent y lines_ready los miran, y dos de ellos los cambian, las dos partes */
    u32 queued;                   /* nombres apuntados */
    volatile u32 ready,sent;      /* hasta dónde llegan los de la última imagen entera (bcs_ready), y hasta dónde están escritos */
    u32 lines_pending,lines_at;   /* la imagen que se está haciendo cambia la tabla de líneas; en qué line_buf se hace */
    volatile u32 lines_ready;     /* la última imagen entera la cambia: está en el otro line_buf */
    u32 queue[BCS_QUEUE-BCS_QUEUE_HOT][2];  /* los nombres apuntados que no caben en BcScreenHot.queue: palabra de la
                                             * memoria de VDP2 donde va cada uno, y sus dos palabras */
    /* color */
    u8 shade[16][16];             /* brillo y componente de 4 bits de la placa -> componente de 5 bits */
    /* cuentas */
    u32 miss_bg;                  /* casillas de fondo que no estaban en el paquete (se pintan en blanco) */
    u32 names_written,colours_changed,palette_copies;
    u32 queue_full;               /* veces que los nombres apuntados no han cabido y se han escrito antes del borrado */
    /* el menú: lo pone quien llama, con bcs_front, antes de bcs_frame */
    const u16 *grid;              /* la rejilla; 0: el fondo 1 es el del juego */
    u8 cover,dim,palette_owed;    /* palette_owed: la placa ha copiado la paleta con la imagen quieta */
    u32 grid_row;                 /* la fila del plano que cae en lo alto de la pantalla */
    u32 grid_kept[BCS_GRID_COLS]; /* las casillas del juego que se dejan (una fila): código << 16 | atributos */
    BcsRegs seen;                 /* los registros de la última imagen del juego que se vio */
    /* el plano del fondo 1 */
    u32 text[64][BCE_SEEN];       /* lo escrito en las 44 columnas que se ven de cada fila (código << 16 | atributos) */
    u8 text_top[64];              /* la primera fila de las que se miraban cuando se hizo cada una; FF: hay que rehacerla. El
                                   * juego pasa de una página del mapa a la otra y vuelve (los destellos): lo de cada una sigue
                                   * valiendo */
    u8 text_link[64];             /* si cada una va en el mismo grupo que la siguiente */
    u8 plane1;                    /* quién ha escrito lo que hay en el plano: BCS_PLANE_* */
}BcScreen;

static u32 bcs_be32(const u8 *p){return ((u32)p[0]<<24)|((u32)p[1]<<16)|((u32)p[2]<<8)|p[3];}
static u32 bcs_be16(const u8 *p){return ((u32)p[0]<<8)|p[1];}
/* Bytes del disco (big-endian) a palabras de la memoria de vídeo. */
static void bcs_store(bcs_word *to,const u8 *from,u32 bytes)
{
    u32 i;
    for(i=0;i<bytes;i+=2)*to++=(u16)(((u32)from[i]<<8)|from[i+1]);
}

/* Lo mismo, a partir del byte at (par) de la memoria de vídeo vram, y con las palabras de dos en dos cuando caen
 * en dirección múltiplo de 4: al bus de la consola una escritura de 32 bits le cuesta como una de 16. */
static void bcs_store_long(bcs_word *vram,u32 at,const u8 *from,u32 bytes)
{
    bcs_word *to=vram+(at>>1);
    if((at&2u)&&bytes>=2u){*to++=(u16)(((u32)from[0]<<8)|from[1]);from+=2;bytes-=2u;}
    if(!((size_t)from&3u))for(;bytes>=4u;bytes-=4u,from+=4,to+=2){const u32 v=BCV_LONG(from);BCS_LONG_STORE(to,v);}
    else for(;bytes>=4u;bytes-=4u,from+=4,to+=2){
        const u32 v=((u32)from[0]<<24)|((u32)from[1]<<16)|((u32)from[2]<<8)|from[3];
        BCS_LONG_STORE(to,v);
    }
    if(bytes)*to=(u16)(((u32)from[0]<<8)|from[1]);
}

/* Planos sin nada: todos los nombres apuntan a la casilla en blanco de su fondo, y lo apuntado se olvida. Detrás tiene
 * que venir bcs_forget. */
static void bcs_blank(BcScreen *s)
{
    u32 i;
    for(i=0;i<16;i++)s->vram2[(BCS_CELLS1>>1)+i]=0;
    for(i=0;i<64;i++){s->vram2[(BCS_CHARS2>>1)+i]=0;s->vram2[(BCS_CHARS3>>1)+i]=0;}
    for(i=0;i<64u*64u;i++){
        s->vram2[(BCS_NAMES1>>1)+2u*i]=0;s->vram2[(BCS_NAMES1>>1)+2u*i+1u]=(u16)(BCS_CELLS1>>5);
        s->vram2[(BCS_NAMES2>>1)+2u*i]=0;s->vram2[(BCS_NAMES2>>1)+2u*i+1u]=(u16)(BCS_CHARS2>>5);
        s->vram2[(BCS_NAMES3>>1)+2u*i]=0;s->vram2[(BCS_NAMES3>>1)+2u*i+1u]=(u16)(BCS_CHARS3>>5);
    }
    s->ready=0;s->sent=0;s->queued=0;s->lines_pending=0;s->lines_ready=0;
}
/* Y de lo que hubiera escrito en los planos, tampoco se acuerda: la imagen siguiente los repasa enteros. */
static void bcs_forget(BcScreen *s)
{
    u32 i;
    for(i=0;i<64u*64u;i++)s->shadow1[i]=s->shadow2[i]=0xffffffffu;
    for(i=0;i<32u*32u;i++)s->hot->shadow3[i]=0xffffffffu;
    s->plane1=BCS_PLANE_NONE;
}
/* El plano de los rótulos de las cargas, con la letra alta del juego (dos casillas por letra, la de abajo 0x10 más allá) y
 * el color de las del menú. Lleva los dos, y con el desplazamiento de uno no se ve el otro: NOW LOADING, que sale en el
 * centro con BCS_SIGN_X, y PLEASE WAIT, que sale abajo a la derecha, a 16 puntos de los bordes, con BCS_WAIT_X y
 * BCS_WAIT_Y (como en The Punisher: el primero en las cargas de antes de un nivel y el segundo en las de en medio;
 * cuál toca lo dice bc_sign, en runtime/bc_scene.h). */
#define BCS_SIGN_X 4u
#define BCS_WAIT_X 8u
#define BCS_WAIT_Y 168u
enum{BCS_SIGN_ROW=13,BCS_SIGN_COL=17,BCS_WAIT_ROW=45,BCS_WAIT_COL=32,BCS_SIGN_LETTERS=11};
typedef char bcs_sign_apart[BCS_WAIT_ROW*8u>=224u+16u&&(BCS_SIGN_ROW+2u)*8u+16u<=BCS_WAIT_Y&&      /* cada uno, fuera de la vista del otro */
                            BCS_WAIT_ROW*8u-BCS_WAIT_Y==224u-32u&&(BCS_WAIT_COL+BCS_SIGN_LETTERS)*8u-BCS_WAIT_X==352u-16u?1:-1];
static BCS_ONCE void bcs_sign(BcScreen *s)
{
    static const struct{u8 row,col;char text[BCS_SIGN_LETTERS+1];}sign[2]={{BCS_SIGN_ROW,BCS_SIGN_COL,"NOW LOADING"},
                                                                           {BCS_WAIT_ROW,BCS_WAIT_COL,"PLEASE WAIT"}};
    u32 i,k,n;
    for(i=0;i<64u*64u;i++){s->vram2[(BCS_SIGN>>1)+2u*i]=0;s->vram2[(BCS_SIGN>>1)+2u*i+1u]=(u16)(BCS_CELLS1>>5);}
    for(n=0;n<2u;n++)for(i=0;sign[n].text[i];i++)for(k=0;k<2u;k++){
        const u32 c=(u8)sign[n].text[i]-0x20u,code=0x80u+((c>>4)<<5)+(c&15u)+0x10u*k;
        const u32 at=(BCS_SIGN>>1)+2u*((sign[n].row+k)*64u+sign[n].col+i);
        if(!c)continue;
        s->vram2[at]=(u16)(0x20u+BCS_GRID_PALETTE);s->vram2[at+1u]=(u16)((BCS_CELLS1>>5)+1u+code);
    }
}
/* Lo que en la consola no se puede partir: el borrado vertical llega en cualquier momento. En el PC no hace falta nada. */
#ifndef BCS_LOCK
#define BCS_LOCK()
#define BCS_UNLOCK()
#endif
/* Lo apuntado hasta aquí es una imagen entera: desde ahora es lo que escribe bcs_flush. En la consola se llama con las
 * interrupciones quitadas, a la vez que se dejan listos sus registros. */
static void bcs_ready(BcScreen *s)
{
    s->ready=s->queued;
    if(s->lines_pending){s->lines_pending=0;s->lines_at^=1u;s->lines_ready=1;}
}
static void bcs_names(BcScreen *s)
{
    u32 i=s->sent;const u32 n=s->ready;const u32 *q;
    if(i>=n)return;
    q=i<BCS_QUEUE_HOT?s->hot->queue[i]:s->queue[i-BCS_QUEUE_HOT];
    for(;i<n;i++,q+=2){
        bcs_word *p;
        if(i==BCS_QUEUE_HOT)q=s->queue[0];
        p=s->vram2+q[0];BCS_LONG_STORE(p,q[1]);
    }
    s->sent=n;
}
/* Escribe lo de la última imagen entera que falte: nombres de patrón y tabla de líneas. En la consola, en el borrado
 * vertical. */
static BCS_PART void bcs_flush(BcScreen *s)
{
    bcs_names(s);
    if(s->lines_ready){                             /* por línea, la parte entera; la otra palabra se queda a 0 */
        bcs_word *t=s->vram2+(BCS_LINES>>1);u16 *now=s->hot->line_now;const u16 *buf=s->hot->line_buf[s->lines_at^1u];u32 i;
        for(i=0;i<BCV_H;i++)if(now[i]!=buf[i]){now[i]=buf[i];t[2u*i]=buf[i];}
        s->lines_ready=0;
    }
}
/* No caben más nombres apuntados: se escriben todos ya. */
static void bcs_spill(BcScreen *s)
{
    BCS_LOCK();
    s->ready=s->queued;bcs_names(s);
    s->ready=0;s->sent=0;s->queued=0;s->queue_full++;
    BCS_UNLOCK();
}
/* Las dos listas de VDP1 vacías y la orden 0 (recorte a 352x224 y salto a la lista A). En cada lista: la orden de
 * coordenadas locales, que salta a la primera casilla puesta (aquí, a la de final), y la orden de final. */
static void bcs_lists(BcScreen *s)
{
    u32 i,k;BcsSprites *w=s->spr;
    for(k=0;k<2u;k++){
        u32 at=k?BCS_LIST_B:BCS_LIST_A;
        bcs_word *a=s->vram1+(at>>1);
        for(i=2;i<16;i++)a[i]=0;
        a[1]=(u16)((at+(BCS_LIST_TILES+1u)*32u)>>3);a[0]=0x100a;
        a[16u*(BCS_LIST_TILES+1u)]=0x8000;
    }
    for(i=0;i<BCS_LIST_TILES;i++)for(k=0;k<8u;k++)w->tile[i][k]=0;
    for(i=0;i<BCS_HASH;i++)w->head[i]=0xffffu;
    for(i=0;i<BCS_CACHE;i++){w->owner[i]=0xffffu;w->stamp[i]=0;}
    w->now=2;w->hand=0;w->uploads=0;                /* todos los sitios de caché, libres */
    for(i=2;i<16;i++)s->vram1[i]=0;
    s->vram1[1]=(u16)(BCS_LIST_A>>3);s->vram1[10]=(u16)(BCV_W-1u);s->vram1[11]=(u16)(BCV_H-1u);
    s->vram1[0]=0x1009;            /* recorte del sistema, y sigue por donde dice el enlace */
    w->list=0;w->count=0;
}
static void bcs_init(BcScreen *s,BcScreenHot *hot,u32 *shadow1,u32 *shadow2,u8 *window,BcsSprites *spr,bcs_word *vram2,bcs_word *vram1)
{
    u32 i,j;
    u8 *p=(u8 *)s;
    for(i=0;i<sizeof *s;i++)p[i]=0;
    p=(u8 *)hot;
    for(i=0;i<sizeof *hot;i++)p[i]=0;
    p=(u8 *)spr;
    for(i=0;i<sizeof *spr;i++)p[i]=0;
    s->vram2=vram2;s->vram1=vram1;s->hot=hot;s->spr=spr;s->shadow1=shadow1;s->shadow2=shadow2;s->window=window;
    for(i=0;i<0x40000u;i++){vram2[i]=0;vram1[i]=0;}
    for(i=0;i<16;i++)for(j=0;j<16;j++)s->shade[i][j]=(u8)((j*0x11u*(0x0fu+(i<<1))/0x2du)>>3);
    bcs_blank(s);bcs_forget(s);bcs_lists(s);bcs_sign(s);
}

/* ---- paquetes ----
 * Un paquete en el disco: BCS_PACK_HEAD bytes de cabecera y, pegado a ella, todo lo demás comprimido de un tirón
 * (runtime/bc_unpack.h), en este orden: tablas de los fondos, tabla de objetos, casillas del fondo 1, caracteres
 * del fondo 2, caracteres del fondo 3, casillas de objeto fijas y casillas de objeto del almacén. Se lee con una
 * sola orden al lector, de principio a fin, y cada cosa va a su sitio según sale. El almacén va el último: cuando
 * ya no cabe más se deja de leer. */
typedef struct{u32 key,n1,n2,c2,n3,c3,ns,nd,ne,nv,cut[4],store,packed,sum,window,spare,own[BCS_PEOPLE];}BcsPackHead;
#define BCS_PACK_WORDS 24u        /* los u32 de la cabecera, detrás de "BCG8": los campos de BcsPackHead, en su orden */
typedef char bcs_head_words[sizeof(BcsPackHead)==4u*BCS_PACK_WORDS&&4u+4u*BCS_PACK_WORDS<=BCS_PACK_HEAD?1:-1];
/* h: la cabecera del paquete. ns: entradas de la tabla de objetos; nd: casillas de objeto fijas; ne: del almacén;
 * nv: que no pintan nada. store: bytes de las casillas del almacén como van en el paquete; packed: bytes del
 * comprimido; sum: suma de lo que sigue a la cabecera hasta el final del último sector; window: la ventana con la
 * que se ha comprimido (aquí hace falta esa o una mayor); spare: en la parte de una escena, lo que ocupa el personaje que más
 * (bcs_store_begin); own: en un paquete entero, cuántas de las ne son de cada personaje. 0 si vale. */
static BCS_SELDOM int bcs_pack_head(const u8 *h,BcsPackHead *o)
{
    u32 i,n=0,*v=(u32 *)(void *)o;
    if(h[0]!='B'||h[1]!='C'||h[2]!='G'||h[3]!='8')return -1;
    for(i=0;i<BCS_PACK_WORDS;i++)v[i]=bcs_be32(h+4u+4u*i);
    if(!o->window||o->window>BCU_WINDOW)return -6;  /* comprimido para una ventana mayor que la de aquí */
    if(o->n1>BCS_KEYS1||o->n2>BCS_TILES2||o->c2>BCS_MAX2||o->n3>BCS_TILES3||o->c3>BCS_MAX3)return -2;
    if(o->nd>BCS_PINNED||o->ne>=0x10000u||o->nv>BCS_EMPTIES||o->nd+o->ne+o->nv!=o->ns)return -2;
    for(i=0;i<BCS_PEOPLE;i++)n+=o->own[i];
    if(n>o->ne||(n&&(o->key&(BCS_KEY_PART|BCS_KEY_FIGHTER))))return -2;
    if((o->key&BCS_KEY_FIGHTER)&&(o->n1|o->n2|o->c2|o->n3|o->c3|o->nd|o->nv))return -2;     /* solo lleva casillas del almacén */
    if((o->store&1u)||o->store<10u*o->ne||o->store>138u*o->ne)return -5;
    return 0;
}
/* Lo que mide cada parte, en su orden. Las casillas del fondo 1 son las de la letra y las n1 que lleve aparte; el paquete de un
 * personaje no lleva ninguna. */
static BCS_SELDOM void bcs_pack_sizes(const BcsPackHead *h,u32 *size)
{
    size[0]=4u*h->n1+4u*h->n2+((2u*h->n3+3u)&~3u)+8u*h->n3;size[1]=4u*h->ns;size[3]=128u*h->c2;
    size[2]=h->key&BCS_KEY_FIGHTER?0u:32u*(BCS_FONT1+h->n1);
    size[4]=128u*h->c3;size[5]=128u*h->nd;size[6]=h->store;
}
/* ---- el almacén de casillas de objeto ----
 * Una casilla en el almacén: cuatro palabras de máscara, con un bit por cada palabra de 16 bits de la casilla (64:
 * cuatro por fila; el bit de más peso, la primera), y detrás las palabras que no son cero. De 8 a 136 bytes. En el
 * disco cada una lleva delante su número (u16) y van seguidas, las más vistas primero. Las de un paquete entero están numeradas
 * con las de la escena delante y, detrás, las de cada personaje: aquí se les da el número que les toca según quién juegue, y las
 * del que no juega se saltan.
 * El almacén son hasta BCS_RUNS tramos de memoria, que se llenan en orden: al primero, que en la consola es el
 * rápido, le tocan las más vistas. Al principio del primero va la tabla de dónde está cada casilla, por su número
 * (cuatro bytes por cada casilla que lleva el paquete); detrás, las casillas, ya sin el número. La que no cabe en
 * lo que queda de un tramo va al siguiente; cuando no hay más, esa y las que vienen detrás no se guardan: no se
 * marcan en BcsSprites.kept y, si salen en pantalla, cuentan como falta.
 * Por partes, la tabla tiene sitio para todos los números (BCS_STORE_MAX). Con dos sitios, las casillas del personaje del sitio k
 * van juntas al final del tramo k, y las de la escena, en lo que queda de los dos. Si caben todas dejando en cada tramo sitio para
 * el personaje que más ocupa (spare, en la cabecera de la parte de la escena), se deja, y así puede entrar cualquiera a mitad. Si no
 * caben, y luego entra uno en lugar de otro que ocupaba menos, lo que pisa del final de la escena en ese tramo deja de estar
 * guardado. Con tres sitios son fijos, de BCS_SHORT_BYTES: el primero al final del primer tramo y los otros dos al final del otro. */
#ifndef BCS_STORE_PUT             /* bytes (par) de una casilla, de from (lo leído del disco) a to (el almacén) */
#define BCS_STORE_PUT(to,from,bytes) do{u8 *t_=(to);const u8 *f_=(from);u32 i_;for(i_=0;i_<(bytes);i_++)t_[i_]=f_[i_];}while(0)
#endif
typedef struct{
    u8 *origin;                   /* a lo que se suman at y where (en la consola es 0 y son direcciones) */
    u32 at[BCS_RUNS],room[BCS_RUNS];  /* los tramos: dónde empiezan (múltiplo de 4) y cuánto miden. Lo pone quien lo usa */
    u32 taken[BCS_RUNS];          /* lo que ocupa al final de cada tramo el personaje del sitio que le toca (0: no hay) */
    u32 *where;                   /* dónde empieza cada casilla, por su número; solo vale para las guardadas */
    u32 to[BCS_RUNS],size[BCS_RUNS];  /* los trozos de esos tramos donde va lo que se está cargando */
    u32 count,left,numbers;       /* las casillas que lleva el paquete, las que faltan por llegar y las que no hay que saltarse */
    u32 plain,first;              /* las primeras que no son de ningún personaje (o las del suyo), y lo que se suma a su número */
    u32 until[BCS_PEOPLE],shift[BCS_PEOPLE],skip;     /* detrás, las de cada uno: hasta cuál, lo que se suma y si se saltan (un bit) */
    u32 run,used;                 /* tramo que se está llenando y lo que lleva */
    u32 kept,bytes,full;          /* las que se han guardado, lo que ocupan y si ya no cabe más */
}BcsStore;
/* Lo que había en el almacén ya no vale. each: los números de cada sitio de personaje, si se va a cargar por partes, o 0. */
#define BCS_NO_SEAT 0xffu
static BCS_SELDOM void bcs_store_clear(BcsStore *st,BcsSprites *w,u32 each)
{
    u32 i,k;
    w->each=each;w->stage=each?BCS_STAGE_FIRST:0u;w->seats=each==BCS_SHORT_MAX?3u:each?2u:0u;
    for(k=0;k<BCS_FIGHTERS;k++)w->from[k]=k<w->seats?k*each:w->stage;
    for(i=0;i<sizeof w->kept;i++)w->kept[i]=0;
    for(i=0;i<=512u;i++){w->sto_at[i]=(u16)w->stage;for(k=0;k<BCS_FIGHTERS;k++)w->who_at[k][i]=(u16)w->from[k];}
    for(k=0;k<BCS_RUNS;k++)st->taken[k]=each==BCS_SHORT_MAX?(k+1u)*BCS_SHORT_BYTES:0u;
}
/* Un paquete entero: los sitios de los personajes que juegan (who, un bit por cada uno) y los números de sus casillas, uno detrás de
 * otro y delante de las de la escena. */
static BCS_SELDOM void bcs_store_seats(BcsStore *st,BcsSprites *w,const BcsPackHead *h,u32 who)
{
    u32 i,n=0,at=h->ne;
    for(i=0;i<BCS_PEOPLE;i++)at-=h->own[i];
    st->plain=at;st->skip=0;
    for(i=0;i<BCS_PEOPLE;i++){
        w->seat[i]=BCS_NO_SEAT;
        if(h->own[i]&&((who>>i)&1u)&&w->seats<BCS_FIGHTERS){
            w->from[w->seats]=n;w->seat[i]=(u8)w->seats++;
            st->shift[i]=n-at;n+=h->own[i];
        }else st->skip|=1u<<i;
        at+=h->own[i];st->until[i]=at;
    }
    for(i=w->seats;i<BCS_FIGHTERS;i++)w->from[i]=n;
    w->stage=n;st->numbers=st->plain+n;
}
/* Entra otro personaje en el sitio slot: las casillas del que había dejan de estar en la caché. Las que se estén viendo siguen en
 * VDP1 hasta que a su sitio le toque (stamp). */
static BCS_SELDOM void bcs_fighter_out(BcsSprites *w,u32 slot)
{
    u32 c;const u32 from=w->from[slot];
    for(c=0;c<BCS_CACHE;c++)if(w->owner[c]!=0xffffu&&w->owner[c]-from<w->each){
        u16 *link=&w->head[w->owner[c]&(BCS_HASH-1u)];
        while(*link!=c)link=&w->next[*link];
        *link=w->next[c];w->owner[c]=0xffffu;
    }
}
/* Antes de la primera casilla de un paquete: h, su cabecera; slot, el sitio, si es un personaje, o quiénes juegan, si es una escena
 * entera. Le hace sitio. -1 si no cabe. */
static BCS_SELDOM int bcs_store_begin(BcsStore *st,BcsSprites *w,const BcsPackHead *h,u32 slot)
{
    const u32 parts=h->key&(BCS_KEY_PART|BCS_KEY_FIGHTER),fighter=h->key&BCS_KEY_FIGHTER;
    const u32 each=h->key&BCS_KEY_SHORT?BCS_SHORT_MAX:BCS_FIGHTER_MAX;u32 i,table;
    st->run=0;st->used=0;st->kept=0;st->bytes=0;st->full=0;
    st->where=(u32 *)(void *)(st->origin+st->at[0]);
    st->plain=st->numbers=h->ne;st->skip=0;
    if(!parts){bcs_store_clear(st,w,0);bcs_store_seats(st,w,h,slot);}
    else if(!w->each||(fighter&&w->each!=each))bcs_store_clear(st,w,each);
    table=4u*(parts?BCS_STORE_MAX:st->numbers);
    if(table>st->room[0])return -1;
    if(fighter){
        const u32 bytes=(h->store-2u*h->ne+3u)&~3u,run=slot?1u:0u,first=slot*each;u32 at=st->at[run]+st->room[run];
        if(h->ne>each)return -1;
        if(each==BCS_SHORT_MAX){
            at-=(slot>1u?2u:1u)*BCS_SHORT_BYTES;
            if(slot>2u||bytes>BCS_SHORT_BYTES||BCS_SHORT_BYTES+table>st->room[0]||2u*BCS_SHORT_BYTES>st->room[1])return -1;
        }else{
            at-=bytes;
            if(slot>1u||bytes+(run?0u:table)>st->room[run])return -1;
            if(bytes>st->taken[run])for(i=w->stage;i<w->sto_at[512];i++)    /* las de la escena que pisa: solo hay en ese tramo */
                if(st->where[i]-(at-138u)<bytes+138u&&((w->kept[i>>3]>>(i&7u))&1u))w->kept[i>>3]&=(u8)~(1u<<(i&7u));
            st->taken[run]=bytes;
        }
        for(i=first>>3;i<(first+each)>>3;i++)w->kept[i]=0;
        bcs_fighter_out(w,slot);
        st->to[0]=at;st->size[0]=bytes;for(i=1;i<BCS_RUNS;i++)st->size[i]=0;
        st->first=first;
    }else{
        for(i=0;i<BCS_RUNS;i++){st->to[i]=st->at[i]+(i?0u:table);st->size[i]=st->room[i]-(i?0u:table)-st->taken[i];}
        if(st->taken[0]>st->room[0]-table||st->plain>BCS_STORE_MAX-w->stage)return -1;
        if(parts){
            u32 less[BCS_RUNS],sum=0;
            for(i=0;i<BCS_RUNS;i++){
                const u32 more=h->spare>st->taken[i]?h->spare-st->taken[i]:0u;
                sum+=less[i]=st->size[i]>more?st->size[i]-more:0u;
            }
            if(w->each==BCS_FIGHTER_MAX&&sum>=h->store-2u*h->ne+138u*BCS_RUNS)for(i=0;i<BCS_RUNS;i++)st->size[i]=less[i];
            for(i=BCS_STAGE_FIRST>>3;i<sizeof w->kept;i++)w->kept[i]=0;
        }
        st->first=w->stage;
    }
    st->count=st->left=h->ne;
    return 0;
}
/* Un trozo del almacén como viene en el disco (data, en dirección par). Guarda las casillas enteras que traiga y
 * devuelve los bytes que ha gastado: lo que sobre es el principio de una casilla, y hay que volver a dárselo
 * delante de lo que sigue. Con st->left a 0 o st->full ya no hace falta darle más. ~0: el almacén está mal. */
static u32 bcs_store_feed(BcsStore *st,BcsSprites *w,const u8 *data,u32 bytes)
{
    u32 at=0;
    while(st->left&&!st->full&&at+10u<=bytes){
        u32 n=bcs_be16(data+at),size=8u,q;
        for(q=0;q<4u;q++){u32 m=bcs_be16(data+at+2u+2u*q);while(m){size+=2u;m&=m-1u;}}
        if(at+2u+size>bytes)break;
        if(n>=st->count)return ~0u;
        if(n<st->plain)n+=st->first;
        else{
            for(q=0;n>=st->until[q];q++);
            if((st->skip>>q)&1u){st->left--;at+=2u+size;continue;}
            n+=st->shift[q];
        }
        while(st->run<BCS_RUNS&&st->used+size>st->size[st->run]){st->run++;st->used=0;}
        if(st->run==BCS_RUNS){st->full=1;break;}
        st->where[n]=st->to[st->run]+st->used;
        BCS_STORE_PUT(st->origin+st->where[n],data+at+2u,size);
        w->kept[n>>3]|=(u8)(1u<<(n&7u));
        st->used+=size;st->bytes+=size;st->kept++;st->left--;
        at+=2u+size;
    }
    return at;
}
/* La tabla de objetos del paquete, que puede llegar por trozos: count entradas de 4 bytes en orden de código
 * (first: es el primer trozo; last: es el último). Los 17 bits de abajo: lo que va del código de la entrada
 * anterior al de esta (la primera, desde 0): los códigos van a rachas, las entradas de una racha salen iguales y
 * comprimidas no ocupan casi nada. Bit 31: no pinta nada. Bit 30: va en el almacén, y su número es su puesto entre
 * las del almacén; en un paquete entero, los bits 17 a 19 dicen de qué personaje es (su número más uno; 0: de la escena), y es su
 * puesto entre las de ese. Las demás son fijas: su sitio es su puesto entre las fijas, que es el orden en que van sus
 * datos. slot: el sitio, si es la tabla de un personaje, que solo lleva del almacén; si no, BCS_FIGHTERS. 0 si vale. */
static u32 bcs_table_end(const BcsSprites *w,u32 k)
{
    return k==BCS_FIGHTERS?BCS_STORE_MAX:w->each?w->from[k]+w->each:k+1u<BCS_FIGHTERS?w->from[k+1u]:w->stage;
}
static BCS_SELDOM int bcs_objects_table(BcsSprites *w,const u8 *t,u32 count,u32 first,u32 last,u32 slot)
{
    const u32 who=slot<BCS_FIGHTERS;u32 i,k;
    if(first){
        for(k=0;k<BCS_FIGHTERS;k++)w->nsto[k]=w->from[k];
        for(k=0;k<=BCS_FIGHTERS;k++)w->gsto[k]=0;
        w->nsto[BCS_FIGHTERS]=w->stage;w->tcode=0;
        if(!who)w->npin=w->gpin=w->nempty=0;
    }
    for(i=0;i<count;i++){
        u32 entry=bcs_be32(t+4u*i),code=w->tcode+(entry&0x1ffffu),g=code>>8;
        if(code>0x1ffffu)return -1;
        w->tcode=code;
        if(who&&(entry>>30)!=1u)return -1;
        if(entry>>31){
            if(w->nempty==BCS_EMPTIES)return -1;
            w->empty[w->nempty++]=code;
        }else if(entry&0x40000000u){
            u16 *at;
            k=(entry>>17)&7u;
            if(k&&(w->each||k>BCS_PEOPLE))return -1;
            k=who?slot:k?w->seat[k-1u]:BCS_FIGHTERS;
            if(k>BCS_FIGHTERS)continue;                 /* de uno que no juega */
            if(w->nsto[k]==bcs_table_end(w,k))return -1;
            at=k<BCS_FIGHTERS?w->who_at[k]:w->sto_at;
            while(w->gsto[k]<=g)at[w->gsto[k]++]=(u16)w->nsto[k];
            w->sto_lo[w->nsto[k]++]=(u8)code;
        }else{
            if(w->npin==BCS_PINNED)return -1;
            while(w->gpin<=g)w->pin_at[w->gpin++]=(u16)w->npin;
            w->pin_lo[w->npin++]=(u8)code;
        }
    }
    if(last){
        while(!who&&w->gpin<=512u)w->pin_at[w->gpin++]=(u16)w->npin;
        for(k=0;k<=BCS_FIGHTERS;k++)if(who?k==slot:k==BCS_FIGHTERS||!w->each){
            u16 *at=k<BCS_FIGHTERS?w->who_at[k]:w->sto_at;
            while(w->gsto[k]<=512u)at[w->gsto[k]++]=(u16)w->nsto[k];
        }
    }
    return 0;
}
/* Si la tabla que ha llegado trae las casillas del almacén que dice la cabecera. */
static BCS_SELDOM u32 bcs_table_right(const BcsSprites *w,const BcsStore *st,u32 slot)
{
    u32 k;
    if(!w->each)for(k=0;k<w->seats;k++)if(w->nsto[k]!=bcs_table_end(w,k))return 0;
    return w->nsto[slot]-(slot<BCS_FIGHTERS?w->from[slot]:w->stage)==st->plain;
}
/* Un trozo de las tablas de los fondos del paquete, que pueden llegar a trozos: t, lo que hay a partir del byte at
 * (par) de las tablas; bytes, par. Las tablas: claves del fondo 1 que no son de la letra (u32 * n1); códigos del fondo 2 (u16 * n2) y su
 * carácter (u16 * n2); códigos del fondo 3 (u16 * n3, hasta múltiplo de 4) y sus cuatro caracteres (u16 * 4 * n3). */
static BCS_SELDOM void bcs_pack_tables(BcScreen *s,const BcsPackHead *h,u32 at,const u8 *t,u32 bytes)
{
    const u32 a1=4u*h->n1,a2=a1+2u*h->n2,a3=a2+2u*h->n2,a4=a3+((2u*h->n3+3u)&~3u),a5=a4+8u*h->n3;
    u32 i;
    for(i=0;i<bytes;i+=2u,at+=2u){
        const u32 v=bcs_be16(t+i);
        if(at<a1){if(at&2u)s->keys1[at>>2]|=v;else s->keys1[at>>2]=v<<16;}
        else if(at<a2)s->codes2[(at-a1)>>1]=(u16)v;
        else if(at<a3)s->char2[(at-a2)>>1]=(u16)v;
        else if(at<a4){if(((at-a3)>>1)<h->n3)s->codes3[(at-a3)>>1]=(u16)v;}
        else if(at<a5)s->quad3[(at-a4)>>1]=(u16)v;
    }
}
/* ---- la carga de un paquete ----
 * Igual en la consola y en el PC: quien llama va dando los sectores del paquete, por orden, en tandas de sectores
 * enteros (bcs_pack_feed), y aquí cada cosa va a su sitio. Si van en varias, todas en la misma dirección y con
 * BCS_PACK_ROOM bytes libres delante: ahí se guarda lo que sobra de una tanda —el principio de un testigo del
 * comprimido— para tenerlo delante de la siguiente. La ventana del descompresor la da quien llama (BcScreen.window):
 * en la consola es memoria de la RAM alta que durante una carga no hace falta. */
typedef struct{
    Bcu u;
    BcsPackHead h;
    BcScreen *s;
    BcsStore *st;
    const u8 *data;               /* donde se da cada tanda */
    u32 done[BCS_PACK_PARTS];     /* bytes de cada parte que ya están en su sitio */
    u32 carry;                    /* bytes de la tanda anterior que esperan delante de la siguiente */
    u32 key,slot;                 /* el paquete que se pide; y si es el de un personaje, su sitio (si no, BCS_FIGHTERS); */
    u32 who;                      /* y si es una escena entera, los personajes que juegan, un bit por cada uno */
    int began,ended,bad;          /* la cabecera ya ha llegado; ya está todo; distinto de 0: el paquete está mal */
    void (*mark)(unsigned part);  /* si no es 0, se le llama al acabar cada parte (BCS_PACK_PARTS: la cabecera) */
}BcsPackLoad;
/* slot: el sitio, si es el paquete de un personaje, o los que juegan, si es el de una escena entera. */
static BCS_SELDOM void bcs_pack_open(BcsPackLoad *l,BcScreen *s,BcsStore *st,u32 key,u32 slot,void (*mark)(unsigned part))
{
    u32 i;
    l->s=s;l->st=st;l->data=0;l->carry=0;l->key=key;l->slot=key&BCS_KEY_FIGHTER?slot:BCS_FIGHTERS;l->who=slot;
    l->began=l->ended=l->bad=0;l->mark=mark;
    for(i=0;i<BCS_PACK_PARTS;i++)l->done[i]=0;
}
/* Lo que va saliendo del comprimido, parte por parte (bcu_take). De cuatro en cuatro bytes: así data cae siempre en
 * múltiplo de 4 (todas las partes, menos el almacén, miden un múltiplo de 4). */
static u32 bcs_pack_take(void *ctx,unsigned part,const u8 *data,u32 bytes,int last)
{
    BcsPackLoad *l=ctx;BcScreen *s=l->s;u32 take=last?bytes:bytes&~3u;
    switch(part){
    case 0:bcs_pack_tables(s,&l->h,l->done[0],data,take);break;
    case 1:
        if(bcs_objects_table(s->spr,data,take>>2,!l->done[1],last,l->slot)){l->bad=-20;l->u.stop=1;return 0;}
        break;
    case 2:bcs_store_long(s->vram2,BCS_CELLS1+32u+l->done[2],data,take);break;
    case 3:bcs_store_long(s->vram2,BCS_CHARS2+128u+l->done[3],data,take);break;
    case 4:bcs_store_long(s->vram2,BCS_CHARS3+128u+l->done[4],data,take);break;
    case 5:bcs_store_long(s->vram1,BCS_TEXTURES+l->done[5],data,take);break;
    default:
        take=bcs_store_feed(l->st,s->spr,data,bytes);
        if(take==~0u){l->bad=-21;l->u.stop=1;return 0;}
        if(!l->st->left||l->st->full)l->u.stop=1;   /* ya están todas, o no cabe ninguna más: no hace falta leer más */
        break;
    }
    l->done[part]+=take;
    if(l->mark&&(last||(part==6u&&l->u.stop)))l->mark(part);
    return take;
}
/* Una tanda de sectores del paquete, en data (múltiplo de 2048 bytes; la primera empieza por la cabecera; puede ser el
 * paquete entero). Devuelve 0 si hace falta la siguiente, 1 si el paquete ya está cargado y negativo si está mal. */
static int bcs_pack_feed(BcsPackLoad *l,u8 *data,u32 bytes)
{
    u8 *in=data-l->carry;u32 have=l->carry+bytes,used,left,i;
    if(l->bad||l->ended||(l->began&&data!=l->data))return l->bad?l->bad:(l->bad=-10);
    if(!l->began){
        u32 size[BCS_PACK_PARTS];BcScreen *s=l->s;int bad;
        if(bytes<2048u)return l->bad=-11;
        if((bad=bcs_pack_head(data,&l->h))!=0)return l->bad=bad;
        if(l->h.key!=l->key)return l->bad=-12;
        if(l->slot==BCS_FIGHTERS){                  /* el de un personaje no toca nada de lo demás */
            s->key=l->h.key;s->n1=l->h.n1;s->n2=l->h.n2;s->n3=l->h.n3;s->ns=l->h.ns;s->loaded=1;
            bcs_blank(s);                           /* los planos, en blanco */
        }
        if(bcs_store_begin(l->st,s->spr,&l->h,l->who))return l->bad=-13;
        if(!l->h.ns)bcs_objects_table(s->spr,data,0,1,1,l->slot);
        bcs_pack_sizes(&l->h,size);
        bcu_begin(&l->u,s->window,size,BCS_PACK_PARTS,bcs_pack_take,l);
        l->began=1;l->data=data;in=data+BCS_PACK_HEAD;have=bytes-BCS_PACK_HEAD;
        if(l->mark)l->mark(BCS_PACK_PARTS);
    }
    used=bcu_run(&l->u,in,have);
    if(l->bad)return l->bad;
    if(used==~0u)return l->bad=l->u.bad?l->u.bad:-14;
    if(!l->u.left||l->u.stop){                      /* ha salido todo, o el almacén no quiere más */
        const BcsSprites *w=l->s->spr;const u32 fighter=l->slot<BCS_FIGHTERS;
        if(l->u.part<BCS_PACK_PARTS-1u||(l->u.left&&!l->st->full))return l->bad=-15;
        if(l->st->left&&!l->st->full)return l->bad=-16;
        if(!bcs_table_right(w,l->st,l->slot)||(!fighter&&(w->npin!=l->h.nd||w->nempty!=l->h.nv))||(fighter&&l->st->left))return l->bad=-17;
        bcs_forget(l->s);
        l->ended=1;
        return 1;
    }
    left=have-used;
    if(left>BCU_TOKEN||left>bytes)return l->bad=-18;
    {u8 *to=data-left;const u8 *from=in+used;for(i=0;i<left;i++)to[i]=from[i];}
    l->carry=left;
    return 0;
}
/* El directorio de PACKS.BIN (su primer sector): la entrada del paquete de una escena, o 0 si no lo hay. Una entrada
 * son tres u32: la escena; el primer sector del paquete; y los que ocupa, con el byte alto para cuántos de los
 * paquetes que van detrás se leen con él. */
static BCS_SELDOM const u8 *bcs_dir_find(const u8 *dir,u32 key)
{
    const u8 *e=dir+16;u32 n=bcs_be32(dir+8);
    if(dir[0]!='B'||dir[1]!='C'||dir[2]!='G'||dir[3]!='P'||dir[7]!='9'||n>168u)return 0;
    for(;n;n--,e+=12)if(bcs_be32(e)==key)return e;
    return 0;
}
#define BCS_DIR_FIRST(e) bcs_be32((e)+4)
#define BCS_DIR_BYTES(e) ((bcs_be32((e)+8)&0xffffffu)<<11)
/* ---- los paquetes que esperan ----
 * Leer del disco corta la música, que también sale de él. Para que no la corte un cambio de escena que cae a media
 * música, un paquete puede llevar detrás uno o dos más, los de las escenas que siguen: se leen con él y esperan tal
 * como venían, comprimidos, al final de los tramos del almacén, cada uno en un tramo (el último, en el último: en la
 * consola, el cartucho). Cuando toca su escena se cargan de ahí. Mientras esperan, el almacén tiene ese sitio de
 * menos; que les baste a todos lo comprueba tools/gfx_packs.py al hacerlos. */
typedef struct{
    u32 full[BCS_RUNS];           /* lo que miden los tramos del almacén sin nada esperando. Lo pone quien lo usa */
    u32 first[BCS_RUNS];          /* el primer sector del paquete que espera en cada tramo (0: ninguno), que empieza
                                   * donde acaba el sitio que le queda al almacén: at + room */
}BcsHeld;
/* Antes de cargar el paquete de la entrada e del directorio: prepara los tramos del almacén. Si estaba esperando,
 * devuelve dónde (a lo que hay que sumar st->origin). Si no, 0: hay que leerlo del disco, y detrás los que queden
 * apuntados en h->first, cada uno al final de su tramo; los que esperaban de antes ya no valen. */
static BCS_SELDOM u32 bcs_held(BcsHeld *h,BcsStore *st,const u8 *e)
{
    const u32 first=BCS_DIR_FIRST(e),more=e[8];u32 r,at=0;
    for(r=0;r<BCS_RUNS;r++)if(h->first[r]==first)at=st->at[r]+st->room[r];
    for(r=0;r<BCS_RUNS;r++){
        if(!at)h->first[r]=0;
        if(!h->first[r])st->room[r]=h->full[r];     /* su sitio sigue apartado mientras se carga; el de los demás, también */
        if(h->first[r]==first)h->first[r]=0;
        if(!at&&r+more>=BCS_RUNS){
            const u8 *f=e+12u*(r+more+1u-BCS_RUNS);
            h->first[r]=BCS_DIR_FIRST(f);st->room[r]-=BCS_DIR_BYTES(f);
        }
    }
    return at;
}

/* ---- fondos ---- */
static u32 bcs_find32(const u32 *list,u32 n,u32 key)
{
    u32 lo=0,hi=n;
    while(lo<hi){u32 mid=(lo+hi)>>1;if(list[mid]<key)lo=mid+1u;else hi=mid;}
    return lo<n&&list[lo]==key?lo:~0u;
}
static u32 bcs_find16(const u16 *list,u32 n,u32 key)
{
    u32 lo=0,hi=n;
    while(lo<hi){u32 mid=(lo+hi)>>1;if(list[mid]<key)lo=mid+1u;else hi=mid;}
    return lo<n&&list[lo]==key?lo:~0u;
}
/* Apunta un nombre de patrón de dos palabras (giro vertical, giro horizontal, paleta y carácter) para la palabra
 * at de la memoria de VDP2. Si no cabe, escribe antes lo apuntado. */
static void bcs_name(BcScreen *s,u32 at,u32 attr,u32 page,u32 ch)
{
    u32 n=s->queued,*q;
    if(n==BCS_QUEUE){bcs_spill(s);n=0;}
    q=n<BCS_QUEUE_HOT?s->hot->queue[n]:s->queue[n-BCS_QUEUE_HOT];
    q[0]=at;
    q[1]=((((attr&0x40u)<<9)|((attr&0x20u)<<9)|(page+(attr&0x1fu)))<<16)|(ch&0xffffu);
    s->queued=n+1u;s->names_written++;
}
/* La casilla de VDP2, contada desde BCS_CELLS1, de una del fondo 1 (odd: columna impar); 0, la que va en blanco: el paquete no
 * la lleva. De las que no son de la letra el paquete lleva las dos mitades, o una si son iguales. */
static u32 bcs_char1(const BcScreen *s,u32 code,u32 odd)
{
    u32 i;
    if(code<BCS_FONT1)return 1u+code;
    i=bcs_find32(s->keys1,s->n1,code*2u+odd);
    if(i==~0u)i=bcs_find32(s->keys1,s->n1,(code*2u+odd)^1u);
    return i==~0u?0u:1u+BCS_FONT1+i;
}
/* Una casilla de un fondo que ha cambiado: su nombre de patrón (o sus cuatro, en el fondo 3). */
static void bcs_cell1(BcScreen *s,u32 col,u32 row,u32 code,u32 attr)
{
    const u32 ch=bcs_char1(s,code,col&1u);
    if(!ch){s->miss_bg++;BCS_MISSED_BG(1u,code*2u+(col&1u));}
    bcs_name(s,(BCS_NAMES1>>1)+2u*(row*64u+col),attr,0x20u,(BCS_CELLS1>>5)+ch);
}
static void bcs_cell2(BcScreen *s,u32 col,u32 row,u32 code,u32 attr)
{
    u32 i=bcs_find16(s->codes2,s->n2,code),c=0;
    if(i==~0u){s->miss_bg++;BCS_MISSED_BG(2u,code);}else c=s->char2[i];
    bcs_name(s,(BCS_NAMES2>>1)+((((row>>5)<<1)|(col>>5))<<11)+2u*((row&31u)*32u+(col&31u)),attr,0x40u,(BCS_CHARS2>>5)+4u*c);
}
static void bcs_cell3(BcScreen *s,u32 col,u32 row,u32 code,u32 attr)        /* col y row, ya de 0 a 31 */
{
    static const u16 none[4]={0,0,0,0};
    u32 i=bcs_find16(s->codes3,s->n3,code),d,fx=(attr>>5)&1u,fy=(attr>>6)&1u;const u16 *q=none;
    if(i==~0u){s->miss_bg++;BCS_MISSED_BG(3u,code);}else q=s->quad3+4u*i;
    for(d=0;d<4;d++){
        const u32 dx=d&1u,dy=d>>1,cx=col*2u+dx,cy=row*2u+dy,v=q[((dy^fy)<<1)|(dx^fx)];
        bcs_name(s,(BCS_NAMES3>>1)+((((cy>>5)<<1)|(cx>>5))<<11)+2u*((cy&31u)*32u+(cx&31u)),attr^((v&(BCS_QUAD_X|BCS_QUAD_Y))>>9),0x60u,
                 (BCS_CHARS3>>5)+4u*(v&BCS_QUAD_CHAR));      /* sus giros y los de la casilla se suman */
    }
}
/* Apunta los nombres del fondo which (1 a 3) que cambian en la ventana que se ve (la de bcv_cells). lo, hi: el
 * margen del desplazamiento por líneas, para el fondo 2. Los mapas van por columnas, en trozos de 32, 16 u 8
 * filas: cada trozo se compara de corrido, el mapa con lo escrito. */
static BCS_PART void bcs_layer(BcScreen *s,const BcvFrame *f,const u8 *gfxram,u32 which,int lo,int hi)
{
    BcvWindow w;const u8 *map=BCV_AT(gfxram,f->base[which]);u32 *shadow=which==1u?s->shadow1:s->shadow2;
    u32 bits=which==1u?5u:which==2u?4u:3u,in=(1u<<bits)-1u,c;
    bcv_window(f,which,which==2u?lo:0,which==2u?hi:0,&w);
    for(c=0;c<w.cols;c++){
        u32 col=(w.col+c)&63u,row=w.row&63u,left=w.rows;
        while(left){
            u32 run=in+1u-(row&in),index=(row&in)+(col<<bits)+((row&(63u&~in))<<6),r=row;
            const u8 *p=map+(index<<2);
            u32 *was=which==3u?s->hot->shadow3+(((col&31u)<<5)|(row&31u)):shadow+index;
            if(run>left)run=left;
            left-=run;row=(row+run)&63u;
            for(;;){
                u32 same=BCS_SAME(p,was,run),v;
                if(same==run)break;
                p+=4u*same;was+=same;r+=same;run-=same+1u;
                v=BCV_LONG(p);*was=v;
                if(which==1u)bcs_cell1(s,col,r,v>>16,v&0xffffu);
                else if(which==2u)bcs_cell2(s,col,r,v>>16,v&0xffffu);
                else bcs_cell3(s,col&31u,r&31u,(v>>16)&0x3fffu,v&0xffffu);
                if(!run)break;
                p+=4;was++;r++;
            }
        }
    }
}
/* ---- los textos ----
 * En el plano del fondo 1 no va el mapa tal cual: runtime/bc_fit.h mete en las 44 columnas que se ven lo que la placa enseña en
 * 48. Aquí shadow1 solo dice qué filas del mapa han cambiado; se rehacen los grupos de filas en los que están (los de antes y
 * los de ahora) y se apuntan las casillas que no son las que ya hay en el plano (BcScreen.text). El resultado es siempre el de
 * bce_screen, que es con lo que se compara en el PC. */
/* Quién escribe desde ahora en el plano: lo que se sabía de él, si no vale para el nuevo, se olvida. */
static void bcs_plane1(BcScreen *s,u32 what)
{
    const u32 was=s->plane1;u32 i,c;
    if(was==what)return;
    s->plane1=(u8)what;
    for(i=0;i<64u;i++)s->text_top[i]=0xffu;
    if(what==BCS_PLANE_MAP){for(i=0;i<64u*64u;i++)s->shadow1[i]=0xffffffffu;}
    else if(was!=BCS_PLANE_TEXT&&was!=BCS_PLANE_GRID)for(i=0;i<64u;i++)for(c=0;c<BCE_SEEN;c++)s->text[i][c]=0xffffffffu;
}
static void bcs_text_put(void *ctx,u32 row,const u32 *cells)
{
    BcScreen *s=ctx;u32 *was=s->text[row],c;
    for(c=0;c<BCE_SEEN;c++){
        const u32 v=cells[c];
        if(was[c]!=v){was[c]=v;bcs_cell1(s,c+BCE_FIRST,row,v>>16,v&0xffffu);}
    }
}
static BCS_PART void bcs_text(BcScreen *s,const BcvFrame *f,const u8 *gfxram,const BcvWindow *w)
{
    const u8 *map=BCV_AT(gfxram,f->base[1]);
    const u32 top=(w->row-BCE_ABOVE)&63u,n=BCE_AROUND;
    u8 redo[BCE_AROUND],now[BCE_AROUND],link[BCE_AROUND];   /* por fila: si hay que rehacerla; si va con la siguiente; o iba */
    u32 c,k,b,any=0;
    for(k=0;k<n;k++){
        const u32 row=(top+k)&63u;
        redo[k]=0;
        if(s->text_top[row]!=top){s->text_top[row]=(u8)top;s->text_link[row]=0;redo[k]=1;any=1;}
    }
    for(c=0;c<BCE_COLS;c++)for(k=0;k<n;){
        const u32 row=(top+k)&63u,index=bce_at(row,c);
        const u8 *p=map+(index<<2);u32 *was=s->shadow1+index,run=32u-(row&31u);
        if(run>n-k)run=n-k;
        while(run){
            const u32 same=BCS_SAME(p,was,run);
            k+=same;run-=same;p+=4u*same;was+=same;
            if(!run)break;
            *was++=BCV_LONG(p);p+=4;redo[k++]=1;run--;any=1;
        }
    }
    if(!any)return;
    for(k=0;k<n;k++){
        const u32 row=(top+k)&63u,old=s->text_link[row];
        now[k]=(u8)(k+1u==n?0u:redo[k]|redo[k+1u]?bce_linked(s->shadow1,row):old);
        link[k]=(u8)(old|now[k]);s->text_link[row]=now[k];
    }
    for(k=n-1u;k>=2u;k--)redo[k]|=redo[k-2u];         /* las vidas salen de dos filas más arriba (BCE_UP) */
    for(k=0;k+1u<n;k++)if(redo[k]&&link[k])redo[k+1u]=1;
    for(k=n-1u;k;k--)if(redo[k]&&link[k-1u])redo[k-1u]=1;
    for(k=0;k<n;k=b+1u){
        for(b=k;now[b];b++);
        if(redo[k])bce_group(s->shadow1,(top+k)&63u,b-k+1u,bcs_text_put,s);
    }
}
/* La tabla de desplazamiento por líneas del fondo 2 (se suma al desplazamiento del plano). Da el menor y el mayor
 * desplazamiento de la imagen, con signo (como bcv_line_range). Devuelve 1 si hace falta la tabla, que queda
 * apuntada para bcs_flush si cambia (o si hay otra esperando: la escrita puede cambiar mientras se compara con ella);
 * 0 si no hay líneas o todas llevan lo mismo: entonces basta sumarlo al desplazamiento del plano y no se toca. */
static BCS_PART u32 bcs_lines(BcScreen *s,const BcvFrame *f,const u8 *gfxram,int *lo,int *hi)
{
    const u8 *table,*p;u32 first,run,left,changed=s->lines_ready;int a,b;const u16 *now=s->hot->line_now;u16 *buf=s->hot->line_buf[s->lines_at];
    *lo=*hi=0;
    if(!f->lines)return 0;
    table=BCV_AT(gfxram,f->line_base);first=(BCV_Y0+f->line_first)&0x3ffu;  /* como bcv_line: 1.024 líneas que dan la vuelta */
    run=0x400u-first;if(run>BCV_H)run=BCV_H;
    p=table+(first<<1);a=b=(int)(short)BCV_WORD(p);
    for(left=BCV_H;left;left-=run,run=left,p=table){
        u32 n;
        for(n=run;n;n--,p+=2){const int v=(int)(short)BCV_WORD(p);if(v<a)a=v;if(v>b)b=v;}
    }
    *lo=a;*hi=b;
    if(a==b)return 0;
    run=0x400u-first;if(run>BCV_H)run=BCV_H;
    p=table+(first<<1);
    for(left=BCV_H;left;left-=run,run=left,p=table){
        u32 n;
        for(n=run;n;n--,p+=2){const u32 v=BCV_WORD(p)&0x7ffu;*buf++=(u16)v;changed|=v^*now++;}
    }
    if(changed)s->lines_pending=1;
    return 1;
}
#define BCS_NBG(which) ((which)==2u?0u:(which)==3u?1u:2u)
static void bcs_regs(const BcvFrame *f,BcsRegs *r)
{
    u32 k,i;
    for(i=0;i<3;i++){r->on[i]=0;r->priority[i]=0;r->scx[i]=r->scy[i]=0;}
    for(k=0;k<3;k++){
        u32 which=f->order[k],n,mask;
        if(!which)continue;
        n=BCS_NBG(which);mask=which==1u?0x1ffu:0x3ffu;
        r->on[n]=f->on[k];r->priority[n]=(u8)BCV_LAYER_PRIORITY(k);
        r->scx[n]=(u16)((BCV_X0+f->sx[which])&mask);r->scy[n]=(u16)((BCV_Y0+f->sy[which])&mask);
    }
    r->lines=(u8)(f->lines&&r->on[0]);r->dim=0;r->squash=0;
    for(i=0;i<8;i++)r->sprite[i]=(u8)BCV_CLASS_PRIORITY(f->cls[i]);
}

/* ---- la rejilla del menú ---- */
/* Sus dos paletas en la memoria de color: letra blanca, y amarilla lo elegido, con el borde negro. Los colores de la
 * letra del juego: 3 el relleno, 8 el borde de dentro y 9 el de fuera; 5 y 7, medios tonos de unas pocas. */
static void bcs_grid_colours(BcScreen *s)
{
    /* 2, 4 y 6: los que le faltaban a la letra pequeña, que va de 2 a 7 de arriba abajo (v0.4.7: los rótulos de STAGE SELECT). */
    static const u8 pen[9]={3,5,7,8,9,2,4,6,0};     /* el 0 de la placa (el 15 de Saturn) es la sombra de la letra pequeña */
    static const u16 colour[2][9]={{0x7fff,0x5294,0x318c,0x1084,0x0000,0x7fff,0x6739,0x4210,0x0000},
                                   {0x139f,0x0e54,0x092c,0x0842,0x0000,0x139f,0x0f39,0x0a90,0x0000}};
    BcScreenHot *h=s->hot;u32 lit,i;
    for(lit=0;lit<2u;lit++)for(i=0;i<9u;i++){
        const u32 to=BCV_CRAM(0x200u+(BCS_GRID_PALETTE+lit)*16u+pen[i]);
        if(h->cram[to]!=colour[lit][i]){h->cram[to]=colour[lit][i];h->cram_dirty[to>>9]|=1u<<((to>>4)&31u);}
    }
}
/* Y las del juego, otra vez: de lo copiado de la placa la última vez. */
static void bcs_grid_colours_back(BcScreen *s)
{
    BcScreenHot *h=s->hot;u32 i;
    for(i=(0x20u+BCS_GRID_PALETTE)*16u;i<(0x22u+BCS_GRID_PALETTE)*16u;i++){
        const u32 raw=(h->pal[i>>1]>>((i&1u)?0u:16u))&0xffffu,to=BCV_CRAM(i);const u8 *shade=s->shade[raw>>12];
        h->cram[to]=(u16)(shade[(raw>>8)&15u]|(shade[(raw>>4)&15u]<<5)|(shade[raw&15u]<<10));
        h->cram_dirty[to>>9]|=1u<<((to>>4)&31u);
    }
}
/* Lo que pide el menú para la imagen que viene: su rejilla (0: ninguna), qué se ve del juego y si va oscurecido. */
static void bcs_front(BcScreen *s,const u16 *grid,u32 cover,u32 dim)
{
    const u32 had=s->grid!=0;
    s->grid=grid;s->cover=(u8)cover;s->dim=(u8)(dim?BCS_DIM:0u);
    if(grid&&!had)bcs_grid_colours(s);
    if(!grid&&had)bcs_grid_colours_back(s);
}
/* Apunta las casillas de la rejilla que cambian, en el plano del fondo 1, y lo pone por delante de todo. map: el mapa
 * del fondo 1 del juego, o 0 si no hay que mirarlo (las casillas que se dejan son las de la última vez). */
static BCS_PART void bcs_grid(BcScreen *s,const u8 *map,BcsRegs *r)
{
    const u16 *cell=s->grid;u32 x,y,i;
    bcs_plane1(s,BCS_PLANE_GRID);
    for(y=0;y<BCS_GRID_ROWS;y++){
        const u32 row=(s->grid_row+y)&63u;u32 *was=s->text[row];
        for(x=0;x<BCS_GRID_COLS;x++,cell++){
            const u32 col=BCE_FIRST+x,g=*cell;
            u32 v;
            if(g==BCS_GRID_KEEP){if(map)s->grid_kept[x]=BCV_LONG(map+(bce_at(row,col)<<2));v=s->grid_kept[x];}
            else v=g?((g&0x7fffu)<<16)|(BCS_GRID_PALETTE+(g>>15)):BCS_GRID_BLANK;
            if(was[x]==v)continue;
            was[x]=v;
            if(v==BCS_GRID_BLANK)bcs_name(s,(BCS_NAMES1>>1)+2u*(row*64u+col),0,0x20u,BCS_CELLS1>>5);
            else bcs_cell1(s,col,row,v>>16,v&0xffffu);
        }
    }
    r->on[2]=1;r->priority[2]=7;r->scx[2]=(u16)(BCE_FIRST*8u);r->scy[2]=(u16)(s->grid_row*8u);r->dim=s->dim;
    for(i=0;i<8;i++)if(r->sprite[i]>6u)r->sprite[i]=6;     /* a igualdad con un fondo gana el objeto, así que no cambia nada */
}

/* ---- una imagen ---- */
/* Los registros y lo que cambia en los fondos, según está la placa (io: 0x200 bytes de 804000; pri_ctrl: el
 * registro de prioridades que se copió con la lista de objetos que se va a ver). Lo apuntado entra con bcs_ready y
 * bcs_flush. */
static void bcs_palette(BcScreen *s,const u8 *gfxram,const u8 *io);
static void bcs_frame(BcScreen *s,const u8 *io,u32 pri_ctrl,const u8 *gfxram,BcvFrame *f,BcsRegs *r)
{
    int lo,hi;u32 k;
    if(s->queued){                                  /* lo apuntado ya está escrito: sitio libre otra vez */
        BCS_LOCK();
        if(s->sent==s->queued){s->ready=0;s->sent=0;s->queued=0;}
        BCS_UNLOCK();
    }
    if(s->cover){                                   /* el juego corre sin que se vea: ni se mira (f no se toca) */
        *r=s->seen;
        if(s->cover==BCS_STILL){if(s->grid)bcs_grid(s,0,r);}
        else{r->on[0]=r->on[1]=r->on[2]=0;for(k=0;k<8;k++)r->sprite[k]=0;}
        return;
    }
    if(s->palette_owed){s->palette_owed=0;bcs_palette(s,gfxram,io);}
    bcv_frame(io,pri_ctrl,f);
    bcs_regs(f,r);
    if(!bcs_lines(s,f,gfxram,&lo,&hi)&&r->lines){   /* todas las líneas igual: va en el desplazamiento del plano */
        r->lines=0;r->scx[0]=(u16)((r->scx[0]+((u32)lo&0x7ffu))&0x3ffu);
    }
    r->squash=(u8)(r->on[0]&&!r->on[1]&&!r->lines&&f->sx[2]==BCS_SQUASH_SX&&f->sy[2]==BCS_SQUASH_SY);
    for(k=0;k<3;k++){
        if(!f->on[k])continue;
        if(f->order[k]==1u){
            BcvWindow w;
            if(s->grid)continue;
            bcv_window(f,1u,0,0,&w);
            if(w.col==BCE_FIRST&&w.cols==BCE_SEEN){bcs_plane1(s,BCS_PLANE_TEXT);bcs_text(s,f,gfxram,&w);continue;}
            bcs_plane1(s,BCS_PLANE_MAP);              /* la capa de los textos, movida de lado: no se ha visto nunca. Va tal cual */
        }
        bcs_layer(s,f,gfxram,f->order[k],lo,hi);
    }
    s->seen=*r;
    if(s->grid){
        BcvWindow w;
        bcv_window(f,1u,0,0,&w);s->grid_row=w.row&63u;
        bcs_grid(s,BCV_AT(gfxram,f->base[1]),r);
    }
}

/* ---- objetos ---- */
/* La casilla low del grupo g en una tabla: su puesto, o ~0. */
static u32 bcs_among(const u16 *at,const u8 *list,u32 g,u32 low)
{
    u32 lo=at[g],hi=at[g+1u];const u32 end=hi;
    while(lo<hi){const u32 mid=(lo+hi)>>1;if(list[mid]<low)lo=mid+1u;else hi=mid;}
    return lo<end&&list[lo]==low?lo:~0u;
}
/* El sitio de la casilla de objeto code (17 bits) en el paquete: de 0 a BCS_PINNED-1, fija; BCS_STORED + n, la n
 * del almacén; BCS_EMPTY, no pinta nada; ~0, no está, o es del almacén y no ha cabido. Los objetos de varias
 * casillas las llevan seguidas: antes de buscar se mira al lado de la última encontrada (near: su sitio). */
static u32 bcs_sprite_find(const BcsSprites *w,u32 code,u32 *near)
{
    u32 g=code>>8,low=code&0xffu,i=*near,a,b;
    if(i<BCS_STORED){                                   /* la última fue fija: sus vecinas, si son de este grupo */
        a=w->pin_at[g];b=w->pin_at[g+1u];
        if(i+1u>=a&&i+1u<b&&w->pin_lo[i+1u]==low){*near=i+1u;return i+1u;}
        if(i>a&&i<=b&&w->pin_lo[i-1u]==low){*near=i-1u;return i-1u;}
        if(i>=a&&i<b&&w->pin_lo[i]==low)return i;
    }else{                                              /* la última fue del almacén */
        u32 n=i-BCS_STORED,hit=~0u;
        const u16 *at=n>=w->stage?w->sto_at:w->who_at[n<w->from[1]?0u:n<w->from[2]?1u:n<w->from[3]?2u:3u];
        a=at[g];b=at[g+1u];
        if(n+1u>=a&&n+1u<b&&w->sto_lo[n+1u]==low)hit=n+1u;
        else if(n>a&&n<=b&&w->sto_lo[n-1u]==low)hit=n-1u;
        else if(n>=a&&n<b&&w->sto_lo[n]==low)hit=n;
        if(hit!=~0u&&((w->kept[hit>>3]>>(hit&7u))&1u))return *near=BCS_STORED+hit;
    }
    if(w->nempty&&code>=w->empty[0]&&code<=w->empty[w->nempty-1u])      /* las que no pintan nada son pocas */
        for(a=0;a<w->nempty;a++)if(w->empty[a]==code)return BCS_EMPTY;
    if((a=bcs_among(w->pin_at,w->pin_lo,g,low))!=~0u){*near=a;return a;}
    for(b=0;b<=w->seats;b++){                       /* las de la escena, y después las de cada personaje: alguna está en los dos */
        a=bcs_among(b?w->who_at[b-1u]:w->sto_at,w->sto_lo,g,low);
        if(a!=~0u&&((w->kept[a>>3]>>(a&7u))&1u))return *near=BCS_STORED+a;
    }
    return ~0u;
}
/* La lista de objetos de la placa a órdenes de VDP1, en dos pasos, porque el juego vuelve a escribir en ese banco
 * en cuanto corre: bcs_objects_take copia la lista (el banco que se ve, en el borrado vertical; objout: 400000) y
 * bcs_objects_put, que en la consola corre en el segundo SH-2, saca de la copia las órdenes. */
#define BCS_OBJECTS 1024u
typedef struct{
    u32 count,xo,yo;
    volatile u32 most;            /* cuántas casillas se ponen como mucho: BCS_LIST_TILES, o menos si VDP1 no llega */
    u32 again;                    /* la lista de antes no se ha mandado ni se va a mandar: esta va en su sitio */
    u32 entry[BCS_OBJECTS][2];    /* x << 16 | y, y código << 16 | atributos, como están en la placa */
}BcsObjects;
static BCS_PART void bcs_objects_take(BcsObjects *o,const u8 *list,const u8 *objout)
{
    u32 n,select=0;
    if(!o->most)o->most=BCS_LIST_TILES;
    o->xo=BCV_WORD(objout+8);o->yo=BCV_WORD(objout+10);
    for(n=0;n<BCS_OBJECTS;n++){
        u32 a=BCV_LONG(list+n*8u),b=BCV_LONG(list+n*8u+4u);
        if((a&0xffffu)>=0x8000u||(b&0xffffu)>=0xff00u)break;
        o->entry[n][0]=a;o->entry[n][1]=b;
        if(b==BCE_SELECT)select=1;
    }
    o->count=n;
    if(select)for(n=0;n<o->count;n++)               /* la pantalla de elegir: los nombres, que se vean enteros (bc_fit.h) */
        o->entry[n][0]+=(u32)bce_name(((o->entry[n][0]>>16)+64u-o->xo)&0x3ffu,o->entry[n][1])<<16;
    bce_texts(o->entry,o->count,o->xo,o->yo);       /* y los textos que se saldrían por los lados */
}
/* Compone la lista que no se usa: las órdenes de todas sus casillas, en w->tile. Devuelve cuántas ha puesto. A la
 * memoria de VDP1 las pasa bcs_objects_run.
 * En la placa la última entrada de la lista queda encima. Aquí se recorre del final al principio y las órdenes se
 * ponen de atrás adelante: VDP1 las pinta en el orden de la placa y, si no cupieran todas, se quedan fuera las de
 * debajo. Las casillas son las de bcv_objects.
 * Si la lista de antes no se ha mandado (again), las casillas que iba a subir no están en VDP1: sus sitios quedan vacíos, y se suben
 * solo las que necesite esta. Si se subieran también las otras, con mucho que subir cada lista retrasaría más a la siguiente. */
static BCS_PART u32 bcs_objects_put(BcsSprites *w,const BcsObjects *objects)
{
    u32 xo=objects->xo,yo=objects->yo,xoffs=64u-xo,yoffs=16u-yo,e,put=0,cut=0,miss=0,near=0;
    const u32 most=objects->most,again=objects->again;u32 now=again?w->now:++w->now,uploads=0,full=0;
    if(again){
        for(e=0;e<w->uploads;e++){
            const u32 c=w->upload[e]>>16;u16 *link=&w->head[w->owner[c]&(BCS_HASH-1u)];
            if(w->owner[c]==0xffffu)continue;       /* era del personaje que ha salido (bcs_fighter_out) */
            while(*link!=c)link=&w->next[*link];
            *link=w->next[c];w->owner[c]=0xffffu;w->stamp[c]=(u16)(now+1u);      /* vacío: el primero que se da */
        }
        w->uploaded-=w->uploads;
    }
    for(e=objects->count;e--;){
        u32 x=objects->entry[e][0]>>16,y=objects->entry[e][0]&0xffffu,colour=objects->entry[e][1]&0xffffu;
        u32 code=(objects->entry[e][1]>>16)+((y&0x6000u)<<3),word3=((x>>13)&7u)<<13|(colour&0x1fu)<<4;
        u32 fx=(colour>>5)&1u,fy=(colour>>6)&1u,nx=1,ny=1,nxs,nys,word0=(fx|(fy<<1))<<4;
        if(colour&0x80u){x+=xo;y+=yo;}
        if(colour&0xff00u){nx=((colour>>8)&15u)+1u;ny=((colour>>12)&15u)+1u;}
        for(nys=ny;nys--;){
            u32 sy=(y+nys*16u+yoffs)&0x3ffu;
            if(sy+15u<BCV_Y0||sy>=BCV_Y0+BCV_H)continue;
            for(nxs=nx;nxs--;){
                u32 sx=(x+nxs*16u+xoffs)&0x3ffu,t,slot,*order;
                if(sx+15u<BCV_X0||sx>=BCV_X0+BCV_W)continue;
                if(!(colour&0xff00u))t=code;
                else if(fy&&fx)t=code+(nx-1u)-nxs+0x10u*(ny-1u-nys);
                else if(fy)t=code+nxs+0x10u*(ny-1u-nys);
                else if(fx)t=code+(nx-1u)-nxs+0x10u*nys;
                else t=(code&~0xfu)+((code+nxs)&0xfu)+0x10u*nys;
                slot=bcs_sprite_find(w,t&0x1ffffu,&near);
                if(slot==BCS_EMPTY)continue;
                if(slot==~0u){miss++;BCS_MISSED(t&0x1ffffu);continue;}
                if(put>=most){cut++;continue;}
                if(slot>=BCS_STORED){                         /* del almacén: su sitio de caché, o uno que no se use */
                    u32 n=slot-BCS_STORED,chain=n&(BCS_HASH-1u),c=w->head[chain];
                    while(c!=0xffffu&&w->owner[c]!=n)c=w->next[c];
                    if(c==0xffffu){
                        /* de cuatro que se pueden quitar, la que más hace que no sale: sube menos que quitar siempre la
                         * siguiente, y también que quitar siempre la más antigua de todas */
                        u32 left=BCS_CACHE,look=4,age=1,hand=w->hand;
                        do{
                            const u32 old=(u16)(now-w->stamp[hand]);
                            if(old>age){age=old;c=hand;}
                            hand=hand+1u==BCS_CACHE?0u:hand+1u;
                        }while(--left&&(c==0xffffu||--look));
                        if(c==0xffffu){full++;continue;}
                        w->hand=hand;
                        if(w->owner[c]!=0xffffu){              /* sale de la cadena de la casilla que tenía */
                            u16 *link=&w->head[w->owner[c]&(BCS_HASH-1u)];
                            while(*link!=c)link=&w->next[*link];
                            *link=w->next[c];
                        }
                        w->owner[c]=(u16)n;w->next[c]=w->head[chain];w->head[chain]=(u16)c;
                        w->upload[uploads++]=(c<<16)|n;
                    }
                    w->stamp[c]=(u16)now;
                    slot=BCS_PINNED+c;
                }
                order=w->tile[BCS_LIST_TILES-1u-put];put++;
                order[0]=word0<<16;                           /* sprite normal, y sus giros; detrás va la siguiente */
                order[1]=0x00800000u|word3;                   /* 16 colores por banco, sin código de final, el 0 no pinta;
                                                               * prioridad de la placa y paleta */
                order[2]=(((BCS_TEXTURES+slot*128u)>>3)<<16)|0x0210u;                      /* su casilla; 16x16 */
                order[3]=(((u32)((int)sx-(int)BCV_X0)&0xffffu)<<16)|((u32)((int)sy-(int)BCV_Y0)&0xffffu);
            }
        }
    }
    w->uploads=uploads;w->uploaded+=uploads;w->cache_full+=full;
    w->count=put;if(!again)w->list^=1u;
    w->miss_spr+=miss;w->cut_tiles+=cut;w->sprites_listed+=put;
    return put;
}
/* Las subidas apuntadas: cada casilla del almacén (origin y where, de BcsStore), descomprimida, a su sitio de
 * caché de VDP1; las de sitios seguidos, juntas. */
static BCS_PART void bcs_uploads_run(bcs_word *vram1,const u8 *origin,const u32 *where,const BcsSprites *w,u32 (*room)[32])
{
    const u32 count=w->uploads;u32 i,q,r,first=0,held=0;
    for(i=0;i<count;i++){
        const u32 what=w->upload[i],slot=what>>16;
        const u8 *mask=origin+where[what&0xffffu],*from=mask+8;
        u32 *to;
        if(held&&(slot!=first+held||held==BCS_ROOM_TILES)){
            BCS_VRAM1_PUT(vram1,BCS_TEXTURES+(BCS_PINNED+first)*128u,room[0],held*128u);
            held=0;
        }
        if(!held)first=slot;
        to=room[held++];
        for(q=0;q<4u;q++,mask+=2){                     /* cuatro filas por palabra de máscara */
            u32 m=BCV_WORD(mask);
            for(r=0;r<4u;r++,m<<=4,to+=2){
                u32 a=0,b=0;
                if(m&0x8000u){a=BCV_WORD(from)<<16;from+=2;}
                if(m&0x4000u){a|=BCV_WORD(from);from+=2;}
                if(m&0x2000u){b=BCV_WORD(from)<<16;from+=2;}
                if(m&0x1000u){b|=BCV_WORD(from);from+=2;}
                to[0]=a;to[1]=b;
            }
        }
    }
    if(held)BCS_VRAM1_PUT(vram1,BCS_TEXTURES+(BCS_PINNED+first)*128u,room[0],held*128u);
}
/* Manda a VDP1 lo que ha dejado bcs_objects_put: las órdenes, las casillas que faltan y, cuando está todo, el enlace, que son dos
 * saltos: de las coordenadas locales de la lista a la primera casilla puesta, y de la orden 0 a esta lista. Las órdenes van
 * delante porque son lo que más ocupa: si la imagen siguiente empieza a medias, lo que falte por escribir se lo quita a VDP1.
 * w puede ser otra vista de la misma memoria: en la consola el procesador principal lo lee sin caché, porque lo ha
 * escrito el otro. room: BcsSprites.room, esa sí por donde escribe quien llama. */
static BCS_PART void bcs_objects_run(bcs_word *vram1,const u8 *origin,const u32 *where,const BcsSprites *w,u32 (*room)[32])
{
    const u32 count=w->count,at=w->list?BCS_LIST_B:BCS_LIST_A,first=at+(BCS_LIST_TILES+1u-count)*32u;
    if(count)BCS_VRAM1_PUT(vram1,first,w->tile[BCS_LIST_TILES-count],count*32u);
    if(w->uploads)bcs_uploads_run(vram1,origin,where,w,room);
    BCS_LONG_STORE(vram1+(at>>1),0x100a0000u|(first>>3));
    BCS_LONG_STORE(vram1,0x10090000u|(at>>3));
}

/* ---- color ---- */
/* El juego ha escrito la base de la paleta: la placa copia entonces las páginas encendidas (como bc_palette_copy,
 * validada contra MAME). Aquí van a la copia de la memoria de color las cuatro primeras páginas; lo que cambia
 * queda marcado para subirlo en el borrado vertical. Se compara de corrido con lo copiado la vez anterior; donde algo
 * cambia, se mira de color en color hasta el final de esa paleta de 16. */
static void bcs_colour(BcScreen *s,u32 index,u32 raw)
{
    BcScreenHot *h=s->hot;const u32 to=BCV_CRAM(index);const u8 *shade=s->shade[raw>>12];
    h->cram[to]=(u16)(shade[(raw>>8)&15u]|(shade[(raw>>4)&15u]<<5)|(shade[raw&15u]<<10));
    h->cram_dirty[to>>9]|=1u<<((to>>4)&31u);
    s->colours_changed++;
}
static BCS_PART void bcs_palette(BcScreen *s,const u8 *gfxram,const u8 *io)
{
    BcScreenHot *h=s->hot;
    u32 start=bcv_base(BCV_WORD(io+0x10a),0x400u),at=start,control=BCV_WORD(io+0x170),page,i;
    if(s->cover==BCS_STILL){s->palette_owed=1;return;}     /* la imagen quieta conserva sus colores */
    s->palette_copies++;
    for(page=0;page<6;page++){
        if(control&(1u<<page)){
            if(page<4u&&BCG_USED(at>>14)){
                const u8 *from=BCV_AT(gfxram,at);u32 *copy=h->pal+page*0x100u;
                for(i=0;(i+=BCS_SAME(from+4u*i,copy+i,0x100u-i))<0x100u;)
                    do{
                        const u32 now=BCV_LONG(from+4u*i),old=copy[i],index=page*0x200u+2u*i;
                        copy[i]=now;
                        if((now^old)>>16)bcs_colour(s,index,now>>16);
                        if((now^old)&0xffffu)bcs_colour(s,index+1u,now&0xffffu);
                    }while(++i&7u);
            }
            at+=0x400u;
        }else if(at!=start)at+=0x400u;
    }
    if(s->grid)bcs_grid_colours(s);
}
#endif
