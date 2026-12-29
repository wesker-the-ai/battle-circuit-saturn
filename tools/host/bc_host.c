/* Comprobador del PC (fase 3): ejecuta el programa traducido contra una captura de MAME
 * (tools/mame/golden3.lua), desde el reset.
 *
 * - Las lecturas de entrada y salida se repiten en orden desde el registro de la captura; las escrituras se
 *   comparan con las de MAME, también en orden (dirección, ancho y valor).
 * - Cada interrupción de vídeo se toma en la instrucción en que la tomó MAME (PC interrumpido, D0-D7, A0-A7 y el
 *   byte alto de SR tienen que coincidir) y en ese momento se comparan con MAME la RAM de trabajo, los dos bancos
 *   de la RAM de objetos y la RAM de vídeo.
 * - El planificador de tareas de la recreativa (0x1170..0x1379) es nativo (runtime/bc_kernel_body.h), con una
 *   pila nativa (fibra de Windows) por tarea.
 * - Las banderas: el código traducido las lleva exactas en cada instrucción (variante de todas las banderas), así
 *   que en cada interrupción se compara además el byte de banderas que MAME apiló. No decide el veredicto de la
 *   memoria: se cuenta aparte (banderas_distintas). Dentro del planificador nativo no se comparan.
 *
 * Herramienta de pruebas, solo Windows. Adaptado de tools/host/punisher_host.c (The Punisher).
 *
 * uso: bc_host --program P --opcodes O --golden G --io L [--max N] [--mask lo-hi]... [--trace N]
 *              [--log-from IRQ] [--cover ARCHIVO] [--watch DIR,DIR.. [--watch-from IRQ]] [--watchdog N]
 *              [--rom-poke DIR=PALABRA]...   palabra de la vista de datos cambiada, como en la captura (región)
 * Pruebas de control (tienen que acabar en parada; las lanza tools/host_control.py):
 *              [--poke IRQ:DIR:XOR]   cambia un byte de una región comparada tras tomar esa interrupción
 *              [--flip-write N]       la escritura N de entrada y salida sale con un bit cambiado
 * Imagen de la placa (fase 4; ver "vídeo" más abajo y tools/host/bc_picture.c):
 *              [--gfx GRAFICOS --pics IMAGENES]   compara con las imágenes de MAME (tools/mame/pictures.lua)
 *              [--crcs SUMAS]         compara además todos los fotogramas por la suma CRC-32 de su imagen
 *              [--pic-a N] [--pic-b N] [--pic-latch 0|1]   de qué interrupción salen la imagen, la paleta y los objetos
 *              [--pic-out CARPETA]    guarda las primeras imágenes distintas (la del PC y la de MAME)
 *              [--pic-dump CARPETA]   guarda todas las imágenes del PC que se comparan
 *              [--video-log ARCHIVO]  una línea por interrupción con lo que usa el vídeo (censo)
 * Capa de la placa para Saturn (fase 4; runtime/bc_board.h):
 *              [--board EEPROM|-]     el modelo de la placa va a la sombra: recibe las mismas escrituras y cada lectura
 *                                     que da se compara con la de MAME (EEPROM: archivo de 128 bytes de partida, - vacía)
 *              [--frame-sums ARCHIVO] con --board: por interrupción, la suma de la memoria de vídeo y de los objetos
 *                                     y la del paquete de sonido que deja (dos u32), para comparar con la
 *                                     ejecución libre (tools/free_check.py)
 *              [--io-sites ARCHIVO]   censo: qué instrucción accede a qué dirección de la placa, y si lo hace por
 *                                     dirección fija o por un registro de direcciones
 *              [--vectors PILA:ENTRADA] vectores de arranque dados a mano (la imagen única de Saturn lleva en esos
 *                                     bytes lo que el juego lee como dato; los vectores van aparte)
 *              [--rom-census ARCHIVO] censo: por qué vista se lee cada byte del ROM (bit 0 como dato, bit 1 relativo
 *                                     a PC, bit 2 como instrucción del intérprete); 4 MB, un byte por byte del ROM
 *              [--code-fix ARCHIVO]   tramos de instrucciones que la imagen única lleva como dato (runtime/bc_fix.h)
 *              [--pic-patch FOTOGRAMA:DIR:PALABRA]   diagnóstico: ese fotograma se dibuja con esa palabra en la RAM de
 *                                     vídeo (para probar que una diferencia es una escritura a medias en el borrado)
 */
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned char u8;typedef unsigned short u16;typedef unsigned int u32;
typedef signed char s8;typedef short s16;typedef int s32;
typedef struct{u32 d[8];u32 a[8];u32 ccz,ccn,ccc,ccv,ccx;}Cpu;
static Cpu cpu;Cpu *R=&cpu;
u8 *PAGE[256];u8 RAMB[0x10000];u8 ROMB[1];u8 *OPB;
u32 lift_return_pc,irq_pc;int p_watch=1;
static u8 *ROM,*JUNK;static u8 GFX[0x30000],OBJ[2][0x2000],OBJOUT[12],XRAM[0x4002];
static unsigned obj_bank,xram_uses;
extern void f_dispatch(u32);extern void f_dispatch_ret(u32);extern void f_be8(void);

/* ---- diagnóstico ---- */
#define TRACE 65536
static u32 trace[TRACE];static unsigned trace_at,trace_show=48;
static unsigned long long icount,irq_icount,watchdog=6000000ull;
static u32 SR=0x2700,usp,ssp;static int cur_slot=-1,in_irq,native_point;
static unsigned irqs_taken,candidates,cold_resumes,top_returns,io_rejects,kernel_begins,mismatch_frames;
static unsigned ret_unwind,ret_tail,ret_pushed;
static unsigned frame_rejects,frame_io_rejects;      /* candidatos rechazados desde la última interrupción tomada */
static unsigned k_seen[19];                          /* servicios del núcleo usados: trap 0..15, tarea nueva, reanudada, retenida */
static char *stack_top[17];static size_t stack_peak[17],stack_limit=(size_t)1<<16;   /* pila nativa por tarea; 16: planificador */
static unsigned long long io_consumed;
static unsigned flag_checked,flag_bad,flag_native;static struct{u32 irq,pc,host,mame;}flag_note[24];
static unsigned flip_flags;                          /* --flip-flags N: la comparación de banderas número N sale con un bit cambiado */
static const char *phase="arranque";static const char *cover_path;static u8 *covered;
static void video_summary(void);static FILE *video_log;
static void board_summary(void);static void sites_write(void);static void rom_census_write(void);static void sums_write(void);
/* Dónde llega la interrupción respecto al planificador (para decidir cuándo darla en Saturn): pasadas completas por
 * las 16 tareas desde la anterior, con trabajo o sin él (K_PASS en runtime/bc_kernel_body.h), y si llegó dentro de
 * una tarea o en el planificador. [en el planificador][pasadas con trabajo: 0,1,2,3 o más][hubo alguna sin trabajo] */
static unsigned pass_ran,pass_idle;static unsigned long long irq_where[2][4][2],catchups;
static void pass_summary(void)
{
    int k,r;
    printf(",\"interrupciones_por_pasadas\":{");
    for(k=0;k<2;k++)for(r=0;r<4;r++)printf("%s\"%s_%d\":[%llu,%llu]",k||r?",":"",k?"nucleo":"tarea",r,irq_where[k][r][0],irq_where[k][r][1]);
    printf("},\"recuperaciones_del_planificador\":%llu",catchups);
}
static void state_dump(void)
{
    unsigned i;
    fprintf(stderr,"  interrupciones %u  instrucciones %llu (desde la ultima %llu)  tarea %d  sr %04x  fase %s\n",irqs_taken,icount,icount-irq_icount,cur_slot,SR,phase);
    fprintf(stderr,"  d:");for(i=0;i<8;i++)fprintf(stderr," %08x",cpu.d[i]);
    fprintf(stderr,"\n  a:");for(i=0;i<8;i++)fprintf(stderr," %08x",cpu.a[i]);
    fprintf(stderr,"\n  tareas (numero:estado.cuenta@pc):");
    /* Tabla de tareas en FF4B2E. El espacio tras 0x4b2e evita que el compilador lea "0x4b2e+i" como un número. */
    for(i=0;i<16;i++){const u8 *t=RAMB+0x4b2e +i*0x20;if(t[0]|t[1])fprintf(stderr," %u:%x.%x@%02x%02x%02x",i,t[1],t[2]<<8|t[3],t[7],t[8],t[9]);}
    fprintf(stderr,"\n  ultimas instrucciones (la mas antigua primero):");
    for(i=0;i<trace_show;i++){if(i%12==0)fprintf(stderr,"\n   ");fprintf(stderr," %06x",trace[(trace_at-trace_show+i)%TRACE]);}
    fprintf(stderr,"\n");
}
/* Por dónde va la partida, leído de la RAM en cada interrupción aceptada (cuando ya es igual a la de MAME).
 * Direcciones encontradas en la fase 1 (STATUS.md). Solo informa: no decide el veredicto. */
#define STAGES 96
static struct{u32 irq;u8 level;}stage_log[STAGES];static unsigned stage_count,zones_seen,kos,credits_used;
static int stage_last=-1,credits_last=-1,life_negative;static u8 zone_bits[0x2000];
#define ZONES 200
static struct{u32 irq;u16 pair;}zone_log[ZONES];static unsigned zone_count;static int zone_last=-1;
static void progress(void)
{
    unsigned level=RAMB[0x5934],pair=level<<8|RAMB[0x5d2e];int credits=RAMB[0x5863];
    int negative=(RAMB[0x82ea]&0x80)!=0;
    /* El nivel se apunta desde el primer crédito gastado: antes es la demostración, que salta de nivel en nivel. */
    if(credits_used&&(int)level!=stage_last){if(stage_count<STAGES){stage_log[stage_count].irq=irqs_taken;stage_log[stage_count].level=(u8)level;}stage_count++;stage_last=(int)level;}
    if(credits_used&&(int)pair!=zone_last){if(zone_count<ZONES){zone_log[zone_count].irq=irqs_taken;zone_log[zone_count].pair=(u16)pair;}zone_count++;zone_last=(int)pair;}
    if(!(zone_bits[pair>>3]&(1u<<(pair&7)))){zone_bits[pair>>3]|=(u8)(1u<<(pair&7));zones_seen++;}
    if(negative&&!life_negative&&credits_used)kos++;
    life_negative=negative;
    if(credits_last>=0&&credits<credits_last)credits_used+=(unsigned)(credits_last-credits);
    credits_last=credits;
}
static void summary(const char *verdict)
{
    unsigned n=0,i,task_peak=0;char stages[STAGES*16+32],services[19*24];size_t used=0;
    static char zones[ZONES*20+32];
    static const char *const service_name[3]={"tarea_nueva","tarea_reanudada","entrada_retenida"};
    services[0]=0;
    for(i=0;i<19;i++)if(k_seen[i]){if(i<16)used+=(size_t)sprintf(services+used,"%strap%u:%u",used?" ":"",i,k_seen[i]);else used+=(size_t)sprintf(services+used,"%s%s:%u",used?" ":"",service_name[i-16],k_seen[i]);}
    for(i=0;i<16;i++)if(stack_peak[i]>task_peak)task_peak=(unsigned)stack_peak[i];
    used=0;stages[0]=0;
    for(i=0;i<stage_count&&i<STAGES;i++)used+=(size_t)sprintf(stages+used,"%s%u@%u",i?" ":"",stage_log[i].level,stage_log[i].irq);
    if(stage_count>STAGES)sprintf(stages+used," (+%u)",stage_count-STAGES);
    used=0;zones[0]=0;       /* nivel.zona@interrupción, cada vez que cambia el par (nivel, zona) */
    for(i=0;i<zone_count&&i<ZONES;i++)used+=(size_t)sprintf(zones+used,"%s%u.%u@%u",i?" ":"",zone_log[i].pair>>8,zone_log[i].pair&0xff,zone_log[i].irq);
    if(zone_count>ZONES)sprintf(zones+used," (+%u)",zone_count-ZONES);
    for(i=0;i<0x200000;i++)n+=covered[i];
    if(cover_path){FILE *f=fopen(cover_path,"w");if(f){for(i=0;i<0x200000;i++)if(covered[i])fprintf(f,"%x\n",i*2);fclose(f);}}
    for(i=0;i<flag_bad&&i<24;i++)fprintf(stderr,"banderas: interrupcion %u pc %06x traducido %02x MAME %02x\n",flag_note[i].irq,flag_note[i].pc,flag_note[i].host,flag_note[i].mame);
    printf("{\"veredicto\":\"%s\",\"interrupciones\":%u,\"instrucciones\":%llu,\"instrucciones_distintas\":%u,\"candidatos\":%u,"
        "\"es_consumidas\":%llu,\"banderas_comprobadas\":%u,\"banderas_distintas\":%u,\"interrupciones_en_el_nucleo\":%u,"
        "\"reanudaciones_en_frio\":%u,\"retornos_en_lo_alto\":%u,\"retornos_que_deshacen\":%u,\"retornos_cambiados\":%u,\"retornos_apilados\":%u,"
        "\"entradas_al_planificador\":%u,\"usos_ram_ampliacion\":%u,\"servicios_del_nucleo\":\"%s\","
        "\"pila_nativa_maxima_tarea\":%u,\"pila_nativa_maxima_planificador\":%u,"
        "\"niveles\":\"%s\",\"zonas\":\"%s\",\"zonas_distintas\":%u,\"ko_jugador1\":%u,\"creditos_usados\":%u,\"ajuste_cuatro_jugadores\":%u,\"byte_de_region\":%u",
        verdict,irqs_taken,icount,n,candidates,io_consumed,flag_checked,flag_bad,flag_native,cold_resumes,top_returns,ret_unwind,ret_tail,ret_pushed,kernel_begins,xram_uses,services,
        task_peak,(unsigned)stack_peak[16],
        stages,zones,zones_seen,kos,credits_used,(unsigned)RAMB[0x58db],ROM?(unsigned)ROM[0xc0]:0u);
    video_summary();
    board_summary();sites_write();pass_summary();rom_census_write();sums_write();
    printf("}\n");
    if(video_log)fclose(video_log);
    fflush(stdout);
}
static void irq_context(void);
static void fail(const char *why,u32 value)
{fprintf(stderr,"PARADA: %s %x\n",why,value);state_dump();irq_context();summary(why);exit(2);}
void f_badjump(u32 a){fail("salto a una direccion que no es entrada de codigo traducido",a);}
void f_unhandled(u32 a){fail("instruccion sin traducir",a);}
void bc_interp_step(u32 at){(void)at;}   /* el censo del intérprete es de bc_free */
void f_sysreg(void){fail("registro de sistema fuera del nucleo",trace[(trace_at-1)%TRACE]);}

#define K_FLAG(x) ((x)!=0)
#include "bc_kernel_mem.h"
static u32 be32p(const u8 *p){return (u32)p[0]<<24|(u32)p[1]<<16|(u32)p[2]<<8|p[3];}

/* ---- ayudas aritméticas que el traductor deja fuera (las mismas que comprueba la batería de semántica) ----
 * Ninguna recibe punteros: lo que no cabe en el resultado va en sus bits altos (desbordamiento de la división y X
 * de la rotación en el bit 32; en BCD, V en el bit 8 y X en el bit 9). Con la dirección de una variable local
 * pasada a una función, gcc no convierte en salto la llamada final de la rutina. */
unsigned long long f_divu(u32 n,u32 d){u32 q;d&=0xffff;if(!d)fail("division por cero",0);q=n/d;if(q>0xffff)return (1ull<<32)|n;return ((n%d)<<16)|q;}
unsigned long long f_divs(u32 n,u32 d){long long nn=(int)n,dv=(short)d,q;if(!dv)fail("division por cero",0);q=nn/dv;if(q>32767||q<-32768)return (1ull<<32)|n;return ((u32)((nn%dv)&0xffff)<<16)|(u32)(q&0xffff);}
unsigned long long f_roxl(u32 o,int n,int w,int x)
{
    int left=w>0,k;u32 m;
    if(!left)w=-w;
    x=x!=0;
    m=w==32?0xffffffffu:(1u<<w)-1;o&=m;
    for(k=n%(w+1);k>0;k--){
        if(left){int c=(o>>(w-1))&1;o=((o<<1)|(u32)x)&m;x=c;}
        else{int c=o&1;o=(o>>1)|((u32)x<<(w-1));x=c;}
    }
    return ((unsigned long long)x<<32)|o;
}
u32 f_abcd(u32 d,u32 s,int x)
{
    u32 ss,bc,dc,corf,rr;
    d&=0xff;s&=0xff;ss=d+s+(u32)(x!=0);
    bc=((s&d)|(~ss&s)|(~ss&d))&0x88;dc=(((ss+0x66)^ss)&0x110)>>1;
    corf=(bc|dc)-((bc|dc)>>2);rr=ss+corf;
    return (rr&0xff)|((((~ss&rr)>>7)&1)<<8)|((((bc|(ss&~rr))>>7)&1)<<9);     /* N es el bit 7 del byte */
}
u32 f_sbcd(u32 d,u32 s,int x)
{
    u32 dd,bc,corf,rr;
    d&=0xff;s&=0xff;dd=d-s-(u32)(x!=0);
    bc=((~d&s)|(dd&~d)|(dd&s))&0x88;corf=bc-(bc>>2);rr=dd-corf;
    return (rr&0xff)|((((dd&~rr)>>7)&1)<<8)|((((bc|(~dd&rr))>>7)&1)<<9);
}

/* ---- captura de MAME ---- */
#define REGIONS 5
#define GOLD_BYTES 0x4400cu
static const struct{u32 base,bytes;u8 *host;}region[REGIONS]={{0xff0000,0x10000,RAMB},{0x700000,0x2000,OBJ[0]},{0x708000,0x2000,OBJ[1]},{0x900000,0x30000,GFX},{0x400000,12,OBJOUT}};
static FILE *golden;static u32 g_irq,g_regs[18];static u8 gold[GOLD_BYTES];static int g_valid;
static unsigned max_irqs=~0u,log_from=~0u,poke_irq=~0u,poke_address,poke_value;static u8 *poke_ptr;
static unsigned long long io_writes,flip_write;      /* --flip-write N: la escritura N de E/S sale con un bit cambiado */
static struct{u32 lo,hi;}masks[32];static unsigned mask_count;
static void golden_open(const char *path)
{
    u8 h[16],r[8];unsigned i;
    golden=fopen(path,"rb");if(!golden)fail("no puedo abrir la captura",0);
    if(fread(h,1,16,golden)!=16||memcmp(h,"BCG3",4)||be32p(h+4)!=1||be32p(h+8)!=18||be32p(h+12)!=REGIONS)fail("la captura no es de tools/mame/golden3.lua (BCG3 version 1)",0);
    for(i=0;i<REGIONS;i++)if(fread(r,1,8,golden)!=8||be32p(r)!=region[i].base||be32p(r+4)!=region[i].bytes)fail("la captura tiene otras regiones de memoria",i);
}
static void golden_next(void)
{
    u8 h[84];u32 runs,i;
    g_valid=0;irq_pc=~0u;
    if(fread(h,1,84,golden)!=84)return;
    if(memcmp(h,"VBLK",4))fail("registro de captura incorrecto",0);
    g_irq=be32p(h+4);for(i=0;i<18;i++)g_regs[i]=be32p(h+8+i*4);
    runs=be32p(h+80);
    for(i=0;i<runs;i++){
        u8 r[8];u32 first,words;
        if(fread(r,1,8,golden)!=8)fail("captura cortada",0);
        first=be32p(r);words=be32p(r+4);
        if(first>GOLD_BYTES/4||words>GOLD_BYTES/4-first||fread(gold+first*4,4,words,golden)!=words)fail("captura cortada",0);
    }
    g_valid=1;irq_pc=g_regs[0];
}
static int masked(u32 a){unsigned i;for(i=0;i<mask_count;i++)if(a>=masks[i].lo&&a<=masks[i].hi)return 1;return 0;}
/* Devuelve los bytes distintos; guarda el informe del candidato rechazado más cercano para el aviso final. */
static unsigned near_diff=99;static Cpu near_cpu;static unsigned long long near_at;static char best_report[4096];static unsigned best_bad=~0u;
static unsigned compare(void)
{
    unsigned r,i,bad=0,shown=0,same=1;char text[4096];size_t used=0;u32 at=0;
    for(r=0;r<REGIONS;r++){if(memcmp(region[r].host,gold+at,region[r].bytes))same=0;at+=region[r].bytes;}
    if(same)return 0;
    for(r=0,at=0;r<REGIONS;at+=region[r].bytes,r++)for(i=0;i<region[r].bytes;i++){
        u8 host=region[r].host[i];u32 address=region[r].base+i;
        if(host==gold[at+i]||masked(address))continue;
        if(shown<40){used+=(size_t)sprintf(text+used,"  %06x traducido %02x MAME %02x\n",address,host,gold[at+i]);shown++;}
        bad++;
    }
    if(bad&&bad<best_bad){best_bad=bad;sprintf(best_report,"candidato mas cercano: %u bytes distintos, %llu instrucciones despues de la interrupcion anterior\n%s",bad,icount-irq_icount,text);}
    return bad;
}

/* ---- entrada y salida ---- */
typedef struct{u32 offset,data,mask;char kind;}IoEntry;      /* kind: r lectura, w escritura, V interrupción */
static FILE *io_file;static IoEntry io_cur;static int io_have,io_end;
static IoEntry *io_peek(void)
{
    char line[128];
    while(!io_have&&!io_end){
        if(!fgets(line,sizeof line,io_file)){io_end=1;break;}
        if(line[0]=='V'){io_cur.kind='V';io_cur.offset=io_cur.data=io_cur.mask=0;io_have=1;}
        else if(line[0]=='w'){if(sscanf(line+1,"%x %x %x",&io_cur.offset,&io_cur.data,&io_cur.mask)==3){io_cur.kind='w';io_have=1;}}
        else if(sscanf(line,"%x %x %x",&io_cur.offset,&io_cur.data,&io_cur.mask)==3){io_cur.kind='r';io_have=1;}
    }
    return io_have?&io_cur:0;
}
static const char *io_verb(char kind){return kind=='r'?"lee":kind=='w'?"escribe":"toma la interrupcion";}
static IoEntry *io_take(char kind,u32 a,u32 mask)
{
    IoEntry *e=io_peek();u32 pc=trace[(trace_at-1)%TRACE];
    if(!e)fail("registro de entrada y salida agotado en",a);
    if(e->kind!=kind||e->offset!=(a&~1u)||e->mask!=mask){
        fprintf(stderr,"E/S: el programa traducido %s %06x (mascara %x); MAME %s %06x (mascara %x, dato %x). Interrupcion %u, pc %06x\n",io_verb(kind),a&~1u,mask,io_verb(e->kind),e->offset,e->mask,e->data,irqs_taken,pc);
        fail("orden de entrada y salida distinto en",a);
    }
    io_have=0;io_consumed++;return e;
}
static void io_value(u32 a,u32 v,const IoEntry *e)
{
    fprintf(stderr,"E/S: el programa traducido escribe %x en %06x; MAME escribio %x (mascara %x). Interrupcion %u, pc %06x\n",v,a,e->data,e->mask,irqs_taken,trace[(trace_at-1)%TRACE]);
    fail("valor escrito distinto en",a);
}
/* Memoria de la placa que aquí es memoria: salida de objetos (12 bytes propios; en MAME 0.289 no comparte bytes
 * con FFFFF0..FFFFFB, comprobado), RAM de ampliación y RAM de objetos (dos bancos; el registro 8040E0 elige cuál
 * se ve en 708000). 0: no es de aquí. */
static u8 *model(u32 a,int write)
{
    u32 page=a>>16;
    if(page==0x40){if(a>=0x40000c)fail("acceso fuera de la salida de objetos",a);return OBJOUT+(a-0x400000);}
    if(page==0x66){if(a>=0x664002)fail("acceso fuera de la RAM de ampliacion",a);xram_uses++;return XRAM+(a-0x660000);}
    if(page==0x70){
        if(a>=0x708000)return OBJ[obj_bank?0:1]+(a&0x1fff);
        if(a>=0x702000)fail("acceso fuera de la RAM de objetos",a);
        if(!write)fail("lectura de la RAM de objetos por 700000, que es solo de escritura",a);
        return OBJ[obj_bank?1:0]+(a&0x1fff);
    }
    if(page!=0x61&&page!=0x80)fail("entrada y salida en una pagina desconocida",a);
    return 0;
}
/* ---- vídeo (fase 4): lo que la placa necesita para dibujar, y la comparación con las imágenes de MAME ----
 * Los registros CPS-A (804100) y CPS-B (804140) son de solo escritura: aquí se guarda lo último escrito. La placa
 * copia la paleta de la RAM de vídeo cuando el juego escribe el registro de base de la paleta (CPS-A +0A), y en
 * cada borrado vertical copia la lista de objetos del banco que se muestra y el registro de prioridades.
 * Qué enseña MAME en la imagen que entrega al acabar un fotograma, cuando lleva tomadas c interrupciones:
 *   - fondos, registros y objetos copiados, como están al llegar la interrupción c - pic_a;
 *   - los colores, con la paleta como está al llegar la interrupción c - pic_b.
 * pic_latch 1: la imagen se dibuja con los objetos copiados en el borrado vertical anterior; 0, con los de este. */
#include "bc_picture.h"
static u16 cps_a[0x20],cps_b[0x20];static BcVideo video;static u8 *gfx_rom;
/* Un fotograma de MAME. at: dónde están sus píxeles en pics.bin (-1 si no se guardaron). crc: la suma CRC-32 de
 * sus píxeles, si se anotó (has_crc). prev: interrupciones tomadas al acabar el fotograma anterior; irq - prev tiene
 * que ser 1 para poder comparar (si no, esa imagen se dibujó en un borrado vertical sin interrupción propia y el
 * comprobador, que solo se pone a la par de MAME en las interrupciones, no tiene ese estado). */
typedef struct{u32 frame,irq,prev,crc;long long at;u8 state,has_crc;}Pic;   /* state: 0 pendiente, 1 dibujada, 2 vista */
static Pic *pics,*pix_list,*crc_list;static unsigned pic_total,pix_count,crc_count;
static FILE *pic_file;
static unsigned pic_render,pic_cmp,pic_compared,pic_bad,pic_skipped,pic_irregular,pic_saved,crc_compared,crc_bad,crc_incoherent;
static unsigned long long pic_bad_pixels;static int pic_a=1,pic_b=0,pic_latch=1;
static const char *pic_out,*pic_dump;
static unsigned pic_patch_frame=~0u,pic_patch_at,pic_patch_word,pic_patched;
#define PIC_RING 8
static u16 *pic_idx[PIC_RING];static u32 *pic_argb,*pic_mame;
/* CRC-32 (la de zlib, que es la que calcula MAME al capturar), de ocho en ocho bytes. */
static u32 crc_tab[8][256];
static void crc_init(void)
{
    u32 i,j,c;
    for(i=0;i<256;i++){c=i;for(j=0;j<8;j++)c=c&1?0xedb88320u^(c>>1):c>>1;crc_tab[0][i]=c;}
    for(i=0;i<256;i++)for(j=1;j<8;j++)crc_tab[j][i]=crc_tab[0][crc_tab[j-1][i]&0xff]^(crc_tab[j-1][i]>>8);
}
static u32 crc32_buf(const u8 *p,size_t n)
{
    u32 c=~0u;
    while(n>=8){
        u32 a,b;memcpy(&a,p,4);memcpy(&b,p+4,4);a^=c;
        c=crc_tab[7][a&0xff]^crc_tab[6][(a>>8)&0xff]^crc_tab[5][(a>>16)&0xff]^crc_tab[4][a>>24]
         ^crc_tab[3][b&0xff]^crc_tab[2][(b>>8)&0xff]^crc_tab[1][(b>>16)&0xff]^crc_tab[0][b>>24];
        p+=8;n-=8;
    }
    while(n--)c=crc_tab[0][(c^*p++)&0xff]^(c>>8);
    return ~c;
}
static void video_write(u32 a,u32 word,u32 mask)
{
    u32 r=a&~0x4001u;                                         /* 8001xx es un espejo de 8041xx */
    if(r>=0x800100&&r<0x800180){
        u16 *reg=(r<0x800140?cps_a:cps_b)+((r&0x3f)>>1);
        *reg=(u16)((*reg&~mask)|(word&mask));
        if(r==0x80010a)bc_palette_copy(&video,GFX,cps_a[0x0a/2],cps_b[0x30/2]);
    }
}
static u32 be32h(const u8 *p){return (u32)p[0]<<24|(u32)p[1]<<16|(u32)p[2]<<8|p[3];}
/* pics.bin de tools/mame/pictures.lua: imágenes con sus píxeles ("PIC2"; "PICT" es el formato de antes, sin prev). */
static void pics_open(const char *path)
{
    u8 h[24];long long at=0;unsigned n=0,size=0;
    pic_file=fopen(path,"rb");if(!pic_file){fprintf(stderr,"no puedo abrir las imagenes %s\n",path);exit(2);}
    for(;;){
        unsigned head;
        _fseeki64(pic_file,at,SEEK_SET);if(fread(h,1,24,pic_file)!=24)break;
        head=!memcmp(h,"PIC2",4)?24:!memcmp(h,"PICT",4)?20:0;
        if(!head||be32h(h+head-8)!=BC_PIC_W||be32h(h+head-4)!=BC_PIC_H){fprintf(stderr,"%s no es de tools/mame/pictures.lua\n",path);exit(2);}
        if(n==size){size=size?size*2:1024;pix_list=realloc(pix_list,size*sizeof *pix_list);if(!pix_list)exit(2);}
        memset(&pix_list[n],0,sizeof *pix_list);
        pix_list[n].frame=be32h(h+4);pix_list[n].irq=be32h(h+8);pix_list[n].prev=head==24?be32h(h+12):pix_list[n].irq-1;
        pix_list[n].at=at+head;n++;at+=head+BC_PIC_W*BC_PIC_H*4;
    }
    pix_count=n;
}
/* crcs.bin de tools/mame/pictures.lua: fotograma, interrupciones, interrupciones del anterior y suma, de todos. */
static void crcs_open(const char *path)
{
    FILE *f=fopen(path,"rb");u8 h[16];unsigned n=0,size=0;
    if(!f){fprintf(stderr,"no puedo abrir las sumas %s\n",path);exit(2);}
    while(fread(h,1,16,f)==16){
        if(n==size){size=size?size*2:65536;crc_list=realloc(crc_list,size*sizeof *crc_list);if(!crc_list)exit(2);}
        memset(&crc_list[n],0,sizeof *crc_list);
        crc_list[n].frame=be32h(h);crc_list[n].irq=be32h(h+4);crc_list[n].prev=be32h(h+8);crc_list[n].crc=be32h(h+12);
        crc_list[n].has_crc=1;crc_list[n].at=-1;n++;
    }
    fclose(f);crc_count=n;
}
/* Con sumas, la lista es la de todos los fotogramas y los píxeles guardados se cuelgan del suyo. */
static void pics_ready(void)
{
    unsigned i,j;
    if(crc_count){
        pics=crc_list;pic_total=crc_count;
        for(i=j=0;i<pix_count;i++){
            while(j<crc_count&&crc_list[j].frame<pix_list[i].frame)j++;
            if(j<crc_count&&crc_list[j].frame==pix_list[i].frame)crc_list[j].at=pix_list[i].at;
        }
    }else{pics=pix_list;pic_total=pix_count;}
    for(i=0;i<PIC_RING;i++)pic_idx[i]=malloc(BC_PIC_W*BC_PIC_H*sizeof(u16));
    pic_argb=malloc(BC_PIC_W*BC_PIC_H*4);pic_mame=malloc(BC_PIC_W*BC_PIC_H*4);
    crc_init();
}
static void ppm(const char *folder,u32 frame,const char *who,const u32 *argb)
{
    char path[600];FILE *f;unsigned i;
    snprintf(path,sizeof path,"%s/f%06u-%s.ppm",folder,frame,who);f=fopen(path,"wb");
    if(!f)return;
    fprintf(f,"P6\n%d %d\n255\n",BC_PIC_W,BC_PIC_H);
    for(i=0;i<BC_PIC_W*BC_PIC_H;i++){u8 c[3];c[0]=(u8)(argb[i]>>16);c[1]=(u8)(argb[i]>>8);c[2]=(u8)argb[i];fwrite(c,1,3,f);}
    fclose(f);
}
static void pic_compare(unsigned n)
{
    static u32 colour[0xc00];
    Pic *p=&pics[n];const u16 *idx=pic_idx[n%PIC_RING];
    unsigned i,bad=0,x0=BC_PIC_W,x1=0,y0=BC_PIC_H,y1=0;int crc_differs=0,have_pixels=0;
    /* Como los da MAME: 0xAARRGGBB con alfa 255 (en el archivo, azul, verde, rojo, alfa). */
    for(i=0;i<0xc00;i++){u8 c[3];bc_colour(video.palette[i],c);colour[i]=0xff000000u|(u32)c[0]<<16|(u32)c[1]<<8|c[2];}
    for(i=0;i<BC_PIC_W*BC_PIC_H;i++)pic_argb[i]=idx[i]==BC_PIC_BLACK?0xff000000u:colour[idx[i]];
    if(p->has_crc){crc_compared++;if(crc32_buf((const u8*)pic_argb,BC_PIC_W*BC_PIC_H*4)!=p->crc){crc_differs=1;crc_bad++;}}
    if(p->at>=0){
        _fseeki64(pic_file,p->at,SEEK_SET);
        if(fread(pic_mame,4,BC_PIC_W*BC_PIC_H,pic_file)==BC_PIC_W*BC_PIC_H){
            have_pixels=1;pic_compared++;
            for(i=0;i<BC_PIC_W*BC_PIC_H;i++)if(pic_mame[i]!=pic_argb[i]){
                unsigned x=i%BC_PIC_W,y=i/BC_PIC_W;bad++;
                if(x<x0)x0=x;if(x>x1)x1=x;if(y<y0)y0=y;if(y>y1)y1=y;
            }
            /* La suma anotada tiene que ser la de los píxeles guardados: si no, la suma de aquí no es la de MAME. */
            if(p->has_crc&&crc32_buf((const u8*)pic_mame,BC_PIC_W*BC_PIC_H*4)!=p->crc)crc_incoherent++;
        }
    }
    if(!p->has_crc&&!have_pixels){pic_skipped++;return;}
    if(pic_dump)ppm(pic_dump,p->frame,"pc",pic_argb);
    if(bad||crc_differs){
        pic_bad++;pic_bad_pixels+=bad;
        if(pic_bad<=40){
            if(have_pixels)fprintf(stderr,"imagen distinta: fotograma %u, interrupcion %u: %u pixeles (x %u-%u, y %u-%u)\n",p->frame,p->irq,bad,x0,x1,y0,y1);
            else fprintf(stderr,"imagen distinta por la suma: fotograma %u, interrupcion %u (sin pixeles guardados)\n",p->frame,p->irq);
        }
        if(pic_out&&pic_saved<12){ppm(pic_out,p->frame,"pc",pic_argb);if(have_pixels)ppm(pic_out,p->frame,"mame",pic_mame);pic_saved++;}
    }
}
/* En cada interrupción aceptada, con la memoria ya igual a la de MAME y antes de que corra su rutina. */
static void video_irq(void)
{
    u32 k=irqs_taken;const u8 *shown=OBJ[obj_bank?1:0];unsigned n;
    if(!pic_latch)bc_objects_latch(&video,shown,OBJOUT);
    /* Se dibujan las imágenes cuya interrupción de dibujo es esta (irq - pic_a). */
    while(pic_render<pic_total&&pics[pic_render].irq<k+(u32)pic_a)pic_render++;
    for(n=pic_render;n<pic_total&&pics[n].irq==k+(u32)pic_a&&n-pic_cmp<PIC_RING;n++){
        if(pics[n].irq-pics[n].prev!=1)continue;              /* dibujada en un borrado sin interrupción propia */
        if(pics[n].frame==pic_patch_frame){
            /* La instrucción que acababa de escribir esa palabra estaba a medias cuando la placa dibujó. */
            u8 keep[2];memcpy(keep,GFX+pic_patch_at,2);GFX[pic_patch_at]=(u8)(pic_patch_word>>8);GFX[pic_patch_at+1]=(u8)pic_patch_word;
            bc_picture_indices(&video,GFX,cps_a,cps_b,OBJOUT,pic_idx[n%PIC_RING]);memcpy(GFX+pic_patch_at,keep,2);pic_patched++;
        }else
        bc_picture_indices(&video,GFX,cps_a,cps_b,OBJOUT,pic_idx[n%PIC_RING]);
        pics[n].state=1;
    }
    pic_render=n;
    /* Se comparan las imágenes cuya interrupción de paleta es esta (irq - pic_b). */
    while(pic_cmp<pic_total&&pics[pic_cmp].irq<=k+(u32)pic_b){
        if(pics[pic_cmp].irq==k+(u32)pic_b&&pics[pic_cmp].state==1)pic_compare(pic_cmp);
        else if(pics[pic_cmp].irq-pics[pic_cmp].prev!=1)pic_irregular++;
        else pic_skipped++;
        pics[pic_cmp].state=2;pic_cmp++;
    }
    if(video_log){
        BcObjectStats s;int lo=0,hi=0;unsigned y,other=((unsigned)cps_a[0x08/2]<<8)&0x3f800u;
        bc_objects_stats(&video,OBJOUT,&s);
        if(cps_a[0x22/2]&1)for(y=0;y<BC_PIC_H;y++){
            unsigned at=other+((y+16+cps_a[0x20/2])&0x3ff)*2;int v=at+1<0x30000u?(s16)(GFX[at]<<8|GFX[at+1]):0;
            if(!y||v<lo)lo=v;if(!y||v>hi)hi=v;
        }
        fprintf(video_log,"%u %04x %04x %04x %04x %04x %u %u %u %u %02x %d %d\n",k,cps_b[0x26/2],cps_a[0x22/2],video.pri_ctrl,
            (unsigned)(OBJOUT[8]<<8|OBJOUT[9]),(unsigned)(OBJOUT[10]<<8|OBJOUT[11]),s.objects,s.tiles,s.visible,s.visible352,s.priorities,lo,hi);
    }
    if(pic_latch)bc_objects_latch(&video,shown,OBJOUT);
}
static void video_summary(void)
{
    if(!gfx_rom)return;
    /* fotogramas_de_mame: los de la lista (todos, si hay sumas). sumas_*: comparación por CRC-32 de la imagen entera.
     * imagenes_*: comparación píxel a píxel de las que se guardaron. sin_interrupcion_propia: dibujadas en un borrado
     * vertical en el que el juego no tomó la interrupción (no se pueden comparar). sin_comparar: el resto (las del
     * principio, anteriores a la primera interrupción, y las que quedan tras el final de la captura). */
    printf(",\"fotogramas_de_mame\":%u,\"sumas_comparadas\":%u,\"sumas_distintas\":%u,\"sumas_incoherentes\":%u,"
        "\"imagenes_guardadas\":%u,\"imagenes_comparadas\":%u,\"imagenes_distintas\":%u,\"pixeles_distintos\":%llu,"
        "\"sin_interrupcion_propia\":%u,\"sin_comparar\":%u,"
        "\"imagen_de\":%d,\"paleta_de\":%d,\"objetos_del_borrado_anterior\":%d,\"control_de_capas_raro\":%u,\"pantalla_girada\":%u,\"paleta_fuera_de_la_ram\":%u,"
        "\"imagenes_con_palabra_cambiada\":%u",
        pic_total,crc_compared,crc_bad,crc_incoherent,pix_count,pic_compared,pic_bad,pic_bad_pixels,pic_irregular,pic_skipped+(pic_total-pic_cmp),
        pic_a,pic_b,pic_latch,video.odd_layer_control,video.flip_screen,video.palette_out_of_ram,pic_patched);
}
static void bank(u32 a,u32 v,u32 mask){if((a&~1u)==0x8040e0&&(mask&0xff))obj_bank=v&1;}
/* ---- censo de accesos a la placa por instrucción (--io-sites) ----
 * Para la capa de Saturn: allí solo los accesos por dirección fija pasan por el modelo de la placa; los que van por
 * un registro de direcciones tocan la memoria sin más. Aquí se anota qué instrucción hace cada uno. La dirección se
 * guarda exacta en los registros (80xxxx) y en los extremos de la RAM de sonido; el resto, por zonas. */
#define SITES 16384
static struct{u32 pc,address;u8 kind,bytes,fixed;unsigned long long count;}site[SITES];static unsigned site_count;static const char *sites_path;
static int abs_site;                       /* el acceso en curso viene de una dirección fija (bc_abs_*) */
static u32 site_class(u32 a)
{
    u32 page=a>>16;
    if(page==0x80)return a&~1u;
    if(page==0x61)return a<0x618020u||a>=0x619ff0u?a&~1u:a<0x619000u?0x618020u:0x619000u;
    if(page==0x70)return a<0x702000u?0x700000u:a<0x70a000u?0x708000u:0x70a000u;
    return page<<16;
}
static void site_note(u32 a,int kind,int bytes)
{
    u32 pc=trace[(trace_at-1)%TRACE],address=site_class(a),h;
    if(!sites_path)return;
    for(h=(pc*2654435761u+address*40503u+(u32)kind*7u+(u32)bytes+(u32)abs_site*131u)%SITES;;h=(h+1)%SITES){
        if(!site[h].count){
            if(site_count>=SITES-1)fail("censo de accesos a la placa lleno",pc);
            site[h].pc=pc;site[h].address=address;site[h].kind=(u8)kind;site[h].bytes=(u8)bytes;site[h].fixed=(u8)abs_site;site[h].count=1;site_count++;return;
        }
        if(site[h].pc==pc&&site[h].address==address&&site[h].kind==kind&&site[h].bytes==bytes&&site[h].fixed==abs_site){site[h].count++;return;}
    }
}
static void sites_write(void)
{
    FILE *f;unsigned i;
    if(!sites_path)return;
    f=fopen(sites_path,"w");if(!f)return;
    for(i=0;i<SITES;i++)if(site[i].count)fprintf(f,"%06x %06x %c %u %llu %s\n",site[i].pc,site[i].address,site[i].kind,site[i].bytes,site[i].count,site[i].fixed?"fija":"registro");
    fclose(f);
}
/* ---- por qué vista se lee cada byte del ROM (--rom-census) ----
 * El código traducido y el intérprete avisan aquí de cada lectura del ROM (tools/build_host.py, IO_HOOK): clase 0,
 * como dato (vista de datos); clase 1, relativa a PC (vista de código); clase 2, palabra de instrucción que lee
 * el intérprete (vista de código, o los tramos de runtime/bc_fix.h donde la imagen única lleva datos: --code-fix).
 * Saturn lleva una sola imagen: con este censo se decide qué vista pone en cada byte (tools/saturn_image.py). */
#include "bc_fix.h"
u8 *rom_watch;static const char *rom_census_path;
int gfx_watch;void gfx_written(u32 a,u32 n){(void)a;(void)n;}      /* solo lo usa la ejecución libre (bc_free.c) */
void rom_read(u32 a,u32 n,u32 kind){u32 i;for(i=0;i<n;i++)rom_watch[(a+i)&0x3fffffu]|=(u8)(1u<<kind);}
static void rom_census_write(void)
{
    FILE *f;
    if(!rom_census_path)return;
    f=fopen(rom_census_path,"wb");if(!f)return;
    fwrite(rom_watch,1,0x400000,f);fclose(f);
}
/* ---- el modelo de la placa a la sombra (--board) ----
 * runtime/bc_board.h es lo que tendrá Saturn en lugar del registro de MAME. Aquí recibe cada escritura que hace el
 * programa y, en cada lectura, tiene que dar lo mismo que dio MAME. Las entradas (mandos, monedas) se toman de la
 * propia lectura de MAME: son lo de fuera. Lo que se comprueba es lo que la placa pone de su parte: la salida de la
 * EEPROM, la RAM de sonido, los valores fijos y el reparto de los dos bancos de objetos.
 * Esperas de la EEPROM: en MAME borrar o escribir tarda 1 o 2 ms y el juego mira la salida hasta que acaba; el
 * modelo acaba al instante, así que durante esa espera MAME da 0 y el modelo 1. Se cuentan aparte. */
#define BC_BOARD_UNKNOWN(b,a,write) board_unknown(a,write)
static void board_unknown(u32 a,int write);
#include "bc_board.h"
static BcBoard board;static int board_on;static u8 b_io[0x200],b_q[0x2000],b_obj[2][0x2000],b_out[16];
static unsigned long long board_reads,board_bad,board_busy;static unsigned board_mem_bad,board_unknowns;
static struct{u32 a,model,mame,mask,irq,pc;}board_note[12];
static void board_unknown(u32 a,int write){if(board_unknowns++<8)fprintf(stderr,"placa: %s en una direccion que el modelo no tiene: %06x (pc %06x, interrupcion %u)\n",write?"escritura":"lectura",a,trace[(trace_at-1)%TRACE],irqs_taken);}
static void board_read(u32 a,u32 mask,u32 mame)
{
    u32 got;
    if(!board_on)return;
    a&=~1u;
    if(a==0x804000u)board.in0=(u16)((board.in0&~mask)|(mame&mask));
    else if(a==0x804010u)board.in1=(u16)((board.in1&~mask)|(mame&mask));
    else if(a==0x804020u){
        board.in2=(u16)((board.in2&~(mask&~1u))|(mame&mask&~1u));
        /* La espera tras una escritura o un borrado dura lo que duró en MAME: hasta que su salida da 1. */
        if((mask&1)&&board.ee.busy&&board.ee.state==BC_EE_START){if(mame&1)board.ee.busy=0;else board_busy++;}
    }
    got=bc_board_read16(&board,a);board_reads++;
    if(!((got^mame)&mask))return;
    if(board_bad<12){board_note[board_bad].a=a;board_note[board_bad].model=got;board_note[board_bad].mame=mame;board_note[board_bad].mask=mask;board_note[board_bad].irq=irqs_taken;board_note[board_bad].pc=trace[(trace_at-1)%TRACE];}
    board_bad++;
}
/* Sumas por interrupción, las mismas que apunta la ejecución libre (runtime/bc_machine.h, M_LOG_VIDEO). */
static const char *sums_path;static u32 *sum_video,*sum_sound;static unsigned sum_room;
static u32 frame_sum(const u8 *p,u32 bytes,u32 h){u32 i;for(i=0;i<bytes;i+=4)h=(h^be32p(p+i))*16777619u;return h;}
static void sums_note(void)
{
    if(!sums_path)return;
    if(irqs_taken>=sum_room){
        unsigned room=sum_room?sum_room*2:65536;
        sum_video=realloc(sum_video,room*sizeof *sum_video);sum_sound=realloc(sum_sound,room*sizeof *sum_sound);
        if(!sum_video||!sum_sound)fail("sin memoria para las sumas",0);
        memset(sum_sound+sum_room,0,(room-sum_room)*sizeof *sum_sound);sum_room=room;
    }
    sum_video[irqs_taken]=frame_sum(OBJ[1],0x2000,frame_sum(OBJ[0],0x2000,frame_sum(GFX,0x30000,2166136261u)));
}
static void sums_write(void)
{
    FILE *f;unsigned i;u8 b[8];
    if(!sums_path)return;
    f=fopen(sums_path,"wb");if(!f)return;
    for(i=0;i<irqs_taken&&i<sum_room;i++){
        b[0]=(u8)(sum_video[i]>>24);b[1]=(u8)(sum_video[i]>>16);b[2]=(u8)(sum_video[i]>>8);b[3]=(u8)sum_video[i];
        b[4]=(u8)(sum_sound[i]>>24);b[5]=(u8)(sum_sound[i]>>16);b[6]=(u8)(sum_sound[i]>>8);b[7]=(u8)sum_sound[i];
        fwrite(b,1,8,f);
    }
    fclose(f);
}
static void board_irq(void)
{
    sums_note();
    if(!board_on)return;
    if(memcmp(b_obj[0],OBJ[0],0x2000)||memcmp(b_obj[1],OBJ[1],0x2000)||memcmp(b_out,OBJOUT,12)||board.bank!=obj_bank)board_mem_bad++;
}
static void board_summary(void)
{
    unsigned i;
    if(!board_on)return;
    for(i=0;i<board_bad&&i<12;i++)fprintf(stderr,"placa: %06x (mascara %x) el modelo da %04x y MAME %04x; interrupcion %u, pc %06x\n",board_note[i].a,board_note[i].mask,board_note[i].model,board_note[i].mame,board_note[i].irq,board_note[i].pc);
    printf(",\"placa_lecturas\":%llu,\"placa_distintas\":%llu,\"placa_esperas_de_la_eeprom\":%llu,\"placa_objetos_distintos\":%u,"
        "\"placa_accesos_desconocidos\":%u,\"eeprom_lecturas\":%u,\"eeprom_escrituras\":%u,\"eeprom_borrados\":%u",
        board_reads,board_bad,board_busy,board_mem_bad,board_unknowns,board.ee.reads,board.ee.writes,board.ee.erases);
}
u32 IOR8(u32 a){u8 *p;IoEntry *e;a&=0xffffff;site_note(a,'r',1);if((p=model(a,0)))return *p;e=io_take('r',a,(a&1)?0xff:0xff00);board_read(a,(a&1)?0xff:0xff00,e->data);return (a&1)?e->data&0xff:(e->data>>8)&0xff;}
u32 IOR16(u32 a){u8 *p;IoEntry *e;a&=0xffffff;site_note(a,'r',2);if((p=model(a,0)))return (u32)p[0]<<8|p[1];e=io_take('r',a,0xffff);board_read(a,0xffff,e->data);return e->data&0xffff;}
u32 IOR32(u32 a){u32 h=IOR16(a);return h<<16|IOR16(a+2);}
void IOW8(u32 a,u32 v){u8 *p;IoEntry *e;u32 m;a&=0xffffff;v&=0xff;site_note(a,'w',1);if(board_on&&(a>>16)!=0x66)bc_board_write(&board,a,v,1);
    if(sums_path&&board_on&&a==0x61801fu&&!v&&irqs_taken<sum_room)sum_sound[irqs_taken]=frame_sum(b_q,0x20,2166136261u);   /* paquete de sonido entregado */if((p=model(a,1))){*p=(u8)v;return;}if(++io_writes==flip_write)v^=1;m=(a&1)?0xff:0xff00;e=io_take('w',a,m);if((e->data^(v<<8|v))&m)io_value(a,v,e);bank(a,v,m);video_write(a,v<<8|v,m);}
void IOW16(u32 a,u32 v){u8 *p;IoEntry *e;a&=0xffffff;v&=0xffff;site_note(a,'w',2);if(board_on&&(a>>16)!=0x66)bc_board_write(&board,a,v,2);if((p=model(a,1))){p[0]=(u8)(v>>8);p[1]=(u8)v;return;}if(++io_writes==flip_write)v^=1;e=io_take('w',a,0xffff);if(e->data!=v)io_value(a,v,e);bank(a,v,0xffff);video_write(a,v,0xffff);}
void IOW32(u32 a,u32 v){IOW16(a,v>>16);IOW16(a+2,v);}
/* Accesos por dirección fija (y todos los del intérprete): los marca tools/build_host.py. Aquí solo se anota. */
u32 bc_abs_r8(u32 a){u32 v;abs_site=1;v=IOR8(a);abs_site=0;return v;}
u32 bc_abs_r16(u32 a){u32 v;abs_site=1;v=IOR16(a);abs_site=0;return v;}
u32 bc_abs_r32(u32 a){u32 v;abs_site=1;v=IOR32(a);abs_site=0;return v;}
void bc_abs_w8(u32 a,u32 v){abs_site=1;IOW8(a,v);abs_site=0;}
void bc_abs_w16(u32 a,u32 v){abs_site=1;IOW16(a,v);abs_site=0;}
void bc_abs_w32(u32 a,u32 v){abs_site=1;IOW32(a,v);abs_site=0;}

/* ---- vigilancia de bytes (--watch): qué instrucción los cambia ---- */
static struct{u32 address;u8 *at;u8 was;}watch[16];static unsigned watch_count,watch_from;
static void watch_scan(u32 next)
{
    unsigned i;
    if(irqs_taken<watch_from)return;
    for(i=0;i<watch_count;i++)if(*watch[i].at!=watch[i].was){
        fprintf(stderr,"vigilancia: %06x pasa de %02x a %02x; interrupcion %u, tras la instruccion %06x (ahora %06x)%s\n",watch[i].address,watch[i].was,*watch[i].at,irqs_taken,trace[(trace_at-2)%TRACE],next,in_irq?" [en la interrupcion]":"");
        watch[i].was=*watch[i].at;
    }
}

/* ---- interrupción ---- */
/* MAME da el PC interrumpido y los registros, pero no el ciclo. Un bucle puede pasar por el mismo PC con los
 * mismos registros muchas veces, así que un candidato solo se acepta si el registro de entrada y salida está en
 * la marca de la interrupción y la memoria es igual a la de MAME. Una traducción incorrecta se ve entonces como
 * "ninguna interrupcion coincide". */
static void take_irq(u32 pc)
{
    int user=!(SR&0x2000);u32 old=SR,old_a7=cpu.a[7],frame;Cpu saved=cpu;u8 under[6],host_ccr,mame_ccr;IoEntry *e=io_peek();
    if(!e||e->kind!='V'){io_rejects++;frame_io_rejects++;return;}
    frame=(user?ssp:cpu.a[7])-6;memcpy(under,RAMB+(frame&0xffff),6);
    w16(frame,(SR&0xff00)|ccr());w32(frame+2,pc);
    /* El byte de banderas del marco se anota y se deja como el de MAME: no decide si el candidato vale. */
    host_ccr=RAMB[(frame+1)&0xffff];mame_ccr=gold[(frame+1)&0xffff];RAMB[(frame+1)&0xffff]=mame_ccr;
    candidates++;
    if(compare()){frame_rejects++;memcpy(RAMB+(frame&0xffff),under,6);return;}
    io_have=0;io_consumed++;best_bad=~0u;frame_rejects=frame_io_rejects=0;
    progress();
    irq_where[native_point][pass_ran>3?3:pass_ran][pass_idle>0]++;pass_ran=pass_idle=0;
    board_irq();
    if(gfx_rom)video_irq();
    if(native_point)flag_native++;
    else{flag_checked++;if(flag_checked==flip_flags)host_ccr^=1;if(host_ccr!=mame_ccr){if(flag_bad<24){flag_note[flag_bad].irq=irqs_taken;flag_note[flag_bad].pc=pc;flag_note[flag_bad].host=host_ccr;flag_note[flag_bad].mame=mame_ccr;}flag_bad++;}}
    if(user)usp=cpu.a[7];
    cpu.a[7]=frame;
    if(irqs_taken>=log_from)fprintf(stderr,"interrupcion %u pc %06x +%llu instrucciones tarea %d%s\n",irqs_taken,pc,icount-irq_icount,cur_slot,native_point?" (nucleo)":"");
    SR=0x2200;in_irq=1;f_be8();in_irq=0;
    trace[trace_at++%TRACE]=pc;                              /* la instrucción interrumpida sigue desde aquí */
    cpu.a[7]+=6;SR=old;
    if(user){ssp=cpu.a[7];cpu.a[7]=usp;}
    if(cpu.a[7]!=old_a7)fail("el manejador de la interrupcion ha movido la pila",cpu.a[7]);
    cpu.ccz=saved.ccz;cpu.ccn=saved.ccn;cpu.ccc=saved.ccc;cpu.ccv=saved.ccv;cpu.ccx=saved.ccx;
    irqs_taken++;irq_icount=icount;
    if(irqs_taken==poke_irq){*poke_ptr^=(u8)poke_value;fprintf(stderr,"prueba del comparador: %06x cambia a %02x tras la interrupcion %u\n",poke_address,*poke_ptr,irqs_taken-1);}
    golden_next();
    if(!g_valid||irqs_taken>=max_irqs){
        /* La memoria ha sido igual en todas; las banderas de las interrupciones tomadas en código traducido también cuentan. */
        if(flag_bad){summary("memoria igual, banderas distintas en alguna interrupcion");exit(2);}
        summary("pasa");exit(0);
    }
}
/* Qué interrupción espera MAME y qué pasó con los candidatos: se imprime en cualquier parada. */
static void irq_context(void)
{
    unsigned i;IoEntry *e=io_have?&io_cur:0;
    if(!g_valid)return;
    fprintf(stderr,"  siguiente interrupcion de MAME: la %u, en pc %06x; candidatos con PC y registros iguales: %u rechazados por la memoria, %u porque a MAME le quedaba entrada y salida antes\n",g_irq,irq_pc,frame_rejects,frame_io_rejects);
    if(e)fprintf(stderr,"  siguiente en el registro de E/S: %s %06x\n",io_verb(e->kind),e->offset);
    if(best_bad!=~0u)fprintf(stderr,"%s",best_report);
    if(near_diff<99){fprintf(stderr,"  PC igual mas cercano (%u registros distintos, %llu instrucciones tras la interrupcion)\n  traducido d:",near_diff,near_at);for(i=0;i<8;i++)fprintf(stderr," %08x",near_cpu.d[i]);fprintf(stderr,"\n  traducido a:");for(i=0;i<8;i++)fprintf(stderr," %08x",near_cpu.a[i]);fprintf(stderr,"\n");}
    fprintf(stderr,"  MAME d:");for(i=0;i<8;i++)fprintf(stderr," %08x",g_regs[1+i]);
    fprintf(stderr,"\n  MAME a:");for(i=0;i<8;i++)fprintf(stderr," %08x",g_regs[9+i]);fprintf(stderr,"  sr %04x\n",g_regs[17]);
}
static void no_match(void)
{
    mismatch_frames++;
    fail("ninguna interrupcion coincide; MAME la esperaba en pc",irq_pc);
}
/* Pila nativa de cada tarea (índice 16: arranque y planificador). El código traducido guarda las cadenas de
 * llamadas del 68000 en la pila de C; si una tarea la hace crecer sin parar, aquí se ve antes de agotarla. En
 * Saturn cada tarea tendrá una pila nativa pequeña, así que el máximo importa (aquí en bytes de x86-64). */
static void check(u32 a)
{
    unsigned i,diff=0;char probe;int s=cur_slot>=0?cur_slot:16;size_t depth=(size_t)(stack_top[s]-&probe);
    trace[trace_at++%TRACE]=a;icount++;
    if(depth>stack_peak[s]){stack_peak[s]=depth;if(depth>stack_limit)fail("la pila nativa crece sin parar; tarea (16 = planificador)",(u32)s);}
    if(a<0x400000u)covered[a>>1]=1;
    if(watch_count)watch_scan(a);
    if(icount-irq_icount>watchdog)no_match();
    if(a!=irq_pc||in_irq||(SR&0x700)>=0x200)return;
    for(i=0;i<8;i++)diff+=cpu.d[i]!=g_regs[1+i];
    for(i=0;i<8;i++)diff+=cpu.a[i]!=g_regs[9+i];
    diff+=(SR&0xff00)!=(g_regs[17]&0xff00);
    if(diff){if(diff<near_diff){near_diff=diff;near_cpu=cpu;near_at=icount-irq_icount;}return;}
    near_diff=99;take_irq(a);
}
void irq_check(u32 a){native_point=0;check(a);}             /* código traducido: P(a) */
static void k_check(u32 a){native_point=1;if(a==0x11be)catchups++;check(a);}        /* planificador nativo: K(pc) */

/* ---- regla general de retorno (ver translator/kernel_abi.py) ---- */
/* El RTS de la rutina llamada no ha seguido después de la llamada. 1: quien llama tiene que volver también. */
static u32 unwinding;
int lift_ret(u32 call_sp,u32 next)
{
    while(lift_return_pc!=next){
        u32 sp=R->a[7];
        if(sp==call_sp+4u){ret_unwind++;unwinding=0;return 1;}                      /* soltó su retorno y volvió a quien nos llamó */
        if(sp-call_sp<0x80000000u&&sp!=call_sp){ret_unwind++;unwinding=1;return 1;}    /* soltó más de un nivel */
        if(sp==call_sp){ret_tail++;f_dispatch_ret(lift_return_pc);return 1;}        /* cambió su dirección de retorno */
        ret_pushed++;f_dispatch_ret(lift_return_pc);                                /* apiló una continuación */
    }
    return 0;
}

/* ---- planificador nativo (fuente compartida) ---- */
static void *kernel_fiber,*fiber[16];
static void k_task_main(int slot);
static void CALLBACK task_main(void *p){char mark;int slot=(int)(INT_PTR)p;stack_top[slot]=&mark;k_task_main(slot);}
static void co_create(int slot)
{
    fiber[slot]=CreateFiberEx(1<<16,8<<20,0,task_main,(void *)(INT_PTR)slot);
    if(!fiber[slot])fail("CreateFiber",0);
}
#define K(pc) k_check(pc)
#define K_FAIL(text,value) fail(text,value)
#define K_OP32(a) ((rom_watch?rom_read((a)&0x3fffffu,4,1):(void)0),be32p(OPB+((a)&0x3fffffu)))
#define K_W16SR(a,word) w16(a,word)
#define K_COPY16SR(to,from) w16(to,r16(from))
#define K_FLAGS_SAVE()
#define K_FLAGS_BACK()
#define K_CO_CREATE(slot) co_create(slot)
#define K_CO_ENTER(slot) (phase="tarea",SwitchToFiber(fiber[slot]),phase="nucleo")
#define K_CO_LEAVE() SwitchToFiber(kernel_fiber)
#define K_CO_DELETE(slot) (DeleteFiber(fiber[slot]),fiber[slot]=0)
#define K_COLD(slot,pc) (cold_resumes++,fprintf(stderr,"reanudacion en frio: tarea %d pc %06x (interrupcion %u)\n",slot,pc,irqs_taken))
#define K_TOP_RETURN() (top_returns++)
#define K_KERNEL_BEGIN() do{kernel_begins++;kernel_fiber=GetCurrentFiber();phase="nucleo";}while(0)
#define K_PASS(work) ((work)?pass_ran++:pass_idle++)
#define K_WINDOW(pc)
#define K_IRQ_HOOK()
#define K_SEEN(n) (k_seen[n]++)
#include "bc_kernel_body.h"

/* ---- memoria protegida: un acceso a una página sin mapear o una escritura en el ROM paran con aviso ---- */
static LONG CALLBACK on_fault(EXCEPTION_POINTERS *x)
{
    DWORD code=x->ExceptionRecord->ExceptionCode;
    if(code==EXCEPTION_ACCESS_VIOLATION){
        ULONG_PTR at=x->ExceptionRecord->ExceptionInformation[1];int write=x->ExceptionRecord->ExceptionInformation[0]==1;
        if(at>=(ULONG_PTR)JUNK&&at<(ULONG_PTR)JUNK+0x10000)fprintf(stderr,"%s de memoria sin mapear (desplazamiento %04x dentro de la pagina)\n",write?"escritura":"lectura",(unsigned)(at-(ULONG_PTR)JUNK));
        else if(at>=(ULONG_PTR)ROM&&at<(ULONG_PTR)ROM+0x400000)fprintf(stderr,"escritura en el ROM, direccion %06x\n",(unsigned)(at-(ULONG_PTR)ROM));
        else fprintf(stderr,"fallo de memoria del propio comprobador en %p\n",(void *)at);
        fail("fallo de memoria; ultima instruccion",trace[(trace_at-1)%TRACE]);
    }
    if(code==EXCEPTION_STACK_OVERFLOW){fprintf(stderr,"PARADA: pila nativa agotada; ultima instruccion %06x, interrupcion %u\n",trace[(trace_at-1)%TRACE],irqs_taken);ExitProcess(2);}
    return EXCEPTION_CONTINUE_SEARCH;
}
/* --rom-poke DIR=PALABRA: la misma palabra que la captura cambió en MAME (otra región), en la vista de datos. */
static struct{u32 address,word;}rom_poke[16];static unsigned rom_pokes;
static u8 *image(const char *path,const char *what,int data_view)
{
    FILE *f=fopen(path,"rb");u8 *p=VirtualAlloc(0,0x400000,MEM_RESERVE|MEM_COMMIT,PAGE_READWRITE);DWORD old;unsigned i;
    if(!f||!p){fprintf(stderr,"no puedo leer %s (%s)\n",path,what);exit(2);}
    memset(p,0xff,0x400000);
    if(!fread(p,1,0x400000,f)){fprintf(stderr,"%s vacio\n",path);exit(2);}
    if(data_view)for(i=0;i<rom_pokes;i++){u32 a=rom_poke[i].address&0x3ffffeu;p[a]=(u8)(rom_poke[i].word>>8);p[a+1]=(u8)rom_poke[i].word;fprintf(stderr,"palabra cambiada en la vista de datos: %06x=%04x\n",a,rom_poke[i].word&0xffff);}
    fclose(f);VirtualProtect(p,0x400000,PAGE_READONLY,&old);
    return p;
}
int main(int argc,char **argv)
{
    int i;const char *program=0,*opcodes=0,*gold_path=0,*io_path=0;char mark;u32 reset_sp=0,reset_pc=0;int have_vectors=0;
    stack_top[16]=&mark;
    for(i=1;i<argc;i++){
        if(!strcmp(argv[i],"--program")&&i+1<argc)program=argv[++i];
        else if(!strcmp(argv[i],"--opcodes")&&i+1<argc)opcodes=argv[++i];
        else if(!strcmp(argv[i],"--golden")&&i+1<argc)gold_path=argv[++i];
        else if(!strcmp(argv[i],"--io")&&i+1<argc)io_path=argv[++i];
        else if(!strcmp(argv[i],"--max")&&i+1<argc)max_irqs=(unsigned)atoi(argv[++i]);
        else if(!strcmp(argv[i],"--trace")&&i+1<argc)trace_show=(unsigned)atoi(argv[++i]);
        else if(!strcmp(argv[i],"--log-from")&&i+1<argc)log_from=(unsigned)atoi(argv[++i]);
        else if(!strcmp(argv[i],"--cover")&&i+1<argc)cover_path=argv[++i];
        else if(!strcmp(argv[i],"--watchdog")&&i+1<argc)watchdog=strtoull(argv[++i],0,0);
        else if(!strcmp(argv[i],"--stack-limit")&&i+1<argc)stack_limit=(size_t)strtoull(argv[++i],0,0);
        else if(!strcmp(argv[i],"--poke")&&i+1<argc){
            unsigned r;
            if(sscanf(argv[++i],"%u:%x:%x",&poke_irq,&poke_address,&poke_value)!=3||!(poke_value&0xff)){fprintf(stderr,"--poke IRQ:DIR:XOR con XOR distinto de cero\n");return 2;}
            for(r=0;r<REGIONS;r++)if(poke_address>=region[r].base&&poke_address-region[r].base<region[r].bytes)poke_ptr=region[r].host+(poke_address-region[r].base);
            if(!poke_ptr){fprintf(stderr,"--poke: %06x no esta en ninguna region comparada\n",poke_address);return 2;}
        }
        else if(!strcmp(argv[i],"--flip-write")&&i+1<argc)flip_write=strtoull(argv[++i],0,0);
        else if(!strcmp(argv[i],"--flip-flags")&&i+1<argc)flip_flags=(unsigned)strtoul(argv[++i],0,0);
        else if(!strcmp(argv[i],"--gfx")&&i+1<argc){
            FILE *f=fopen(argv[++i],"rb");gfx_rom=malloc(0x1000000);
            if(!f||!gfx_rom||fread(gfx_rom,1,0x1000000,f)!=0x1000000){fprintf(stderr,"--gfx: hacen falta los 16 MB de graficos volcados de MAME (tools/picture_run.py --gfx)\n");return 2;}
            fclose(f);video.gfx=gfx_rom;video.gfx_bytes=0x1000000;
        }
        else if(!strcmp(argv[i],"--pics")&&i+1<argc)pics_open(argv[++i]);
        else if(!strcmp(argv[i],"--crcs")&&i+1<argc)crcs_open(argv[++i]);
        else if(!strcmp(argv[i],"--pic-a")&&i+1<argc)pic_a=atoi(argv[++i]);
        else if(!strcmp(argv[i],"--pic-b")&&i+1<argc)pic_b=atoi(argv[++i]);
        else if(!strcmp(argv[i],"--pic-latch")&&i+1<argc)pic_latch=atoi(argv[++i]);
        else if(!strcmp(argv[i],"--pic-out")&&i+1<argc)pic_out=argv[++i];
        else if(!strcmp(argv[i],"--pic-dump")&&i+1<argc)pic_dump=argv[++i];
        else if(!strcmp(argv[i],"--io-sites")&&i+1<argc)sites_path=argv[++i];
        else if(!strcmp(argv[i],"--frame-sums")&&i+1<argc)sums_path=argv[++i];
        else if(!strcmp(argv[i],"--code-fix")&&i+1<argc){
            FILE *f=fopen(argv[++i],"rb");static u8 fix[65536];size_t got=f?fread(fix,1,sizeof fix-4,f):0;
            if(!f||!got){fprintf(stderr,"--code-fix: no puedo leer %s\n",argv[i]);return 2;}
            fclose(f);memset(fix+got,0xff,4);
            if(bc_fix_load(fix)<0){fprintf(stderr,"--code-fix: tramos mal formados\n");return 2;}
        }
        else if(!strcmp(argv[i],"--vectors")&&i+1<argc){if(sscanf(argv[++i],"%x:%x",&reset_sp,&reset_pc)!=2){fprintf(stderr,"--vectors PILA:ENTRADA\n");return 2;}have_vectors=1;}
        else if(!strcmp(argv[i],"--rom-census")&&i+1<argc){rom_census_path=argv[++i];rom_watch=calloc(0x400000,1);if(!rom_watch)return 2;}
        else if(!strcmp(argv[i],"--board")&&i+1<argc){
            static u8 eeprom[128];const char *path=argv[++i];int have=0;
            if(strcmp(path,"-")){FILE *f=fopen(path,"rb");if(!f||fread(eeprom,1,128,f)!=128){fprintf(stderr,"--board: %s no es una EEPROM de 128 bytes\n",path);return 2;}fclose(f);have=1;}
            bc_board_init(&board,b_io,b_q,b_obj[0],b_obj[1],b_out,have?eeprom:0);board.ee.busy_external=1;board_on=1;
        }
        else if(!strcmp(argv[i],"--pic-patch")&&i+1<argc){
            if(sscanf(argv[++i],"%u:%x:%x",&pic_patch_frame,&pic_patch_at,&pic_patch_word)!=3||pic_patch_at<0x900000||pic_patch_at>=0x92ffff||(pic_patch_at&1)){fprintf(stderr,"--pic-patch FOTOGRAMA:DIR:PALABRA, con DIR par en la RAM de video\n");return 2;}
            pic_patch_at-=0x900000;
        }
        else if(!strcmp(argv[i],"--video-log")&&i+1<argc){video_log=fopen(argv[++i],"w");if(!video_log){fprintf(stderr,"--video-log: no puedo escribir\n");return 2;}}
        else if(!strcmp(argv[i],"--rom-poke")&&i+1<argc&&rom_pokes<16){if(sscanf(argv[++i],"%x=%x",&rom_poke[rom_pokes].address,&rom_poke[rom_pokes].word)!=2){fprintf(stderr,"--rom-poke DIR=PALABRA\n");return 2;}rom_pokes++;}
        else if(!strcmp(argv[i],"--mask")&&i+1<argc&&mask_count<32){sscanf(argv[++i],"%x-%x",&masks[mask_count].lo,&masks[mask_count].hi);mask_count++;}
        else if(!strcmp(argv[i],"--watch-from")&&i+1<argc)watch_from=(unsigned)atoi(argv[++i]);
        else if(!strcmp(argv[i],"--watch")&&i+1<argc){
            const char *e=argv[++i];
            while(e&&*e&&watch_count<16){
                u32 a=(u32)strtoul(e,0,16)&0xffffff;u8 *p=(a>>16)==0xff?RAMB+(a&0xffff):(a>=0x900000&&a<0x930000)?GFX+(a-0x900000):0;
                if(!p){fprintf(stderr,"--watch: %06x no es RAM de trabajo ni de video\n",a);return 2;}
                watch[watch_count].address=a;watch[watch_count].at=p;watch[watch_count++].was=*p;
                e=strchr(e,',');if(e)e++;
            }
        }
        else{fprintf(stderr,"uso: bc_host --program P --opcodes O --golden G --io L [--max N] [--mask lo-hi]... [--trace N] [--log-from IRQ] [--cover ARCHIVO] [--watch DIR,.. [--watch-from IRQ]] [--watchdog N] [--poke IRQ:DIR:XOR] [--flip-write N]\n");return 2;}
    }
    if(!program||!opcodes||!gold_path||!io_path){fprintf(stderr,"faltan --program, --opcodes, --golden o --io\n");return 2;}
    if((pix_count||crc_count||video_log)&&!gfx_rom){fprintf(stderr,"--pics, --crcs y --video-log necesitan --gfx\n");return 2;}
    if(gfx_rom)pics_ready();
    covered=calloc(0x200000,1);
    ROM=image(program,"vista de datos",1);OPB=image(opcodes,"vista de codigo",0);
    JUNK=VirtualAlloc(0,0x10000,MEM_RESERVE|MEM_COMMIT,PAGE_NOACCESS);
    if(!covered||!JUNK)return 2;
    AddVectoredExceptionHandler(1,on_fault);
    io_file=fopen(io_path,"r");if(!io_file)fail("no puedo abrir el registro de entrada y salida",0);
    golden_open(gold_path);
    for(i=0;i<256;i++)PAGE[i]=JUNK;
    for(i=0;i<0x40;i++)PAGE[i]=ROM+((size_t)i<<16);
    PAGE[0xff]=RAMB;for(i=0;i<3;i++)PAGE[0x90+i]=GFX+((size_t)i<<16);
    golden_next();if(!g_valid)fail("captura vacia",0);
    if(be32p(ROM+0x68)!=0xbe8)fail("el vector de la interrupcion de video no es BE8",be32p(ROM+0x68));
    if(!ConvertThreadToFiber(0))fail("ConvertThreadToFiber",0);
    /* Los vectores de reset se leen de la vista de código (así lo hace la placa). */
    if(!have_vectors){reset_sp=be32p(OPB);reset_pc=be32p(OPB+4);}
    cpu.a[7]=reset_sp;SR=0x2700;
    f_dispatch(reset_pc);
    fail("el codigo de arranque ha vuelto",0);return 2;
}
