/* La pausa de la versión de Saturn: el rótulo (fase 6). Cuándo se pausa lo decide la portada (runtime/bc_front.h).
 *
 * Como en The Punisher, que cambiaba TIME por PAUSE. Aquí lo más parecido es el rótulo LIMIT TIME de los tramos con
 * tiempo. El juego lo escribe en su capa de textos (el fondo 1) con su letra alta: dos casillas por letra, la de abajo
 * 0x10 más allá, en el orden del ASCII (la misma cuenta que la rejilla del menú, runtime/bc_front.c). Está siempre en
 * el mismo sitio del mapa: filas 40 y 41, columnas 19 a 23 (LIMIT) y 25 a 28 (TIME), con la casilla en blanco de esa
 * letra en la 24. Los números del tiempo van debajo, en las columnas 22 a 25.
 *
 * Si al entrar en pausa el rótulo está, se cambia por PAUSE: las mismas casillas de letra, con el atributo que tenía
 * el rótulo, empezando en la columna 22 (sobre el borde izquierdo de los números: cinco letras no se pueden centrar en
 * diez casillas) y con la casilla en blanco del propio rótulo en las demás.
 *
 * (La v0.4.7 buscaba además TIME a solas con la letra pequeña o la alta. Lo que encontraba era el TIME del recuento de
 * fin de nivel, donde no se pausa: quitado en la v0.4.8.) Si no hay ningún rótulo, solo se para el juego.
 *
 * La cuenta atrás que el juego saca en cualquier nivel cuando queda poco tiempo (y la del bonus de la rueda con que
 * abre el nivel 5) dice TIME con la letra grande del juego (v0.4.8): cuatro casillas por
 * letra (dos de ancho y la fila de abajo 0x10 más allá), ocho letras por fila de dibujos desde 0x320, con la A en el
 * tercer sitio. Si está, con una casilla en blanco a cada lado, PAUSE ocupa esas diez columnas, con su misma letra.
 *
 * Se escribe en la RAM de vídeo del juego, que está parado, y la imagen sale por el camino de siempre; al
 * salir de la pausa se deja como estaba antes de dar la interrupción, así que el juego no llega a verlo.
 *
 * Quien incluye define antes u8 y u32, tiene BCG_USED (runtime/bc_gfxram.h) y, si su RAM de vídeo no va por la tabla
 * de páginas de la máquina, define BCP_AT(at): dónde está el byte at de esa RAM (desde 900000). BCP_CODE, si se
 * define, va delante de las tres rutinas (la consola las pone en el cartucho: corren una vez por pausa). */
#ifndef BC_PAUSE_H
#define BC_PAUSE_H
#ifndef BCP_AT
#define BCP_AT(at) (PAGE[0x90u+((at)>>16)]+((at)&0xffffu))
#endif
#ifndef BCP_CODE
#define BCP_CODE
#endif
enum{BCP_ROW=40,BCP_COL=19,BCP_COLS=10,BCP_GAP=5,BCP_FROM=3,BCP_LETTERS=5,BCP_BLANK=0x20,BCP_SEEN=28};
typedef struct{
    u8 on;                              /* el rótulo está cambiado: 1, LIMIT TIME; 3, TIME con la letra grande */
    u8 row,col;                         /* y dónde está */
    u8 kept[2u*BCP_COLS*4u];            /* lo que había */
    u32 base;                           /* dónde estaba el mapa */
}BcPause;
static u32 bcp_code(u32 c){c-=0x20u;return 0x80u+((c>>4)<<5)+(c&15u);}
static u8 *bcp_cell(u32 base,u32 row,u32 col){return (u8 *)BCP_AT(base+(((row&31u)+(col<<5)+((row&32u)<<6))<<2));}
/* io: los 0x200 bytes de 804000 (los registros CPS-A, en +100). Dónde está el mapa del fondo 1. */
static u32 bcp_base(const u8 *io){return (((((u32)io[0x102]<<8)|io[0x103])<<8)&~0x3fffu)&0x3ffffu;}
/* Si el rótulo está en el mapa. */
static BCP_CODE int bcp_there(const u8 *io)
{
    static const char text[BCP_COLS+1]="LIMIT TIME";
    const u32 base=bcp_base(io);u32 i,k;
    if(!BCG_USED(base>>14))return 0;
    for(i=0;i<BCP_COLS;i++)for(k=0;k<2u;k++){
        const u8 *p=bcp_cell(base,BCP_ROW+k,BCP_COL+i);
        if(i!=BCP_GAP&&(((u32)p[0]<<8)|p[1])!=bcp_code((u8)text[i])+0x10u*k)return 0;
    }
    return 1;
}
static u32 bcp_word(const u8 *p){return ((u32)p[0]<<8)|p[1];}
/* La letra grande: la casilla de arriba a la izquierda de una letra mayúscula. */
static u32 bcp_big(u32 c){c=c-'A'+2u;return 0x320u+((c&7u)<<1)+((c>>3)<<5);}
/* TIME con la letra grande en las filas que se ven, con una casilla en blanco a cada lado: 1 si está, y dónde. */
static BCP_CODE int bcp_large(const u8 *io,u32 base,u32 *row,u32 *col)
{
    static const char text[5]="TIME";
    const u32 top=(((((u32)io[0x10e]<<8)|io[0x10f])+16u)>>3)&63u;u32 r,c,i,k;
    for(r=0;r+1u<BCP_SEEN;r++)for(c=1;c+9u<=64u;c++){
        const u32 y=(top+r)&63u;int ok=1;
        for(k=0;ok&&k<2u;k++){
            for(i=0;ok&&i<8u;i++)ok=bcp_word(bcp_cell(base,(y+k)&63u,c+i))==bcp_big((u8)text[i>>1])+(i&1u)+0x10u*k;
            ok=ok&&bcp_word(bcp_cell(base,(y+k)&63u,c-1u))==BCP_BLANK&&bcp_word(bcp_cell(base,(y+k)&63u,c+8u))==BCP_BLANK;
        }
        if(ok){*row=y;*col=c-1u;return 1;}
    }
    return 0;
}
/* Al entrar en pausa. */
static BCP_CODE void bcp_put(BcPause *s,const u8 *io)
{
    static const char text[BCP_LETTERS+1]="PAUSE";
    u32 i,k,j;
    s->on=0;
    if(!bcp_there(io)){
        u32 row,col;
        s->base=bcp_base(io);
        if(!BCG_USED(s->base>>14))return;
        if(bcp_large(io,s->base,&row,&col)){
            const u8 *letter=bcp_cell(s->base,row,col+1u);const u8 a2=letter[2],a3=letter[3];
            s->row=(u8)row;s->col=(u8)col;
            for(i=0;i<BCP_COLS;i++)for(k=0;k<2u;k++){
                u8 *q=bcp_cell(s->base,(row+k)&63u,col+i);
                const u32 code=bcp_big((u8)text[i>>1])+(i&1u)+0x10u*k;
                for(j=0;j<4u;j++)s->kept[(2u*i+k)*4u+j]=q[j];
                q[0]=(u8)(code>>8);q[1]=(u8)code;q[2]=a2;q[3]=a3;
            }
            s->on=3;
            return;
        }
        return;
    }
    s->base=bcp_base(io);
    for(i=0;i<BCP_COLS;i++)for(k=0;k<2u;k++){
        const u8 *p=bcp_cell(s->base,BCP_ROW+k,BCP_COL+i);
        for(j=0;j<4u;j++)s->kept[(2u*i+k)*4u+j]=p[j];
    }
    for(i=0;i<BCP_COLS;i++)for(k=0;k<2u;k++){
        u8 *p=bcp_cell(s->base,BCP_ROW+k,BCP_COL+i);
        const u8 *blank=s->kept+(2u*BCP_GAP+k)*4u,*letter=s->kept+k*4u;
        if(i<BCP_FROM||i>=BCP_FROM+BCP_LETTERS)for(j=0;j<4u;j++)p[j]=blank[j];
        else{
            const u32 code=bcp_code((u8)text[i-BCP_FROM])+0x10u*k;
            p[0]=(u8)(code>>8);p[1]=(u8)code;p[2]=letter[2];p[3]=letter[3];
        }
    }
    s->on=1;
}
/* Al salir, o si el juego se reinicia. */
static BCP_CODE void bcp_back(BcPause *s)
{
    u32 i,k,j;
    if(!s->on)return;
    if(s->on==3u){
        for(i=0;i<BCP_COLS;i++)for(k=0;k<2u;k++){
            u8 *p=bcp_cell(s->base,((u32)s->row+k)&63u,(u32)s->col+i);
            for(j=0;j<4u;j++)p[j]=s->kept[(2u*i+k)*4u+j];
        }
        s->on=0;
        return;
    }
    s->on=0;
    for(i=0;i<BCP_COLS;i++)for(k=0;k<2u;k++){
        u8 *p=bcp_cell(s->base,BCP_ROW+k,BCP_COL+i);
        for(j=0;j<4u;j++)p[j]=s->kept[(2u*i+k)*4u+j];
    }
}
#endif
