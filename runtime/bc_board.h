/* La placa CPS-2 tal como la ve el programa de Battle Circuit, sin el registro de MAME: lo que usarán el entorno de
 * Saturn y la ejecución libre del PC. Una sola fuente; el comprobador del PC la valida contra las grabaciones de
 * MAME (bc_host --board: cada lectura del modelo se compara con la que dio MAME).
 *
 * En Saturn el código traducido accede a la placa de dos maneras:
 *   - por dirección fija: el traductor emite IOR8/16/32 e IOW8/16/32, que aquí son bc_io_read y bc_io_write;
 *   - a través de un registro de direcciones: lee o escribe la memoria de la página, sin pasar por aquí.
 * Por eso todo lo que la placa guarda vive en memoria que también está en la tabla de páginas (bc_board_pages), y
 * lo que necesita enterarse de una escritura (EEPROM, banco de objetos, copia de la paleta, paquete de sonido)
 * depende de que esa escritura llegue por dirección fija. bc_host --io-sites dice por dónde llega cada una.
 *
 * Direcciones (MAME 0.289, cps2.cpp, y lo visto en las diez grabaciones de la fase 3):
 *   400000-40000B  salida de objetos (memoria)
 *   618000-619FFF  RAM compartida con el procesador de sonido, bytes impares; el byte alto se lee FF
 *                  61801F: FF cuando el sonido ha recogido el paquete; 619FFF: 77, el sonido está vivo
 *   700000-701FFF  RAM de objetos, banco que no se ve (solo escritura); 708000-709FFF, el otro. El bit 0 de 8040E0
 *                  los cambia. Las repeticiones de 708000 (70A000...) no se usan.
 *   804000 mandos 1 y 2, 804010 mandos 3 y 4, 804020 sistema y, en el bit 0, la salida de la EEPROM (a 0 = activo)
 *   804030 volumen: E021 (sin RAM de ampliación ni adaptador de red); 8040B2: FFFF
 *   804040 byte alto: EEPROM (bit 4 dato, bit 5 reloj, bit 6 selección); byte bajo: contadores y bloqueos de monedas
 *   8040A0 nada; 8040E0 banco de objetos; 804100-80413F registros CPS-A; 804140-80417F registros CPS-B
 * La EEPROM es una 93C46 de 64 palabras de 16 bits; sigue el autómata de MAME (eepromser.cpp). Tras una orden de
 * escritura o de borrado está ocupada: con la selección activa y a la espera de una orden, la salida da 0 y no
 * admite otra orden. En MAME eso dura 1 o 2 ms, y el juego mira la salida hasta que da 1 (entre 43 y 84 veces en
 * las grabaciones). Aquí dura BC_EE_BUSY_READS lecturas de la salida. Con busy_external (el comprobador del PC,
 * que sigue el registro de MAME) dura hasta que quien la usa pone busy a 0.
 *
 * Quien incluye este archivo define antes u8, u16, u32 y, si quiere enterarse:
 *   BC_BOARD_BANK(b)      ha cambiado el banco de objetos (b->bank)
 *   BC_BOARD_PALETTE(b)   se ha escrito el registro de base de la paleta (CPS-A +0A): la placa copia la paleta
 *   BC_BOARD_UNKNOWN(b,a,write)   acceso a una dirección que la placa no tiene */
#ifndef BC_BOARD_H
#define BC_BOARD_H
#ifndef BC_BOARD_BANK
#define BC_BOARD_BANK(b) ((void)0)
#endif
#ifndef BC_BOARD_PALETTE
#define BC_BOARD_PALETTE(b) ((void)0)
#endif
#ifndef BC_BOARD_UNKNOWN
#define BC_BOARD_UNKNOWN(b,a,write) ((void)0)
#endif
#ifndef BC_EE_BUSY_READS
#define BC_EE_BUSY_READS 2
#endif
enum{BC_EE_RESET,BC_EE_START,BC_EE_COMMAND,BC_EE_READING,BC_EE_DATA,BC_EE_DONE};
typedef struct{
    u8 data[128];                /* 64 palabras, byte bajo primero (como el archivo de MAME) */
    u8 cs,clk,di,state,locked,bits,changed;
    u8 busy,busy_reads,busy_external;
    u16 command;u32 shift;
    u32 writes,erases,reads;     /* órdenes ejecutadas */
}BcEeprom;
typedef struct{
    u8 *io;                      /* 0x200 bytes: 804000..8041FF */
    u8 *qram;                    /* 0x2000 bytes: 618000..619FFF */
    u8 *obj[2];                  /* 0x2000 bytes cada banco */
    u8 *objout;                  /* 16 bytes: 400000..40000B */
    u32 bank;                    /* bit 0 de 8040E0: 0, el banco 0 se ve y el 1 está en 708000; 1, al revés */
    u16 in0,in1,in2;             /* entradas, a 0 = pulsado; el bit 0 de in2 lo pone la EEPROM */
    BcEeprom ee;
    u32 unknown_reads,unknown_writes,last_unknown;
}BcBoard;

static void bc_ee_init(BcEeprom *e,const u8 *initial)
{
    unsigned i;
    for(i=0;i<128;i++)e->data[i]=initial?initial[i]:0xff;
    e->cs=e->clk=e->di=0;e->state=BC_EE_RESET;e->locked=1;e->bits=0;e->changed=0;e->command=0;e->shift=0;
    e->busy=e->busy_reads=e->busy_external=0;
    e->writes=e->erases=e->reads=0;
}
/* La salida: en alto salvo mientras da un bit a cero de una lectura, o mientras está ocupada y espera una orden. */
static unsigned bc_ee_out(const BcEeprom *e)
{
    if(e->state==BC_EE_START&&e->busy)return 0;
    return !(e->state==BC_EE_READING&&!(e->shift&0x80000000u));
}
static void bc_ee_work(BcEeprom *e){e->busy=1;e->busy_reads=0;e->state=BC_EE_DONE;}
static void bc_ee_command(BcEeprom *e)
{
    unsigned op=(e->command>>6)&3,address=e->command&0x3f,i;
    switch(op){
    case 2:e->shift=0;e->state=BC_EE_READING;e->bits=0;e->reads++;break;                 /* leer: primero un bit a cero */
    case 1:e->shift=0;e->state=BC_EE_DATA;e->bits=0;break;                               /* escribir: faltan 16 bits */
    case 3:if(!e->locked){e->data[address*2]=e->data[address*2+1]=0xff;e->changed=1;e->erases++;}bc_ee_work(e);break;
    default:
        switch(address>>4){
        case 0:e->locked=1;e->state=BC_EE_RESET;break;                                   /* prohibir escrituras */
        case 3:e->locked=0;e->state=BC_EE_RESET;break;                                   /* permitirlas */
        case 2:if(!e->locked){for(i=0;i<128;i++)e->data[i]=0xff;e->changed=1;e->erases++;}bc_ee_work(e);break;
        default:e->shift=0;e->state=BC_EE_DATA;e->bits=0;break;                          /* escribir todas */
        }
    }
}
static void bc_ee_clock(BcEeprom *e)
{
    switch(e->state){
    case BC_EE_START:if(e->di&&!e->busy){e->command=0;e->bits=0;e->state=BC_EE_COMMAND;}break;
    case BC_EE_COMMAND:
        e->command=(u16)((e->command<<1)|e->di);
        if(++e->bits==8)bc_ee_command(e);
        break;
    case BC_EE_READING:{
        unsigned index=e->bits++;
        if(!(index&15)){unsigned a=((e->command&0x3f)+(index>>4))&0x3f;e->shift=((u32)e->data[a*2+1]<<24)|((u32)e->data[a*2]<<16);}
        else e->shift=(e->shift<<1)|1;
        break;}
    case BC_EE_DATA:
        e->shift=(e->shift<<1)|e->di;
        if(++e->bits==16){
            unsigned op=(e->command>>6)&3,address=e->command&0x3f,i;
            if(!e->locked){
                if(op==1){e->data[address*2]=(u8)e->shift;e->data[address*2+1]=(u8)(e->shift>>8);}
                else for(i=0;i<64;i++){e->data[i*2]=(u8)e->shift;e->data[i*2+1]=(u8)(e->shift>>8);}
                e->changed=1;e->writes++;
            }
            bc_ee_work(e);
        }
        break;
    default:break;
    }
}
/* Las tres líneas, en el orden en que MAME las aplica cuando cambian en la misma escritura: dato, reloj, selección. */
static void bc_ee_lines(BcEeprom *e,unsigned cs,unsigned clk,unsigned di)
{
    e->di=(u8)di;
    if(clk!=e->clk){e->clk=(u8)clk;if(clk)bc_ee_clock(e);}
    if(cs!=e->cs){e->cs=(u8)cs;if(cs){if(e->state==BC_EE_RESET)e->state=BC_EE_START;}else e->state=BC_EE_RESET;}
}

static void bc_board_in2(BcBoard *b)
{
    u16 w=(u16)((b->in2&~1u)|bc_ee_out(&b->ee));
    b->io[0x20]=(u8)(w>>8);b->io[0x21]=(u8)w;
}
/* Las entradas que el programa verá desde ahora (en Saturn, una vez por imagen, antes de su interrupción). */
static void bc_board_inputs(BcBoard *b,u32 in0,u32 in1,u32 in2)
{
    b->in0=(u16)in0;b->in1=(u16)in1;b->in2=(u16)in2;
    b->io[0x00]=(u8)(in0>>8);b->io[0x01]=(u8)in0;b->io[0x10]=(u8)(in1>>8);b->io[0x11]=(u8)in1;
    bc_board_in2(b);
}
static void bc_board_init(BcBoard *b,u8 *io,u8 *qram,u8 *obj0,u8 *obj1,u8 *objout,const u8 *eeprom)
{
    unsigned i;
    b->io=io;b->qram=qram;b->obj[0]=obj0;b->obj[1]=obj1;b->objout=objout;b->bank=0;
    b->unknown_reads=b->unknown_writes=b->last_unknown=0;
    for(i=0;i<0x200;i++)io[i]=0;
    for(i=0;i<0x2000;i++){qram[i]=0xff;obj0[i]=0;obj1[i]=0;}
    for(i=0;i<16;i++)objout[i]=0;
    qram[0x1fff]=0x77;
    io[0x30]=0xe0;io[0x31]=0x21;io[0xb2]=0xff;io[0xb3]=0xff;
    bc_ee_init(&b->ee,eeprom);
    bc_board_inputs(b,0xffff,0xffff,0xffff);
}
/* Dónde está un byte de la placa que es memoria sin más (0: no lo es). write: para escribir. */
static u8 *bc_board_memory(BcBoard *b,u32 a,int write)
{
    u32 page=a>>16;
    if(page==0x40)return a<0x40000cu?b->objout+(a-0x400000u):0;
    if(page==0x70){
        if(a>=0x708000u&&a<0x70a000u)return b->obj[b->bank?0:1]+(a&0x1fff);
        if(a<0x702000u&&write)return b->obj[b->bank?1:0]+(a&0x1fff);
        return 0;
    }
    return 0;
}
/* Palabra en una dirección par. */
static u32 bc_board_read16(BcBoard *b,u32 a)
{
    u8 *p;
    a&=0xfffffeu;
    if((p=bc_board_memory(b,a,0)))return (u32)p[0]<<8|p[1];
    if(a>=0x618000u&&a<0x61a000u){
        if(a==0x61801eu)return 0xffffu;
        if(a==0x619ffeu)return 0xff77u;
        return 0xff00u|b->qram[(a-0x618000u)+1];
    }
    if(a==0x804000u)return b->in0;
    if(a==0x804010u)return b->in1;
    if(a==0x804020u){
        u32 w=(b->in2&~1u)|bc_ee_out(&b->ee);
        /* Una lectura de la salida mientras está ocupada: tras BC_EE_BUSY_READS, deja de estarlo. */
        if(b->ee.busy&&b->ee.state==BC_EE_START&&!b->ee.busy_external&&++b->ee.busy_reads>=BC_EE_BUSY_READS){b->ee.busy=0;bc_board_in2(b);}
        return w;
    }
    if(a==0x804030u)return 0xe021u;
    if(a==0x8040b0u||a==0x8040b2u)return 0xffffu;
    b->unknown_reads++;b->last_unknown=a;BC_BOARD_UNKNOWN(b,a,0);
    return 0xffffu;
}
/* bytes: 1 o 2; una palabra, en una dirección par. */
static void bc_board_write(BcBoard *b,u32 a,u32 v,unsigned bytes)
{
    u8 *p;
    a&=0xffffffu;
    if((p=bc_board_memory(b,a,1))){if(bytes==2){p[0]=(u8)(v>>8);p[1]=(u8)v;}else p[0]=(u8)v;return;}
    if(a>=0x618000u&&a<0x61a000u){
        p=b->qram+(a-0x618000u);
        if(bytes==2){p[0]=(u8)(v>>8);p[1]=(u8)v;}else p[0]=(u8)v;
        return;
    }
    if(a>=0x804000u&&a<0x804200u){
        u32 r=a&0x1feu;
        p=b->io+(a-0x804000u);
        if(r==0x40){
            if(bytes==2||!(a&1)){
                unsigned pins=bytes==2?(v>>8)&0xff:v&0xff;
                bc_ee_lines(&b->ee,(pins>>6)&1,(pins>>5)&1,(pins>>4)&1);bc_board_in2(b);
            }
            if(bytes==2){p[0]=(u8)(v>>8);p[1]=(u8)v;}else p[0]=(u8)v;
            return;
        }
        if(r==0xe0){
            if(bytes==2){p[0]=(u8)(v>>8);p[1]=(u8)v;}else p[0]=(u8)v;
            if(bytes==2||(a&1)){u32 now=v&1;if(now!=b->bank){b->bank=now;BC_BOARD_BANK(b);}}
            return;
        }
        if(r==0xa0||r>=0x100){
            if(bytes==2){p[0]=(u8)(v>>8);p[1]=(u8)v;}else p[0]=(u8)v;
            if(r==0x10a)BC_BOARD_PALETTE(b);
            return;
        }
    }
    b->unknown_writes++;b->last_unknown=a;BC_BOARD_UNKNOWN(b,a,1);
}
#endif
