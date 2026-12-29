/* El vídeo de la placa CPS-2 repartido como lo quiere Saturn (fase 4): lo que es igual en la consola y en el PC.
 *
 * La consola no dibuja píxel a píxel como el modelo de la placa (tools/host/bc_picture.c): entrega al VDP2 tres
 * planos de casillas con una prioridad cada uno y al VDP1 una lista de casillas de objeto con otra. Aquí está la
 * parte de ese reparto que se puede equivocar, en una sola fuente:
 *   - bcv_frame: de los registros de la placa a orden, encendido y prioridad de los tres fondos, clase de
 *     prioridad de cada objeto y desplazamientos;
 *   - bcv_cells: las casillas de un fondo que tocan la ventana que se ve (las únicas que la consola pone al día);
 *   - bcv_objects: la lista de objetos de la placa convertida en casillas de 16x16 sueltas, en orden de pintado.
 * runtime/bc_screen.h escribe con esto la memoria de VDP2 y de VDP1. tools/host/bc_vcheck.c lo pasa sobre una
 * memoria de vídeo de mentira, dibuja como dibujan VDP1 y VDP2 y compara con la imagen del modelo de la placa en
 * cada interrupción de la ejecución libre (tools/video_check.py).
 *
 * PANTALLA. La placa da 384x224; Saturn, 352x224: se ven las 352 columnas centrales (como en The Punisher).
 *
 * PRIORIDADES. En la placa los tres fondos se pintan en un orden (control de capas) y cada objeto lleva una
 * prioridad de 0 a 7. Un píxel de objeto se ve si su prioridad es mayor que la del fondo más alto que tenga ahí
 * un píxel opaco (registro 400004: una prioridad por fondo). En VDP2 cada plano y cada clase de objeto llevan un
 * número y gana el mayor:
 *     fondos, de abajo arriba: 2, 4 y 6      objetos: clase 1 = 1, clase 2 = 3, clase 3 = 5, clase 4 = 7
 * La clase de un objeto es 1 más el número de fondos por encima de los cuales va. Es exacto si los fondos que el
 * objeto tapa son los de abajo; si un objeto tapara al de arriba y no al de abajo, VDP2 no puede dar lo mismo y
 * exact queda a 0. En las grabaciones esa configuración está puesta en unas 17.600 imágenes (casi todas en dos
 * partidas del juego entero), pero solo cambia la imagen en una: tools/video_check.py las cuenta aparte, como
 * límite conocido. La prioridad 0 es clase 0: no se ve, pero
 * tapa a los objetos de debajo, igual que en la placa (VDP1 lo pinta y VDP2 no lo muestra).
 *
 * COLOR. Paleta de la placa: página 0 objetos, 1 a 3 los fondos, 32 paletas de 16 colores cada una: 2.048 colores,
 * los que tiene la memoria de color de Saturn. El color 15 de cada paleta es el transparente en la placa y el 0 en
 * Saturn: los gráficos se convierten con el 0 y el 15 cambiados (BCV_TEXEL) y la paleta se sube igual.
 *
 * Quien incluye este archivo define antes u8, u16, u32 y, si quiere, BCV_WORD(p): palabra de 16 bits de la
 * memoria de la placa en p (en Saturn, una lectura directa), y BCV_AT(g,at): dónde está el byte at de la RAM de vídeo,
 * que en Saturn va en varios trozos (g: el gfxram que reciben estas funciones). Un mapa, una tabla de líneas o una
 * página de paleta caen siempre enteros en un banco de 16 KiB (runtime/bc_gfxram.h). */
#ifndef BC_VIDEO_H
#define BC_VIDEO_H
#include "bc_gfxram.h"

#define BCV_W 352u                /* lo que se ve en Saturn */
#define BCV_H 224u
#define BCV_X0 80u                /* columna de la placa que cae en x = 0 de Saturn: 64 de margen y 16 recortadas */
#define BCV_Y0 16u
#define BCV_TEXEL(pen) ((pen)==15u?0u:(pen)==0u?15u:(pen))
#ifndef BCV_WORD
#define BCV_WORD(p) (((u32)((const u8 *)(p))[0]<<8)|((const u8 *)(p))[1])
#endif
#ifndef BCV_AT
#define BCV_AT(g,at) ((g)+(at))
#endif

typedef struct{
    u8 order[3];                  /* fondo de la placa (1, 2 o 3) de abajo arriba; 0: ese puesto no pinta */
    u8 on[3];                     /* se ve */
    u8 lp[3];                     /* su prioridad frente a los objetos */
    u8 cls[8];                    /* clase de cada prioridad de objeto: 0 no se ve, 1 a 4 */
    u8 exact;                     /* 0: las prioridades de VDP2 no dan lo mismo que la placa en esta imagen */
    u8 lines;                     /* el fondo 2 lleva desplazamiento por líneas */
    u8 odd;                       /* control de capas raro, o un mapa en un banco que el juego no usa */
    u16 sx[4],sy[4];              /* desplazamiento de los fondos 1 a 3 */
    u32 base[4];                  /* dónde está su mapa en la RAM de vídeo */
    u32 line_base;u16 line_first; /* tabla de desplazamiento por líneas y su primera línea */
}BcvFrame;

/* Número de prioridad de VDP2 del fondo que se pinta en el puesto k (0 abajo) y de un objeto de clase c. */
#define BCV_LAYER_PRIORITY(k) (2u*(k)+2u)
#define BCV_CLASS_PRIORITY(c) ((c)?2u*(c)-1u:0u)

/* BCV_LONG(p): cuatro bytes de la memoria de la placa como un número (por defecto, dos BCV_WORD). */
#ifndef BCV_LONG
#define BCV_LONG(p) ((BCV_WORD(p)<<16)|BCV_WORD((p)+2))
#endif
/* BCS_PART: atributo de las funciones grandes de la imagen (la consola las separa para el perfil con BC_PROFILE). */
#ifndef BCS_PART
#define BCS_PART
#endif
static u32 bcv_base(u32 reg,u32 boundary){return ((reg<<8)&~(boundary-1u))&0x3ffffu;}

/* io: los 0x200 bytes de 804000 (registros CPS-A en +100 y CPS-B en +140). pri_ctrl: el registro 400004 tal como
 * quedó copiado con la lista de objetos. */
static BCS_PART void bcv_frame(const u8 *io,u32 pri_ctrl,BcvFrame *f)
{
    const u8 *a=io+0x100,*b=io+0x140;
    u32 control=BCV_WORD(b+0x26),video=BCV_WORD(a+0x22),l[4],lp[4],on[4],i,k;
    on[0]=0;on[1]=(control&0x02u)!=0;on[2]=(control&0x04u)&&(video&4u);on[3]=(control&0x08u)&&(video&8u);
    for(i=0;i<4;i++){l[i]=(control>>(6u+2u*i))&3u;lp[i]=(pri_ctrl>>(4u*l[i]))&15u;}
    /* El hueco de los objetos de CPS-1 (capa 0) se quita: quedan tres fondos en orden, de abajo arriba. */
    if(l[0]==0){l[0]=l[1];l[1]=0;lp[0]=lp[1];}
    if(l[1]==0){l[1]=l[2];l[2]=0;lp[1]=lp[2];}
    if(l[2]==0){l[2]=l[3];l[3]=0;lp[2]=lp[3];}
    f->odd=(u8)(!l[0]||!l[1]||!l[2]);
    f->base[0]=0;f->sx[0]=f->sy[0]=0;
    for(i=1;i<4;i++){
        f->base[i]=bcv_base(BCV_WORD(a+2u*i),0x4000u);
        f->sx[i]=(u16)BCV_WORD(a+0x0cu+(i-1u)*4u);f->sy[i]=(u16)BCV_WORD(a+0x0eu+(i-1u)*4u);
    }
    for(k=0;k<3;k++){
        f->order[k]=(u8)l[k];f->lp[k]=(u8)lp[k];
        f->on[k]=(u8)(l[k]&&on[l[k]]);
        if(f->on[k]&&!BCG_USED(f->base[l[k]]>>14)){f->on[k]=0;f->odd=1;}
    }
    f->lines=(u8)(video&1u);
    f->line_base=bcv_base(BCV_WORD(a+0x08),0x800u);f->line_first=(u16)BCV_WORD(a+0x20);
    if(f->lines&&!BCG_USED(f->line_base>>14)){f->lines=0;f->odd=1;}
    f->exact=1;f->cls[0]=0;
    for(i=1;i<8;i++){
        u32 top=0,below=1;                                 /* below: hasta aquí está por encima de todos los vistos */
        for(k=0;k<3;k++){
            if(!f->on[k])continue;
            if(i>f->lp[k]){if(!below)f->exact=0;top=k+1u;}
            else below=0;
        }
        f->cls[i]=(u8)(1u+top);
    }
}

/* Desplazamiento de la línea y (0 arriba) del fondo 2 cuando lleva desplazamiento por líneas. */
static u32 bcv_line(const BcvFrame *f,const u8 *gfxram,u32 y)
{
    return BCV_WORD(BCV_AT(gfxram,f->line_base)+(((y+BCV_Y0+f->line_first)&0x3ffu)<<1));
}
/* El menor y el mayor desplazamiento por líneas de la imagen, con signo. Sin líneas, 0 y 0. */
static void bcv_line_range(const BcvFrame *f,const u8 *gfxram,int *lo,int *hi)
{
    u32 y;
    *lo=*hi=0;
    if(!f->lines)return;
    for(y=0;y<BCV_H;y++){
        int v=(int)(short)bcv_line(f,gfxram,y);
        if(!y||v<*lo)*lo=v;
        if(!y||v>*hi)*hi=v;
    }
}

/* Las casillas del fondo which (1: 8x8, 2: 16x16, 3: 32x32) que tocan la ventana de Saturn. Los mapas son de 64
 * por 64 casillas, guardados por columnas. Por cada una: fn(ctx,col,row,code,attr), con col y row de 0 a 63.
 * lo, hi: el margen del desplazamiento por líneas (bcv_line_range) para el fondo 2; 0 y 0 para los otros. */
typedef void (*BcvCellFn)(void *ctx,u32 col,u32 row,u32 code,u32 attr);
/* La ventana: primera columna y primera fila del mapa (sin reducir a 0..63) y cuántas tocan la pantalla. */
typedef struct{u32 col,row,cols,rows;}BcvWindow;
static inline __attribute__((always_inline)) void bcv_window(const BcvFrame *f,u32 which,int lo,int hi,BcvWindow *w)
{
    u32 s=which+2u,size=1u<<(s+6u),in=(1u<<s)-1u;
    u32 x=(BCV_X0+f->sx[which]+(u32)lo)&(size-1u),y=(BCV_Y0+f->sy[which])&(size-1u);
    w->cols=(((x&in)+BCV_W-1u+(u32)(hi-lo))>>s)+1u;w->rows=(((y&in)+BCV_H-1u)>>s)+1u;
    if(w->cols>64u)w->cols=64u;
    if(w->rows>64u)w->rows=64u;
    w->col=x>>s;w->row=y>>s;
}
static inline __attribute__((always_inline)) void bcv_cells(const BcvFrame *f,const u8 *gfxram,u32 which,int lo,int hi,BcvCellFn fn,void *ctx)
{
    BcvWindow w;
    u32 c,r;
    const u8 *map=BCV_AT(gfxram,f->base[which]);
    bcv_window(f,which,lo,hi,&w);
    for(c=0;c<w.cols;c++){
        u32 col=(w.col+c)&63u;
        for(r=0;r<w.rows;r++){
            u32 row=(w.row+r)&63u,index;
            const u8 *e;
            if(which==1u)index=(row&0x1fu)+(col<<5)+((row&0x20u)<<6);
            else if(which==2u)index=(row&0x0fu)+(col<<4)+((row&0x30u)<<6);
            else index=(row&0x07u)+(col<<3)+((row&0x38u)<<6);
            e=map+(index<<2);
            fn(ctx,col,row,which==3u?BCV_WORD(e)&0x3fffu:BCV_WORD(e),BCV_WORD(e+2));
        }
    }
}

/* Una casilla de objeto de 16x16 ya suelta. x, y: esquina en la pantalla de Saturn (puede salirse). */
typedef struct{
    short x,y;
    u32 code;                     /* casilla de 16x16 de los gráficos de objetos (0 a 0x1FFFF) */
    u8 palette;                   /* 0 a 31 */
    u8 flip;                      /* bit 0: en horizontal; bit 1: en vertical */
    u8 priority;                  /* prioridad de la placa, 0 a 7: su clase en cada imagen la da BcvFrame.cls */
}BcvTile;
/* La lista de objetos de la placa (0x2000 bytes, tal como se copió en el borrado vertical) en casillas sueltas que
 * tocan la ventana, en el orden en que hay que pintarlas: la última tapa a las anteriores. objout: 400000.
 * Devuelve cuántas ha dejado en out; si no caben todas en max, se queda con las últimas (las de más arriba) y
 * *dropped dice cuántas han quedado fuera. */
static BCS_PART u32 bcv_objects(const u8 *list,const u8 *objout,BcvTile *out,u32 max,u32 *dropped)
{
    u32 xo=BCV_WORD(objout+8),yo=BCV_WORD(objout+10),last,i,n=0,total=0;
    u32 xoffs=64u-xo,yoffs=16u-yo;
    for(last=0;last<0x400u;last++)
        if(BCV_WORD(list+last*8u+2u)>=0x8000u||BCV_WORD(list+last*8u+6u)>=0xff00u)break;
    /* En la placa la última entrada de la lista es la que queda encima: se pinta en el orden de la lista. Para
     * quedarse con las de arriba si no caben, primero se cuenta. */
    for(i=0;i<2u;i++){
        u32 e,skip=i&&total>max?total-max:0u,seen=0;
        if(i&&dropped)*dropped=skip;
        for(e=0;e<last;e++){
            const u8 *o=list+e*8u;
            u32 x=BCV_WORD(o),y=BCV_WORD(o+2),colour=BCV_WORD(o+6);
            u32 code=BCV_WORD(o+4)+((y&0x6000u)<<3),priority=(x>>13)&7u;
            u32 fx=(colour>>5)&1u,fy=(colour>>6)&1u,nx=1,ny=1,nxs,nys;
            if(colour&0x80u){x+=xo;y+=yo;}
            if(colour&0xff00u){nx=((colour>>8)&15u)+1u;ny=((colour>>12)&15u)+1u;}
            for(nys=0;nys<ny;nys++){
                u32 sy=(y+nys*16u+yoffs)&0x3ffu;
                if(sy+15u<BCV_Y0||sy>=BCV_Y0+BCV_H)continue;
                for(nxs=0;nxs<nx;nxs++){
                    u32 sx=(x+nxs*16u+xoffs)&0x3ffu,c;
                    if(sx+15u<BCV_X0||sx>=BCV_X0+BCV_W)continue;
                    if(!i){total++;continue;}
                    if(seen++<skip)continue;
                    if(!(colour&0xff00u))c=code;
                    else if(fy&&fx)c=code+(nx-1u)-nxs+0x10u*(ny-1u-nys);
                    else if(fy)c=code+nxs+0x10u*(ny-1u-nys);
                    else if(fx)c=code+(nx-1u)-nxs+0x10u*nys;
                    else c=(code&~0xfu)+((code+nxs)&0xfu)+0x10u*nys;
                    out[n].x=(short)((int)sx-(int)BCV_X0);out[n].y=(short)((int)sy-(int)BCV_Y0);
                    out[n].code=c&0x1ffffu;out[n].palette=(u8)(colour&0x1fu);out[n].flip=(u8)(fx|(fy<<1));
                    out[n].priority=(u8)priority;
                    n++;
                }
            }
        }
        if(!i&&total<=max&&dropped)*dropped=0;
    }
    return n;
}

/* Un color de la placa (4 bits de brillo y 4 por canal) en el de Saturn: 5 bits por canal, rojo abajo. Es el
 * mismo cálculo que bc_colour (MAME) quedándose con los 5 bits altos de cada canal. */
static u32 bcv_colour(u32 raw)
{
    u32 bright=0x0fu+((raw>>12)<<1);
    u32 r=((raw>>8)&15u)*0x11u*bright/0x2du,g=((raw>>4)&15u)*0x11u*bright/0x2du,b=(raw&15u)*0x11u*bright/0x2du;
    return (r>>3)|((g>>3)<<5)|((b>>3)<<10);
}
/* Dónde va en la memoria de color de Saturn el color i (0 a 0x7FF) de la paleta de la placa. */
#define BCV_CRAM(i) (((i)&~15u)|BCV_TEXEL((i)&15u))
#endif
