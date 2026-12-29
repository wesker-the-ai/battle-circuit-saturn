/* Los mandos de Saturn (fase 4): lo que da el SMPC en cada barrido, y qué jugador es cada conector.
 *
 * Se piden igual que los pide libyaul: INTBACK con el estado de la consola delante y los dos puertos en modo de 255
 * bytes; cada tanda de 32 bytes llega con una interrupción y, si queda más, se pide la siguiente cambiando de valor el
 * bit de CONTINUE. Lo que no vale de libyaul es cómo lo lee: en un multitap con un conector vacío no se salta el byte
 * que lo dice, y pierde los mandos que vengan detrás (y el otro puerto entero). Además se guarda los últimos 510 bytes
 * de catorce mandos, casi nueve KB de RAM alta.
 *
 * LO QUE LLEGA, por puerto: un byte que dice qué hay (F0, nada; F1, un mando en el propio puerto; 16, un multitap de
 * seis conectores) y, por conector, su identificador (la clase en los 4 bits altos y cuántos bytes siguen en los bajos;
 * FF, conector vacío, sin nada detrás) y sus datos. Un mando digital (02) da dos bytes, un bit a 0 por botón pulsado;
 * el analógico (16) da esos mismos dos y cuatro más; los volantes y las palancas (de clase 1), también empiezan así. En los
 * volantes y las palancas esos dos bytes ya llevan lo que se mueven; en el analógico solo la cruceta, y su palanca va
 * aparte: aquí mueve igual (pads_stick).
 *
 * QUÉ JUGADOR ES CADA UNO. Fuera de la partida, el orden en que están: primero el puerto 1 y luego el 2, y los de un
 * multitap seguidos. Durante la partida nadie cambia de mando: cada conector sigue siendo del jugador que era aunque se
 * desenchufe otro. Uno que no sea de nadie hace de suplente del que esté desenchufado, solo mientras lo esté (quien pasa
 * su mando a otro conector sigue siendo el mismo jugador); y si no falta ninguno, es del primer jugador que no tenga.
 *
 * Lo incluye saturn/bc_main.c, que llama a pads_ask en cada borrado vertical. */
#ifndef PADS_REG                                    /* tools/host/pads_test.c pone aquí un SMPC de mentira */
#define PADS_REG(n) (*(volatile u8 *)(uintptr_t)(0x20100000u+(n)))
#endif
#define PADS_IREG(n) PADS_REG(0x01u+2u*(n))
#define PADS_COMREG PADS_REG(0x1fu)
#define PADS_OREG(n) PADS_REG(0x21u+2u*(n))
#define PADS_STATUS PADS_REG(0x61u)                 /* SR: bit 5, quedan datos de mandos por dar */
#define PADS_BUSY PADS_REG(0x63u)                   /* SF: bit 0, hay una orden en curso */
#define PADS_SETS 4u                                /* tandas que se guardan: dos multitap con seis mandos analógicos son 86 bytes */
#define PADS_PLAYERS 4u
#define PADS_FOUND 12u
static u8 pads_raw[2][PADS_SETS*32u];               /* la última lectura entera y la que se está haciendo */
static volatile u8 pads_last,pads_sets,pads_continue,pads_late,pads_on;
static u8 pads_of[PADS_PLAYERS];                    /* de cada jugador, su conector (del 1 al 12) o 0 */
/* Interrupción del SMPC: una tanda. La primera es el estado de la consola, que aquí no interesa. */
static void pads_set(void)
{
    const u32 status=PADS_STATUS;u8 *to=pads_raw[pads_last^1u];u32 i,at;
    if(!pads_sets){for(i=0;i<PADS_SETS*32u;i+=32u)to[i]=0xf0u;}             /* de lo que no llegue, nada conectado */
    else if((at=(pads_sets-1u)*32u)<PADS_SETS*32u)for(i=0;i<32u;i++)to[at+i]=PADS_OREG(i);
    if(pads_sets<200u)pads_sets++;
    if((status&0xa0u)==0x80u){                                              /* no queda nada: esta es ya la última lectura */
        pads_last^=1u;
        PADS_IREG(0)=0x40u;
        return;
    }
    PADS_IREG(0)=pads_continue;pads_continue^=0x80u;
}
static void pads_interrupt(void){bc_interrupt((void *)(uintptr_t)pads_set);}
static void pads_start(void)
{
    u32 i,k;
    for(k=0;k<2u;k++)for(i=0;i<PADS_SETS*32u;i++)pads_raw[k][i]=0xf0u;
    PADS_REG(0x7fu)=0;PADS_REG(0x7du)=0;PADS_REG(0x79u)=0;PADS_REG(0x75u)=0;   /* los dos puertos, a cargo del SMPC */
    scu_ic_mask_chg(SCU_IC_MASK_ALL,SCU_IC_MASK_SYSTEM_MANAGER);
    scu_ic_ihr_set(SCU_IC_INTERRUPT_SYSTEM_MANAGER,pads_interrupt);
    scu_ic_mask_chg(~SCU_IC_MASK_SYSTEM_MANAGER,SCU_IC_MASK_NONE);
    pads_on=1;
}
/* Una vez por barrido, dentro de la interrupción: pide la lectura siguiente. Nunca espera: si el SMPC sigue con la
 * anterior se deja para otro barrido, y si no acaba en medio segundo se le dice que la deje. */
static void pads_ask(void)
{
    if(!pads_on)return;
    if(PADS_BUSY&1u){if(++pads_late>=30u){pads_late=0;PADS_IREG(0)=0x40u;}return;}
    pads_late=0;pads_sets=0;pads_continue=0x80u;
    PADS_BUSY=1;
    PADS_IREG(0)=0x01u;PADS_IREG(1)=0x58u;PADS_IREG(2)=0xf0u;
    PADS_COMREG=0x10u;
}
/* Los botones de un mando, con los bits de runtime/bc_front.h. */
static u32 pads_buttons(u32 low)
{
    /* derecha, izquierda, abajo, arriba, Start, A, C, B, R, X, Y, Z, L: del bit 15 al 3 */
    static const u16 bit[13]={0x0001,0x0002,0x0004,0x0008,0x1000,0x0010,0x0040,0x0020,0x0800,0x0080,0x0100,0x0200,0x0400};
    u32 i,b=0;
    for(i=0;i<13u;i++)if(!(low&(0x8000u>>i)))b|=bit[i];
    return b;
}
/* La palanca del mando analógico como si fuera la cruceta: x va de 0, a la izquierda, a 255; y, de 0, arriba, a 255. Cuenta
 * a partir de algo más de un tercio de su recorrido. Si se está usando la cruceta, manda la cruceta. */
static u32 pads_stick(u32 low,u32 x,u32 y)
{
    if((low&0xf000u)!=0xf000u)return low;
    if(x>=0xb0u)low&=~0x8000u;else if(x<0x50u)low&=~0x4000u;
    if(y>=0xb0u)low&=~0x2000u;else if(y<0x50u)low&=~0x1000u;
    return low;
}
/* Los mandos de los cuatro jugadores en la última lectura; devuelve cuántos hay conectados. keep: es media partida. */
static u32 pads_read(u16 *pad,int keep)
{
    const u8 *p=pads_raw[pads_last],*const end=p+PADS_SETS*32u;
    u8 at[PADS_FOUND];u16 data[PADS_FOUND];u32 found=0,given=0,port,k,i,j;
    for(port=0;port<2u&&p<end;port++){
        const u32 what=*p++,count=what>>4==15u?(what&15u)==1u:what&15u;
        if(count>6u)break;
        for(k=0;k<count&&p<end;k++){
            const u32 id=*p++;u32 bytes=id&15u;
            if(id==0xffu)continue;
            if(!bytes){if(p>=end)break;bytes=*p++;}                         /* los que dan más de 15 lo dicen aquí */
            if(bytes>(u32)(end-p)){p=end;break;}
            if(id>>4<2u&&bytes>=2u){
                const u32 low=(u32)((p[0]<<8)|p[1]);
                at[found]=(u8)(port*6u+k+1u);data[found++]=(u16)(id==0x16u?pads_stick(low,p[2],p[3]):low);
            }
            p+=bytes;
        }
    }
    for(i=0;i<PADS_PLAYERS;i++){pad[i]=0;if(!keep)pads_of[i]=0;}
    for(k=0;k<found;k++){
        for(i=0;i<PADS_PLAYERS&&pads_of[i]!=at[k];i++){}
        if(i==PADS_PLAYERS)for(i=0;i<PADS_PLAYERS;i++){                     /* suplente de uno que esté desenchufado */
            if(!pads_of[i]||((given>>i)&1u))continue;
            for(j=0;j<found&&at[j]!=pads_of[i];j++){}
            if(j==found)break;
        }
        if(i==PADS_PLAYERS){
            for(i=0;i<PADS_PLAYERS&&pads_of[i];i++){}
            if(i==PADS_PLAYERS)continue;
            pads_of[i]=at[k];
        }
        given|=1u<<i;pad[i]=(u16)pads_buttons(data[k]);
    }
    return found;
}
/* El idioma puesto en el menú de la consola (0 inglés, 1 alemán, 2 francés, 3 español, 4 italiano, 5 japonés): el SMPC
 * lo guarda en los cuatro bits bajos del cuarto byte de su memoria y lo da con el estado. Se pregunta una vez, antes de
 * empezar con los mandos. Si no contesta, inglés. */
static u32 pads_console_language(void)
{
    static u8 known,value;                          /* lo que contestó la primera vez: el aviso de parada (panel_report, en
                                                     * saturn/bc_main.c) lo pide con los mandos ya en marcha */
    u32 wait;
    if(known)return value;
    for(wait=0;(PADS_BUSY&1u)&&wait<400000u;wait++){}
    if(PADS_BUSY&1u)return 0;
    PADS_BUSY=1;
    PADS_IREG(0)=0x01u;PADS_IREG(1)=0x00u;PADS_IREG(2)=0xf0u;
    PADS_COMREG=0x10u;
    for(wait=0;(PADS_BUSY&1u)&&wait<400000u;wait++){}
    if(PADS_BUSY&1u)return 0;
    value=(u8)(PADS_OREG(15u)&15u);known=1;
    return value;
}
