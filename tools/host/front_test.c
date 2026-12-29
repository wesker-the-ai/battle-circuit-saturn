/* La portada de la versión de Saturn (runtime/bc_front.c), el rótulo de la pausa (runtime/bc_pause.h) y la regla de los
 * letreros de carga (runtime/bc_scene.h), probados sueltos en el PC con una RAM de juego de mentira (fase 6).
 *
 * uso: front_test [TRAZA]
 * TRAZA (opcional): ocho bytes por interrupción de una partida entera hasta el final (FF5934, FF5D2E, FF58A6, FF58A4,
 * FF581D, FF8268, FF83A8 y FF5821, lo que da bc_free --watch): con ella se mira que FREE PLAY se abre una sola vez, y en
 * la interrupción en que el juego entra en su final.
 * Lo compila y lo lanza tools/menu_check.py. Código 0 si todo pasa. */
#include <stdio.h>
#include <string.h>
#include "../../runtime/bc_front.c"

typedef unsigned char u8;
typedef unsigned int u32;
static u8 GFX[0x30000];
#define BCG_USED(bank) ((bank)!=7u)                 /* uno que el juego no usa, para probar que no se toca */
#define BCP_AT(at) (GFX+(at))
#include "../../runtime/bc_pause.h"
#include "../../runtime/bc_scene.h"

static int bad,checks;
#define CHECK(what) do{checks++;if(!(what)){bad++;printf("FALLA linea %d: %s\n",__LINE__,#what);}}while(0)

static unsigned char ram[0x10000];
static BcFront f;
static unsigned short pad[BCF_PADS];
static unsigned out[4];
static unsigned restarts,sounds,quiets,pauses,unlocks,last;
static unsigned short music[2]={0x0010,0x0011},sound[2]={0x0101,0x0102};

static void tasks(int on){ram[0x4b2e + 0x20*TASK_DEMO]=(unsigned char)on;ram[0x4b2e + 0x20*TASK_COINS]=(unsigned char)on;}
/* Una llamada, con lo que haría quien llama: en un reinicio la máquina arranca otra vez y el juego tarda en tener tareas. */
static unsigned step(void)
{
    last=bcf_step(&f,pad,ram,out);
    if(last==BCF_RESTART){restarts++;memset(ram,0,sizeof ram);}
    if(last==BCF_SOUND)sounds++;
    if(last==BCF_QUIET)quiets++;
    if(last==BCF_PAUSE)pauses++;
    if(last==BCF_UNLOCK)unlocks++;
    if(f.phase==BOOT)tasks(1);
    return last;
}
static void steps(unsigned n){while(n--)step();}
static void hold(unsigned who,unsigned keys,unsigned n){pad[who]=(unsigned short)keys;steps(n);}
static void tap_on(unsigned who,unsigned keys){hold(who,keys,2);hold(who,0,2);}
static void tap(unsigned keys){tap_on(0,keys);}
static void fresh(const BcfSettings *with,int unlocked)
{
    BcfSettings s;
    memset(&f,0,sizeof f);memset(ram,0,sizeof ram);memset(pad,0,sizeof pad);
    restarts=sounds=quiets=pauses=unlocks=0;
    f.menu.memory=1;f.menu.music=music;f.menu.musics=2;f.menu.sound=sound;f.menu.sounds=2;
    bcf_defaults(&s);
    if(with)s=*with;
    s.unlocked=(unsigned char)unlocked;
    bcf_open(&f,&s);
}
static void to_menu(void)
{
    steps(40);CHECK(f.phase==DEMO);
    hold(0,BCF_START,2);hold(0,0,120);
    CHECK(f.phase==READY&&f.menu_on&&f.menu.screen==MAIN);
}
/* Elegir Game Start y dejar que el juego diga que hay partida. */
static void to_game(unsigned playing)
{
    unsigned n;
    tap(BCF_START);
    for(n=0;n<400&&f.phase!=STARTING&&f.phase!=PLAY;n++)step();
    steps(20);ram[0x58a4]=(unsigned char)playing;steps(2);
    CHECK(f.phase==PLAY);
    steps(LEAVE_TIME+2);
}
/* Lo que pone una fila de la rejilla (las casillas de arriba de cada letra). */
static const char *row_text(unsigned y)
{
    static char text[BCF_COLS+1];unsigned x;
    for(x=0;x<BCF_COLS;x++){
        const unsigned cell=f.cell[y*BCF_COLS+x],v=(cell&0x7fffu)-0x80u;
        text[x]=(char)(!cell||cell==BCF_KEEP||(v&0x10u)?' ':0x20u+((v>>5)<<4)+(v&15u));
    }
    text[BCF_COLS]=0;
    return text;
}
static int on_grid(const char *what){unsigned y;for(y=0;y<BCF_ROWS;y++)if(strstr(row_text(y),what))return 1;return 0;}

static void test_title(void)
{
    fresh(0,0);to_menu();
    CHECK(on_grid("GAME START"));CHECK(on_grid("OPTIONS"));CHECK(!on_grid("PLAY GAME"));
    CHECK(strstr(row_text(PLAY_ROW),"- GAME START")!=0);
    tap(BCF_DOWN);
    CHECK(strstr(row_text(OPTIONS_ROW),"- OPTIONS")!=0);
}
static void test_buttons(void)
{
    BcfSettings s;
    bcf_defaults(&s);
    CHECK(s.button[BCF_SPECIAL]==0&&s.button[BCF_ATTACK]==1&&s.button[BCF_JUMP]==2&&s.credits==4&&!s.unlocked);
    fresh(0,0);to_menu();
    tap(BCF_DOWN);tap(BCF_A);tap(BCF_R);
    CHECK(f.menu.screen==OPTIONS2);
    CHECK(row_text(FIRST_ROW+2)[NAME_AT+4]=='A'&&strstr(row_text(FIRST_ROW+2),"SPECIAL"));
    CHECK(row_text(FIRST_ROW+4)[NAME_AT+4]=='B'&&strstr(row_text(FIRST_ROW+4),"ATTACK"));
    CHECK(row_text(FIRST_ROW+6)[NAME_AT+4]=='C'&&strstr(row_text(FIRST_ROW+6),"JUMP"));
    CHECK(!on_grid("ATTACK + JUMP")&&!on_grid("ATTACK+JUMP"));
    /* En la partida: A da los dos botones del juego, B el primero y C el segundo. */
    fresh(0,0);to_menu();to_game(1);
    hold(0,BCF_A,1);CHECK((~out[0]&0xffu)==0x30u);
    hold(0,BCF_B,1);CHECK((~out[0]&0xffu)==0x10u);
    hold(0,BCF_C,1);CHECK((~out[0]&0xffu)==0x20u);
    hold(0,BCF_C|BCF_RIGHT,1);CHECK((~out[0]&0xffu)==0x21u);
    hold(1,BCF_B,1);CHECK((~out[0]&0xff00u)==0x1000u);
}
static void to_credits(void){tap(BCF_DOWN);tap(BCF_A);tap(BCF_DOWN);tap(BCF_DOWN);tap(BCF_DOWN);}
static void test_free_play(void)
{
    const unsigned both=BCF_L|BCF_R;unsigned i;
    fresh(0,0);to_menu();to_credits();
    CHECK(f.menu.screen==OPTIONS1&&f.menu.row==ROW_CREDITS&&f.menu.settings.credits==4);
    for(i=0;i<5;i++)tap(BCF_RIGHT);
    CHECK(f.menu.settings.credits==9);
    tap(BCF_RIGHT);CHECK(f.menu.settings.credits==1);           /* en redondo, sin FREE PLAY */
    tap(BCF_LEFT);CHECK(f.menu.settings.credits==9);
    for(i=0;i<20;i++){tap(i&1?BCF_LEFT:BCF_RIGHT);CHECK(f.menu.settings.credits!=0);}
    CHECK(f.menu.settings.credits==9);
    CHECK(!on_grid("FREE PLAY"));
    /* Con L y R mantenidos: en 8 no pasa nada; nada se mueve; en 9, RIGHT lo saca. */
    tap(BCF_LEFT);CHECK(f.menu.settings.credits==8);
    hold(0,both,3);hold(0,both|BCF_RIGHT,2);hold(0,both,2);
    CHECK(f.menu.settings.credits==8);
    hold(0,both|BCF_DOWN,2);hold(0,both,2);hold(0,both|BCF_UP,2);hold(0,both|BCF_B,2);hold(0,both|BCF_A,2);hold(0,both,2);
    CHECK(f.menu.screen==OPTIONS1&&f.menu.row==ROW_CREDITS);
    hold(0,0,3);
    CHECK(f.menu.screen==OPTIONS1&&f.menu.row==ROW_CREDITS);    /* soltar los dos no cambia de página */
    tap(BCF_RIGHT);CHECK(f.menu.settings.credits==9);
    hold(0,BCF_L,3);hold(0,BCF_L|BCF_RIGHT,2);hold(0,0,3);      /* con uno solo, RIGHT es RIGHT (y al soltar L, otra página) */
    CHECK(f.menu.settings.credits==1&&f.menu.screen==OPTIONS2);
    tap(BCF_L);CHECK(f.menu.screen==OPTIONS1&&f.menu.row==ROW_HEADING);
    tap(BCF_DOWN);tap(BCF_DOWN);tap(BCF_DOWN);tap(BCF_DOWN);tap(BCF_LEFT);
    CHECK(f.menu.row==ROW_CREDITS&&f.menu.settings.credits==9);
    hold(0,BCF_L,2);hold(1,BCF_R,2);hold(1,BCF_R|BCF_RIGHT,2);  /* L en un mando y R en otro también vale */
    hold(1,0,1);hold(0,0,3);
    CHECK(f.menu.settings.credits==0&&f.menu.screen==OPTIONS1);
    CHECK(on_grid("FREE PLAY"));
    tap(BCF_LEFT);CHECK(f.menu.settings.credits==9);            /* desde FREE PLAY, LEFT es 9... */
    hold(0,both,2);hold(0,both|BCF_RIGHT,2);hold(0,0,3);
    CHECK(f.menu.settings.credits==0);
    tap(BCF_RIGHT);CHECK(f.menu.settings.credits==1);           /* ... y RIGHT es 1 */
    /* Abierto: uno más a la derecha del 9. */
    fresh(0,1);to_menu();to_credits();
    for(i=0;i<5;i++)tap(BCF_RIGHT);
    CHECK(f.menu.settings.credits==9);
    tap(BCF_RIGHT);CHECK(f.menu.settings.credits==0);CHECK(on_grid("FREE PLAY"));
    tap(BCF_RIGHT);CHECK(f.menu.settings.credits==1);
    tap(BCF_LEFT);CHECK(f.menu.settings.credits==0);
    tap(BCF_LEFT);CHECK(f.menu.settings.credits==9);
}
static void test_pages(void)
{
    fresh(0,0);to_menu();
    tap(BCF_L);CHECK(f.menu.screen==MAIN);                      /* en la primera pantalla no hay páginas */
    tap(BCF_DOWN);tap(BCF_A);
    CHECK(f.menu.screen==OPTIONS1);
    hold(0,BCF_R,6);CHECK(f.menu.screen==OPTIONS1);             /* al soltar, no al pulsar */
    hold(0,0,2);CHECK(f.menu.screen==OPTIONS2&&f.menu.row==ROW_HEADING);
    hold(0,BCF_L,6);CHECK(f.menu.screen==OPTIONS2);
    hold(0,0,2);CHECK(f.menu.screen==OPTIONS1);
    hold(0,BCF_L,3);hold(0,BCF_L|BCF_R,3);hold(0,BCF_L,3);hold(0,0,3);      /* se ha pulsado el otro: nada */
    CHECK(f.menu.screen==OPTIONS1);
    hold(0,BCF_R,3);hold(0,BCF_L|BCF_R,3);hold(0,BCF_R,3);hold(0,0,3);
    CHECK(f.menu.screen==OPTIONS1);
    tap(BCF_R);CHECK(f.menu.screen==OPTIONS2);                  /* y después sigue valiendo */
    tap(BCF_LEFT);CHECK(f.menu.screen==OPTIONS1);               /* en el título de la página, LEFT y RIGHT también */
}
/* Los trucos. En las opciones, con L y R mantenidos, arriba y abajo seis veces: ARCADE. */
static void arcade_gesture(void)
{
    unsigned n;
    hold(0,BCF_L|BCF_R,2);
    for(n=0;n<6;n++){hold(0,BCF_L|BCF_R|BCF_UP,2);hold(0,BCF_L|BCF_R,2);hold(0,BCF_L|BCF_R|BCF_DOWN,2);hold(0,BCF_L|BCF_R,2);}
    hold(0,0,2);
}
/* Cuántas monedas ve entrar el juego por la ranura de un jugador en n llamadas, y lo que dura la más corta. */
static unsigned coins_seen(unsigned who,unsigned n,unsigned *shortest)
{
    unsigned count=0,low=0,least=999;
    while(n--){
        step();
        if(!(out[2]&(0x1000u<<who))){if(!low)count++;low++;}
        else{if(low&&low<least)least=low;low=0;}
    }
    if(shortest)*shortest=least;
    return count;
}
static void test_arcade(void)
{
    static unsigned short with_coin[3]={0x004e,0x00a4,0x0101};
    unsigned n,least;
    fresh(0,0);to_menu();
    tap(BCF_DOWN);tap(BCF_A);CHECK(f.menu.screen==OPTIONS1);
    arcade_gesture();
    CHECK(f.menu.arcade==1&&f.menu.screen==OPTIONS1&&on_grid("ARCADE MODE ENABLED")&&!sounds);     /* la lista de esta prueba no lleva la moneda */
    steps(NOTE_TIME);CHECK(!on_grid("ARCADE MODE ENABLED"));
    arcade_gesture();CHECK(f.menu.arcade==0&&on_grid("ARCADE MODE DISABLED"));
    f.menu.sound=with_coin;f.menu.sounds=3;                     /* con ella en el juego fijo, suena: al poner, la moneda */
    arcade_gesture();CHECK(f.menu.arcade==1&&sounds==1&&f.menu.play==0x004e);
    arcade_gesture();CHECK(f.menu.arcade==0&&sounds==2&&f.menu.play==0x00a4);
    arcade_gesture();CHECK(f.menu.arcade==1&&sounds==3);
    /* El FREE PLAY escondido no hace nada con ARCADE: no hay créditos del menú. */
    for(n=0;n<8&&f.menu.row!=ROW_CREDITS;n++)tap(BCF_DOWN);
    CHECK(f.menu.row==ROW_CREDITS&&on_grid("ADD WITH L OR R"));
    f.menu.settings.credits=9;
    hold(0,BCF_L|BCF_R,2);hold(0,BCF_L|BCF_R|BCF_RIGHT,2);hold(0,BCF_L|BCF_R,2);hold(0,0,2);
    CHECK(f.menu.settings.credits==9);
    tap(BCF_RIGHT);CHECK(f.menu.settings.credits==9);
    f.menu.settings.credits=4;
    /* Game Start: el juego arranca otra vez, a su demostración y sin créditos; no hay partida que empezar. */
    tap(BCF_B);CHECK(f.menu.screen==MAIN);tap(BCF_UP);
    n=restarts;tap(BCF_START);
    CHECK(restarts==n+1&&!f.menu_on&&!f.want&&f.arcade_run==1);
    steps(SETTLE+40);CHECK(f.phase==DEMO&&!f.menu_on&&f.cover==BCF_SEEN);
    for(n=0;n<50;n++){step();CHECK(out[3]==0&&(out[2]&0xff00u)==0xff00u);}     /* ni créditos ni monedas sin pedirlas */
    /* L del primer mando: una moneda por la ranura 1, de dos barridos o más, y solo una. */
    pad[0]=BCF_L;step();pad[0]=0;CHECK(!(out[2]&0x1000u)&&(out[2]&0xe000u)==0xe000u);
    CHECK(coins_seen(0,40,&least)==1&&least==COIN_HOLD-1u);      /* la misma, que sigue entrando: uno de sus barridos ya ha pasado */
    CHECK(out[3]==0);                                           /* los créditos los cuenta el juego */
    /* R del segundo: por la suya. */
    pad[1]=BCF_R;step();pad[1]=0;CHECK(!(out[2]&0x2000u)&&(out[2]&0x1000u));
    steps(40);
    /* Tres seguidas: tres monedas, cada una entera. */
    {unsigned count=0,low=0;
     for(n=0;n<70;n++){
         pad[0]=(unsigned short)(n<6u&&!(n&1u)?BCF_L:0);step();
         if(!(out[2]&0x1000u)){if(!low)count++;low++;}
         else{CHECK(!low||low==COIN_HOLD);low=0;}
     }
     CHECK(count==3);}
    /* El tercer mando no tiene ranura con dos jugadores. */
    pad[2]=BCF_L;step();pad[2]=0;for(n=0;n<20;n++){step();CHECK((out[2]&0xf000u)==0xf000u);}
    /* Sin créditos, Start abre el menú; con ellos, es del juego. */
    ram[0x5863]=2;
    hold(0,BCF_START,1);CHECK(!(out[2]&0x0100u)&&!f.menu_on&&f.phase==DEMO);
    hold(0,0,3);
    hold(1,BCF_START,1);CHECK((out[2]&0x0200u)&&!f.menu_on&&f.phase==DEMO);       /* el segundo no tiene: nada, que hay créditos en la máquina */
    hold(1,0,3);
    ram[0x58a4]=1;ram[0x5863]=1;steps(2);
    CHECK(f.phase==PLAY&&!f.honest);
    steps(LEAVE_TIME+2);
    /* Jugando también entran, y en pausa esperan a que se siga. */
    ram[0x581d]=0x1c;ram[0x8268]=1;steps(3);
    pad[1]=BCF_L;step();pad[1]=0;CHECK(!(out[2]&0x2000u));CHECK(coins_seen(1,30,&least)==1&&least==COIN_HOLD-1u);
    hold(0,BCF_START,1);CHECK(bcf_paused(&f));hold(0,0,3);
    pad[1]=BCF_R;step();pad[1]=0;
    for(n=0;n<30;n++){step();CHECK(last==BCF_PAUSE);}
    CHECK((out[2]&0xf000u)==0xf000u);
    hold(0,BCF_START,1);CHECK(!bcf_paused(&f)&&!(out[2]&0x2000u));hold(0,0,1);
    CHECK(coins_seen(1,30,&least)==1&&least==COIN_HOLD-2u);      /* la de la pausa entra al seguir, entera */
    /* Se acaba la partida: los créditos que queden son del juego, y no se abre nada. */
    f.game.difficulty=7;ram[0x58a4]=0;step();
    CHECK(f.phase==OVER&&out[3]==0);
    ram[0x58a4]=1;steps(2);CHECK(f.phase==PLAY&&!f.honest);     /* otra partida con las monedas que quedaban */
    ram[0x58a4]=0;step();CHECK(f.phase==OVER);
    ram[0x5863]=0;tasks(1);steps(3);CHECK(f.phase==DEMO);
    steps(SETTLE+2);
    hold(0,BCF_START,2);hold(0,0,TITLE_TIME+20);
    CHECK(f.menu_on&&f.menu.screen==MAIN&&f.menu.arcade==1);    /* sin créditos, Start abre el menú; el modo sigue puesto */
    CHECK(!unlocks&&!f.game.unlocked);
    /* Quitarlo y Game Start: el juego arranca otra vez (vuelven sus letreros sin monedas) y empieza la partida. */
    tap(BCF_DOWN);tap(BCF_A);arcade_gesture();CHECK(!f.menu.arcade);
    tap(BCF_B);tap(BCF_UP);n=restarts;tap(BCF_START);
    CHECK(restarts==n+1&&f.want&&!f.arcade_run);
    for(n=0;n<600&&f.phase!=STARTING;n++)step();
    CHECK(f.phase==STARTING&&out[3]==0x0055u);                              /* los cuatro créditos del menú a cada uno, como siempre */
}
/* STAGE SELECT: R Y L X A B R en las opciones. */
static void stage_sequence(void)
{
    static const unsigned short seq[7]={BCF_R,BCF_Y,BCF_L,BCF_X,BCF_A,BCF_B,BCF_R};unsigned n;
    for(n=0;n<7;n++)tap(seq[n]);
}
/* Los modos por los que pasa el juego al empezar una partida; last_mode, el que deja tras la elección de personaje. */
static unsigned game_begins(unsigned last_mode)
{
    unsigned forced=0,n;
    ram[0x581d]=0x04;for(n=0;n<6;n++){step();forced+=f.force!=0;}
    ram[0x581d]=0x08;for(n=0;n<300;n++){step();forced+=f.force!=0;}
    ram[0x581d]=(unsigned char)last_mode;step();n=f.force;
    CHECK(!forced);
    return n;
}
static void test_stages(void)
{
    unsigned n;
    fresh(0,0);to_menu();
    tap(BCF_DOWN);tap(BCF_A);
    tap(BCF_R);tap(BCF_R);CHECK(f.menu.screen==OPTIONS1);       /* cerrado: dos páginas nada más */
    stage_sequence();
    CHECK(f.menu.screen==STAGES&&f.menu.stages==1&&f.menu.row==ROW_STAGE&&on_grid("STAGE SELECT")&&on_grid("STAGE 1")&&on_grid("STAGE 7"));
    tap(BCF_R);CHECK(f.menu.screen==OPTIONS1);tap(BCF_R);tap(BCF_R);CHECK(f.menu.screen==STAGES);       /* tres páginas en redondo */
    /* Una lista (v0.4.7): una fila por nivel y EXIT; de lado no se cambia nada, y Start en una fila empieza ahí. */
    tap(BCF_DOWN);
    for(n=0;n<7;n++){CHECK(f.menu.row==ROW_STAGE+n);tap(BCF_DOWN);}
    CHECK(f.menu.row==ROW_EXIT3);
    tap(BCF_RIGHT);tap(BCF_LEFT);CHECK(f.menu.row==ROW_EXIT3&&f.menu.stage==0);
    tap(BCF_UP);tap(BCF_UP);tap(BCF_UP);tap(BCF_UP);tap(BCF_UP);CHECK(f.menu.row==ROW_STAGE+2);
    ram[0x581d]=0x1c;                                           /* lo que dejó la demostración, o la partida de antes: no cuenta */
    to_game(1);
    CHECK(f.menu.stage==2&&!f.honest&&!f.force);
    steps(50);CHECK(!f.force);
    CHECK(game_begins(0x0c)==2u);                               /* acabada la elección: el nivel, una vez */
    for(n=0;n<600;n++){step();CHECK(!f.force);}
    ram[0x581d]=0x10;steps(5);ram[0x581d]=0x18;steps(5);ram[0x581d]=0x1c;steps(5);CHECK(!f.force);
    ram[0x581d]=0x04;steps(3);ram[0x581d]=0x08;steps(3);ram[0x581d]=0x0c;steps(3);CHECK(!f.force);  /* ya se dio en esta partida */
    /* La segunda partida, sin reiniciar el juego y con GAME START: desde el nivel 1, y no se pone nada. */
    f.game.difficulty=7;ram[0x581d]=0x1c;ram[0x58a4]=0;step();CHECK(f.phase==OVER);
    tasks(1);steps(3);CHECK(f.phase==DEMO);steps(SETTLE+2);
    hold(0,BCF_START,2);hold(0,0,TITLE_TIME+20);CHECK(f.menu_on&&f.menu.screen==MAIN);
    n=restarts;to_game(1);CHECK(restarts==n&&f.honest&&f.menu.stage==0);
    steps(40);CHECK(!f.force);
    CHECK(!game_begins(0x0c));
    steps(10);CHECK(!f.force&&!unlocks);
    /* Si el juego sale de la elección por otro lado, no se le toca. */
    fresh(0,2);to_menu();tap(BCF_DOWN);tap(BCF_A);
    tap(BCF_R);tap(BCF_R);CHECK(f.menu.screen==STAGES);         /* abierto para siempre: es la tercera página */
    tap(BCF_DOWN);tap(BCF_DOWN);CHECK(f.menu.row==ROW_STAGE+1);
    to_game(1);CHECK(f.menu.stage==1);
    CHECK(!game_begins(0x10));
    steps(20);ram[0x581d]=0x0c;steps(5);CHECK(!f.force);
    /* Con el nivel 1 no hay nada que poner, y la partida vale para abrir cosas. */
    fresh(0,2);to_menu();to_game(1);
    CHECK(f.honest&&!game_begins(0x0c));
    /* Mal hecha: nada. */
    fresh(0,0);to_menu();tap(BCF_DOWN);tap(BCF_A);
    tap(BCF_R);tap(BCF_Y);tap(BCF_L);tap(BCF_X);tap(BCF_B);tap(BCF_A);tap(BCF_R);
    CHECK(!f.menu.stages&&f.menu.screen!=STAGES);
    fresh(0,0);to_menu();tap(BCF_DOWN);tap(BCF_A);
    tap(BCF_R);tap(BCF_Y);tap(BCF_L);tap(BCF_X);hold(0,0,SEQ_TIME+5);tap(BCF_A);tap(BCF_B);tap(BCF_R);
    CHECK(!f.menu.stages&&f.menu.screen!=STAGES);
}
static void test_pause(void)
{
    unsigned n;
    fresh(0,0);to_menu();to_game(1);
    ram[0x581d]=0x1c;ram[0x8268]=1;
    steps(3);CHECK(!bcf_paused(&f)&&last==BCF_GO);
    hold(0,BCF_START,1);
    CHECK(last==BCF_PAUSE&&bcf_paused(&f));
    for(n=0;n<50;n++){step();CHECK(last==BCF_PAUSE);}           /* con Start mantenido sigue en pausa */
    hold(0,0,200);CHECK(last==BCF_PAUSE);
    hold(0,BCF_A|BCF_RIGHT,5);CHECK(last==BCF_PAUSE);           /* los demás botones no sacan */
    hold(0,BCF_START,1);
    CHECK(last==BCF_GO&&!bcf_paused(&f));
    CHECK((out[2]&0x0100u)!=0);                                 /* el juego no ha visto ese Start */
    for(n=0;n<20;n++){step();CHECK(last==BCF_GO&&(out[2]&0x0100u));}
    hold(0,0,3);
    /* Quien no está en pantalla (no ha entrado, o espera a continuar): su Start es del juego. */
    hold(1,BCF_START,1);
    CHECK(last==BCF_GO&&!(out[2]&0x0200u)&&(out[2]&0x0100u));
    hold(1,0,2);
    ram[0x8268]=0;
    hold(0,BCF_START,1);CHECK(last==BCF_GO&&!(out[2]&0x0100u));
    hold(0,0,2);ram[0x8268]=1;
    /* Fuera de un tramo (elegir, pasar de zona, fin de nivel, tienda...): Start es del juego. */
    for(n=0;n<0x40;n+=4)if(n!=0x1c&&n!=0x38){
        ram[0x581d]=(unsigned char)n;
        hold(0,BCF_START,1);CHECK(last==BCF_GO&&!(out[2]&0x0100u));
        hold(0,0,2);
    }
    /* El bonus de la rueda del nivel 5 (38h) también se juega: Start para y sigue, y el juego no lo ve (v0.4.8). */
    ram[0x581d]=0x38;
    hold(0,BCF_START,1);CHECK(last==BCF_PAUSE&&(out[2]&0x0100u));
    hold(0,0,2);hold(0,BCF_START,1);CHECK(last==BCF_GO&&(out[2]&0x0100u));
    hold(0,0,2);
    ram[0x581d]=0x1c;
    /* Los estados de paso de un jugador (02, 83) cuentan como estar en pantalla. */
    ram[0x8268]=0x83;hold(0,BCF_START,1);CHECK(last==BCF_PAUSE);hold(0,0,2);hold(0,BCF_START,1);CHECK(last==BCF_GO);hold(0,0,2);
    ram[0x8268]=1;
    /* En pausa, el Start de quien no juega saca de ella y además le llega al juego (entra). */
    hold(0,BCF_START,1);hold(0,0,5);CHECK(last==BCF_PAUSE);
    hold(1,BCF_START,1);CHECK(last==BCF_GO&&!(out[2]&0x0200u)&&(out[2]&0x0100u));
    hold(1,0,2);
    /* Con dos jugando, pausa uno y saca el otro. */
    ram[0x83a8]=1;
    hold(1,BCF_START,1);CHECK(last==BCF_PAUSE);hold(1,0,3);
    hold(0,BCF_START,1);CHECK(last==BCF_GO&&(out[2]&0x0300u)==0x0300u);hold(0,0,3);
    /* Con dos jugadores, los mandos tercero y cuarto ni pausan ni sacan. */
    hold(2,BCF_START,1);CHECK(last==BCF_GO);hold(2,0,2);
    hold(0,BCF_START,1);hold(0,0,2);CHECK(last==BCF_PAUSE);
    hold(3,BCF_START,2);CHECK(last==BCF_PAUSE);hold(3,0,2);
    /* A+B+C+Start: al menú también desde la pausa. */
    n=restarts;
    hold(0,BCF_A|BCF_B|BCF_C|BCF_START,1);
    CHECK(last==BCF_RESTART&&restarts==n+1&&!bcf_paused(&f));
    hold(0,0,200);
    CHECK(f.phase==READY&&f.menu_on&&!bcf_paused(&f));
    CHECK(!f.quiet);                                            /* y la prueba de sonido suena */
    /* Con cuatro jugadores, el tercero pausa. */
    {BcfSettings s;bcf_defaults(&s);s.players=1;fresh(&s,0);}
    to_menu();to_game(5);
    ram[0x581d]=0x1c;ram[0x8268]=1;ram[0x8268+0x140*2]=1;
    hold(2,BCF_START,1);CHECK(last==BCF_PAUSE);hold(2,0,2);
    hold(3,BCF_START,1);CHECK(last==BCF_GO&&!(out[2]&0x0800u));hold(3,0,2);     /* el cuarto no juega: saca, y entra */
    /* En la demostración y en el menú Start no pausa nunca. */
    fresh(0,0);steps(40);ram[0x581d]=0x1c;ram[0x8268]=1;
    hold(0,BCF_START,2);CHECK(!bcf_paused(&f));
    hold(0,0,120);CHECK(f.menu_on&&!bcf_paused(&f));
    CHECK(pauses==0);
}
/* Una partida que llega al final del juego: las escenas del último nivel, la huida y el final. */
static void ending(void)
{
    static const unsigned short scene[]={0x0603,0x0603,0x0604,0x0604,0x0600,0x0600,0x0600};unsigned i;
    for(i=0;i<sizeof scene/sizeof scene[0];i++){ram[0x5934]=(unsigned char)(scene[i]>>8);ram[0x5d2e]=(unsigned char)scene[i];steps(3);}
}
static void test_unlock(void)
{
    BcfSettings s;unsigned n;
    /* En NORMAL no; con FREE PLAY (el escondido) tampoco. */
    fresh(0,0);to_menu();to_game(1);ending();
    CHECK(!unlocks&&!f.game.unlocked&&!f.notice);
    bcf_defaults(&s);s.difficulty=5;fresh(&s,0);to_menu();to_game(1);ending();
    CHECK(!unlocks&&!f.game.unlocked);
    bcf_defaults(&s);s.difficulty=7;s.credits=0;fresh(&s,0);to_menu();to_game(1);ending();
    CHECK(!unlocks&&!f.game.unlocked);
    /* El principio del último nivel pasa por 0602 y 0600: no es el final. */
    bcf_defaults(&s);s.difficulty=6;fresh(&s,0);to_menu();to_game(1);
    ram[0x5934]=5;ram[0x5d2e]=2;steps(3);ram[0x5934]=6;steps(1);ram[0x5d2e]=0;steps(50);
    CHECK(!unlocks);
    /* EXTRA HARD y HARDEST, con los créditos contados: sí, una sola vez. */
    for(n=6;n<8;n++){
        bcf_defaults(&s);s.difficulty=(unsigned char)n;s.credits=1;fresh(&s,0);to_menu();to_game(n==6?1:3);
        ending();
        CHECK(unlocks==1&&f.game.unlocked==(n==6?1u:3u)&&f.notice==1);     /* HARDEST abre además STAGE SELECT */
        steps(500);CHECK(unlocks==1);
        /* Se acaba la partida: el menú se abre solo, con el aviso y su música, y no atiende a los botones. */
        ram[0x58a4]=0;step();CHECK(f.phase==OVER&&out[3]==0x1111u);
        ram[0x5934]=ram[0x5d2e]=0;
        sounds=quiets=0;
        {unsigned guard;for(guard=0;guard<1000&&f.phase!=READY&&sounds<1;guard++)step();}
        CHECK(f.menu_on&&f.notice==2&&sounds==1&&f.menu.play==NOTICE_TUNE);
        CHECK(on_grid("FREE PLAY UNLOCKED")&&!on_grid("GAME START")&&!on_grid("OPTIONS"));
        tap(BCF_A);tap(BCF_START);tap(BCF_DOWN);tap(BCF_B);
        CHECK(f.menu_on&&f.menu.screen==MAIN&&f.notice==2&&on_grid("FREE PLAY UNLOCKED"));
        steps(NOTICE_TIME);
        CHECK(f.notice==0&&quiets==1&&on_grid("GAME START")&&!on_grid("FREE PLAY UNLOCKED"));
        CHECK(f.menu.settings.unlocked==(n==6?1u:3u)&&on_grid("STAGE SELECT UNLOCKED")==0);
        to_credits();
        {unsigned i;for(i=0;i<9&&f.menu.settings.credits!=9;i++)tap(BCF_RIGHT);}
        tap(BCF_RIGHT);CHECK(f.menu.settings.credits==0);       /* ya es un valor más */
    }
    /* Ya abierto: pasárselo otra vez no avisa. */
    bcf_defaults(&s);s.difficulty=6;fresh(&s,1);to_menu();to_game(1);ending();
    CHECK(!unlocks&&!f.notice);
    /* Con FREE PLAY ya abierto, HARDEST abre lo que falta, y el aviso dice solo eso. */
    bcf_defaults(&s);s.difficulty=7;fresh(&s,1);to_menu();to_game(1);ending();
    CHECK(unlocks==1&&f.game.unlocked==3&&f.gained==2&&f.notice==1);
    /* La llave de las pruebas: a esa llamada de la partida. */
    fresh(0,0);f.unlock_test=300;to_menu();to_game(1);
    CHECK(!unlocks);steps(300);CHECK(unlocks==1&&f.game.unlocked);
}
static void test_file(void)
{
    unsigned char file[BCF_FILE],scores[BCF_SCORES],got_scores[BCF_SCORES],old[BCF_FILE];
    BcfSettings s,got;BcfMenu m;unsigned i,sum;
    memset(&m,0,sizeof m);
    for(i=0;i<BCF_SCORES;i++)scores[i]=(unsigned char)(i*7u+3u);
    bcf_defaults(&s);s.difficulty=6;s.button[BCF_SPECIAL]=5;s.button[BCF_ATTACK]=3;s.button[BCF_JUMP]=4;
    bcf_pack(file,&s,scores);
    CHECK(!memcmp(file,"BCS2",4));
    bcf_defaults(&got);
    CHECK(bcf_unpack(file,&got,got_scores,&m)&&!memcmp(&got,&s,sizeof s)&&!memcmp(scores,got_scores,sizeof scores));
    file[40]^=1;CHECK(!bcf_unpack(file,&got,got_scores,&m));file[40]^=1;
    /* FREE PLAY sin abrir no se guarda: queda el de fábrica. Abierto, sí. */
    s.credits=0;bcf_pack(file,&s,scores);bcf_defaults(&got);
    CHECK(bcf_unpack(file,&got,0,&m)&&got.credits==FACTORY_CREDITS&&!got.unlocked);
    s.unlocked=1;bcf_pack(file,&s,scores);bcf_defaults(&got);
    CHECK(bcf_unpack(file,&got,0,&m)&&got.credits==0&&got.unlocked==1);
    /* Lo abierto no se cierra por leer un archivo que no lo tiene. */
    s.unlocked=0;s.credits=7;bcf_pack(file,&s,scores);bcf_defaults(&got);got.unlocked=1;
    CHECK(bcf_unpack(file,&got,0,&m)&&got.credits==7&&got.unlocked==1);
    /* Un archivo de la versión anterior: once ajustes, con los botones en el orden de entonces (ataque, salto, los dos). */
    memset(old,0,sizeof old);memcpy(old,"BCS1",4);
    old[4]=5;old[5]=1;old[6]=2;old[7]=0;old[8]=1;old[9]=2;old[10]=1;old[11]=4;old[12]=3;old[13]=4;old[14]=5;
    for(i=0;i<BCF_SCORES;i++)old[20+i]=(unsigned char)(i^0x5au);
    for(i=0,sum=file_sum(old);i<4;i++)old[300+i]=(unsigned char)(sum>>(24-8*i));
    bcf_defaults(&got);
    CHECK(bcf_unpack(old,&got,got_scores,&m));
    CHECK(got.difficulty==5&&got.lives==1&&got.extend==2&&got.players==1&&got.language==2&&got.voices==1&&got.region==4);
    CHECK(got.credits==FACTORY_CREDITS&&!got.unlocked);         /* su FREE PLAY, que entonces estaba a la vista */
    CHECK(got.button[BCF_ATTACK]==3&&got.button[BCF_JUMP]==4&&got.button[BCF_SPECIAL]==5);
    CHECK(got_scores[0]==0x5a&&got_scores[279]==(unsigned char)(279^0x5a));
    /* El archivo del desbloqueo. Con uno bueno guardado: lo mismo, con FREE PLAY abierto. */
    fresh(0,0);f.game.difficulty=7;f.game.unlocked=1;
    bcf_defaults(&s);s.difficulty=2;s.credits=6;bcf_pack(file,&s,scores);
    memset(got_scores,0x11,sizeof got_scores);
    bcf_unlock_file(file,1,&f,got_scores);
    bcf_defaults(&got);
    CHECK(bcf_unpack(file,&got,got_scores,&m)&&got.unlocked==1&&got.difficulty==2&&got.credits==6&&!memcmp(scores,got_scores,sizeof scores));
    /* Sin nada guardado: los ajustes de la partida y la clasificación de ahora. */
    memset(file,0xff,sizeof file);memset(got_scores,0x22,sizeof got_scores);
    bcf_unlock_file(file,0,&f,got_scores);
    bcf_defaults(&got);
    CHECK(bcf_unpack(file,&got,scores,&m)&&got.unlocked==1&&got.difficulty==7&&scores[5]==0x22);
    /* Con uno de la versión anterior: sus ajustes y su clasificación, ya en el formato nuevo. */
    memcpy(file,old,sizeof file);
    bcf_unlock_file(file,1,&f,got_scores);
    bcf_defaults(&got);
    CHECK(!memcmp(file,"BCS2",4)&&bcf_unpack(file,&got,scores,&m)&&got.unlocked==1&&got.difficulty==5&&got.button[BCF_SPECIAL]==5&&scores[0]==0x5a);
    /* Con uno estropeado: como si no hubiera. */
    memset(file,0x33,sizeof file);
    bcf_unlock_file(file,1,&f,got_scores);
    bcf_defaults(&got);
    CHECK(bcf_unpack(file,&got,0,&m)&&got.unlocked==1&&got.difficulty==7);
}
/* La prueba de sonido después de un reinicio (A+B+C+Start, o un ajuste de los que reinician): el juego ya no está callado. */
static void test_quiet(void)
{
    fresh(0,0);to_menu();
    CHECK(!f.quiet);
    tap(BCF_DOWN);tap(BCF_A);tap(BCF_RIGHT);tap(BCF_B);         /* otra dificultad: reinicia detrás del menú */
    CHECK(restarts==1&&f.quiet);
    steps(200);
    CHECK(f.phase==READY&&f.menu_on&&!f.quiet);
    tap(BCF_UP);tap(BCF_START);steps(30);                       /* Game Start: hasta que hay partida, callado otra vez no */
    CHECK(f.phase==STARTING&&!f.quiet);
    /* Game Start con un ajuste recién cambiado: reinicia tapado y callado hasta que hay partida. */
    fresh(0,0);to_menu();
    tap(BCF_DOWN);tap(BCF_A);tap(BCF_RIGHT);hold(0,BCF_B,1);hold(0,BCF_UP,1);
    hold(0,BCF_START,1);hold(0,0,1);
    steps(150);
    CHECK(f.phase==STARTING&&f.quiet&&!f.menu_on);
    ram[0x58a4]=1;steps(2);
    CHECK(f.phase==PLAY&&!f.quiet);
}

/* ---- el rótulo de la pausa ---- */
static u8 *cell(u32 base,u32 row,u32 col){return GFX+base+(((row&31u)+(col<<5)+((row&32u)<<6))<<2);}
static void test_sign(void)
{
    static u8 io[0x200],before[sizeof GFX];
    static const char label[]="LIMIT TIME",pause[]="   PAUSE  ";
    BcPause p;u32 i,k,base=0x4000;
    memset(GFX,0,sizeof GFX);
    for(i=0;i<sizeof GFX;i+=4){GFX[i+1]=0x20;}                  /* el mapa en blanco */
    io[0x102]=0x90;io[0x103]=0x40;
    CHECK(bcp_base(io)==base);
    CHECK(!bcp_there(io));
    memcpy(before,GFX,sizeof GFX);
    bcp_put(&p,io);CHECK(!p.on&&!memcmp(before,GFX,sizeof GFX));    /* sin rótulo no se toca nada */
    bcp_back(&p);CHECK(!memcmp(before,GFX,sizeof GFX));
    for(i=0;i<10;i++)for(k=0;k<2;k++){
        u8 *c=cell(base,40+k,19+i);const u32 code=bcp_code((u8)label[i])+0x10u*k;
        c[0]=(u8)(code>>8);c[1]=(u8)code;c[2]=0;c[3]=1;
    }
    for(k=0;k<4;k++){u8 *c=cell(base,43,22+k);c[0]=3;c[1]=(u8)(0x0a+k);c[3]=0x1f;}     /* los números de debajo */
    memcpy(before,GFX,sizeof GFX);
    CHECK(bcp_there(io));
    bcp_put(&p,io);CHECK(p.on);
    for(i=0;i<10;i++)for(k=0;k<2;k++){
        const u8 *c=cell(base,40+k,19+i);const u32 code=bcp_code((u8)pause[i])+0x10u*k;
        CHECK(c[0]==(u8)(code>>8)&&c[1]==(u8)code&&c[2]==0&&c[3]==1);
    }
    {u32 changed=0;for(i=0;i<sizeof GFX;i++)changed+=GFX[i]!=before[i];CHECK(changed>0&&changed<=40);}
    CHECK(!bcp_there(io));
    bcp_back(&p);CHECK(!p.on&&!memcmp(before,GFX,sizeof GFX));
    bcp_back(&p);CHECK(!memcmp(before,GFX,sizeof GFX));
    /* Una letra distinta, o media: no es el rótulo. */
    cell(base,41,27)[1]^=1;CHECK(!bcp_there(io));cell(base,41,27)[1]^=1;CHECK(bcp_there(io));
    /* El mapa en un banco que el juego no usa: ni se mira. */
    io[0x102]=0x91;io[0x103]=0xc0;CHECK(bcp_base(io)==0x1c000u&&!bcp_there(io));
}

/* ---- qué letrero lleva cada carga ---- */
static void test_loads(void)
{
    static u8 game[0x10000];BcHave h;
    bc_have_none(&h);
    CHECK(bc_sign(1,&h,BC_DEMO,game)==BC_SIGN_LOADING);         /* al encender, sea lo que sea */
    CHECK(bc_sign(1,&h,0,game)==BC_SIGN_LOADING);
    h.scene=BC_DEMO;
    CHECK(bc_sign(0,&h,BC_DEMO+1u,game)==BC_SIGN_WAIT);         /* la demostración */
    CHECK(bc_sign(0,&h,0,game)==BC_SIGN_WAIT);                  /* del título a elegir personaje */
    h.scene=0;h.parts=2;game[0x581d]=0x10;
    CHECK(bc_sign(0,&h,0,game)==BC_SIGN_LOADING);               /* los elegidos, antes del primer nivel */
    game[0x581d]=0x1c;
    CHECK(bc_sign(0,&h,0,game)==BC_SIGN_WAIT);                  /* uno que entra a mitad del primer nivel */
    CHECK(bc_sign(0,&h,0x0100,game)==BC_SIGN_LOADING);          /* otro nivel */
    h.scene=0x0100;
    CHECK(bc_sign(0,&h,0x0101,game)==BC_SIGN_WAIT);             /* otra zona del mismo */
    CHECK(bc_sign(0,&h,0x0100,game)==BC_SIGN_WAIT);             /* uno que entra */
    CHECK(bc_sign(0,&h,0x0200,game)==BC_SIGN_LOADING);
    h.scene=0x0502;
    CHECK(bc_sign(0,&h,0x0600,game)==BC_SIGN_LOADING);
    h.scene=0x0603;
    CHECK(bc_sign(0,&h,0x0604,game)==BC_SIGN_WAIT);
    h.scene=0x0604;
    CHECK(bc_sign(0,&h,BC_ENDING,game)==BC_SIGN_WAIT);          /* el final */
    h.scene=BC_ENDING;
    CHECK(bc_sign(0,&h,0,game)==BC_SIGN_WAIT);                  /* de vuelta al título */
    CHECK(bc_sign(0,&h,BC_DEMO,game)==BC_SIGN_WAIT);
    h.scene=0x0302;
    CHECK(bc_sign(0,&h,BC_DEMO,game)==BC_SIGN_WAIT);            /* se acaba la partida */
    bc_have_none(&h);
    CHECK(bc_sign(0,&h,0,game)==BC_SIGN_WAIT);                  /* el otro archivo de paquetes (el idioma), en el título */
    CHECK(bc_sign(0,&h,BC_DEMO+3u,game)==BC_SIGN_WAIT);
    h.scene=BC_DEMO+5u;
    CHECK(bc_sign(0,&h,0x0100,game)==BC_SIGN_LOADING);          /* (no pasa: de la demostración se va a la 0000) */
}

/* ---- una partida entera de verdad ---- */
static void test_trace(const char *path)
{
    FILE *file=fopen(path,"rb");unsigned char r[8];unsigned n=0,at=0,level;
    if(!file){printf("no se puede abrir %s\n",path);bad++;return;}
    for(level=5;level<8;level++){
        BcfSettings s;unsigned found=0;
        bcf_defaults(&s);s.difficulty=(unsigned char)level;fresh(&s,0);to_menu();to_game(1);
        rewind(file);
        for(n=0;fread(r,1,8,file)==8;n++){
            ram[0x5934]=r[0];ram[0x5d2e]=r[1];ram[0x58a6]=r[2];ram[0x581d]=r[4];ram[0x8268]=r[5];ram[0x83a8]=r[6];
            if(f.phase==PLAY)ram[0x58a4]=r[3]?r[3]:1;              /* la portada ya está en la partida: que no la dé por acabada antes de empezar */
            f.clock=100;                                         /* que no cuente: la traza es más larga que su reloj */
            step();
            if(last==BCF_UNLOCK){found++;at=n;}
            if(last==BCF_PAUSE){bad++;printf("FALLA: pausa en la traza\n");break;}
        }
        if(level<6)CHECK(found==0);
        else{CHECK(found==1);CHECK(at==178638);}
    }
    printf("traza: %u interrupciones; FREE PLAY se abre en la %u\n",n,at);
    fclose(file);
}

int main(int argc,char **argv)
{
    test_title();test_buttons();test_free_play();test_pages();test_pause();test_unlock();test_file();test_quiet();
    test_arcade();test_stages();
    test_sign();test_loads();
    if(argc>1)test_trace(argv[1]);
    printf("portada: %d comprobaciones, %d fallan\n",checks,bad);
    return bad?1:0;
}
