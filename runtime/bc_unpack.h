/* Descompresor de los paquetes de gráficos de Battle Circuit para Saturn (fase 4).
 *
 * Una sola fuente para la consola (saturn/bc_main.c), para el comprobador del PC (tools/host/bc_vcheck.c) y para
 * quien comprime (tools/host/bc_lzpack.c, que después de comprimir descomprime con esto y compara).
 *
 * POR QUÉ. El lector de la consola da unos 150 sectores por segundo y una carga de escena son cientos: lo que se
 * tarda es lo que ocupa el paquete en el disco. Comprimido ocupa menos, y descomprimir cuesta menos que leer.
 *
 * FORMATO (propio, de la familia LZ77: literales y copias de lo ya salido; todo en bytes enteros, sin códigos de
 * longitud variable, para que la consola pueda seguir el ritmo del lector):
 *   testigo     LLLLMMMM
 *                 L: literales que siguen, de 0 a 14; 15: hay un byte más y son 15 + ese byte (270 como mucho)
 *   literales
 *   (si con ellos ya ha salido todo, ahí se acaba)
 *   distancia   1ddddddd             cerca: d + 1 bytes atrás (de 1 a 128); la copia mide M + 3
 *               0ddddddd dddddddd    lejos: de 1 a BCU_WINDOW - 1 bytes atrás; la copia mide M + 4
 *                                    0: este testigo no lleva copia (M tiene que ser 0)
 *   si M es 15: un byte más, que se suma a lo que mide la copia (hasta 273 la de cerca y 274 la de lejos)
 * Lo que sale se sabe de antemano (la suma de las partes): no hay marca de final. Detrás del último testigo quien
 * comprime deja BCU_TOKEN bytes de relleno: así aquí basta con mirar, antes de cada testigo, que quedan esos bytes
 * de entrada, y no hay que mirar nada más dentro del testigo.
 *
 * LA VENTANA. 24 KiB: en la consola va en la RAM alta, en memoria que durante una carga no se usa para otra cosa
 * (runtime/bc_screen.h, bcs_pack_feed). Por ella pasa todo lo que sale, una vez al escribirlo y otra al leerlo para
 * ponerlo en su sitio, y en la RAM baja, que es donde estaba, cada una de las dos cuesta varias veces más. Con 32 KiB
 * los paquetes ocupan un 1 % menos.
 *
 * CÓMO. La salida va a una ventana de BCU_WINDOW bytes que da la vuelta: es la historia que citan las copias. Un
 * testigo puede pasarse del final (BCU_SLOP): lo que se pasa se copia al principio al dar la vuelta. Lo que sale
 * se va entregando por partes (cada una, sus bytes seguidos: los tamaños los da quien llama) a una función que
 * dice cuántos bytes ha tomado; los que deja —el principio de algo que le llega a medias— se le vuelven a dar
 * delante de lo que sigue. Al dar la vuelta, eso que queda se pone delante de la ventana (BCU_PRE).
 *
 * Quien incluye este archivo define antes u8 y u32. */
#ifndef BC_UNPACK_H
#define BC_UNPACK_H
#include <stddef.h>
/* Cuatro bytes seguidos en d o de s, que están en dirección múltiplo de 4; el número los lleva del primero (el de más
 * peso) al último. En la consola es un solo acceso de 32 bits. */
#ifndef BCU_PUT4
#define BCU_PUT4(d,v) ((d)[0]=(u8)((v)>>24),(d)[1]=(u8)((v)>>16),(d)[2]=(u8)((v)>>8),(d)[3]=(u8)(v))
#endif
#ifndef BCU_GET4
#define BCU_GET4(s) (((u32)(s)[0]<<24)|((u32)(s)[1]<<16)|((u32)(s)[2]<<8)|(s)[3])
#endif
#define BCU_WINDOW 0x6000u                  /* historia: una copia cita como mucho BCU_WINDOW - 1 bytes atrás */
#define BCU_NEAR 128u                       /* lo más lejos que llega la distancia de un byte */
#define BCU_LITERALS 270u                   /* literales de un testigo como mucho */
#define BCU_COPY_NEAR 273u                  /* lo más que mide una copia de cerca */
#define BCU_COPY_FAR 274u                   /* y una de lejos */
#define BCU_SLOP (BCU_LITERALS+BCU_COPY_FAR)    /* lo que un testigo puede pasarse del final de la ventana */
#define BCU_TOKEN (BCU_LITERALS+5u)         /* lo más que ocupa un testigo en la entrada */
#define BCU_PRE 256u                        /* sitio delante de la ventana para lo no tomado al dar la vuelta */
#define BCU_ROOM (BCU_PRE+BCU_WINDOW+BCU_SLOP)  /* la memoria que hay que darle */
#define BCU_PARTS 8u

/* Un trozo seguido de una parte (last: con él se acaba la parte). Devuelve los bytes que toma. El último trozo de
 * una parte hay que tomarlo entero; de los demás puede dejar hasta BCU_PRE bytes, que le vuelven delante del
 * trozo siguiente. */
typedef u32 (*bcu_take)(void *ctx,unsigned part,const u8 *data,u32 bytes,int last);
typedef struct{
    u8 *win;                      /* la ventana: BCU_PRE bytes delante y BCU_WINDOW + BCU_SLOP desde aquí */
    u32 pos;                      /* dónde cae el byte siguiente (entre testigos, menor que BCU_WINDOW) */
    int given;                    /* hasta dónde se ha entregado; negativo: queda algo delante de la ventana */
    u32 left;                     /* bytes que faltan por salir */
    u32 size[BCU_PARTS];          /* lo que falta por entregar de cada parte */
    unsigned part,parts;          /* por cuál va la entrega, y cuántas son */
    bcu_take take;void *ctx;
    int stop;                     /* lo pone take cuando no quiere más: se deja de descomprimir */
    int bad;                      /* distinto de 0: la entrada está mal (o take ha dejado demasiado) */
}Bcu;

/* n bytes de s a d, hacia delante. gap: los bytes que d va por delante de s si s es historia de la misma ventana
 * (lo que no lo es —los literales, o una historia que está más adelante— vale con 4 o más). Los trozos largos van
 * de cuatro en cuatro bytes: con cuatro o más de separación se leen cuatro antes de escribir cuatro; con una o dos,
 * lo que se copia es el mismo dibujo todo el rato. */
static void bcu_copy(u8 *d,const u8 *s,u32 n,u32 gap)
{
    if(n>=8u&&gap!=3u){
        while((size_t)d&3u){*d++=*s++;n--;}
        if(gap>=4u){
            if(!((size_t)s&3u))do{const u32 v=BCU_GET4(s);BCU_PUT4(d,v);d+=4;s+=4;n-=4u;}while(n>=4u);
            else do{
                const u32 v=((u32)s[0]<<24)|((u32)s[1]<<16)|((u32)s[2]<<8)|s[3];
                BCU_PUT4(d,v);d+=4;s+=4;n-=4u;
            }while(n>=4u);
        }else{
            const u32 v=gap==1u?s[0]*0x01010101u:(((u32)s[0]<<8)|s[1])*0x00010001u;
            do{BCU_PUT4(d,v);d+=4;n-=4u;}while(n>=4u);
            s=d-gap;
        }
    }
    while(n){*d++=*s++;n--;}
}
/* room: BCU_ROOM bytes. sizes: lo que mide cada una de las parts partes, en el orden en que salen. */
static void bcu_begin(Bcu *u,u8 *room,const u32 *sizes,unsigned parts,bcu_take take,void *ctx)
{
    unsigned i;
    u->win=room+BCU_PRE;u->pos=0;u->given=0;u->left=0;u->part=0;u->parts=parts;u->take=take;u->ctx=ctx;
    u->stop=0;u->bad=parts>BCU_PARTS?-1:0;
    for(i=0;i<parts&&i<BCU_PARTS;i++){u->size[i]=sizes[i];u->left+=sizes[i];}
}
/* Entrega lo que ha salido y no se ha entregado. 0 si va bien. */
static int bcu_give(Bcu *u)
{
    while(u->part<u->parts&&!u->stop){
        u32 want=u->size[u->part],have=(u32)((int)u->pos-u->given),now,used;
        if(!want){u->part++;continue;}
        if(!have)break;
        now=have<want?have:want;
        used=u->take(u->ctx,u->part,u->win+u->given,now,now==want);
        if(used>now)return u->bad=-2;
        u->given+=(int)used;u->size[u->part]-=used;
        if(used==want){u->part++;continue;}
        if(now==want&&!u->stop)return u->bad=-3;    /* el final de una parte hay que tomarlo entero */
        break;
    }
    return 0;
}
/* Al pasar del final de la ventana: entrega, y lo que queda vuelve al principio. 0 si va bien. */
static int bcu_turn(Bcu *u)
{
    u32 i,over=u->pos-BCU_WINDOW;
    if(bcu_give(u))return u->bad;
    if(u->stop)return 0;
    if(u->given<(int)BCU_WINDOW){                   /* lo no tomado de antes del final: delante de la ventana */
        u32 tail=(u32)((int)BCU_WINDOW-u->given);
        u8 *to;const u8 *from=u->win+u->given;
        if(tail>BCU_PRE)return u->bad=-4;
        to=u->win-tail;
        for(i=0;i<tail;i++)to[i]=from[i];
    }
    for(i=0;i<over;i++)u->win[i]=u->win[BCU_WINDOW+i];
    u->pos=over;u->given-=(int)BCU_WINDOW;
    return 0;
}
/* Descomprime de in los testigos enteros que haya (mientras queden BCU_TOKEN bytes de entrada) y entrega lo que
 * sale. Devuelve los bytes de entrada gastados: los que sobran hay que volver a dárselos delante de los que
 * sigan. ~0: la entrada está mal (u->bad dice qué). Con u->left a 0 ha salido todo; con u->stop, take no quiere
 * más. */
static u32 bcu_run(Bcu *u,const u8 *in,u32 bytes)
{
    const u8 *p=in,*const end=in+bytes;
    u8 *const w=u->win;
    u32 pos=u->pos,left=u->left;
    if(u->bad)return ~0u;
    while(left&&!u->stop&&(u32)(end-p)>=BCU_TOKEN){
        u32 t=*p++,n=t>>4,m=t&15u;
        if(n==15u)n+=*p++;
        if(n>left){u->bad=-5;return ~0u;}
        left-=n;
        bcu_copy(w+pos,p,n,4u);pos+=n;p+=n;
        if(left){
            u32 off=*p++,len;
            if(off&0x80u){off-=0x7fu;len=m+3u;}
            else{
                off=(off<<8)|*p++;len=m+4u;
                if(!off){if(m){u->bad=-6;return ~0u;}len=0;}
                else if(off>=BCU_WINDOW){u->bad=-8;return ~0u;}     /* más atrás de lo que guarda la ventana */
            }
            if(len){
                if(m==15u)len+=*p++;
                if(len>left){u->bad=-7;return ~0u;}
                left-=len;
                if(pos>=off)bcu_copy(w+pos,w+(pos-off),len,off);
                else{                               /* la historia está al final de la ventana, más adelante */
                    const u32 from=pos+BCU_WINDOW-off,first=BCU_WINDOW-from;
                    if(first>=len)bcu_copy(w+pos,w+from,len,4u);
                    else{                           /* y sigue por el principio */
                        bcu_copy(w+pos,w+from,first,4u);
                        bcu_copy(w+pos+first,w,len-first,off);
                    }
                }
                pos+=len;
            }
        }
        if(pos>=BCU_WINDOW){
            u->pos=pos;u->left=left;
            if(bcu_turn(u))return ~0u;
            pos=u->pos;
        }
    }
    u->pos=pos;u->left=left;
    if(bcu_give(u))return ~0u;
    return (u32)(p-in);
}
#endif
