/* La portada de la versión de Saturn: ver bc_front.h. */
#include "bc_front.h"

/* ---- lo que se mira de la RAM del juego (desplazamientos desde FF0000) ---- */
#define PLAYING(ram) ((ram)[0x58a4])                 /* un bit por jugador que está en la partida */
#define CREDITS(ram,p) ((ram)[0x5863+2*(p)])         /* los créditos de cada uno */
#define TASK(ram,n) ((ram)[0x4b2e + 0x20*(n)]|(ram)[0x4b2f + 0x20*(n)])   /* estado de la tarea n; 0, no hay */
#define TASK_DEMO 2                                  /* la demostración */
#define TASK_COINS 5                                 /* la que mira los créditos y pinta el título */
#define MODE(ram) ((ram)[0x581d])                    /* por dónde va la partida */
#define MODE_BEGIN 0x04                              /* la partida empieza: el juego pone su nivel a cero */
#define MODE_PICK 0x08                               /* la elección de personaje */
#define MODE_PICKED 0x0c                             /* acabada la elección, antes de abrir el primer nivel: aquí se le cambia */
#define MODE_PLAY 0x1c                               /* se está jugando un tramo (lo demás: elegir, abrir y cerrar nivel, pasar de zona, tienda, final) */
#define MODE_BONUS 0x38                              /* el bonus de la rueda con que abre el nivel 5: también se juega (v0.4.8) */
#define PLAYER(ram,p) ((ram)[0x8268+0x140*(p)])      /* el estado de cada jugador: 0, no está en pantalla (no ha entrado, o espera a continuar) */
#define SCENE(ram) (((unsigned)(ram)[0x5934]<<8)|(ram)[0x5d2e])     /* nivel y zona */
enum{SCENE_LAST=0x0604,SCENE_END=0x0600};            /* la zona que sigue al último jefe, y el final: solo se llega a él desde ella (runtime/bc_scene.h) */

enum{BOOT,DEMO,TITLE,READY,STARTING,PLAY,OVER};      /* phase */
enum{SETTLE=12};                /* interrupciones desde que hay demostración hasta que se mira si hay créditos */
enum{TITLE_TIME=48};            /* desde el crédito hasta que el título está pintado del todo */
enum{LEAVE_TIME=60};            /* desde que alguien juega hasta que el título ya no está */
enum{IDLE_TIME=3600};           /* un minuto en Game Start / Options sin tocar nada: vuelve la demostración */
enum{HOLD_TIME=30};             /* medio segundo con LEFT o RIGHT pulsado: las listas de la prueba de sonido corren solas */
enum{NOTICE_TIME=450};          /* lo que dura el aviso de FREE PLAY abierto: siete segundos y medio, sin botones */
enum{NOTICE_TUNE=0x001e};       /* lo que suena con él: la música de final de nivel del juego (5,8 s) */
enum{STAGES_LEVEL=7};           /* la que abre además STAGE SELECT: HARDEST */
enum{ARCADE_TAPS=12};           /* arriba y abajo seis veces */
enum{SEQ_TIME=180};             /* tres segundos entre dos pulsaciones de la secuencia de STAGE SELECT (era uno: con el mando en la
                                 * mano y la secuencia apuntada no daba tiempo, y la B sacaba de las opciones; el usuario, 2026-12-28) */
enum{NOTE_TIME=180};            /* lo que dura el rótulo de ARCADE: tres segundos */
/* Lo que suena con los trucos, elegido por el usuario con la prueba de sonido (2026-12-27), a la manera de The Punisher:
 * al poner ARCADE, el de coger dinero (004E; 004F es la misma muestra); al quitarlo, un grito de muerte (00A4); al abrir
 * STAGE SELECT, un grito de especial (00AC). Los tres van en el juego fijo de muestras, con las voces de exportación y
 * con las japonesas. Si la prueba de sonido no los ofrece, no suena nada. Hasta la v0.4.3 eran 0050, 0091 y 008A. */
enum{ARCADE_ON_SOUND=0x004e,ARCADE_OFF_SOUND=0x00a4,STAGES_SOUND=0x00ac};
/* La voz del título. En la placa es lo que suena al echar la moneda, justo cuando el juego pasa a su título; el menú da
 * el crédito sin moneda y no se oía nunca. Suena al abrirse el menú desde la demostración, y moverse por el menú no la
 * corta mientras dura (SAY_TIME llamadas: 2,5 s). Es del juego fijo (ALWAYS). Petición del usuario, 2026-12-27. */
enum{TITLE_SOUND=0x0050,SAY_TIME=150};
/* Cuando el menú se abre detrás de un reinicio (A+B+C+Start en la partida, el fin de una partida) no se pide al abrirse,
 * sino SAY_WAIT llamadas después (v0.4.8): el juego, que viene de otro nivel, carga los gráficos de su título una
 * interrupción antes, y en la consola la voz sonaba pegada al letrero de la carga (el usuario, con la v0.4.7). La
 * consola no llama mientras lee, así que la voz sale con la carga ya hecha. Desde la demostración no hay carga y se
 * pide al abrirse, como siempre. */
enum{SAY_WAIT=30};
/* La voz del título al final de la presentación la dice el juego solo (orden 0089, sobre el título). En la v0.4.5 se
 * añadía aquí la 0050 detrás de la orden 002E creyendo que esa era la música del título: es la sintonía de la pantalla
 * de Q Sound, y la voz sonaba ahí (el usuario, en su consola, 2026-12-28). Quitado. */
enum{COIN_HOLD=4,COIN_GAP=4};   /* una moneda: la ranura cerrada cuatro barridos (el juego quiere dos por lo menos), y cuatro hasta la siguiente */
enum{UNLOCK_LEVEL=6};           /* la dificultad desde la que pasarse el juego abre FREE PLAY: EXTRA HARD */
enum{FACTORY_CREDITS=4};
enum{PAGE=0x4000};              /* en lo pulsado: se ha soltado L o R sin haber pulsado el otro (pasar de página) */

/* ---- el menú ---- */
enum{MAIN,OPTIONS1,OPTIONS2,STAGES};
enum{STAGE_COUNT=7};
enum{ROW_STAGE=1,ROW_EXIT3=ROW_STAGE+STAGE_COUNT};      /* STAGE SELECT: una fila por nivel (v0.4.7) y EXIT */
enum{ROW_HEADING,ROW_DIFFICULTY,ROW_LIVES,ROW_EXTEND,ROW_CREDITS,ROW_PLAYERS,ROW_LANGUAGE,ROW_VOICES,ROW_REGION,ROW_EXIT1};
enum{ROW_SPECIAL=1,ROW_ATTACK,ROW_JUMP,ROW_MUSIC,ROW_SOUND,ROW_SET,ROW_MEMORY,ROW_EXIT2};
/* SOUND SET (v0.4.8): los sonidos de qué zona ofrece la fila SOUNDS. 0, los que hay cargados con el menú (MENU); si no,
 * los de una zona del juego, como van en ella: cada zona lleva sus muestras, con su calidad. Quien llama pide los de
 * bcf_sound_key en vez de los de la escena mientras el menú está abierto. */
static const unsigned short SET_KEY[]={0x0000,0x0100,0x0101,0x0102,0x0200,0x0201,0x0202,0x0300,0x0301,0x0302,0x0303,
                                       0x0400,0x0401,0x0402,0x0403,0x0404,0x0405,0x0500,0x0501,0x0502,
                                       0x0600,0x0601,0x0602,0x0603,0x0604};
enum{SETS=sizeof SET_KEY/sizeof SET_KEY[0]};
enum{STAY,GAME_START,CLOSE,DO_MEMORY,DO_SOUND};
enum{NAME_AT=6,VALUE_AT=22,FIRST_ROW=4,EXIT_ROW=23};
enum{PLAY_ROW=18,OPTIONS_ROW=21,RIGHTS_ROW=24};      /* la última, la línea de los derechos del título del juego */
enum{NOTICE_ROW=19};
enum{NOTE_ROW=25};                                   /* el rótulo de ARCADE, debajo de EXIT */                                 /* el aviso de FREE PLAY abierto, en lugar de las dos primeras */

void bcf_defaults(BcfSettings *s)
{
    s->difficulty=3;s->lives=5;s->extend=7;s->credits=FACTORY_CREDITS;s->players=0;s->language=0;s->voices=0;s->region=4;
    s->button[BCF_SPECIAL]=0;s->button[BCF_ATTACK]=1;s->button[BCF_JUMP]=2;        /* A, B y C: como en The Punisher */
    s->unlocked=0;
}
void bcf_console(BcfSettings *s,unsigned language,const BcfMenu *m)
{
    unsigned i;
    bcf_defaults(s);
    if(language==3u)s->language=1;
    if(language!=5u)return;
    s->language=3;s->voices=1;
    for(i=0;i<m->regions;i++)if(!m->region[i])s->region=0;
}
int bcf_fit(BcfSettings *s,const BcfMenu *m)
{
    unsigned i,found=s->region==4u;
    if(s->difficulty>7u||s->lives>7u||s->extend>7u||s->credits>9u||s->players>1u||s->language>3u||s->voices>1u||s->unlocked>3u)return 0;
    for(i=0;i<BCF_ACTIONS;i++)if(s->button[i]>=BCF_BUTTONS)return 0;
    for(i=0;i<m->regions;i++)found|=m->region[i]==s->region;
    if(!found)s->region=4;
    if(!s->credits&&!(s->unlocked&1u))s->credits=FACTORY_CREDITS;    /* FREE PLAY sin abrir no se guarda */
    return 1;
}
/* Los que el juego lee al encender. */
static int reset_needed(const BcfSettings *a,const BcfSettings *b)
{
    return a->difficulty!=b->difficulty||a->lives!=b->lives||a->extend!=b->extend||a->players!=b->players||
           a->language!=b->language||a->voices!=b->voices||a->region!=b->region;
}
static int row_there(const BcfMenu *m,unsigned row)
{
    if(m->screen==STAGES)return 1;
    if(m->screen==OPTIONS1)return row!=ROW_REGION||m->regions>1u;
    return row==ROW_MUSIC?m->musics!=0:row==ROW_SOUND?m->sounds!=0:row==ROW_SET?m->sounds!=0||m->set:row==ROW_MEMORY?m->memory:1;
}
static unsigned turn(unsigned value,unsigned count,int back){return (value+(back?count-1u:1u))%count;}
static unsigned last_row(const BcfMenu *m){return m->screen==OPTIONS1?ROW_EXIT1:m->screen==OPTIONS2?ROW_EXIT2:ROW_EXIT3;}
static int stages_there(const BcfMenu *m){return m->stages||(m->settings.unlocked&2u);}
static int sound_there(const BcfMenu *m,unsigned code)
{
    unsigned i;
    for(i=0;i<m->sounds;i++)if(m->sound[i]==code)return 1;
    return 0;
}
/* pressed: lo que se acaba de pulsar, de todos los mandos juntos (y PAGE). both: L y R están pulsados los dos.
 * Devuelve lo que hay que hacer. */
static int menu_step(BcfMenu *m,unsigned pressed,int both)
{
    static const unsigned char pairs[8]={4,0,5,1,6,2,7,3};       /* las parejas de vidas, de menos a más */
    BcfSettings *s=&m->settings;
    const int ok=(pressed&(BCF_START|BCF_A|BCF_C))!=0,back=(pressed&BCF_LEFT)!=0,sideways=(pressed&(BCF_LEFT|BCF_RIGHT))!=0;
    unsigned last,i;
    if(m->screen==MAIN){
        if(pressed&(BCF_UP|BCF_DOWN))m->row^=1u;
        if(pressed&BCF_B)return CLOSE;
        if(ok){if(!m->row){m->stage=0;return GAME_START;}m->screen=OPTIONS1;m->row=ROW_DIFFICULTY;}     /* GAME START: desde el nivel 1 */
        return STAY;
    }
    if(both){                   /* con L y R mantenidos no se mueve nada: solo sale FREE PLAY, con RIGHT estando en 9 */
        if(m->screen==OPTIONS1&&m->row==ROW_CREDITS&&(pressed&BCF_RIGHT)&&s->credits==9u&&!m->arcade)s->credits=0;
        return STAY;
    }
    last=last_row(m);
    if((pressed&BCF_B)||(ok&&m->row==last)){m->screen=MAIN;m->row=1;m->set=0;return STAY;}       /* y los sonidos del título otra vez */
    if((pressed&PAGE)||(sideways&&m->row==ROW_HEADING)){        /* OPTIONS 1, OPTIONS 2 y, si está abierta, STAGE SELECT, en redondo */
        m->screen=(unsigned char)(OPTIONS1+turn(m->screen-(unsigned)OPTIONS1,stages_there(m)?3u:2u,back&&!(pressed&PAGE)));
        m->row=ROW_HEADING;m->memory_note=0;
        return STAY;
    }
    if(pressed&BCF_UP)do m->row=(unsigned char)(m->row?m->row-1u:last);while(!row_there(m,m->row));
    if(pressed&BCF_DOWN)do m->row=(unsigned char)(m->row<last?m->row+1u:0u);while(!row_there(m,m->row));
    if(m->screen==STAGES){
        if(ok&&m->row>=ROW_STAGE&&m->row<ROW_EXIT3){m->stage=(unsigned char)(m->row-ROW_STAGE);return GAME_START;}   /* la partida, en ese nivel */
        return STAY;
    }
    if(sideways&&m->screen==OPTIONS1)switch(m->row){
        case ROW_DIFFICULTY:s->difficulty=(unsigned char)turn(s->difficulty,8,back);break;
        case ROW_LIVES:for(i=0;i<8u&&pairs[i]!=s->lives;i++){}s->lives=pairs[turn(i&7u,8,back)];break;
        case ROW_EXTEND:s->extend=(unsigned char)turn(s->extend,8,back);break;
        case ROW_CREDITS:       /* de 1 a 9 en redondo; FREE PLAY (0), si está abierto, uno más a la derecha del 9 */
            if(m->arcade)break;                                 /* con ARCADE no hay créditos del menú */
            if(s->unlocked&1u)s->credits=(unsigned char)turn(s->credits,10,back);
            else s->credits=(unsigned char)(s->credits?1u+turn(s->credits-1u,9,back):back?9u:1u);
            break;
        case ROW_PLAYERS:s->players^=1u;break;
        case ROW_LANGUAGE:s->language=(unsigned char)turn(s->language,4,back);break;
        case ROW_VOICES:s->voices^=1u;break;
        case ROW_REGION:for(i=0;i+1u<m->regions&&m->region[i]!=s->region;i++){}s->region=m->region[turn(i,m->regions,back)];break;
        default:break;
    }
    else if(sideways)switch(m->row){
        case ROW_SPECIAL:case ROW_ATTACK:case ROW_JUMP:
            {unsigned char *b=&s->button[m->row-ROW_SPECIAL];*b=(unsigned char)turn(*b,BCF_BUTTONS,back);}break;
        case ROW_MUSIC:m->music_at=(unsigned short)turn(m->music_at,m->musics,back);break;
        case ROW_SOUND:m->sound_at=(unsigned short)turn(m->sound_at,m->sounds,back);break;
        case ROW_SET:m->set=(unsigned char)turn(m->set,SETS+1u,back);m->sound_at=0;break;      /* la lista llega al cargarse */
        case ROW_MEMORY:m->memory_load^=1u;m->memory_note=0;break;
        default:break;
    }
    else if(ok&&m->screen==OPTIONS2){
        if(m->row==ROW_MUSIC){m->play=m->music[m->music_at];return DO_SOUND;}
        if(m->row==ROW_SOUND){m->play=m->sound[m->sound_at];return DO_SOUND;}
        if(m->row==ROW_MEMORY)return DO_MEMORY;
    }
    return STAY;
}

/* ---- la rejilla ---- */
/* La letra alta del juego, con borde: dos casillas por letra, la de abajo 0x10 más allá, en el orden del ASCII. */
static void put(BcFront *f,unsigned x,unsigned y,const char *text,int lit)
{
    for(;*text&&x<BCF_COLS&&y+1u<BCF_ROWS;text++,x++){
        unsigned c=(unsigned char)*text-0x20u,code=(0x80u+((c>>4)<<5)+(c&15u))|(lit?BCF_LIT:0u);
        if(!c||c>=0x60u)continue;
        f->cell[y*BCF_COLS+x]=(unsigned short)code;f->cell[(y+1u)*BCF_COLS+x]=(unsigned short)(code+0x10u);
    }
}
static void centred(BcFront *f,unsigned y,const char *text,int lit)
{
    unsigned n=0;
    while(text[n])n++;
    put(f,(BCF_COLS-n)/2u,y,text,lit);
}
static void line(BcFront *f,unsigned y,const char *name,const char *value,int lit)
{
    if(lit)put(f,NAME_AT-2u,y,"-",1);
    put(f,NAME_AT,y,name,lit);put(f,VALUE_AT,y,value,lit);
}
static void draw_options1(BcFront *f)
{
    static const char *const name[]={"DIFFICULTY","LIVES","EXTEND","CREDITS","PLAYERS","LANGUAGE","VOICES","REGION"};
    static const char *const level[8]={"EXTRA EASY","VERY EASY","EASY","NORMAL","HARD","VERY HARD","EXTRA HARD","HARDEST"};
    static const char *const lives[8]={"1 - CONTINUE 2","2 - CONTINUE 3","3 - CONTINUE 4","5 - CONTINUE 6","1","2","3","5"};
    static const char *const extend[8]={"500000 ONLY","800000 ONLY","1200000 ONLY","500000 EVERY 600000","EVERY 800000",
                                        "1200000 EVERY 1000000","1500000 EVERY 1200000","NO EXTEND"};
    static const char *const credits[10]={"FREE PLAY","1","2","3","4","5","6","7","8","9"};
    static const char *const language[4]={"ENGLISH","SPANISH","PORTUGUESE","JAPANESE"};
    const BcfSettings *s=&f->menu.settings;const char *value[8];unsigned row,y=FIRST_ROW;
    value[0]=level[s->difficulty&7u];value[1]=lives[s->lives&7u];value[2]=extend[s->extend&7u];value[3]=f->menu.arcade?"ADD WITH L OR R":credits[s->credits%10u];
    value[4]=s->players?"4 (MULTITAP)":"2";value[5]=language[s->language&3u];value[6]=s->voices?"JAPAN":"EXPORT";
    value[7]=s->region==0u?"JAPAN":s->region==2u?"ASIA":"EUROPE";
    for(row=ROW_DIFFICULTY;row<ROW_EXIT1;row++){
        if(!row_there(&f->menu,row))continue;
        line(f,y,name[row-ROW_DIFFICULTY],value[row-ROW_DIFFICULTY],f->menu.row==row);y+=2u;
    }
}
static void draw_options2(BcFront *f)
{
    static const char *const action[BCF_ACTIONS]={"SPECIAL","ATTACK","JUMP"};
    static const char button[BCF_BUTTONS][2]={"A","B","C","X","Y","Z"};
    static const char *const note[6]={"","OK","NO DATA","NO SPACE","FAILED","NO MEMORY"};
    const BcfMenu *m=&f->menu;unsigned i;
    put(f,NAME_AT,FIRST_ROW,"CONTROLS",0);
    for(i=0;i<BCF_ACTIONS;i++){
        const int lit=m->row==ROW_SPECIAL+i;unsigned y=FIRST_ROW+2u+2u*i;
        if(lit)put(f,NAME_AT+2u,y,"-",1);
        put(f,NAME_AT+4u,y,button[m->settings.button[i]%BCF_BUTTONS],lit);put(f,VALUE_AT,y,action[i],lit);
    }
    for(i=0;i<2u;i++)if(row_there(m,ROW_MUSIC+i)){                /* por los códigos del juego */
        const unsigned v=i?m->sound[m->sound_at]:m->music[m->music_at];char code[5];unsigned k;
        for(k=0;k<4u;k++){unsigned d=(v>>(12u-4u*k))&15u;code[k]=(char)(d<10u?'0'+d:'A'+d-10u);}
        code[4]=0;
        line(f,14u+2u*i,i?"SOUNDS":"MUSIC",code,m->row==ROW_MUSIC+i);
    }
    if(row_there(m,ROW_SET)){
        char name[10]="STAGE 1";
        if(m->set){
            const unsigned key=SET_KEY[m->set-1u];
            name[6]=(char)('1'+(key>>8));
            if(key>>8){name[7]='-';name[8]=(char)('1'+(key&15u));name[9]=0;}
        }
        line(f,18,"SOUND SET",m->set?name:"MENU",m->row==ROW_SET);
    }
    if(row_there(m,ROW_MEMORY)){
        line(f,20,"SYSTEM MEMORY",m->memory_load?"LOAD":"SAVE",m->row==ROW_MEMORY);
        put(f,VALUE_AT+6u,20,note[m->memory_note<6u?m->memory_note:0u],0);
    }
}
/* Con la letra pequeña del juego, cuyo código es el del ASCII: una casilla por letra. */
static void put_small(BcFront *f,unsigned x,unsigned y,const char *text,int lit)
{
    for(;*text&&x<BCF_COLS&&y<BCF_ROWS;text++,x++)
        if(*text!=' ')f->cell[y*BCF_COLS+x]=(unsigned short)((unsigned char)*text|(lit?BCF_LIT:0u));
}
/* El rótulo de entrada del nivel k (0 a 6) como lo tiene el programa (BCF_TITLES_*), sin su línea STAGE n, en dos
 * líneas de TITLE_COLS letras como mucho: las suyas si caben y, si no, partido por un espacio. Las letras con acento
 * del programa, sin él: la letra pequeña no los tiene. Devuelve 0 si lo que hay no tiene la forma de la tabla (otro
 * programa): entonces no se pone nada. */
enum{TITLE_AT=12,TITLE_COLS=BCF_COLS-TITLE_AT,TITLE_MAX=72};
enum{STAGE_STEP=3,STAGES_EXIT_ROW=25};              /* una fila en blanco entre nivel y nivel, y EXIT debajo del último */
static unsigned title_word(const unsigned char *p){return ((unsigned)p[0]<<8)|p[1];}
static int title_lines(const unsigned char *table,unsigned k,char out[2][TITLE_COLS+1])
{
    char text[TITLE_MAX+1];unsigned at=title_word(table+2u*k),n,i,len=0,cut=0,first=0;const unsigned char *p;
    out[0][0]=out[1][0]=0;
    if(title_word(table)!=0x12u||at<0x12u||at>0x400u)return 0;
    n=title_word(table+at-2u);p=table+at;
    if(n>TITLE_MAX)return 0;
    for(i=0;len<TITLE_MAX;i++,p+=2){
        const unsigned w=title_word(p);unsigned c=w&0xffu;
        if(w==0x0800u)break;
        if(!w){                                      /* otra línea */
            if(k&&!first){first=1;len=0;continue;}   /* la de STAGE n */
            while(len&&text[len-1u]==' ')len--;
            if(len&&!cut)cut=len;
            if(len)text[len++]=' ';
            continue;
        }
        if(w>>8!=0xafu)return 0;
        if(c!=0x20u){
            if(c>=0x30u&&c<0x8fu)c-=0x10u;
            else c=c==0xb5u||c==0xb7u?'o':c==0xd6u?'a':c==0xd8u?'c':c==0xc5u?'A':' ';
        }
        text[len++]=(char)c;
    }
    while(len&&text[len-1u]==' ')len--;
    text[len]=0;
    if(len>TITLE_COLS&&(!cut||cut>TITLE_COLS||len-cut-1u>TITLE_COLS))       /* sus líneas no caben: por el último espacio que quepa */
        for(cut=0,i=0;i<=TITLE_COLS&&i<len;i++)if(text[i]==' ')cut=i;
    if(len<=TITLE_COLS&&!cut){for(i=0;i<len;i++)out[0][i]=text[i];out[0][len]=0;return 1;}
    if(!cut)cut=TITLE_COLS;
    for(i=0;i<cut&&i<TITLE_COLS;i++)out[0][i]=text[i];
    out[0][i]=0;
    for(i=0,n=cut+(text[cut]==' ');n<len&&i<TITLE_COLS;i++,n++)out[1][i]=text[n];
    out[1][i]=0;
    return 1;
}
/* STAGE SELECT: una fila por nivel, con su rótulo de entrada al lado en letra pequeña (v0.4.7), en el idioma de los
 * textos; en japonés, que no los tiene en esta letra, sin rótulos (v0.4.8: el usuario no quiere ahí los ingleses). */
static void draw_stages(BcFront *f)
{
    char name[8]="STAGE 1",title[2][TITLE_COLS+1];unsigned i;
    const unsigned language=f->menu.settings.language;const unsigned char *table=language<3u?f->menu.titles[language]:0;
    for(i=0;i<STAGE_COUNT;i++){
        const int lit=f->menu.row==ROW_STAGE+i;const unsigned y=FIRST_ROW+STAGE_STEP*i;
        name[6]=(char)('1'+i);
        if(lit)put(f,NAME_AT-4u,y,"-",1);
        put(f,NAME_AT-2u,y,name,lit);
        if(table&&title_lines(table,i,title)){put_small(f,TITLE_AT,y,title[0],lit);put_small(f,TITLE_AT,y+1u,title[1],lit);}
    }
}
static void draw(BcFront *f)
{
    unsigned i;const BcfMenu *m=&f->menu;
    for(i=0;i<BCF_ROWS*BCF_COLS;i++)f->cell[i]=0;
    f->redraw=1;f->dim=(unsigned char)(f->menu_on&&m->screen!=MAIN);
    if(!f->dim)for(i=RIGHTS_ROW*BCF_COLS;i<(RIGHTS_ROW+1u)*BCF_COLS;i++)f->cell[i]=BCF_KEEP;
    if(!f->menu_on)return;
    if(m->screen==MAIN){
        if(f->notice==2u){
            if(f->gained==3u){centred(f,PLAY_ROW,"FREE PLAY UNLOCKED",1);centred(f,OPTIONS_ROW,"STAGE SELECT UNLOCKED",1);}
            else centred(f,NOTICE_ROW,f->gained&2u?"STAGE SELECT UNLOCKED":"FREE PLAY UNLOCKED",1);
            return;
        }
        centred(f,PLAY_ROW,"GAME START",m->row==0);centred(f,OPTIONS_ROW,"OPTIONS",m->row==1);
        put(f,m->row?16u:15u,m->row?OPTIONS_ROW:PLAY_ROW,"-",1);
        return;
    }
    centred(f,1,m->screen==OPTIONS1?"- OPTIONS 1 -":m->screen==OPTIONS2?"- OPTIONS 2 -":"- STAGE SELECT -",m->row==ROW_HEADING);
    if(m->screen==OPTIONS1)draw_options1(f);else if(m->screen==OPTIONS2)draw_options2(f);else draw_stages(f);
    if(m->screen==STAGES){                          /* su lista va dos columnas más a la izquierda, para que quepan los rótulos */
        if(m->row==last_row(m))put(f,NAME_AT-4u,STAGES_EXIT_ROW,"-",1);
        put(f,NAME_AT-2u,STAGES_EXIT_ROW,"EXIT",m->row==last_row(m));
    }else line(f,EXIT_ROW,"EXIT","",m->row==last_row(m));
    if(f->note){                                    /* abajo a la derecha */
        const char *text=f->note==1u?"ARCADE MODE ENABLED":"ARCADE MODE DISABLED";unsigned n=0;
        while(text[n])n++;
        put(f,BCF_COLS-1u-n,NOTE_ROW,text,1);
    }
}

void bcf_redraw(BcFront *f){draw(f);}

/* ---- el juego por debajo ---- */
int bcf_running(const BcFront *f){return f->phase!=BOOT;}
int bcf_playing(const BcFront *f){return f->phase>=STARTING;}
int bcf_paused(const BcFront *f){return f->paused;}
unsigned bcf_sound_key(const BcFront *f,unsigned key){return f->menu_on&&f->menu.set?SET_KEY[f->menu.set-1u]:key;}
static void go(BcFront *f,unsigned phase){f->phase=(unsigned char)phase;f->clock=0;}
static unsigned again(BcFront *f,unsigned cover)
{
    unsigned k;
    f->cover=(unsigned char)cover;f->quiet=1;f->idle=0;f->grid_on=(unsigned char)(cover==BCF_STILL);
    f->scores=(unsigned char)bcf_running(f);f->paused=0;f->force=0;
    f->arcade_run=f->menu.arcade;                   /* el juego arranca con las monedas como estén ahora */
    for(k=0;k<BCF_PADS;k++)f->coin[k]=f->owed[k]=0;
    go(f,BOOT);
    return BCF_RESTART;
}
static void menu_open(BcFront *f,unsigned row)
{
    f->menu.settings=f->game;f->menu.screen=MAIN;f->menu.row=(unsigned char)row;f->menu.memory_load=0;f->menu.memory_note=0;f->menu.set=0;f->say_wait=0;
    f->menu_on=1;f->open=0;f->idle=0;f->testing=0;
    if(f->notice==1u){f->notice=2;f->noticed=0;}
    draw(f);
}
void bcf_open(BcFront *f,const BcfSettings *s)
{
    f->game=*s;f->cover=BCF_SEEN;f->quiet=0;f->paused=0;
    go(f,BOOT);
}
/* ARCADE: L o R de un mando es una moneda en la ranura de ese jugador. coins_in apunta las que se echan; coins_out
 * las va metiendo de una en una por su bit de la palabra de sistema de la placa, que es a 0 cuando hay moneda. */
static void coins_in(BcFront *f,const unsigned *edge,unsigned players)
{
    unsigned i;
    for(i=0;i<players;i++)if((edge[i]&(BCF_L|BCF_R))&&f->owed[i]<9u)f->owed[i]++;
}
static unsigned coins_out(BcFront *f,unsigned players,unsigned *out)
{
    unsigned i,busy=0;
    for(i=0;i<players;i++){
        if(!f->coin[i]&&f->owed[i]){f->owed[i]--;f->coin[i]=COIN_HOLD+COIN_GAP;}
        if(f->coin[i]){if(f->coin[i]>COIN_GAP)out[2]&=~(0x1000u<<i);f->coin[i]--;busy=1;}
    }
    return busy;
}
unsigned bcf_step(BcFront *f,const unsigned short *pad,const unsigned char *ram,unsigned *out)
{
    enum{RESET=BCF_A|BCF_B|BCF_C|BCF_START,SIDES=BCF_L|BCF_R};
    const unsigned players=f->game.players?4u:2u;
    unsigned i,k,pressed=0,start=0,result=BCF_GO,now[BCF_PADS],edge[BCF_PADS],sides=0,were=0,toggle=0;
    out[0]=out[1]=out[2]=0xffffu;out[3]=0;f->force=0;
    for(i=0;i<BCF_PADS;i++){
        const unsigned down=pad[i]&~(unsigned)f->held[i];
        if(f->menu_on&&(down&(BCF_START|BCF_A|BCF_C)))f->who=(unsigned char)i;
        if((down&RESET)&&(pad[i]&RESET)==RESET&&!f->menu_on&&f->cover==BCF_SEEN&&f->phase!=BOOT){    /* A+B+C+Start: al menú */
            for(k=0;k<BCF_PADS;k++)f->held[k]=pad[k];
            f->open=1;f->want=0;
            return again(f,BCF_BLACK);
        }
        pressed|=down;start|=down&BCF_START;edge[i]=down;
        were|=f->held[i];sides|=pad[i];
        f->held[i]=pad[i];f->stale[i]&=pad[i];now[i]=pad[i]&~(unsigned)f->stale[i];
    }
    sides&=SIDES;were&=SIDES;
    if(sides==SIDES)f->chord=1;
    if((were&~sides)&&!f->chord)pressed|=PAGE;      /* se suelta L o R y no se ha pulsado el otro: otra página */
    if(!sides)f->chord=0;
    if(f->clock<0xffffu)f->clock++;

    if(f->menu_on){
        BcfMenu *m=&f->menu;
        unsigned at,sound=0;const unsigned held=(pad[0]|pad[1]|pad[2]|pad[3])&(BCF_LEFT|BCF_RIGHT);
        int r;
        if(m->screen!=MAIN&&f->notice!=2u){          /* los trucos, en las opciones */
            static const unsigned short seq[7]={BCF_R,BCF_Y,BCF_L,BCF_X,BCF_A,BCF_B,BCF_R};
            const unsigned b=pressed&~(unsigned)PAGE;
            if(sides!=SIDES)f->taps=0;              /* ARCADE: con L y R mantenidos, arriba y abajo seis veces */
            else if(b&~(unsigned)SIDES){
                if((b&~(unsigned)SIDES)!=((f->taps&1u)?(unsigned)BCF_DOWN:(unsigned)BCF_UP))f->taps=0;
                else if(++f->taps>=ARCADE_TAPS){
                    f->taps=0;m->arcade^=1u;f->note=(unsigned char)(m->arcade?1u:2u);f->note_clock=0;
                    sound=m->arcade?ARCADE_ON_SOUND:ARCADE_OFF_SOUND;draw(f);
                }
            }
            if(f->seq&&++f->seq_clock>SEQ_TIME)f->seq=0;       /* STAGE SELECT: R Y L X A B R */
            if(b){
                if(b!=seq[f->seq])f->seq=(unsigned char)(b==seq[0]);
                else{
                    if(f->seq)f->chord=1;           /* ni L ni la última R pasan de página al soltarlas */
                    if(f->seq>=4u)pressed&=~b;      /* A y B, detrás de R Y L X, no hacen lo suyo */
                    if(++f->seq>=7u){
                        f->seq=0;
                        if(!stages_there(m)){m->stages=1;sound=STAGES_SOUND;}
                        m->screen=STAGES;m->row=(unsigned char)(ROW_STAGE+m->stage%STAGE_COUNT);m->memory_note=0;draw(f);
                    }
                }
                f->seq_clock=0;
            }
            if(sound&&sound_there(m,sound)){m->play=(unsigned short)sound;f->testing=1;result=BCF_SOUND;}
        }else{f->taps=0;f->seq=0;}
        if(f->note&&++f->note_clock>=NOTE_TIME){f->note=0;draw(f);}
        at=m->screen*16u+m->row;
        if(f->notice==2u){                          /* el aviso: hasta que se quita no atiende a los botones */
            pressed=0;
            if(++f->noticed>=NOTICE_TIME){f->notice=0;f->testing=0;result=BCF_QUIET;draw(f);}
        }
        if(!held||pressed||m->screen!=OPTIONS2||(m->row!=ROW_MUSIC&&m->row!=ROW_SOUND))f->hold=0;
        else if(++f->hold>=HOLD_TIME&&!(f->hold&3u))pressed=held;
        r=menu_step(m,pressed,sides==SIDES);
        if(r==GAME_START&&m->arcade)r=CLOSE;        /* con ARCADE no hay créditos que dar: el juego, a su demostración */
        if(pad[0]|pad[1]|pad[2]|pad[3])f->idle=0;
        else if(m->screen==MAIN&&++f->idle>IDLE_TIME)r=CLOSE;
        if(pressed)draw(f);
        if(f->say_wait&&(r!=STAY||f->testing))f->say_wait=0;         /* ya se va, o suena otra cosa: no se dice */
        else if(f->say_wait&&!--f->say_wait&&sound_there(m,TITLE_SOUND)){m->play=TITLE_SOUND;f->testing=1;f->saying=SAY_TIME+1u;result=BCF_SOUND;}
        if(f->saying)f->saying--;
        if(f->testing&&(r==GAME_START||r==CLOSE||(at!=m->screen*16u+m->row&&!f->saying))){f->testing=0;f->saying=0;result=BCF_QUIET;}
        if(r==DO_SOUND){f->testing=1;return BCF_SOUND;}
        if(r==DO_MEMORY){f->redraw=1;return BCF_MEMORY;}
        if(r==CLOSE||r==GAME_START){
            /* El juego no sale solo de su título; y con ARCADE cambiado arranca otra vez, con las monedas como tocan. */
            const int restart=r==CLOSE||reset_needed(&m->settings,&f->game)||m->arcade!=f->arcade_run;
            f->game=m->settings;f->menu_on=0;f->open=0;f->want=(unsigned char)(r==GAME_START);
            if(f->notice==2u)f->notice=0;
            f->note=0;
            for(i=0;i<BCF_PADS;i++)f->stale[i]=pad[i];
            if(restart)return again(f,BCF_BLACK);
            if(f->phase!=READY)f->cover=BCF_BLACK;                 /* aún está arrancando detrás */
            draw(f);
        }else if(m->screen==MAIN&&!pressed&&reset_needed(&m->settings,&f->game)){
            /* De vuelta en Game Start / Options con un ajuste de los que se leen al encender: el juego se reinicia
             * ya, detrás del menú (en la llamada siguiente a la que lo ha pintado). */
            f->game=m->settings;f->open=1;
            return again(f,f->cover==BCF_SEEN?BCF_STILL:f->cover);
        }
    }

    switch(f->phase){
    case BOOT:                  /* un botón acorta las pantallas de aviso, que miran el primero del primer jugador */
        if(f->cover!=BCF_SEEN||(now[0]|now[1]|now[2]|now[3])>=BCF_A)out[0]&=~0x10u;
        if(TASK(ram,TASK_DEMO)&&TASK(ram,TASK_COINS))go(f,DEMO);
        break;
    case DEMO:
        if(f->clock<SETTLE)break;
        if(f->menu.arcade&&!f->menu_on&&!f->open&&!f->want){       /* ARCADE: monedas con L y R; con créditos, Start es del juego */
            unsigned any;
            f->cover=BCF_SEEN;f->quiet=0;
            coins_in(f,edge,players);any=coins_out(f,players,out);
            for(i=0;i<players;i++){any|=CREDITS(ram,i);if(CREDITS(ram,i)&&(now[i]&BCF_START))out[2]&=~(0x0100u<<i);}
            if(PLAYING(ram)){f->honest=0;f->scene=0;f->staged=0;go(f,PLAY);break;}
            if(any)break;
        }
        if(!f->open&&!f->want){f->cover=BCF_SEEN;f->quiet=0;if(start||f->notice==1u)f->open=1;}     /* con el aviso por dar, el menú se abre solo */
        if(f->open||f->want){                                      /* un crédito al primer jugador: el juego va a su título */
            out[3]=2;f->grid_on=1;
            if(!f->menu_on)draw(f);
            go(f,TITLE);
        }
        break;
    case TITLE:
        if(f->clock<TITLE_TIME)break;
        go(f,READY);
        if(!f->want){
            /* El título está pintado y el menú encima. Vuelve a oírse (después de un reinicio seguía callado, y con él
             * la prueba de sonido): lo que ha sonado al arrancar ya ha pasado. */
            const int first=!f->menu_on,covered=f->cover!=BCF_SEEN;
            f->cover=BCF_SEEN;if(first)menu_open(f,0);f->open=0;f->quiet=0;
            if(f->notice==2u&&!f->noticed){f->menu.play=NOTICE_TUNE;f->testing=1;result=BCF_SOUND;}
            else if(first&&covered)f->say_wait=SAY_WAIT;
            else if(first&&sound_there(&f->menu,TITLE_SOUND)){f->menu.play=TITLE_SOUND;f->testing=1;f->saying=SAY_TIME;result=BCF_SOUND;}
        }
        /* sigue */
    case READY:
        if(!f->want)break;
        go(f,STARTING);
        /* sigue */
    case STARTING:              /* los créditos de cada uno y el Start de quien ha elegido Game Start */
        if(!f->clock){for(i=0;i<players;i++)out[3]|=((f->game.credits?f->game.credits:9u)+1u)<<(4u*i);break;}
        i=f->who<players?f->who:0u;
        if((f->clock&15u)>=2u&&(f->clock&15u)<8u)out[2]&=~(0x0100u<<i);
        if(PLAYING(ram)){           /* vale para abrir cosas la que empieza con los créditos contados y en el nivel 1 */
            f->want=0;f->quiet=0;f->honest=(unsigned char)(f->game.credits!=0u&&!f->menu.stage);f->scene=0;f->staged=0;go(f,PLAY);
        }
        break;
    case PLAY:
    case OVER:
        if(f->clock>=LEAVE_TIME){f->grid_on=0;f->cover=BCF_SEEN;}
        for(i=0,k=0;i<BCF_PADS;i++){
            unsigned b=now[i]&15u,a;static const unsigned char does[BCF_ACTIONS]={0x30,0x10,0x20};
            for(a=0;a<BCF_ACTIONS;a++)if(now[i]&((unsigned)BCF_A<<f->game.button[a]))b|=does[a];
            k|=b<<(8u*i);
            /* El Start de quien está en pantalla mientras se juega un tramo es la pausa, y el juego no lo ve. De la
             * pausa saca el Start de cualquiera; el de quien no está en pantalla, además, le llega al juego. */
            {const int own=f->phase==PLAY&&i<players&&(MODE(ram)==MODE_PLAY||MODE(ram)==MODE_BONUS)&&PLAYER(ram,i);
             if(own||(f->paused&&i<players))toggle|=edge[i]&BCF_START;
             if(!own&&(now[i]&BCF_START))out[2]&=~(0x0100u<<i);}
        }
        if(f->menu.arcade)coins_in(f,edge,players);     /* también en pausa: entran al seguir */
        out[0]=~k&0xffffu;out[1]=~(k>>16)&0xffffu;
        if(toggle&&!f->no_pause)f->paused^=1u;
        if(f->paused)return BCF_PAUSE;              /* la RAM del juego no se mueve: no hay nada más que mirar */
        if(f->phase==PLAY){
            const unsigned scene=SCENE(ram);
            /* El nivel del STAGE SELECT: una vez, en cuanto el juego acaba la elección de personaje. Se le sigue el paso
             * desde que empieza la partida: el modo que haya quedado de la anterior, o de la demostración, no cuenta. */
            if(f->staged<3u){
                const unsigned mode=MODE(ram);
                if(f->staged==0u){if(mode==MODE_BEGIN)f->staged=1;}
                else if(f->staged==1u){if(mode==MODE_PICK)f->staged=2;}
                else if(mode!=MODE_PICK){f->staged=3;if(mode==MODE_PICKED)f->force=f->menu.stage;}
            }
            if(!PLAYING(ram)){                      /* ya no juega nadie: sin créditos vuelve la demostración (con ARCADE, los que queden son suyos) */
                if(!f->menu.arcade)out[3]=0x1111;
                f->force=0;go(f,OVER);
            }
            else{
                int beaten=scene==SCENE_END&&f->scene==SCENE_LAST;  /* el juego entra en su final con alguien jugando */
                if(!f->game.credits&&!f->menu.arcade)for(i=0;i<players;i++)if(CREDITS(ram,i)<9u)out[3]|=10u<<(4u*i);
                if(f->unlock_test&&f->clock==f->unlock_test)beaten=1;
                else if(!f->honest||f->game.difficulty<UNLOCK_LEVEL)beaten=0;
                if(beaten){                         /* EXTRA HARD abre FREE PLAY; HARDEST, además, STAGE SELECT */
                    const unsigned gain=(f->game.difficulty>=STAGES_LEVEL?3u:1u)&~(unsigned)f->game.unlocked;
                    if(gain){f->game.unlocked|=(unsigned char)gain;f->gained=(unsigned char)gain;f->notice=1;result=BCF_UNLOCK;}
                }
            }
            f->scene=(unsigned short)scene;
        }else if(f->menu.arcade&&PLAYING(ram)){f->honest=0;f->scene=0;f->staged=0;go(f,PLAY);}      /* otra partida con las monedas que quedaban */
        else if(TASK(ram,TASK_DEMO)&&TASK(ram,TASK_COINS))go(f,DEMO);
        if(f->menu.arcade)coins_out(f,players,out);
        break;
    default:break;
    }
    return result;
}

/* ---- el archivo de la memoria de la consola ----
 * "BCS2", los ajustes (doce bytes, en el orden de aquí; el último, FREE PLAY abierto), ceros hasta el 20, la
 * clasificación y la suma. La versión anterior, "BCS1", tenía once: sin el último, y con los tres botones en el orden
 * de entonces (ataque, salto y los dos a la vez). */
enum{FILE_SETTINGS=4,FILE_UNLOCKED=11,FILE_SCORES=20,FILE_SUM=FILE_SCORES+BCF_SCORES};
typedef char file_room[FILE_SUM+4==BCF_FILE?1:-1];
static unsigned file_sum(const unsigned char *file)
{
    unsigned i,s=0x42435331u;
    for(i=0;i<FILE_SUM;i++)s=((s<<1|(s&0xffffffffu)>>31)+file[i])&0xffffffffu;
    return s;
}
void bcf_pack(unsigned char *file,const BcfSettings *s,const unsigned char *scores)
{
    unsigned char *to=file+FILE_SETTINGS;unsigned i,sum;
    for(i=0;i<BCF_FILE;i++)file[i]=0;
    file[0]='B';file[1]='C';file[2]='S';file[3]='2';
    to[0]=s->difficulty;to[1]=s->lives;to[2]=s->extend;to[4]=s->players;to[5]=s->language;to[6]=s->voices;to[7]=s->region;
    to[3]=(unsigned char)(s->credits||(s->unlocked&1u)?s->credits:FACTORY_CREDITS);     /* FREE PLAY sin abrir no se guarda */
    for(i=0;i<BCF_ACTIONS;i++)to[8u+i]=s->button[i];
    to[FILE_UNLOCKED]=(unsigned char)(s->unlocked&3u);
    for(i=0;i<BCF_SCORES;i++)file[FILE_SCORES+i]=scores[i];
    for(i=0,sum=file_sum(file);i<4u;i++)file[FILE_SUM+i]=(unsigned char)(sum>>(24u-8u*i));
}
int bcf_unpack(const unsigned char *file,BcfSettings *s,unsigned char *scores,const BcfMenu *m)
{
    const unsigned char *from=file+FILE_SETTINGS;BcfSettings got;unsigned i,sum=0;
    for(i=0;i<4u;i++)sum=sum<<8|file[FILE_SUM+i];
    if(file[0]!='B'||file[1]!='C'||file[2]!='S'||(file[3]!='1'&&file[3]!='2')||sum!=file_sum(file))return 0;
    got.difficulty=from[0];got.lives=from[1];got.extend=from[2];got.credits=from[3];got.players=from[4];got.language=from[5];
    got.voices=from[6];got.region=from[7];
    if(file[3]=='1'){got.button[BCF_ATTACK]=from[8];got.button[BCF_JUMP]=from[9];got.button[BCF_SPECIAL]=from[10];got.unlocked=0;}
    else{for(i=0;i<BCF_ACTIONS;i++)got.button[i]=from[8u+i];got.unlocked=from[FILE_UNLOCKED];}
    if(!bcf_fit(&got,m))return 0;
    got.unlocked|=s->unlocked;                      /* lo abierto no se cierra por leer un archivo de antes */
    *s=got;
    if(scores)for(i=0;i<BCF_SCORES;i++)scores[i]=file[FILE_SCORES+i];
    return 1;
}
void bcf_unlock_file(unsigned char *file,int have,const BcFront *f,unsigned char *scores)
{
    BcfSettings s=f->game;unsigned i,sum=0;
    for(i=0;i<4u;i++)sum=sum<<8|file[FILE_SUM+i];
    if(have&&file[0]=='B'&&file[1]=='C'&&file[2]=='S'&&file[3]=='2'&&sum==file_sum(file)){      /* se queda como está, con el byte puesto */
        file[FILE_SETTINGS+FILE_UNLOCKED]|=(unsigned char)(f->game.unlocked&3u);
        for(i=0,sum=file_sum(file);i<4u;i++)file[FILE_SUM+i]=(unsigned char)(sum>>(24u-8u*i));
        return;
    }
    if(have)bcf_unpack(file,&s,scores,&f->menu);    /* si es de la versión anterior, sus ajustes y su clasificación */
    s.unlocked|=f->game.unlocked;
    bcf_pack(file,&s,scores);
}

/* ---- lo que se le da al juego ---- */
unsigned bcf_language(const BcfSettings *s)
{
    static const unsigned char byte[4]={1,3,5,0};
    return byte[s->language&3u];
}
void bcf_eeprom(const BcfSettings *s,const unsigned char *rom1,unsigned char *eeprom)
{
    enum{BLOCKS=0x3dac,BLOCK=48};       /* 13DAC: por región, dónde está su bloque de fábrica, desde ahí mismo */
    const unsigned char *index=rom1+BLOCKS+2u*s->region,*from=rom1+BLOCKS+(((unsigned)index[0]<<8)|index[1]);
    unsigned char ram[BLOCK];unsigned i;
    for(i=0;i<BLOCK;i++)ram[i]=from[i];
    ram[0x1a]=s->lives;ram[0x1c]=s->extend;ram[0x20]=s->difficulty;
    ram[0x1f]=0;                        /* una moneda, un crédito */
    ram[0x25]=(unsigned char)(s->language<3u?s->language:0u);
    ram[0x26]=(unsigned char)(s->players?7u:2u);     /* cada jugador, sus créditos: dos jugadores o cuatro */
    for(i=0;i<128u;i++)eeprom[i]=0xff;
    for(i=0;i<BLOCK;i++)eeprom[i^1u]=eeprom[(BLOCK+i)^1u]=ram[i];           /* dos copias; el byte bajo, primero */
}
