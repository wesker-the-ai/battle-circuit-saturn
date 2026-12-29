/* La máquina de Battle Circuit fuera de la recreativa: lo común a Saturn y a la ejecución libre del PC (fase 4).
 *
 * Una sola fuente para los dos: tabla de páginas, modelo de la placa (bc_board.h), planificador nativo
 * (bc_kernel_body.h), cuándo llega la interrupción de vídeo, entradas, paquete de sonido y el registro de sumas
 * con el que se comparan las dos ejecuciones. Lo incluye UN archivo por programa: tools/host/bc_free.c en el PC y
 * saturn/bc_main.c en la consola. Lo que cambia de uno a otro lo define ese archivo antes de incluir este:
 *
 *   u8 u16 u32 s8 s16 s32, Cpu, cpu (el bloque de registros) y R apuntando a él
 *   RAMB                  los 64 KiB de RAM de trabajo (FF0000)
 *   M_GFX_PAGE(i)         u8*: dónde está la página i (0 a 2) de la RAM de vídeo (900000-92FFFF). De ella el juego
 *                         solo usa siete bancos de 16 KiB (runtime/bc_gfxram.h): los otros no hace falta que existan
 *   M_GFX_GUARD(on)       opcional (PC): 1, los bancos que el juego no usa quedan prohibidos; 0, permitidos
 *   M_QRAM  M_OBJ0 M_OBJ1 u8*: 0x2000 bytes cada una (RAM de sonido y los dos bancos de objetos)
 *   M_OBJOUT              u8*: 16 bytes        M_IO   u8*: 0x200 bytes (804000-8041FF)
 *   M_XRAM                u8*: 0x4000 bytes (RAM de ampliación, 660000)
 *   M_JUNK                u8*: adonde van las páginas sin nada (en el PC, memoria protegida)
 *   M_FAIL(texto,valor)   parar; no vuelve
 *   M_BE32(p)             palabra larga big-endian en p, con p múltiplo de 4 (en Saturn, una lectura directa)
 *   K_CO_CREATE K_CO_ENTER K_CO_LEAVE K_CO_DELETE   pilas nativas de las tareas (bc_kernel_body.h)
 *   M_KERNEL_BEGIN()      empieza el planificador (desde aquí se entra y se sale de las tareas)
 *   M_TRACE(pc)           opcional: el planificador nativo va por esa instrucción
 *   M_DONE()              se han dado las interrupciones pedidas; no vuelve
 *   M_STOPPED(n)          opcional: si hay que acabar en vez de dar la interrupción n (por omisión, en la m_stop)
 *   M_LOG                 cuántas interrupciones caben en el registro de sumas
 *   M_WAIT_FRAME()        opcional (consola, con ritmo): esperar al siguiente barrido vertical
 *   M_LOG_VIDEO           opcional (PC): apuntar también, por interrupción, la suma de la memoria de vídeo y de
 *                         los objetos y la del paquete de sonido, para comparar con MAME (tools/free_check.py)
 *   M_LOG_ATTR            opcional: atributo de las tablas del registro (en Saturn, para llevarlas a la RAM baja)
 *   M_HEAD_ATTR           opcional: atributo de la cabecera del registro. En Saturn nadie del programa lee el
 *                         registro (se lee desde fuera), así que los dos llevan "used": si no, el compilador
 *                         quita lo que solo se escribe
 *   M_TIME()              opcional (consola): u32 con la hora; se apunta por interrupción en m_log_time
 *   M_NO_HASH             opcional (consola, para medir velocidad): no sumar la RAM en cada interrupción. Quedan
 *                         las ventanas, el sonido y los contadores, que bastan para saber que la ejecución es la
 *                         misma que otra que sí suma
 *   M_COARSE, M_COARSE_TIME()   opcional (consola): tabla de M_COARSE horas (u32), una cada 256 interrupciones,
 *                         para ejecuciones más largas que el registro de sumas (m_log_coarse)
 *   M_SCRIPT_MORE()       opcional (consola): el guion de entradas llega por tramos. Un registro con FFFFFFFE en
 *                         lugar del número de interrupción dice que el tramo cargado se ha acabado; la macro
 *                         trae el siguiente y devuelve dónde empieza
 *   M_LIVE_INPUTS(in)     opcional (consola, con mandos): deja en u32 in[4] las tres palabras de entrada de la
 *                         placa (804000, 804010, 804020) según están los mandos y la de créditos (m_credits).
 *                         Sustituye al guion. Cada cambio se apunta con M_RECORD(irq,in), que lo guarda en el
 *                         formato del guion: con ese apunte el PC repite la misma partida
 *   M_LIVE()              opcional, con M_LIVE_INPUTS: si es 0, las entradas son las del guion (el PC, sin menú)
 *   M_PAUSED()            opcional, con M_LIVE_INPUTS: después de pedir las entradas, si la partida está en pausa
 *                         (la portada de la versión de Saturn, runtime/bc_front.h). La interrupción no se da todavía:
 *                         se espera un barrido (M_WAIT_FRAME), se vuelven a pedir las entradas y se vuelve a hacer
 *                         lo de cada interrupción (M_EACH_IRQ), hasta que deje de estarlo
 *   M_ROM_PUT(p,a,v)      opcional: escribir en p un byte de la imagen del programa, el de la dirección a
 *   M_EACH_IRQ(n)         opcional: gancho en cada interrupción, con las entradas ya puestas
 *   M_PALETTE()           opcional: el juego acaba de escribir la base de la paleta (CPS-A +0A); la placa copia
 *                         entonces la paleta de la RAM de vídeo a la suya
 * m_final_sum(): suma de toda la memoria del juego tal como está; la ejecución libre del PC y la consola la dan
 * al terminar, para comparar ejecuciones largas aunque no se sume en cada interrupción.
 *
 * CUÁNDO LLEGA LA INTERRUPCIÓN DE VÍDEO. En la recreativa llega cada 16,7 ms, caiga donde caiga. Aquí el código
 * traducido no se puede interrumpir a mitad, así que llega solo en la ventana que el planificador abre entre dos
 * tareas (0x11A2), y llega cuando el trabajo de la imagen está hecho: tras una pasada completa por las 16 tareas
 * en la que ninguna ha hecho nada más que mirar y ceder (K_PASS(0); en la recreativa siempre hay tareas así). Es
 * lo que pasa en la recreativa cuando no va cargada: tras cada interrupción el planificador vuelve a empezar por
 * la tarea 0 (la interrupción pone a 1 el byte -0x32CA(A5)), así que el orden no depende de en qué punto de la
 * espera llegó. Si las tareas encadenan M_BUSY_PASSES pasadas con trabajo, llega igualmente (el tiempo pasa).
 * La regla solo depende del estado del programa: con las mismas entradas, PC y consola hacen lo mismo. Cuando la
 * consola vaya con ritmo y una imagen se alargue, la interrupción llegará en otra ventana (quien lleve el ritmo
 * sube m_pending); para repetirlo en el PC queda apuntado, por interrupción, cuántas ventanas habían pasado
 * (m_log_windows), y con m_replay la ejecución sigue ese apunte en lugar de la regla.
 *
 * LA PLACA. Los accesos por dirección fija del código traducido y todos los del intérprete pasan por m_io_*, que
 * es el modelo validado contra MAME. Los que el código traducido hace a través de un registro de direcciones tocan
 * la memoria de la página: por eso las páginas de la placa apuntan a la misma memoria que usa el modelo. */
#ifndef M_TRACE
#define M_TRACE(pc) ((void)0)
#endif
#ifndef M_BUSY_PASSES
#define M_BUSY_PASSES 64u
#endif
u8 *PAGE[256];u8 *OPB;u32 lift_return_pc;
static u32 SR=0x2700,usp,ssp;static int cur_slot=-1;
extern void f_dispatch(u32);extern void f_dispatch_ret(u32);extern void f_be8(void);

/* ---- registro: lo que se compara entre el PC y la consola ---- */
typedef struct{
    u32 magic;                   /* 'BCM1' */
    u32 irqs;                    /* interrupciones dadas */
    u32 chain;                   /* suma encadenada de todas las sumas de la RAM */
    u32 state;                   /* 0 en marcha, 1 terminado, 2 parado por un fallo */
    u32 fail_value;              /* valor del fallo */
    u32 fail_code;               /* suma del texto del fallo (el texto, en m_fail_text) */
    u32 windows;                 /* ventanas entre tareas, en total */
    u32 busy_irqs;               /* interrupciones dadas por M_BUSY_PASSES */
    u32 sound_packets,sound_chain;
    u32 io_unknown;              /* accesos a direcciones que la placa no tiene */
    u32 ee_writes,ee_erases,ee_reads;
    u32 full_chain;              /* suma encadenada de las sumas completas (vídeo, objetos, sonido, registros) */
    u32 kernel_begins;
    u32 cold;                    /* tareas reanudadas donde su pila nativa no estaba (se rehace la pila) */
}MHead;
#ifndef M_LOG_ATTR
#define M_LOG_ATTR
#endif
#ifndef M_HEAD_ATTR
#define M_HEAD_ATTR
#endif
static MHead m_head M_HEAD_ATTR;
static u32 m_log_hash[M_LOG] M_LOG_ATTR;    /* suma de la RAM de trabajo al llegar cada interrupción */
static u16 m_log_windows[M_LOG] M_LOG_ATTR; /* ventanas entre tareas desde la interrupción anterior, contando la suya */
#ifdef M_TIME
static u32 m_log_time[M_LOG] M_LOG_ATTR;    /* la hora de la consola al llegar cada interrupción */
#endif
#ifdef M_COARSE
static u32 m_log_coarse[M_COARSE] M_LOG_ATTR;   /* la hora al llegar las interrupciones 0, 256, 512... */
#endif
static const u8 *m_replay;       /* si no es 0: u16 big-endian por interrupción, las ventanas de otra ejecución */
#ifdef M_LOG_VIDEO
static u32 m_log_video[M_LOG];   /* suma de la RAM de vídeo y de los dos bancos de objetos al llegar la interrupción */
static u32 m_log_sound[M_LOG];   /* suma del paquete de sonido entregado en esa interrupción (0: ninguno) */
#endif
static const char *m_fail_text;
static u32 m_stop=0xffffffffu;   /* parar al ir a dar la interrupción número m_stop */

/* ---- la placa ---- */
static void m_bank(void);
#define BC_BOARD_BANK(b) m_bank()
#define BC_BOARD_UNKNOWN(b,a,write) (m_head.io_unknown++)
#ifdef M_PALETTE
#define BC_BOARD_PALETTE(b) M_PALETTE()
#endif
#include "bc_board.h"
#include "bc_fix.h"
#include "bc_gfxram.h"
#ifndef M_GFX_GUARD
#define M_GFX_GUARD(on) ((void)0)
#endif
/* El principio de un banco de la RAM de vídeo: por la tabla de páginas, que es como llega a él el juego. */
#define M_GFX_BANK(bank) (PAGE[0x90u+((bank)>>2)]+(((bank)&3u)<<14))
static BcBoard m_board;
/* 708000-709FFF es el banco que no se ve; al cambiar de banco, la página apunta al otro. */
static void m_bank(void){PAGE[0x70]=m_board.obj[m_board.bank?0:1]-0x8000;}
/* rom: la imagen (lo que ve el código). rom_bytes: su tamaño, con las páginas seguidas. place: dónde empieza cada
 * página de 64 KiB dentro de rom, si van empaquetadas (Saturn: tools/saturn_image.py); 0 si van seguidas. Las
 * lecturas de datos van a la misma imagen salvo en las páginas con dos vistas: two[i] es el número de página y
 * two_data[i] su copia de la vista de datos, de 64 KiB. */
static void m_pages(u8 *rom,u32 rom_bytes,const u32 *place,const u8 *two,u8 *const *two_data,u32 twos)
{
    u32 i;
    for(i=0;i<256;i++)PAGE[i]=M_JUNK;
    for(i=0;i<(rom_bytes+0xffffu)>>16;i++)PAGE[i]=rom+(place?place[i]:i<<16);
    for(i=0;i<twos;i++)PAGE[two[i]]=two_data[i];
    PAGE[0xff]=RAMB;
    for(i=0;i<3;i++)PAGE[0x90+i]=M_GFX_PAGE(i);
    PAGE[0x40]=M_OBJOUT;PAGE[0x61]=M_QRAM-0x8000;PAGE[0x66]=M_XRAM;PAGE[0x80]=M_IO-0x4000;
    OPB=rom;
}
static void m_init(u8 *rom,u32 rom_bytes,const u32 *place,const u8 *two,u8 *const *two_data,u32 twos,const u8 *eeprom)
{
    u32 i,b;
    M_GFX_GUARD(0);
    m_pages(rom,rom_bytes,place,two,two_data,twos);
    for(i=0;i<0x10000;i++)RAMB[i]=0;
    for(b=0;b<BCG_BANK_COUNT;b++)if(BCG_USED(b)){u8 *p=M_GFX_BANK(b);for(i=0;i<BCG_BANK;i++)p[i]=0;}
    for(i=0;i<0x4000;i++)M_XRAM[i]=0;
    bc_board_init(&m_board,M_IO,M_QRAM,M_OBJ0,M_OBJ1,M_OBJOUT,eeprom);
    m_bank();
    m_head.magic=0x42434d31u;
}
/* Accesos de modelo: dirección fija en código traducido, o cualquiera desde el intérprete. */
static u32 m_io_r16(u32 a)
{
    a&=0xfffffeu;
    if((a>>16)==0x66){if(a<0x664000u)return ((u32)M_XRAM[a-0x660000u]<<8)|M_XRAM[a-0x660000u+1];m_head.io_unknown++;return 0xffffu;}
    return bc_board_read16(&m_board,a)&0xffffu;
}
static u32 m_io_r8(u32 a){u32 w;a&=0xffffffu;w=m_io_r16(a);return (a&1)?w&0xffu:w>>8;}
static u32 m_io_r32(u32 a){u32 h=m_io_r16(a);return (h<<16)|m_io_r16(a+2);}
static void m_io_w8(u32 a,u32 v)
{
    a&=0xffffffu;
    if((a>>16)==0x66){if(a<0x664000u)M_XRAM[a-0x660000u]=(u8)v;else m_head.io_unknown++;return;}
    bc_board_write(&m_board,a,v&0xffu,1);
}
static void m_io_w16(u32 a,u32 v)
{
    a&=0xfffffeu;
    if((a>>16)==0x66){if(a<0x664000u){M_XRAM[a-0x660000u]=(u8)(v>>8);M_XRAM[a-0x660000u+1]=(u8)v;}else m_head.io_unknown++;return;}
    bc_board_write(&m_board,a,v&0xffffu,2);
}
static void m_io_w32(u32 a,u32 v){m_io_w16(a,v>>16);m_io_w16(a+2,v);}

/* ---- entradas: guion por número de interrupción ----
 * Registros de 12 bytes big-endian: u32 desde qué interrupción, u16 mandos 1 y 2, u16 mandos 3 y 4, u16 sistema,
 * u16 créditos (0: nada). Ordenados; termina con FFFFFFFF. Sin guion, nada pulsado.
 * Los créditos: en la versión de Saturn no hay monedas y los pone el menú (runtime/bc_front.c). Cuatro bits por
 * jugador, el primero en los de menos peso: 0, los que tenga; de 1 a 10, ese número menos uno. Es lo que cuenta el
 * juego cuando cada jugador lleva los suyos (FF5862, una palabra por jugador). Se escriben una vez, al llegar la
 * interrupción del registro; lo demás del registro dura hasta el siguiente. */
static const u8 *m_script;
static void m_credits(u32 word)
{
    u32 p;
    for(p=0;p<4u;p++,word>>=4)if(word&15u){RAMB[0x5862u+2u*p]=0;RAMB[0x5863u+2u*p]=(u8)((word&15u)-1u);}
}
#ifndef M_LIVE
#define M_LIVE() 1
#endif
static void m_inputs(u32 irq)
{
#ifdef M_LIVE_INPUTS
    if(M_LIVE()){
        u32 in[4]={0xffffu,0xffffu,0xffffu,0};
        M_LIVE_INPUTS(in);
        if(in[0]!=m_board.in0||in[1]!=m_board.in1||in[2]!=m_board.in2||in[3]){
            M_RECORD(irq,in);
            bc_board_inputs(&m_board,in[0],in[1],in[2]);
            m_credits(in[3]);
        }
        return;
    }
#endif
    while(m_script){
        const u8 *p=m_script;u32 from=M_BE32(p);
#ifdef M_SCRIPT_MORE
        if(from==0xfffffffeu){m_script=M_SCRIPT_MORE();continue;}
#endif
        if(from>irq)break;
        bc_board_inputs(&m_board,((u32)p[4]<<8)|p[5],((u32)p[6]<<8)|p[7],((u32)p[8]<<8)|p[9]);
        m_credits(((u32)p[10]<<8)|p[11]);
        m_script+=12;
    }
}

/* ---- lo que el menú de la versión de Saturn cambia en el programa ----
 * EL IDIOMA. El de los textos es el byte FF58B6 (0 japonés, 1 inglés, 3 español, 5 portugués), que el arranque del
 * juego saca de la región y, en la europea, del ajuste LANGUAGE. Con m_language distinto de 0 vale m_language-1 sea
 * cual sea la región: se escribe en cada interrupción, y la primera después de que el arranque lo ponga llega antes
 * que el primer texto.
 * LA REGIÓN Y LAS VOCES. El byte de región está en la cabecera del programa ($C0: 4 Europa, 2 Asia, 0 Japón). Las
 * voces son las japonesas con el byte $C8 a 0 y las de exportación con cualquier otro valor: es un byte que el
 * programa de la placa no usa, y las instrucciones que elegían voz por la región lo miran a él
 * (translator/changes.txt).
 * LOS LETREROS (m_signs). Sin monedas (con el modo ARCADE del menú las hay, y no se tocan), el INSERT COIN de la demostración pasa a PRESS START, y el de la partida, que
 * sale en el marcador de quien no juega cuando no le quedan créditos, no pone nada (once casillas en blanco).
 * LA CLASIFICACIÓN. Vive en la RAM (FF0482, veinte puestos de catorce bytes) y el arranque la llena con la de fábrica,
 * copiándola del programa (210CE). Para que un reinicio no la borre, antes se pone ahí la que haya: el juego la copia
 * él solo. Lo mismo con una leída de la memoria de la consola.
 * Todo se cambia antes de arrancar, en la vista por la que se lee. */
static u32 m_language;
/* El nivel del STAGE SELECT del menú (runtime/bc_front.h, force): distinto de 0, se escribe en el byte de nivel del
 * juego (FF5934) antes de dar la interrupción. El menú lo da una vez, al acabar la elección de personaje. */
static u32 m_stage;
#define M_REGION_AT 0xc0u
#define M_VOICES_AT 0xc8u
#ifndef M_ROM_PUT
#define M_ROM_PUT(p,a,v) (*(p)=(u8)(v))
#endif
#ifndef M_COLD
#define M_COLD                                      /* dónde va el código que corre poco: la consola lo lleva al cartucho */
#endif
static void m_rom_put(u32 a,u32 v){u8 *p=PAGE[a>>16]+(a&0xffffu);if(*p!=(u8)v)M_ROM_PUT(p,a,(u8)v);}
/* file: REGION.BIN (tools/region_file.py), o 0 si el disco solo lleva la región europea. Todo en big-endian: "BCRG0001",
 * u32 cuántas regiones, sus bytes de región (cuatro, con ceros detrás), u32 cuántos tramos; por tramo, u32 dirección y
 * u32 bytes; y por región, en ese orden, los bytes de todos los tramos seguidos: lo que cada programa tiene en ellos. */
static M_COLD void m_region(const u8 *file,u32 region)
{
    u32 n,runs,total=0,r,i,k;const u8 *run,*from;
    if(file){
        n=M_BE32(file+8);runs=M_BE32(file+16);run=file+20;
        for(i=0;i<runs;i++)total+=M_BE32(run+8u*i+4u);
        for(r=0;r<n&&file[12u+r]!=region;r++){}
        if(r<n)for(i=0,from=run+8u*runs+r*total;i<runs;i++){
            const u32 at=M_BE32(run+8u*i),count=M_BE32(run+8u*i+4u);
            for(k=0;k<count;k++)m_rom_put(at+k,*from++);
        }
    }
    m_rom_put(M_REGION_AT,region);
}
/* coins: con el modo ARCADE del menú hay monedas (L y R), y los dos letreros se quedan como en la recreativa. Lo que
 * el programa tiene en ellos se guarda la primera vez que se ven sin cambiar (recién cargado, o repuestos por un cambio
 * de región), cada uno por su lado. */
static u8 m_signs_kept[33];
static M_COLD void m_signs(u32 coins)
{
    static const u8 start[11]={'P','R','E','S','S',' ','S','T','A','R','T'};u32 i,text=1,cells=1;
    for(i=0;i<11u;i++){
        text&=(u32)(PAGE[0xcu][0xf704u+i]==start[i]);
        cells&=(u32)(!PAGE[0xau][0x71a0u+2u*i]&&PAGE[0xau][0x71a1u+2u*i]==0x80u);
    }
    if(!text)for(i=0;i<11u;i++)m_signs_kept[i]=PAGE[0xcu][0xf704u+i];
    if(!cells)for(i=0;i<22u;i++)m_signs_kept[11u+i]=PAGE[0xau][0x71a0u+i];
    for(i=0;i<11u;i++){
        m_rom_put(0xcf704u+i,coins?m_signs_kept[i]:start[i]);
        m_rom_put(0xa71a0u+2u*i,coins?m_signs_kept[11u+2u*i]:0u);m_rom_put(0xa71a1u+2u*i,coins?m_signs_kept[12u+2u*i]:0x80u);
    }
}

/* LAS FRASES DE LA PRESENTACIÓN, en español y en portugués (fase 6; decisión del usuario). Los diálogos del juego están
 * tres veces, una por idioma, menos las cinco frases en letra blanca de la presentación, que solo están en inglés y salen
 * así en los tres. Van en un bloque del programa (M_INTRO_AT): seis palabras con dónde empieza cada texto, contando desde
 * el bloque, y los textos, cada uno con su número de letras delante y 0800 detrás; una letra es AF00 más su código, que
 * es el ASCII más 10h, menos el espacio (20h) y las acentuadas. El sexto texto no es de la presentación y no se toca.
 * Aquí se escribe el bloque otra vez con las frases del idioma puesto, en el mismo sitio: caben las mismas 107 letras
 * entre las cinco. La risa se queda como está, que es lo que hace el juego con la otra que tiene («Ha,ha,» en los tres
 * idiomas), y no hay signos de apertura, que su letra no tiene y sus textos no usan. Las traducciones son de este
 * proyecto. En los textos de abajo, una letra de 80h para arriba es ya el código del juego: DEh la í, D6h la ã.
 * Se llama en cada interrupción con el idioma que el juego tiene puesto; casi siempre no hace nada. */
#define M_INTRO_AT 0x17b806u
#define M_INTRO_BYTES 302u
#define M_INTRO_TEXTS 6u
static u8 m_intro_kept[M_INTRO_BYTES];              /* el bloque como viene en el programa */
static u8 m_intro_have,m_intro_now;                 /* guardado ya; y el idioma de lo que hay puesto (0: el del programa) */
static u32 m_intro_word(u32 at){return (u32)PAGE[at>>16][at&0xffffu]<<8|PAGE[at>>16][(at&0xffffu)+1u];}
static M_COLD void m_intro(u32 language)
{
    static const u16 first[M_INTRO_TEXTS]={0x000e,0x004a,0x007e,0x00ba,0x00d0,0x00f8};
    static const char *const text[2][4]={
        {"Con el disco en nuestras manos,","el mundo ser\xde" "a nuestro.","Hay que destruir ese disco.","Soy yo!!"},
        {"Com esse disco em nossas m\xd6os,","o mundo seria nosso.","Esse disco deve ser destru\xde" "do.","Sou eu!!"}};
    const u32 want=language==3u||language==5u?language:0u;u32 i,k,at;
    for(i=0;i<M_INTRO_TEXTS&&m_intro_word(M_INTRO_AT+2u*i)==first[i];i++){}
    if(i==M_INTRO_TEXTS){                           /* está el del programa: recién cargado, o puesto por un cambio de región */
        for(k=0;k<M_INTRO_BYTES;k++)m_intro_kept[k]=PAGE[(M_INTRO_AT+k)>>16][(M_INTRO_AT+k)&0xffffu];
        m_intro_have=1;m_intro_now=0;
    }
    if(!m_intro_have||m_intro_now==want)return;
    if(!want){for(k=0;k<M_INTRO_BYTES;k++)m_rom_put(M_INTRO_AT+k,m_intro_kept[k]);m_intro_now=0;return;}
    for(i=0,at=2u*M_INTRO_TEXTS;i<M_INTRO_TEXTS;i++){
        const u32 old=((u32)m_intro_kept[2u*i]<<8|m_intro_kept[2u*i+1u])-2u;      /* en el bloque del programa: su número de letras */
        const u8 *from=m_intro_kept+old;u32 n=(u32)from[0]<<8|from[1];
        const char *s=i<4u?text[want==5u][i]:0;
        if(s)for(n=0;s[n];n++){}
        if(at+4u+2u*n>M_INTRO_BYTES)break;          /* no cabe: se deja lo que haya (no pasa con estos textos) */
        m_rom_put(M_INTRO_AT+2u*i,(at+2u)>>8);m_rom_put(M_INTRO_AT+2u*i+1u,(at+2u)&0xffu);
        m_rom_put(M_INTRO_AT+at,n>>8);m_rom_put(M_INTRO_AT+at+1u,n&0xffu);at+=2u;
        for(k=0;k<n;k++,at+=2u){
            u32 hi=0xafu,lo;
            if(s){const u8 c=(u8)s[k];lo=c==' '?0x20u:c>=0x80u?c:c+0x10u;}
            else{hi=from[2u+2u*k];lo=from[3u+2u*k];}
            m_rom_put(M_INTRO_AT+at,hi);m_rom_put(M_INTRO_AT+at+1u,lo);
        }
        m_rom_put(M_INTRO_AT+at,0x08u);m_rom_put(M_INTRO_AT+at+1u,0x00u);at+=2u;
    }
    m_intro_now=(u8)want;
}

/* LOS BOTONES QUE NOMBRA EL JUEGO (fase 6; petición del usuario). El juego nombra los dos botones de la recreativa, A (ataque)
 * y B (salto), en dos sitios: una frase de letra blanca, la de un objeto de la tienda, que dice que se pulsen «A+B» y está tres
 * veces, una por idioma (M_KEYS_AT: la letra del ataque; cuatro bytes más allá, la del salto); y las listas de movimientos de la
 * tienda, donde cada botón es una casilla con la letra en un círculo (062E la A, 062F la B), cincuenta veces entre todas
 * (M_KEYS_ICON: lo que hay desde M_KEYS_ICONS hasta cada una; con el bit 0, la del salto). Aquí se cambian todas por la letra
 * blanca del botón que hace el ataque o el salto en los controles del menú (m_keys_set: 0 A, 1 B, 2 C, 3 X, 4 Y, 5 Z), que son
 * los mismos para todos los jugadores: el juego solo trae esas dos letras con círculo, y la blanca es suya y las tiene todas
 * (decisión del usuario). Los dos a la vez son el especial con cualquier reparto, y todo ocupa lo mismo. Una letra blanca es
 * AF00 más su código, el ASCII más 10h. Solo se toca una casilla si lleva lo del programa o una de esas seis letras.
 * Se llama en cada interrupción y casi siempre solo mira la primera frase: si lleva ya las letras que tocan, está todo puesto
 * (un cambio de región deja otra vez las del programa, y entonces se pone todo de nuevo). Sin m_keys_set no se toca nada. */
static const u32 M_KEYS_AT[3]={0x17d3b0u,0x17d4b2u,0x17d5dcu};
#define M_KEYS_ICONS 0x17d802u
static const u16 M_KEYS_ICON[50]={0,30,56,86,96,99,264,294,314,343,376,396,410,452,482,512,542,569,579,581,582,609,638,680,704,
    722,850,872,902,944,954,963,1194,1216,1262,1317,1354,1392,1452,1498,1540,1604,1626,1673,1718,1757,1820,1866,1904,1930};
static u8 m_keys[2];                                /* el código de la letra del ataque y de la del salto; 0, las del programa */
static inline void m_keys_set(u32 attack,u32 jump)
{
    static const u8 code[6]={0x51,0x52,0x53,0x68,0x69,0x6a};
    m_keys[0]=code[attack%6u];m_keys[1]=code[jump%6u];
}
static inline u32 m_keys_letter(u32 c){return (c>=0x51u&&c<=0x53u)||(c>=0x68u&&c<=0x6au);}
static M_COLD void m_keys_put(void)
{
    const u8 *p=PAGE[M_KEYS_AT[0]>>16]+(M_KEYS_AT[0]&0xffffu);u32 i;
    if(!m_keys[0]||p[0]!=0xafu||p[3]!=0x3bu||(p[1]==m_keys[0]&&p[5]==m_keys[1]))return;      /* sin la frase en su sitio, nada */
    for(i=0;i<3u;i++){
        const u32 at=M_KEYS_AT[i];
        p=PAGE[at>>16]+(at&0xffffu);
        if(p[0]!=0xafu||p[2]!=0xafu||p[3]!=0x3bu||p[4]!=0xafu||!m_keys_letter(p[1])||!m_keys_letter(p[5]))continue;
        m_rom_put(at+1u,m_keys[0]);m_rom_put(at+5u,m_keys[1]);
    }
    for(i=0;i<50u;i++){
        const u32 jump=M_KEYS_ICON[i]&1u,at=M_KEYS_ICONS+(M_KEYS_ICON[i]&~1u);
        p=PAGE[at>>16]+(at&0xffffu);
        if(!((p[0]==0x06u&&p[1]==0x2eu+jump)||(p[0]==0xafu&&m_keys_letter(p[1]))))continue;
        m_rom_put(at,0xafu);m_rom_put(at+1u,m_keys[jump]);
    }
}

#define M_SCORES 280u
#define M_SCORES_RAM 0x0482u
#define M_SCORES_ROM 0x210ceu
#define M_SCORES_TOP 0x592au                                       /* la primera puntuación, aparte */
static inline void m_scores_keep(void){u32 i;for(i=0;i<M_SCORES;i++)m_rom_put(M_SCORES_ROM+i,RAMB[M_SCORES_RAM+i]);}
static inline void m_scores_get(u8 *to){u32 i;for(i=0;i<M_SCORES;i++)to[i]=PAGE[(M_SCORES_ROM+i)>>16][(M_SCORES_ROM+i)&0xffffu];}
static inline void m_scores_put(const u8 *from){u32 i;for(i=0;i<M_SCORES;i++)m_rom_put(M_SCORES_ROM+i,from[i]);}
/* Con el juego en marcha: también en su copia. */
static inline void m_scores_now(const u8 *from)
{
    u32 i;
    m_scores_put(from);
    for(i=0;i<M_SCORES;i++)RAMB[M_SCORES_RAM+i]=from[i];
    for(i=0;i<4u;i++)RAMB[M_SCORES_TOP+i]=from[6u+i];
}

/* ---- sumas ---- */
static u32 m_sum(const u8 *p,u32 bytes,u32 h)
{
    u32 i;
    for(i=0;i<bytes;i+=4)h=(h^M_BE32(p+i))*16777619u;
    return h;
}
/* La RAM de vídeo entera; los bancos que no se usan, sin leerlos: son ceros. */
static u32 m_sum_gfx(u32 h)
{
    u32 b;
    for(b=0;b<BCG_BANK_COUNT;b++)h=BCG_USED(b)?m_sum(M_GFX_BANK(b),BCG_BANK,h):h*BCG_ZEROS;
    return h;
}
static u32 m_sum_full(void)
{
    u32 h=m_sum_gfx(2166136261u);
    h=m_sum(M_OBJ0,0x2000,h);h=m_sum(M_OBJ1,0x2000,h);h=m_sum(M_QRAM,0x2000,h);
    h=m_sum(M_IO,0x200,h);h=m_sum(M_XRAM,0x4000,h);h=m_sum(M_OBJOUT,16,h);
    return m_sum(m_board.ee.data,128,h);
}
static u32 m_final_sum(void){return m_sum(RAMB,0x10000,m_sum_full());}

/* ---- interrupción de vídeo ---- */
static u32 m_pending;             /* interrupciones por dar: la siguiente ventana da una */
static u32 m_windows,m_busy;
#ifndef M_WAIT_FRAME
#define M_WAIT_FRAME() ((void)0)
#endif
static void m_pass(int work)
{
    if(m_replay)return;
    if(work&&++m_busy<M_BUSY_PASSES)return;
    if(work)m_head.busy_irqs++;
    M_WAIT_FRAME();
    if(!m_pending)m_pending=1;
}
#ifndef M_STOPPED
#define M_STOPPED(n) ((n)>=m_stop)
#endif
/* Dentro de k_irq, con el marco apilado y antes del manejador: lo que la placa hace entre dos imágenes. */
static void m_frame(void)
{
    u32 n=m_head.irqs,h;
    if(M_STOPPED(n)){m_head.state=1;M_DONE();}
    M_GFX_GUARD(1);                                 /* la prueba de memoria del arranque ya ha pasado */
    /* El procesador de sonido recoge el paquete: el programa lo da por entregado cuando 61801F vuelve a FF. */
    if(M_QRAM[0x1f]==0){
        m_head.sound_packets++;m_head.sound_chain=m_sum(M_QRAM,0x20,m_head.sound_chain);
#ifdef M_LOG_VIDEO
        if(n&&n-1<M_LOG)m_log_sound[n-1]=m_sum(M_QRAM,0x20,2166136261u);     /* lo dejó la interrupción anterior */
#endif
#ifdef M_SOUND
        M_SOUND(M_QRAM);
#endif
        M_QRAM[0x1f]=0xff;
    }
    m_inputs(n);
    if(m_language)RAMB[0x58b6]=(u8)(m_language-1u);
    m_intro(RAMB[0x58b6]);
    m_keys_put();
    if(m_stage)RAMB[0x5934]=(u8)m_stage;
#ifdef M_EACH_IRQ
    M_EACH_IRQ(n);
#endif
#ifdef M_PAUSED
    /* En pausa: el juego no ve pasar el tiempo. En cada barrido se miran los mandos y se hace otra vez la imagen de
     * esta interrupción, que es la misma. Nada de lo que se cuenta o se suma más abajo se entera. */
    while(M_PAUSED()){
        if(M_STOPPED(n)){m_head.state=1;M_DONE();}
        M_WAIT_FRAME();
        m_inputs(n);
#ifdef M_EACH_IRQ
        M_EACH_IRQ(n);
#endif
    }
#endif
#ifdef M_NO_HASH
    h=0;
#else
    h=m_sum(RAMB,0x10000,2166136261u);
#endif
    if(n<M_LOG){m_log_hash[n]=h;m_log_windows[n]=(u16)(m_windows>0xffffu?0xffffu:m_windows);}
#ifdef M_TIME
    if(n<M_LOG)m_log_time[n]=M_TIME();
#endif
#ifdef M_COARSE
    if(!(n&255u)&&(n>>8)<M_COARSE)m_log_coarse[n>>8]=M_COARSE_TIME();
#endif
#ifdef M_LOG_VIDEO
    if(n<M_LOG)m_log_video[n]=m_sum(M_OBJ1,0x2000,m_sum(M_OBJ0,0x2000,m_sum_gfx(2166136261u)));
#endif
#ifndef M_NO_HASH
    m_head.chain=(m_head.chain^h)*16777619u;
    if(!(n&63))m_head.full_chain=(m_head.full_chain^m_sum_full())*16777619u;
#endif
    m_head.windows+=m_windows;m_windows=0;m_busy=0;
    m_head.ee_writes=m_board.ee.writes;m_head.ee_erases=m_board.ee.erases;m_head.ee_reads=m_board.ee.reads;
    m_head.irqs=n+1;
}

/* ---- lo que el código traducido y el intérprete piden al entorno ---- */
static void m_fail(const char *text,u32 value)
{
    const char *p;u32 h=2166136261u;
    for(p=text;*p;p++)h=(h^(u8)*p)*16777619u;
    m_fail_text=text;m_head.fail_code=h;m_head.fail_value=value;m_head.state=2;
    M_FAIL(text,value);
}
void f_badjump(u32 a){m_fail("salto a una direccion que no es entrada de codigo",a);}
void f_unhandled(u32 a){m_fail("instruccion sin traducir",a);}
void f_sysreg(void){m_fail("registro de sistema fuera del nucleo",0);}
#define BC_FAIL(text,value) m_fail(text,value)
#include "bc_arith.h"
/* Regla general de retorno (ver translator/kernel_abi.py): el RTS de la rutina llamada no ha seguido después de la
 * llamada. 1: quien llama tiene que volver también. Igual que en el comprobador del PC. */
int lift_ret(u32 call_sp,u32 next)
{
    while(lift_return_pc!=next){
        u32 sp=cpu.a[7];
        if(sp==call_sp+4u)return 1;                                  /* soltó su retorno y volvió a quien nos llamó */
        if(sp-call_sp<0x80000000u&&sp!=call_sp)return 1;             /* soltó más de un nivel */
        if(sp==call_sp){f_dispatch_ret(lift_return_pc);return 1;}    /* cambió su dirección de retorno */
        f_dispatch_ret(lift_return_pc);                              /* apiló una continuación */
    }
    return 0;
}

/* ---- planificador nativo (fuente compartida) ---- */
#include "bc_kernel_mem.h"
#define K(pc) M_TRACE(pc)
#define K_FAIL(text,value) m_fail(text,value)
static u32 m_code32(u32 a){const u8 *p=OPB+(a&0x3fffffu);return ((u32)p[0]<<24)|((u32)p[1]<<16)|((u32)p[2]<<8)|p[3];}
#define K_OP32(a) m_code32(a)
#define K_W16SR(a,word) w16(a,word)
#define K_COPY16SR(to,from) w16(to,r16(from))
#define K_FLAGS_SAVE()
#define K_FLAGS_BACK()
#define K_COLD(slot,pc) (m_head.cold++)
#define K_KERNEL_BEGIN() do{m_head.kernel_begins++;M_KERNEL_BEGIN();}while(0)
#define K_TOP_RETURN()
#define K_PASS(work) m_pass(work)
#define K_WINDOW(pc) do{m_windows++;\
    if(m_replay){const u8 *w_=m_replay+2u*m_head.irqs;if(m_windows==(((u32)w_[0]<<8)|w_[1]))k_irq(pc);}\
    else if(m_pending){m_pending--;k_irq(pc);}}while(0)
#define K_IRQ_HOOK() m_frame()
#include "bc_kernel_body.h"

/* Todo como al encender, para volver a llamar a m_init y a m_run: sin tareas, el procesador a cero y las cuentas de
 * la ejecución desde el principio. Hay que estar fuera de las tareas (en m_frame, por ejemplo, se está) y dejar atrás
 * la pila de C de la ejecución anterior: eso lo hace cada programa a su manera. */
static void m_clear(void)
{
    u32 i;u8 *p=(u8 *)&m_head;
    for(i=0;i<16u;i++){
        if(k_live[i])K_CO_DELETE((int)i);
        k_pc[i]=k_usp[i]=k_start[i]=k_site[i]=0;k_live[i]=k_dead[i]=0;
    }
    k_irqs=0;k_in_irq=0;k_restart_pc=0;k_work=0;kz=0;
    SR=0x2700;usp=ssp=0;cur_slot=-1;lift_return_pc=0;
    p=(u8 *)&cpu;for(i=0;i<sizeof cpu;i++)p[i]=0;
    m_pending=m_windows=m_busy=0;
    p=(u8 *)&m_head;for(i=0;i<sizeof m_head;i++)p[i]=0;
}
/* Arranque: como el reset de la placa. No vuelve. */
static void m_run(u32 reset_sp,u32 reset_pc)
{
    cpu.a[7]=reset_sp;SR=0x2700;
    f_dispatch(reset_pc);
    m_fail("el codigo de arranque ha vuelto",0);
}
