/* La escena en vigor en Saturn (fase 4): la clave con la que se cambian los gráficos y el sonido de escena.
 *
 * JUGANDO. La clave es el nivel (byte alto, FF5934) y la zona (byte bajo, FF5D2E). Al pasar de nivel el juego cambia
 * primero el nivel y, una interrupción después, la zona: durante esa interrupción la clave es la de una escena por la
 * que no se pasa. Medido en una partida entera de dos jugadores (grabación f3-2p-s24, HOST): 7 de los 38 cambios de
 * escena. Cargarla es leer del disco más de cuatro segundos para nada. Así que un cambio de nivel espera una
 * interrupción y vale la clave que haya entonces; mientras, sigue en vigor la escena anterior y lo que se pinta no
 * se enseña (es una escena con los gráficos de otra). Los cambios de zona dentro de un nivel valen al momento.
 *
 * LA DEMOSTRACIÓN. Con FF58A6 a 0 (desde el arranque, o desde que se acaba una partida sin créditos, hasta la moneda)
 * el juego enseña el título, la historia, los personajes y tres trozos de partida, y cambia de nivel y de zona cada
 * dos a quince segundos: con la clave de jugar, 31 cargas por vuelta. Es siempre la misma, así que tiene paquetes
 * propios, cada uno con varias escenas seguidas: la clave es BC_DEMO + grupo. El grupo sale del estado de su tarea
 * (FF5820, de 4 en 4) y, dentro de la historia (estado 18), de su escena (FF5894, de 0 a 6), que al empezar la
 * vuelta siguiente aún guarda la última de la anterior: solo vale cuando el modo (FF581C) es el de la historia, 0 entre
 * escena y escena y 34 en ellas.
 *   0  título y clasificaciones (estados 00 a 14) y escena 0 de la historia
 *   1  escenas 1 y 2 de la historia                 2  escenas 3 a 6
 *   3  primer personaje (1C y su ficha, 20)         4  segundo (24 y 28)
 *   5  primera partida (2C) y el título de detrás (30)
 *   6  tercero y cuarto personajes (34 a 40)        7  segunda partida (44)
 *   8  quinto personaje (48 y 4C) y tercera partida (50)
 * El título que sale al encender, o después de una partida, va con la escena 0000, que también lo lleva: así, de ahí a
 * jugar no hay carga.
 * Al echar la moneda FF58A6 pasa a FF y sale el letrero de pulsar Start, encima de lo que hubiera cargado (todos los
 * paquetes de la demostración lo llevan). La escena en vigor sigue siendo esa hasta que hay tarea de juego (FF4B8E
 * distinto de 0) y su modo pasa de 4, que es cuando pone el nivel y la zona de la partida.
 *
 * EL FINAL DEL JUEGO. Pasado el último jefe y la huida (0604, unos cuatro segundos), el juego vuelve a poner la zona 0 del
 * nivel 7 para la oficina, los créditos y la lista de nombres: tres minutos que no tienen nada que ver con el principio
 * de ese nivel y que con su clave competirían con él por el sitio. Así que tiene paquete propio, BC_ENDING: es la zona 0
 * del nivel 7 cuando se viene de la 4, o del propio final. No cuesta ninguna carga más, porque ahí ya cambiaba de paquete.
 *
 * QUÉ PAQUETES. Una escena de jugar se puede cargar entera, con los dibujos de los cinco personajes, o por partes: la escena y,
 * aparte, cada personaje que juegue (runtime/bc_screen.h, POR PARTES). Con dos personajes o menos va por partes, que es como
 * caben todos sus dibujos; con tres, también, pero cada uno solo con lo que más se ve de lo suyo (la parte recortada); con cuatro,
 * entera, saltándose lo del que no juega; y la demostración, entera siempre. Lo que hay que cargar en cada interrupción lo dice
 * bc_need, y se le pregunta hasta que no falte nada:
 *   - un personaje juega desde que su jugador está en la partida (FF8268, +140 por jugador, distinto de 0) hasta que sale, y es
 *     el de FF826B. En la pantalla de elegir (escena 0000 hasta el modo 0C) ese número va cambiando con el cursor: ahí no cuenta
 *     ninguno. El modo pasa a 10 con la pantalla en negro, antes del primer nivel: es cuando se cargan los elegidos;
 *   - el que ha salido se queda en su sitio de la memoria mientras no haga falta para otro: si vuelve, no hay que leerlo;
 *   - dos enteros y tres recortados se reparten la memoria de distinta manera: al pasar de lo uno a lo otro se carga todo otra vez.
 *     Si había tres y quedan dos, siguen recortados mientras no entre otro;
 *   - si se cargó entera, así sigue hasta la siguiente aunque alguno se vaya; si entra el que no estaba, se carga otra vez.
 *
 * Una sola fuente para la consola (saturn/bc_main.c) y para el PC (tools/host/bc_free.c, tools/host/bc_vcheck.c),
 * que tienen que cambiar de escena en la misma interrupción. Quien lo incluye define antes u8 y u32. */
#ifndef BC_SCENE_H
#define BC_SCENE_H
#define BC_DEMO 0xd000u
#define BC_ENDING 0x06f0u
#define BC_PART 0x10000u          /* clave del paquete con la parte de una escena: esto más la escena */
#define BC_FIGHTER 0x20000u       /* y del que lleva la de un personaje: esto más su número */
#define BC_TRIMMED 0x40000u       /* y si es la recortada, esto más */
#define BC_PEOPLE 5u              /* personajes que hay */
#define BC_SLOTS 3u               /* los que caben con la parte de una escena: dos, o tres recortados */
#define BC_NOTHING 0xffffffffu
typedef struct{u32 now;u8 started,waiting,demo,pad;}BcScene;       /* a cero al empezar */
/* La clave que tiene el juego en esta interrupción. ram: los 64 KB de la RAM de trabajo de la placa (FF0000). */
static inline u32 bc_scene_key(BcScene *s,const u8 *ram)
{
    static const u8 from[8]={0x19,0x1a,0x1c,0x24,0x2c,0x34,0x44,0x48};     /* donde empiezan los grupos 1 a 8 */
    u32 key;
    if(!ram[0x58a6]){
        u32 state=ram[0x5821],g=0;
        s->demo=1;
        if(state<0x18u&&s->now>>8!=BC_DEMO>>8)return 0;
        if(state==0x18u&&(!ram[0x581d]||ram[0x581d]==0x34u)&&ram[0x5895])state+=ram[0x5895]<3u?1u:2u;
        while(g<8u&&state>=from[g])g++;
        return BC_DEMO+g;
    }
    if(s->demo&&(!(ram[0x4b8e]|ram[0x4b8f])||ram[0x581d]<8u))return s->now;
    s->demo=0;
    key=((u32)ram[0x5934]<<8)|ram[0x5d2e];
    return key==0x0600u&&(s->now==0x0604u||s->now==BC_ENDING)?BC_ENDING:key;
}
/* La escena en vigor en esta interrupción, dada la clave que tiene el juego. Deja en s->waiting si hay un cambio de
 * nivel a medias. */
static u32 bc_scene(BcScene *s,u32 key)
{
    if(!s->started){s->started=1;s->now=key;s->waiting=0;return key;}
    if(key==s->now){s->waiting=0;return key;}
    if(((key^s->now)&0xff00u)&&!s->waiting){s->waiting=1;return s->now;}
    s->now=key;s->waiting=0;
    return key;
}
/* El juego se ha reiniciado detrás del menú (runtime/bc_front.h). Mientras no se vea no se mira qué escena tiene: sigue
 * en vigor la que hay si lleva el título, que es a donde va (la 0000 y las de la demostración); si no, la 0000. */
static inline void bc_scene_again(BcScene *s)
{
    if(s->now>>8!=BC_DEMO>>8)s->now=0;
    s->started=1;s->waiting=0;s->demo=1;
}
/* Los personajes que juegan en esta interrupción, un bit cada uno. key: la escena en vigor. */
static inline u32 bc_who(const u8 *ram,u32 key)
{
    u32 i,who=0;
    if(!key&&ram[0x581d]<=0x0cu)return 0;
    for(i=0;i<4u;i++)if(ram[0x8268u+0x140u*i]&&ram[0x826bu+0x140u*i]<BC_PEOPLE)who|=1u<<ram[0x826bu+0x140u*i];
    return who;
}
/* Lo que hay cargado: la escena (BC_NOTHING: ninguna); cómo, 0 entera, 2 por partes con dos sitios para personajes o 3 con tres
 * recortados; el personaje de cada sitio más uno (0: libre); y, si es entera, con cuáles se cargó, un bit por cada uno. */
typedef struct{u32 scene;u8 parts,who[BC_SLOTS],whole;}BcHave;
static inline void bc_have_none(BcHave *h){u32 i;h->scene=BC_NOTHING;h->parts=h->whole=0;for(i=0;i<BC_SLOTS;i++)h->who[i]=0;}
/* El paquete que falta por cargar para jugar en la escena key con esos personajes, o BC_NOTHING; si es de un personaje, slot es
 * el sitio donde va; si es una escena entera, los que juegan. split: si el archivo de paquetes trae las partes. */
static inline u32 bc_need(const BcHave *h,u32 key,u32 who,u32 split,u32 *slot)
{
    u32 i,w,n=0,left=who,mode;
    if(h->scene==key&&!h->parts&&!(who&~h->whole))return BC_NOTHING;
    for(w=who;w;w&=w-1u)n++;
    if(!split||key>=BC_DEMO||n>BC_SLOTS){*slot=split&&key<BC_DEMO?who:(1u<<BC_PEOPLE)-1u;return key;}
    if(h->parts)for(i=0;i<BC_SLOTS;i++)if(h->who[i])left&=~(1u<<(h->who[i]-1u));
    if(left){                                       /* falta alguno */
        mode=n>2u?3u:2u;i=0;
        if(h->parts!=mode)left=who;
        else{
            while(i<mode&&h->who[i])i++;                                    /* un sitio libre; */
            if(i==mode)for(i=0;i<mode-1u&&((who>>(h->who[i]-1u))&1u);i++);  /* si no, el de uno que ya no juegue */
        }
        for(w=0;!((left>>w)&1u);w++);
        *slot=i;
        return BC_FIGHTER+w+(mode==3u?BC_TRIMMED:0u);
    }
    return h->scene==key?BC_NOTHING:BC_PART+key;
}
/* Ese paquete ya está cargado. */
static inline void bc_got(BcHave *h,u32 pack,u32 slot)
{
    if(pack>=BC_FIGHTER){
        const u8 mode=pack&BC_TRIMMED?3u:2u;
        if(h->parts!=mode){bc_have_none(h);h->parts=mode;}
        h->who[slot]=(u8)((pack&7u)+1u);
    }else if(pack>=BC_PART){
        if(!h->parts){bc_have_none(h);h->parts=2;}
        h->scene=pack-BC_PART;
    }else{bc_have_none(h);h->scene=pack;h->whole=(u8)slot;}
}
/* Si, para cargar ese paquete, lo que se ve no cambia: la escena sigue siendo la misma y solo entra un personaje. */
static inline u32 bc_soft(const BcHave *h,u32 key,u32 pack)
{
    return pack>=BC_FIGHTER&&pack!=BC_NOTHING&&h->scene==key&&h->parts==(pack&BC_TRIMMED?3u:2u);
}
/* EL LETRERO DE UNA CARGA (fase 6, como en The Punisher). NOW LOADING, en el centro, en las de antes de jugar un nivel: al
 * encender, al leer a los elegidos antes del primero (la escena sigue siendo la 0000 y el modo de la partida, FF581D, aún
 * no ha llegado a 1C) y al pasar a otro nivel. PLEASE WAIT, abajo a la derecha, en las de en medio: otra zona del mismo
 * nivel, alguien que entra a media escena, la demostración, el final, la vuelta al título y el otro archivo de paquetes
 * (el idioma). first: es la primera carga desde que se encendió. h: lo que hay cargado antes de esta. key: la escena que
 * hace falta. */
enum{BC_SIGN_LOADING,BC_SIGN_WAIT};
static inline u32 bc_sign(u32 first,const BcHave *h,u32 key,const u8 *ram)
{
    const u32 had=h->scene;
    if(first)return BC_SIGN_LOADING;
    if(key>=BC_DEMO||key==BC_ENDING)return BC_SIGN_WAIT;
    if(had==key)return !key&&ram[0x581d]<0x1cu?BC_SIGN_LOADING:BC_SIGN_WAIT;        /* solo faltan personajes */
    if(!key)return BC_SIGN_WAIT;                                                    /* el título y la pantalla de elegir */
    return had==BC_NOTHING||had>=BC_DEMO||(had>>8)!=(key>>8)?BC_SIGN_LOADING:BC_SIGN_WAIT;
}
#endif
