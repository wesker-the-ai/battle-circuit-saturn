/* Núcleo de tareas nativo de Battle Circuit: el planificador de la recreativa (original 0x1170..0x1379) paso a
 * paso, más las puertas del registro de estado y la entrada de la interrupción de vídeo.
 *
 * Una sola fuente para el comprobador del PC (que lo verifica contra MAME) y, más adelante, para el entorno de
 * Saturn. Adaptado de saturn/punisher_kernel_body.h (The Punisher); el planificador de Battle Circuit es otro
 * (ver docs/fase3-comprobador.md). Aquí no hay datos del ROM: las dos tablas que usa el planificador se leen de la
 * vista de código con K_OP32.
 *
 * Quien incluye este archivo define antes:
 *   bc_kernel_mem.h y lo que necesita
 *   SR, usp, ssp (u32) y cur_slot (int, -1 fuera de una tarea)
 *   K(pc)                 va a ejecutarse la instrucción original de esa dirección
 *   K_FAIL(texto,valor)   parar; no vuelve
 *   K_OP32(a)             palabra larga de la vista de código (lecturas relativas a PC)
 *   K_W16SR(a,palabra)    escribir una palabra de SR guardada; K_COPY16SR(a,de) copiar una
 *   K_FLAGS_SAVE(), K_FLAGS_BACK()   guardar y reponer las banderas alrededor de un trap (pueden estar vacías)
 *   K_CO_CREATE(slot)     crear una pila nativa que ejecutará k_task_main(slot)
 *   K_CO_ENTER(slot)      ejecutarla hasta que la deje; K_CO_LEAVE() volver al núcleo
 *   K_CO_DELETE(slot)     descartarla
 *   K_COLD(slot,pc)       una tarea se reanuda donde su pila nativa no está
 *   K_TOP_RETURN()        la rutina más externa de una tarea volvió a una dirección apilada por ella
 *   K_KERNEL_BEGIN()      empieza el planificador
 *   K_PASS(work)          el planificador ha mirado las 16 tareas; work: alguna ha hecho algo más que mirar y
 *                         ceder (ver k_work)
 *   K_WINDOW(pc)          interrupciones abiertas entre dos tareas; puede llamar a k_irq(pc)
 *   K_IRQ_HOOK()          dentro de k_irq, marco apilado, manejador sin ejecutar
 *   K_SEEN(n)             opcional, para contar qué servicios se usan: n = número de trap (0..15), o 16 tarea
 *                         nueva, 17 tarea reanudada, 18 entrada retenida que vuelve al planificador
 * Cada tarea tiene su propia pila nativa porque el código traducido guarda las cadenas de llamadas del 68000 en
 * la pila de C.
 *
 * Tabla de tareas: 16 entradas de 0x20 bytes en A5-0x34D2. Por entrada: +0 estado (0 libre, 1 dormida con cuenta,
 * 4 lista, 8 en marcha, 0xC recién creada, 0x10 retenida), +2 cuenta, +4 SR guardado, +6 PC guardado, +0xA USP
 * guardado, +0xE palabra que la tarea recibe en D0 al arrancar. */
extern void f_dispatch(u32);extern void f_be8(void);
extern u32 lift_return_pc;
#ifndef K_SEEN
#define K_SEEN(n)
#endif
#define A5 (cpu.a[5])
#define K_TASKS (A5-0x34d2)
#define K_SAVED_SP (A5-0x32d2)
#define K_CURRENT (A5-0x32ce)
#define KB(offset) RAMB[(u16)(A5-(offset))]
/* Comparación en una instrucción y salto en la siguiente: la condición se fija en la comparación, porque una
 * interrupción entre las dos puede cambiar el operando. */
static int kz;
#define KT(compare_pc,condition,branch_pc) (K(compare_pc),kz=!!(condition),K(branch_pc),kz)
static u32 k_pc[16],k_usp[16],k_start[16];static u8 k_live[16],k_dead[16];
static unsigned k_irqs;static int k_in_irq;static u32 k_restart_pc;
/* k_work: en esta pasada alguna tarea ha hecho algo. No cuenta la tarea que solo mira y cede: la que vuelve a
 * ceder (trap 4) en el mismo sitio en que cedió la vez anterior, con la misma pila y, si cede por la rutina común
 * (0x1312, que vuelve a 0x1318 tras guardar 60 bytes de registros), con la misma dirección de vuelta de quien la
 * llamó. En la recreativa siempre hay alguna así (la tarea 15 espera su cola cediendo), de modo que "ninguna tarea
 * tiene nada que hacer" no es una pasada sin tareas, sino una pasada sin trabajo. */
static int k_work;static u32 k_site[16];

static void k_task_main(int slot)
{
    /* Un RTS en lo alto de la pila de C de una tarea saca una dirección que la propia tarea apiló: el 68000
     * sigue ahí sin más, y este bucle también. */
    u32 pc=k_start[slot];
    for(;;){f_dispatch(pc);pc=lift_return_pc;K_TOP_RETURN();}
}
/* trap 15: el juego se reinicia entero (original 0xA9E). Se abandonan todas las tareas y el código de arranque
 * vuelve a entrar en el planificador. */
static void k_restart_now(void)
{
    u32 pc=k_restart_pc;int i;
    for(i=0;i<16;i++)if(k_live[i]){K_CO_DELETE(i);k_live[i]=0;}
    k_restart_pc=0;cur_slot=-1;
    f_dispatch(pc);
    K_FAIL("el reinicio ha vuelto",pc);
}
static void k_enter(int slot,u32 pc,int fresh)
{
    if(fresh||!k_live[slot]||k_pc[slot]!=pc||k_usp[slot]!=cpu.a[7]){
        if(!fresh)K_COLD(slot,pc);
        if(k_live[slot])K_CO_DELETE(slot);
        k_start[slot]=pc;k_dead[slot]=0;
        K_CO_CREATE(slot);k_live[slot]=1;
    }
    cur_slot=slot;K_CO_ENTER(slot);cur_slot=-1;
    if(k_restart_pc)k_restart_now();
    if(k_dead[slot]){K_CO_DELETE(slot);k_live[slot]=0;}
}
static void rte(void)
{
    u32 word=r16(cpu.a[7]);cpu.a[7]+=6;SR=word&0xff00;setflags(word);
    if(!(word&0x2000)){ssp=cpu.a[7];cpu.a[7]=usp;}
}
/* Interrupción de vídeo (nivel 2), tomada con pc como instrucción interrumpida. El manejador es el original
 * traducido (0xBE8). El comprobador del PC usa su propia versión, que además compara con MAME. */
static void k_irq(u32 pc)
{
    int user=!(SR&0x2000);u32 old=SR,old_a7=cpu.a[7],frame;
    u32 z=cpu.ccz,n=cpu.ccn,c=cpu.ccc,v=cpu.ccv,x=cpu.ccx;
    frame=(user?ssp:cpu.a[7])-6;
    w16(frame,(SR&0xff00)|ccr());w32(frame+2,pc);
    K_IRQ_HOOK();
    if(user)usp=cpu.a[7];
    cpu.a[7]=frame;SR=0x2200;k_in_irq=1;f_be8();k_in_irq=0;
    cpu.a[7]+=6;SR=old;
    if(user){ssp=cpu.a[7];cpu.a[7]=usp;}
    if(cpu.a[7]!=old_a7)K_FAIL("el manejador de la interrupcion ha movido la pila",cpu.a[7]);
    cpu.ccz=z;cpu.ccn=n;cpu.ccc=c;cpu.ccv=v;cpu.ccx=x;
    k_irqs++;
}
/* ---- puertas del SR ---- */
static void sr_set(u32 v)
{
    int was_user=!(SR&0x2000),now_user=!(v&0x2000);
    if(!was_user&&now_user){ssp=cpu.a[7];cpu.a[7]=usp;}
    if(was_user&&!now_user)K_FAIL("codigo de usuario ha subido S por el SR",v);
    SR=v&0xff00;setflags(v);
}
u32 lift_sr_read(void){return (SR&0xff00)|ccr();}
void lift_sr_write(u32 v){sr_set(v&0xffff);}
void lift_sr_and(u32 v){sr_set(lift_sr_read()&v);}
void lift_sr_or(u32 v){sr_set(lift_sr_read()|v);}
void lift_sr_eor(u32 v){sr_set(lift_sr_read()^v);}
void lift_stop(u32 v,u32 next){K_FAIL("STOP: el programa no tiene ninguno",next);}

void lift_trap(int n,u32 return_pc)
{
    u32 word=(SR&0xff00)|ccr(),task;
    K_SEEN(n&15);
    K_FLAGS_SAVE();
    if(!(SR&0x2000)){usp=cpu.a[7];cpu.a[7]=ssp;}
    if(n!=4)k_work=1;
    cpu.a[7]-=6;K_W16SR(cpu.a[7],word);w32(cpu.a[7]+2,return_pc);SR|=0x2000;
    switch(n){
    case 0: /* 12A4 crear: D0.w desplazamiento de la entrada, D1.w palabra para la tarea, A0 dirección */
        K(0x12a4);cpu.a[4]=K_TASKS;task=cpu.a[4]+(u32)(s16)cpu.d[0];
        K(0x12a8);w32(task,0xc0000);
        K(0x12b0);w16(task+0xe,cpu.d[1]);
        K(0x12b4);w32(task+6,cpu.a[0]);
        K(0x12b8);rte();K_FLAGS_BACK();return;
    case 1: /* 12BC salir */
        if(cur_slot<0)K_FAIL("fin de tarea fuera de una tarea",return_pc);
        K(0x12bc);cpu.a[7]+=6;
        K(0x12be);cpu.a[0]=r32(K_CURRENT);
        K(0x12c2);w16(cpu.a[0],0);
        K(0x12c6);k_dead[cur_slot]=1;K_CO_LEAVE();
        K_FAIL("se ha reanudado una tarea muerta",0);return;
    case 2: /* 12D2 cancelar */
        K(0x12d2);cpu.a[4]=K_TASKS;task=cpu.a[4]+(u32)(s16)cpu.d[0];
        K(0x12d6);w16(task,0);
        K(0x12dc);rte();K_FLAGS_BACK();return;
    case 3: /* 12EA dormir D0.w interrupciones (0: retenida hasta que la despierten) */
        if(cur_slot<0)K_FAIL("dormir fuera de una tarea",return_pc);
        K(0x12ea);setw(&cpu.d[1],1);
        if(KT(0x12ee,!(cpu.d[0]&0xffff),0x12f0)){K(0x12f2);setw(&cpu.d[1],0x10);}
        K(0x12f6);cpu.a[0]=r32(K_CURRENT);
        K(0x12fa);w16(cpu.a[0],cpu.d[1]);
        K(0x12fc);w16(cpu.a[0]+2,cpu.d[0]);
        K(0x1300);cpu.a[1]=usp;
        K(0x1302);w32(cpu.a[0]+10,cpu.a[1]);
        K(0x1306);K_COPY16SR(cpu.a[0]+4,cpu.a[7]);cpu.a[7]+=2;
        K(0x130a);w32(cpu.a[0]+6,r32(cpu.a[7]));cpu.a[7]+=4;
        K(0x130e);k_pc[cur_slot]=return_pc;k_usp[cur_slot]=usp;k_site[cur_slot]=0;
        K_CO_LEAVE();K_FLAGS_BACK();return;
    case 4: /* 131E ceder */
        if(cur_slot<0)K_FAIL("ceder fuera de una tarea",return_pc);
        K(0x131e);cpu.a[0]=r32(K_CURRENT);
        K(0x1322);w16(cpu.a[0],4);
        K(0x1326);cpu.a[1]=usp;
        K(0x1328);w32(cpu.a[0]+10,cpu.a[1]);
        K(0x132c);K_COPY16SR(cpu.a[0]+4,cpu.a[7]);cpu.a[7]+=2;
        K(0x1330);w32(cpu.a[0]+6,r32(cpu.a[7]));cpu.a[7]+=4;
        K(0x1334);
        {u32 site=return_pc==0x1318?r32(usp+60):0;
            if(k_pc[cur_slot]!=return_pc||k_usp[cur_slot]!=usp||k_site[cur_slot]!=site)k_work=1;
            k_pc[cur_slot]=return_pc;k_usp[cur_slot]=usp;k_site[cur_slot]=site;}
        K_CO_LEAVE();K_FLAGS_BACK();return;
    case 5: /* 1340 retener */
        K(0x1340);cpu.a[4]=K_TASKS;task=cpu.a[4]+(u32)(s16)cpu.d[0];
        K(0x1344);w32(task,0x100000);
        K(0x134c);rte();K_FLAGS_BACK();return;
    case 6: /* 1356 despertar con cuenta D1.w */
        K(0x1356);cpu.a[4]=K_TASKS;task=cpu.a[4]+(u32)(s16)cpu.d[0];
        K(0x135a);w16(task,4);
        K(0x1360);w16(task+2,cpu.d[1]);
        K(0x1364);rte();K_FLAGS_BACK();return;
    case 8: /* 136A máscara de interrupciones de la tarea */
        if(KT(0x136a,cpu.d[0]&0xff,0x136c)){K(0x136e);w16(cpu.a[7],r16(cpu.a[7])|0x300);K(0x1372);}
        else{K(0x1374);w16(cpu.a[7],r16(cpu.a[7])&0x7c7f);K(0x1378);}
        rte();K_FLAGS_BACK();return;
    case 15: /* A9E reinicio del juego */
        K(0xa9e);
        K(0xaa4);SR=0x2600;setflags(0);
        K(0xaa8);k_restart_pc=0xf92;
        if(cur_slot>=0){k_dead[cur_slot]=1;K_CO_LEAVE();K_FAIL("se ha reanudado una tarea tras el reinicio",0);}
        k_restart_now();return;
    default:K_FAIL("trap sin servicio",(u32)n);
    }
}
void lift_kernel(void)
{
    u32 state,target;int slot;
    K_KERNEL_BEGIN();
L1170:K(0x1170);KB(0x32ca)=0;
    K(0x1174);cpu.a[0]=K_TASKS;
    K(0x1178);setw(&cpu.d[0],0xf);
L117c:K(0x117c);SR=0x2600;
    if(KT(0x1180,KB(0x2752),0x1184))goto L1190;
    if(KT(0x1188,KB(0x274b),0x118c))goto L1196;
L1190:if(KT(0x1190,KB(0x32ca),0x1194))goto L1170;
L1196:K(0x1196);setw(&cpu.d[1],r16(cpu.a[0]));
    if(KT(0x1198,(cpu.d[1]&0xffff)>=4,0x119c))goto L11fa;
L119e:K(0x119e);SR=0x2000;
    K_WINDOW(0x11a2);
    K(0x11a2);cpu.a[0]+=0x20;
    K(0x11a6);setw(&cpu.d[0],cpu.d[0]-1);if((cpu.d[0]&0xffff)!=0xffff)goto L117c;
    {int work=k_work;k_work=0;K_PASS(work);}
    if(KT(0x11aa,KB(0x2752),0x11ae))goto L1170;
    if(KT(0x11b0,!KB(0x274b),0x11b4))goto L1170;
    if(KT(0x11b6,(s8)KB(0x2744)>2,0x11bc))goto L1170;
    K(0x11be);KB(0x2744)++;
    K(0x11c2);SR=0x2600;
    K(0x11c6);cpu.a[0]=K_TASKS;
    K(0x11ca);setw(&cpu.d[0],0xf);
    do{
        if(!KT(0x11ce,(cpu.d[0]&0xff)==0xb,0x11d2)&&KT(0x11d6,r16(cpu.a[0])==1,0x11da)){
            K(0x11de);w16(cpu.a[0]+2,r16(cpu.a[0]+2)-1);kz=!r16(cpu.a[0]+2);K(0x11e2);
            if(kz){K(0x11e6);w16(cpu.a[0],4);}
        }
        K(0x11ea);cpu.a[0]+=0x20;
        K(0x11ee);setw(&cpu.d[0],cpu.d[0]-1);
    }while((cpu.d[0]&0xffff)!=0xffff);
    K(0x11f2);SR=0x2000;
    K(0x11f6);goto L1170;
L11fa:
    K(0x11fa);cpu.a[7]-=4;w32(cpu.a[7],0x119e);
    K(0x11fe);cpu.a[7]-=2;w16(cpu.a[7],cpu.d[0]);
    K(0x1200);cpu.a[7]-=4;w32(cpu.a[7],cpu.a[0]);
    K(0x1202);w32(K_SAVED_SP,cpu.a[7]);
    K(0x1206);w32(K_CURRENT,cpu.a[0]);
    state=cpu.d[1]&0xffff;
    if(state&3||state>0x10)K_FAIL("estado de tarea fuera de la tabla de despacho",state);
    K(0x120a);cpu.a[1]=target=K_OP32(0x120c+state);
    K(0x120e);
    slot=(int)(((cpu.a[0]&0xffff)-(K_TASKS&0xffff))/0x20);
    if(slot<0||slot>15||((cpu.a[0]-K_TASKS)&0x1f))K_FAIL("puntero de tarea fuera de la tabla",cpu.a[0]);
    if(target==0x122a||target==0x122e){
        K_SEEN(17);
        if(target==0x122a){K(0x122a);w16(cpu.a[0],8);}
        K(0x122e);cpu.a[7]-=4;w32(cpu.a[7],r32(cpu.a[0]+6));
        K(0x1232);cpu.a[7]-=2;K_COPY16SR(cpu.a[7],cpu.a[0]+4);
        K(0x1236);cpu.a[1]=r32(cpu.a[0]+10);
        K(0x123a);usp=cpu.a[1];
        K(0x123c);{u32 pc=r32(cpu.a[7]+2);rte();if(SR&0x2000)K_FAIL("tarea reanudada en modo supervisor",pc);k_enter(slot,pc,0);}
    }else if(target==0x123e){
        K_SEEN(16);k_work=1;
        K(0x123e);w16(cpu.a[0],8);
        K(0x1242);cpu.a[1]=r32(cpu.a[0]+6);
        K(0x1246);setw(&cpu.d[0],cpu.d[0]*2);K(0x1248);setw(&cpu.d[0],cpu.d[0]*2);
        K(0x124a);cpu.a[4]=K_OP32(0x125a+(u32)(s16)cpu.d[0]);
        K(0x124e);usp=cpu.a[4];
        K(0x1250);setw(&cpu.d[0],r16(cpu.a[0]+0xe));
        K(0x1254);ssp=cpu.a[7];cpu.a[7]=usp;SR=0;setflags(0);
        K(0x1258);k_enter(slot,cpu.a[1],1);
    }else if(target!=0x1220)K_FAIL("destino de despacho inesperado",target);
    else K_SEEN(18);
    /* 1220: vuelta de una tarea (trap 1, 3 o 4) o entrada retenida. */
    K(0x1220);cpu.a[7]=r32(K_SAVED_SP);
    K(0x1224);cpu.a[0]=r32(cpu.a[7]);cpu.a[7]+=4;
    K(0x1226);setw(&cpu.d[0],r16(cpu.a[7]));cpu.a[7]+=2;
    K(0x1228);target=r32(cpu.a[7]);cpu.a[7]+=4;
    if(target!=0x119e)K_FAIL("ha cambiado la direccion de vuelta al planificador",target);
    goto L119e;
}
