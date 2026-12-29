/* Prueba en el PC de la lectura de mandos de Saturn (saturn/bc_pads.h) con un SMPC de mentira (fase 4).
 *
 * La compila y la pasa tools/menu_check.py. Le da al manejador las tandas de 32 bytes que daría el SMPC para lo que haya
 * enchufado, con sus bits de estado, y mira qué jugador es cada mando y qué botones tiene. Código 0 si todo sale como se
 * espera.
 *
 * Los formatos (byte de puerto F0, F1 y 16; identificadores 02, 16, 13, 15, 23, 34 y FF) son los del manual del SMPC. */
#include <stdio.h>
#include <string.h>
#include <stdint.h>
typedef uint8_t u8;typedef uint16_t u16;typedef uint32_t u32;
static u8 reg[0x80];
#define PADS_REG(n) (*(volatile u8 *)(reg+(n)))
#define SCU_IC_MASK_ALL 0xffffffffu
#define SCU_IC_MASK_NONE 0u
#define SCU_IC_MASK_SYSTEM_MANAGER 0x80u
#define SCU_IC_INTERRUPT_SYSTEM_MANAGER 0x47
static void (*handler)(void);
static void scu_ic_mask_chg(u32 a,u32 b){(void)a;(void)b;}
static void scu_ic_ihr_set(int which,void (*f)(void)){(void)which;handler=f;}
static void bc_interrupt(void *routine){((void (*)(void))(uintptr_t)routine)();}
#include "../../runtime/bc_front.h"
#include "../../saturn/bc_pads.h"

static u8 wire[256];static u32 wired;            /* lo que hay enchufado: los bytes de los dos puertos seguidos */
static u32 stick_x=0x80,stick_y=0x80;           /* la palanca del analógico: sus bytes tercero y cuarto */
static void none(void){wire[wired++]=0xf0;}
static void device(u32 id,u32 data){                /* un aparato: su identificador y sus bytes (los dos primeros, data) */
    u32 i,n=id&15u;
    wire[wired++]=(u8)id;
    if(!n){n=20;wire[wired++]=20;}
    for(i=0;i<n;i++)wire[wired++]=i==0?(u8)(data>>8):i==1?(u8)data:i==2?(u8)stick_x:i==3?(u8)stick_y:(u8)(0x80+i);
}
static void direct(u32 id,u32 data){wire[wired++]=0xf1;device(id,data);}
static void tap(u32 connectors){wire[wired++]=(u8)(connectors==4?0x04:0x16);}
static void empty(void){wire[wired++]=0xff;}
/* Una lectura entera: pads_ask, la tanda del estado y las de los mandos. drop: tandas que no llegan. */
static int sets;
static void sweep(int drop){
    u32 at=0;int more=1,n;
    pads_ask();
    if(!(reg[0x63]&1)||reg[0x1f]!=0x10){printf("no ha pedido la lectura\n");return;}
    reg[0x63]=0;reg[0x61]=0x4f|0x20;for(n=0;n<32;n++)reg[0x21+2*n]=(u8)(0xa0+n);
    handler();sets=1;
    if(reg[1]!=0x80){printf("tras el estado no pide seguir (%02x)\n",reg[1]);}
    while(more){
        u8 before=reg[1];
        for(n=0;n<32;n++)reg[0x21+2*n]=at+(u32)n<wired?wire[at+(u32)n]:0xff;
        at+=32;more=at<wired;
        if(drop&&sets>=drop)return;
        reg[0x61]=(u8)(0x80|0x45|(more?0x20:0));
        handler();sets++;
        if(more&&reg[1]==before)printf("no ha cambiado el bit de seguir\n");
        if(!more&&reg[1]!=0x40)printf("no ha dado la lectura por acabada\n");
    }
}
static int bad,done;
static u16 pad[4];
static void want(const char *what,int keep,u32 found,u32 a,u32 b,u32 c,u32 d){
    const u32 n=pads_read(pad,keep),w[4]={a,b,c,d};int i,wrong=n!=found;
    for(i=0;i<4;i++)wrong|=pad[i]!=w[i];
    done++;
    if(wrong){bad++;printf("MAL  %s: %u mandos %04x %04x %04x %04x; se esperaban %u y %04x %04x %04x %04x\n",what,n,pad[0],pad[1],pad[2],pad[3],found,a,b,c,d);}
}
#define PLUG(...) do{wired=0;__VA_ARGS__;sweep(0);}while(0)
/* datos con un solo botón pulsado: bit 15 derecha ... 3 L */
enum{RIGHT=0x7fff,LEFT=0xbfff,DOWN=0xdfff,UP=0xefff,START=0xf7ff,A=0xfbff,C=0xfdff,B=0xfeff,TR=0xff7f,X=0xffbf,Y=0xffdf,Z=0xffef,TL=0xfff7,NOTHING=0xffff};
int main(void)
{
    (void)pads_console_language;
    static const u32 one[13]={RIGHT,LEFT,DOWN,UP,START,A,C,B,TR,X,Y,Z,TL};
    static const u32 bit[13]={BCF_RIGHT,BCF_LEFT,BCF_DOWN,BCF_UP,BCF_START,BCF_A,BCF_C,BCF_B,BCF_R,BCF_X,BCF_Y,BCF_Z,BCF_L};
    int i;
    pads_start();
    want("antes de la primera lectura",0,0,0,0,0,0);
    PLUG(none();none());                                         want("nada enchufado",0,0,0,0,0,0);
    for(i=0;i<13;i++){PLUG(direct(0x02,one[i]);none());          want("cada botón",0,1,bit[i],0,0,0);}
    PLUG(direct(0x02,A&START);direct(0x02,B));                   want("uno en cada puerto",0,2,BCF_A|BCF_START,BCF_B,0,0);
    PLUG(none();direct(0x02,B));                                 want("solo en el puerto 2: es el primer jugador",0,1,BCF_B,0,0,0);
    PLUG(direct(0x16,LEFT);direct(0x15,RIGHT));                  want("analógico y palanca",0,2,BCF_LEFT,BCF_RIGHT,0,0);
    PLUG(direct(0x13,X);direct(0x02,Y));                         want("volante",0,2,BCF_X,BCF_Y,0,0);
    {   /* la palanca del analógico: las ocho direcciones, el centro y su holgura */
        static const u32 way[3]={0x18,0x80,0xe8},across[3]={BCF_LEFT,0,BCF_RIGHT},down[3]={BCF_UP,0,BCF_DOWN};
        for(i=0;i<9;i++){
            stick_x=way[i%3];stick_y=way[i/3];
            PLUG(direct(0x16,A);none());                         want("la palanca del analógico",0,1,BCF_A|across[i%3]|down[i/3],0,0,0);
        }
        stick_x=0x51;stick_y=0xaf;
        PLUG(direct(0x16,NOTHING);none());                       want("la palanca casi quieta",0,1,0,0,0,0);
        stick_x=0;stick_y=0xff;
        PLUG(direct(0x16,RIGHT);none());                         want("con la cruceta manda la cruceta",0,1,BCF_RIGHT,0,0,0);
        PLUG(direct(0x15,NOTHING);direct(0x13,NOTHING));         want("en los demás no se mira",0,2,0,0,0,0);
        PLUG(direct(0x02,NOTHING);direct(0x02,B));               want("ni en el digital",0,2,0,BCF_B,0,0);
        stick_x=stick_y=0x80;
    }
    PLUG(direct(0x23,0);direct(0x02,Y));                         want("un ratón no es un mando",0,1,BCF_Y,0,0,0);
    PLUG(direct(0x34,0);direct(0x02,Y));                         want("un teclado tampoco",0,1,BCF_Y,0,0,0);
    PLUG(wire[wired++]=0xa0;direct(0x02,Y));                     want("una pistola tampoco",0,1,BCF_Y,0,0,0);
    PLUG(tap(6);device(2,A);device(2,B);device(2,C);device(2,X);device(2,Y);device(2,Z);direct(0x02,START));
                                                                 want("multitap lleno y otro mando",0,7,BCF_A,BCF_B,BCF_C,BCF_X);
    PLUG(tap(6);device(2,A);empty();device(2,C);empty();empty();device(2,Z);direct(0x02,START));
                                                                 want("multitap con huecos",0,4,BCF_A,BCF_C,BCF_Z,BCF_START);
    PLUG(tap(6);empty();empty();empty();empty();empty();empty();direct(0x02,START));
                                                                 want("multitap vacío",0,1,BCF_START,0,0,0);
    PLUG(direct(0x02,A);tap(6);device(2,B);empty();device(2,C);device(2,X);empty();empty());
                                                                 want("mando en el 1 y multitap en el 2",0,4,BCF_A,BCF_B,BCF_C,BCF_X);
    PLUG(tap(4);device(2,A);device(2,B);empty();device(2,X);none());
                                                                 want("multitap de cuatro",0,3,BCF_A,BCF_B,BCF_X,0);
    PLUG(tap(6);for(i=0;i<6;i++)device(0x16,one[i]);tap(6);for(i=0;i<6;i++)device(0x16,one[6+i]));
                                                                 want("doce analógicos: tres tandas",0,12,BCF_RIGHT,BCF_LEFT,BCF_DOWN,BCF_UP);
    if(sets!=4){bad++;printf("MAL  tres tandas y el estado: %d\n",sets);}
    PLUG(tap(6);empty();device(0x23,0);device(2,B);empty();empty();empty();direct(0x02,A));
                                                                 want("un ratón en el multitap",0,2,BCF_B,BCF_A,0,0);
    PLUG(tap(6);empty();device(0x40,0);device(2,B);empty();empty();empty();direct(0x02,A));
                                                                 want("un aparato que da su tamaño aparte",0,2,BCF_B,BCF_A,0,0);
    /* Durante la partida nadie cambia de mando. */
    PLUG(tap(6);device(2,A);device(2,B);device(2,C);device(2,X);empty();empty();none());
                                                                 want("cuatro en el multitap",0,4,BCF_A,BCF_B,BCF_C,BCF_X);
    PLUG(tap(6);device(2,A);empty();device(2,C);device(2,X);empty();empty();none());
                                                                 want("se desenchufa el segundo",1,3,BCF_A,0,BCF_C,BCF_X);
    PLUG(tap(6);device(2,A);empty();device(2,C);device(2,X);device(2,Y);empty();none());
                                                                 want("y se enchufa en otro conector",1,4,BCF_A,BCF_Y,BCF_C,BCF_X);
    PLUG(tap(6);device(2,A);empty();device(2,C);device(2,X);device(2,Y);empty();none());
                                                                 want("de vuelta en el menú, por orden",0,4,BCF_A,BCF_C,BCF_X,BCF_Y);
    PLUG(tap(6);device(2,A);device(2,B);device(2,C);device(2,X);empty();empty();direct(0x02,START));
                                                                 want("cuatro y uno de más",0,5,BCF_A,BCF_B,BCF_C,BCF_X);
    PLUG(tap(6);device(2,A);empty();device(2,C);device(2,X);empty();empty();direct(0x02,START));
                                                                 want("el de más suple al segundo",1,4,BCF_A,BCF_START,BCF_C,BCF_X);
    PLUG(tap(6);device(2,A);empty();empty();device(2,X);empty();empty();direct(0x02,START));
                                                                 want("falta también el tercero: un solo suplente",1,3,BCF_A,BCF_START,0,BCF_X);
    PLUG(tap(6);device(2,A);device(2,B);device(2,C);device(2,X);empty();empty();direct(0x02,START));
                                                                 want("y al volver los suyos lo deja",1,5,BCF_A,BCF_B,BCF_C,BCF_X);
    PLUG(tap(6);device(2,A);device(2,B);empty();empty();empty();empty();none());
                                                                 want("dos en el multitap",0,2,BCF_A,BCF_B,0,0);
    PLUG(tap(6);device(2,A);empty();device(2,Y);empty();empty();empty();none());
                                                                 want("el segundo cambia de conector",1,2,BCF_A,BCF_Y,0,0);
    PLUG(tap(6);device(2,A);device(2,B);device(2,Y);empty();empty();empty();none());
                                                                 want("con el suyo ocupado, ese es el tercero",1,3,BCF_A,BCF_B,BCF_Y,0);
    PLUG(direct(0x02,A);none());                                 want("un jugador",0,1,BCF_A,0,0,0);
    PLUG(direct(0x02,A);direct(0x02,B));                         want("llega el segundo a media partida",1,2,BCF_A,BCF_B,0,0);
    PLUG(none();direct(0x02,B));                                 want("se va el primero: el segundo sigue siéndolo",1,1,0,BCF_B,0,0);
    PLUG(direct(0x02,A);direct(0x02,B));                         want("vuelve el primero",1,2,BCF_A,BCF_B,0,0);
    /* Una lectura que se queda a medias no vale: sigue la anterior. */
    wired=0;tap(6);for(i=0;i<6;i++)device(0x16,NOTHING);direct(0x02,X);sweep(1);
                                                                 want("lectura a medias",1,2,BCF_A,BCF_B,0,0);
    reg[0x63]=1;for(i=0;i<29;i++){pads_ask();}reg[1]=0;pads_ask();
    if(reg[1]!=0x40){bad++;printf("MAL  medio segundo sin acabar y no la deja\n");}
    reg[0x63]=0;
    PLUG(direct(0x02,Z);none());                                 want("y después sigue leyendo",0,1,BCF_Z,0,0,0);
    /* Datos sin sentido: que no lea fuera. */
    for(i=0;i<20000;i++){
        u32 k,seed=(u32)i*2654435761u+1u;
        wired=1u+(seed>>8)%128u;for(k=0;k<wired;k++){seed=seed*1664525u+1013904223u;wire[k]=(u8)(seed>>24);}
        sweep(0);pads_read(pad,(int)(i&1));
    }
    printf("%d comprobaciones de mandos, %d mal\n",done,bad);
    return bad!=0;
}
