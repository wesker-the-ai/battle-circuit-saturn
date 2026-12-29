/* El marcador y los rótulos, dentro de lo que se ve en Saturn (fase 4): lo que es igual en la consola y en el PC.
 *
 * La placa enseña 48 columnas de casillas del fondo 1, que es la capa de los textos, y Saturn las 44 del centro. Tal cual,
 * se perderían los medidores verdes que van junto a los retratos, medio retrato de los jefes, la última cifra de los
 * créditos y el principio o el final de los rótulos pegados al borde. Aquí se decide, fila a fila, de qué columna de la
 * placa sale cada columna de las que se ven: lo que está pegado a un borde se mete hacia dentro y se quita el hueco que
 * hace falta. El juego no se entera: su mapa no se toca, solo lo que se escribe en el plano de VDP2.
 *
 * Las filas van por grupos: una letra alta ocupa dos y el marcador de un jugador tres, y se mueven juntas. Dos filas
 * seguidas van en el mismo grupo si alguna columna lleva en la de abajo la casilla que sigue por debajo a la de arriba
 * (en los gráficos del juego, su código más 10). Lo que se hace con un grupo:
 *   - nada, si no pinta nada en las dos columnas que se pierden a cada lado, o si lo llena todo (un fondo liso);
 *   - EL MARCADOR de un jugador (se conoce por el medidor, que va en la columna de fuera): medidor, retrato, nombre,
 *     energía y COIN entran dos columnas. Los puntos y las monedas se quedan donde están, así que el nombre y los puntos se
 *     quedan sin sitio para las vidas: van en la fila de COIN, junto al retrato;
 *   - EL RÓTULO DE LA TIENDA (45 columnas con tres espacios): las letras son las mismas y los espacios más estrechos. Las
 *     dos palabras del medio no caen en casillas enteras: son casillas que hace tools/gfx_packs.py (BCE_DRAWN);
 *   - LOS CUATRO CONTADORES del ajuste de cuatro jugadores (una fila de cuatro textos, de doce en doce columnas): cada uno
 *     pierde una columna en blanco;
 *   - LAS FICHAS de la demostración (texto solo que empieza en la columna 26): las cuatro líneas entran dos columnas, que
 *     las que no llegan al borde quedarían descolocadas;
 *   - lo demás: entra lo que haga falta, una columna o dos, que se quitan de los primeros huecos a los que les sobren.
 * Las casillas de este fondo llevan un dibujo para las columnas pares y otro para las impares; en todas las que se mueven
 * son iguales (lo comprueba tools/hud_check.py), así que da lo mismo dónde caigan.
 *
 * Los nombres de la pantalla de elegir personaje, las explicaciones de la tienda, el texto largo de las fichas y los títulos de
 * las fases no son de esa capa, sino objetos: ver bce_name y bce_texts, al final.
 *
 * Quien lo incluye define antes u8 y u32. El mapa son 64x64 casillas como las de la placa y en su orden, cada una código
 * << 16 | atributos. Lo usan runtime/bc_screen.h y, para la imagen de referencia, tools/host/bc_vcheck.c. */
#ifndef BC_FIT_H
#define BC_FIT_H

#define BCE_COLS 48u              /* columnas que enseña la placa: las primeras del mapa (la capa nunca se mueve de lado) */
#define BCE_FIRST 2u              /* la primera de las que se ven en Saturn */
#define BCE_SEEN 44u              /* y cuántas son */
#define BCE_ROWS 29u              /* filas que tocan la pantalla como mucho */
#define BCE_ABOVE 2u              /* filas de encima y de debajo de las que se ven que también se miran, para que lo que asoma a */
#define BCE_BELOW 1u              /* medias por un borde siga en el sitio que tenía entero */
#define BCE_AROUND (BCE_ROWS+BCE_ABOVE+BCE_BELOW)    /* las que se miran, siempre las mismas: 32 */
/* De dónde sale una columna: de 0 a 47, de esa columna de su fila; más BCE_UP, de esa columna de dos filas más arriba;
 * BCE_NONE, de ninguna (en blanco); desde BCE_MADE, casilla hecha aparte. */
#define BCE_UP 64u
#define BCE_NONE 127u
#define BCE_MADE 128u
#define BCE_BLANK 0x00200000u     /* la casilla en blanco del juego */
#define BCE_DRAWN 0x5000u         /* el código de la primera de las casillas hechas aparte (los textos no pasan de 3200) */
#define BCE_DRAWN_ROW 24u         /* cuántas hay en cada una de las dos filas del rótulo */
/* El rótulo de la tienda: la casilla con la que empieza y las columnas de la placa de sus dos palabras del medio. */
#define BCE_SHOP 0x0368u
#define BCE_WORD2 14u
#define BCE_WORD2_END 22u
#define BCE_WORD3 23u
#define BCE_WORD3_END 37u
#define BCE_INTRO 26u             /* donde empiezan las líneas de las fichas de la demostración */

static inline u32 bce_at(u32 row,u32 col){return (row&31u)+(col<<5)+((row&32u)<<6);}
/* Si una casilla pinta algo: las que no, son la del espacio y los espacios de las letras altas. */
static inline u32 bce_on(u32 code){return code!=0x20u&&(code|0x10u)!=0x90u&&(code&0xffeeu)!=0x400u;}
/* Las columnas de una fila que pintan algo: on[0], de la 0 a la 31; on[1], de la 32 a la 47. */
static void bce_mask(const u32 *map,u32 row,u32 *on)
{
    const u32 *p=map+bce_at(row,0);u32 c,bits=0;
    for(c=0;c<32u;c++,p+=32)bits|=bce_on(*p>>16)<<c;
    on[0]=bits;bits=0;
    for(c=0;c<BCE_COLS-32u;c++,p+=32)bits|=bce_on(*p>>16)<<c;
    on[1]=bits;
}
/* Si la fila row y la siguiente llevan casillas del mismo dibujo, una encima de la otra. No cuentan las de la letra pequeña ni
 * las de las barras de energía (140 a 19F), que son de una fila: la de un jefe casi vacía parecería la de encima del retrato. */
static u32 bce_linked(const u32 *map,u32 row)
{
    const u32 *a=map+bce_at(row,0),*b=map+bce_at((row+1u)&63u,0);u32 c;
    for(c=0;c<BCE_COLS;c++,a+=32,b+=32){const u32 code=*a>>16;if(code>=0x80u&&(*b>>16)==code+0x10u&&code-0x140u>=0x60u&&bce_on(code))return 1;}
    return 0;
}
/* La fila del medidor de un jugador que es una casilla de la columna de fuera: 1 la de arriba, 2, 3 la de abajo; 0, no lo es. */
static u32 bce_dial(u32 code)
{
    const u32 h=code>>4;
    if((code&15u)<10u||h<0x1au||h>0x1fu)return 0;
    return h<0x1du?h-0x19u:h-0x1cu;
}
#define BCE_ON(on,c) (((on)[(c)>>5]>>((c)&31u))&1u)
/* Mete k columnas hacia dentro lo que hay pegado a un borde (step 1: el izquierdo; -1: el derecho), quitándolas de los huecos
 * que tiene detrás, desde el borde: de cada uno, las que le sobren de una; y si así no salen las k, los huecos enteros. now:
 * de dónde sale cada columna; on: las que pintan algo. Si no hay de dónde quitar, no toca nada. */
static void bce_push(u8 *now,u8 *on,int step,u32 k)
{
    u8 *a=step>0?now:now+BCE_COLS-1u,*b=step>0?on:on+BCE_COLS-1u,lose[BCE_COLS],from[BCE_COLS],lit[BCE_COLS];
    u32 left=k,keep,i,j;
    for(i=0;i<BCE_COLS;i++)lose[i]=0;
    for(keep=1;;keep--){
        i=0;
        while(i<BCE_COLS&&!b[(int)i*step])i++;                     /* hasta el borde de lo que hay que meter */
        while(i<BCE_COLS&&left){
            u32 first;
            while(i<BCE_COLS&&b[(int)i*step])i++;
            first=i;
            while(i<BCE_COLS&&!b[(int)i*step])i++;
            for(j=i;j>first+keep&&left;j--)if(!lose[j-1u]){lose[j-1u]=1;left--;}
        }
        if(!left)break;
        if(!keep)return;
    }
    for(i=0;i<k;i++){from[i]=(u8)BCE_NONE;lit[i]=0;}
    for(j=0;j<BCE_COLS;j++)if(!lose[j]){from[i]=a[(int)j*step];lit[i]=b[(int)j*step];i++;}
    for(i=0;i<BCE_COLS;i++){a[(int)i*step]=from[i];b[(int)i*step]=lit[i];}
}
/* De dónde sale cada columna que se ve de una fila: from[0] es la primera. map: el mapa; first: la primera fila del grupo;
 * n: cuántas filas tiene; row: la que se quiere (de 0 a n-1); on: las columnas que pintan algo en alguna de ellas. Devuelve
 * 0 si sale tal cual (y no escribe from). */
static u32 bce_from(const u32 *map,u32 first,u32 n,u32 row,const u32 *on,u8 *from)
{
    const u32 here=(first+row)&63u;
    const u32 *cells=map+bce_at(here,0);
    const u32 left=bce_dial(cells[0]>>16),right=bce_dial(cells[47u<<5]>>16);
    u8 full[BCE_COLS],now[BCE_COLS];
    u32 c,k,alone=0;
    if(n==2u&&!(on[0]&((1u<<BCE_INTRO)-1u))&&BCE_ON(on,BCE_INTRO)){   /* las fichas: nada antes de la columna 26, y en ella una letra alta */
        const u32 code=map[bce_at(first,BCE_INTRO)]>>16;
        alone=code-0x80u<0x80u||(code&0xf00u)==0x300u;
    }
    if((!(on[0]&3u)&&!(on[1]&0xc000u)&&!alone)||(on[0]==0xffffffffu&&on[1]==0xffffu))return 0;
    if(alone){for(c=0;c<BCE_SEEN;c++)from[c]=(u8)(c+BCE_FIRST+2u);return 1;}
    if(n==2u&&!(on[0]&1u)&&(map[bce_at(first,1u)]>>16)==BCE_SHOP&&(map[bce_at(first,2u)]>>16)==BCE_SHOP+1u){
        const u32 made=BCE_MADE+(row?BCE_DRAWN_ROW:0u);
        for(c=BCE_FIRST;c<BCE_FIRST+BCE_SEEN;c++){
            u32 m=c;                                  /* la última palabra, como está */
            if(c<BCE_WORD2)m=c-1u;                    /* la primera, una columna más adentro */
            else if(c<=BCE_WORD3_END){                /* las del medio: si ya están la letra de la izquierda o la suya */
                const u32 lo=c<=BCE_WORD2_END?BCE_WORD2:BCE_WORD3,hi=c<=BCE_WORD2_END?BCE_WORD2_END:BCE_WORD3_END;
                m=(c>lo&&BCE_ON(on,c-1u))||(c<hi&&BCE_ON(on,c))?made+c-BCE_WORD2:BCE_NONE;
            }
            from[c-BCE_FIRST]=(u8)m;
        }
        return 1;
    }
    for(c=0;c<BCE_COLS;c++){now[c]=(u8)c;full[c]=(u8)BCE_ON(on,c);}
    if(n==1u&&(on[0]&3u)&&(on[1]&0xc000u)&&(cells[1u<<5]>>16)<0x80u&&(cells[46u<<5]>>16)<0x80u){
        for(k=0;k<4u;k++){                            /* los cuatro contadores: la columna que pierde cada uno */
            const u32 at=12u*k;u32 lose=0,to=BCE_FIRST+11u*k;
            if(full[at]){lose=11u;for(c=10u;c;c--)if(!full[at+c]){lose=c;break;}}   /* el espacio de INSERT COIN, que ocupa once */
            for(c=0;c<12u;c++)if(c!=lose)from[to++-BCE_FIRST]=(u8)(at+c);
        }
        return 1;
    }
    /* los lados que no son marcador, de fuera adentro; el marcador del otro lado cuenta como lleno */
    if(left)for(c=0;c<24u;c++)full[c]=1;
    if(right)for(c=24u;c<BCE_COLS;c++)full[c]=1;
    if(!left&&(full[0]||full[1]))bce_push(now,full,1,full[0]?2u:1u);
    if(!right&&(full[46]||full[47]))bce_push(now,full,-1,full[47]?2u:1u);
    /* el marcador */
    if(left)for(c=BCE_FIRST;c<24u;c++){
        u32 m=c-2u;
        if(left==1u&&c>=15u)m=c;                      /* los puntos, donde están */
        if(left==3u){
            if(c>=16u)m=c;                            /* las monedas, donde están */
            else if(c>=12u)m=c-5u;                    /* COIN */
            else if(c==11u)m=BCE_NONE;
            else if(c>=9u)m=BCE_UP+c+4u;              /* las vidas, de la fila del nombre */
        }
        now[c]=(u8)m;
    }
    if(right)for(c=24u;c<BCE_FIRST+BCE_SEEN;c++){
        u32 m=c+2u;
        if(right==1u&&c<31u)m=c;                      /* el nombre, donde está */
        if(right==3u){
            if(c<29u)m=c;                             /* COIN, donde está */
            else if(c<36u)m=c+5u;                     /* las monedas */
            else if(c==36u)m=BCE_NONE;
            else if(c<39u)m=BCE_UP+c-6u;              /* las vidas, de la fila del nombre */
        }
        now[c]=(u8)m;
    }
    for(c=0;c<BCE_SEEN;c++)from[c]=now[c+BCE_FIRST];
    return 1;
}
/* La casilla que toca, según de dónde sale. row: su fila del mapa. */
static u32 bce_cell(const u32 *map,u32 row,u32 m)
{
    if(m<BCE_UP)return map[bce_at(row,m)];
    if(m<BCE_NONE)return map[bce_at((row-2u)&63u,m-BCE_UP)];
    if(m==BCE_NONE)return BCE_BLANK;
    /* hecha aparte: con los atributos de la letra que tenga al lado, que son los de todo el rótulo */
    return ((BCE_DRAWN+m-BCE_MADE)<<16)|(map[bce_at(row,1u)]&0xffffu);
}
/* Un grupo: las n filas del mapa que empiezan en first. Por cada una, put(ctx,fila,casillas), con las 44 que se ven. */
typedef void (*BcePut)(void *ctx,u32 row,const u32 *cells);
static void bce_group(const u32 *map,u32 first,u32 n,BcePut put,void *ctx)
{
    u32 on[2]={0,0},one[2],cells[BCE_SEEN],r,c;u8 from[BCE_SEEN];
    for(r=0;r<n;r++){bce_mask(map,(first+r)&63u,one);on[0]|=one[0];on[1]|=one[1];}
    for(r=0;r<n;r++){
        const u32 row=(first+r)&63u;
        if(bce_from(map,first,n,r,on,from))for(c=0;c<BCE_SEEN;c++)cells[c]=bce_cell(map,row,from[c]);
        else{const u32 *p=map+bce_at(row,BCE_FIRST);for(c=0;c<BCE_SEEN;c++,p+=32)cells[c]=*p;}
        put(ctx,row,cells);
    }
}
/* Una pantalla entera, sin acordarse de nada: las filas del mapa que se ven, desde first, y las de alrededor. Es lo que tiene
 * que haber en el plano; en la consola se llega a lo mismo rehaciendo solo lo que cambia (runtime/bc_screen.h, bcs_text). */
static inline void bce_screen(const u32 *map,u32 first,BcePut put,void *ctx)
{
    const u32 top=first-BCE_ABOVE;u32 a,b;
    for(a=0;a<BCE_AROUND;a=b+1u){
        for(b=a;b+1u<BCE_AROUND&&bce_linked(map,(top+b)&63u);b++);
        bce_group(map,(top+a)&63u,b-a+1u,put,ctx);
    }
}
/* LOS NOMBRES DE LA PANTALLA DE ELEGIR, y lo que mejora cada personaje, son objetos de los paneles de los lados. Cada panel mide
 * 96 puntos y se le pierden los 16 de fuera, así que se meten hacia dentro: ocho puntos, que los dejan centrados en lo que se
 * ve del panel, y dieciséis los que lo llenan de lado a lado (CAPTAIN SILVER, con los puntos sueltos que lo retocan, y YELLOW
 * BEAST, el nombre japonés de YELLOW IRIS). Solo si en la lista está el letrero SELECT PLAYER, que sale y se va con ellos: las
 * fichas de la demostración llevan los mismos objetos en otro sitio, donde se ven enteros.
 * x: la columna de la placa del objeto (la primera que enseña es la 64). entry: su código << 16 | sus atributos. Devuelve
 * cuántos puntos hay que correrlo. */
#define BCE_SELECT 0xb140281eu    /* el letrero: código << 16 | atributos */
static int bce_name(u32 x,u32 entry)
{
    const u32 code=entry>>16,palette=entry&31u,right=x>=256u;u32 in=0;
    if(palette==21u){
        if(code==0xfa90u||code==4u||code==15u||code==0xfa9cu||(code==0xfa8du&&!(x&31u)))in=16u;
        else if(code==0xfa96u)in=right?12u:8u;                  /* PINK OSTRICH, 82 puntos */
        else if(code==0xfa88u||code==0xfa8du||code==0xfa78u||code==0xfaa0u)in=8u;
    }else if(code==0xb124u)in=16u;                              /* DEFENCE UP, con CAPTAIN SILVER */
    else if(code==0xb10fu||code==0xb120u||code==0xb12au||code==0xb130u||code==0xb136u)in=right?9u:8u;
    return right?-(int)in:(int)in;
}
/* LOS TEXTOS HECHOS DE OBJETOS: cada letra es uno, de una casilla, y avanza 8 puntos (las japonesas y los dibujos de los mandos
 * miden 16). Las de un texto van seguidas en la lista, los espacios también, y en los tres que aquí se mueven van al final:
 *   - EL TEXTO LARGO DE LAS FICHAS de la demostración (paleta 31): empieza en la columna 128 y usa hasta la 383. El retrato que
 *     tiene al lado acaba en la 111: entra todo 16 puntos;
 *   - LAS EXPLICACIONES DE LA TIENDA (paleta 19): cada jugador tiene la suya en las 96 columnas de fuera de su cuarto de la
 *     pantalla, y se pierden las 16 del borde. Entran lo justo. La que es más ancha que las 80 que quedan pisaría la flecha o el
 *     precio que tiene al lado: sube a la franja que hay entre el dinero y el precio, la de la fila 64, que está libre;
 *   - LOS TÍTULOS DE LAS FASES (paleta 6, la de los diálogos, que caben todos): se sale uno, el de la fase 4 en español, que mide
 *     376 puntos. Se le quitan los 24 que le sobran a los espacios.
 * tools/hud_check.py comprueba que no se corta ninguna letra que en la placa se vea, y pasa por aquí todos los textos de la
 * tienda, en los cuatro sitios en los que pueden salir. */
#define BCE_CARD 31u
#define BCE_HELP 19u
#define BCE_TITLE 6u
#define BCE_SPACE 0xaf20u
static inline u32 bce_letter(u32 a,u32 b)       /* si es una letra: a, x << 16 | y; b, código << 16 | atributos */
{
    const u32 code=b>>16;
    return (a&0x6000u)==0x2000u&&!(b&0xff00u)&&(code-0xaf10u<0xe2u||code-0x300u<0x500u);
}
static inline int bce_x(u32 a,u32 xo){return (int)(((a>>16)+64u-xo)&0x3ffu)-64;}      /* su columna y su fila de la placa */
static inline int bce_y(u32 a,u32 yo){return (int)((a+16u-yo)&0x3ffu)-16;}
/* El renglón que empieza en n: dónde empieza el siguiente y, en end, hasta qué columna pinta. Lo que cae fuera de las 384 no
 * cuenta, que tampoco se ve en la placa. */
static u32 bce_line(u32 (*entry)[2],u32 n,u32 count,u32 xo,int *end)
{
    const u32 y=entry[n][0]&0x3ffu;
    for(*end=0;n<count&&(entry[n][0]&0x3ffu)==y;n++){
        const u32 code=entry[n][1]>>16;const int x=bce_x(entry[n][0],xo);
        if(code!=BCE_SPACE&&x<384)*end=x+(code<0x800u?16:8);
    }
    return n;
}
/* entry: la lista, count objetos. Los mueve en ella. */
static __attribute__((noinline)) void bce_texts(u32 (*entry)[2],u32 count,u32 xo,u32 yo)
{
    u32 first=count,palette,n,m,i,k;int end;
    if(!count||!bce_letter(entry[count-1u][0],entry[count-1u][1]))return;
    palette=entry[count-1u][1]&31u;
    if(palette!=BCE_CARD&&palette!=BCE_HELP&&palette!=BCE_TITLE)return;
    while(first&&bce_letter(entry[first-1u][0],entry[first-1u][1])&&(entry[first-1u][1]&31u)==palette)first--;
    if(palette==BCE_CARD){
        if(bce_x(entry[first][0],xo)==128)for(n=first;n<count;n++)entry[n][0]-=16u<<16;
        return;
    }
    if(palette==BCE_TITLE){
        for(n=first;n<count;n=m){
            const int x=bce_x(entry[n][0],xo);int over,move;
            m=bce_line(entry,n,count,xo,&end);
            if(x>=16&&end<=368)continue;
            over=end-x>352?end-x-352:0;move=x<16||over?16-x:368-end;
            for(k=n;k<m;k++){
                entry[k][0]+=(u32)move<<16;
                if((entry[k][1]>>16)==BCE_SPACE&&over){const int less=over<4?over:4;over-=less;move-=less;}
            }
        }
        return;
    }
    for(n=first;n<count;n=m){                       /* una explicación: de uno a tres renglones, que empiezan en la misma columna */
        const int x=bce_x(entry[n][0],xo),right=x>=192,low=bce_y(entry[n][0],yo)>=128?112:0;int most=0,all,up=0;
        for(m=n;m<count&&(bce_x(entry[m][0],xo)>=192)==right&&(bce_y(entry[m][0],yo)>=128)==(low!=0);m++);
        /* todos los renglones lo mismo mientras no se llegue a la flecha, que va de la 272 a la 287; y el que aún no quepa, más */
        for(i=n;i<m;i=k){k=bce_line(entry,i,m,xo,&end);if(end-368>most)most=end-368;}
        all=!right||x<=288?0:most<x-288?most:x-288;
#define BCE_IN(end) (right?-((end)-368>all?(end)-368:all):x<16?16-x:0)
        for(i=n;i<m;i=k){
            const int y=bce_y(entry[i][0],yo)-low;
            k=bce_line(entry,i,m,xo,&end);
            if(y==96&&(right?x+BCE_IN(end)<288:end+BCE_IN(end)>96))up=32;         /* pisaría la flecha */
            else if(y==80&&right&&x+BCE_IN(end)<280&&!up)up=16;                   /* o la última cifra del precio */
        }
        for(i=n;i<m;i=k){
            u32 j;
            k=bce_line(entry,i,m,xo,&end);
            for(j=i;j<k;j++)entry[j][0]+=((u32)BCE_IN(end)<<16)-(u32)up;
        }
#undef BCE_IN
    }
}
#endif
