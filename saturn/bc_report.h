/* El informe de una consola (fase 4). Solo con -DBC_REPORT, para un disco de pruebas aparte (tools/report_disc.py): el de jugar no
 * lleva nada de esto.
 *
 * En una consola no hay quien vuelque la memoria, y a qué velocidad va de verdad no lo dice ningún emulador. Este disco se mira solo:
 * antes de empezar mide la memoria y VDP1; después hace siempre lo mismo, la demostración sin que nadie toque nada y una partida de
 * cuatro jugadores cuyos mandos van apuntados en el disco; y acaba enseñando los números en cinco pantallas que se van turnando,
 * para hacerles una foto. Los emuladores enseñan las mismas pantallas: se compara cada número con el suyo.
 *
 *   BC_REPORT=N          la interrupción en la que acaba la demostración, contando desde que se enciende
 *   BC_REPORT_GAME=N     la primera de la partida que se cuenta (después del menú y del reinicio)
 *   BC_REPORT_SUM=0x...  lo que tiene que sumar la memoria del juego al final: lo dice el PC (tools/host/bc_free.c)
 *
 * La partida tiene que ser la misma que en el PC: no hace caso a los mandos ni al idioma de la consola, y ni lee ni escribe en su
 * memoria. Casi todo este código va en el cartucho, que en la RAM alta no sobra sitio; los bucles que se miden caben en la caché.
 *
 * Lo incluye saturn/bc_main.c. */
#if !defined BC_MENU||!defined BC_SOUND||!defined BC_REPORT_GAME||!defined BC_REPORT_SUM
#error "BC_REPORT necesita BC_MENU, BC_SOUND, BC_REPORT_GAME y BC_REPORT_SUM"
#endif
#define REPORT_CODE __attribute__((section(".cart_data"),noinline))
#define REPORT_TIMES 40u
#define REPORT_LOAD 20u                             /* barridos: una interrupción que dura más es una carga (como en saturn_run.py) */
#define REPORT_PAGES 5u
#define REPORT_TILES 480u
/* Lo que cuesta cada cosa, en décimas de ciclo del SH-2. Las tres primeras van de tres en tres: RAM alta, RAM baja y cartucho. */
enum{COST_LINE,COST_READ=3,COST_WRITE=6,COST_BOTH=9,COST_VDP1=12,COST_VDP2=15,COST_TILE=17,COST_TILE_WRITE,REPORT_COSTS};
/* tools/saturn_run.py la busca por su nombre (REPORT_FIELDS): si cambia, allí también. */
static struct{
    u32 diag[4][D_COUNT];                           /* los contadores: al empezar y acabar la demostración, y la partida */
    u32 loads[3],load_blanks[3],longest[3];         /* las cargas de cada parte (la tercera, lo de entre medias) */
    u32 times[REPORT_TIMES];                        /* los barridos sin cargas, al llegar a cada mil interrupciones */
    u32 cost[REPORT_COSTS];
    u32 calls[3];                                   /* los avisos que ha necesitado el segundo SH-2 en cada medida */
    u32 last,held_back,script,language;
    cd_block_hardware_info_t cd;
}REPORT LOW;
extern int cd_block_cmd_hw_info_get(cd_block_hardware_info_t *info);    /* la cabecera de libyaul la declara con otro nombre */
static volatile u32 report_go,report_from;          /* para el segundo SH-2: si sigue leyendo, y de dónde (0: ha acabado) */
static volatile u32 report_reads;                   /* las tandas de lecturas que lleva hechas */

/* ---- lo que se mide ---- */
/* 8*n accesos seguidos a partir de p, cada uno step bytes más allá. */
#define REPORT_TWICE(op) op " add %2,%0\n " op " add %2,%0\n "
#define REPORT_LOOP(name,op) REPORT_CODE static void name(u32 p,u32 step,u32 n)\
{__asm__ volatile("mov #0,r1\n bra 1f\n nop\n .balign 16\n1:\n " REPORT_TWICE(op) REPORT_TWICE(op) REPORT_TWICE(op) REPORT_TWICE(op)\
                  "dt %1\n bf 1b\n":"+r"(p),"+r"(n):"r"(step):"r1","t","memory");}
REPORT_LOOP(report_read,"mov.l @%0,r1\n")
REPORT_LOOP(report_write,"mov.l r1,@%0\n")
REPORT_LOOP(report_write2,"mov.w r1,@%0\n")
/* Lo que cuesta cada acceso, dando passes vueltas a 32 KB (ocho veces la caché: por ella no se encuentra nada). El contador va
 * a un paso cada 128 ciclos y da la vuelta en 8 millones. */
REPORT_CODE static u32 report_cost(void (*loop)(u32,u32,u32),u32 at,u32 step,u32 passes)
{
    const u32 each=0x8000u/(8u*step),level=cpu_intc_mask_get();u32 i,n;
    cpu_intc_mask_set(15);cpu_cache_purge();
    n=cpu_frt_count_get();
    for(i=0;i<passes;i++)loop(at,step,each);
    n=(cpu_frt_count_get()-n)&0xffffu;
    cpu_intc_mask_set(level);
    return (n*1280u+passes*each*4u)/(passes*each*8u);
}
/* El segundo SH-2, leyendo sin parar de la memoria mientras report_go. */
REPORT_CODE static void report_other(void)
{
    const volatile u32 *const from=(const volatile u32 *)(uintptr_t)UNCACHED(&report_from);u32 i,n=0;
    if(!from)return;
    while(UNCACHED(&report_go)){for(i=0;i<256u;i++)(void)from[i];UNCACHED(&report_reads)=++n;}
    UNCACHED(&report_from)=0;
}
/* Lo que cuesta traer una línea de at mientras el otro lee de other; 0 si no lee. Un aviso que le llega nada más acabar con el anterior se
 * puede perder (pasa en los dos emuladores): se le repite hasta que se le ve leer. El juego no avisa nunca tan seguido, y también repite
 * (slave_wait). */
REPORT_CODE static u32 report_both(u32 at,u32 other,u32 *calls)
{
    u32 cost=0,i,tries;
    UNCACHED(&report_reads)=0;UNCACHED(&report_from)=other;UNCACHED(&report_go)=1;
    for(tries=0;tries<8u&&!UNCACHED(&report_reads);tries++){
        cpu_dual_slave_notify();
        for(i=0;i<100000u&&!UNCACHED(&report_reads);i++){}
    }
    *calls=tries;
    if(UNCACHED(&report_reads))cost=report_cost(report_read,at,16u,8u);
    UNCACHED(&report_go)=0;
    for(i=0;i<200000u&&UNCACHED(&report_from);i++){}
    return cost;
}
/* Pasos del contador que tarda VDP1 en pintar REPORT_TILES casillas de 16x16, llenas y puestas como las del juego. Con written, el
 * procesador escribe mientras en su memoria, y ahí queda cuántas veces. 0: no ha acabado. Pinta en la imagen que no se ve, cuando
 * se le manda (PTMR) y sin que el barrido la cambie (FBCR, a mano). */
REPORT_CODE static u32 report_tiles(u32 *written)
{
    volatile u16 *const list=VRAM1,*const tile=VRAM1+0x10000u,*const spare=VRAM1+0x20000u;
    const u32 since=bc_diag[D_BLANKS],level=cpu_intc_mask_get();u32 i,k,begin,n;
    for(i=0;i<16u*(REPORT_TILES+3u);i++)list[i]=0;
    for(i=0;i<64u;i++)tile[i]=0x1111u;
    list[0]=0x0009u;list[10]=BCV_W-1u;list[11]=BCV_H-1u;list[16]=0x000au;
    for(i=0;i<REPORT_TILES;i++){
        volatile u16 *const order=list+16u*(i+2u);const u32 row=i/22u;
        order[2]=0x0080u;order[4]=0x20000u>>3;order[5]=0x0210u;order[6]=(u16)(16u*(i-22u*row));order[7]=(u16)(16u*(row%14u));
    }
    list[16u*(REPORT_TILES+2u)]=0x8000u;
    VDP1_REG[0]=0;VDP1_REG[2]=0;VDP1_REG[3]=0;VDP1_REG[4]=0;VDP1_REG[5]=(44u<<9)|223u;VDP1_REG[1]=3;
    while(bc_diag[D_BLANKS]-since<3u){}
    cpu_intc_mask_set(15);
    begin=cpu_frt_count_get();
    VDP1_REG[2]=1;
    for(i=0;i<8u;i++)(void)VDP1_REG[8];
    for(k=0;;){
        n=(cpu_frt_count_get()-begin)&0xffffu;
        if(VDP1_REG[8]&2u)break;
        if(n>50000u){n=0;break;}
        if(written)for(i=0;i<16u;i++,k++)spare[k&0x3fffu]=0;
    }
    cpu_intc_mask_set(level);
    VDP1_REG[2]=0;VDP1_REG[1]=0;
    if(written)*written=k;
    return n;
}
/* Con el programa ya en su sitio y nada más en marcha: la RAM de vídeo del juego (GFX_HIGH) sigue a cero, y así se queda; lo que
 * hay detrás de lo enlazado en la RAM baja y en el cartucho es el almacén, que aún no se usa. */
REPORT_CODE static void report_measure(void)
{
    const u32 at[3]={(u32)(uintptr_t)GFX_HIGH,((u32)(uintptr_t)__low_end+31u)&~31u,CART+cart_free};u32 i,k,alone,busy,written;
    memset(&REPORT,0,sizeof REPORT);
    cd_block_cmd_hw_info_get(&REPORT.cd);
    for(k=0;k<3u;k++){
        REPORT.cost[COST_LINE+k]=report_cost(report_read,at[k],16u,8u);
        REPORT.cost[COST_READ+k]=report_cost(report_read,at[k]|0x20000000u,4u,4u);
        REPORT.cost[COST_WRITE+k]=report_cost(report_write,at[k]|0x20000000u,4u,4u);
    }
    cpu_dual_comm_mode_set(CPU_DUAL_ENTRY_POLLING);cpu_dual_slave_set(report_other);
    REPORT.cost[COST_BOTH]=report_both(at[0],at[0]|0x20000000u,REPORT.calls);
    REPORT.cost[COST_BOTH+1u]=report_both(at[0],at[2]|0x20000000u,REPORT.calls+1);
    REPORT.cost[COST_BOTH+2u]=report_both(at[2],at[0]|0x20000000u,REPORT.calls+2);
    REPORT.cost[COST_VDP1]=report_cost(report_write2,0x25c40000u,2u,2u);
    REPORT.cost[COST_VDP1+1u]=report_cost(report_write,0x25c40000u,4u,4u);
#ifndef BC_NO_DMA
    {
        const u32 level=cpu_intc_mask_get();u32 n;
        cpu_intc_mask_set(15);
        n=cpu_frt_count_get();
        for(i=0;i<8u;i++)vdp1_put(0x40000u,(const u32 *)(const void *)GFX_HIGH,0x8000u);
        n=(cpu_frt_count_get()-n)&0xffffu;
        cpu_intc_mask_set(level);
        REPORT.cost[COST_VDP1+2u]=(n*1280u+0x8000u)/0x10000u;
        bc_diag[D_V1_DMAS]=0;bc_diag[D_V1_LONGS]=0;
    }
#endif
    REPORT.cost[COST_VDP2]=report_cost(report_write2,0x25e60000u,2u,2u);
    REPORT.cost[COST_VDP2+1u]=report_cost(report_write,0x25e60000u,4u,4u);
    alone=report_tiles(0);busy=report_tiles(&written);
    REPORT.cost[COST_TILE]=alone*1280u/REPORT_TILES;
    REPORT.cost[COST_TILE_WRITE]=busy>alone&&written?(busy-alone)*1280u/written:0;
}

/* ---- la partida ---- */
/* El idioma de la consola se apunta; se juega siempre en inglés, que es como lo ha jugado el PC. */
static u32 report_language(void){REPORT.language=pads_console_language();return 0;}
/* En cada interrupción, contadas desde que se enciende: las cargas, los tiempos y los contadores al cambiar de parte. */
static void report_tick(u32 now)
{
    const u32 blanks=bc_diag[D_BLANKS],took=now?blanks-REPORT.last:0u,part=now<=BC_REPORT?0u:now>BC_REPORT_GAME?1u:2u;u32 i,k;
    REPORT.last=blanks;
    if(took>=REPORT_LOAD){
        REPORT.loads[part]++;REPORT.load_blanks[part]+=took;REPORT.held_back+=took;
        if(took>REPORT.longest[part])REPORT.longest[part]=took;
    }
    if(now%1000u==0&&now/1000u<REPORT_TIMES)REPORT.times[now/1000u]=blanks-REPORT.held_back;
    k=now==0?0u:now==BC_REPORT?1u:now==BC_REPORT_GAME?2u:3u;
    if(k<3u)for(i=0;i<D_COUNT;i++)REPORT.diag[k][i]=bc_diag[i];
}
/* Los mandos: los del guion del disco (TEST.BIN), que está en REC con la forma de lo que apuntan los demás discos. */
static void report_pads(u32 now,u16 *pad)
{
    static u16 held[PADS_PLAYERS] __attribute__((aligned(4)));u32 i;
    while(REPORT.script<bc_diag[D_REC_BYTES]&&be32(REC+REPORT.script)<=now){
        for(i=0;i<PADS_PLAYERS;i++)held[i]=(u16)((REC[REPORT.script+4u+2u*i]<<8)|REC[REPORT.script+5u+2u*i]);
        REPORT.script+=12u;
    }
    for(i=0;i<PADS_PLAYERS;i++)pad[i]=held[i];
}

/* ---- las pantallas ---- (columnas de la 1 a la 27 y filas de la 1 a la 12: lo de fuera, una tele lo puede tapar) */
/* Un número en decimal que acaba en la columna right; tenths: la última cifra son sus décimas. */
REPORT_CODE static void report_number(u32 right,u32 row,u32 value,u32 tenths)
{
    char out[13];u32 at=12u;
    out[at]=0;
    if(tenths){out[--at]=(char)('0'+value%10u);value/=10u;out[--at]='.';}
    do{out[--at]=(char)('0'+value%10u);value/=10u;}while(value);
    panel_text(right+1u-(12u-at),row,out+at,PANEL_YELLOW);
}
/* Un nombre y su valor en hexadecimal; devuelve la columna donde sigue la fila. */
REPORT_CODE static u32 report_hex(u32 col,u32 row,const char *name,u32 value,u32 digits)
{
    char out[9];u32 n=0,k;
    while(name[n])n++;
    panel_text(col,row,name,PANEL_WHITE);
    for(k=0;k<digits;k++){const u32 d=(value>>(4u*(digits-1u-k)))&15u;out[k]=(char)(d<10u?'0'+d:'A'+d-10u);}
    out[digits]=0;
    panel_text(col+n+1u,row,out,PANEL_YELLOW);
    return col+n+digits+2u;
}
/* Un renglón con su nombre y uno o dos números; el bit 0 de tenths es del primero, y el 1, del segundo. */
REPORT_CODE static void report_line(u32 row,const char *name,const u32 *first,u32 last,u32 tenths)
{
    panel_text(1,row,name,PANEL_WHITE);
    if(first)report_number(21u,row,*first,tenths&1u);
    report_number(27u,row,last,tenths>>1);
}
REPORT_CODE static u32 report_rate(u32 irqs,u32 blanks,u32 hertz){return blanks?(irqs*hertz+blanks*5u)/(blanks*10u):0u;}
/* Una parte: lo que han cambiado los contadores entre from y to. */
REPORT_CODE static void report_part(u32 part,u32 irqs)
{
    const u32 *const a=REPORT.diag[2u*part],*const b=REPORT.diag[2u*part+1u],hertz=pace_fifty?4992u:5994u;
    const u32 blanks=b[D_BLANKS]-a[D_BLANKS],held=REPORT.load_blanks[part],loads=REPORT.loads[part];u32 first,listed;
#define REPORT_CHANGE(k) (b[k]-a[k])
    report_line(2,"INTERRUPCIONES",0,irqs,0);
    report_line(3,"SEGUNDOS",0,blanks*1000u/hertz,2);
    first=report_rate(irqs,blanks,hertz);
    report_line(4,"POR SEGUNDO",&first,report_rate(irqs-loads,blanks-held,hertz),3);
    first=REPORT_CHANGE(D_LATE);
    report_line(5,"TARDE",&first,(first*1000u+irqs/2u)/irqs,2);
    first=loads;
    report_line(6,"CARGAS",0,loads,0);
    first=loads?held*1000u/(hertz*loads):0u;
    report_line(7,"MEDIA Y MAXIMA",&first,REPORT.longest[part]*1000u/hertz,3);
    first=REPORT_CHANGE(D_V1_SHORT);
    report_line(8,"VDP1 NO ACABA",&first,b[D_V1_MOST],0);
    first=REPORT_CHANGE(D_MISS_SPR);listed=REPORT_CHANGE(D_LISTED);
    report_line(9,"FALTAN DIBUJOS",&first,listed?first/((listed>>10)+1u):0u,2);
    first=REPORT_CHANGE(D_LINKS_LATE);
    report_line(10,"LISTAS TARDE",&first,REPORT_CHANGE(D_LINKS_SKIPPED),0);
    first=REPORT_CHANGE(D_CRAM_LATE);
    report_line(11,"FUERA DEL BORRADO",&first,REPORT_CHANGE(D_REGS_LATE),0);
    first=REPORT_CHANGE(D_CD_AGAIN);
    report_line(12,"LECTOR REPITE",&first,REPORT_CHANGE(D_CD_AGAIN_PLAY),0);
#undef REPORT_CHANGE
}
REPORT_CODE static void report_costs(void)
{
    static const char *const names[6]={"LINEA","LEER","ESCRIBIR","LINEA","VDP1","VDP2"};
    static const u8 from[6]={COST_LINE,COST_READ,COST_WRITE,COST_BOTH,COST_VDP1,COST_VDP2},at[6]={3,4,5,7,9,10};u32 i,k;
    panel_text(1,2,"CICLOS     ALTA  BAJA  CART",PANEL_GREY);
    panel_text(1,6,"CON OTRO    A-A   A-C   C-A",PANEL_GREY);          /* lo que lee este SH-2 y lo que lee mientras el otro */
    panel_text(1,8,"ESCRIBIR     16    32   DMA",PANEL_GREY);
    for(i=0;i<6u;i++){
        panel_text(1,at[i],names[i],PANEL_WHITE);
        for(k=0;k<(i==5u?2u:3u);k++)report_number(15u+6u*k,at[i],REPORT.cost[from[i]+k],1);
    }
    report_line(11,"CASILLA DE VDP1",0,REPORT.cost[COST_TILE],2);
    report_line(12,"MAS POR ESCRITURA",0,REPORT.cost[COST_TILE_WRITE],2);
}
/* Los barridos, sin cargas, que ha llevado cada mil interrupciones, por orden. */
REPORT_CODE static void report_times(void)
{
    u32 i;
    panel_text(1,2,"CADA 1000 INTERRUPCIONES",PANEL_GREY);
    for(i=1;i<REPORT_TIMES&&REPORT.times[i];i++)
        report_number(6u+7u*((i-1u)&3u),3u+((i-1u)>>2),REPORT.times[i]-REPORT.times[i-1u],0);
}
REPORT_CODE static void report_console(void)
{
    const u32 loads=bc_diag[D_LOAD_AGAIN];u32 at;
    panel_text(1,2,"COMO EN EL PC",PANEL_WHITE);
    if(bc_diag[D_FINAL_SUM]==BC_REPORT_SUM)panel_text(26,2,"SI",PANEL_YELLOW);else report_hex(16,2,"NO",bc_diag[D_FINAL_SUM],8);
    report_line(3,"BARRIDOS POR SEGUNDO",0,pace_fifty?50u:60u,0);
    report_line(4,"ARRANQUE",0,bc_diag[D_BEGAN]*1000u/(pace_fifty?4992u:5994u),2);
    report_hex(1,5,"CARTUCHO",bc_diag[D_CART],6);
    at=report_hex(1,6,"VDP1",VDP1_REG[11]>>12,1);at=report_hex(at,6,"VDP2",PANEL_REG[3]&15u,1);
    report_hex(at,6,"SCU",*(volatile u32 *)0x25fe00c8u&15u,1);
    at=report_hex(1,7,"LECTOR",((u32)REPORT.cd.hw_flag<<8)|REPORT.cd.hw_version,4);
    report_hex(at,7,"MECANICA",((u32)REPORT.cd.drive_version<<8)|REPORT.cd.drive_revision,4);
    at=report_hex(1,8,"IDIOMA",REPORT.language,1);report_hex(at,8,"MANDOS",bc_diag[D_PADS],1);
    panel_text(1,9,"SEGUNDO SH-2",PANEL_WHITE);panel_text(bc_diag[D_SLAVE_OFF]?17u:24u,9,bc_diag[D_SLAVE_OFF]?"NO CONTESTA":"BIEN",PANEL_YELLOW);
    report_line(10,"PILA LIBRE",0,bc_diag[D_STACK_FREE],0);
    report_line(11,"REPITE CARGA, AVISO",&loads,bc_diag[D_SLAVE_AGAIN],0);     /* aviso: los del segundo SH-2 */
    report_hex(1,12,"DISCO",bc_load_sums[4],8);
}
REPORT_CODE static void report_show(void)
{
    static const char *const title[REPORT_PAGES]={"1/5 DEMOSTRACION","2/5 CUATRO A LA VEZ","3/5 MEMORIA","4/5 TIEMPOS","5/5 CONSOLA"};
    u32 page,i;
    for(i=0;i<D_COUNT;i++)REPORT.diag[3][i]=bc_diag[i];
    cpu_intc_mask_set(15);
    cpu_cache_purge();
    panel_take();
    for(page=0;;page=page+1u==REPORT_PAGES?0u:page+1u){
        panel_open(0x2000u);
        panel_text(1,1,"INFORME",PANEL_YELLOW);panel_text(9,1,title[page],PANEL_WHITE);
        if(page==0)report_part(0,BC_REPORT);
        else if(page==1u)report_part(1,bc_diag[D_MENU_TOTAL]-BC_REPORT_GAME);
        else if(page==2u)report_costs();
        else if(page==3u)report_times();
        else report_console();
        panel_show();
        for(i=0;i<600u;i++){while(PANEL_REG[2]&8u){}while(!(PANEL_REG[2]&8u)){}}
        if(page+1u==REPORT_PAGES)bc_diag[D_PHASE]=5;                                /* ya se han visto todas: para tools/saturn_run.py */
    }
}
