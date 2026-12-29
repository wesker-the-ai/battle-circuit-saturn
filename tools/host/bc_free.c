/* Ejecución libre del PC (fase 4): el programa traducido corriendo desde el arranque sin grabación de MAME, con
 * las mismas fuentes que llevará Saturn (runtime/bc_machine.h: páginas, modelo de la placa, planificador nativo,
 * cuándo llega la interrupción de vídeo, entradas por guion, sumas de la RAM).
 *
 * Para qué sirve:
 *   - da el registro de sumas con el que se compara la ejecución en Saturn (mismas entradas, mismas sumas);
 *   - vigila lo que en la consola no se vería: accesos a la placa a través de un registro de direcciones que
 *     necesitarían el modelo (en Saturn tocan la memoria sin más), lecturas del ROM por la vista que la imagen
 *     única no lleva, páginas sin nada, y tareas que no ceden nunca.
 *
 * Se enlaza con los mismos trozos compilados que el comprobador contra MAME (tools/build_host.py --free).
 *
 * uso: bc_free --image IMAGEN [--data-view IMAGEN_DE_DATOS --two-view PAGINAS] --vectors PILA:ENTRADA
 *              [--code-fix TRAMOS] [--views DATOS CODIGO] [--script GUION] [--eeprom ARCHIVO] --stop N --out REGISTRO
 *              [--rom-census ARCHIVO] [--trace N] [--watchdog N]
 *   --image    la imagen única (tools/saturn_image.py, opcodes.bin); con --views vigila cada lectura contra las
 *              dos vistas de la placa
 *   --data-view, --two-view   páginas con las dos vistas: de esas páginas (en hex, con comas) los datos se leen
 *              de IMAGEN_DE_DATOS (program.bin de la misma carpeta), como en la consola
 *   --rom-census   por qué vista se ha leído cada byte del ROM (como bc_host --rom-census)
 *   --interp-census   cuántas veces ha pasado cada instrucción por el intérprete (u32 por dirección par, en el
 *              orden de la máquina): para saber qué funciones interpretadas pesan (tools/interp_report.py)
 *   --exec-census ARCHIVO [--exec-min N] [--exec-from N]   cuántas veces se ha ejecutado cada instrucción, traducida o
 *              interpretada (u32 por dirección par, en el orden de la máquina), contando solo las interrupciones con N
 *              instrucciones o más, y desde la que diga --exec-from: en qué código se va el tiempo de las imágenes más
 *              cargadas
 *   --gfx-census ARCHIVO   qué instrucción escribe en cada trozo de 128 bytes de la RAM de vídeo por un registro de
 *              direcciones, y cuántas veces
 *   --cross-census   (construcción con --short) apuntar qué instrucciones llevan un puntero ya resuelto de una página a
 *              otra que en la consola no está detrás (runtime/bc_short.h) y seguir; sin esto, es un fallo
 *   --entry-census ARCHIVO   (construcción con --entry-census) para cada función a la que se entra por el despachador,
 *              cuántas instrucciones se ejecutan desde que se entra hasta que vuelve, por trozos de 16 bytes de programa:
 *              con eso se eligen las entradas del código acortado (tools/lift_opt.py)
 *   --stop N   parar al ir a dar la interrupción número N
 *   --frame-instructions N   solo para estudiar la fidelidad con la recreativa: además de llegar cuando el trabajo
 *              está hecho, la interrupción llega cada N instrucciones del 68000 (una imagen de la placa a 16 MHz
 *              son unas 18.000 en código cargado), como en una máquina con ritmo. Sin esto (0), como en la
 *              consola sin ritmo: solo cuando el trabajo de la imagen está hecho.
 *   --out      registro: cabecera (MHead, big-endian), sumas por interrupción (u32) y ventanas por interrupción (u16)
 *   --replay   archivo de ventanas por interrupción (u16 big-endian) de otra ejecución, por ejemplo de la consola
 *              con ritmo: la interrupción llega en esas mismas ventanas en lugar de seguir la regla
 *   --watch DIRECCIONES ARCHIVO   bytes de la RAM de trabajo (direcciones FFxxxx en hex, con comas) apuntados en
 *              cada interrupción, uno detrás de otro: para saber en qué interrupción cambia el nivel, por ejemplo
 *   --poke N,DIRECCION,VALOR   al llegar la interrupción N, antes de darla, escribe ese byte en la RAM de trabajo (la
 *              dirección FFxxxx y el valor, en hex; se puede repetir, 8 como mucho). Solo para censos: por ejemplo, ver
 *              una escena en otro idioma sin tener que jugar otra partida hasta ella
 *   --ram-out ARCHIVO   los 64 KB de la RAM de trabajo al parar, en el orden de la placa
 *   --fit-check GRAFICOS ARCHIVO   que lo que hace runtime/bc_fit.h con la capa de los textos no estropea ninguno (fit_check) y
 *                      que los nombres de la pantalla de elegir (fit_names) y los textos hechos de objetos (fit_letters) se
 *                      ven enteros; lo usa tools/hud_check.py.
 *                      GRAFICOS: los de la placa
 *   --shots LISTA ARCHIVO   en esas interrupciones (números con comas), lo que da la imagen de la placa: "SHOT", la
 *              interrupción y la escena (u32 del PC), la RAM de vídeo (0x30000), los registros (0x200), la lista de
 *              objetos que se ve (0x2000) y el registro 400000 (16). Para mirar de qué está hecha una pantalla
 *   --vcheck GRAFICOS [--vcheck-every N] [--vcheck-ppm CARPETA] [--vcheck-show LISTA] [--vcheck-tiles ARCHIVO]
 *            [--vcheck-parts] [--vcheck-skip N] [--vcheck-from N] [--vcheck-log ARCHIVO] [--vcheck-packs PACKS.BIN --vcheck-store A,B]
 *            [--vcheck-who]
 *              en cada interrupción reparte el vídeo como lo hará Saturn (runtime/bc_video.h) y, una de cada N,
 *              compara la imagen que saldría con la del modelo de la placa (tools/host/bc_vcheck.c). Con
 *              --vcheck-tiles deja el censo de casillas vistas por escena (con paquetes, las de objeto que faltan; con --vcheck-who y sin
 *              paquetes, por escena y por los personajes que juegan: runtime/bc_scene.h, bc_who); con --vcheck-show, la imagen de Saturn de
 *              esas interrupciones (números con comas) en CARPETA y, con --vcheck-parts, sus fondos, sus objetos y sus
 *              colores por separado, en NNNNNN-partes.bin (parts_out). Con --vcheck-from N no mira nada hasta la
 *              interrupción N: el censo y las cuentas son solo de lo que viene después (para las partidas que se
 *              desvían de una grabación a partir de N: tools/lose_census.py); con paquetes, el de la escena en la
 *              que se está se carga en la interrupción anterior. --vcheck-log (sin paquetes) deja un apunte por
 *              imagen mirada (interrupción, escena y cuántas casillas de objeto y de fondo 1 lleva:
 *              tools/host/bc_vcheck.h), para saber cuándo cambia lo que hay en pantalla. Con --vcheck-packs la
 *              imagen sale de una memoria de VDP1 y VDP2 de mentira escrita con la fuente de la consola
 *              (runtime/bc_screen.h) y los paquetes
 *              de gráficos del disco; --vcheck-store da los bytes de los dos tramos del almacén de casillas de
 *              objeto de la consola que se imita (build.json, "almacen"): se guardan las mismas casillas que
 *              allí. El resumen va a la salida de errores
 *   --load-log ARCHIVO   con --vcheck-packs: una línea por cada carga del disco que en la consola pone un rótulo
 *              (interrupción; "graficos" o "sonido"; la escena; con gráficos, la que había y si lo que se ve no
 *              cambia; y el rótulo, NOW-LOADING o PLEASE-WAIT: runtime/bc_scene.h, bc_sign). Las cuentas van en el
 *              resultado ("letreros")
 *   --saturn-sound SOUND.BIN [--saturn-sound-log ARCHIVO]
 *              pasa las órdenes de sonido por la regla de Saturn (runtime/bc_sound.h) con el archivo del disco, como
 *              la consola, y da sus contadores; con el registro, cada escritura en una voz y cada orden al CD
 *   --menu MANDOS [--regions REGION.BIN] [--menu-out CARPETA]
 *              el juego con la portada de la versión de Saturn (runtime/bc_front.h: Game Start, Options), como en la
 *              consola. MANDOS: registros de 12 bytes big-endian (u32 desde qué interrupción, contadas desde el
 *              principio aunque el juego se reinicie; los cuatro mandos, u16 cada uno, con los bits de bc_front.h),
 *              ordenados y acabados en FFFFFFFF. --stop y --vcheck-show cuentan también así. Como la portada reinicia
 *              el juego cuando cambia un ajuste, el registro es el de la última ejecución; en CARPETA quedan sus
 *              entradas (guion.bin), su EEPROM (eeprom.bin) y sus ajustes (estado.json), con los que se repite sin
 *              portada:
 *   --language N --voices N --region N --signs --scores ARCHIVO
 *              lo que la portada cambia en el programa (runtime/bc_machine.h): el byte de idioma, el de voces, el de
 *              región, los letreros sin moneda y la clasificación con la que arranca (280 bytes; clasificacion.bin en
 *              la CARPETA de --menu-out)
 *   --memory ARCHIVO   con --menu: lo que hay en la memoria de la consola al empezar (304 bytes: bc_front.h,
 *              bcf_pack). Los ajustes se leen al encender, como en la consola. Sin esto está vacía. En la CARPETA de
 *              --menu-out queda como acaba (memoria.bin), si se ha guardado algo
 *   --console-language N   con --menu: el idioma puesto en la consola (0 inglés, 3 español, 5 japonés), que da los
 *              ajustes de fábrica cuando la memoria está vacía
 *   --unlock-test N   con --menu, solo de prueba: a la llamada N de cada partida, como si se acabara de pasar el juego
 *              con todo en regla (runtime/bc_front.h, FREE PLAY escondido); en la consola, --define BC_UNLOCK_TEST=N
 *   --no-pause   con --menu: Start no pausa, como en el disco del informe (BC_REPORT), que mide una partida que se juega sola
 *   --frames   sumas por interrupción de la memoria de vídeo y del paquete de sonido (dos u32 por interrupción),
 *              las mismas que da bc_host --frame-sums sobre una grabación de MAME
 * Salida: una línea JSON con el resumen. Código 0 si termina sin nada que la consola no vería. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned char u8;typedef unsigned short u16;typedef unsigned int u32;
typedef signed char s8;typedef short s16;typedef int s32;
typedef struct{u32 d[8];u32 a[8];u32 ccz,ccn,ccc,ccv,ccx;}Cpu;
static Cpu cpu;Cpu *R=&cpu;
u8 RAMB[0x10000];u8 ROMB[1];
u32 irq_pc;int p_watch=1;
static u8 GFX[0x30000] __attribute__((aligned(4096))),QRAM[0x2000],OBJ[2][0x2000],OBJOUT[16],IO[0x200],XRAM[0x4000];
/* Los bancos de la RAM de vídeo que el juego no usa (runtime/bc_gfxram.h), prohibidos o no. */
static int gfx_guarded;static void gfx_guard(int on);
#define M_GFX_GUARD(on) do{if(gfx_guarded!=(on))gfx_guard(on);}while(0)
static u8 *JUNK,*IMAGE,*DATA_IMAGE;
#define M_GFX_PAGE(i) (GFX+((i)<<16))
#define M_QRAM QRAM
#define M_OBJ0 OBJ[0]
#define M_OBJ1 OBJ[1]
#define M_OBJOUT OBJOUT
#define M_IO IO
#define M_XRAM XRAM
#define M_JUNK JUNK
#define M_LOG 1048576
#define M_LOG_VIDEO
#define M_BE32(p) (((u32)((const u8*)(p))[0]<<24)|((u32)((const u8*)(p))[1]<<16)|((u32)((const u8*)(p))[2]<<8)|((const u8*)(p))[3])

/* ---- diagnóstico ---- */
#define TRACE 65536
static u32 trace[TRACE];static unsigned trace_at,trace_show=48;
static unsigned long long icount,yield_icount,watchdog=200000000ull,longest_run,frame_instr,next_due=~0ull;
#define M_WAIT_FRAME() (next_due=frame_instr?icount+frame_instr:~0ull)
#define M_TIME() ((u32)icount)   /* la "hora" del PC: instrucciones del 68000 ejecutadas (para medir la consola por tramos) */
static const char *out_path,*frames_path;
static u32 watch_at[16];static unsigned watches;static FILE *watch_file;
static struct{u32 irq,at;u8 value;}poke[8];static unsigned pokes;static const char *ram_out_path;
#include "bc_vcheck.h"
static int vcheck_on;static const char *vcheck_gfx,*vcheck_ppm,*vcheck_tiles,*vcheck_show,*vcheck_packs,*vcheck_packs_japan,*vcheck_store;static unsigned vcheck_every=1;
static unsigned vcheck_from;                        /* la primera interrupción que mira --vcheck */
static const char *vcheck_log_path;
static void each_irq(u32 n);
#define M_EACH_IRQ(n) each_irq(n)
extern int gfx_watch;static void gfx_frame(void),gfx_save(void);
/* Censo de sonido: cada paquete que el programa deja al procesador de sonido (618000-61801F), con la interrupción
 * en la que se recoge y la escena. Registros de 40 bytes: u32 interrupción, u32 escena, los 32 bytes del paquete. */
static FILE *sound_file;static u32 sound_irq,sound_scene;
static void sound_packet(const unsigned char *q)
{
    unsigned char b[8];
    if(!sound_file)return;
    b[0]=(unsigned char)(sound_irq>>24);b[1]=(unsigned char)(sound_irq>>16);b[2]=(unsigned char)(sound_irq>>8);b[3]=(unsigned char)sound_irq;
    b[4]=(unsigned char)(sound_scene>>24);b[5]=(unsigned char)(sound_scene>>16);b[6]=(unsigned char)(sound_scene>>8);b[7]=(unsigned char)sound_scene;
    fwrite(b,1,8,sound_file);fwrite(q,1,32,sound_file);
}
/* El sonido de Saturn (runtime/bc_sound.h) sobre una memoria del SCSP de mentira y con el SOUND.BIN de verdad
 * (--saturn-sound): lo mismo que hace la consola y en los mismos momentos, para comparar sus contadores con los de
 * aquí (tools/saturn_run.py). Con --saturn-sound-log, además, cada escritura en una voz y cada orden al CD. Con
 * --saturn-sound-japan, el otro juego de muestras, el de las voces japonesas (saturn/bc_main.c, sound_fixed). */
static u8 *snd_ram,*snd_bin,*snd_file_bin[2];static long snd_bin_bytes,snd_file_bytes[2];static FILE *snd_log;static u32 snd_set;
static u32 snd_cd_plays,snd_cd_pauses,snd_loads,snd_sets,snd_key=0xfffffffeu,snd_first;      /* snd_sets: cambios de juego de voces */
static u32 sound_signs;static FILE *load_log;static const char *load_log_path;    /* PLEASE WAIT por una carga de sonido sola; --load-log */
#define BSN_RAM16(o) ((u32)((snd_ram[(o)]<<8)|snd_ram[(o)+1u]))
#define BSN_SLOT_PUT(n,r,v) ((void)(snd_log&&fprintf(snd_log,"%u %u %02x %04x\n",sound_irq,(unsigned)(n),(unsigned)(r),(unsigned)(v))))
#define BSN_CD_PLAY(t,once) (snd_cd_plays++,(void)(snd_log&&fprintf(snd_log,"%u cd pista %u %s\n",sound_irq,(unsigned)(t),(once)?"una vez":"en bucle")))
#define BSN_CD_PAUSE() (snd_cd_pauses++,(void)(snd_log&&fprintf(snd_log,"%u cd pausa\n",sound_irq)))
#define BSN_CD_LEVEL(l) ((void)(snd_log&&fprintf(snd_log,"%u cd nivel %u\n",sound_irq,(unsigned)(l))))
#include "bc_sound.h"
#include "bc_scene.h"
static BcSound snd;static BsnFile snd_file;
static int snd_read(unsigned set,const char *path)
{
    FILE *f=fopen(path,"rb");u8 *p=0;long n=0;BsnFile h;
    if(f){fseek(f,0,SEEK_END);n=ftell(f);fseek(f,0,SEEK_SET);p=malloc((size_t)n+1);}
    if(!f||!p||fread(p,1,(size_t)n,f)!=(size_t)n||n<2048||bsn_file_head(p,&h)||(long)h.fixed_sector*2048+(long)h.fixed_bytes>n){
        fprintf(stderr,"%s no es un SOUND.BIN\n",path);return 0;
    }
    fclose(f);
    snd_file_bin[set]=p;snd_file_bytes[set]=n;
    return 1;
}
/* Como sound_fixed de saturn/bc_main.c. */
static void snd_fixed(unsigned set)
{
    snd_set=set;snd_bin=snd_file_bin[set];snd_bin_bytes=snd_file_bytes[set];bsn_file_head(snd_bin,&snd_file);
    memcpy(snd_ram+BSN_CLIPS_AT,snd_bin+(size_t)snd_file.fixed_sector*2048u,snd_file.fixed_bytes);
}
#define M_SOUND(q) do{sound_packet(q);if(snd_ram)bsn_order(&snd,q);}while(0)
#define M_PALETTE() do{if(vcheck_on)vcheck_palette(GFX,IO);}while(0)
static void finish(const char *verdict,int code);static void menu_save(void);
static u32 *interp_seen;static const char *interp_census_path;
/* Lo ejecutado en la interrupción en marcha y, si llega al mínimo, apuntado en el censo. */
#ifdef BC_ENTRY_CENSUS
#define ENTRY_CODE 0x100000u
#define ENTRY_MOST 4096u
static const char *entry_census_path;static u32 *entry_seen[ENTRY_MOST];     /* por entrada (0, ninguna) y trozo de 16 bytes */
#endif
static u32 *exec_seen,*exec_now,exec_count,exec_frames;static const char *exec_census_path;static unsigned exec_min,exec_from;
#define EXEC_ROOM (1u<<20)
void bc_interp_step(u32 at){if(interp_seen)interp_seen[(at&0x3fffffu)>>1]++;}
static void fail(const char *text,u32 value);
#define M_FAIL(text,value) fail(text,value)
#define M_TRACE(pc) (trace[trace_at++%TRACE]=(pc),icount++)
#define M_DONE() finish("termina",0)
/* ---- la portada (runtime/bc_front.h), con los mandos de un archivo (--menu) ---- */
#include "bc_front.h"
static u32 title_voices;                            /* siempre 0 desde la v0.4.6: la voz del título ya no se añade */
static BcFront front;static const u8 *menu_pads,*regions_file;static const char *menu_out;
static u32 menu_total,menu_now,menu_stop,menu_restarts;      /* interrupciones desde el principio, con todos los reinicios */
static u8 *menu_rec;static u32 menu_recs,menu_rec_room;      /* las entradas del juego desde el último reinicio */
#define M_STOPPED(n) (menu_pads?menu_total>=menu_stop:(n)>=m_stop)
static void live_inputs(u32 *in);
static void menu_record(u32 irq,const u32 *in)
{
    u8 *w;u32 i;
    if(menu_recs==menu_rec_room){menu_rec_room=menu_rec_room?menu_rec_room*2u:4096u;menu_rec=realloc(menu_rec,(size_t)menu_rec_room*12u);}
    w=menu_rec+(size_t)menu_recs++*12u;
    w[0]=(u8)(irq>>24);w[1]=(u8)(irq>>16);w[2]=(u8)(irq>>8);w[3]=(u8)irq;
    for(i=0;i<4u;i++){w[4u+2u*i]=(u8)(in[i]>>8);w[5u+2u*i]=(u8)in[i];}
}
#define M_LIVE() (menu_pads!=0)
#define M_LIVE_INPUTS(in) live_inputs(in)
#define M_PAUSED() (menu_pads&&bcf_paused(&front))
#define M_RECORD(irq,in) menu_record(irq,in)
/* Los cambios en el programa: la imagen está protegida, y las vistas con las que se vigila tienen que cambiar igual. */
static void rom_put(u8 *p,u32 a,u8 v);
#define M_ROM_PUT(p,a,v) rom_put(p,a,v)
/* ---- pilas nativas de las tareas: fibras ---- */
static void *kernel_fiber,*fiber[16];
static void k_task_main(int slot);
static void CALLBACK task_main(void *p){k_task_main((int)(INT_PTR)p);}
static void co_create(int slot){fiber[slot]=CreateFiberEx(1<<16,8<<20,0,task_main,(void *)(INT_PTR)slot);if(!fiber[slot])fail("CreateFiber",0);}
#define K_CO_CREATE(slot) co_create(slot)
#ifdef BC_ENTRY_CENSUS
extern unsigned bc_entry;extern u32 bc_entry_key(unsigned);          /* la entrada en curso: cada tarea, la suya */
#define FIBER_SWITCH(to) do{unsigned entry_=bc_entry;SwitchToFiber(to);bc_entry=entry_;}while(0)
#else
#define FIBER_SWITCH(to) SwitchToFiber(to)
#endif
#ifdef BC_SHORT                                       /* código traducido acortado: runtime/bc_short.h */
#define CC_NONE 0x5a5au
void opt_fail(const char *text,u32 a,u32 b){char *line=malloc(160);snprintf(line,160,"%s (%x, %x)",text,a,b);fail(line,trace[(trace_at-1u)%TRACE]);}
/* Un puntero que pasa a otra página que en la consola no está detrás (--cross-census: apuntarlo y seguir). */
static struct{u32 pc,from,to,times;}cross[64];static unsigned crosses,cross_census;
void opt_cross(u32 from,u32 to)
{
    const u32 pc=trace[(trace_at-1u)%TRACE];unsigned i;
    if(!cross_census)opt_fail("puntero que cambia de pagina",from,to);
    for(i=0;i<crosses&&!(cross[i].pc==pc&&!((cross[i].from^from)&0xff0000u)&&!((cross[i].to^to)&0xff0000u));i++){}
    if(i==crosses){if(crosses==64u)return;cross[i].pc=pc;cross[i].from=from;cross[i].to=to;crosses++;}
    cross[i].times++;
}
static u32 short_flag(u32 x){if(x==CC_NONE)opt_fail("el nucleo lee una bandera que se dejo sin guardar",0,0);return x!=0;}
#define K_FLAG(x) short_flag(x)
#endif
#define K_CO_ENTER(slot) do{yield_icount=icount;FIBER_SWITCH(fiber[slot]);}while(0)
#define K_CO_LEAVE() FIBER_SWITCH(kernel_fiber)
#define K_CO_DELETE(slot) (DeleteFiber(fiber[slot]),fiber[slot]=0)
#define M_KERNEL_BEGIN() (kernel_fiber=GetCurrentFiber())
#include "bc_machine.h"
/* La pausa de la portada, como en la consola (saturn/bc_main.c, pause_set): el rótulo y el sonido parado. */
#include "bc_pause.h"
static u32 stage_irq,stage_put;         /* la interrupción en la que el menú ha puesto el nivel del STAGE SELECT, y cuál */
static u32 stage_list[8][2];static unsigned stage_count;    /* todas las veces, que puede haber más de una partida */
static BcPause pause_sign;static int pause_on;static u32 menu_pauses,menu_paused,menu_signs,menu_unlocks,unlock_test,no_pause;
static u32 menu_tests,menu_tests_mute;              /* pruebas de sonido pedidas por la portada, y las que no pueden sonar */

/* La escena, como en la consola (runtime/bc_scene.h): la regla sigue el juego desde la primera interrupción, aunque
 * las comprobaciones empiecen más tarde. A los censos y a la comprobación de vídeo se les da la clave que tiene el
 * juego; la escena en vigor, que es la del sonido, espera una interrupción en los cambios de nivel. */
static BcScene scene_rule;
/* Censo por escena (la misma clave con la que la consola cambia de paquete de gráficos): qué bloques de 256 bytes de
 * la imagen del programa se leen mientras dura cada escena. Lo leído entre dos interrupciones va a la escena que había
 * en la primera, que es cuando la consola cambiaría de paquete. */
#define SCENE_BLOCKS 0x4000u
static u8 *scene_now;static const char *scene_census_path;
static struct{u32 key,irqs;u8 *seen;}scene_set[96];static unsigned scene_sets;static u32 scene_key=0xffffffffu,scene_irqs;
static void scene_flush(void)
{
    unsigned i,k;
    if(!scene_now||scene_key==0xffffffffu)return;
    for(k=0;k<scene_sets&&scene_set[k].key!=scene_key;k++);
    if(k==scene_sets){
        if(scene_sets==96)return;
        scene_set[k].key=scene_key;scene_set[k].irqs=0;scene_set[k].seen=calloc(SCENE_BLOCKS,1);scene_sets++;
    }
    for(i=0;i<SCENE_BLOCKS;i++)if(scene_now[i]){scene_set[k].seen[i]=1;scene_now[i]=0;}
    scene_set[k].irqs+=scene_irqs;scene_irqs=0;
}
/* Como menu_sounds de saturn/bc_main.c: lo que ofrece la prueba de sonido del menú. */
static void menu_sounds(void)
{
    static u16 music[BSN_TESTS],sound[BSN_ROWS_MAX];
    BcfMenu *m=&front.menu;
    m->music=music;m->musics=(u16)bsn_list(&snd,0,music,BSN_TESTS);if(m->music_at>=m->musics)m->music_at=0;
    m->sound=sound;m->sounds=(u16)bsn_list(&snd,1,sound,BSN_ROWS_MAX);if(m->sound_at>=m->sounds)m->sound_at=0;
    m->titles[0]=PAGE[BCF_TITLES_EN>>16]+(BCF_TITLES_EN&0xffffu);m->titles[1]=PAGE[BCF_TITLES_ES>>16]+(BCF_TITLES_ES&0xffffu);
    m->titles[2]=PAGE[BCF_TITLES_PT>>16]+(BCF_TITLES_PT&0xffffu);       /* STAGE SELECT: los rótulos de los niveles, del programa */
    if(front.menu_on)bcf_redraw(&front);
}
/* Como sound_scene de saturn/bc_main.c: la tabla y las muestras de la escena, si no son las que hay. */
static void snd_scene(u32 key)
{
    u32 first,table,clips;
    if(key==snd_key)return;
    snd_key=key;
    if(bsn_file_scene(snd_bin,&snd_file,key,&first,&table,&clips)||
       (long)(first+((table+2047u)>>11))*2048+(long)clips>snd_bin_bytes)fail("sonido de Saturn: no esta la escena",key);
    if(first==snd_first)return;
    bsn_hold(&snd);
    memcpy(snd_ram+BSN_TABLE,snd_bin+(size_t)first*2048u,table);
    memcpy(snd_ram+snd_file.scene_at,snd_bin+((size_t)first+((table+2047u)>>11))*2048u,clips);
    if(bsn_table(&snd))fail("sonido de Saturn: tabla mal formada",key);
    if(menu_pads)menu_sounds();
    snd_first=first;
    if(snd_log)fprintf(snd_log,"%u escena %x %u %u %u\n",sound_irq,key,first,table,clips);
    snd_loads++;
}
static int start_voices;                            /* --voices: 0, las japonesas */
/* --fit-check: que lo que hace runtime/bc_fit.h con la capa de los textos no estropea ninguno, en cada pantalla distinta de la
 * partida (tools/hud_check.py). No mira cómo lo hace, sino lo que sale: cada casilla que pinta algo tiene que verse una vez y
 * solo una; las que en la placa van separadas, seguir separadas; y las que pasan de columna par a impar, tener iguales sus dos
 * mitades. Escribe en ARCHIVO una línea por caso distinto: clase, primera interrupción, escena, fila, columna, casilla, veces. */
#include "bc_fit.h"
enum{FIT_LOST,FIT_TWICE,FIT_JOINED,FIT_HALVES,FIT_COLOUR,FIT_NAME,FIT_LETTER,FIT_OVER};
static const char *fit_path;static u8 *fit_gfx;static u32 fit_map[4096],fit_hash,fit_screens,fit_groups,fit_moved,fit_aside;
static struct{u32 kind,irq,key,row,col,code,times;}fit_case[4096];static u32 fit_cases,fit_full;
static void fit_note(u32 kind,u32 irq,u32 key,u32 row,u32 col,u32 code)
{
    u32 i;
    for(i=0;i<fit_cases;i++)if(fit_case[i].kind==kind&&fit_case[i].row==row&&fit_case[i].col==col&&fit_case[i].code==code){fit_case[i].times++;return;}
    if(fit_cases==4096u){fit_full++;return;}
    fit_case[i].kind=kind;fit_case[i].irq=irq;fit_case[i].key=key;fit_case[i].row=row;fit_case[i].col=col;fit_case[i].code=code;fit_case[i].times=1;fit_cases++;
}
static int fit_same_halves(u32 code)
{
    const u8 *p=fit_gfx+0x800000u+code*64u;u32 y;
    for(y=0;y<8u;y++)if(memcmp(p+y*8u,p+y*8u+4u,4))return 0;
    return 1;
}
#define FIT_AT(r,c) fit_map[bce_at((top+(r))&63u,c)]
static void fit_check(u32 n,u32 key)
{
    const u8 *a=IO+0x100;const u32 sx=(u32)a[0xc]<<8|a[0xd],sy=(u32)a[0xe]<<8|a[0xf],base=(((u32)a[2]<<8|a[3])<<8)&0x3c000u,control=(u32)IO[0x166]<<8|IO[0x167];
    const u32 y=(16u+sy)&0x1ffu,top=((y>>3)-BCE_ABOVE)&63u,seen=((y&7u)+223u)/8u+1u,rows=BCE_AROUND;u32 r,c,g,b,hash=top;
    if(!(control&2u)||!BCG_USED(base>>14))return;
    if((sx&0x1ffu)!=0x1c0u){fit_aside++;return;}          /* movida de lado: no se recoloca */
    for(c=0;c<BCE_COLS;c++)for(r=0;r<rows;r++){
        const u32 i=bce_at((top+r)&63u,c);const u8 *p=GFX+base+(i<<2);const u32 v=(u32)p[0]<<24|(u32)p[1]<<16|(u32)p[2]<<8|p[3];
        fit_map[i]=v;hash=(hash^v)*0x01000193u;hash^=hash>>15;
    }
    if(hash==fit_hash)return;
    fit_hash=hash;fit_screens++;
    for(g=0;g<rows;g=b+1u){
        u32 on[2]={0,0},one[2],moved=0;u8 from[BCE_AROUND][BCE_SEEN],used[BCE_AROUND][BCE_COLS];
        for(b=g;b+1u<rows&&bce_linked(fit_map,(top+b)&63u);b++);
        for(r=g;r<=b;r++){bce_mask(fit_map,(top+r)&63u,one);on[0]|=one[0];on[1]|=one[1];}
        memset(used,0,sizeof used);fit_groups++;
        for(r=g;r<=b;r++){
            if(bce_from(fit_map,(top+g)&63u,b-g+1u,r-g,on,from[r]))moved=1;
            else for(c=0;c<BCE_SEEN;c++)from[r][c]=(u8)(c+BCE_FIRST);
        }
        fit_moved+=moved;
        if(!moved&&((!(on[0]&3u)&&!(on[1]&0xc000u))||(on[0]==0xffffffffu&&on[1]==0xffffu)))continue;   /* como en la placa, o un fondo liso */
        for(r=g;r<=b;r++){
            u32 last=~0u;                                   /* la columna de la placa de la casilla de al lado, si pintaba algo */
            for(c=0;c<BCE_SEEN;c++){
                const u32 m=from[r][c],x=c+BCE_FIRST;u32 row=r,col=m,code;
                if(m>=BCE_MADE){                            /* hecha aparte: lleva trozos de su letra y de la de la izquierda */
                    if(x!=BCE_WORD2&&x!=BCE_WORD3)used[r][x-1u]=1;
                    for(col=x-1u;col<=x;col++)
                        if(bce_on(FIT_AT(r,col)>>16)&&(FIT_AT(r,col)^FIT_AT(r,1u))&0xffffu)fit_note(FIT_COLOUR,n,key,r,col,FIT_AT(r,col)>>16);
                    last=~0u;continue;
                }
                if(m>=BCE_UP&&m<BCE_NONE&&r>=2u){row=r-2u;col=m-BCE_UP;}
                if(m==BCE_NONE||!bce_on(FIT_AT(row,col)>>16)){last=~0u;continue;}
                code=FIT_AT(row,col)>>16;
                if(row<g){fit_note(FIT_LOST,n,key,r,col,code);continue;}      /* de otro grupo: no se rehará cuando cambie */
                if(used[row][col]++)fit_note(FIT_TWICE,n,key,r,col,code);
                if((x^col)&1u&&!fit_same_halves(code))fit_note(FIT_HALVES,n,key,r,col,code);
                if(last!=~0u&&row==r&&col!=last+1u)fit_note(FIT_JOINED,n,key,r,col,code);
                last=row==r?col:~0u;
            }
        }
        for(r=g;r<=b;r++)if(r>=BCE_ABOVE&&r<BCE_ABOVE+seen)for(c=0;c<BCE_COLS;c++)
            if(bce_on(FIT_AT(r,c)>>16)&&!used[r][c])fit_note(FIT_LOST,n,key,r,c,FIT_AT(r,c)>>16);
    }
}
/* La pantalla de elegir (la que lleva el letrero SELECT PLAYER): de cada objeto con las paletas de los nombres en los paneles de los
 * lados, los puntos que pinta tienen que caer, ya corrido (bce_name), en las 352 columnas que se ven. Y tiene que haberlo corrido:
 * si no, es que hay un nombre que la regla no conoce. */
static u32 fit_select,fit_named;
static void fit_names(u32 n,u32 key)
{
    static u32 before;
    const u8 *list=m_board.obj[m_board.bank?1:0];const u32 xo=(u32)OBJOUT[8]<<8|OBJOUT[9];u32 i,k,x,y,count,select=0,hash=0;
    for(count=0;count<0x400u;count++){
        const u8 *p=list+8u*count;
        if(p[2]>=0x80u||p[6]==0xffu)break;
        select|=((u32)p[4]<<24|(u32)p[5]<<16|(u32)p[6]<<8|p[7])==BCE_SELECT;
        for(k=0;k<8u;k++)hash=(hash^p[k])*0x01000193u;
    }
    if(!select){before=0;return;}
    if(hash==before)return;
    before=hash;fit_select++;
    for(i=0;i<count;i++){
        const u8 *p=list+8u*i;const u32 entry=(u32)p[4]<<24|(u32)p[5]<<16|(u32)p[6]<<8|p[7],palette=entry&31u;
        const u32 at=(((u32)p[0]<<8|p[1])+64u-xo)&0x3ffu,code=(entry>>16)+(((u32)p[2]&0x60u)<<11),nx=(entry&0xff00u)?((entry>>8)&15u)+1u:1u;
        const int in=bce_name(at,entry);
        if(!in){if((palette==21u||(palette>=25u&&palette<=27u))&&(at<160u||at>=352u))fit_note(FIT_NAME,n,key,p[3],at,code);continue;}
        fit_named++;
        for(k=0;k<nx;k++)for(x=0;x<16u;x++){
            const u8 *t=fit_gfx+(((code&~15u)+((code+k)&15u))&0x1ffffu)*128u+(x>>3)*4u;const int to=(int)(at+16u*k+x)+in-64;u32 ink=0;
            for(y=0;y<16u;y++,t+=8)ink|=~(t[0]&t[1]&t[2]&t[3])&(0x80u>>(x&7u));
            if(ink&&(to<16||to>367))fit_note(FIT_NAME,n,key,p[3],(u32)to,code);
        }
    }
}
/* Los textos hechos de objetos (bce_texts): de cada letra, lo que en la placa cae en sus 384 columnas tiene que caer, ya movida, en
 * las 352 que se ven; y en la tienda, sin pisar lo que hay en el panel de al lado. No cuentan las de la lista de nombres del final
 * (escena 0602), que cruzan la pantalla de lado a lado. */
static u32 fit_letters_seen,fit_shop_texts;
static void fit_letter(u32 n,u32 key,const u32 *was,const u32 *now,u32 xo,u32 yo)
{
    /* la flecha, el dinero, el precio y su rótulo: columnas y filas; los del jugador de la derecha, 176 más allá (96, los otros) */
    static const struct{int x0,x1,y0,y1;}busy[8]={{96,111,96,111},{272,287,96,111},{152,183,48,63},{248,279,48,63},{152,183,80,95},{248,279,80,95},{112,151,72,81},{208,247,72,81}};
    const u32 code=(was[1]>>16)+((was[0]&0x6000u)<<3),shop=(was[1]&31u)==BCE_HELP;const int x0=bce_x(was[0],xo),y0=bce_y(was[0],yo),x1=bce_x(now[0],xo),y1=bce_y(now[0],yo);
    u32 x,y,k;int cut=0,over=0;
    fit_letters_seen++;
    for(y=0;y<16u;y++)for(x=0;x<16u;x++){
        const u32 from=(was[1]&0x20u)?15u-x:x;const u8 *t=fit_gfx+code*128u+((was[1]&0x40u)?15u-y:y)*8u+(from>>3)*4u;
        const int col=x1+(int)x,row=y1+(int)y;
        if(!(~(t[0]&t[1]&t[2]&t[3])&(0x80u>>(from&7u))))continue;       /* transparente */
        if(x0+(int)x<0||x0+(int)x>383||y0+(int)y<0||y0+(int)y>223)continue;     /* en la placa tampoco se ve */
        if(col<16||col>367||row<0||row>223)cut=1;
        if(shop)for(k=0;k<8u;k++)if(col>=busy[k].x0&&col<=busy[k].x1&&(row%112)>=busy[k].y0&&(row%112)<=busy[k].y1)over=1;
    }
    if(cut)fit_note(FIT_LETTER,n,key,(u32)y0+BCE_ABOVE,(u32)x0,code);
    if(over)fit_note(FIT_OVER,n,key,(u32)y0+BCE_ABOVE,(u32)x0,code);
}
static void fit_letters(u32 n,u32 key)
{
    static u32 before,was[0x400][2],now[0x400][2];
    const u8 *list=m_board.obj[m_board.bank?1:0];const u32 xo=(u32)OBJOUT[8]<<8|OBJOUT[9],yo=(u32)OBJOUT[10]<<8|OBJOUT[11];u32 i,k,count,hash=0;
    if(key==0x0602u)return;
    for(count=0;count<0x400u;count++){
        const u8 *p=list+8u*count;
        if(p[2]>=0x80u||p[6]==0xffu)break;
        for(k=0;k<2u;k++)was[count][k]=now[count][k]=(u32)p[4u*k]<<24|(u32)p[4u*k+1u]<<16|(u32)p[4u*k+2u]<<8|p[4u*k+3u];
        hash=((hash^was[count][0])*0x01000193u^was[count][1])*0x01000193u;hash^=hash>>15;
    }
    if(hash==before)return;
    before=hash;
    bce_texts(now,count,xo,yo);
    for(i=0;i<count;i++)if(bce_letter(was[i][0],was[i][1])&&!(was[i][1]&0x80u))fit_letter(n,key,was[i],now[i],xo,yo);
}
/* Todas las explicaciones de la tienda que hay en el ROM, en los cuatro sitios en los que pueden salir, las haya visto o no la
 * partida. Cada una es: columna, fila, cuántas letras, y las letras (0, renglón nuevo; 800, fin). Las japonesas avanzan 16 puntos: se
 * conocen porque llevan una casilla de las de 16 pegada a la siguiente. Devuelve cuántas ha encontrado. */
#define FIT_ROM(at) ((u32)PAGE[(at)>>16][(at)&0xffffu]<<8|PAGE[(at)>>16][((at)&0xffffu)+1u])
#define FIT_IS(code) ((code)-0xaf10u<0xe2u||(code)-0x300u<0x500u)
static void fit_shop(void)
{
    static u32 was[256][2],now[256][2];u32 at,place;
    for(at=0;at+8u<0x200000u;at+=2u){
        const u32 x0=FIT_ROM(at),y0=FIT_ROM(at+2u),many=FIT_ROM(at+4u);u32 n=0,p,step=8u,code;
        if((x0!=0&&x0!=8u&&x0!=16u)||(y0!=48u&&y0!=64u&&y0!=80u&&y0!=96u)||!many||many>64u||!FIT_IS(FIT_ROM(at+6u)))continue;
        for(p=at+6u;(code=FIT_ROM(p))!=0x800u&&n<=many;p+=2u){
            if(code&&!FIT_IS(code))break;
            if(code){const u32 next=FIT_ROM(p+2u);n++;if(code<0x800u&&next&&next!=0x800u&&next!=BCE_SPACE)step=16u;}
        }
        if(code!=0x800u||n!=many)continue;
        for(place=0;place<4u;place++){
            const u32 left=x0+(place&1u?288u:0),top=y0+(place&2u?112u:0);u32 x=left,y=top,i;
            for(n=0,p=at+6u;(code=FIT_ROM(p))!=0x800u;p+=2u){
                if(!code){x=left;y+=16u;continue;}
                was[n][0]=now[n][0]=(x+64u)<<16|0x2000u|(y+16u);was[n][1]=now[n][1]=code<<16|BCE_HELP;n++;x+=step;
            }
            bce_texts(now,n,64u,16u);
            for(i=0;i<n;i++)fit_letter(at,0xffffu,was[i],now[i],64u,16u);
            fit_shop_texts++;
        }
    }
}
static int fit_open(const char *gfx)
{
    FILE *f=fopen(gfx,"rb");
    fit_gfx=malloc(0x1000000);
    if(!f||!fit_gfx||fread(fit_gfx,1,0x1000000,f)!=0x1000000)return 0;
    fclose(f);return 1;
}
static void fit_close(void)
{
    static const char *const name[]={"se_pierde","sale_dos_veces","queda_pegada","mitades_distintas","otro_color","nombre_cortado","letra_cortada","letra_encima"};
    FILE *f=fopen(fit_path,"w");u32 i;
    if(!f)return;
    fit_shop();
    fprintf(f,"{\"pantallas\":%u,\"grupos\":%u,\"grupos_recolocados\":%u,\"imagenes_con_la_capa_movida_de_lado\":%u,\"pantallas_de_elegir\":%u,\"objetos_de_nombres\":%u,\"letras\":%u,\"textos_de_la_tienda\":%u,\"casos_sin_sitio\":%u,\"casos\":[",
            fit_screens,fit_groups,fit_moved,fit_aside,fit_select,fit_named,fit_letters_seen,fit_shop_texts,fit_full);
    for(i=0;i<fit_cases;i++)fprintf(f,"%s\n [\"%s\",%u,\"%04x\",%d,%u,\"%x\",%u]",i?",":"",name[fit_case[i].kind],fit_case[i].irq,fit_case[i].key,(int)fit_case[i].row-(int)BCE_ABOVE,fit_case[i].col,fit_case[i].code,fit_case[i].times);
    fprintf(f,"]}\n");fclose(f);
}
static unsigned shot_at[64],shots;static FILE *shot_file;   /* --shots */
static void shot(u32 n,u32 key)
{
    unsigned i;u32 head[3]={0x544f4853u,n,key};
    for(i=0;i<shots&&shot_at[i]!=n;i++);
    if(i==shots)return;
    fwrite(head,4,3,shot_file);
    for(i=0;i<sizeof GFX;i+=0x4000u){static const u8 none[0x4000];fwrite(BCG_USED(i>>14)?GFX+i:none,1,0x4000,shot_file);}   /* los otros están prohibidos */
    fwrite(IO,1,sizeof IO,shot_file);
    fwrite(m_board.obj[m_board.bank?1:0],1,0x2000,shot_file);fwrite(OBJOUT,1,16,shot_file);
}
static void each_irq(u32 n)
{
    const u32 hidden=menu_pads&&front.cover!=BCF_SEEN;       /* reiniciando detrás del menú: la escena no se mira */
    const u32 key=hidden?scene_rule.now:bc_scene_key(&scene_rule,RAMB),valid=hidden?key:bc_scene(&scene_rule,key);
    const u32 snd_before=snd_loads+snd_sets;
    if(menu_pads){n=menu_now;vcheck_front(front.grid_on?front.cell:0,front.cover,front.dim);}
    vcheck_set(m_language==1u);
    if(snd_ram){                                    /* la escena en vigor, como la consola */
        if(!hidden){
            /* el otro juego de voces, cuando el juego vuelve a oírse (saturn/bc_main.c, sound_scene) */
            const u32 want=(menu_pads?front.game.voices:start_voices==0)&&snd_file_bin[1];
            if(want!=snd_set&&(!menu_pads||!front.quiet)){bsn_hold(&snd);snd_fixed(want);snd_sets++;snd_key=0xfffffffeu;snd_first=0;}
            snd_scene(menu_pads?bcf_sound_key(&front,valid):valid);       /* o los de la zona de SOUND SET, con el menú abierto */
        }
        if(menu_pads)bsn_quiet(&snd,front.quiet);
        if(!pause_on)bsn_frame(&snd);               /* en pausa el sonido no corre */
    }
    sound_irq=n+1u;sound_scene=key;                 /* el paquete se recoge antes de este gancho */
    if(scene_now){
        if(key!=scene_key){scene_flush();scene_key=key;}
        scene_irqs++;
    }
    if(watch_file){unsigned w;for(w=0;w<watches;w++)fputc(RAMB[watch_at[w]&0xffffu],watch_file);}
    if(shot_file)shot(n,key);
    if(fit_path){fit_check(n,key);fit_names(n,key);fit_letters(n,key);}
    if(gfx_watch)gfx_frame();
    if(exec_seen){
        u32 k;
        if(n>=exec_from&&exec_count>=exec_min&&exec_count){for(k=0;k<exec_count&&k<EXEC_ROOM;k++)exec_seen[(exec_now[k]&0x3fffffu)>>1]++;exec_frames++;}
        exec_count=0;
    }
    if(vcheck_on){
        const u32 who=bc_who(RAMB,valid);const unsigned signs=vcheck_signs(0)+vcheck_signs(1);
        if(n>=vcheck_from)vcheck_frame(n,GFX,IO,m_board.obj[m_board.bank?1:0],OBJOUT,key,who);
        else if(n+1==vcheck_from)                   /* la lista (y el paquete) que verá la primera imagen que se mira */
            vcheck_latch(n,GFX,IO,m_board.obj[m_board.bank?1:0],OBJOUT,key,who);
        /* Una carga de sonido sin carga de gráficos: en la consola, PLEASE WAIT (saturn/bc_main.c, SOUND_SIGN). */
        if(vcheck_packs&&snd_loads+snd_sets!=snd_before&&vcheck_signs(0)+vcheck_signs(1)==signs){
            sound_signs++;
            if(load_log)fprintf(load_log,"%u sonido %04x - - PLEASE-WAIT\n",n,key);
        }
    }
    if(pokes){unsigned p;for(p=0;p<pokes;p++)if(poke[p].irq==n)RAMB[poke[p].at&0xffffu]=poke[p].value;}
}
/* ---- lo que en la consola no se vería ---- */
static unsigned long long reg_bad,rom_bad,reg_uses;
static struct{u32 pc,address,kind;}bad_note[24];static unsigned bad_notes;
static void note(u32 address,u32 kind){if(bad_notes<24){bad_note[bad_notes].pc=trace[(trace_at-1)%TRACE];bad_note[bad_notes].address=address;bad_note[bad_notes].kind=kind;bad_notes++;}}
/* Acceso a la placa a través de un registro de direcciones: en Saturn es memoria. Vale si cae en memoria de la
 * placa y no es una dirección de la que el modelo tenga que enterarse (EEPROM, banco de objetos, paleta). */
static int reg_ok(u32 a,u32 bytes,int write)
{
    u32 end=a+bytes;
    if(a>=0x400000u&&end<=0x40000cu)return 1;
    if(a>=0x618000u&&end<=0x61a000u)return 1;
    if(a>=0x660000u&&end<=0x664000u)return 1;
    if(a>=0x708000u&&end<=0x70a000u)return 1;
    if(a>=0x804000u&&end<=0x804200u){
        u32 first=a&0x1feu,last=(end-1)&0x1feu,r;
        for(r=first;r<=last;r+=2){
            if(write&&(r==0x40||r==0xe0||r==0x10a))return 0;
            if(!write&&r==0x20)return 0;
        }
        return 1;
    }
    return 0;
}
static u8 *reg_at(u32 a,u32 bytes,int write)
{
    a&=0xffffffu;reg_uses++;
    if(!reg_ok(a,bytes,write)){reg_bad++;note(a,write?1:0);}
    return PAGE[a>>16]+(a&0xffff);
}
u32 IOR8(u32 a){return *reg_at(a,1,0);}
u32 IOR16(u32 a){u8 *p=reg_at(a,2,0);return ((u32)p[0]<<8)|p[1];}
u32 IOR32(u32 a){u8 *p=reg_at(a,4,0);return ((u32)p[0]<<24)|((u32)p[1]<<16)|((u32)p[2]<<8)|p[3];}
void IOW8(u32 a,u32 v){*reg_at(a,1,1)=(u8)v;}
void IOW16(u32 a,u32 v){u8 *p=reg_at(a,2,1);p[0]=(u8)(v>>8);p[1]=(u8)v;}
void IOW32(u32 a,u32 v){u8 *p=reg_at(a,4,1);p[0]=(u8)(v>>24);p[1]=(u8)(v>>16);p[2]=(u8)(v>>8);p[3]=(u8)v;}
/* Accesos por dirección fija (y los del intérprete): el modelo de la placa, como IOR/IOW en Saturn. */
u32 bc_abs_r8(u32 a){return m_io_r8(a);}
u32 bc_abs_r16(u32 a){return m_io_r16(a);}
u32 bc_abs_r32(u32 a){return m_io_r32(a);}
void bc_abs_w8(u32 a,u32 v){m_io_w8(a,v);}
void bc_abs_w16(u32 a,u32 v){m_io_w16(a,v);}
void bc_abs_w32(u32 a,u32 v){m_io_w32(a,v);}
/* Lecturas del ROM: cada byte tiene que estar en la imagen como en la vista por la que se lee. */
u8 *rom_watch;static u8 *view_data,*view_code,*rom_seen;
static void rom_put(u8 *p,u32 a,u8 v)
{
    DWORD old;
    VirtualProtect(p,1,PAGE_READWRITE,&old);*p=v;VirtualProtect(p,1,old,&old);
    if(view_data)view_data[a]=v;
    if(view_code&&p>=IMAGE&&p<IMAGE+0x400000)view_code[a]=v;     /* una página de una sola vista: también es lo relativo a PC */
}
static unsigned long long rom_reads;static const char *rom_census_path;
void rom_read(u32 a,u32 n,u32 kind)
{
    u32 i;const u8 *view=kind?view_code:view_data;
    rom_reads++;
    if(rom_seen)for(i=0;i<n;i++)rom_seen[(a+i)&0x3fffffu]|=(u8)(1u<<kind);
    if(scene_now){scene_now[(a&0x3fffffu)>>8]=1;scene_now[((a+n-1u)&0x3fffffu)>>8]=1;}
    if(!view)return;
    if(kind==2&&bc_fix_base(a&0x3fffffu))return;                      /* el intérprete la lee de los tramos aparte */
    for(i=0;i<n;i++){
        u32 at=(a+i)&0x3fffffu;
        u8 have=kind?IMAGE[at]:PAGE[at>>16][at&0xffff];
        if(have!=view[at]){rom_bad++;note(at,2+kind);return;}
    }
}
/* Quién escribe en la RAM de vídeo por un registro de direcciones, y cuánto (--gfx-census). Por trozos de 128 bytes. */
int gfx_watch;static const char *gfx_census_path;
static u32 *gfx_by_pc,gfx_bank_frames[16],gfx_frames;static unsigned long long gfx_blocks[16],gfx_writes[16];static u8 gfx_block[2048];
void gfx_written(u32 a,u32 n)
{
    const u32 pc=trace[(trace_at-1)%TRACE]&0x1fffffu,bank=(a>>14)&15u;
    (void)n;
    gfx_by_pc[(pc>>1)*16u+bank]++;gfx_writes[bank]++;gfx_block[(a>>7)&2047u]=1;
}
static void gfx_frame(void)
{
    u32 k,n[16]={0};
    for(k=0;k<2048u;k++)if(gfx_block[k])n[k>>7]++;
    for(k=0;k<16u;k++){gfx_blocks[k]+=n[k];if(n[k])gfx_bank_frames[k]++;}
    memset(gfx_block,0,sizeof gfx_block);gfx_frames++;
}
static void gfx_save(void)
{
    FILE *f=fopen(gfx_census_path,"w");u32 pc,k;
    if(!f)return;
    fprintf(f,"interrupciones %u\n",gfx_frames);
    for(k=0;k<16u;k++)if(gfx_writes[k])fprintf(f,"banco %x escrituras %llu interrupciones %u trozos %llu\n",0x900000u+(k<<14),gfx_writes[k],gfx_bank_frames[k],gfx_blocks[k]);
    for(pc=0;pc<0x100000u;pc++)for(k=0;k<16u;k++)if(gfx_by_pc[pc*16u+k])fprintf(f,"pc %x banco %x veces %u\n",pc*2u,0x900000u+(k<<14),gfx_by_pc[pc*16u+k]);
    fclose(f);
}
void irq_check(u32 a)
{
    trace[trace_at++%TRACE]=a;icount++;
    if(exec_seen){if(exec_count<EXEC_ROOM)exec_now[exec_count]=a;exec_count++;}
#ifdef BC_ENTRY_CENSUS
    if(entry_census_path&&a<ENTRY_CODE){
        if(!entry_seen[bc_entry]){entry_seen[bc_entry]=calloc(ENTRY_CODE>>4,4);if(!entry_seen[bc_entry])fail("sin memoria para el recuento de entradas",0);}
        entry_seen[bc_entry][a>>4]++;
    }
#endif
    if(icount>=next_due){m_pending++;next_due+=frame_instr;}
    if(icount-yield_icount>longest_run)longest_run=icount-yield_icount;
    if(icount-yield_icount>watchdog)fail("una tarea lleva demasiadas instrucciones sin ceder",a);
}

/* ---- final ---- */
static void put32(FILE *f,u32 v){u8 b[4]={(u8)(v>>24),(u8)(v>>16),(u8)(v>>8),(u8)v};fwrite(b,1,4,f);}
static void finish(const char *verdict,int code)
{
    static const char *const what[5]={"lectura de la placa por registro","escritura en la placa por registro","dato leido donde la imagen lleva codigo","lectura relativa a PC donde la imagen lleva dato","instruccion interpretada donde la imagen lleva dato"};
    unsigned i;u32 n=m_head.irqs<M_LOG?m_head.irqs:M_LOG;
    for(i=0;i<bad_notes;i++)fprintf(stderr,"%s: %06x (pc %06x)\n",what[bad_note[i].kind],bad_note[i].address,bad_note[i].pc);
    if(code==2){
        fprintf(stderr,"  interrupciones %u  instrucciones %llu  tarea %d  sr %04x\n  d:",m_head.irqs,icount,cur_slot,SR);
        for(i=0;i<8;i++)fprintf(stderr," %08x",cpu.d[i]);
        fprintf(stderr,"\n  a:");for(i=0;i<8;i++)fprintf(stderr," %08x",cpu.a[i]);
        fprintf(stderr,"\n  ultimas instrucciones (la mas antigua primero):");
        for(i=0;i<trace_show;i++){if(i%12==0)fprintf(stderr,"\n   ");fprintf(stderr," %06x",trace[(trace_at-trace_show+i)%TRACE]);}
        fprintf(stderr,"\n");
    }
    if(out_path){
        FILE *f=fopen(out_path,"wb");
        if(f){
            const u32 *h=(const u32 *)&m_head;
            for(i=0;i<sizeof m_head/4;i++)put32(f,h[i]);
            for(i=0;i<n;i++)put32(f,m_log_hash[i]);
            for(i=0;i<n;i++){u8 b[2]={(u8)(m_log_windows[i]>>8),(u8)m_log_windows[i]};fwrite(b,1,2,f);}
            for(i=0;i<n;i++)put32(f,m_log_time[i]);
            fclose(f);
        }
    }
    if(menu_out&&menu_pads)menu_save();
    if(watch_file)fclose(watch_file);
    if(ram_out_path){FILE *f=fopen(ram_out_path,"wb");if(f){fwrite(RAMB,1,0x10000,f);fclose(f);}}
    if(sound_file)fclose(sound_file);
    if(snd_log)fclose(snd_log);
    if(load_log)fclose(load_log);
    if(vcheck_on)vcheck_close(vcheck_tiles,stderr);
    if(rom_census_path&&rom_seen){FILE *f=fopen(rom_census_path,"wb");if(f){fwrite(rom_seen,1,0x400000,f);fclose(f);}}
    if(fit_path)fit_close();
    if(scene_census_path&&scene_now){               /* "BCSC0001", u32 escenas; por escena: u32 clave, u32 interrupciones, bloques */
        FILE *f;unsigned k;
        scene_flush();
        f=fopen(scene_census_path,"wb");
        if(f){
            fwrite("BCSC0001",1,8,f);put32(f,scene_sets);
            for(k=0;k<scene_sets;k++){put32(f,scene_set[k].key);put32(f,scene_set[k].irqs);fwrite(scene_set[k].seen,1,SCENE_BLOCKS,f);}
            fclose(f);
        }
    }
    if(interp_census_path&&interp_seen){FILE *f=fopen(interp_census_path,"wb");if(f){fwrite(interp_seen,4,0x200000,f);fclose(f);}}
    if(gfx_watch)gfx_save();
#ifdef BC_ENTRY_CENSUS
    if(entry_census_path){
        FILE *f=fopen(entry_census_path,"w");unsigned e,b;
        if(f){
            for(e=1;e<ENTRY_MOST;e++)if(entry_seen[e]){
                fprintf(f,"%x",bc_entry_key(e));
                for(b=0;b<ENTRY_CODE>>4;b++)if(entry_seen[e][b])fprintf(f," %x:%u",b<<4,entry_seen[e][b]);
                fprintf(f,"\n");
            }
            fclose(f);
        }
    }
#endif
#ifdef BC_SHORT
    for(i=0;i<crosses;i++)fprintf(stderr,"puntero que cambia de pagina: %06x de %06x a %06x, %u veces\n",cross[i].pc,cross[i].from,cross[i].to,cross[i].times);
#endif
    if(exec_census_path&&exec_seen){
        FILE *f=fopen(exec_census_path,"wb");
        if(f){fwrite(exec_seen,4,0x200000,f);fclose(f);}
        fprintf(stderr,"interrupciones en el censo de ejecución: %u\n",exec_frames);
    }
    if(frames_path){
        FILE *f=fopen(frames_path,"wb");
        if(f){for(i=0;i<n;i++){put32(f,m_log_video[i]);put32(f,m_log_sound[i]);}fclose(f);}
    }
    if(!code&&(reg_bad||rom_bad||m_head.io_unknown)){verdict="termina, pero con accesos que la consola haria mal";code=1;}
    printf("{\"veredicto\":\"%s\",\"interrupciones\":%u,\"instrucciones\":%llu,\"suma_encadenada\":\"%08x\",\"suma_completa\":\"%08x\","
        "\"ventanas\":%u,\"interrupciones_por_pasadas_con_trabajo\":%u,\"paquetes_de_sonido\":%u,\"suma_del_sonido\":\"%08x\","
        "\"eeprom_escrituras\":%u,\"eeprom_borrados\":%u,\"eeprom_lecturas\":%u,\"entradas_al_planificador\":%u,\"reanudaciones_en_frio\":%u,"
        "\"accesos_por_registro\":%llu,\"accesos_por_registro_que_necesitan_el_modelo\":%llu,\"lecturas_del_rom\":%llu,"
        "\"lecturas_del_rom_por_la_vista_que_no_esta\":%llu,\"accesos_desconocidos_a_la_placa\":%u,\"mas_instrucciones_sin_ceder\":%llu,"
        "\"suma_final\":\"%08x\",\"fallo\":\"%s\",\"valor_del_fallo\":\"%x\"",
        verdict,m_head.irqs,icount,m_head.chain,m_head.full_chain,m_head.windows,m_head.busy_irqs,m_head.sound_packets,m_head.sound_chain,
        m_head.ee_writes,m_head.ee_erases,m_head.ee_reads,m_head.kernel_begins,m_head.cold,reg_uses,reg_bad,rom_reads,rom_bad,m_head.io_unknown,
        longest_run,m_final_sum(),m_fail_text?m_fail_text:"",m_head.fail_value);
    if(snd_ram){
        static const char *names[BSN_STATS]={"ordenes","arrancadas","no_entran","desconocidas","sin_muestra","cortadas","musicas",
            "de_sistema","perdidas","dejadas_para_la_siguiente","no_hacen_nada","suma_de_escrituras"};
        printf(",\"sonido_de_saturn\":{");
        for(i=0;i<BSN_STATS;i++)printf("\"%s\":%u,",names[i],snd.stat[i]);
        printf("\"cargas_de_escena\":%u,\"cd_pistas\":%u,\"cd_pausas\":%u,\"voces_japonesas\":%u}",snd_loads,snd_cd_plays,snd_cd_pauses,snd_set);
    }
    if(vcheck_on&&vcheck_packs)                     /* los rótulos de las cargas, como los cuenta la consola */
        printf(",\"letreros\":{\"now_loading\":%u,\"please_wait\":%u,\"please_wait_por_sonido\":%u}",
               vcheck_signs(0),vcheck_signs(1)+sound_signs,sound_signs);
    if(vcheck_on)printf(",\"letrero_encogido\":{\"imagenes\":%u,\"primera\":%u,\"ultima\":%u}",vcheck_squash(0),vcheck_squash(1),vcheck_squash(2));
    printf("}\n");
    fflush(stdout);
    ExitProcess((UINT)code);
}
static void fail(const char *text,u32 value)
{
    fprintf(stderr,"PARADA: %s %x\n",text,value);
    if(!m_fail_text){m_fail_text=text;m_head.fail_value=value;}
    finish("parada",2);
}
/* ---- arrancar la máquina, y volver a hacerlo desde la portada ---- */
static u32 reset_sp,reset_pc,image_bytes,twos;static u8 start_eeprom[128],two[8];static u8 *two_data[8];
static int have_eeprom,start_language=-1,start_voices=-1,start_region=-1,start_signs;static const u8 *start_scores;
static u8 memory_file[BCF_FILE],run_scores[M_SCORES];static const u8 *first_scores;static int memory_there;   /* la memoria de la consola, de mentira */
static unsigned console_language;
static void machine_start(void)
{
    if(menu_pads)bcf_eeprom(&front.game,IMAGE+0x10000,start_eeprom);
    m_init(IMAGE,image_bytes,0,two,two_data,twos,menu_pads||have_eeprom?start_eeprom:0);
    if(menu_pads){
        m_language=1u+bcf_language(&front.game);
        m_region(regions_file,front.game.region);m_rom_put(M_VOICES_AT,front.game.voices?0u:4u);m_signs(front.arcade_run);
        if(first_scores){m_scores_put(first_scores);first_scores=0;}
        m_scores_get(run_scores);
    }else{
        if(start_language>=0)m_language=1u+(u32)start_language;
        if(start_region>=0)m_region(regions_file,(u32)start_region);
        if(start_voices>=0)m_rom_put(M_VOICES_AT,(u32)start_voices);
        if(start_signs)m_signs(0);
        if(start_scores)m_scores_put(start_scores);
    }
    if(frame_instr)next_due=icount+frame_instr;
    m_run(reset_sp,reset_pc);
}
/* La ejecución anterior se queda debajo en la pila de C: son unos cientos de bytes, y aquí hay sitio de sobra. */
static void menu_restart(void)
{
    menu_restarts++;menu_recs=0;
    if(front.scores)m_scores_keep();
    bc_scene_again(&scene_rule);vcheck_again();
    vcheck_front(front.grid_on?front.cell:0,front.cover,front.dim);     /* ya: el arranque borra la paleta antes de la primera interrupción */
    m_clear();
    machine_start();
}
static void menu_save(void)
{
    char path[600];FILE *f;static const u8 end[12]={255,255,255,255,255,255,255,255,255,255,255,255};
    const BcfSettings *s=&front.game;
    snprintf(path,sizeof path,"%s/guion.bin",menu_out);f=fopen(path,"wb");
    if(f){if(menu_recs)fwrite(menu_rec,12,menu_recs,f);fwrite(end,1,12,f);fclose(f);}
    snprintf(path,sizeof path,"%s/eeprom.bin",menu_out);f=fopen(path,"wb");
    if(f){fwrite(start_eeprom,1,128,f);fclose(f);}
    snprintf(path,sizeof path,"%s/clasificacion.bin",menu_out);f=fopen(path,"wb");
    if(f){fwrite(run_scores,1,sizeof run_scores,f);fclose(f);}
    if(memory_there){
        snprintf(path,sizeof path,"%s/memoria.bin",menu_out);f=fopen(path,"wb");
        if(f){fwrite(memory_file,1,sizeof memory_file,f);fclose(f);}
    }
    snprintf(path,sizeof path,"%s/estado.json",menu_out);f=fopen(path,"w");
    if(f){
        fprintf(f,"{\"idioma\":%u,\"voces\":%u,\"region\":%u,\"interrupciones\":%u,\"interrupciones_en_total\":%u,\"reinicios\":%u,\"entradas\":%u,"
            "\"ajustes\":{\"dificultad\":%u,\"vidas\":%u,\"vida_extra\":%u,\"creditos\":%u,\"jugadores\":%u,\"idioma\":%u,\"voces\":%u,\"region\":%u,"
            "\"botones\":[%u,%u,%u],\"free_play_abierto\":%u,\"stage_select_abierto\":%u},\"fase\":%u,\"menu\":%u,\"se_ve\":%u,\"paquetes_japoneses\":%u,\"voces_japonesas\":%u,"
            "\"pausa\":%u,\"pausas\":%u,\"pasos_en_pausa\":%u,\"pausas_con_rotulo\":%u,\"desbloqueos\":%u,\"aviso\":%u,\"pantalla\":%u,\"fila\":%u,"
            "\"pruebas_de_sonido\":%u,\"pruebas_de_sonido_calladas\":%u,\"voces_del_titulo\":%u,\"creditos_del_menu\":%u,\"arcade\":%u,\"arrancado_con_monedas\":%u,\"pagina_de_niveles\":%u,\"sound_set\":%u,\"sonidos_de\":%u,\"efectos_del_menu\":%u,"
            "\"nivel_elegido\":%u,\"nivel_puesto\":%u,\"nivel_puesto_en\":%u,\"nivel\":%u,\"zona\":%u,\"creditos\":[%u,%u,%u,%u],\"modo\":%u,\"niveles_puestos\":[",
            m_language-1u,s->voices?0u:4u,s->region,m_head.irqs,menu_total,
            menu_restarts,menu_recs,s->difficulty,s->lives,s->extend,s->credits,s->players,s->language,s->voices,s->region,
            s->button[0],s->button[1],s->button[2],s->unlocked&1u,s->unlocked>>1&1u,front.phase,front.menu_on,front.cover,vcheck_set(m_language==1u),snd_set,
            front.paused,menu_pauses,menu_paused,menu_signs,menu_unlocks,front.notice,front.menu.screen,front.menu.row,
            menu_tests,menu_tests_mute,title_voices,front.menu_on?front.menu.settings.credits:s->credits,front.menu.arcade,front.arcade_run,front.menu.stages,front.menu.set,snd_key,front.menu.sounds,
            front.menu.stage,stage_put,stage_irq,RAMB[0x5934],RAMB[0x5d2e],RAMB[0x5863],RAMB[0x5865],RAMB[0x5867],RAMB[0x5869],RAMB[0x581d]);
        {unsigned k;for(k=0;k<stage_count;k++)fprintf(f,"%s[%u,%u]",k?",":"",stage_list[k][0],stage_list[k][1]);}
        fprintf(f,"]}\n");
        fclose(f);
    }
}
static void live_inputs(u32 *in)
{
    static unsigned short pad[4];unsigned out[4],what,i;
    menu_now=menu_total++;
    while(M_BE32(menu_pads)<=menu_now){for(i=0;i<4u;i++)pad[i]=(unsigned short)((menu_pads[4u+2u*i]<<8)|menu_pads[5u+2u*i]);menu_pads+=12;}
    what=bcf_step(&front,pad,RAMB,out);m_stage=front.force;m_keys_set(front.game.button[BCF_ATTACK],front.game.button[BCF_JUMP]);
    if(m_stage){
        stage_irq=m_head.irqs;stage_put=m_stage;
        if(stage_count<8u){stage_list[stage_count][0]=m_head.irqs;stage_list[stage_count++][1]=m_stage;}
    }
    if((what==BCF_PAUSE)!=(pause_on!=0)){
        pause_on=what==BCF_PAUSE;
        if(pause_on){
            if(snd_ram)bsn_all_off(&snd);
            bcp_put(&pause_sign,IO);menu_pauses++;menu_signs+=pause_sign.on;                      /* como la consola: suma la forma del rótulo (1, LIMIT TIME; 3, TIME con la letra grande) */
        }else bcp_back(&pause_sign);
    }
    menu_paused+=(u32)pause_on;
    if(what==BCF_RESTART)menu_restart();
    if(what==BCF_UNLOCK){                           /* FREE PLAY abierto: a la memoria ya, como en la consola (menu_unlock) */
        u8 table[M_SCORES];
        if(bcf_running(&front))m_scores_keep();
        m_scores_get(table);
        bcf_unlock_file(memory_file,memory_there,&front,table);memory_there=1;menu_unlocks++;
    }
    if(what==BCF_MEMORY){                           /* una memoria de mentira, que dura lo que esta ejecución */
        u8 table[M_SCORES];
        if(!front.menu.memory_load){
            if(bcf_running(&front))m_scores_keep();
            m_scores_get(table);
            bcf_pack(memory_file,&front.menu.settings,table);memory_there=1;front.menu.memory_note=1;
        }else if(!memory_there)front.menu.memory_note=2;
        else if(bcf_unpack(memory_file,&front.menu.settings,table,&front.menu)){m_scores_now(table);front.menu.memory_note=1;}
        else front.menu.memory_note=4;
        bcf_redraw(&front);
    }
    if(what==BCF_SOUND&&snd_ram){
        bsn_quiet(&snd,front.quiet);menu_tests++;menu_tests_mute+=(u32)(snd.quiet||!snd.ready);
        bsn_test(&snd,front.menu.play);
        if(load_log)fprintf(load_log,"%u prueba %04x\n",menu_total,front.menu.play);       /* para ver si cae antes o después de una carga */
    }
    if(what==BCF_QUIET&&snd_ram)bsn_tested(&snd);
    for(i=0;i<4u;i++)in[i]=out[i];
}
static void gfx_guard(int on)
{
    u32 b;DWORD old;
    for(b=0;b<BCG_BANK_COUNT;b++)if(!BCG_USED(b))VirtualProtect(GFX+b*BCG_BANK,BCG_BANK,on?PAGE_NOACCESS:PAGE_READWRITE,&old);
    gfx_guarded=on;
}
static LONG CALLBACK on_fault(EXCEPTION_POINTERS *x)
{
    DWORD code=x->ExceptionRecord->ExceptionCode;
    if(code==EXCEPTION_ACCESS_VIOLATION){
        ULONG_PTR at=x->ExceptionRecord->ExceptionInformation[1];int write=x->ExceptionRecord->ExceptionInformation[0]==1;
        if(at>=(ULONG_PTR)JUNK&&at<(ULONG_PTR)JUNK+0x10000)fprintf(stderr,"%s de una pagina sin nada (desplazamiento %04x)\n",write?"escritura":"lectura",(unsigned)(at-(ULONG_PTR)JUNK));
        else if(at>=(ULONG_PTR)IMAGE&&at<(ULONG_PTR)IMAGE+0x400000)fprintf(stderr,"escritura en el ROM, direccion %06x\n",(unsigned)(at-(ULONG_PTR)IMAGE));
        else if(DATA_IMAGE&&at>=(ULONG_PTR)DATA_IMAGE&&at<(ULONG_PTR)DATA_IMAGE+0x400000)fprintf(stderr,"escritura en el ROM, direccion %06x\n",(unsigned)(at-(ULONG_PTR)DATA_IMAGE));
        else if(at>=(ULONG_PTR)GFX&&at<(ULONG_PTR)GFX+sizeof GFX)
            fprintf(stderr,"%s en un banco de video que el juego no usa, direccion %06x\n",write?"escritura":"lectura",(unsigned)(0x900000u+(at-(ULONG_PTR)GFX)));
        else fprintf(stderr,"fallo de memoria fuera de la maquina en %p\n",(void *)at);
        fail("fallo de memoria; ultima instruccion",trace[(trace_at-1)%TRACE]);
    }
    if(code==EXCEPTION_STACK_OVERFLOW){fprintf(stderr,"PARADA: pila nativa agotada; ultima instruccion %06x\n",trace[(trace_at-1)%TRACE]);ExitProcess(2);}
    return EXCEPTION_CONTINUE_SEARCH;
}
static u8 *load(const char *path,size_t room,size_t *got)
{
    FILE *f=fopen(path,"rb");u8 *p=VirtualAlloc(0,room,MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE);size_t n;
    if(!f||!p){fprintf(stderr,"no puedo leer %s\n",path);exit(2);}
    memset(p,0xff,room);n=fread(p,1,room,f);fclose(f);
    if(!n){fprintf(stderr,"%s vacio\n",path);exit(2);}
    if(got)*got=n;
    return p;
}
int main(int argc,char **argv)
{
    int i;const char *image=0,*script=0,*eeprom_path=0,*fix_path=0,*data=0,*code=0,*data_image=0,*two_list=0;int vectors=0;
    size_t bytes=0;DWORD old;
    for(i=1;i<argc;i++){
        if(!strcmp(argv[i],"--image")&&i+1<argc)image=argv[++i];
        else if(!strcmp(argv[i],"--vectors")&&i+1<argc)vectors=sscanf(argv[++i],"%x:%x",&reset_sp,&reset_pc)==2;
        else if(!strcmp(argv[i],"--data-view")&&i+1<argc)data_image=argv[++i];
        else if(!strcmp(argv[i],"--two-view")&&i+1<argc)two_list=argv[++i];
        else if(!strcmp(argv[i],"--rom-census")&&i+1<argc){rom_census_path=argv[++i];rom_seen=calloc(0x400000,1);}
        else if(!strcmp(argv[i],"--interp-census")&&i+1<argc){interp_census_path=argv[++i];interp_seen=calloc(0x200000,4);}
        else if(!strcmp(argv[i],"--exec-census")&&i+1<argc){exec_census_path=argv[++i];exec_seen=calloc(0x200000,4);exec_now=malloc(EXEC_ROOM*4u);}
#ifdef BC_SHORT
        else if(!strcmp(argv[i],"--cross-census"))cross_census=1;
#endif
        else if(!strcmp(argv[i],"--entry-census")&&i+1<argc){
#ifdef BC_ENTRY_CENSUS
            entry_census_path=argv[++i];
#else
            fprintf(stderr,"--entry-census: hace falta una construccion hecha con tools/build_host.py --entry-census\n");return 2;
#endif
        }
        else if(!strcmp(argv[i],"--gfx-census")&&i+1<argc){gfx_census_path=argv[++i];gfx_watch=1;gfx_by_pc=calloc(0x1000000,4);}
        else if(!strcmp(argv[i],"--exec-min")&&i+1<argc)exec_min=(unsigned)strtoul(argv[++i],0,0);
        else if(!strcmp(argv[i],"--exec-from")&&i+1<argc)exec_from=(unsigned)strtoul(argv[++i],0,0);
        else if(!strcmp(argv[i],"--sound-census")&&i+1<argc){
            sound_file=fopen(argv[++i],"wb");
            if(!sound_file){fprintf(stderr,"--sound-census: no se puede escribir %s\n",argv[i]);return 2;}
        }
        else if(!strcmp(argv[i],"--scene-census")&&i+1<argc){scene_census_path=argv[++i];scene_now=calloc(SCENE_BLOCKS,1);}
        else if(!strcmp(argv[i],"--saturn-sound")&&i+1<argc){
            if(!snd_read(0,argv[++i]))return 2;
            snd_ram=calloc(BSN_RAM_BYTES,1);snd_fixed(0);
            bsn_reset(&snd);
        }
        else if(!strcmp(argv[i],"--saturn-sound-japan")&&i+1<argc){if(!snd_read(1,argv[++i]))return 2;}
        else if(!strcmp(argv[i],"--saturn-sound-log")&&i+1<argc){
            snd_log=fopen(argv[++i],"w");
            if(!snd_log){fprintf(stderr,"--saturn-sound-log: no se puede escribir %s\n",argv[i]);return 2;}
        }
        else if(!strcmp(argv[i],"--code-fix")&&i+1<argc)fix_path=argv[++i];
        else if(!strcmp(argv[i],"--views")&&i+2<argc){data=argv[++i];code=argv[++i];}
        else if(!strcmp(argv[i],"--script")&&i+1<argc)script=argv[++i];
        else if(!strcmp(argv[i],"--eeprom")&&i+1<argc)eeprom_path=argv[++i];
        else if(!strcmp(argv[i],"--stop")&&i+1<argc)m_stop=(u32)strtoul(argv[++i],0,0);
        else if(!strcmp(argv[i],"--out")&&i+1<argc)out_path=argv[++i];
        else if(!strcmp(argv[i],"--frames")&&i+1<argc)frames_path=argv[++i];
        else if(!strcmp(argv[i],"--replay")&&i+1<argc)m_replay=load(argv[++i],1<<24,0);
        else if(!strcmp(argv[i],"--watch")&&i+2<argc){
            const char *e=argv[++i];
            while(e&&*e&&watches<16){watch_at[watches++]=(u32)strtoul(e,0,16);e=strchr(e,',');if(e)e++;}
            watch_file=fopen(argv[++i],"wb");
            if(!watch_file){fprintf(stderr,"--watch: no se puede escribir %s\n",argv[i]);return 2;}
        }
        else if(!strcmp(argv[i],"--poke")&&i+1<argc){
            u32 n,at,value;
            if(pokes==8||sscanf(argv[++i],"%u,%x,%x",&n,&at,&value)!=3||at<0xff0000u||at>0xffffffu||value>255u){
                fprintf(stderr,"--poke: INTERRUPCION,FFxxxx,VALOR, y 8 como mucho\n");return 2;
            }
            poke[pokes].irq=n;poke[pokes].at=at;poke[pokes++].value=(u8)value;
        }
        else if(!strcmp(argv[i],"--ram-out")&&i+1<argc)ram_out_path=argv[++i];
        else if(!strcmp(argv[i],"--fit-check")&&i+2<argc){if(!fit_open(argv[++i]))return 2;fit_path=argv[++i];}
        else if(!strcmp(argv[i],"--shots")&&i+2<argc){
            const char *p=argv[++i];
            while(*p&&shots<64){shot_at[shots++]=(unsigned)strtoul(p,0,10);p=strchr(p,',');if(!p)break;p++;}
            shot_file=fopen(argv[++i],"wb");if(!shot_file)return 2;
        }
        else if(!strcmp(argv[i],"--menu")&&i+1<argc)menu_pads=load(argv[++i],1<<24,0);
        else if(!strcmp(argv[i],"--menu-out")&&i+1<argc)menu_out=argv[++i];
        else if(!strcmp(argv[i],"--regions")&&i+1<argc)regions_file=load(argv[++i],1<<16,0);
        else if(!strcmp(argv[i],"--language")&&i+1<argc)start_language=atoi(argv[++i]);
        else if(!strcmp(argv[i],"--voices")&&i+1<argc)start_voices=atoi(argv[++i]);
        else if(!strcmp(argv[i],"--region")&&i+1<argc)start_region=atoi(argv[++i]);
        else if(!strcmp(argv[i],"--signs"))start_signs=1;
        else if(!strcmp(argv[i],"--scores")&&i+1<argc){
            size_t got;start_scores=load(argv[++i],1<<16,&got);
            if(got!=M_SCORES){fprintf(stderr,"--scores: tienen que ser %u bytes\n",M_SCORES);return 2;}
        }
        else if(!strcmp(argv[i],"--memory")&&i+1<argc){
            size_t got;const u8 *b=load(argv[++i],1<<16,&got);
            if(got!=(size_t)BCF_FILE){fprintf(stderr,"--memory: tienen que ser %d bytes\n",(int)BCF_FILE);return 2;}
            memcpy(memory_file,b,BCF_FILE);memory_there=1;
        }
        else if(!strcmp(argv[i],"--console-language")&&i+1<argc)console_language=(unsigned)atoi(argv[++i]);
        else if(!strcmp(argv[i],"--unlock-test")&&i+1<argc)unlock_test=(u32)strtoul(argv[++i],0,0);
        else if(!strcmp(argv[i],"--no-pause"))no_pause=1;
        else if(!strcmp(argv[i],"--vcheck")&&i+1<argc)vcheck_gfx=argv[++i];
        else if(!strcmp(argv[i],"--vcheck-every")&&i+1<argc)vcheck_every=(unsigned)atoi(argv[++i]);
        else if(!strcmp(argv[i],"--vcheck-ppm")&&i+1<argc)vcheck_ppm=argv[++i];
        else if(!strcmp(argv[i],"--vcheck-tiles")&&i+1<argc)vcheck_tiles=argv[++i];
        else if(!strcmp(argv[i],"--vcheck-from")&&i+1<argc)vcheck_from=(unsigned)atoi(argv[++i]);
        else if(!strcmp(argv[i],"--vcheck-log")&&i+1<argc)vcheck_log_path=argv[++i];
        else if(!strcmp(argv[i],"--load-log")&&i+1<argc)load_log_path=argv[++i];
        else if(!strcmp(argv[i],"--vcheck-show")&&i+1<argc)vcheck_show=argv[++i];
        else if(!strcmp(argv[i],"--vcheck-parts"))vcheck_parts();
        else if(!strcmp(argv[i],"--vcheck-who"))vcheck_by_who();
        else if(!strcmp(argv[i],"--vcheck-skip")&&i+1<argc)vcheck_skip((unsigned)strtoul(argv[++i],0,0));
        else if(!strcmp(argv[i],"--vcheck-packs")&&i+1<argc)vcheck_packs=argv[++i];
        else if(!strcmp(argv[i],"--vcheck-packs-japan")&&i+1<argc)vcheck_packs_japan=argv[++i];
        else if(!strcmp(argv[i],"--vcheck-store")&&i+1<argc)vcheck_store=argv[++i];
        else if(!strcmp(argv[i],"--trace")&&i+1<argc)trace_show=(unsigned)atoi(argv[++i]);
        else if(!strcmp(argv[i],"--watchdog")&&i+1<argc)watchdog=strtoull(argv[++i],0,0);
        else if(!strcmp(argv[i],"--frame-instructions")&&i+1<argc)frame_instr=strtoull(argv[++i],0,0);
        else{fprintf(stderr,"uso: bc_free --image IMAGEN --vectors PILA:ENTRADA [--code-fix TRAMOS] [--views DATOS CODIGO] [--script GUION] [--eeprom ARCHIVO] --stop N --out REGISTRO\n");return 2;}
    }
    if(!image||!vectors||m_stop==0xffffffffu){fprintf(stderr,"faltan --image, --vectors o --stop\n");return 2;}
    IMAGE=load(image,0x400000,&bytes);VirtualProtect(IMAGE,0x400000,PAGE_READONLY,&old);
    JUNK=VirtualAlloc(0,0x10000,MEM_RESERVE|MEM_COMMIT,PAGE_NOACCESS);
    if(!JUNK)return 2;
    if(fix_path){u8 *fix=load(fix_path,65536,0);if(bc_fix_load(fix)<0){fprintf(stderr,"--code-fix: tramos mal formados\n");return 2;}}
    if(data){view_data=load(data,0x400000,0);view_code=load(code,0x400000,0);}
    if(data||rom_seen||scene_now)rom_watch=IMAGE;
    if(data_image&&two_list&&*two_list){
        const char *e=two_list;
        DATA_IMAGE=load(data_image,0x400000,0);
        while(e&&*e&&twos<8){two[twos]=(u8)strtoul(e,0,16);two_data[twos]=DATA_IMAGE+((size_t)two[twos]<<16);twos++;e=strchr(e,',');if(e)e++;}
        VirtualProtect(DATA_IMAGE,0x400000,PAGE_READONLY,&old);
    }
    if(script)m_script=load(script,1<<24,0);
    if(eeprom_path&&strcmp(eeprom_path,"-")){FILE *f=fopen(eeprom_path,"rb");if(!f||fread(start_eeprom,1,128,f)!=128){fprintf(stderr,"--eeprom: %s no es una EEPROM de 128 bytes\n",eeprom_path);return 2;}fclose(f);have_eeprom=1;}
    if(menu_pads){
        BcfSettings s;u32 k;
        if(script||have_eeprom){fprintf(stderr,"--menu lleva sus entradas y su EEPROM: no va con --script ni con --eeprom\n");return 2;}
        if(regions_file){front.menu.regions=(u8)M_BE32(regions_file+8);for(k=0;k<front.menu.regions&&k<BCF_REGIONS;k++)front.menu.region[k]=regions_file[12u+k];}
        front.menu.memory=1;menu_stop=m_stop;m_stop=0xffffffffu;
        bcf_console(&s,console_language,&front.menu);
        if(memory_there){static u8 table[M_SCORES];if(bcf_unpack(memory_file,&s,table,&front.menu))first_scores=table;}
        bcf_open(&front,&s);
        front.unlock_test=(unsigned short)unlock_test;front.no_pause=(unsigned char)no_pause;
    }
    if(vcheck_gfx){
        unsigned store0=0,store1=0;int bad;
        if(vcheck_packs&&(!vcheck_store||sscanf(vcheck_store,"%u,%u",&store0,&store1)!=2)){
            fprintf(stderr,"--vcheck-packs pide --vcheck-store A,B: los bytes de los dos tramos del almacén de la consola (build.json)\n");return 2;
        }
        bad=vcheck_open(vcheck_gfx,vcheck_every,vcheck_ppm,vcheck_show,vcheck_packs,vcheck_packs_japan,store0,store1);
        if(bad==-3){fprintf(stderr,"--vcheck-store: el almacén no vale\n");return 2;}
        if(bad==-4){fprintf(stderr,"--vcheck: el hueco de BCE_DRAWN no está libre en %s\n",vcheck_gfx);return 2;}
        if(bad){fprintf(stderr,"--vcheck: no puedo leer %s\n",bad==-2?vcheck_packs:vcheck_gfx);return 2;}
        if(vcheck_log_path&&vcheck_log(vcheck_log_path)){fprintf(stderr,"--vcheck-log: no vale con --vcheck-packs o no puedo escribir %s\n",vcheck_log_path);return 2;}
        vcheck_ram(RAMB);
        if(load_log_path){
            load_log=fopen(load_log_path,"w");
            if(!load_log){fprintf(stderr,"--load-log: no puedo escribir %s\n",load_log_path);return 2;}
            vcheck_load_log(load_log);
        }
        vcheck_on=1;
    }
    AddVectoredExceptionHandler(1,on_fault);
    if(!ConvertThreadToFiber(0))fail("ConvertThreadToFiber",0);
    image_bytes=(u32)bytes;
    machine_start();
    return 2;
}
