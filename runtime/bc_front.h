/* La portada de la versión de Saturn: Game Start y Options en lugar de las monedas y del menú de servicio de la
 * recreativa (fase 4). Hecha a imagen de la de The Punisher.
 *
 * Una sola fuente para la consola (saturn/bc_main.c, con BC_MENU) y para el PC (tools/host/bc_free.c, --menu). C sin
 * nada del aparato: recibe los mandos y mira la RAM del juego; da las tres palabras de entrada de la placa, los
 * créditos (runtime/bc_machine.h, m_credits), una rejilla de letras para el fondo 1 (runtime/bc_screen.h, bcs_menu) y
 * lo que tiene que hacer quien llama. En la consola su código y sus textos van en el cartucho.
 *
 * CÓMO SE ENTRA EN EL JUEGO. El juego corre siempre con monedas y un contador de créditos por jugador, y las monedas
 * las pone el programa. En la demostración, Start pone un crédito: el juego la deja y va a su título, que se queda
 * esperando un Start; encima sale el menú. Game Start da a cada jugador sus créditos (el ajuste CREDITS) y pulsa
 * Start por quien lo haya elegido. Desde ahí, empezar, entrar a media partida y continuar son cosa del juego: cada
 * Start de quien no juega gasta uno de los suyos. Cuando ya no juega nadie los que sobren se quitan, y el juego
 * vuelve a su demostración.
 *
 * LOS AJUSTES QUE EL JUEGO LEE AL ENCENDER (dificultad, vidas, vida extra, jugadores, idioma, voces y región) piden
 * reiniciarlo. Es un reinicio entero de la máquina que no se ve: si el menú está abierto se queda en pantalla la
 * última imagen del título, con el menú encima, y el juego arranca detrás.
 *
 * LA PAUSA (fase 6, como en The Punisher). El Start de un jugador que está en pantalla, mientras se juega un tramo (el
 * modo 1C de la partida), no llega al juego: para la partida hasta el siguiente Start de cualquiera. bcf_step
 * devuelve entonces BCF_PAUSE y quien llama no da la interrupción. En todo lo demás Start es del juego: empezar,
 * entrar a media partida, continuar (el estado de ese jugador es 0) y lo que haga entre tramos; el Start de quien no
 * está en pantalla, si saca de la pausa, le llega además al juego. A+B+C+Start lleva al menú también desde la pausa.
 * El rótulo es cosa de quien llama (runtime/bc_pause.h).
 *
 * FREE PLAY ESCONDIDO (fase 6, como en The Punisher). CREDITS va de 1 a 9 en redondo. FREE PLAY solo sale con L y R
 * mantenidos y RIGHT estando en 9; desde FREE PLAY, LEFT es 9 y RIGHT es 1. Así no se guarda: en la memoria queda el
 * valor de fábrica. Queda abierto para siempre (unlocked: entonces es un valor más, a la derecha del 9, y se guarda)
 * cuando alguien se pasa el juego en EXTRA HARD o HARDEST habiendo empezado con Game Start y con los créditos
 * contados; continuar vale. bcf_step lo dice con BCF_UNLOCK en la interrupción en que el juego entra en su final, y
 * quien llama lo guarda en la memoria en ese momento, sin que nadie pulse SAVE. Cuando esa partida acaba, el menú se
 * abre solo con el aviso FREE PLAY UNLOCKED y la música de final de nivel del juego; mientras dura no atiende a los
 * botones.
 *
 * MODO ARCADE (fase 6, como en The Punisher). En las opciones, con L y R mantenidos, arriba y abajo seis veces
 * (doce pulsaciones, empezando por arriba; soltar L o R, u otro botón, empieza la cuenta otra vez) lo pone y lo quita.
 * Sale ARCADE MODE ENABLED o DISABLED abajo a la derecha tres segundos, con un sonido del juego (la moneda y el fin
 * de partida). Con él no hay créditos del menú: Game Start cierra el menú y deja el juego en su demostración, sin
 * créditos; L y R de cada mando son la ranura de monedas de ese jugador (los bits 12 a 15 de la palabra de sistema de
 * la placa: el juego cuenta la moneda, la hace sonar y sale a su título) y Start es del juego, como en la recreativa.
 * Sin créditos, Start abre el menú. El juego se reinicia al salir del menú si el modo ha cambiado (arcade_run): con él
 * se quedan los INSERT COIN del programa (runtime/bc_machine.h, m_signs). No se guarda nunca, y una partida así no
 * abre nada.
 *
 * STAGE SELECT (fase 6, como en The Punisher). En las opciones, R Y L X A B R seguidos (menos de un segundo entre
 * dos; desde la segunda, esas pulsaciones no hacen nada más) abre la página STAGE SELECT, a la derecha de OPTIONS 2,
 * hasta que se apague la consola. Queda abierta para siempre (bit 1 de unlocked) al pasarse el juego en HARDEST como
 * hay que pasárselo. La página es una lista (v0.4.7): STAGE 1 a STAGE 7 y EXIT; A, C o Start en una fila empiezan la
 * partida en ese nivel, y GAME START, en la portada, la empieza en el 1. El juego hace su elección de personaje
 * de siempre (modos 04 y 08 de la partida) y, al acabarla (modo 0C), force dice una vez el nivel que hay que escribir en su byte de nivel
 * (FF5934; lo hace quien llama: runtime/bc_machine.h, m_stage); el juego abre ese nivel con su rótulo. Una partida
 * que no empieza en el nivel 1 no abre nada.
 *
 * L Y R cambian de página en las opciones al soltarlos, y solo si no se ha pulsado el otro mientras tanto. Con los dos
 * mantenidos el cursor no se mueve. */
#ifndef BC_FRONT_H
#define BC_FRONT_H
enum{BCF_COLS=44,BCF_ROWS=28,BCF_PADS=4,BCF_BUTTONS=6,BCF_REGIONS=3};
enum{BCF_SCORES=280,BCF_FILE=304};       /* bytes de la clasificación del juego y del archivo de la memoria de la consola */
/* Los mandos, como los da quien llama: un bit por botón, a 1 pulsado. Los seis de acción, seguidos. */
enum{BCF_RIGHT=1,BCF_LEFT=2,BCF_DOWN=4,BCF_UP=8,BCF_A=0x10,BCF_B=0x20,BCF_C=0x40,BCF_X=0x80,BCF_Y=0x100,BCF_Z=0x200,
     BCF_L=0x400,BCF_R=0x800,BCF_START=0x1000};
enum{BCF_SPECIAL,BCF_ATTACK,BCF_JUMP,BCF_ACTIONS};     /* lo que hace un botón: el especial (ataque y salto a la vez), el ataque y el salto */
typedef struct{
    unsigned char difficulty;            /* 0 a 7, como la recreativa; de fábrica, 3 */
    unsigned char lives;                 /* 0 a 7: las parejas de la recreativa (al empezar y al continuar); de fábrica, 5 */
    unsigned char extend;                /* 0 a 7: vida extra por puntos; de fábrica, 7, ninguna */
    unsigned char credits;               /* 1 a 9: las veces que cada jugador puede empezar, entrar o continuar; 0, sin límite (FREE PLAY) */
    unsigned char players;               /* 0, dos jugadores; 1, cuatro (con multitap) */
    unsigned char language;              /* 0 inglés, 1 español, 2 portugués, 3 japonés */
    unsigned char voices;                /* 0 las de exportación, 1 las japonesas */
    unsigned char region;                /* el byte de región del programa: 4 Europa, 2 Asia, 0 Japón */
    unsigned char button[BCF_ACTIONS];   /* qué botón (0 A, 1 B... 5 Z) hace cada cosa */
    unsigned char unlocked;              /* lo abierto para siempre por pasarse el juego como hay que pasárselo: bit 0, FREE PLAY; bit 1, STAGE SELECT */
}BcfSettings;
typedef struct{
    unsigned char screen,row;
    BcfSettings settings;                /* los que se están tocando */
    unsigned char regions,region[BCF_REGIONS];   /* las regiones que lleva el disco; con menos de dos no hay fila */
    unsigned char memory;                /* si hay memoria donde guardar: sin ella no hay fila */
    unsigned char memory_load;           /* la fila SYSTEM MEMORY: 0 SAVE, 1 LOAD */
    unsigned char memory_note;           /* lo que se dice de ella: 0 nada, 1 OK, 2 NO DATA, 3 NO SPACE, 4 FAILED, 5 NO MEMORY */
    const unsigned short *music,*sound;  /* la prueba de sonido: los códigos del juego (0: no hay fila) */
    unsigned short musics,sounds,music_at,sound_at;
    unsigned short play;                 /* con BCF_SOUND, el código que hay que tocar */
    unsigned char arcade;                /* el modo ARCADE está puesto (no se guarda) */
    unsigned char stages;                /* la página STAGE SELECT está abierta por el truco (hasta apagar) */
    const unsigned char *titles[3];      /* los rótulos de entrada de los niveles como los tiene el programa, en inglés,
                                          * español y portugués (BCF_TITLES_*); 0: no se ponen. Lo pone quien llama */
    unsigned char set;                   /* SOUND SET: 0, los sonidos cargados con el menú; n, los de la zona n de la lista */
    unsigned char stage;                 /* el nivel en el que empieza la partida: 0 a 6 (la fila elegida en STAGE SELECT; 0 con GAME START) */
}BcfMenu;
/* Lo que devuelve bcf_step. RESTART: reiniciar la máquina con los ajustes de game (y, si scores no es 0, con la
 * clasificación que haya en la RAM); la llamada siguiente es ya la de la primera interrupción de la ejecución nueva.
 * MEMORY: guardar o leer (menu.memory_load) menu.settings y la clasificación, y decir en memory_note cómo ha ido.
 * SOUND: tocar menu.play. QUIET: se deja de probar; que vuelva la música del juego.
 * PAUSE: la partida está en pausa. La interrupción no se da: se espera un barrido y se vuelve a llamar, con los mandos
 * de entonces, hasta que devuelva otra cosa. Lo que deja en out mientras tanto no es para nadie.
 * UNLOCK: se acaba de pasar el juego y FREE PLAY queda abierto (game.unlocked). Hay que guardarlo ya en la memoria
 * (bcf_unlock_file) y dar la interrupción como siempre. */
enum{BCF_GO,BCF_RESTART,BCF_MEMORY,BCF_SOUND,BCF_QUIET,BCF_PAUSE,BCF_UNLOCK};
enum{BCF_SEEN,BCF_STILL,BCF_BLACK};      /* cover: se ve el juego, se queda la última imagen, no se ve nada */
/* Una casilla de la rejilla: 0, en blanco; BCF_KEEP, la que tenga el juego; si no, el código de la casilla, con el
 * bit BCF_LIT si lleva el color de lo elegido. */
#define BCF_KEEP 0xffffu
#define BCF_LIT 0x8000u
/* Dónde tiene el programa europeo los rótulos de entrada de los niveles, por idioma: ocho palabras con dónde empieza
 * cada texto (desde ahí mismo) y los textos, cada uno con su número de letras delante, las letras en palabras AFxx
 * (ASCII + 10h; el espacio, 20h), 0000 entre líneas y 0800 al final. Los del 2 al 7 llevan delante la línea STAGE n. */
#define BCF_TITLES_EN 0x17c960u
#define BCF_TITLES_ES 0x17cc6eu
#define BCF_TITLES_PT 0x17cfd0u
typedef struct{
    BcfSettings game;                    /* los ajustes con los que está en marcha el juego */
    BcfMenu menu;
    unsigned char phase;
    unsigned char menu_on;               /* el menú está abierto */
    unsigned char cover;                 /* lo que se ve del juego */
    unsigned char grid_on;               /* el fondo 1 es la rejilla */
    unsigned char dim;                   /* lo que hay detrás de la rejilla va oscurecido */
    unsigned char quiet;                 /* el juego no suena */
    unsigned char redraw;                /* la rejilla ha cambiado (la pone a 1 bcf_step; quien quiera, a 0) */
    unsigned char scores;                /* al reiniciar: la clasificación de la RAM es buena (el juego había arrancado) */
    unsigned char open,want,who;         /* hay que abrir el menú; se ha elegido Game Start; el mando que lo eligió */
    unsigned char testing,tested_at;     /* se está probando un sonido, y la fila en la que se pidió */
    unsigned char say_wait;              /* llamadas que faltan para pedir la voz del título, desde que se abre el menú */
    unsigned char saying;                /* llamadas que le quedan a la voz del título: moverse por el menú no la corta */
    unsigned char paused;                /* la partida está en pausa */
    unsigned char chord;                 /* L y R han estado pulsados a la vez desde que se pulsó el primero de los dos */
    unsigned char honest;                /* la partida en curso vale para abrir FREE PLAY: empezó con los créditos contados */
    unsigned char notice;                /* el aviso de FREE PLAY abierto: 1, hay que darlo cuando se abra el menú; 2, se está viendo */
    unsigned short noticed;              /* las llamadas que lleva el aviso en pantalla */
    unsigned short scene;                /* nivel y zona del juego en la llamada anterior, con partida */
    unsigned char gained;                /* lo que ha abierto la última partida pasada (los bits de unlocked): lo que dice el aviso */
    unsigned char taps,seq;              /* lo que va hecho del gesto de ARCADE y de la secuencia de STAGE SELECT */
    unsigned char note;                  /* el rótulo de ARCADE: 0 nada, 1 ENABLED, 2 DISABLED */
    unsigned short seq_clock,note_clock; /* llamadas desde la última pulsación de la secuencia, y con el rótulo puesto */
    unsigned char staged;                /* por dónde va la partida camino de donde se le pone el nivel: 0, no ha empezado (modo 04); 1, no ha llegado
                                          * a la elección de personaje (08); 2, no la ha acabado; 3, ya está */
    unsigned char arcade_run;            /* el modo ARCADE con el que se arrancó el juego la última vez (quien llama: m_signs) */
    unsigned char coin[BCF_PADS],owed[BCF_PADS];     /* ARCADE: lo que le queda a la moneda que está entrando por cada ranura, y las que esperan */
    unsigned char force;                 /* distinto de 0 (solo en una llamada por partida): el nivel que hay que escribir ahora en FF5934 */
    unsigned char no_pause;              /* el disco del informe (se juega solo, para medir): Start no pausa */
    unsigned short unlock_test;          /* solo de prueba: a esa llamada de una partida, como si se pasara el juego en regla (0: nunca) */
    unsigned short held[BCF_PADS];       /* los mandos en la llamada anterior */
    unsigned short stale[BCF_PADS];      /* los botones que siguen pulsados desde el menú: no son para el juego */
    unsigned short clock,idle,hold;      /* interrupciones en esta fase, sin tocar nada en el menú, y con LEFT o RIGHT pulsado */
    unsigned short cell[BCF_ROWS*BCF_COLS];
}BcFront;
void bcf_defaults(BcfSettings *);
/* Los de fábrica en una consola con ese idioma puesto en su menú (0 inglés, 1 alemán, 2 francés, 3 español, 4 italiano,
 * 5 japonés): el del juego que le toca y, si es el japonés, sus voces y, si la lleva el disco, su región. */
void bcf_console(BcfSettings *,unsigned language,const BcfMenu *);
/* Unos ajustes leídos de la memoria: 0 si no valen. Si su región no la lleva este disco, se quedan con la europea. */
int bcf_fit(BcfSettings *,const BcfMenu *);
/* Al encender. Antes hay que poner a cero la estructura y rellenar en menu lo que ofrece el disco (regiones, memoria,
 * sonidos). El arranque del juego se ve. */
void bcf_open(BcFront *,const BcfSettings *);
/* Una vez por interrupción, antes de darla. pad: los cuatro mandos; ram: los 64 KB de la RAM del juego; out: las tres
 * palabras de entrada de la placa y la de créditos. */
unsigned bcf_step(BcFront *,const unsigned short *pad,const unsigned char *ram,unsigned *out);
/* El juego ya ha arrancado (la clasificación de su RAM es buena). */
int bcf_running(const BcFront *);
/* Hay partida, o está empezando o acabando: nadie cambia de mando. */
int bcf_playing(const BcFront *);
/* La partida está en pausa (lo último que ha devuelto bcf_step es BCF_PAUSE). */
int bcf_paused(const BcFront *);
/* La escena cuyos sonidos tienen que estar cargados: la del juego (key) o, con el menú abierto y SOUND SET en una zona,
 * la de esa zona, para oír en la prueba de sonido sus muestras como van en ella. */
unsigned bcf_sound_key(const BcFront *,unsigned key);
/* Después de cambiar algo de menu desde fuera (la nota de la memoria, los ajustes leídos): que se vea. */
void bcf_redraw(BcFront *);
/* La memoria de ajustes del juego (128 bytes) para esos ajustes. rom1: la página 1 del programa en su vista de datos,
 * de donde salen los valores de fábrica de cada región. */
void bcf_eeprom(const BcfSettings *,const unsigned char *rom1,unsigned char *eeprom);
/* El byte de idioma del juego (FF58B6). */
unsigned bcf_language(const BcfSettings *);
/* El archivo de la memoria de la consola: ajustes y clasificación, con una suma. bcf_unpack da 0 si no vale (y no toca
 * nada); scores puede ser 0. FREE PLAY abierto no se pierde al leer un archivo que no lo tenga. Un archivo de la
 * versión anterior ("BCS1": sin ese byte y con los botones en otro orden) se lee igual. */
void bcf_pack(unsigned char *file,const BcfSettings *,const unsigned char *scores);
int bcf_unpack(const unsigned char *file,BcfSettings *,unsigned char *scores,const BcfMenu *);
/* Con BCF_UNLOCK: el archivo que hay que guardar. file: lo que haya en la memoria, si have; si es bueno se queda como
 * está, con FREE PLAY abierto. Si no hay nada, o no vale, se hace uno con los ajustes de la partida y con scores, la
 * clasificación de ahora (si lo guardado es de la versión anterior, scores acaba con la suya). */
void bcf_unlock_file(unsigned char *file,int have,const BcFront *,unsigned char *scores);
#endif
