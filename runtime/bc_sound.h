/* El sonido de Battle Circuit en Saturn: de las órdenes del juego a las voces del SCSP y al CD (fase 4).
 *
 * Una sola fuente para la consola (saturn/bc_main.c, con BC_SOUND) y para el simulador del PC
 * (tools/host/bc_sndsim.c), que la pasa con las órdenes de una grabación y dice qué decide con cada una; eso se
 * compara con lo que hace el programa de sonido de la placa en MAME (tools/sound_check.py).
 *
 * EN LA PLACA hay un procesador de sonido (Z80) con su programa y un chip QSound de 16 canales. El juego le deja
 * órdenes de 16 bytes: los dos primeros son el número de sonido y el octavo la posición entre los altavoces (0
 * izquierda, 0x10 centro, 0x20 derecha; lo que pasa de 0x20 cuenta como 0x20). El programa toca cada número en
 * unos canales fijos, una pista por canal, y cada pista con dos números: su fuerza al entrar y su fuerza mientras
 * suena. Si la pista que suena en el canal tiene más fuerza sonando que la nueva entrando, la nueva no entra; si
 * no, la corta. El byte alto del número elige el canal (el mismo golpe de cada jugador va por un canal distinto y
 * no se cortan entre sí). Medido en MAME: tools/sound_chip.py (canales) y tools/sound_cuts.py (cortes).
 *
 * EN SATURN no hay ese programa. Cada sonido que acaba es una muestra de 8 bits en la memoria del SCSP, tocada de
 * una vez por una voz (tools/sound_clips.py, tools/sound_packs.py), y cada música una pista del CD. Aquí está la
 * regla: qué voz, qué se corta, qué no entra. Las 16 primeras voces del SCSP hacen de los 16 canales del QSound:
 * la muestra de una orden (todas sus pistas mezcladas) suena en la voz de su canal principal, el de su primera
 * nota, y entra si entra esa pista; la orden ocupa los canales en que entra, cada uno el tiempo que dura su pista
 * en él. A la que le quitan el canal principal se calla entera; si le quitan otro, sigue. Una orden cuya muestra no está cargada ocupa igual
 * sus canales, sin sonar: así lo que entra y lo que no depende solo de las órdenes, no de qué muestras cupieron.
 *
 * Órdenes de sistema (medidas en MAME con una música y con efectos sonando):
 *   FF00  calla todo               FF02  calla los efectos            FF05  calla la música
 *   FF06  la música vuelve a su volumen                               FF07  la música va al volumen del tercer
 *                                                                           byte, a la velocidad del cuarto
 *
 * LA TABLA está en la memoria del SCSP, que el SH-2 lee despacio pero pocas veces (una búsqueda por orden):
 *   0x20  'B' 'S' 'N' 'D', versión (4), filas, parejas fuera de la regla, y tres palabras libres
 *   0x30  filas de 48 bytes ordenadas por número:
 *           +0  número                         +2  TL (byte alto), canal principal (bits 4 a 7), bucle (bit 3)
 *                                                  y clase (bits 0 a 2)
 *           +4  frecuencia (OCT y FNS) o, si es música, pista del CD
 *           +6  muestras                       +8  dónde empieza (dos palabras, byte dentro de la memoria)
 *           +12 imágenes que suena             +14 canales (un bit cada uno)
 *           +16 un byte por canal, del 0 al 15: fuerza de su pista mientras suena (4 bits altos) y al entrar
 *           +32 un byte por canal: imágenes que su pista lo ocupa (hasta 127, tal cual; de ahí arriba, de 8 en 8)
 *         detrás de las filas, las parejas medidas que los dos números no explican, 6 bytes cada una: quién
 *         ocupa el canal, quién llega, el canal y si entra (1) o no (0). Mandan sobre los números
 *   0x8c00 muestras
 *
 * EL ARCHIVO SOUND.BIN (tools/sound_packs.py), en sectores de 2048 bytes:
 *   sector 0     'B' 'C' 'S' 'N' '0' '0' '0' '1', escenas, sector de las muestras fijas, sus bytes, y en qué byte de
 *                la memoria del SCSP van las de escena; desde el byte 32, por escena: clave (nivel y zona), sector,
 *                bytes de su tabla y bytes de sus muestras. La escena 0xffffffff es la de las que no están
 *   fijas        las muestras que valen para todo el juego: van a BSN_CLIPS_AT, una vez, al arrancar
 *   cada escena  su tabla (va a BSN_TABLE) y, en el sector siguiente al último de la tabla, sus muestras
 *
 * CALLADO (bsn_quiet). En la versión de Saturn el juego se reinicia a veces sin que se vea (runtime/bc_front.h): mientras
 * tanto no suena nada, y de las órdenes que da solo queda apuntada la música que tendría que estar sonando, que es la
 * que se pone cuando vuelve a oírse.
 *
 * LA PRUEBA DE SONIDO del menú (bsn_list, bsn_test, bsn_tested): toca una orden de la tabla que está cargada; al dejarla,
 * vuelve la música que el juego tenía puesta.
 *
 * EL TIEMPO se cuenta en llamadas a bsn_frame. En las pruebas es una por interrupción de vídeo del juego, para
 * que la consola y el PC decidan lo mismo con las mismas órdenes.
 *
 * Quien incluye este archivo define antes u8, u16, u32 y:
 *   BSN_RAM16(o)            la palabra de la memoria del SCSP que empieza en el byte o
 *   BSN_SLOT_PUT(n,r,v)     escribe el registro r (byte par de su bloque de 0x20) de la voz n
 *   BSN_CD_PLAY(pista,una_vez), BSN_CD_PAUSE(), BSN_CD_LEVEL(nivel de 0 a 7)
 *                           (una carga de escena para la música, porque el lector no puede leer datos y tocar a
 *                           la vez; seguirla después es cosa de quien lleva el lector, no de la regla: para la
 *                           regla la música sigue puesta)
 *   BSN_TRACE(número,qué)   (opcional) lo decidido con cada orden: uno de BSN_T_*
 *
 * El núcleo del SCSP (arranque, registros de una voz, la orden de tocar) sigue saturn/audio/sat_scsp.c del kit
 * cps2saturn (MIT, (c) 2026 lamb2k and cps2saturn contributors) y el módulo de sonido de The Punisher. */
#ifndef BC_SOUND_H
#define BC_SOUND_H

#define BSN_TABLE 0x20u
#define BSN_ROWS_AT 0x30u
#define BSN_ROW 48u
#define BSN_ROWS_MAX 741u
#define BSN_EXCEPTIONS 32u
#define BSN_TESTS 40u                   /* sitio para las músicas de la prueba de sonido */
#define BSN_CLIPS_AT 0x8c00u
typedef char bsn_room_table[BSN_ROWS_AT+BSN_ROWS_MAX*BSN_ROW+BSN_EXCEPTIONS*6u<=BSN_CLIPS_AT?1:-1];
#define BSN_RAM_BYTES 0x80000u
#define BSN_CHANNELS 16u
#define BSN_QUEUE 16u
#define BSN_NONE 0xffu
#define BSN_NO_MUSIC 0xffffu
#define BSN_ANY_SCENE 0xffffffffu
enum{BSN_EFFECT,BSN_ABSENT,BSN_MUSIC,BSN_TUNE,BSN_NOTHING};                 /* clase de una fila */
enum{BSN_T_STARTED=1,BSN_T_PHANTOM,BSN_T_REJECTED,BSN_T_UNKNOWN,BSN_T_MUSIC,BSN_T_SYSTEM,BSN_T_NOTHING};
/* Contadores: órdenes, muestras arrancadas, órdenes que no entran por prioridad, números que no están en la
 * tabla, órdenes cuya muestra no está cargada, sonidos cortados, músicas pedidas, órdenes de sistema, órdenes
 * perdidas por la cola llena, arranques dejados para la imagen siguiente, órdenes que no hacen nada, y la suma
 * encadenada de todo lo escrito en los registros de las voces. */
enum{BSN_ORDERS,BSN_STARTED,BSN_REJECTED,BSN_UNKNOWN,BSN_PHANTOM,BSN_CUT,BSN_MUSICS,BSN_SYSTEM,BSN_LOST,BSN_DEFERRED,
     BSN_IDLE,BSN_CHAIN,BSN_STATS};

typedef struct{
    u32 prio[2];                            /* fuerza de sus pistas mientras suenan: 4 bits, el canal 0 en los altos */
    u16 code,left,next,play;                /* left: imágenes que le quedan de sonar; next: el que espera a que descanse */
    u8 rest,next_pos,sounding,pad;          /* rest: imágenes hasta poder tocar otra vez la voz */
}BsnVoice;
typedef struct{
    BsnVoice voice[BSN_CHANNELS];
    u8 owner[BSN_CHANNELS];                 /* qué voz ocupa cada canal (BSN_NONE: nadie) */
    u16 until[BSN_CHANNELS];                /* y las imágenes que le quedan de ocuparlo */
    u16 queue[BSN_QUEUE][3];                /* número, posición, tercer y cuarto byte */
    u8 in,out,ready,music_on,level_now,quiet,testing,pad;
    u16 rows,music;
    u16 exceptions,owed;                    /* owed: callado o probando, la música que tendría que sonar (BSN_NO_MUSIC: ninguna) */
    u16 exception[BSN_EXCEPTIONS][3];       /* quién ocupa, quién llega, canal<<8 | entra: copia de la tabla */
    u32 level,level_to,level_step;          /* volumen de la música: 0 a 0xffff */
    u32 stat[BSN_STATS];
}BcSound;

typedef struct{u32 scenes,fixed_sector,fixed_bytes,scene_at;}BsnFile;
static u32 bsn_be32(const u8 *p){return ((u32)p[0]<<24)|((u32)p[1]<<16)|((u32)p[2]<<8)|p[3];}
/* El primer sector de SOUND.BIN: 0 si es lo que se espera. */
static int bsn_file_head(const u8 *sector,BsnFile *f)
{
    static const u8 magic[8]={'B','C','S','N','0','0','0','1'};
    u32 n;
    for(n=0;n<8;n++)if(sector[n]!=magic[n])return 1;
    f->scenes=bsn_be32(sector+8);f->fixed_sector=bsn_be32(sector+12);f->fixed_bytes=bsn_be32(sector+16);
    f->scene_at=bsn_be32(sector+20);
    if(!f->scenes||f->scenes>(2048u-32u)/16u)return 2;
    if(f->scene_at<BSN_CLIPS_AT||f->scene_at>BSN_RAM_BYTES||BSN_CLIPS_AT+f->fixed_bytes>f->scene_at)return 3;
    return 0;
}
/* Dónde está una escena (si no está, la de las que no están): 0 si la encuentra. */
static int bsn_file_scene(const u8 *sector,const BsnFile *f,u32 key,u32 *first,u32 *table,u32 *clips)
{
    u32 n,pass;
    for(pass=0;pass<2;pass++,key=BSN_ANY_SCENE)
        for(n=0;n<f->scenes;n++){
            const u8 *e=sector+32u+16u*n;
            if(bsn_be32(e)!=key)continue;
            *first=bsn_be32(e+4);*table=bsn_be32(e+8);*clips=bsn_be32(e+12);
            if(*table<16u||*table>BSN_CLIPS_AT-BSN_TABLE||f->scene_at+*clips>BSN_RAM_BYTES)return 2;
            return 0;
        }
    return 1;
}
static void bsn_put(BcSound *s,u32 n,u32 r,u32 v)
{
    s->stat[BSN_CHAIN]=(s->stat[BSN_CHAIN]^((n<<24)|(r<<16)|(v&0xffffu)))*16777619u;
    BSN_SLOT_PUT(n,r,(u16)v);
}
static void bsn_reset(BcSound *s)
{
    u32 n;
    for(n=0;n<sizeof *s;n++)((u8 *)s)[n]=0;
    for(n=0;n<BSN_CHANNELS;n++){s->owner[n]=BSN_NONE;s->voice[n].next=0xffffu;}
    s->stat[BSN_CHAIN]=2166136261u;s->level=s->level_to=0xffffu;s->level_now=BSN_NONE;
}
static u32 bsn_row(const BcSound *s,u32 code)
{
    u32 low=0,high=s->rows;
    while(low<high){
        u32 mid=(low+high)>>1,key=BSN_RAM16(BSN_ROWS_AT+mid*BSN_ROW);
        if(key==code)return BSN_ROWS_AT+mid*BSN_ROW;
        if(key<code)low=mid+1;else high=mid;
    }
    return 0;
}
/* Posición de la orden a la palabra de reparto del SCSP: el bit 4 pone el sonido a la izquierda y los bajos quitan
 * 3 dB cada uno al otro lado. Un paso cada cuatro posiciones, como en The Punisher. */
static u32 bsn_pan(u32 pos)
{
    u32 steps;
    if(pos>0x20u)pos=0x20u;
    if(pos<0x10u){steps=(0x10u-pos+2u)>>2;return steps?0x10u|steps:0;}
    return (pos-0x10u+2u)>>2;
}
/* Suelta la tecla de la voz. En la consola el SCSP mira las teclas una vez por muestra: soltar y pulsar en la misma
 * no vuelve a arrancar la voz, así que la voz descansa una imagen antes de tocar otra cosa. */
static void bsn_off(BcSound *s,u32 n)
{
    BsnVoice *v=&s->voice[n];
    if(v->sounding){bsn_put(s,n,0,(v->play&~0x0800u)|0x1000u);v->sounding=0;v->rest=1;}
    v->left=0;
}
/* La voz deja de sonar y de ocupar canales. */
static void bsn_free(BcSound *s,u32 n)
{
    u32 c;
    bsn_off(s,n);
    for(c=0;c<BSN_CHANNELS;c++)if(s->owner[c]==n){s->owner[c]=BSN_NONE;s->until[c]=0;}
    s->voice[n].next=0xffffu;
}
static void bsn_key(BcSound *s,u32 n,u32 row,u32 pos)
{
    BsnVoice *v=&s->voice[n];
    u32 flags=BSN_RAM16(row+2),play=0x0010u|((flags&8u)?0x0020u:0u)|(BSN_RAM16(row+8)&0xfu);
    v->play=(u16)play;
    bsn_put(s,n,0x00,play);                              /* 8 bits, bucle o no, parte alta de la dirección */
    bsn_put(s,n,0x02,BSN_RAM16(row+10));
    bsn_put(s,n,0x04,0);
    bsn_put(s,n,0x06,BSN_RAM16(row+6));
    bsn_put(s,n,0x08,0x003fu);                           /* ataque inmediato y mantener */
    bsn_put(s,n,0x0a,0x001fu);                           /* al soltar, callar de golpe */
    bsn_put(s,n,0x0c,flags>>8);                          /* nivel */
    bsn_put(s,n,0x0e,0);
    bsn_put(s,n,0x10,BSN_RAM16(row+4));                  /* frecuencia */
    bsn_put(s,n,0x12,0);
    bsn_put(s,n,0x14,0);
    bsn_put(s,n,0x16,(7u<<13)|(bsn_pan(pos)<<8));
    bsn_put(s,n,0x00,play|0x1800u);                      /* tecla pulsada, y que la mire */
    v->sounding=1;v->left=(u16)BSN_RAM16(row+12);
    s->stat[BSN_STARTED]++;
}
static void bsn_all_off(BcSound *s){u32 n;for(n=0;n<BSN_CHANNELS;n++)bsn_free(s,n);}
/* Calla la música. Las órdenes que FF05 calla en la placa (medido: tools/sound_stops.py) son las 25 músicas y
 * las 6 sintonías, y aquí van todas por el CD. */
static void bsn_music_off(BcSound *s)
{
    if(s->music_on){s->music_on=0;BSN_CD_PAUSE();}
    s->level=s->level_to=0xffffu;
}
#define BSN_PRIO(w,c) (((w)[(c)>>3]>>(28u-4u*((c)&7u)))&15u)
/* Los dos números de la pista de una fila en el canal c: sonando (4 bits altos) y entrando. */
static u32 bsn_track(u32 row,u32 c){u32 w=BSN_RAM16(row+16u+(c&~1u));return (c&1u)?w&0xffu:w>>8;}
/* Las imágenes que la pista de una fila ocupa el canal c. */
static u32 bsn_busy(u32 row,u32 c)
{
    u32 w=BSN_RAM16(row+32u+(c&~1u)),v=(c&1u)?w&0xffu:w>>8;
    return v<128u?(v?v:1u):128u+((v-128u)<<3);
}
/* ¿La voz o, que ocupa el canal c, no deja entrar a la orden code, cuya pista entra con fuerza e? Los dos números,
 * salvo en las parejas apuntadas aparte. */
static u32 bsn_blocked(const BcSound *s,u32 o,u32 c,u32 code,u32 e)
{
    u32 i,occupant=s->voice[o].code;
    for(i=0;i<s->exceptions;i++)
        if(s->exception[i][0]==occupant&&s->exception[i][1]==code&&(u32)(s->exception[i][2]>>8)==c)return !(s->exception[i][2]&1u);
    return BSN_PRIO(s->voice[o].prio,c)>e;
}
static u32 bsn_effect(BcSound *s,u32 row,u32 code,u32 pos)
{
    u32 flags=BSN_RAM16(row+2),mask=BSN_RAM16(row+14),p=(flags>>4)&15u,c,o,prio[2];
    BsnVoice *v=&s->voice[p];
    o=s->owner[p];
    if(o!=BSN_NONE&&bsn_blocked(s,o,p,code,bsn_track(row,p)&15u)){s->stat[BSN_REJECTED]++;return BSN_T_REJECTED;}
    prio[0]=prio[1]=0;
    for(c=0;c<BSN_CHANNELS;c++)if((mask>>c)&1u){
        u32 track=bsn_track(row,c);
        o=s->owner[c];
        if(o!=BSN_NONE&&bsn_blocked(s,o,c,code,track&15u)){mask&=~(1u<<c);continue;}           /* en este canal no entra */
        prio[c>>3]|=(track>>4)<<(28u-4u*(c&7u));
        if(o==BSN_NONE)continue;
        if(o==c){bsn_free(s,o);s->stat[BSN_CUT]++;}      /* le quitan su canal principal: se calla */
        else s->owner[c]=BSN_NONE;                       /* le quitan uno de los otros: sigue sonando */
    }
    if(v->sounding)bsn_off(s,p);                         /* la cola de uno que ya no ocupaba el canal */
    v->code=(u16)code;v->prio[0]=prio[0];v->prio[1]=prio[1];v->next=0xffffu;
    for(c=0;c<BSN_CHANNELS;c++)if((mask>>c)&1u){s->owner[c]=(u8)p;s->until[c]=(u16)bsn_busy(row,c);}
    if((flags&7u)!=BSN_EFFECT){s->stat[BSN_PHANTOM]++;return BSN_T_PHANTOM;}
    if(v->rest){v->next=(u16)code;v->next_pos=(u8)pos;s->stat[BSN_DEFERRED]++;}
    else bsn_key(s,p,row,pos);
    return BSN_T_STARTED;
}
static u32 bsn_take(BcSound *s,u32 code,u32 pos,u32 more)
{
    u32 row;
    s->stat[BSN_ORDERS]++;
    if(s->quiet){
        if(code==0xff00u||code==0xff05u)s->owed=BSN_NO_MUSIC;
        else if(code<0xff00u&&(row=bsn_row(s,code))!=0){
            const u32 kind=BSN_RAM16(row+2)&7u;
            if(kind==BSN_MUSIC||kind==BSN_TUNE)s->owed=(u16)code;
        }
        s->stat[BSN_IDLE]++;
        return BSN_T_NOTHING;
    }
    if(code>=0xff00u){
        s->stat[BSN_SYSTEM]++;
        if(code==0xff00u){bsn_all_off(s);bsn_music_off(s);}
        else if(code==0xff02u)bsn_all_off(s);
        else if(code==0xff05u)bsn_music_off(s);
        else if(code==0xff06u)s->level=s->level_to=0xffffu;
        else if(code==0xff07u){
            u32 to=more>>8,speed=more&0xffu,steps;
            /* medido: 0x70 baja unos 6 dB y 0x50 unos 12; el SCSP da el volumen del CD en escalones de 6 dB */
            to=!to?0u:to>=0x7fu?7u:7u-(0x7fu-to+10u)/20u;if(to>7u)to=1u;
            s->level_to=to?(to<<13)|0x1fffu:0u;
            steps=speed?240u/speed:1u;if(!steps)steps=1u;       /* medido: 8 tarda medio segundo y 2, dos */
            s->level_step=0xffffu/steps;
        }else{s->stat[BSN_SYSTEM]--;s->stat[BSN_UNKNOWN]++;return BSN_T_UNKNOWN;}
        return BSN_T_SYSTEM;
    }
    row=bsn_row(s,code);
    if(!row){s->stat[BSN_UNKNOWN]++;return BSN_T_UNKNOWN;}
    switch(BSN_RAM16(row+2)&7u){
    case BSN_MUSIC:case BSN_TUNE:
        s->music=(u16)code;s->music_on=1;s->level=s->level_to=0xffffu;
        BSN_CD_PLAY(BSN_RAM16(row+4),(BSN_RAM16(row+2)&7u)==BSN_TUNE);
        s->stat[BSN_MUSICS]++;
        return BSN_T_MUSIC;
    case BSN_NOTHING:
        s->stat[BSN_IDLE]++;
        return BSN_T_NOTHING;
    default:
        return bsn_effect(s,row,code,pos);
    }
}
/* Deja de oírse el juego (on), o vuelve a oírse. Antes de bsn_frame y con la tabla cargada. */
static inline void bsn_quiet(BcSound *s,u32 on)
{
    if(!on==!s->quiet)return;
    s->quiet=(u8)(on!=0);s->testing=0;
    if(on){bsn_all_off(s);bsn_music_off(s);s->owed=BSN_NO_MUSIC;}
    else if(s->owed!=BSN_NO_MUSIC)bsn_take(s,s->owed,0x10u,0);
}
/* Antes de cambiar la tabla y las muestras de escena: se calla lo que suena (sus muestras van a cambiar). */
static void bsn_hold(BcSound *s){bsn_all_off(s);s->ready=0;}
/* La tabla recién cargada (o cambiada): 0 si está bien. */
static int bsn_table(BcSound *s)
{
    u32 i,at;
    s->ready=0;
    if(BSN_RAM16(BSN_TABLE)!=0x4253u||BSN_RAM16(BSN_TABLE+2)!=0x4e44u||BSN_RAM16(BSN_TABLE+4)!=4u)return 1;
    s->rows=(u16)BSN_RAM16(BSN_TABLE+6);
    if(s->rows>BSN_ROWS_MAX)return 2;
    s->exceptions=(u16)BSN_RAM16(BSN_TABLE+8);
    if(s->exceptions>BSN_EXCEPTIONS){s->exceptions=0;return 3;}
    for(i=0,at=BSN_ROWS_AT+s->rows*BSN_ROW;i<s->exceptions;i++,at+=6u){
        s->exception[i][0]=(u16)BSN_RAM16(at);s->exception[i][1]=(u16)BSN_RAM16(at+2u);s->exception[i][2]=(u16)BSN_RAM16(at+4u);
    }
    bsn_all_off(s);
    s->ready=1;
    return 0;
}
/* Los números que se pueden probar: las músicas o, con effects, los efectos que tienen su muestra cargada. Del mismo
 * sonido dado por cada jugador (byte alto, de 00 a 03), solo el primero. */
static inline u32 bsn_list(const BcSound *s,u32 effects,u16 *to,u32 room)
{
    u32 i,n=0,first;
    for(i=0;i<s->rows&&n<room;i++){
        const u32 row=BSN_ROWS_AT+i*BSN_ROW,kind=BSN_RAM16(row+2)&7u,code=BSN_RAM16(row);
        if(effects?kind!=BSN_EFFECT:kind!=BSN_MUSIC&&kind!=BSN_TUNE)continue;
        if(effects&&code>=0x100u&&code<0x400u&&(first=bsn_row(s,code&0xffu))!=0&&
           BSN_RAM16(first+8)==BSN_RAM16(row+8)&&BSN_RAM16(first+10)==BSN_RAM16(row+10))continue;
        to[n++]=(u16)code;
    }
    return n;
}
static inline void bsn_test(BcSound *s,u32 code)
{
    if(s->quiet||!s->ready)return;
    if(!s->testing){s->testing=1;s->owed=s->music_on?s->music:BSN_NO_MUSIC;}
    bsn_all_off(s);
    bsn_take(s,code,0x10u,0);
}
static inline void bsn_tested(BcSound *s)
{
    if(!s->testing)return;
    s->testing=0;bsn_all_off(s);
    if(s->owed==BSN_NO_MUSIC)bsn_music_off(s);
    else if(!s->music_on||s->music!=s->owed)bsn_take(s,s->owed,0x10u,0);
}
/* La orden que el juego acaba de dejar: los 32 bytes de la RAM compartida (cuentan los impares). Solo la apunta. */
static void bsn_order(BcSound *s,const u8 *shared)
{
    u32 next=(s->in+1u)%BSN_QUEUE;
    if(next==s->out){s->stat[BSN_LOST]++;return;}
    s->queue[s->in][0]=(u16)((shared[1]<<8)|shared[3]);
    s->queue[s->in][1]=shared[15];
    s->queue[s->in][2]=(u16)((shared[5]<<8)|shared[7]);
    s->in=(u8)next;
}
/* Una vez por unidad de tiempo: las voces que acaban, las órdenes apuntadas y el volumen de la música. */
static void bsn_frame(BcSound *s)
{
    u32 n;
    if(!s->ready){                                       /* sin tabla no hay con qué decidir: se pierden */
        while(s->out!=s->in){
            s->stat[BSN_LOST]++;
#ifdef BSN_TRACE
            BSN_TRACE(s->queue[s->out][0],0);
#endif
            s->out=(u8)((s->out+1u)%BSN_QUEUE);
        }
        return;
    }
    for(n=0;n<BSN_CHANNELS;n++){
        BsnVoice *v=&s->voice[n];
        if(v->rest)v->rest--;
        if(v->left&&!--v->left)bsn_off(s,n);
        if(s->until[n]&&!--s->until[n])s->owner[n]=BSN_NONE;         /* el canal n, que es otra cosa que la voz n */
        if(!v->rest&&v->next!=0xffffu){
            u32 row=bsn_row(s,v->next);
            v->next=0xffffu;
            if(row&&(BSN_RAM16(row+2)&7u)==BSN_EFFECT)bsn_key(s,n,row,v->next_pos);
        }
    }
    while(s->out!=s->in){
        u32 code=s->queue[s->out][0],pos=s->queue[s->out][1],more=s->queue[s->out][2],what;
        s->out=(u8)((s->out+1u)%BSN_QUEUE);
        what=bsn_take(s,code,pos,more);
#ifdef BSN_TRACE
        BSN_TRACE(code,what);
#else
        (void)what;
#endif
    }
    if(s->level!=s->level_to){
        if(s->level>s->level_to)s->level=s->level-s->level_to>s->level_step?s->level-s->level_step:s->level_to;
        else s->level=s->level_to;
    }
    if((s->level>>13)!=s->level_now){s->level_now=(u8)(s->level>>13);BSN_CD_LEVEL(s->level_now);}
}
#endif
