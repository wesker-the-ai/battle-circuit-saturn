/* Battle Circuit en Saturn: la lógica del juego y, con BC_VIDEO, su imagen y, con BC_SOUND, su sonido (fase 4).
 *
 * Carga del CD el programa del juego (BC.ROM: imagen única, páginas con las dos vistas y tramos de instrucciones
 * para el intérprete; tools/saturn_image.py), el código traducido que va en el cartucho (CODE.BIN) y la prueba
 * (TEST.BIN: cuántas interrupciones dar, EEPROM inicial y guion de entradas), monta la máquina común
 * (runtime/bc_machine.h: la misma fuente que la ejecución libre del PC) y arranca el juego desde su reset. Al ir a
 * dar la interrupción pedida, se para. El registro queda en memoria; el lanzador del emulador la vuelca y
 * tools/saturn_run.py lo compara con el del PC (tools/free_run.py): mismas entradas, mismas sumas.
 *
 * Memoria de este primer arranque (el reparto con números medidos, en docs/fase4-capa-saturn.md):
 *   cartucho de 4 MB  02400000  código traducido, lo que ocupe en sectores enteros; detrás, la imagen del
 *                               programa, empaquetada (cada página de 64 KiB, donde diga la tabla de BC.ROM);
 *                               detrás, lo que quede
 *   RAM alta          06004000  este programa, el intérprete, el despachador, la RAM de trabajo del juego y las
 *                               pilas nativas de las tareas
 *   RAM baja          00200000  RAM de vídeo y de objetos de la placa, la otra vista de las páginas que llevan dos,
 *                               el guion y el registro; lo que queda, para el almacén de casillas de objeto
 * Con BC_VIDEO, el almacén de casillas de objeto (runtime/bc_screen.h) son dos tramos: lo que queda de la RAM baja
 * y lo que queda del cartucho detrás de la imagen.
 * Las páginas sin nada apuntan a la ROM de la consola: leer da lo que haya y escribir no hace nada. En el PC esas
 * páginas están protegidas, así que una ejecución que allí termina no las toca.
 *
 * Fondo de la pantalla: azul cargando, verde oscuro en marcha, verde claro terminado, rojo parado (bc_diag).
 * Con BC_VIDEO, en marcha y terminado el fondo es negro y se ve el juego: fondos en VDP2 y objetos en VDP1, con
 * los gráficos de cada escena cargados del disco (PACKS.BIN). Lo que se escribe en la memoria de vídeo es fuente
 * común con el comprobador del PC (runtime/bc_screen.h); aquí están los registros, el disco y los momentos. Mientras
 * carga, al principio y entre escenas, se ve NOW LOADING.
 *
 * EN UNA CONSOLA DE VERDAD hay cosas que en el emulador no pasan nunca: el cartucho puede faltar o no aguantar el ritmo
 * (saturn/bc_cart.h); una lectura puede llegar mal, y entonces se repite (LOAD_TRIES); el segundo SH-2 puede no contestar, y
 * entonces su trabajo lo hace el principal (slave_wait). Si aun así el programa se para, lo que se sabe del fallo sale en la
 * pantalla con letras (panel_report, saturn/bc_panel.h).
 *
 * Con BC_SOUND, los efectos suenan por el SCSP (muestras de SOUND.BIN: un juego fijo, cargado al arrancar, y otro por
 * escena, que se cambia con los gráficos) y la música se pide al CD por pistas. La regla (qué voz, qué se corta, qué
 * no entra) es fuente común con el simulador del PC (runtime/bc_sound.h); aquí están los registros y el disco.
 *
 * Con BC_MENU, el juego lleva la portada de la versión de Saturn (runtime/bc_front.h: Game Start y Options, sin monedas):
 * los mandos pasan por ella, un ajuste de los que el juego lee al encender reinicia la máquina sin que se vea, y los
 * ajustes y la clasificación se guardan en la memoria de la consola. Es fuente común con el PC (tools/menu_check.py).
 *
 * Se compila con -ffixed-r14: r14 es R, el puntero a los registros del 68000, como en el código traducido. Las
 * rutinas que libyaul llama desde una interrupción (video_blank_in, count_blank, pads_set) no usan R, y pasan por
 * bc_interrupt, que guarda el resultado del multiplicador. */
typedef unsigned char u8;typedef unsigned short u16;typedef unsigned int u32;
typedef signed char s8;typedef short s16;typedef int s32;
typedef struct{u32 d[8];u32 a[8];u32 ccz,ccn,ccc,ccv,ccx;}Cpu;
register Cpu *R __asm__("r14");
#include <yaul.h>
#include <string.h>
#undef SR                               /* libyaul llama SR a un registro; aquí es el del 68000 */

#define LOW __attribute__((section(".low_bss"),aligned(32)))
#define CART 0x02400000u
#define CART_BYTES 0x00400000u
#define IMAGE_PAGES 64u                 /* páginas de 64 KiB que puede tener la imagen del programa */
#ifndef BC_OP_END
#error "falta BC_OP_END: hasta dónde va seguida la imagen (tools/build_saturn.py lo toma de image.json)"
#endif
#ifndef TASK_STACK
#define TASK_STACK 12288u
#endif
#define TWO_MAX 1u                      /* páginas con las dos vistas que caben (64 KiB cada una) */
/* El guion se lee del disco por tramos: 30 sectores, 5.120 registros. Un disco de juego (BC_PADS: las entradas
 * son los mandos y el guion no se mira) puede llevar el tramo más corto, 6.144, y así deja más RAM baja al
 * almacén de casillas de objeto; lo mismo con M_LOG, M_COARSE y REC_ROOM, que solo sirven a las pruebas. */
#ifndef SCRIPT_CHUNK
#define SCRIPT_CHUNK 61440u
#endif
#if (SCRIPT_CHUNK%2048u)||(SCRIPT_CHUNK%12u)
#error "SCRIPT_CHUNK tiene que ser múltiplo de un sector y de un registro del guion: múltiplo de 6144"
#endif
#define SPANS_ROOM 0x2000u

static Cpu cpu;
u8 RAMB[0x10000] __attribute__((aligned(4)));
/* La RAM de vídeo de la placa, por páginas de 64 KiB (runtime/bc_gfxram.h):
 *   900000  en la RAM alta: lleva los mapas de los fondos 1 y 2, que se repasan en cada imagen. Los dos bancos suyos que
 *           el juego no usa, 900000 y 908000, guardan lo que hay escrito de cada uno de esos mapas en la pantalla
 *           (runtime/bc_screen.h, shadow1 y shadow2)
 *   910000  en la RAM baja
 *   920000  de ella el juego solo usa el último banco, 92C000: es el que va detrás de la página anterior. La página
 *           empieza, por tanto, tres bancos antes, encima de ella
 * Con el código traducido acortado (BC_SHORT) hay sitio en la RAM alta para las tres, y van seguidas: un puntero ya
 * resuelto (runtime/bc_short.h) puede pasar de 90FFFF a 910000, como hace el juego al borrar los mapas. */
#define GFX_REST 0x14000u                           /* las páginas 910000 y 920000 */
#ifdef BC_SHORT
static u8 GFX_HIGH[0x10000u+GFX_REST] __attribute__((aligned(32)));
#define GFX_LOW (GFX_HIGH+0x10000u)
#else
static u8 GFX_HIGH[0x10000] __attribute__((aligned(32)));
static u8 GFX_LOW[GFX_REST] LOW;
#endif
static u8 QRAM[0x2000] LOW,OBJ0[0x2000] LOW,OBJ1[0x2000] LOW,XRAM[0x4000] LOW;
static u8 TWO[TWO_MAX][0x10000] LOW,SPANS[SPANS_ROOM] LOW;
#ifndef BC_MENU                         /* con la portada las entradas son siempre las de los mandos */
static u8 SCRIPT[SCRIPT_CHUNK+12u] LOW;
#endif
static u8 IO[0x200] __attribute__((aligned(4))),OBJOUT[16] __attribute__((aligned(4)));
/* Un sector para lo que se lee al arrancar. Después se queda con el directorio de SOUND.BIN (sound_scene). */
static u8 sector[2048] __attribute__((aligned(32)));

/* ---- lo que se lee desde fuera (tools/saturn_run.py lo busca por su nombre) ---- */
enum{D_MAGIC,D_PHASE,D_ERROR,D_VALUE,D_TEXT,D_PROGRESS,D_BLANKS,D_BEGAN,D_ENDED,D_STACK_FREE,D_CD_AGAIN,D_TASKS,
     D_FAULT_PC,D_FAULT_KIND,D_CODE_BYTES,D_IMAGE_BYTES,D_STOP,D_SCRIPT_BYTES,D_KERNEL_SP,D_TASK_STACK,D_TWOS,D_FIX_SPANS,
     D_FINAL_SUM,D_SCRIPT_LOADS,D_LATE,D_PADS,D_REC_BYTES,D_REC_FULL,
     D_VIDEO,D_PACKS,D_NO_PACK,D_MISS_BG,D_MISS_SPR,D_CUT,D_NAMES,D_LISTED,D_PAL_COPIES,D_COLOURS,D_LOAD_BLANKS,D_SCENE,
     D_QUEUE_FULL,D_FLUSH_LATE,D_SLAVE_WAITS,D_SLAVE_AGAIN,D_OBJECTS_LATE,D_V1_LONGS,D_V1_DMAS,
     D_UPLOADS,D_UPLOADS_MAX,D_CACHE_FULL,D_STORE_KEPT,D_STORE_BYTES,
     D_SND_ORDERS=52,D_SND_STARTED,D_SND_REJECTED,D_SND_UNKNOWN,D_SND_PHANTOM,D_SND_CUT,D_SND_MUSICS,D_SND_SYSTEM,D_SND_LOST,
     D_SND_DEFERRED,D_SND_IDLE,D_SND_CHAIN,D_SND_LOADS,D_SND_LOAD_BLANKS,D_CD_COMMANDS,D_CD_STATUS,D_CD_AGAIN_PLAY,
     D_CD_RESTS,D_CD_ERROR,D_CD_LOOKS,D_CD_PLAYING,D_CD_ORDERS,D_CD_RESUMED,D_CD_FROM_TOP,D_CD_GAVE_UP,D_CD_RESUME_AT,
     D_SCENE_WAITS,D_STORE_ROOM,D_HELD_PACKS,D_MENU_TOTAL,D_MENU_RESTARTS,D_MENU_STATE,D_MENU_MEMORY,D_MENU_BLANKS,
     D_MENU_SETS,D_CART,D_LOAD_AGAIN,D_CRAM_LATE,D_SLAVE_OFF,D_FIFTY,D_REGS_LATE,D_LINKS_LATE,D_LINKS_EARLY,
     D_V1_SHORT,D_V1_MOST,D_LINKS_SKIPPED,D_PACKS_READ,D_PACKS_MID,
     D_PAUSES,D_PAUSE_SIGNS,D_UNLOCKS,D_SIGNS_LOADING,D_SIGNS_WAIT,D_WAIT_BLANKS,D_COUNT=106};
/* D_PHASE: 1 arrancado, 2 archivos encontrados, 3 cargado, 4 en marcha, 5 terminado, 6 parado por un fallo.
 * D_BLANKS cuenta barridos verticales; D_BEGAN y D_ENDED, los que iban al empezar y al acabar el juego.
 * D_STACK_FREE: lo menos que le ha sobrado a una pila de tarea, en bytes.
 * Con BC_VIDEO: D_VIDEO imágenes preparadas; D_PACKS cargas de gráficos (de ellas, D_PACKS_MID las de un personaje que entra a
 * mitad de una escena), D_PACKS_READ los paquetes que han llevado entre todas (de ellos, D_HELD_PACKS los que
 * esperaban en el almacén, sin leer del disco) y D_LOAD_BLANKS los barridos; D_SIGNS_LOADING y D_SIGNS_WAIT, las veces que
 * ha salido cada rótulo de carga, NOW LOADING y PLEASE WAIT (video_sign), y D_WAIT_BLANKS, los barridos de las cargas de
 * gráficos con el segundo; D_NO_PACK cambios a una
 * escena sin paquete; D_MISS_BG y D_MISS_SPR casillas de fondo y de objeto que no estaban en el paquete (salen en
 * blanco); D_CUT objetos que no han cabido en la lista; D_SCENE la escena;
 * D_QUEUE_FULL veces que los nombres de patrón no cabían apuntados y se han escrito antes del borrado vertical;
 * D_FLUSH_LATE imágenes que esperaban al borrado cuando ha llegado la siguiente; D_SLAVE_WAITS veces que el
 * segundo SH-2 no había acabado la lista de objetos al llegar la imagen siguiente y D_SLAVE_AGAIN veces que ha
 * habido que volver a avisarle; D_LINKS_EARLY listas de objetos mandadas en cuanto estaban y VDP1 había acabado (objects_send),
 * D_OBJECTS_LATE las que ha tenido que mandar el borrado, y D_LINKS_LATE las que han acabado de mandarse
 * cuando VDP1 ya había empezado (se ven una imagen más tarde); D_V1_LONGS palabras largas mandadas a VDP1 por DMA y D_V1_DMAS en cuántas
 * transferencias; D_UPLOADS casillas de objeto subidas del almacén a VDP1, D_UPLOADS_MAX las más subidas de una
 * vez y D_CACHE_FULL las que no se han pintado por no quedar sitio de caché libre; D_STORE_KEPT casillas que hay
 * en el almacén con el paquete cargado, D_STORE_BYTES lo que ocupan con su tabla y D_STORE_ROOM lo que mide el
 * almacén (lo que queda de la RAM baja más lo que queda del cartucho).
 * Con BC_SOUND: de D_SND_ORDERS a D_SND_CHAIN, los contadores de runtime/bc_sound.h en su orden (órdenes, muestras
 * arrancadas, órdenes que no entran, desconocidas, sin muestra cargada, sonidos cortados, músicas, de sistema,
 * perdidas, arranques dejados para la imagen siguiente, las que no hacen nada y la suma de lo escrito en las voces);
 * D_SND_LOADS cambios de tabla y muestras de escena y D_SND_LOAD_BLANKS los barridos que han llevado; D_CD_COMMANDS
 * órdenes de música mandadas al lector, D_CD_STATUS lo último que ha dicho (estado y pista) y D_CD_AGAIN_PLAY veces
 * que ha habido que repetirle la orden de tocar (por no sonar, o porque una carga la paró); D_CD_RESTS veces que ha
 * habido que parar la música para leer datos, D_CD_ERROR la última orden de lectura rechazada (paso y respuesta),
 * D_CD_LOOKS miradas al lector con una música pedida y D_CD_PLAYING las que lo han visto tocando esa pista;
 * D_CD_ORDERS órdenes de música del juego (las que cuenta también el PC); D_CD_RESUMED veces que, después de una
 * lectura, la música ha seguido donde iba, D_CD_RESUME_AT el último sector desde el que ha seguido y D_CD_FROM_TOP
 * veces que ha vuelto a empezar (no había llegado a sonar, o el lector no ha llegado al sitio); D_CD_GAVE_UP músicas
 * que se han dejado por no sonar después de repetir la orden. D_SCENE_WAITS: interrupciones con un cambio de nivel
 * a medias (runtime/bc_scene.h).
 * Con BC_MENU: D_MENU_TOTAL interrupciones desde que se enciende (D_STOP las cuenta también así; las del registro, desde
 * el último reinicio); D_MENU_RESTARTS reinicios; D_MENU_STATE la fase de la portada, si el menú está abierto (bit 8),
 * qué se ve del juego (bits 16 y 17), si la partida está en pausa (bit 24), si FREE PLAY está abierto (bit 25) y el aviso de
 * que se ha abierto (bits 26 y 27: 1 por dar, 2 en pantalla); D_MENU_MEMORY lo último que ha contestado la memoria de la consola (1 a 5, como la
 * nota del menú; más el resultado de la BIOS en el segundo byte), D_MENU_BLANKS los barridos del último reinicio, desde que se
 * pide hasta que vuelve a verse el juego, y D_MENU_SETS qué archivos están abiertos: el de paquetes (bit 0) y el de sonido
 * (bit 8), a 1 los japoneses; D_PAUSES las veces que se ha parado la partida, D_PAUSE_SIGNS las que el rótulo LIMIT TIME
 * estaba y ha pasado a decir PAUSE (runtime/bc_pause.h) y D_UNLOCKS las que se ha abierto FREE PLAY.
 * D_CART, el cartucho (saturn/bc_cart.h): el ritmo al que se lee, las veces que no ha pasado la prueba (segundo byte) y su
 * identificador (tercero). D_LOAD_AGAIN: cargas repetidas porque lo leído no estaba bien. D_CRAM_LATE: veces que los colores
 * han acabado de subir fuera del borrado vertical (en una consola se ven puntos). D_SLAVE_OFF: el segundo SH-2 no contestaba y
 * su trabajo lo hace el principal; si ha sido por una excepción, queda en D_FAULT_PC y D_FAULT_KIND. D_REGS_LATE: imágenes con
 * los registros o los nombres puestos cuando ya no era el borrado (saldría partida). D_V1_SHORT: imágenes que VDP1 no ha
 * acabado de pintar a tiempo, y D_V1_MOST, las casillas que se le piden como mucho, según lo deprisa que pinta (objects_drawn,
 * objects_timely). D_LINKS_SKIPPED: listas de objetos que no se han mandado porque, cuando ha llegado la siguiente, VDP1 aún no había
 * acabado de pintar (video_frame). */
volatile u32 bc_diag[D_COUNT]={0x42434431u};
/* Lo que tiene que sumar CODE.BIN una vez en el cartucho, y el código de este programa en la RAM alta: lo escribe
 * tools/build_saturn.py en A.BIN después de enlazar ("SUM1" en la primera palabra; con "SUM0" no se comprueba). Palabras:
 * marca; bytes y suma de CODE.BIN; bytes y suma del código de A.BIN, que además sirve para saber qué disco es. */
volatile u32 bc_load_sums[6]={0x53554d30u,0,0,0,0,0};

#define BACK ((volatile u16 *)VDP2_VRAM_ADDR(3,0x01fffe))
static void colour(unsigned r,unsigned g,unsigned b){*BACK=(u16)(0x8000u|(b<<10)|(g<<5)|r);}
/* Lo que corre pocas veces y no tiene prisa: aparte y pequeño, que en la RAM alta queda poco sitio. */
#define SELDOM __attribute__((noinline,cold,optimize("Os")))
/* Y lo que, además, solo corre con el cartucho ya cargado y comprobado (todo lo que viene después de load_all): en él.
 * Ahí van las cargas de escena, sus rótulos, la memoria de la consola y la pausa (fase 6: con ellas la RAM alta no dejaba
 * el margen de la pila principal). */
#define SELDOM_CART __attribute__((section(".cart_data"),noinline,cold,optimize("Os")))
static void halt(void) __attribute__((noreturn));
static void halt(void){for(;;)__asm__ volatile("nop");}
static void boot_fail(const char *text,u32 value) __attribute__((noreturn));
#define UNCACHED(p) (*(volatile u32 *)((uintptr_t)(p)|0x20000000u))     /* lo que escribe un procesador y mira el otro */
u32 bc_fault_regs[17];                  /* los registros al saltar la excepción: r0 a r15 y PR (saturn/bc_co.S) */
static void panel_report(const char *text,u32 value);
/* La clase de la parada, que es lo que se le dice a quien juega (panel_report): no se puede leer el disco, sus archivos no
 * valen, lo cargado no es lo que tenía que ser o, si nadie dice otra cosa, el juego se ha parado. */
enum{STOP_READ,STOP_FILES,STOP_DATA,STOP_HALT};
static u8 stop_kind=STOP_HALT;
#define boot_fail_as(kind,text,value) (stop_kind=(kind),boot_fail(text,value))
static void boot_fail(const char *text,u32 value)
{
    static u8 again;
    bc_diag[D_TEXT]=(u32)(uintptr_t)text;bc_diag[D_VALUE]=value;bc_diag[D_ENDED]=bc_diag[D_BLANKS];bc_diag[D_PHASE]=6;
    if(!bc_diag[D_FAULT_KIND])bc_fault_regs[16]=(u32)(uintptr_t)__builtin_return_address(0);
    colour(31,0,0);
    if(!again){again=1;panel_report(text,value);}       /* si lo que falla es el aviso, queda la pantalla en rojo */
    halt();
}
/* Excepciones del SH-2 (instrucción ilegal 4, en hueco de retardo 6, error de dirección 9): saturn/bc_co.S. Las del segundo
 * procesador llegan con 10 (hexadecimal) más: lo apunta y se para; el principal lo echará de menos (slave_wait). */
extern void bc_fault_4(void),bc_fault_6(void),bc_fault_9(void),bc_fault_14(void),bc_fault_16(void),bc_fault_19(void);
void bc_fault(u32 pc,u32 kind)
{
    if(kind>=0x10u){UNCACHED(&bc_diag[D_FAULT_PC])=pc;UNCACHED(&bc_diag[D_FAULT_KIND])=kind;halt();}
    bc_diag[D_FAULT_PC]=pc;bc_diag[D_FAULT_KIND]=kind;
    boot_fail("excepcion del SH-2",pc);
}

/* ---- pilas nativas de las tareas ---- */
extern void bc_co_switch(void **save,void *const *load);extern void bc_co_first(void);
extern void bc_co_restart(u32 sp,void (*routine)(void)) __attribute__((noreturn));
extern void bc_interrupt(void *routine);            /* para lo que se llama desde una interrupción */
#define BC_INTERRUPT(routine) bc_interrupt,(void *)(uintptr_t)(routine)
static void *kernel_sp,*task_sp[16];
static u8 task_stack[16][TASK_STACK] __attribute__((aligned(8)));static u8 task_used[16];
static void k_task_main(int slot);
static void task_entry(int slot){k_task_main(slot);boot_fail("la rutina de una tarea ha vuelto",(u32)slot);}
static u32 stack_free(int slot){u32 n=0;const u8 *p=task_stack[slot];while(n<TASK_STACK&&p[n]==0xa5u)n++;return n;}
static void stacks_measure(void)
{
    int i;
    for(i=0;i<16;i++)if(task_used[i]){u32 f=stack_free(i);if(f<bc_diag[D_STACK_FREE])bc_diag[D_STACK_FREE]=f;}
}
/* La pila nueva queda como la deja bc_co_switch: r8 la rutina, r9 su argumento, r14 los registros del 68000. */
static void co_create(int slot)
{
    u32 *sp=(u32 *)(void *)(task_stack[slot]+TASK_STACK);
    if(task_used[slot]){u32 f=stack_free(slot);if(f<bc_diag[D_STACK_FREE])bc_diag[D_STACK_FREE]=f;}
    memset(task_stack[slot],0xa5,TASK_STACK);task_used[slot]=1;
    *--sp=(u32)(uintptr_t)bc_co_first;*--sp=(u32)(uintptr_t)R;
    *--sp=0;*--sp=0;*--sp=0;*--sp=0;
    *--sp=(u32)slot;*--sp=(u32)(uintptr_t)task_entry;
    task_sp[slot]=sp;bc_diag[D_TASKS]++;
}
#define K_CO_CREATE(slot) co_create(slot)
#define K_CO_ENTER(slot) do{bc_co_switch(&kernel_sp,&task_sp[slot]);\
    if(*(const volatile u32 *)(const void *)task_stack[slot]!=0xa5a5a5a5u)boot_fail("pila de tarea agotada",(u32)(slot));}while(0)
#define K_CO_LEAVE() bc_co_switch(&task_sp[cur_slot],&kernel_sp)
#define K_CO_DELETE(slot) ((void)0)
#define M_KERNEL_BEGIN() do{register u32 sp_ __asm__("r15");bc_diag[D_KERNEL_SP]=sp_;}while(0)

/* ---- la máquina común ---- */
static void run_done(void) __attribute__((noreturn));
#define M_GFX_PAGE(i) ((i)==0?GFX_HIGH:(i)==1?GFX_LOW:GFX_LOW+0x4000)
#define M_QRAM QRAM
#define M_OBJ0 OBJ0
#define M_OBJ1 OBJ1
#define M_OBJOUT OBJOUT
#define M_IO IO
#define M_XRAM XRAM
#define M_JUNK ((u8 *)(uintptr_t)0x20000000u)
#define M_FAIL(text,value) boot_fail(text,value)
#define M_DONE() run_done()
#define M_BE32(p) (*(const u32 *)(const void *)(p))
#ifndef M_LOG
#define M_LOG 32768
#endif
#define M_LOG_ATTR __attribute__((section(".low_bss"),aligned(32),used))
#define M_HEAD_ATTR __attribute__((used))
#define M_TIME() ((bc_diag[D_BLANKS]<<16)|cpu_frt_count_get())
#ifdef BC_PADS
#ifndef BC_PACED
#error "BC_PADS necesita BC_PACED: los mandos se leen una vez por barrido"
#endif
/* ---- mandos de Saturn ----
 * Entran por donde el juego los espera: las tres palabras de entrada de la placa (804000, 804010 y 804020), que
 * el juego lee en su interrupción. Hasta cuatro (saturn/bc_pads.h); el juego solo mira el tercero y el cuarto si está
 * ajustado a cuatro jugadores.
 * Con BC_MENU pasan antes por la portada. Sin ella (los discos de pruebas), A golpe, B salto, C los dos a la vez, Start
 * empezar y Z moneda.
 * Cada cambio queda apuntado en REC: sin portada, con el formato del guion (interrupción, tres palabras); con ella, los
 * cuatro mandos (interrupción desde que se enciende, cuatro palabras con los bits de runtime/bc_front.h), que es lo que
 * lee tools/host/bc_free.c con --menu. tools/saturn_run.py lo saca del volcado y el PC repite la partida. */
#include "bc_front.h"
#include "bc_pads.h"
#ifndef REC_ROOM
#define REC_ROOM (16384u*12u)
#endif
u8 REC[REC_ROOM] LOW;
static void rec_add(u32 irq,const u32 *in)
{
    u32 at=bc_diag[D_REC_BYTES],i;u16 *w;
    if(at+12u>REC_ROOM){bc_diag[D_REC_FULL]=1;return;}
    *(u32 *)(void *)(REC+at)=irq;
    w=(u16 *)(void *)(REC+at+4u);for(i=0;i<4u;i++)w[i]=(u16)in[i];
    bc_diag[D_REC_BYTES]=at+12u;
}
#ifndef BC_MENU
static void pads_inputs(u32 *in)
{
    u16 pad[PADS_PLAYERS];u32 i,players=0,system=0;
    bc_diag[D_PADS]=pads_read(pad,0);
    for(i=0;i<PADS_PLAYERS;i++){
        u32 b=pad[i]&15u;
        if(pad[i]&(BCF_A|BCF_C))b|=0x10u;
        if(pad[i]&(BCF_B|BCF_C))b|=0x20u;
        players|=b<<(8u*i);
        if(pad[i]&BCF_START)system|=0x0100u<<i;
        if(pad[i]&BCF_Z)system|=0x1000u<<i;
    }
    in[0]=~players&0xffffu;in[1]=~(players>>16)&0xffffu;in[2]=~system&0xffffu;
}
#define M_LIVE_INPUTS(in) pads_inputs(in)
#define M_RECORD(irq,in) rec_add(irq,in)
#else
static BcFront front LOW;
static u32 menu_stop,menu_blank0;
static void menu_inputs(u32 *in);
static int menu_stopped(void);
#define M_LIVE_INPUTS(in) menu_inputs(in)
#define M_STOPPED(n) menu_stopped()
#define M_RECORD(irq,in) ((void)0)
#define M_PAUSED() bcf_paused(&front)
/* La imagen del programa está en el cartucho, que se escribe de 16 en 16 bits y sin caché; la vista de datos de la página
 * 0, en la RAM baja. Quien cambia algo vacía después la caché. */
static void rom_put(u8 *p,u32 v)
{
    const uintptr_t at=(uintptr_t)p;
    if(at>=CART&&at<CART+CART_BYTES){
        volatile u16 *w=(volatile u16 *)((at&~(uintptr_t)1u)|0x20000000u);const u32 old=*w;
        *w=(u16)((at&1u)?(old&0xff00u)|v:(old&0x00ffu)|(v<<8));
    }else *p=(u8)v;
}
#define M_ROM_PUT(p,a,v) rom_put(p,v)
#endif
#endif
#ifdef BC_MENU
#if !defined(BC_PADS)||!defined(BC_VIDEO)
#error "BC_MENU necesita BC_PADS y BC_VIDEO"
#endif
#include <bup.h>
#endif
#ifdef BC_PACED
/* Con ritmo: una interrupción del juego por barrido vertical como mucho. La regla de cuándo llega no cambia (la de
 * la máquina común: cuando las tareas han acabado el trabajo de la imagen), así que el juego hace exactamente lo
 * mismo que sin ritmo y que en el PC. Aquí solo se espera a que haya habido un barrido desde la interrupción
 * anterior. Si ya lo ha habido, el trabajo ha tardado más que una imagen de la consola: no se espera y D_LATE lo
 * cuenta (el juego va más lento que la recreativa durante esa imagen, sin saltarse nada).
 *
 * LAS CONSOLAS DE 50 IMÁGENES. Una Saturn europea hace 50 barridos por segundo, y el juego es de 60: a una interrupción por
 * barrido iría un 17 % más lento que la recreativa, y su música, que va en el disco, no. Ahí tocan seis interrupciones cada
 * cinco barridos: en uno de cada cinco se hacen dos, y de las dos sale una sola imagen (pace_part). Los fondos son los de la
 * primera y los objetos los de la segunda, porque lo que se ve junto son los fondos de una interrupción y los objetos de la
 * anterior (video_frame): así, ni en ese barrido ni en el siguiente se mueven unos respecto a otros. Lo que hace el juego no
 * cambia: solo cuándo. Si se retrasa, puede recuperar como mucho una interrupción (pace_blank). */
enum{PACE_WHOLE,PACE_GROUNDS,PACE_OBJECTS};         /* la imagen de esta interrupción: entera, solo fondos o solo objetos */
static volatile u32 pace_given,pace_taken;          /* interrupciones que han tocado, que las cuenta el barrido, y las hechas */
static u32 pace_fifty,pace_fifth,pace_part;
#ifdef BC_MENU
#define PACE_FREE front.cover           /* reiniciándose sin que se vea: lo más deprisa que pueda */
#else
#define PACE_FREE 0
#endif
static void pace_forget(void){pace_taken=pace_given;pace_part=PACE_WHOLE;}
static void pace_blank(void)            /* en cada barrido */
{
    const u32 most=pace_fifty?2u:1u;u32 due=pace_given-pace_taken+1u;
    if(pace_fifty&&++pace_fifth>=5u){pace_fifth=0;due++;}
    pace_given=pace_taken+(due<most?due:most);
}
static void pace_wait(void)
{
    if(PACE_FREE){pace_forget();return;}
    if(pace_given==pace_taken)while(pace_given==pace_taken){}
    else if(pace_part!=PACE_GROUNDS)bc_diag[D_LATE]++;
    if(pace_part==PACE_GROUNDS)pace_part=PACE_OBJECTS;
    else if(pace_given-pace_taken>1u){pace_part=PACE_GROUNDS;bc_diag[D_FIFTY]++;}
    else pace_part=PACE_WHOLE;
    pace_taken++;
}
#define M_WAIT_FRAME() pace_wait()
#endif
#ifdef BC_VIDEO
#ifndef BC_PACED
#error "BC_VIDEO necesita BC_PACED: una imagen por barrido"
#endif
/* ---- la imagen ----
 * En cada interrupción del juego (que con ritmo llega justo después de un barrido), antes de que corra su rutina:
 * registros y nombres de patrón de los tres fondos según está la placa, y la lista de objetos del banco que se ve
 * a órdenes de VDP1. Los nombres, la tabla de líneas, los registros de VDP2 y el color entran juntos en el siguiente
 * borrado vertical; VDP1 dibuja la lista en la imagen siguiente y se ve en la otra, junto con los fondos de la
 * interrupción siguiente: el mismo retraso de una imagen que los objetos llevan en la placa.
 * La lista de objetos se copia aquí a la RAM alta y el segundo SH-2 saca de la copia, mientras el principal sigue
 * con el juego, las órdenes de VDP1; el principal las manda cuando acaba el trabajo de la interrupción o, si no ha
 * acabado, en el borrado vertical. El segundo no toca ni la RAM baja ni VDP1: en el bus esos accesos son largos y se
 * los cobra al principal (BC_NO_SLAVE: todo lo hace el principal). */
#define BCS_VRAM volatile
typedef u16 __attribute__((may_alias)) bcv_u16;
typedef u32 __attribute__((may_alias)) bcv_u32;
#define BCV_WORD(p) ((u32)*(const bcv_u16 *)(const void *)(p))
#define BCV_LONG(p) ((u32)*(const bcv_u32 *)(const void *)(p))      /* lo que se lee así empieza en múltiplo de 4 */
#define BCS_LONG_STORE(p,v) (*(volatile bcv_u32 *)(void *)(p)=(v))
/* La RAM de vídeo, por la tabla de páginas (el gfxram que piden esas funciones no se mira). */
extern u8 *PAGE[256];
#define BCV_AT(g,at) ((const u8 *)(PAGE[0x90u+((at)>>16)]+((at)&0xffffu)))
extern u32 bc_same(const u8 *p,const u32 *was,u32 n);               /* saturn/bc_co.S */
#define BCS_SAME(p,was,n) bc_same(p,was,n)
/* De la RAM alta a la memoria de VDP1: con la DMA del SCU, que al bus le cuesta varias veces menos que una escritura
 * del procesador por cada palabra. Se espera a que acabe: mientras, el bus es suyo. Los registros llevan lo mismo que
 * les pone libyaul para mandar sus órdenes a VDP1 (vdp_sync.c), y es el mismo nivel, el 0, que aquí la biblioteca no
 * usa (los registros de VDP2 los pasa con el 1). La DMA del SCU no puede leer la RAM baja: lo que se manda sale siempre
 * de SPRITES. Con BC_NO_DMA lo escribe el procesador.
 * BC_DMA_COST, solo para medir: ciclos que se esperan, además, por cada palabra larga, porque el emulador hace la
 * transferencia sin que cueste nada.
 * Va en trozos de 4 KB: el borrado vertical puede llegar con una a medias, y sus colores tienen que esperar a que acabe. */
#ifndef BC_NO_DMA
#define V1_CHUNK 4096u
static void vdp1_put(u32 to,const u32 *from,u32 bytes)
{
    volatile u32 *scu=(volatile u32 *)0x25fe0000u;
    while(bytes){
        const u32 now=bytes<V1_CHUNK?bytes:V1_CHUNK;
        scu[0]=(u32)(uintptr_t)from|0x20000000u;scu[1]=0x25c00000u+to;scu[2]=now;
        scu[3]=0x0101u;                             /* lee de cuatro en cuatro bytes y escribe de dos en dos */
        scu[5]=0x0007u;                             /* directa, y empieza cuando se le dice: */
        scu[4]=0x0101u;
        (void)scu[31];
        while(scu[31]&0x00010030u);                 /* DSTA: en marcha, en espera o cortada por otra */
#ifdef BC_DMA_COST
        {u32 n=((now>>2)*(BC_DMA_COST)+3u)/4u;__asm__ volatile("1: dt %0\n bf 1b":"+r"(n)::"t");}
#endif
        bc_diag[D_V1_DMAS]++;bc_diag[D_V1_LONGS]+=now>>2;
        from+=now>>2;to+=now;bytes-=now;
    }
}
#define BCS_VRAM1_PUT(vram1,to,from,bytes) vdp1_put(to,from,bytes)
#endif
/* Las casillas del almacén se escriben sin caché, que es como se escribe el cartucho, y de 32 en 32 bits cuando
 * caen en dirección múltiplo de 4 (al cartucho una escritura de 32 bits le cuesta como una de 16); to y from van
 * en dirección par y bytes es par. Se leen por la caché: después de cargar un paquete se vacía. */
#define BCS_STORE_PUT(to,from,bytes) do{uintptr_t t_=(uintptr_t)(to)|0x20000000u;\
    const bcv_u16 *f_=(const bcv_u16 *)(const void *)(from);u32 n_=(bytes);\
    if((t_&2u)&&n_){*(volatile bcv_u16 *)t_=*f_++;t_+=2u;n_-=2u;}\
    for(;n_>=4u;n_-=4u,t_+=4u,f_+=2)*(volatile bcv_u32 *)t_=((u32)f_[0]<<16)|f_[1];\
    if(n_)*(volatile bcv_u16 *)t_=*f_;}while(0)
/* El descompresor de los paquetes: cuatro bytes, de una vez. */
#define BCU_PUT4(d,v) (*(bcv_u32 *)(void *)(d)=(v))
#define BCU_GET4(s) (*(const bcv_u32 *)(const void *)(s))
#ifdef BC_PROFILE
#define BCS_PART __attribute__((noinline))          /* para que el perfil las separe */
#endif
#define BCS_SELDOM SELDOM
#define BCS_ONCE SELDOM_CART                         /* bcs_init lo llama video_init, con el cartucho ya cargado */
/* La cola de los nombres la vacía el borrado vertical. */
#define BCS_LOCK() const u32 lock_=cpu_intc_mask_get();cpu_intc_mask_set(15)
#define BCS_UNLOCK() cpu_intc_mask_set(lock_)
#include "bc_screen.h"
#include "bc_scene.h"
#define VRAM2 ((volatile u16 *)0x25e00000u)
#define VRAM1 ((volatile u16 *)0x25c00000u)
#define CRAM2 ((volatile u16 *)0x25f00000u)
#define VDP1_REG ((volatile u16 *)0x25d00000u)
static BcScreen SCREEN LOW;
static BcScreenHot SCREEN_HOT;                      /* lo que se repasa en cada imagen, en la RAM alta */
static BcsObjects OBJECTS;                          /* la lista de objetos copiada */
static BcsSprites SPRITES;                          /* las casillas de objeto del paquete y lo escrito en las listas de VDP1 */
/* Por donde pasa lo que se lee del disco al cambiar de escena, en tandas de cinco sectores como mucho. Delante, el
 * sitio que pide la carga de un paquete (runtime/bc_screen.h, bcs_pack_feed). */
typedef struct{
    u8 bounce[BCS_PACK_ROOM+5u*2048u];
    /* La ventana del descompresor es shadow1 y el principio del mapa del fondo 1, que va detrás: lo que pisa del mapa
     * espera aquí mientras dura la carga (packs_load). */
    u32 map[(BCU_ROOM-BCS_SHADOW+3u)/4u];
}LoadRoom;
typedef char load_window[BCU_ROOM<=2u*BCS_SHADOW?1:-1];
#ifdef BC_MENU
/* Ese mismo sitio, cuando no se está cargando nada, sirve para la biblioteca de la BIOS que guarda en la memoria de la
 * consola: 16 KB de código, que la BIOS deja ahí cada vez, y 8 de trabajo. */
static union{LoadRoom load;bup_t bup;}WORK LOW;
#else
static struct{LoadRoom load;}WORK LOW;
#endif
#define BOUNCE WORK.load.bounce
static u8 pack_dir[2048] LOW;
/* El almacén: las casillas de objeto del paquete que no caben fijas en VDP1. Sus tramos (store_runs): lo que queda
 * de la RAM baja detrás de lo enlazado (___low_end, de tools/build_saturn.py) y lo que queda del cartucho. */
static BcsStore STORE;
static BcsHeld HELD;                                /* los paquetes que esperan al final de esos tramos */
extern u8 __low_end[];
#define LOW_END 0x00300000u
#define BOUNCE_SECTORS (sizeof BOUNCE/2048u)
#ifndef BCS_PART
#define BCS_PART
#endif
static BCS_PART void video_frame(u32 n);
#define M_EACH_IRQ(n) video_frame(n)
#define M_PALETTE() bcs_palette(&SCREEN,0,IO)
#endif
/* ---- el lector ---- */
#define CD_HIRQ (*(volatile u16 *)0x25890008u)
#define CD_CR1 (*(volatile u16 *)0x25890018u)
#define CD_CR2 (*(volatile u16 *)0x2589001cu)
#define CD_CR3 (*(volatile u16 *)0x25890020u)
#define CD_CR4 (*(volatile u16 *)0x25890024u)
#define CD_CMOK 0x0001u
#ifdef BC_SOUND
#ifndef BC_VIDEO
#error "BC_SOUND necesita BC_VIDEO: las muestras de escena se cambian con los gráficos"
#endif
/* ---- el sonido: el SCSP y las órdenes al lector (la regla, en runtime/bc_sound.h) ---- */
#define SCSP_RAM ((volatile u16 *)0x25a00000u)
#define SCSP_SLOT ((volatile u16 *)0x25b00000u)     /* 32 voces, 16 palabras cada una */
#define SCSP_MIXER (*(volatile u16 *)0x25b00400u)
#define SCSP_EFFECTS ((volatile u16 *)0x25b00800u)  /* el programa de efectos: 128 pasos de 4 palabras */
/* Las órdenes de música no esperan al lector: se apuntan y sound_cd_tick las manda cuando está libre. */
static u16 cd_want[4],cd_play[4];
static u8 cd_pending,cd_track,cd_once,cd_seen,cd_idle,cd_watch;
static u8 cd_used,cd_audio,cd_stopped;            /* se ha mandado alguna orden; la última mandada es de tocar; una lectura ha parado la música */
static u8 cd_unread;                              /* la respuesta a la última orden de música está sin leer */
/* Para seguir la música después de una lectura de datos, que la para. cd_from: dónde empieza la última orden de
 * tocar (1, el principio de la pista; si no, un sector). cd_resume: dónde iba la música al pararla (0, nada que
 * seguir; 1, el principio; si no, el sector). cd_go: 0, nada; de 1 a CD_GO_WAIT, llamadas que faltan para mandar el
 * lector a ese sector (si antes llega otra orden de música del juego, no se sigue: casi siempre llega, porque el
 * juego cambia de música al cambiar de escena); CD_GO_SEEK, mandado: cuando diga que está parado en la pista se le
 * manda tocarla sin moverse. cd_mine: la orden apuntada es de aquí, no del juego. cd_tries: veces seguidas que se ha
 * repetido una orden de tocar que no suena. */
static u32 cd_from,cd_resume;
static u8 cd_go,cd_go_looks,cd_mine,cd_tries;
#define CD_GO_WAIT 8u
#define CD_GO_SEEK 0x80u
#define CD_GO_PATIENCE 240u                       /* llamadas esperando a que el lector llegue al sector: unos cuatro segundos */
#define CD_TRIES 5u
static void sound_cd(const u16 *command){unsigned i;for(i=0;i<4;i++)cd_want[i]=command[i];cd_pending=1;cd_mine=1;}
static void sound_cd_play(u32 track,u32 once)
{
    cd_play[0]=0x1000u;cd_play[1]=(u16)((track<<8)|1u);                /* tocar el disco: desde esta pista... */
    cd_play[2]=(u16)(once?0u:0x0f00u);cd_play[3]=(u16)((track<<8)|99u); /* ...hasta su final, repitiendo o una vez */
    sound_cd(cd_play);cd_mine=0;cd_track=(u8)track;cd_once=(u8)once;cd_seen=0;cd_idle=0;cd_watch=0;
    cd_from=1;cd_resume=0;cd_go=0;cd_tries=0;bc_diag[D_CD_ORDERS]++;
}
static void sound_cd_pause(void)
{
    static const u16 pause[4]={0x11ffu,0xffffu,0,0};
    sound_cd(pause);cd_mine=0;cd_track=0;cd_resume=0;cd_go=0;bc_diag[D_CD_ORDERS]++;
}
#define BSN_RAM16(o) ((u32)SCSP_RAM[(o)>>1])
#define BSN_SLOT_PUT(n,r,v) (SCSP_SLOT[((n)<<4)+((r)>>1)]=(u16)(v))
#define BSN_CD_PLAY(track,once) sound_cd_play(track,once)
#define BSN_CD_PAUSE() sound_cd_pause()
/* El CD entra al SCSP por las voces 16 (izquierda) y 17 (derecha): su nivel, de 0 a 7. */
#define BSN_CD_LEVEL(l) (SCSP_SLOT[(16u<<4)+11u]=(u16)(((l)<<5)|0x1fu),SCSP_SLOT[(17u<<4)+11u]=(u16)(((l)<<5)|0x0fu))
#include "bc_sound.h"
static BcSound SOUND;
static BsnFile sound_file;
static u32 sound_key=0xfffffffeu,sound_first;
#ifdef BC_MENU
#define M_SOUND(q) bsn_order(&SOUND,q)
#else
#define M_SOUND(q) bsn_order(&SOUND,q)
#endif
#endif
#ifndef M_COARSE
#define M_COARSE 4096
#endif
#define M_COARSE_TIME() (bc_diag[D_BLANKS])
#ifndef BC_MENU
static const u8 *script_more(void);
#define M_SCRIPT_MORE() script_more()
#endif
#define M_COLD SELDOM_CART                          /* m_region, m_signs y m_intro: con el cartucho ya cargado */
#include "bc_machine.h"
#ifdef BC_MENU
#define BCP_CODE SELDOM_CART
#include "bc_pause.h"
static BcPause pause_sign;                          /* el rótulo de la pausa */
static u8 pause_on;                                 /* la pausa de la portada ya está puesta aquí: el sonido parado y el rótulo cambiado */
#define PAUSE_ON pause_on
#else
#define PAUSE_ON 0
#endif
#ifdef BC_REPORT
static void report_show(void) __attribute__((section(".cart_data"),noinline));      /* saturn/bc_report.h */
#endif
static SELDOM void run_done(void)
{
    stacks_measure();
    bc_diag[D_ENDED]=bc_diag[D_BLANKS];
    bc_diag[D_FINAL_SUM]=m_final_sum();
#ifdef BC_REPORT
    report_show();
#endif
    bc_diag[D_PHASE]=5;
#ifndef BC_VIDEO
    colour(8,31,8);
#endif
    halt();
}
/* Accesos a la placa por dirección fija del código traducido, y todos los del intérprete: el modelo. */
u32 IOR8(u32 a){return m_io_r8(a);}
u32 IOR16(u32 a){return m_io_r16(a);}
u32 IOR32(u32 a){return m_io_r32(a);}
void IOW8(u32 a,u32 v){m_io_w8(a,v);}
void IOW16(u32 a,u32 v){m_io_w16(a,v);}
void IOW32(u32 a,u32 v){m_io_w32(a,v);}

/* ---- el CD ---- */
static u32 be32(const u8 *p){return ((u32)p[0]<<24)|((u32)p[1]<<16)|((u32)p[2]<<8)|p[3];}
static int same(const u8 *a,const char *b,unsigned n){while(n--)if(*a++!=(u8)*b++)return 0;return 1;}
#ifdef BC_LOAD_LOG
/* Solo de prueba (-DBC_LOAD_LOG): de cada carga de escena, en qué barrido acaba cada paso y cuántas órdenes al
 * lector y cuántos sectores lleva hasta ahí. tools/saturn_run.py lo busca por su nombre. bc_load_log[0]: cargas
 * apuntadas; [1]: pasos por carga, y en el byte siguiente qué pasos son (LOAD_LOG_LAYOUT). Cada carga: la escena,
 * el barrido en que empieza y, por paso, barridos << 20 | órdenes << 14 | sectores, contados desde que empieza
 * (0: ese paso no se ha dado). Los pasos: 0, la cabecera del paquete; de 1 a 7, sus partes en el orden en que
 * salen (tablas de los fondos, tabla de objetos, fondo 1, fondo 2, fondo 3, casillas fijas, almacén); 8, el final
 * del paquete; 9, el directorio del sonido (solo la primera vez); 10, la tabla y las muestras; 12, el final. */
#define LOAD_LOG_ROOM 32u
#define LOAD_LOG_STEPS 14u
#define LOAD_LOG_LAYOUT 1u
volatile u32 bc_load_log[2u+LOAD_LOG_ROOM*(2u+LOAD_LOG_STEPS)] LOW;
static volatile u32 *load_entry;
static u32 load_blank0,load_sectors0,load_plays0,cd_sectors_read,cd_plays;
static void load_open(u32 key)
{
    u32 n=bc_load_log[0],i;
    if(load_entry||n>=LOAD_LOG_ROOM)return;
    load_entry=bc_load_log+2u+n*(2u+LOAD_LOG_STEPS);
    load_entry[0]=key;load_entry[1]=bc_diag[D_BLANKS];
    for(i=0;i<LOAD_LOG_STEPS;i++)load_entry[2u+i]=0;
    load_blank0=bc_diag[D_BLANKS];load_sectors0=cd_sectors_read;load_plays0=cd_plays;
    bc_load_log[1]=LOAD_LOG_STEPS|(LOAD_LOG_LAYOUT<<8);bc_load_log[0]=n+1u;
}
static void load_mark(unsigned step)
{
    if(load_entry&&step<LOAD_LOG_STEPS)
        load_entry[2u+step]=((bc_diag[D_BLANKS]-load_blank0)<<20)|(((cd_plays-load_plays0)&63u)<<14)|((cd_sectors_read-load_sectors0)&0x3fffu);
}
static void load_close(void){load_entry=0;}
#else
#define load_open(key) ((void)0)
#define load_mark(step) ((void)0)
#define load_close() ((void)0)
#endif
/* El lector ya no va a cambiar solo: parado, o sin disco que leer (la tapa abierta). */
#define CD_STILL(status) (0xc6u>>((status)&15u)&1u)     /* CD_STATUS_PAUSE, STANDBY, OPEN y NO_DISC */
#ifdef BC_SOUND
/* Antes de leer datos el lector tiene que estar quieto: tocando o buscando una pista no acepta la lectura. Si no lo
 * está se le manda parar y se espera a que diga que lo está (hasta tres segundos). Como en The Punisher. Si lo que
 * sonaba era la música, se apunta en qué sector la deja la pausa (cd_resume) para seguirla desde ahí cuando acabe
 * la carga (sound_cd_tick). */
static void cd_rest(void)
{
    cd_block_status_t st;u32 since=bc_diag[D_BLANKS],spins=0;unsigned asked=0,playing=0,state=0;
    {u32 guard=4000000u;while(!(CD_HIRQ&CD_CMOK)&&--guard){}}        /* una orden de música puede estar aún en curso */
    if(!cd_used)return;
    while(bc_diag[D_BLANKS]-since<180u&&++spins<400000u){
        if(cd_block_cmd_status_get(&st))continue;
        state=st.cd_status&15u;
        if(CD_STILL(state))break;
        if(!asked){
            playing=(state==CD_STATUS_PLAY);
            if(!cd_block_cmd_disk_seek(0xffffffu)){asked=1;bc_diag[D_CD_RESTS]++;}
        }
    }
    if(cd_pending&&cd_mine){                        /* una orden de aquí (seguir, repetir) sin mandar: después de la carga, otra vez */
        cd_pending=0;cd_stopped=1;
        if(cd_go!=CD_GO_SEEK)cd_resume=cd_from;
        cd_go=0;
    }
    if(cd_go==CD_GO_SEEK){cd_go=0;cd_stopped=1;}     /* el lector iba camino del sector: lo mismo */
    if(!cd_audio)return;
    cd_audio=0;
    if(cd_pending)return;                           /* hay otra orden de música del juego esperando: nada que seguir */
    cd_stopped=1;
    if(!asked)cd_resume=cd_once?0u:1u;              /* estaba parado: la que suena una vez había acabado */
    else if(playing&&state==CD_STATUS_PAUSE&&st.track_number==cd_track&&st.fad>1u)cd_resume=st.fad;
    else cd_resume=cd_from;                         /* no había llegado a sonar: desde donde empezaba su orden */
}
#endif
/* Una lectura que se deja a medias: el lector sigue trayendo sectores, y el que llegara justo después de vaciar el
 * búfer para la lectura siguiente pasaría por ser el primero de ella. Se le manda parar y se espera a que diga que
 * está parado (hasta un segundo). La orden va siempre: con el búfer lleno el lector también dice que está parado,
 * y seguiría en cuanto hubiera sitio. */
static void cd_halt(void)
{
    cd_block_status_t st;u32 since=bc_diag[D_BLANKS],spins=0;unsigned asked=0;
    while(bc_diag[D_BLANKS]-since<60u&&++spins<400000u){
        if(!asked){if(!cd_block_cmd_disk_seek(0xffffffu))asked=1;continue;}
        if(!cd_block_cmd_status_get(&st)&&CD_STILL(st.cd_status))break;
    }
}
/* Las órdenes que la biblioteca no da como hacen falta: la de poner en marcha el lector, con lo que le dice la BIOS al encender la
 * consola: hasta cinco correcciones por sector, repetir la lectura las veces que haga falta y no parar el motor hasta los tres
 * minutos. cd_block_init le pide una sola repetición, así que el primer sector malo ya es un error, y el motor parado a los
 * dos segundos, que alarga la carga siguiente. */
struct cd_block_regs{u16 dtr,hirq,hirq_mask,cr1,cr2,cr3,cr4;};       /* como la de la biblioteca (cd-block-internal.h) */
extern int cd_block_cmd_execute(struct cd_block_regs *,struct cd_block_regs *);
static SELDOM int cd_setup(void)
{
    struct cd_block_regs order={0,0,0,0x0400u,0,0,0x050fu},answer;
    return cd_block_cmd_execute(&order,&answer);
}
/* Al arrancar, lo de cd_block_init: nada a medias, los filtros como de fábrica y sectores de 2048 bytes. Si algo no entra, el
 * lector parado y otra vez. */
static SELDOM void cd_open(void)
{
    u32 guard=4000000u;unsigned n;
    while(!(CD_HIRQ&CD_CMOK)&&--guard){}
    for(n=0;n<5u;n++){
        if(!cd_block_cmd_file_abort()&&!cd_setup()&&!cd_block_cmd_data_transfer_end()&&!cd_block_cmd_selector_reset(0xfcu,0)&&
           !cd_block_cmd_sector_length_set(SECTOR_LENGTH_2048))break;
        cd_halt();
    }
}
/* El lector ha dejado de leer y no va a seguir: en error, sin disco o con la tapa abierta. */
static int cd_lost(void)
{
    cd_block_status_t st;
    return !cd_block_cmd_status_get(&st)&&(0x6c0u>>(st.cd_status&15u)&1u);     /* CD_STATUS_OPEN, NO_DISC, ERROR y FATAL */
}
/* Después de un fallo, antes de pedir otra vez lo que falta: cerrar la transferencia que haya quedado abierta y parar el lector.
 * Un sector que no se puede leer lo deja en estado de error, y en él la biblioteca da por fallida cualquier orden: sin esto los
 * intentos se gastarían en milisegundos. Cada cuatro fallos seguidos, además, se empieza de cero con él. */
static SELDOM void cd_recover(unsigned tries)
{
    cd_block_cmd_data_transfer_end();
    if(!(tries&3u))cd_setup();
    cd_halt();
}
/* Como cd_block_transfer_data de la biblioteca, pero el registro de datos se lee de 32 en 32 bits (cada lectura saca
 * dos palabras de la cola del lector): la mitad de accesos al lector y de escrituras en la memoria. to, en dirección
 * múltiplo de 4. 0 si va bien. */
#define CD_DATA32 (*(volatile u32 *)0x25818000u)
#define CD_DRDY 0x0002u
#define CD_EHST 0x0080u
static int cd_transfer(u8 *to,u32 sectors)
{
    bcv_u32 *p=(bcv_u32 *)(void *)to;u32 n=sectors*512u,guard=0x240000u;
    if(cd_block_cmd_sector_data_get_delete(0,0,(uint16_t)sectors))return -1;
    while(!(CD_HIRQ&(CD_DRDY|CD_EHST)))if(!--guard)return -1;
    do *p++=CD_DATA32;while(--n);
    return cd_block_cmd_data_transfer_end();
}
/* La pantalla de la carga del principio: NOW LOADING y una barra que avanza con los sectores que se leen (cd_read_run). */
#include "bc_panel.h"
enum{BAR_X=14,BAR_Y=128,BAR_W=60,BAR_H=6};
static u32 bar_total,bar_done,bar_drawn;            /* sectores que hay que leer (0: no hay barra), leídos, y lo pintado */
static void bar_step(u32 sectors)
{
    u32 to;
    if(!bar_total)return;
    bar_done+=sectors;to=bar_done>=bar_total?BAR_W:bar_done*BAR_W/bar_total;
    if(to>bar_drawn){panel_box(BAR_X+bar_drawn,BAR_Y,to-bar_drawn,BAR_H,PANEL_WHITE);bar_drawn=to;}
}
#ifdef BC_VIDEO
#ifdef BC_BOOT_SIGN
/* NOW LOADING con la letra alta del juego y los colores de las letras del menú (fase 6; como en The Punisher). La tira de
 * puntos la hace tools/boot_sign.py con los gráficos del usuario y queda en la carpeta del disco, no aquí. Va donde saldrá
 * después el rótulo de las cargas (runtime/bc_screen.h, bcs_sign): al pasar de esta pantalla a aquella no se mueve. */
#include "bc_boot_sign.h"
enum{BOOT_SIGN_X=(BCS_SIGN_COL*8u-BCS_SIGN_X)/4u,BOOT_SIGN_Y=BCS_SIGN_ROW*8u};
typedef char boot_sign_fits[BC_BOOT_SIGN_WORDS==2u*BCS_SIGN_LETTERS&&BC_BOOT_SIGN_LINES==16u&&!((BCS_SIGN_COL*8u-BCS_SIGN_X)&3u)?1:-1];
static SELDOM void boot_sign(void)
{
    u32 x,y;
    for(y=0;y<sizeof bc_boot_sign_colours/sizeof bc_boot_sign_colours[0];y++)PANEL_COLOUR[bc_boot_sign_colours[y][0]]=bc_boot_sign_colours[y][1];
    for(y=0;y<BC_BOOT_SIGN_LINES;y++)for(x=0;x<BC_BOOT_SIGN_WORDS;x++)
        PANEL_DOTS[(BOOT_SIGN_Y+y)*PANEL_LINE+BOOT_SIGN_X+x]=bc_boot_sign[y][x];
}
#else
static SELDOM void boot_sign(void){panel_text_at(9,102,"NOW LOADING",PANEL_WHITE);}
#endif
static SELDOM void bar_open(void)
{
    panel_open(0);
    boot_sign();
    panel_box(BAR_X-1,BAR_Y-2,BAR_W+2,BAR_H+4,PANEL_GREY);panel_box(BAR_X,BAR_Y-1,BAR_W,BAR_H+2,PANEL_GROUND);
    panel_show();
}
#endif
/* Sectores seguidos del disco, con una sola orden al lector. Nunca espera para siempre: si en tres segundos no llega nada, o
 * el lector da error, pide otra vez lo que falta (cd_recover), hasta veinte veces sin que llegue ni un sector (con la tapa
 * abierta o sin disco, cuatro). Sin take, a to, uno detrás de otro. Con take, cada
 * tanda de sectores que el lector tiene listos pasa por to (donde caben room sectores) y se le da a take, que
 * devuelve distinto de 0 cuando ya no quiere más: ahí se deja de leer (y se para el lector). 0 si va bien. */
typedef int (*cd_take)(u8 *data,u32 bytes,void *ctx);
static int cd_read_run(u32 lba,u8 *to,u32 sectors,u32 room,cd_take take,void *ctx)
{
    u32 done=0;unsigned tries=0;
    if(((uintptr_t)to&3u)||(take&&!room))return -1;
    while(done<sectors){
        u32 since,idle=0;int bad;
#ifdef BC_SOUND
        cd_rest();
#endif
        if(tries)cd_recover(tries);
        if((bad=cd_block_cmd_selector_reset(0,0))!=0)bad|=0x10000;
        else if((bad=cd_block_cmd_cd_dev_connection_set(0))!=0)bad|=0x20000;
        else if((bad=cd_block_cmd_disk_play(0,lba+150u+done,(int32_t)(sectors-done)))!=0)bad|=0x30000;
        if(bad){
#ifdef BC_SOUND
            bc_diag[D_CD_ERROR]=(u32)bad;
#endif
            tries+=bad==-CD_STATUS_OPEN||bad==-CD_STATUS_NO_DISC?6u:1u;
            if(tries>20u)return -1;
            continue;
        }
#ifdef BC_LOAD_LOG
        cd_plays++;
#endif
        since=bc_diag[D_BLANKS];
        while(done<sectors){
            u32 ready=(u32)cd_block_cmd_sector_number_get(0);
            if(!ready){
                if(bc_diag[D_BLANKS]-since>180u||++idle>400000u||(!(idle&255u)&&cd_lost())){bc_diag[D_CD_AGAIN]++;break;}
                continue;
            }
            if(ready>sectors-done)ready=sectors-done;
            if(take&&ready>room)ready=room;
            if(cd_transfer(take?to:to+done*2048u,ready)){bc_diag[D_CD_AGAIN]++;break;}
            done+=ready;since=bc_diag[D_BLANKS];idle=0;tries=0;
            bar_step(ready);
#ifdef BC_LOAD_LOG
            cd_sectors_read+=ready;
#endif
            if(take){
                cpu_cache_purge();
                if(take(to,ready*2048u,ctx)){
                    if(done<sectors)cd_halt();
                    return 0;
                }
            }
        }
        if(done<sectors&&++tries>20u)return -1;
    }
    cpu_cache_purge();
    return 0;
}
static int cd_read(u32 lba,u8 *to,u32 bytes){return bytes&2047u?-1:cd_read_run(lba,to,bytes>>11,0,0,0);}
static struct{u32 lba,bytes;}file_rom,file_code,file_test,file_packs[2],file_sound[2],file_regions,file_notice;
#define STOP_PICTURE 43008u                         /* cada pantalla de NOCART.BIN: CART_PICTURE, en saturn/bc_cart.h */
static SELDOM int find_files(void)
{
    u32 root,at;
    if(cd_read(16,sector,2048)||!same(sector+1,"CD001",5))return 0x11;
    root=be32(sector+162);
    if(cd_read(root,sector,2048))return 0x12;
    for(at=0;at<2048u&&sector[at];at+=sector[at]){
        u32 size=sector[at],length=sector[at+32];const u8 *name=sector+at+33;
        if(size<34u||size>2048u-at)return 0x13;
        if(length==8u&&same(name,"BC.ROM;1",8)){file_rom.lba=be32(sector+at+6);file_rom.bytes=be32(sector+at+14);}
        if(length==10u&&same(name,"CODE.BIN;1",10)){file_code.lba=be32(sector+at+6);file_code.bytes=be32(sector+at+14);}
        if(length==10u&&same(name,"TEST.BIN;1",10)){file_test.lba=be32(sector+at+6);file_test.bytes=be32(sector+at+14);}
        if(length==11u&&same(name,"PACKS.BIN;1",11)){file_packs[0].lba=be32(sector+at+6);file_packs[0].bytes=be32(sector+at+14);}
        if(length==12u&&same(name,"PACKSJ.BIN;1",12)){file_packs[1].lba=be32(sector+at+6);file_packs[1].bytes=be32(sector+at+14);}
        if(length==11u&&same(name,"SOUND.BIN;1",11)){file_sound[0].lba=be32(sector+at+6);file_sound[0].bytes=be32(sector+at+14);}
        if(length==12u&&same(name,"SOUNDJ.BIN;1",12)){file_sound[1].lba=be32(sector+at+6);file_sound[1].bytes=be32(sector+at+14);}
        if(length==12u&&same(name,"REGION.BIN;1",12)){file_regions.lba=be32(sector+at+6);file_regions.bytes=be32(sector+at+14);}
        if(length==12u&&same(name,"NOCART.BIN;1",12)){file_notice.lba=be32(sector+at+6);file_notice.bytes=be32(sector+at+14);}
    }
    return file_rom.lba&&file_test.lba?0:0x14;
}
/* Suma de palabras de 32 bits: girar un bit y sumar (la misma de tools/build_saturn.py y tools/saturn_image.py). */
static u32 sum_words(const volatile u32 *p,u32 bytes,u32 s){u32 n=bytes>>2;while(n--)s=((s<<1)|(s>>31))+*p++;return s;}
/* El aviso de que el programa se ha parado, con el aspecto del aviso del cartucho (saturn/bc_cart.h): fondo negro, título
 * amarillo y letra blanca. Arriba, lo que se le dice a quien juega, según la clase de la parada (stop_kind) y en el idioma
 * de la consola: una de las doce pantallas que van en NOCART.BIN detrás de las seis del cartucho (tools/cart_screens.py; de
 * cada una solo se usan las 128 primeras líneas). Primero se escribe con las letras de aquí, en inglés y en español, y se
 * enseña; después se pide la pantalla al disco y, si llega, se pone encima. Así, si el lector no contesta (aquí las
 * interrupciones están cerradas y cd_read no puede contar el tiempo), queda lo primero.
 * Debajo, lo que hace falta para buscar la causa a partir de una foto: el valor del mensaje (VAL; el mensaje mismo queda en
 * bc_diag para los emuladores); dónde estaba el procesador (PC, y PR, de dónde venía), su pila (SP) y qué excepción era (T; 0,
 * ninguna: lo ha parado el programa); la interrupción y la escena; el cartucho (D_CART); si el código de la RAM alta y el del
 * cartucho siguen sumando lo suyo (SUMS: 0 sí, 1 no, 2 no se sabe); lecturas y cargas repetidas (CD); y qué disco es. */
static int cd_read(u32 lba,u8 *to,u32 bytes);
#ifdef BC_PADS
static u32 pads_console_language(void);
#endif
static SELDOM void panel_report(const char *text,u32 value)
{
    static const char *const say[4][2]={{"THE DISC CANNOT BE READ.","NO SE PUEDE LEER EL DISCO."},
        {"THE DISC FILES ARE NOT VALID.","LOS ARCHIVOS NO SON VALIDOS."},{"THE LOADED DATA IS NOT VALID.","LO CARGADO NO ES CORRECTO."},
        {"THE GAME HAS STOPPED.","EL JUEGO SE HA PARADO."}};
    const u32 known=bc_load_sums[0]==0x53554d31u,kind=stop_kind&3u;u32 high=2,cart=2,at,picture;
    (void)text;
    cpu_intc_mask_set(15);
    cpu_cache_purge();                              /* lo que hay en la memoria, que es lo que hay que contar */
    panel_take();
    if(known)high=sum_words((const volatile u32 *)(uintptr_t)0x26004000u,bc_load_sums[3],0)!=bc_load_sums[4];
    if(known&&bc_load_sums[1])cart=sum_words((const volatile u32 *)(uintptr_t)(0x20000000u|CART),(bc_load_sums[1]+3u)&~3u,0)!=bc_load_sums[2];
    panel_open(0);
    panel_text(12,1,"ERROR",PANEL_YELLOW);
    panel_text(1,3,say[kind][0],PANEL_WHITE);panel_text(1,4,"TURN THE POWER OFF AND ON.",PANEL_WHITE);
    panel_text(1,5,say[kind][1],PANEL_WHITE);panel_text(1,6,"APAGA Y ENCIENDE LA CONSOLA.",PANEL_WHITE);
    at=panel_value(1,8,"VAL",value,8);panel_value(at,8,"PC",bc_diag[D_FAULT_PC],8);
    at=panel_value(1,9,"PR",bc_fault_regs[16],8);at=panel_value(at,9,"SP",bc_fault_regs[15]?bc_fault_regs[15]+16u:0u,8);
    panel_value(at,9,"T",bc_diag[D_FAULT_KIND],2);
#ifdef BC_MENU
    at=panel_value(1,10,"IRQ",bc_diag[D_MENU_TOTAL],8);
#else
    at=panel_value(1,10,"IRQ",m_head.irqs,8);
#endif
    panel_value(at,10,"SCENE",bc_diag[D_SCENE],4);
    at=panel_value(1,11,"CART",bc_diag[D_CART],6);at=panel_value(at,11,"SUMS",high<<4|cart,2);
    panel_value(at,11,"CD",((bc_diag[D_CD_AGAIN]&255u)<<8)|(bc_diag[D_LOAD_AGAIN]&255u),4);
    panel_value(1,12,"DISC",bc_load_sums[4],8);
    panel_show();
#ifdef BC_PADS
    at=pads_console_language();
#else
    at=0;
#endif
    picture=6u+3u*kind+(at==5u?1u:at==3u?2u:0u);
    if(file_notice.lba&&file_notice.bytes>=(picture+1u)*STOP_PICTURE&&!cd_read(file_notice.lba+picture*(STOP_PICTURE/2048u),GFX_LOW,STOP_PICTURE)){
        const u8 *from=GFX_LOW+32u+8u*176u;u32 x,y;                 /* de sus 240 líneas, de la 8 a la 135 */
        for(x=0;x<16u;x++)PANEL_COLOUR[x]=(u16)((GFX_LOW[2u*x]<<8)|GFX_LOW[2u*x+1u]);
        for(y=0;y<128u;y++)for(x=0;x<88u;x++,from+=2)PANEL_DOTS[y*PANEL_LINE+x]=(u16)((from[0]<<8)|from[1]);
    }
}
/* El cartucho se escribe por su dirección sin caché. Los sectores enteros de un archivo, con una sola orden al lector;
 * de paso, por GFX_LOW (se borra después). */
static int cart_take(u8 *data,u32 bytes,void *ctx)
{
    volatile bcv_u32 **to=ctx;const bcv_u32 *from=(const bcv_u32 *)(const void *)data;u32 n;
    for(n=bytes>>2;n;n--)*(*to)++=*from++;
    bc_diag[D_PROGRESS]+=bytes>>11;
    return 0;
}
static int cart_load(u32 lba,u32 offset,u32 bytes)
{
    volatile bcv_u32 *to=(volatile bcv_u32 *)(uintptr_t)(0x20000000u|(CART+offset));
    bc_diag[D_PROGRESS]=0;
    return cd_read_run(lba,GFX_LOW,(bytes+2047u)>>11,GFX_REST/2048u,cart_take,&to);
}
#include "bc_cart.h"
/* Lo que se carga al principio lleva apuntado lo que tiene que sumar. Si no lo suma, un sector ha llegado mal o el cartucho ha
 * perdido una escritura: se lee otra vez, hasta LOAD_TRIES veces más. Lo mismo un paquete de gráficos o una tabla de sonido que
 * no tienen la forma que deben. -DBC_RETRY_TEST, solo de prueba: lo primero de cada clase llega mal la primera vez. */
#define LOAD_TRIES 3u
#ifdef BC_RETRY_TEST
static u32 spoiled;
#define SPOIL(kind,p) do{if(!(spoiled&(1u<<(kind)))){spoiled|=1u<<(kind);*(p)^=1;}}while(0)
#else
#define SPOIL(kind,p) ((void)0)
#endif
/* Un archivo al cartucho, comprobado. Devuelve 0; error, si no se puede leer; o error+1, si no suma. */
static SELDOM int cart_checked(u32 lba,u32 offset,u32 bytes,u32 sum,int error)
{
    u32 tries;
    for(tries=0;tries<=LOAD_TRIES;tries++){
        volatile u32 *const at=(volatile u32 *)(uintptr_t)(0x20000000u|(CART+offset));
        if(tries)bc_diag[D_LOAD_AGAIN]++;
        if(cart_load(lba,offset,bytes))return error;
        SPOIL(error,at+25);
        if(sum_words(at,(bytes+3u)&~3u,0)==sum)return 0;
    }
    return error+1;
}
static u32 reset_sp,reset_pc,image_bytes,twos,has_eeprom;
/* El cartucho: el código traducido al principio; la imagen en image_at, packed_bytes de largo, con cada página en
 * page_place (desde image_at); de cart_free en adelante, libre. */
static u32 image_at,packed_bytes,cart_free,page_place[IMAGE_PAGES];
#ifndef BC_MENU
/* El guion de entradas, por tramos de SCRIPT_CHUNK bytes (múltiplo de un sector y de un registro). Tras un tramo
 * que no es el último va la marca FFFFFFFE; el último acaba en el registro FFFFFFFF del propio guion. */
static u32 script_bytes,script_next;
static int script_load(void)
{
    u32 at=script_next*SCRIPT_CHUNK,left=script_bytes-at,now=left>SCRIPT_CHUNK?SCRIPT_CHUNK:left;
    if(at>=script_bytes)return 1;
    if(cd_read(file_test.lba+1u+(at>>11),SCRIPT,(now+2047u)&~2047u))return 2;
    if(left>SCRIPT_CHUNK){SCRIPT[now]=0xff;SCRIPT[now+1u]=0xff;SCRIPT[now+2u]=0xff;SCRIPT[now+3u]=0xfe;}
    else if(be32(SCRIPT+now-12u)!=0xffffffffu)return 3;
    script_next++;bc_diag[D_SCRIPT_LOADS]=script_next;
    return 0;
}
static const u8 *script_more(void)
{
    int error=script_load();
    if(error)boot_fail_as(STOP_READ,"no se puede leer el siguiente tramo del guion",(u32)error);
    return SCRIPT;
}
#else
static u8 REGIONS[2048] LOW;                        /* REGION.BIN (tools/region_file.py), si el disco lo lleva */
#endif
static u8 two_page[8],eeprom[128];static u8 *two_data[TWO_MAX];
static SELDOM int load_all(void)
{
    u32 fix_bytes,image_sum,pages_sum,fix_sum,lba,i,s,tries;int error;
#ifdef BC_REPORT
    u32 script_bytes;
#endif
    cart_open();
    /* Cabecera del programa: un sector (tools/saturn_image.py). */
    if(cd_read(file_rom.lba,sector,2048)||!same(sector,"BCROM005",8))return 0x22;
    reset_sp=be32(sector+8);reset_pc=be32(sector+12);image_bytes=be32(sector+16);fix_bytes=be32(sector+20);twos=be32(sector+24);
    image_sum=be32(sector+36);pages_sum=be32(sector+40);fix_sum=be32(sector+44);packed_bytes=be32(sector+48);
    if(!image_bytes||(image_bytes&0xffffu)||(image_bytes>>16)>IMAGE_PAGES||twos>TWO_MAX||!fix_bytes||(fix_bytes&3u)||fix_bytes>SPANS_ROOM)return 0x23;
    /* Las páginas: en múltiplo de 4 (saturn/bc_mem.c) y dentro de la imagen empaquetada; las primeras, seguidas y en
     * su sitio hasta BC_OP_END, que es con lo que cuentan el intérprete y las lecturas relativas a PC. */
    if(!packed_bytes||(packed_bytes&2047u)||packed_bytes>image_bytes||(be32(sector+52)<<16)!=BC_OP_END||BC_OP_END>image_bytes)return 0x23;
    for(i=0;i<image_bytes>>16;i++){
        page_place[i]=be32(sector+56u+4u*i);
        if((page_place[i]&3u)||page_place[i]+0x10000u>packed_bytes||(i<(BC_OP_END>>16)&&page_place[i]!=i<<16))return 0x23;
    }
    for(i=0;i<twos;i++){two_page[i]=sector[28+i];two_data[i]=TWO[i];if(two_page[i]>=(BC_OP_END>>16))return 0x23;}
    image_at=(file_code.bytes+2047u)&~2047u;cart_free=image_at+packed_bytes;
    bc_diag[D_IMAGE_BYTES]=image_bytes;bc_diag[D_CODE_BYTES]=file_code.bytes;bc_diag[D_TWOS]=twos;
#ifdef BC_VIDEO
    bar_total=(image_at>>11)+(packed_bytes>>11)+32u*twos+8u;
#ifdef BC_SOUND
    bar_total+=176u;                                /* las muestras fijas (tools/sound_packs.py) */
#endif
#endif
    /* El código traducido, al principio del cartucho. */
    if(file_code.bytes){
        if(file_code.bytes>CART_BYTES||cart_free>CART_BYTES)return 0x24;
        if(bc_load_sums[0]==0x53554d31u){
            if(bc_load_sums[1]!=file_code.bytes)return 0x26;
            if((error=cart_checked(file_code.lba,0,file_code.bytes,bc_load_sums[2],0x25))!=0)return error;
        }else if(cart_load(file_code.lba,0,file_code.bytes))return 0x25;
    }else if(bc_load_sums[0]==0x53554d31u&&bc_load_sums[1])return 0x26;
    /* La imagen, detrás. */
    if(cart_free>CART_BYTES)return 0x24;
    if((error=cart_checked(file_rom.lba+1u,image_at,packed_bytes,image_sum,0x27))!=0)return error;
    for(tries=0;;tries++){
        lba=file_rom.lba+1u+(packed_bytes>>11);
        for(i=0,s=0;i<twos;i++,lba+=32u){
            if(cd_read(lba,TWO[i],0x10000))return 0x29;
            SPOIL(1,TWO[i]+100);
            s=sum_words((const volatile u32 *)(const void *)TWO[i],0x10000,s);
        }
        if(s==pages_sum)break;
        if(tries>=LOAD_TRIES)return 0x2a;
        bc_diag[D_LOAD_AGAIN]++;
    }
    for(tries=0;;tries++){
        if(cd_read(lba,SPANS,(fix_bytes+2047u)&~2047u))return 0x2b;
        SPOIL(2,SPANS+100);
        if(sum_words((const volatile u32 *)(const void *)SPANS,fix_bytes,0)==fix_sum)break;
        if(tries>=LOAD_TRIES)return 0x2c;
        bc_diag[D_LOAD_AGAIN]++;
    }
    {int spans=bc_fix_load(SPANS);if(spans<0)return 0x2d;bc_diag[D_FIX_SPANS]=(u32)spans;}
    /* La prueba: un sector con cuántas interrupciones, la EEPROM inicial y el largo del guion; detrás, el guion. */
    if(cd_read(file_test.lba,sector,2048)||!same(sector,"BCT1",4))return 0x2e;
    m_stop=be32(sector+4);bc_diag[D_STOP]=m_stop;
#ifdef BC_MENU
    /* Con la portada, de la prueba solo cuenta cuándo parar: las interrupciones, con todos los reinicios. */
    menu_stop=m_stop;m_stop=0xffffffffu;has_eeprom=1;
#ifdef BC_REPORT
    script_bytes=be32(sector+8);
    if(script_bytes<12u||script_bytes>REC_ROOM||cd_read(file_test.lba+1u,REC,(script_bytes+2047u)&~2047u))return 0x30;
    bc_diag[D_REC_BYTES]=script_bytes-12u;          /* como si se hubieran apuntado: sin la marca del final */
#endif
    if(file_regions.lba&&(file_regions.bytes!=sizeof REGIONS||cd_read(file_regions.lba,REGIONS,sizeof REGIONS)||
       !same(REGIONS,"BCRG0001",8)||!be32(REGIONS+8)||be32(REGIONS+8)>BCF_REGIONS))return 0x31;
#else
    script_bytes=be32(sector+8);has_eeprom=be32(sector+12);
    memcpy(eeprom,sector+16,128);
    bc_diag[D_SCRIPT_BYTES]=script_bytes;
    if(script_bytes%12u)return 0x2f;
    if(script_bytes){
        if(script_load())return 0x30;
        m_script=SCRIPT;
    }
#endif
    cpu_cache_purge();
    return 0;
}

#ifdef BC_VIDEO
/* ---- la imagen: registros, disco y momentos ---- */
static u32 pri_latched;
static BcScene scene_rule;                          /* la escena en vigor (runtime/bc_scene.h) */
static volatile u32 video_ready;                    /* hay una imagen entera esperando al borrado vertical: sus nombres y líneas
                                                     * (runtime/bc_screen.h, bcs_ready) y sus registros, en regs_ready */
static bcv_u32 regs_ready[(sizeof(vdp2_ioregs_t)+3u)/4u];
#ifndef BC_NO_SLAVE
/* El segundo SH-2. Cada procesador tiene su caché y no ve lo que el otro escribe: lo que uno mira del otro va sin
 * caché (dirección | 0x20000000), y el segundo vacía la suya antes de cada trabajo. */
static u32 slave_busy_word;
#define SLAVE_BUSY (*(volatile u32 *)((uintptr_t)&slave_busy_word|0x20000000u))
#define SPRITES_DIRECT ((const BcsSprites *)((uintptr_t)&SPRITES|0x20000000u))
static u8 slave_off;                                /* no contesta: la lista la hace el principal (D_SLAVE_OFF) */
static void slave_objects(void)
{
#ifdef BC_SLAVE_TEST                                /* solo de prueba: en la lista número N, una instrucción ilegal; con -N, se queda colgado */
    static int lists;
    lists++;
    if(lists==(BC_SLAVE_TEST))__asm__ volatile(".word 0xffff");
    if(lists==-(BC_SLAVE_TEST))halt();
#endif
    cpu_cache_purge();
    bcs_objects_put(&SPRITES,&OBJECTS);
    SLAVE_BUSY=0;
    cpu_dual_master_notify();                       /* objects_send */
}
/* Espera a que acabe la lista que se le ha pedido. Si tarda más de lo que puede tardar se le vuelve a avisar, por si el aviso
 * se ha perdido. Si ni así, o si lo ha parado una excepción, se le apaga y desde entonces su trabajo lo hace el principal: el
 * juego va más lento, pero sigue. Como puede haberse quedado a medias, las listas empiezan de cero. */
static void slave_wait(void)
{
    u32 spins=0,asked=0;
    if(!SLAVE_BUSY)return;
    bc_diag[D_SLAVE_WAITS]++;
    while(SLAVE_BUSY){
        if(++spins<=400000u)continue;
        spins=0;bc_diag[D_SLAVE_AGAIN]++;
        if(++asked<4u&&!UNCACHED(&bc_diag[D_FAULT_KIND])){cpu_dual_slave_notify();continue;}
#ifdef BC_PADS                                      /* la orden de apagarlo va por el SMPC, que tiene que haber acabado con los mandos */
        {const u8 on=pads_on;const u32 since=bc_diag[D_BLANKS];
         pads_on=0;while(bc_diag[D_BLANKS]-since<2u){}
         smpc_smc_sshoff_call();pads_on=on;}
#else
        smpc_smc_sshoff_call();
#endif
        slave_off=1;bc_diag[D_SLAVE_OFF]=1;
        cpu_cache_purge();
        bcs_lists(&SCREEN);bcs_objects_put(&SPRITES,&OBJECTS);
        SLAVE_BUSY=0;                               /* lo último: el borrado vertical ya puede mandar la lista (video_blank_in) */
    }
}
#else
#define SPRITES_DIRECT (&SPRITES)
#define SLAVE_BUSY 0u
#endif
/* La línea que se está pintando (de 224 en adelante, el borrado). Leer EXTEN apunta los contadores. */
static u32 video_line(void)
{
    (void)*(volatile u16 *)0x25f80002u;
    return *(volatile u16 *)0x25f8000au&0x3ffu;
}
#define IN_BLANK() (*(volatile u16 *)0x25f80004u&8u)    /* TVSTAT: el borrado vertical */
/* LA LISTA DE OBJETOS, A VDP1 (runtime/bc_screen.h, bcs_objects_run). La imagen siguiente ya la pinta con ella.
 *
 * CUÁNDO SE MANDA. Nunca mientras VDP1 pinta. Lo que se escribe en su memoria se lo quita a él (al ritmo del emulador ajustado a
 * la consola, 22 ciclos por palabra: mandar una casilla de la lista cuesta la mitad que pintarla, y subir una nueva, el doble): con
 * cuatro jugadores no acababa algunas imágenes, y faltaban las casillas de encima. Además, cuando ha acabado, ni la lista que se toca
 * ni los sitios de caché que se llenan los usa ya nadie, tampoco si la anterior está enlazada y aún no se ha pintado.
 * Hacen falta dos cosas, la lista hecha y VDP1 quieto, y las dos avisan con una interrupción: el segundo SH-2 cuando la acaba y VDP1
 * cuando acaba la imagen. La que llega la última la manda, esté el juego haciendo lo que esté: le cuesta lo mismo que en el borrado,
 * donde no caben más de unas 40 casillas por subir. Estas dos interrupciones son las últimas de la cola: el borrado y los
 * mandos pasan por delante.
 * Si falta poco para que VDP1 empiece la imagen siguiente y no da tiempo (objects_fit), se deja para cuando la acabe: se va a ver en
 * el mismo momento que si se mandara ahora. Y si al llegar la imagen siguiente del juego aún no se ha mandado, ya no se manda: va
 * la nueva en su sitio (video_frame). Lo que no espera ninguna es dos borrados: el segundo la manda si VDP1 ha acabado y, si no, le mete
 * prisa: se manda en cuanto acabe, dé tiempo o no. Si llega otro borrado y sigue ahí (se ha perdido un aviso, o VDP1 no acaba
 * nunca), va como sea. */
static volatile u32 objects_pending;    /* hay una lista hecha o haciéndose, sin mandar */
static volatile u32 objects_press;      /* ya ha esperado bastante: en cuanto acabe VDP1 */
static u32 objects_again;               /* la última no se ha mandado, ni se va a mandar */
static u32 objects_since;               /* el barrido en que se pidió la primera de las que no se han mandado */
static u32 v1_lines;                    /* las líneas de un barrido, con su borrado: 263, o 313 a 50 Hz */
static volatile u32 v1_linked,v1_drawing;   /* casillas de la última lista mandada y de la que está pintando VDP1 */
static volatile u32 v1_spoiled;         /* hasta ese barrido, que VDP1 no acabe la imagen es porque se ha escrito en su memoria */
#define V1_DONE() (VDP1_REG[8]&2u)      /* EDSR: ha acabado la imagen que le tocaba */
/* masked: se llama en el borrado, con las interrupciones quitadas; si se ha pasado, su final está por contar. */
static void objects_apply(unsigned masked)
{
    const BcsSprites *w=SPRITES_DIRECT;
    const u32 uploads=w->uploads,blanks=bc_diag[D_BLANKS],drawing=!V1_DONE(),before=v1_spoiled;u32 later;
    v1_spoiled=blanks+0x40000000u;objects_press=0;
    bcs_objects_run(VRAM1,STORE.origin,STORE.where,w,SPRITES.room);
    v1_linked=w->count;
    if(uploads>bc_diag[D_UPLOADS_MAX])bc_diag[D_UPLOADS_MAX]=uploads;
    later=masked?!IN_BLANK():bc_diag[D_BLANKS]-blanks;              /* ha empezado otra imagen: se verá en la siguiente */
    if(later)bc_diag[D_LINKS_LATE]++;
    later=later||drawing?blanks+later+3u:blanks;                    /* lo que dure lo de la lista de antes sigue contando */
    v1_spoiled=(int)(before-later)>0?before:later;
}
/* La lista que espera, para quien la va a mandar o a dejar: a los demás ya no les toca. 0 si no hay. */
static u32 objects_claim(void)
{
    const u32 level=cpu_intc_mask_get();u32 mine;
    cpu_intc_mask_set(15);
    mine=objects_pending;objects_pending=0;
    cpu_intc_mask_set(level);
    return mine;
}
/* ¿Da tiempo antes de que VDP1 empiece la imagen siguiente? Subir una casilla es algo más de media línea; de las órdenes, que van
 * todas juntas por DMA, se cuentan 32 por línea. Antes de la línea 200 no se mira: esperar no ganaría nada. */
static u32 objects_fit(void)
{
    const BcsSprites *w=SPRITES_DIRECT;const u32 line=video_line();
    return line<200u||(w->count>>5)+(w->uploads*5u>>3)<(line<300u?v1_lines:512u)-line;
}
/* Los dos avisos: si no falta el otro, se manda. */
static void objects_send(void)
{
    if(!objects_pending||SLAVE_BUSY||!V1_DONE()||!(objects_press||objects_fit())||!objects_claim())return;
    objects_apply(0);bc_diag[D_LINKS_EARLY]++;
}
static void objects_notice(void){bc_interrupt((void *)(uintptr_t)objects_send);}
static volatile u32 timely_from;        /* el barrido desde el que se mira si VDP1 acaba: en una carga se están cambiando sus casillas */
/* CUÁNTAS CASILLAS CABEN EN UN BARRIDO: las que VDP1 pinta y deja sitio, al acabar, para mandarle la lista siguiente (32 por línea) antes
 * de que empiece otra imagen. Si se le piden más, o corta la imagen, o la lista siguiente tiene que ir mientras pinta, que también
 * la corta. A qué velocidad pinta una consola no se sabe, y los dos emuladores no dicen lo mismo: se aprende jugando, cada vez que avisa de
 * que ha acabado una imagen con bastantes casillas en la que nadie le ha tocado la memoria. Vale lo más deprisa que se le haya visto en
 * las últimas 64, porque el aviso puede llegar tarde pero nunca pronto. */
#define V1_SPARE 6u                     /* líneas que se dejan libres */
static volatile u32 v1_room=BCS_LIST_TILES;
static void objects_drawn(void)
{
    static u32 each,low=0xffffffffu,seen;                           /* líneas por cada 4.096 casillas */
    const u32 line=video_line(),count=v1_drawing,now=bc_diag[D_BLANKS];
    if(count>=192u&&V1_DONE()&&(int)(now-v1_spoiled)>=0&&(int)(now-timely_from)>=0){
        const u32 took=((line<300u?line:v1_lines+line-512u)<<12)/count;
        if(took<low)low=took;
        if(++seen>=64u||!each||low<each){
            u32 room;
            each=low;room=((v1_lines-V1_SPARE)<<12)/(each+128u);
            v1_room=room>BCS_LIST_TILES?BCS_LIST_TILES:room<BCS_LIST_LEAST?BCS_LIST_LEAST:room;
            if(seen>=64u){seen=0;low=0xffffffffu;}
        }
    }
    objects_send();
}
static void objects_ended(void){bc_interrupt((void *)(uintptr_t)objects_drawn);}
/* La lista de lo copiado en OBJECTS: la hace el segundo SH-2, si contesta. */
static void objects_start(void)
{
    if(!OBJECTS.again){objects_since=bc_diag[D_BLANKS];objects_press=0;}
#ifndef BC_NO_SLAVE
    if(!slave_off){SLAVE_BUSY=1;objects_pending=1;cpu_dual_slave_notify();return;}
#endif
    bcs_objects_put(&SPRITES,&OBJECTS);objects_pending=1;
    objects_send();
}
/* Al final de cada borrado VDP1 cambia de imagen, haya acabado o no de pintar la que tenía a medias. Si no había acabado (EDSR,
 * bit 0) era demasiado para él: a la segunda vez en poco rato, desde ahora se le piden 40 casillas menos; y si acaba ocho con todas
 * las que se le dejan, una más (con menos, que no dicen si cabrían, cada 32: que un mal rato no dure la partida entera).
 * Si es que se le estaba escribiendo en la memoria no cuenta, salvo que se repita (tres de las ocho últimas)
 * con una lista de las largas: entonces lo que pasa es que no hay ya un rato en que no pinte. Es la red de seguridad de v1_room, por
 * si lo aprendido no vale para todas las listas. Según si el cambio de imagen pasa un poco antes o un poco después de esta interrupción
 * (en los dos emuladores, después), lo que dice es de la última imagen o de la penúltima: se tienen en cuenta las dos. */
static void objects_timely(void)
{
    static u32 first,before,cuts,good,limit=BCS_LIST_TILES;
    const u32 most=OBJECTS.most,count=v1_drawing<before?v1_drawing:before,now=bc_diag[D_BLANKS];
    before=v1_drawing;v1_drawing=v1_linked;
    if(!most)return;
    if((int)(now-timely_from)<0||!count)cuts=0;
    else if(VDP1_REG[8]&1u){
        cuts=(cuts<<1)&0xffu;
        if(limit<BCS_LIST_TILES&&(good+=count>=most?4u:1u)>=32u){good=0;limit++;}
    }else{
        const u32 spoiled=(int)(now-v1_spoiled)<0;u32 bits,run=0;
        bc_diag[D_V1_SHORT]++;
        cuts=((cuts<<1)&0xffu)|1u;
        for(bits=cuts;bits;bits&=bits-1u)run++;
        if(!spoiled&&now-first>30u)first=now;
        else if(!spoiled||(run>=3u&&count*4u>=most*3u)){
            const u32 less=count<most?count:most;
            first=now-31u;cuts=0;good=0;
            limit=less<BCS_LIST_LEAST+40u?BCS_LIST_LEAST:less-40u;
        }
    }
    OBJECTS.most=bc_diag[D_V1_MOST]=limit<v1_room?limit:v1_room;
}
/* Nada en pantalla, ya: ni fondos ni objetos (directo a los registros, sin esperar al borrado). */
static SELDOM void video_hide(void)
{
    volatile u16 *r=(volatile u16 *)0x25f80000u;unsigned i;
    r[0x20/2]=0;
    for(i=0;i<4;i++)r[0xf0/2+i]=0;
    vdp2_scrn_display_set(VDP2_SCRN_DISP_NONE);
    for(i=0;i<8;i++)vdp2_sprite_priority_set(i,0);
}
/* El rótulo de una carga (runtime/bc_screen.h, bcs_sign): NBG2, con su plano aparte, desde el borrado vertical siguiente.
 * wait: PLEASE WAIT, abajo a la derecha, y si no NOW LOADING, en el centro (cuál toca: runtime/bc_scene.h, bc_sign).
 * Va siempre solo y sobre negro: quien lo pone ha quitado antes la imagen (video_hide). Sus colores son los de
 * las letras del menú. Lo quita video_regs, con la primera imagen, y entonces vuelven los del juego: si volvieran al acabar el
 * paquete, el rótulo se oscurecería mientras se carga el sonido. */
static u32 sign_on;
#define NBG2_PLANE(at) (regs->mpabn2=regs->mpcdn2=(u16)(((at)>>14)*0x0101u))    /* los cuatro planos de NBG2, todos ese */
static SELDOM_CART void video_sign(u32 wait)
{
    vdp2_ioregs_t *regs=vdp2_regs_get();
    if(!SCREEN.grid)bcs_grid_colours(&SCREEN);
    sign_on=1;
    bc_diag[wait?D_SIGNS_WAIT:D_SIGNS_LOADING]++;
    NBG2_PLANE(BCS_SIGN);regs->clofen=0;
    vdp2_scrn_scroll_x_set(VDP2_SCRN_NBG2,(fix16_t)((wait?BCS_WAIT_X:BCS_SIGN_X)<<16));
    vdp2_scrn_scroll_y_set(VDP2_SCRN_NBG2,(fix16_t)((wait?BCS_WAIT_Y:0u)<<16));
    vdp2_scrn_priority_set(VDP2_SCRN_NBG2,7);
    /* Solo, sobre negro: el plano con sus huecos transparentes, y detrás el color de fondo de la pantalla, negro.
     * Opaco (VDP2_SCRN_DISP_NBG2), los huecos salían del color 0 del juego, que en mitad de un fundido es gris o blanco. */
    colour(0,0,0);
    vdp2_scrn_display_set(VDP2_SCRN_DISPTP_NBG2);
    vdp2_sync();
}
#ifdef BC_SOUND
/* Del disco a la memoria del SCSP, que se escribe en palabras. 0 si va bien. */
typedef struct{u32 at,left;}SoundTake;
static int sound_take(u8 *data,u32 bytes,void *ctx)
{
    SoundTake *t=ctx;u32 now=bytes<t->left?bytes:t->left,i;
    for(i=0;i<now;i+=2)SCSP_RAM[(t->at+i)>>1]=(u16)((data[i]<<8)|data[i+1]);
    t->at+=now;t->left-=now;
    return 0;
}
static int sound_load(u32 lba,u32 at,u32 bytes)
{
    SoundTake t={at,bytes};
    return bytes&&cd_read_run(lba,BOUNCE,(bytes+2047u)>>11,BOUNCE_SECTORS,sound_take,&t)?1:0;
}
/* Dos trozos que están seguidos en el disco (cada uno, hasta el final de su sector), con una sola orden al lector. */
typedef struct{u32 at[2],left[2],room[2];unsigned part;}SoundTake2;
static int sound_take2(u8 *data,u32 bytes,void *ctx)
{
    SoundTake2 *t=ctx;
    while(bytes&&t->part<2u){
        const unsigned k=t->part;
        u32 here=bytes<t->room[k]?bytes:t->room[k],now=here<t->left[k]?here:t->left[k],i;
        for(i=0;i<now;i+=2)SCSP_RAM[(t->at[k]+i)>>1]=(u16)((data[i]<<8)|data[i+1]);
        t->at[k]+=now;t->left[k]-=now;t->room[k]-=here;data+=here;bytes-=here;
        if(!t->room[k])t->part++;
    }
    return 0;
}
static int sound_load2(u32 lba,u32 at0,u32 bytes0,u32 at1,u32 bytes1)
{
    SoundTake2 t={{at0,at1},{bytes0,bytes1},{(bytes0+2047u)&~2047u,(bytes1+2047u)&~2047u},0};
    const u32 sectors=(t.room[0]+t.room[1])>>11;
    return sectors&&cd_read_run(lba,BOUNCE,sectors,BOUNCE_SECTORS,sound_take2,&t)?1:0;
}
/* Una palabra a cero detrás de un bloque de muestras recién cargado, si cabe antes de limit. Para interpolar la última
 * muestra de un sonido el SCSP lee la siguiente, y la del último sonido de un bloque cae justo detrás de lo cargado, donde
 * queda lo que hubiera: lo de un bloque anterior más largo o, en una consola recién encendida, cualquier cosa, porque la BIOS
 * no borra esta memoria. Se oiría como un chasquido al acabar ese sonido. Lo encontró la prueba de la memoria sin borrar
 * (docs/fase6-consola.md, sección 5). */
static void sound_end(u32 end,u32 limit)
{
    end=(end+1u)&~1u;
    if(end+2u<=limit)SCSP_RAM[end>>1]=0;
}
/* Los dos juegos de muestras: SOUND.BIN, con las voces de exportación, y SOUNDJ.BIN, con las japonesas (los demás efectos
 * son los mismos). Está cargado el que diga el ajuste VOICES; si el disco no lleva el segundo, siempre el primero. */
static u32 sound_set;
static SELDOM_CART int sound_fixed(u32 set)
{
    if(!file_sound[set].lba)return 0x51;
    if(cd_read(file_sound[set].lba,sector,2048)||bsn_file_head(sector,&sound_file))return 0x52;
    if(sound_load(file_sound[set].lba+sound_file.fixed_sector,BSN_CLIPS_AT,sound_file.fixed_bytes))return 0x53;
    sound_end(BSN_CLIPS_AT+sound_file.fixed_bytes,sound_file.scene_at);
    sound_set=set;
    return 0;
}
#ifdef BC_MENU
#define SOUND_WANTED ((u32)(front.game.voices&&file_sound[1].lba))
#else
#define SOUND_WANTED 0u
#endif
/* Arranca el sonido: el 68000 aparcado (su programa es un salto a sí mismo), el SCSP a todo volumen con las voces
 * calladas y las muestras fijas en su sitio. Como el módulo de sonido de The Punisher y saturn/audio/sat_scsp.c del
 * kit. El programa de efectos se borra: si quien ha arrancado el disco (la BIOS, el menú de un cartucho) ha dejado uno en marcha,
 * seguiría escribiendo su eco encima de las muestras. Devuelve 0 si va bien. */
static SELDOM int sound_init(void)
{
    u32 n,i;int error;
    smpc_smc_sndoff_call();
    for(i=0;i<512u;i++)SCSP_EFFECTS[i]=0;
    SCSP_RAM[0]=0x0007u;SCSP_RAM[1]=0xfffcu;        /* reset del 68000: puntero de pila */
    SCSP_RAM[2]=0x0000u;SCSP_RAM[3]=0x0010u;        /* y contador de programa */
    SCSP_RAM[8]=0x60feu;                            /* bra.s a sí mismo */
    smpc_smc_sndon_call();
    SCSP_MIXER=0x020fu;                             /* 512 KiB de memoria, volumen general al máximo */
    for(n=0;n<32;n++)for(i=0;i<12;i++)SCSP_SLOT[(n<<4)+i]=0;
    SCSP_SLOT[0]=0x1000u;                           /* que mire las teclas: todas sueltas */
    if((error=sound_fixed(SOUND_WANTED))!=0)return error;
    bsn_reset(&SOUND);
    return 0;
}
#ifdef BC_MENU
/* Lo que ofrece la prueba de sonido del menú: lo que haya en la tabla que se acaba de cargar. */
static void menu_sounds(void)
{
    static u16 music[BSN_TESTS] LOW,sound[BSN_ROWS_MAX] LOW;
    BcfMenu *m=&front.menu;
    m->music=music;m->musics=(u16)bsn_list(&SOUND,0,music,BSN_TESTS);if(m->music_at>=m->musics)m->music_at=0;
    m->sound=sound;m->sounds=(u16)bsn_list(&SOUND,1,sound,BSN_ROWS_MAX);if(m->sound_at>=m->sounds)m->sound_at=0;
    m->titles[0]=PAGE[BCF_TITLES_EN>>16]+(BCF_TITLES_EN&0xffffu);m->titles[1]=PAGE[BCF_TITLES_ES>>16]+(BCF_TITLES_ES&0xffffu);
    m->titles[2]=PAGE[BCF_TITLES_PT>>16]+(BCF_TITLES_PT&0xffffu);       /* STAGE SELECT: los rótulos de los niveles, del programa */
    if(front.menu_on)bcf_redraw(&front);
}
#endif
/* La tabla y las muestras de una escena, si no son las que hay. Lo que sonaba se calla; la música, que la lectura
 * del disco ha parado, sigue después donde iba (sound_cd_tick). El directorio de SOUND.BIN se lee la primera vez y
 * se queda en sector (después del arranque nadie más lo usa); la tabla y las muestras, que van seguidas en el
 * disco, con una sola orden al lector. Si la carga de gráficos no ha dejado puesto su rótulo, esta pone PLEASE WAIT, solo y
 * sobre negro como todos: la imagen que hay se quita, y vuelve con la primera que haga el juego después. */
#ifdef BC_VIDEO
#define SOUND_SIGN() do{if(!sign_on){while(video_ready){}video_hide();video_sign(1);}}while(0)
#else
#define SOUND_SIGN() ((void)0)
#endif
static void sound_scene(u32 key)
{
    static u8 have_dir;
    u32 first,table,clips,tries,began=bc_diag[D_BLANKS];
#ifdef BC_MENU
    /* Ha cambiado el ajuste VOICES: el otro juego de muestras entero, unos dos segundos sin hacer caso a los mandos. Se lee
     * cuando el juego vuelve a oírse: con el título puesto otra vez detrás del menú, o al empezar la partida si se ha
     * elegido Game Start antes. */
    if(!front.quiet&&SOUND_WANTED!=sound_set){
        int error;
        SOUND_SIGN();
        bsn_hold(&SOUND);
        if((error=sound_fixed(SOUND_WANTED))!=0)boot_fail_as(STOP_READ,"no se puede leer el otro juego de voces",(u32)error);
        have_dir=1;sound_key=0xfffffffeu;sound_first=0;
    }
#endif
    if(key==sound_key)return;
    sound_key=key;
    load_open(key);
    if(!have_dir){
        if(cd_read(file_sound[sound_set].lba,sector,2048))boot_fail_as(STOP_READ,"no se puede leer el sonido de la escena",key);
        have_dir=1;
        load_mark(9);
    }
    if(bsn_file_scene(sector,&sound_file,key,&first,&table,&clips))boot_fail_as(STOP_READ,"no se puede leer el sonido de la escena",key);
    if(first==sound_first)return;                   /* otra escena con las mismas (las que no tienen juego propio) */
    SOUND_SIGN();
    bsn_hold(&SOUND);
    for(tries=0;;tries++){
        if(sound_load2(file_sound[sound_set].lba+first,BSN_TABLE,table,sound_file.scene_at,clips))
            boot_fail_as(STOP_READ,"no se puede leer el sonido de la escena",key);
        sound_end(sound_file.scene_at+clips,BSN_RAM_BYTES);
        SPOIL(4,SCSP_RAM+(BSN_TABLE>>1));
        if(!bsn_table(&SOUND))break;
        if(tries>=LOAD_TRIES)boot_fail_as(STOP_DATA,"tabla de sonido mal formada",key);
        bc_diag[D_LOAD_AGAIN]++;
    }
    load_mark(10);
    sound_first=first;
#ifdef BC_MENU
    menu_sounds();
#endif
    load_mark(12);
    bc_diag[D_SND_LOADS]++;bc_diag[D_SND_LOAD_BLANKS]+=bc_diag[D_BLANKS]-began;
    pace_forget();                                   /* la carga no cuenta como retraso del juego */
}
/* Una vez por interrupción del juego: manda al lector la orden apuntada cuando está libre y, unas dos veces por
 * segundo, mira qué dice. Una música que tendría que sonar y no suena (el lector parado o en otra pista, tres
 * miradas seguidas) se pide otra vez, hasta CD_TRIES veces: en una consola una orden mandada mientras el lector se
 * mueve se puede perder. La que suena una vez se deja en paz cuando ya se la ha visto sonar. (Lo mismo que hace
 * The Punisher.)
 *
 * Después de una lectura de datos que ha parado la música (cd_rest): si en CD_GO_WAIT llamadas el juego no ha
 * pedido otra, sigue donde iba. Se manda el lector al sector en que se paró y, cuando dice que está parado en la
 * pista, se le manda tocarla sin mover el lector (bit 7 del modo de tocar): sigue desde ahí y el bucle sigue siendo
 * la pista entera. Si no llega, la que se repite vuelve a empezar; la que suena una vez se queda sin acabar. */
static void sound_cd_tick(void)
{
    u32 status,track;
    if(cd_stopped){
        cd_stopped=0;
        cd_go=(u8)((!cd_pending&&cd_track&&SOUND.music_on&&cd_resume)?CD_GO_WAIT:0u);
    }
    if(cd_pending){
        if(CD_HIRQ&CD_CMOK){
            CD_HIRQ=(u16)~CD_CMOK;
            CD_CR1=cd_want[0];CD_CR2=cd_want[1];CD_CR3=cd_want[2];CD_CR4=cd_want[3];    /* CR4 lanza la orden */
            cd_pending=0;cd_used=1;cd_unread=1;cd_audio=(u8)(cd_want[0]==0x1000u);bc_diag[D_CD_COMMANDS]++;
        }
        cd_watch=0;return;
    }
    if(!(CD_HIRQ&CD_CMOK)){cd_watch=0;return;}
    /* Mientras la respuesta a una orden no se lee entera (hasta el cuarto registro) el lector no vuelve a poner en
     * ellos su estado: se vería siempre el del momento de la orden. */
    if(cd_unread){volatile u16 sink;sink=CD_CR1;sink=CD_CR2;sink=CD_CR3;sink=CD_CR4;(void)sink;cd_unread=0;cd_watch=0;return;}
    if(cd_go){
        cd_watch=0;
        if(cd_go!=CD_GO_SEEK){
            if(--cd_go)return;
            if(cd_resume<=1u){                      /* no había llegado a sonar: desde el principio */
                cd_resume=0;sound_cd(cd_play);cd_from=1;cd_idle=0;bc_diag[D_CD_FROM_TOP]++;
                return;
            }
            {u16 seek[4];
             seek[0]=(u16)(0x1180u|((cd_resume>>16)&0x7fu));seek[1]=(u16)cd_resume;seek[2]=0;seek[3]=0;   /* ir a ese sector */
             sound_cd(seek);}
            cd_go=CD_GO_SEEK;cd_go_looks=0;
            return;
        }
        status=(CD_CR1>>8)&0x0fu;track=CD_CR2&0xffu;
        {volatile u16 sink;sink=CD_CR3;sink=CD_CR4;(void)sink;}
        if(status==1u&&track==cd_track){            /* parado en su pista: tocarla sin mover el lector */
            u16 again[4];
            again[0]=0x1000u;again[1]=cd_play[1];again[2]=(u16)(cd_play[2]|0x8000u);again[3]=cd_play[3];
            sound_cd(again);cd_from=cd_resume;bc_diag[D_CD_RESUME_AT]=cd_resume;cd_resume=0;cd_go=0;cd_idle=0;
            bc_diag[D_CD_RESUMED]++;
        }else if(++cd_go_looks>CD_GO_PATIENCE){     /* no llega */
            cd_go=0;cd_resume=0;
            if(!cd_once){sound_cd(cd_play);cd_from=1;cd_idle=0;bc_diag[D_CD_FROM_TOP]++;}
        }
        return;
    }
    if(++cd_watch<32u)return;
    cd_watch=0;status=(CD_CR1>>8)&0x0fu;track=CD_CR2&0xffu;bc_diag[D_CD_STATUS]=(status<<8)|track;
    {volatile u16 sink;sink=CD_CR3;sink=CD_CR4;(void)sink;}
    if(!cd_track||!SOUND.music_on)return;
    if(status==3u&&track==cd_track){cd_seen=1;cd_idle=0;cd_tries=0;bc_diag[D_CD_LOOKS]++;bc_diag[D_CD_PLAYING]++;return;}
    if(cd_once&&cd_seen)return;                     /* la que suena una vez ya ha sonado */
    bc_diag[D_CD_LOOKS]++;
    if(!(0x20eu>>status&1u)){cd_idle=0;return;}      /* ni parado (1 y 2), ni tocando otra cosa (3), ni en error (9): esperar */
    if(++cd_idle<3u)return;
    cd_idle=0;
    if(cd_tries>=CD_TRIES){if(cd_tries==CD_TRIES){cd_tries++;bc_diag[D_CD_GAVE_UP]++;}return;}     /* no hay manera: se deja */
    cd_tries++;sound_cd(cd_play);cd_from=1;bc_diag[D_CD_AGAIN_PLAY]++;
}
#endif
/* Los dos archivos de paquetes: PACKS.BIN y, para los textos en japonés, PACKSJ.BIN (tools/gfx_packs.py --japanese). Está
 * abierto el del idioma con el que corre el juego; si el disco no lleva el segundo, siempre el primero. */
static u32 packs_set;
static BcHave packs_have;                           /* qué hay cargado (runtime/bc_scene.h) */
static u32 packs_split;                             /* el archivo trae los personajes aparte */
typedef char packs_same_keys[BC_PART==BCS_KEY_PART&&BC_FIGHTER==BCS_KEY_FIGHTER&&BC_TRIMMED==BCS_KEY_SHORT&&BC_PEOPLE==BCS_PEOPLE&&
                             BC_SLOTS<BCS_FIGHTERS?1:-1];
#ifdef BC_MENU
#define PACKS_WANTED ((u32)(m_language==1u&&file_packs[1].lba))
#else
#define PACKS_WANTED 0u
#endif
static SELDOM_CART int packs_open(u32 set)
{
    u32 i;
    packs_set=set;SCREEN.loaded=0;bc_have_none(&packs_have);
    for(i=0;i<BCS_RUNS;i++)HELD.first[i]=0;         /* los que esperaban en memoria son del otro */
    if(!file_packs[set].lba||cd_read(file_packs[set].lba,pack_dir,2048))return -1;
    packs_split=bcs_dir_find(pack_dir,BC_FIGHTER)!=0;
    return 0;
}
/* Un paquete de gráficos, del disco a la memoria: una sola orden al lector y, según llegan los
 * sectores (a PACK_IN), la carga de runtime/bc_screen.h (bcs_pack_feed) los descomprime y pone cada cosa en su sitio;
 * cuando al almacén ya no le cabe más se deja de leer. */
#define PACK_IN (BOUNCE+BCS_PACK_ROOM)
#define PACK_IN_SECTORS ((sizeof BOUNCE-BCS_PACK_ROOM)/2048u)
#ifdef BC_LOAD_LOG
static void pack_mark(unsigned part){load_mark(part==BCS_PACK_PARTS?0u:1u+part);}
#define PACK_MARK pack_mark
#else
#define PACK_MARK 0
#endif
static int pack_take(u8 *data,u32 bytes,void *ctx){SPOIL(3,data);return bcs_pack_feed(ctx,data,bytes)!=0;}
/* Si el paquete se leyó con uno anterior y está esperando en el almacén (runtime/bc_screen.h, bcs_held), se carga de
 * ahí, de una vez y sin tocar el lector: la música no se corta. Si no, del disco, y detrás de él los que tienen que
 * esperar. */
static SELDOM void pack_load(u32 key,u32 slot)
{
    u32 sectors,from,i,tries;BcsPackLoad l;const u8 *e=bcs_dir_find(pack_dir,key);
    if(!e){bc_diag[D_NO_PACK]++;return;}
    sectors=BCS_DIR_BYTES(e)>>11;
    for(tries=0;;tries++){
        from=bcs_held(&HELD,&STORE,e);
        bcs_pack_open(&l,&SCREEN,&STORE,key,slot,PACK_MARK);
        if(from){
            pack_take((u8 *)(uintptr_t)from,sectors<<11,&l);
            bc_diag[D_HELD_PACKS]++;
        }else{
            if(cd_read_run(file_packs[packs_set].lba+BCS_DIR_FIRST(e),PACK_IN,sectors,PACK_IN_SECTORS,pack_take,&l))
                boot_fail_as(STOP_READ,"no se puede leer un paquete de graficos",key);
            for(i=0;i<BCS_RUNS&&l.ended;i++)
                if(HELD.first[i]&&cd_read(file_packs[packs_set].lba+HELD.first[i],(u8 *)(uintptr_t)(STORE.at[i]+STORE.room[i]),
                                          HELD.full[i]-STORE.room[i]))
                    boot_fail_as(STOP_READ,"no se puede leer un paquete de graficos",key);
        }
        if(l.ended)break;
        if(tries>=LOAD_TRIES)boot_fail_as(STOP_DATA,"paquete de graficos mal formado",(u32)l.bad);
        bc_diag[D_LOAD_AGAIN]++;
        for(i=0;i<BCS_RUNS;i++)HELD.first[i]=0;         /* esta vez del disco, aunque estuviera esperando */
    }
    bc_diag[D_PACKS_READ]++;
}
/* Los paquetes que faltan para jugar en la escena key con los personajes who (runtime/bc_scene.h, bc_need): el de la escena,
 * entero; o, por partes, el de cada personaje que no estuviera y el de la escena sin ellos. Mientras tanto solo se ve el rótulo:
 * NOW LOADING en las cargas de antes de un nivel y PLEASE WAIT en las de en medio (bc_sign).
 * Si lo único que falta es un personaje que entra a mitad de la escena, ni los planos ni las casillas que hay en VDP1 cambian
 * (mid), y la imagen que había vuelve tal cual con la primera que haga el juego. Los dos rótulos van siempre solos, sobre
 * negro, como al encender y antes de cada nivel: también en esas cargas (debajo de NOW LOADING quedaba la escena de antes del
 * nivel a medio apagar, que no es negro, y debajo de PLEASE WAIT la escena quieta). Al acabar ese, las SIGN_BLACK imágenes siguientes tampoco se ven: son el final de ese apagado. */
enum{SIGN_BLACK=4};
static u32 sign_black;                               /* imágenes que quedan sin verse después de un NOW LOADING de esos */
static SELDOM_CART void packs_load(u32 key,u32 who)
{
    u32 slot=0,began=bc_diag[D_BLANKS],pack=bc_need(&packs_have,key,who,packs_split,&slot);
    const u32 mid=bc_soft(&packs_have,key,pack);
    static u32 kept[BC_SLOTS+1u],bytes[BC_SLOTS+1u],loaded;         /* loaded: ya ha habido una carga desde que se encendió */
    const u32 wait=bc_sign(!loaded,&packs_have,key,RAMB)==BC_SIGN_WAIT;
    if(pack==BC_NOTHING)return;
    loaded=1;
    timely_from=bc_diag[D_BLANKS]+0x40000000u;
    if(mid){
        bc_diag[D_PACKS_MID]++;
        while(video_ready){}                        /* la que esperaba entra antes: después taparía el rótulo */
        if(!wait)sign_black=SIGN_BLACK;
        video_hide();
    }else{
        video_ready=0;                              /* si la última imagen de la escena de antes no ha entrado, ya no entra */
        video_hide();
    }
    video_sign(wait);
    load_open(key);
    /* Este procesador va a mirar y a escribir SPRITES, y su caché puede tener lo de antes de que lo escribiera el otro. */
    cpu_cache_purge();
    memcpy(WORK.load.map,GFX_HIGH+BCS_SHADOW,sizeof WORK.load.map);     /* de ese sitio es el final de la ventana */
    if(!mid){bcs_lists(&SCREEN);objects_again=0;}   /* las órdenes que hubiera apuntan a las casillas de antes */
    for(;pack!=BC_NOTHING;pack=bc_need(&packs_have,key,who,packs_split,&slot)){
        const u32 which=pack>=BC_FIGHTER?slot:BC_SLOTS;
        pack_load(pack,slot);bc_got(&packs_have,pack,slot);
        kept[which]=STORE.kept;bytes[which]=STORE.bytes+(pack<BC_PART?4u*STORE.numbers:pack<BC_FIGHTER?4u*BCS_STORE_MAX:0u);
    }
    memcpy(GFX_HIGH+BCS_SHADOW,WORK.load.map,sizeof WORK.load.map);
    bc_diag[D_STORE_KEPT]=kept[BC_SLOTS];bc_diag[D_STORE_BYTES]=bytes[BC_SLOTS];
    for(slot=0;slot<BC_SLOTS;slot++)if(packs_have.who[slot]){bc_diag[D_STORE_KEPT]+=kept[slot];bc_diag[D_STORE_BYTES]+=bytes[slot];}
    /* La lista que toca ver ahora (la copiada en el borrado anterior), otra vez, con las casillas de lo cargado. */
    OBJECTS.again=objects_again;objects_again=0;
    bcs_objects_put(&SPRITES,&OBJECTS);
    bcs_objects_run(VRAM1,STORE.origin,STORE.where,&SPRITES,SPRITES.room);v1_linked=SPRITES.count;
    timely_from=bc_diag[D_BLANKS]+4u;
    bc_diag[D_PACKS]++;bc_diag[D_LOAD_BLANKS]+=bc_diag[D_BLANKS]-began;
    if(wait)bc_diag[D_WAIT_BLANKS]+=bc_diag[D_BLANKS]-began;
    load_mark(8);
    pace_forget();                                   /* la carga no cuenta como retraso del juego */
}
/* WCTLA con el letrero partido: en NBG0 y en NBG1, la ventana W0 puesta; lo que tapa en cada uno (dentro o fuera) se ha
 * elegido mirando la imagen de los dos emuladores (tools/split_check.py). */
#ifndef SPLIT_WINDOWS
#define SPLIT_WINDOWS 0x0302u
#endif
static BCS_PART void video_regs(const BcsRegs *r)
{
    static const vdp2_scrn_t screens[3]={VDP2_SCRN_NBG0,VDP2_SCRN_NBG1,VDP2_SCRN_NBG2};
    vdp2_ioregs_t *regs=vdp2_regs_get();unsigned i,mask=0;
    for(i=0;i<3;i++){
        if(!r->on[i])continue;
        mask|=1u<<i;
        vdp2_scrn_scroll_x_set(screens[i],(fix16_t)((u32)r->scx[i]<<16));
        vdp2_scrn_scroll_y_set(screens[i],(fix16_t)((u32)r->scy[i]<<16));
        vdp2_scrn_priority_set(screens[i],r->priority[i]);
    }
    NBG2_PLANE(BCS_NAMES1);                         /* por si lo último era el rótulo de una carga */
    regs->scrctl=r->lines?0x0002u:0u;               /* desplazamiento horizontal por líneas en NBG0, todas las líneas */
    /* El letrero que no cabe (runtime/bc_screen.h, BCS_SQUASH). Sin encoger nada: NBG1, que en esa escena está libre,
     * mira el plano y las casillas de NBG0 (banco A1) y pinta el trozo de la derecha arrimado a la izquierda; NBG0 pinta
     * el resto arrimado a la derecha, y la ventana W0 reparte la pantalla entre los dos. Los turnos, solo mientras dura:
     *   A0  nombres de NBG2 en T0, casillas de NBG2 en T4, procesador en T7 (NBG1 ya no lee aquí)
     *   A1  nombres de NBG0 en T0 y de NBG1 en T1, casillas de NBG0 en T2 y de NBG1 en T3, procesador en T7
     *   B0 y B1  solo el procesador
     * Cada fondo lee una vez sus nombres y una vez sus casillas, como siempre, y las casillas en un turno que el manual
     * da por bueno para el de sus nombres (T0 con T2, T1 con T3). */
    {static u16 own[3];static u8 kept;const unsigned split=r->squash;
     if(!kept){own[0]=regs->mpabn1;own[1]=regs->mpcdn1;own[2]=regs->mpofn;kept=1;}
     regs->zmctl=0;regs->zmxin0=1;regs->zmxdn0=0;
     regs->cyca0l=split?0x2fffu:(u16)(bcs_cycles[0][0]<<12|bcs_cycles[0][1]<<8|bcs_cycles[0][2]<<4|bcs_cycles[0][3]);
     regs->cyca1l=split?0x0145u:(u16)(bcs_cycles[1][0]<<12|bcs_cycles[1][1]<<8|bcs_cycles[1][2]<<4|bcs_cycles[1][3]);
     regs->cycb0l=split?0xffffu:(u16)(bcs_cycles[2][0]<<12|bcs_cycles[2][1]<<8|bcs_cycles[2][2]<<4|bcs_cycles[2][3]);
     regs->cycb1l=split?0xffffu:(u16)(bcs_cycles[3][0]<<12|bcs_cycles[3][1]<<8|bcs_cycles[3][2]<<4|bcs_cycles[3][3]);
     regs->mpabn1=split?regs->mpabn0:own[0];regs->mpcdn1=split?regs->mpcdn0:own[1];
     regs->mpofn=split?(u16)((own[2]&~0x0070u)|((own[2]&0x0007u)<<4)):own[2];
     /* W0, en puntos de pantalla (a esta anchura el registro lleva el doble): dentro, NBG1; fuera, NBG0. */
     regs->wpsx0=(u16)(BCS_SPLIT_X<<1);regs->wpex0=(u16)(351u<<1);regs->wpsy0=0;regs->wpey0=(u16)BCS_SPLIT_Y;
     regs->wctla=split?SPLIT_WINDOWS:0u;
     if(split){
        mask|=2u;
        vdp2_scrn_scroll_x_set(VDP2_SCRN_NBG0,(fix16_t)((((u32)r->scx[0]-BCS_SPLIT_LEFT)&0x3ffu)<<16));
        vdp2_scrn_scroll_x_set(VDP2_SCRN_NBG1,(fix16_t)((((u32)r->scx[0]+BCS_SPLIT_RIGHT)&0x3ffu)<<16));
        vdp2_scrn_scroll_y_set(VDP2_SCRN_NBG1,(fix16_t)((u32)r->scy[0]<<16));
        vdp2_scrn_priority_set(VDP2_SCRN_NBG1,r->priority[0]);
     }}
    regs->lsta0u=(u16)(BCS_LINES>>17);regs->lsta0l=(u16)((BCS_LINES>>1)&0xffffu);
    regs->spctl=0x0001;                             /* sprites de tipo 1, todo paleta: 3 bits de prioridad y 11 de color */
    /* Detrás de las opciones, oscurecido: se le resta lo mismo a los tres componentes de todo menos NBG2. */
    regs->clofen=r->dim?0x0063u:0u;regs->clofsl=0;
    regs->coar=regs->coag=regs->coab=(u16)((0u-r->dim)&0x1ffu);
    /* Detrás de un NOW LOADING (packs_load) aún no se ve nada: ni fondos ni objetos. Fuera de eso los objetos se ven
     * aunque la placa tenga apagados los tres fondos (hasta la v0.4.6 se apagaban con ellos, y la escena de la
     * presentación que va antes de «It's me!!», que es toda de objetos, salía en negro); cuando no se tienen que ver,
     * bcs_frame ya da sus prioridades a cero. */
    {const unsigned hidden=sign_black!=0;
     if(hidden){sign_black--;mask=0;}
     for(i=0;i<8;i++)vdp2_sprite_priority_set(i,hidden?0:r->sprite[i]);}
    vdp2_scrn_display_set((vdp2_scrn_disp_t)mask);
    /* La imagen ya está entera: lo suyo, para el mismo borrado (video_blank_in). */
    {const u32 level=cpu_intc_mask_get();const bcv_u32 *from=(const bcv_u32 *)(const void *)regs;
     cpu_intc_mask_set(15);
     for(i=0;i<sizeof regs_ready/4u;i++)regs_ready[i]=from[i];
     if(sign_on){sign_on=0;if(!SCREEN.grid)bcs_grid_colours_back(&SCREEN);}
     bcs_ready(&SCREEN);video_ready=1;cpu_intc_mask_set(level);}
}
#ifdef BC_TEST_READ
static int test_take(u8 *data,u32 bytes,void *ctx){(void)data;(void)bytes;(void)ctx;return 0;}
#endif
#ifdef BC_MENU
/* El juego corre sin que se vea: en pantalla sigue la última imagen, con la rejilla del menú si está abierto, o no hay nada. Solo
 * hay algo que hacer si la rejilla ha cambiado; si lo apuntado la vez anterior aún no ha entrado, en la interrupción
 * siguiente. Aquí no se espera a nadie: cuanto antes acabe de arrancar, mejor. */
static void video_covered(void)
{
    BcvFrame f;BcsRegs r;
    if(!front.redraw||video_ready)return;
    front.redraw=0;
    bcs_frame(&SCREEN,IO,0,0,&f,&r);
    video_regs(&r);
}
#endif
static BCS_PART void video_frame(u32 n)
{
    BcvFrame f;BcsRegs r;u32 key,slot,part=pace_part;
    (void)n;
#ifdef BC_FAULT_TEST                                /* solo de prueba: una instrucción ilegal, para ver el aviso */
    if(n==(u32)(BC_FAULT_TEST))__asm__ volatile("mov #0x12,r1\n mov #0x34,r2\n .word 0xffff":::"r1","r2");
#endif
#ifdef BC_STOP_TEST                                 /* solo de prueba: una parada de esa clase (STOP_READ...), para ver su aviso */
    if(n==600u)boot_fail_as(BC_STOP_TEST,"prueba del aviso de parada",0x12345678u);
#endif
#ifdef BC_ALIGN_TEST                                /* solo de prueba: un acceso de 32 bits y otro de 16 donde no se puede */
    if(n==(u32)(BC_ALIGN_TEST)){
        uintptr_t at=(uintptr_t)bc_fault_regs;__asm__("":"+r"(at));       /* si sabe adónde va, el compilador lo parte en trozos */
        (void)*(volatile u32 *)(at+2u);*(volatile u16 *)(at+5u)=0;
    }
#endif
#ifdef BC_MENU
    bcs_front(&SCREEN,front.grid_on?front.cell:0,front.cover,front.dim);
    if(front.cover!=BCF_SEEN){                      /* ni se mira qué escena tiene el juego (runtime/bc_scene.h) */
        video_covered();
#ifdef BC_SOUND
        bsn_quiet(&SOUND,front.quiet);bsn_frame(&SOUND);sound_cd_tick();
#endif
        return;
    }
    if(part!=PACE_OBJECTS)front.redraw=0;
    if(menu_blank0){bc_diag[D_MENU_BLANKS]=bc_diag[D_BLANKS]-menu_blank0;menu_blank0=0;}
#endif
    key=bc_scene(&scene_rule,bc_scene_key(&scene_rule,RAMB));
#ifndef BC_NO_SLAVE
    slave_wait();                                   /* la lista de objetos anterior está acabada (casi siempre, hace rato) */
#endif
    /* La segunda de dos en un barrido no hace fondos: los de la primera esperan al borrado. La última del guion se hace
     * entera, que es la que se compara con el PC, y la que cambia de escena también. */
    if(bc_need(&packs_have,key,bc_who(RAMB,key),packs_split,&slot)!=BC_NOTHING||n+1u>=m_stop)part=PACE_WHOLE;
    /* No ha habido borrado entre dos imágenes. Los fondos de la anterior pueden esperar: si el borrado llega antes de que esté esta,
     * entra la anterior, entera; si no, la salta. */
    if(part!=PACE_OBJECTS&&video_ready)bc_diag[D_FLUSH_LATE]++;
    /* La lista de objetos anterior aún espera a VDP1: ya no se manda. La de esta imagen va en su sitio. */
    if(part!=PACE_GROUNDS&&objects_claim()){objects_again=1;bc_diag[D_LINKS_SKIPPED]++;}
#ifdef BC_MENU
    if(PACKS_WANTED!=packs_set&&packs_open(PACKS_WANTED))boot_fail_as(STOP_READ,"no se puede leer el otro archivo de paquetes",packs_set);
#endif
    bc_diag[D_SCENE]=key;
    packs_load(key,bc_who(RAMB,key));
#ifdef BC_TEST_READ
#ifndef BC_TEST_READ2
#define BC_TEST_READ2 0xffffffffu
#endif
    /* Solo de prueba: en esas interrupciones, una lectura larga del disco, como la de una carga, que no cambia nada.
     * Sirve para ver que la música sigue después donde iba (tools/sound_listen.py). */
    if(n==(u32)(BC_TEST_READ)||n==(u32)(BC_TEST_READ2)){
        cd_read_run(file_packs[0].lba,BOUNCE,180u,BOUNCE_SECTORS,test_take,0);
        pace_forget();
    }
#endif
#ifdef BC_SOUND
#ifdef BC_MENU
    sound_scene(bcf_sound_key(&front,key));         /* o los de la zona de SOUND SET, con el menú abierto */
#else
    sound_scene(key);
#endif
#ifdef BC_MENU
    bsn_quiet(&SOUND,front.quiet);
#endif
    if(!PAUSE_ON){bsn_frame(&SOUND);sound_cd_tick();}        /* en pausa el sonido no corre: lo pedido espera, y la música del disco está parada */
    {unsigned i;for(i=0;i<BSN_STATS;i++)bc_diag[D_SND_ORDERS+i]=SOUND.stat[i];}
#endif
    load_close();
    if(part!=PACE_OBJECTS){
        bcs_frame(&SCREEN,IO,pri_latched,0,&f,&r);
        if(scene_rule.waiting){                     /* un cambio de nivel a medias: esta imagen no se enseña */
            unsigned i;
            r.on[0]=r.on[1]=r.on[2]=0;for(i=0;i<8;i++)r.sprite[i]=0;
            bc_diag[D_SCENE_WAITS]++;
        }
        video_regs(&r);
        bc_diag[D_VIDEO]++;bc_diag[D_MISS_BG]=SCREEN.miss_bg;
        bc_diag[D_NAMES]=SCREEN.names_written;bc_diag[D_PAL_COPIES]=SCREEN.palette_copies;
        bc_diag[D_COLOURS]=SCREEN.colours_changed;bc_diag[D_QUEUE_FULL]=SCREEN.queue_full;
    }
    if(part==PACE_GROUNDS)return;
    /* El borrado vertical de la placa: la lista de objetos del banco que se ve y el registro de prioridades. */
    bcs_objects_take(&OBJECTS,m_board.obj[m_board.bank?1:0],OBJOUT);OBJECTS.again=objects_again;objects_again=0;
    pri_latched=BCV_WORD(OBJOUT+4);
    {const BcsSprites *w=SPRITES_DIRECT;            /* las cuentas de la lista anterior */
     bc_diag[D_MISS_SPR]=w->miss_spr;bc_diag[D_CUT]=w->cut_tiles;bc_diag[D_LISTED]=w->sprites_listed;
     bc_diag[D_UPLOADS]=w->uploaded;bc_diag[D_CACHE_FULL]=w->cache_full;}
    objects_start();
}
/* Los registros de VDP2 de la última imagen entera, a su sitio. libyaul también los pasa cuando se le pide (vdp2_sync), pero
 * después de llamar a video_blank_in: con muchas casillas de objeto que subir ya ha acabado el borrado, y la imagen saldría
 * partida, con las primeras líneas donde estaban los fondos en la anterior. */
static void regs_put(void)
{
    volatile bcv_u32 *to=(volatile bcv_u32 *)0x25f80000u;unsigned i;
    for(i=0;i<sizeof regs_ready/4u;i++)to[i]=regs_ready[i];
}
/* En el borrado vertical, por este orden: los grupos de 16 colores que han cambiado, a la memoria de color; los registros
 * de VDP2; los nombres de patrón y la tabla de líneas apuntados, y los objetos. Los colores van los primeros: escritos
 * mientras se pinta, cada uno sale como un punto en una consola. */
static void video_blank_in(void)
{
    unsigned i,any=0;
    for(i=0;i<4;i++){
        u32 bits=SCREEN_HOT.cram_dirty[i],group;
        if(!bits)continue;
        SCREEN_HOT.cram_dirty[i]=0;any=1;
        for(group=i*32u;bits;group++,bits>>=1)if(bits&1u){
            const bcv_u32 *from=(const bcv_u32 *)(const void *)(SCREEN_HOT.cram+group*16u);
            volatile bcv_u32 *to=(volatile bcv_u32 *)(void *)(CRAM2+group*16u);unsigned k;
            for(k=0;k<8;k++)to[k]=from[k];              /* de dos en dos colores: al bus le cuesta lo mismo */
        }
    }
    if(any&&!IN_BLANK())bc_diag[D_CRAM_LATE]++;
    if(video_ready){
        regs_put();bcs_flush(&SCREEN);video_ready=0;
        if(!IN_BLANK())bc_diag[D_REGS_LATE]++;
    }
    /* La lista de objetos la mandan los avisos (objects_send); esta ya ha esperado un borrado. */
    if(objects_pending&&!SLAVE_BUSY&&bc_diag[D_BLANKS]!=objects_since){
        if(V1_DONE()||objects_press){objects_pending=0;objects_apply(1);bc_diag[D_OBJECTS_LATE]++;}
        else objects_press=1;
    }
}
static SELDOM_CART int video_init(void)
{
    static const vdp2_scrn_t screens[3]={VDP2_SCRN_NBG0,VDP2_SCRN_NBG1,VDP2_SCRN_NBG2};
    static const u32 names[3]={BCS_NAMES2,BCS_NAMES3,BCS_NAMES1};
    const vdp2_vram_ctl_t control={.coeff_table=VDP2_VRAM_CTL_COEFF_TABLE_VRAM,.vram_mode=VDP2_VRAM_CTL_MODE_PART_BANK_BOTH};
    vdp1_env_t env;vdp2_vram_cycp_t cycles;vdp2_ioregs_t *regs=vdp2_regs_get();u32 i,j;
    if(!file_packs[0].lba)return 0x42;
    if(packs_open(PACKS_WANTED))return 0x41;
    vdp2_tvmd_display_clear();
    vdp1_env_default_init(&env);
    env.erase_color=RGB1555(0,0,0,0);env.color_mode=VDP1_ENV_COLOR_MODE_PALETTE;env.sprite_type=1;
    vdp1_env_set(&env);
    regs->scrctl=0;regs->sfprmd=0;regs->sfccmd=0;regs->ccctl=0;regs->mzctl=0;
    regs->wctla=regs->wctlb=regs->wctlc=regs->wctld=0;regs->lnclen=0;regs->clofen=0;regs->sdctl=0;regs->craofa=0;regs->craofb=0;
    vdp2_vram_control_set(&control);vdp2_cram_mode_set(1);
    for(i=0;i<4;i++){
        cycles.pt[i].t0=bcs_cycles[i][0];cycles.pt[i].t1=bcs_cycles[i][1];cycles.pt[i].t2=bcs_cycles[i][2];cycles.pt[i].t3=bcs_cycles[i][3];
        cycles.pt[i].t4=bcs_cycles[i][4];cycles.pt[i].t5=bcs_cycles[i][5];cycles.pt[i].t6=bcs_cycles[i][6];cycles.pt[i].t7=bcs_cycles[i][7];
    }
    vdp2_vram_cycp_set(&cycles);
    for(i=0;i<3;i++){
        const vdp2_scrn_cell_format_t format={.scroll_screen=screens[i],.ccc=VDP2_SCRN_CCC_PALETTE_16,
            .char_size=i<2u?VDP2_SCRN_CHAR_SIZE_2X2:VDP2_SCRN_CHAR_SIZE_1X1,.pnd_size=2,.aux_mode=VDP2_SCRN_AUX_MODE_0,
            .plane_size=i<2u?VDP2_SCRN_PLANE_SIZE_2X2:VDP2_SCRN_PLANE_SIZE_1X1,.cpd_base=0,.palette_base=0};
        vdp2_scrn_normal_map_t map;
        for(j=0;j<4;j++)map.base_addr[j]=VDP2_VRAM_ADDR(0,names[i]);
        vdp2_scrn_cell_format_set(&format,&map);
        vdp2_scrn_scroll_x_set(screens[i],0);vdp2_scrn_scroll_y_set(screens[i],0);
        if(i<2u){vdp2_scrn_reduction_x_set(screens[i],(fix16_t)0x10000);vdp2_scrn_reduction_y_set(screens[i],(fix16_t)0x10000);}
    }
    vdp2_scrn_display_set(VDP2_SCRN_DISP_NONE);
    for(i=0;i<8;i++)vdp2_sprite_priority_set(i,0);
    regs->spctl=0x0001;
    vdp2_sync();vdp2_sync_wait();
    /* La memoria de color tiene sus 2.048 colores cuando el modo 1 ya está en el registro. */
    for(i=0;i<2048;i++)CRAM2[i]=0;
    /* Los dos bancos de la página 900000 que el juego no usa, para lo que hay escrito en los planos. */
    bcs_init(&SCREEN,&SCREEN_HOT,(u32 *)(void *)GFX_HIGH,(u32 *)(void *)(GFX_HIGH+0x8000),GFX_HIGH,&SPRITES,VRAM2,VRAM1);
    /* Los tramos del almacén: primero la RAM baja, que es la rápida. */
    STORE.origin=0;
    STORE.at[0]=((u32)(uintptr_t)__low_end+31u)&~31u;STORE.room[0]=LOW_END-STORE.at[0];
    STORE.at[1]=CART+cart_free;STORE.room[1]=CART_BYTES-cart_free;
    HELD.full[0]=STORE.room[0];HELD.full[1]=STORE.room[1];
    bc_diag[D_STORE_ROOM]=STORE.room[0]+STORE.room[1];
#ifndef BC_NO_SLAVE
    SLAVE_BUSY=0;
    cpu_dual_comm_mode_set(CPU_DUAL_ENTRY_POLLING); /* arranca el segundo SH-2, que se queda esperando avisos */
    cpu_dual_slave_set(slave_objects);
    cpu_frt_interrupt_priority_set(1);cpu_dual_master_set(objects_notice);          /* el aviso del segundo SH-2 */
#endif
    v1_lines=vdp2_tvmd_tv_standard_get()==VDP2_TVMD_TV_STANDARD_PAL?313u:263u;
    scu_ic_ihr_set(SCU_IC_INTERRUPT_SPRITE_END,objects_ended);                      /* y el de VDP1 */
    scu_ic_mask_chg(~SCU_IC_MASK_SPRITE_END,SCU_IC_MASK_NONE);
    VDP1_REG[1]=0;                                  /* FBCR: borrar y cambiar de memoria de imagen en cada barrido */
    VDP1_REG[2]=2;                                  /* PTMR: dibujar al empezar cada imagen */
    vdp_sync_vblank_in_set(BC_INTERRUPT(video_blank_in));
    vdp2_tvmd_display_set();
    vdp2_sync();vdp2_sync_wait();
    return 0;
}
#endif
static void count_blank(void)
{
    bc_diag[D_BLANKS]++;
#ifdef BC_VIDEO
    objects_timely();
#endif
#ifdef BC_PACED
    pace_blank();
#endif
#ifdef BC_PADS
    pads_ask();
#endif
}
void user_init(void)
{
    vdp2_tvmd_display_res_set(VDP2_TVMD_INTERLACE_NONE,VDP2_TVMD_HORZ_NORMAL_B,VDP2_TVMD_VERT_224);
#ifdef BC_VIDEO
    vdp2_scrn_back_color_set(VDP2_VRAM_ADDR(3,0x01fffe),RGB1555(1,0,0,0));
#else
    vdp2_scrn_back_color_set(VDP2_VRAM_ADDR(3,0x01fffe),RGB1555(1,0,0,16));
#endif
    vdp2_tvmd_display_set();
    cpu_frt_init(CPU_FRT_CLOCK_DIV_128);
#ifdef BC_PACED
    pace_fifty=vdp2_tvmd_tv_standard_get()==VDP2_TVMD_TV_STANDARD_PAL;
#endif
    vdp_sync_vblank_out_set(BC_INTERRUPT(count_blank));
    cpu_intc_ihr_set(CPU_INTC_INTERRUPT_CPU_ADDRESS_ERROR,bc_fault_9);
    cpu_intc_ihr_set(CPU_INTC_INTERRUPT_ILLEGAL_INSTRUCTION,bc_fault_4);
    cpu_intc_ihr_set(CPU_INTC_INTERRUPT_ILLEGAL_SLOT,bc_fault_6);
    cpu_intc_ihr_set(CPU_INTC_INTERRUPT_SLAVE_BASE+CPU_INTC_INTERRUPT_CPU_ADDRESS_ERROR,bc_fault_19);
    cpu_intc_ihr_set(CPU_INTC_INTERRUPT_SLAVE_BASE+CPU_INTC_INTERRUPT_ILLEGAL_INSTRUCTION,bc_fault_14);
    cpu_intc_ihr_set(CPU_INTC_INTERRUPT_SLAVE_BASE+CPU_INTC_INTERRUPT_ILLEGAL_SLOT,bc_fault_16);
#ifndef BC_NO_DMA
    scu_ic_mask_chg(SCU_IC_MASK_ALL,SCU_IC_MASK_LEVEL_0_DMA_END);   /* el final de cada transferencia lo mira vdp1_put */
#endif
}
#ifdef BC_REPORT
#include "bc_report.h"
#endif
/* La máquina, lista para arrancar desde su reset. */
static SELDOM void machine_set(void)
{
#ifdef BC_MENU
    bcf_eeprom(&front.game,(const u8 *)(uintptr_t)(CART+image_at+0x10000u),eeprom);
#endif
    m_init((u8 *)(uintptr_t)(CART+image_at),image_bytes,page_place,two_page,two_data,twos,has_eeprom?eeprom:0);
#ifdef BC_MENU
    m_language=1u+bcf_language(&front.game);
    m_region(file_regions.lba?REGIONS:0,front.game.region);m_rom_put(M_VOICES_AT,front.game.voices?0u:4u);m_signs(front.arcade_run);
    cpu_cache_purge();
#endif
}
#ifdef BC_MENU
/* ---- la memoria de la consola ----
 * Un archivo de BCF_FILE bytes en la memoria interna, con la BIOS (libyaul, bup.h). Contesta lo que dice la nota del menú: 1
 * bien, 2 no hay nada guardado, 3 no cabe, 4 ha fallado, 5 no hay memoria. La biblioteca manda órdenes al SMPC, que
 * tiene que haber acabado con los mandos. */
#ifdef BC_REPORT                        /* el disco del informe no la toca: como si no hubiera nada guardado y se guardara bien */
static unsigned memory_file(int load,u8 *file){(void)file;return load?2u:1u;}
#else
static SELDOM_CART unsigned memory_file(int load,u8 *file)
{
    /* El nombre, de once letras como mucho (BATTLECIRCUIT no cabe), y el comentario, SETTINGS como en The Punisher: los dos, los
     * que ha pedido el usuario. Hasta la v0.4.3 el archivo se llamaba BATTLE_CIRC: si no está el nuevo se lee ese, que es igual por
     * dentro, y no se borra; al guardar se escribe ya con el nombre nuevo. */
    static const char name[12]="BATTCIRCUIT",before[12]="BATTLE_CIRC",comment[11]="SETTINGS";
    static bup_devices_t devices;
    const u8 on=pads_on;const u32 since=bc_diag[D_BLANKS];
    bup_directory_t dir;bup_date_t date;bup_status_t st;unsigned note;
    pads_on=0;while(bc_diag[D_BLANKS]-since<2u){}
    bup_init(&WORK.bup,&devices);                   /* lo que diga de los aparatos no se usa: cada llamada contesta si no hay */
    if(load){st=bup_read(BUP_DEVICE_INTERNAL,name,file);if(st==BUP_NOT_FOUND)st=bup_read(BUP_DEVICE_INTERNAL,before,file);}
    else{
        memset(&dir,0,sizeof dir);memset(&date,0,sizeof date);
        memcpy(dir.filename,name,sizeof name);memcpy(dir.comment,comment,sizeof comment);dir.language=BUP_LANG_ENGLISH;
        date.year=46;date.month=12;date.day=24;dir.date=bup_date_set(&date);dir.data_size=BCF_FILE;
        st=bup_write(BUP_DEVICE_INTERNAL,&dir,file,BUP_WRITE_MODE_OVERWRITE);
        if(st==BUP_OK)st=bup_verify(BUP_DEVICE_INTERNAL,name,file);
    }
    pads_on=on;pace_forget();
    note=st==BUP_OK?1u:st==BUP_NOT_FOUND?2u:st==BUP_NOT_ENOUGH_MEMORY?3u:st==BUP_NON?5u:4u;
    bc_diag[D_MENU_MEMORY]=((u32)st<<8)|note;
    return note;
}
#endif
static u8 memory_data[BCF_FILE] LOW,memory_scores[BCF_SCORES] LOW;
static SELDOM_CART void menu_memory(void)
{
    BcfMenu *m=&front.menu;
    if(m->memory_load){
        m->memory_note=(u8)memory_file(1,memory_data);
        if(m->memory_note==1u){
            if(bcf_unpack(memory_data,&m->settings,memory_scores,m))m_scores_now(memory_scores);
            else m->memory_note=4;
        }
    }else{
        if(bcf_running(&front)){m_scores_keep();cpu_cache_purge();}
        m_scores_get(memory_scores);
        bcf_pack(memory_data,&m->settings,memory_scores);
        m->memory_note=(u8)memory_file(0,memory_data);
    }
    cpu_cache_purge();
    bcf_redraw(&front);
}
/* Al encender: lo que ofrece el disco y los ajustes, los guardados o los que le tocan a la consola por su idioma. */
static SELDOM_CART int menu_open_all(void)
{
#ifdef BC_REPORT
    BcfSettings s;u32 i;const u32 language=report_language();
#else
    BcfSettings s;u32 i;const u32 language=pads_console_language();
#endif
    memset(&front,0,sizeof front);                  /* la RAM baja no la borra nadie al arrancar */
    if(file_regions.lba){front.menu.regions=(u8)be32(REGIONS+8);for(i=0;i<front.menu.regions;i++)front.menu.region[i]=REGIONS[12u+i];}
    front.menu.memory=1;
    bcf_console(&s,language,&front.menu);
    i=memory_file(1,memory_data)==1u&&bcf_unpack(memory_data,&s,memory_scores,&front.menu);
    bcf_open(&front,&s);
#ifdef BC_REPORT                                    /* el disco del informe mide una partida que se juega sola: sin pausas */
    front.no_pause=1;
#endif
#ifdef BC_UNLOCK_TEST                               /* solo de prueba: a esa llamada de cada partida, como si se acabara de pasar el juego en regla */
    front.unlock_test=(unsigned short)(BC_UNLOCK_TEST);
#endif
    return (int)i;
}
static u32 main_sp;
static void machine_again(void)
{
    m_clear();machine_set();
    m_run(reset_sp,reset_pc);
}
/* Reinicia la máquina con los ajustes de front.game. Lo que se queda en pantalla (o que no se quede nada) se pone ya: el
 * arranque del juego borra su memoria de vídeo antes de la primera interrupción. */
static void menu_restart(void)
{
    bc_diag[D_MENU_RESTARTS]++;menu_blank0=bc_diag[D_BLANKS]|1u;
    if(front.scores)m_scores_keep();
    bc_scene_again(&scene_rule);
#ifndef BC_NO_SLAVE
    slave_wait();
#endif
    while(video_ready||objects_pending){}
    bcs_front(&SCREEN,front.grid_on?front.cell:0,front.cover,front.dim);
    front.redraw=1;video_covered();
    pri_latched=0;
    bc_co_restart(main_sp,machine_again);
}
/* Si ya se han dado las interrupciones pedidas, contando las de antes de los reinicios. */
static int menu_stopped(void)
{
#if defined BC_VIDEO&&defined BC_SOUND
    bc_diag[D_MENU_SETS]=packs_set|(sound_set<<8);
#endif
    return bc_diag[D_MENU_TOTAL]>=menu_stop;
}
/* La pausa de la portada, en la consola (runtime/bc_front.h). Al entrar se calla lo que suena y la música del disco se para
 * donde va, como antes de una carga (cd_rest): al salir, sound_cd_tick la sigue desde ahí. El rótulo LIMIT TIME, si está, pasa
 * a PAUSE (runtime/bc_pause.h). Mientras dura, la máquina hace en cada barrido la misma imagen (video_frame) y el sonido no
 * corre. */
static SELDOM_CART void pause_set(int on)
{
    pause_on=(u8)on;
    if(on){
#ifdef BC_SOUND
        bsn_all_off(&SOUND);cd_rest();
#endif
        bcp_put(&pause_sign,IO);
        bc_diag[D_PAUSES]++;bc_diag[D_PAUSE_SIGNS]+=pause_sign.on;
    }else bcp_back(&pause_sign);
#ifdef BC_PACED
    pace_forget();
#endif
}
/* FREE PLAY queda abierto: a la memoria ya, sin que nadie pulse SAVE (como en The Punisher). Lo que hubiera guardado se queda
 * como está, con eso puesto; si no hay nada, se guardan los ajustes y la clasificación de ahora. */
static SELDOM_CART void menu_unlock(void)
{
    const int have=memory_file(1,memory_data)==1u;
    if(bcf_running(&front)){m_scores_keep();cpu_cache_purge();}
    m_scores_get(memory_scores);
    bcf_unlock_file(memory_data,have,&front,memory_scores);
    memory_file(0,memory_data);
    cpu_cache_purge();
    bc_diag[D_UNLOCKS]++;
}
static void menu_inputs(u32 *in)
{
    static u16 pad[PADS_PLAYERS] __attribute__((aligned(4)));
    const u32 now=bc_diag[D_MENU_TOTAL];u16 seen[PADS_PLAYERS];u32 i,changed=!now;unsigned out[4],what;
    bc_diag[D_PADS]=pads_read(seen,bcf_playing(&front));
#ifdef BC_REPORT
    report_tick(now);report_pads(now,pad);(void)i;(void)changed;
#else
    for(i=0;i<PADS_PLAYERS;i++)if(seen[i]!=pad[i]){pad[i]=seen[i];changed=1;}
    if(changed){u32 w[4];for(i=0;i<4u;i++)w[i]=pad[i];rec_add(now,w);}
#endif
    bc_diag[D_MENU_TOTAL]=now+1u;
    what=bcf_step(&front,pad,RAMB,out);m_stage=front.force;m_keys_set(front.game.button[BCF_ATTACK],front.game.button[BCF_JUMP]);
    bc_diag[D_MENU_STATE]=front.phase|((u32)front.menu_on<<8)|((u32)front.cover<<16)|((u32)front.paused<<24)|
                          ((u32)(front.game.unlocked&1u)<<25)|((u32)front.notice<<26)|((u32)(front.game.unlocked>>1&1u)<<28)|
                          ((u32)front.menu.arcade<<29);
    if((what==BCF_PAUSE)!=(pause_on!=0))pause_set(what==BCF_PAUSE);
    if(what==BCF_RESTART)menu_restart();
    if(what==BCF_MEMORY)menu_memory();
    if(what==BCF_UNLOCK)menu_unlock();
#ifdef BC_SOUND
    if(what==BCF_SOUND){bsn_quiet(&SOUND,front.quiet);bsn_test(&SOUND,front.menu.play);}     /* si acaba de dejar de estar callado, que ya lo sepa */
    if(what==BCF_QUIET)bsn_tested(&SOUND);
#endif
    for(i=0;i<4u;i++)in[i]=out[i];
}
#endif
#ifdef BC_DIRTY_TEST
/* Solo de prueba: una consola no se enciende con la memoria a cero, y la RAM baja, la de vídeo y la del cartucho no las borra
 * nadie. Aquí se llenan de números cualesquiera antes de empezar: si el programa contaba con encontrar ceros, se ve. */
static void dirty(void)
{
    static const struct{u32 at,words;}room[]={{0x20200000u,0x80000u},{0x25c00000u,0x40000u},{0x25e00000u,0x40000u},{0x25f00000u,0x800u},
                                              {0x25a00000u,0x40000u},{0x20000000u|CART,0x200000u}};
    u32 i,k,x=0x9e3779b9u;
    smpc_smc_sndoff_call();                         /* el 68000 del sonido estaría ejecutando lo que se le escribe */
    dram_cart_init();
    for(k=0;k<sizeof room/sizeof room[0];k++){
        volatile u16 *p=(volatile u16 *)(uintptr_t)room[k].at;
        for(i=0;i<room[k].words;i++){x^=x<<13;x^=x>>17;x^=x<<5;p[i]=(u16)x;}
    }
}
#endif
#ifdef BC_STALE_TEST
/* Solo de prueba: un fallo puesto a propósito, para ver que la prueba de la memoria sin borrar (tools/ram_check.py) lo nota.
 * Se usan dos palabras que nadie ha escrito todavía. La última del cartucho se guarda y no se usa más: la BIOS no toca el
 * cartucho, así que se nota encendiendo con la memoria sin borrar, y solo en la memoria del final. La última de la RAM baja,
 * si no es cero, hace esperar 37 imágenes: la BIOS borra esa RAM al encender, así que solo se nota si lo que arranca el
 * programa no ha pasado por ahí, y entonces cada imagen llega más tarde. */
volatile u16 stale_kept;
static void stale(void)
{
    u32 i;
    dram_cart_init();
    stale_kept=*(volatile u16 *)(uintptr_t)((0x20000000u|CART)+0x3ffffeu);
    if(*(volatile u16 *)(uintptr_t)0x202ffffeu)for(i=0;i<37u;i++){vdp2_sync();vdp2_sync_wait();}
}
#endif
/* No se puede con la carga del principio. error: el código de find_files, load_all, sound_init o video_init, que es el valor
 * que sale en el aviso. */
static void load_fail(int error) __attribute__((noreturn));
static SELDOM void load_fail(int error)
{
    const char *text="los archivos del disco no valen";
    stop_kind=STOP_FILES;
    switch(error){
    case 0x13:case 0x14:case 0x42:case 0x51:text="al disco le faltan archivos";break;
    case 0x26:case 0x28:case 0x2a:case 0x2c:text="lo cargado no suma lo que tiene que sumar";stop_kind=STOP_DATA;break;
    case 0x11:case 0x12:case 0x22:case 0x25:case 0x27:case 0x29:case 0x2b:case 0x2e:case 0x30:case 0x31:case 0x41:case 0x52:case 0x53:
        text="no se puede leer el disco";stop_kind=STOP_READ;break;
    default:break;
    }
    bc_diag[D_ERROR]=(u32)error;
    boot_fail(text,(u32)error);
}
int main(void)
{
    int error;
    /* Entre el final de lo enlazado y la pila principal: una marca, para que tools/saturn_run.py vea hasta dónde
     * baja la pila (los primeros bytes son de la reserva de memoria de libyaul, que aquí no se usa). */
    {extern u8 __end[];register u32 sp_ __asm__("r15");u8 *p=__end+64,*q=(u8 *)(uintptr_t)(sp_-512u);while(p<q)*p++=0xa5u;}
    R=&cpu;bc_diag[D_STACK_FREE]=TASK_STACK;bc_diag[D_TASK_STACK]=TASK_STACK;bc_diag[D_PHASE]=1;
    vdp2_sync();vdp2_sync_wait();
#ifdef BC_DIRTY_TEST
    dirty();
#endif
#ifdef BC_STALE_TEST
    stale();
#endif
#ifdef BC_VIDEO
    bar_open();
#endif
    cd_open();
    error=find_files();
    if(!error){bc_diag[D_PHASE]=2;error=load_all();}
    if(error)load_fail(error);
#ifdef BC_REPORT
    report_measure();
#endif
    bc_diag[D_PHASE]=3;
#ifdef BC_MENU
    {register u32 sp_ __asm__("r15");main_sp=sp_;}
    error=menu_open_all();
    machine_set();
    if(error){m_scores_put(memory_scores);cpu_cache_purge();}
#else
    machine_set();
#endif
#ifdef BC_VIDEO
#ifdef BC_SOUND
    error=sound_init();                             /* antes que la imagen: mientras lee, sigue la barra de la carga */
    if(error)load_fail(error);
#endif
    bar_total=0;
    colour(0,0,0);
    error=video_init();
    if(error)load_fail(error);
#else
    colour(0,10,0);
#endif
#ifdef BC_PADS
    pads_start();
#endif
    bc_diag[D_BEGAN]=bc_diag[D_BLANKS];bc_diag[D_PHASE]=4;
    m_run(reset_sp,reset_pc);
    return 0;
}
