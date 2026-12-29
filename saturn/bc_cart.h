/* El cartucho de 4 MB de RAM: ponerlo en marcha, comprobarlo entero y avisar si falta o no va bien (fase 4).
 *
 * A QUÉ RITMO SE LEE. El que da Sega en sus documentos para este cartucho, y el que pone libyaul (dram_cart_init), espera
 * tres ciclos por acceso; el que deja puesto la BIOS, quince. No todos los aparatos que hacen de cartucho aguantan el
 * primero, y cuando no lo aguantan no fallan siempre: de vez en cuando una lectura llega mal, y eso es una casilla rota o el
 * juego parado, minutos después. Dos casos conocidos:
 *   - SAROO, un lector de tarjetas SD que va en la ranura del cartucho y hace también de memoria. Lleva su propio ritmo, y
 *     lo pone él: hay que dejárselo. Se le conoce por un registro suyo, que contesta "SR" en 25807000 (sin él ahí no hay
 *     nada: contesta el lector de CD, sin consecuencias), o por ese ritmo, si el registro del SCU se deja leer. Es lo que
 *     arregló el arranque de The Punisher en ese aparato; el valor es el que pone su propio programa.
 *   - Cartuchos justos de tiempo, que el autor de cps2saturn encontró en una consola con lector Fenrir: letras y objetos con
 *     puntos sueltos. De ahí sale el arreglo de aquí: probar el ritmo rápido con una prueba a fondo y, si no la pasa,
 *     quedarse con el de la BIOS, que es más lento pero vale para cualquiera.
 * La prueba (cart_bad) y los valores siguen a cps2saturn (saturn/boot/sat_cart_soak.c y sat_boot.c, licencia MIT, (c) 2026
 * lamb2k y colaboradores), con las direcciones cambiadas para que pase por los ocho medios megabytes.
 *
 * SI NO HAY CARTUCHO O NO GUARDA LO QUE SE LE ESCRIBE, el aviso de los juegos de Capcom para Saturn, en el idioma de la
 * consola: "no está insertado" o "no está bien insertado". Las pantallas están en el disco (NOCART.BIN, de
 * tools/cart_screens.py: 16 colores y 352x240 puntos de cuatro bits, 21 sectores cada una). Si el disco no las lleva, lo
 * mismo en dos idiomas con las letras de bc_panel.h.
 *
 * Solo de prueba, -DBC_SAROO_TEST: como si hubiera un SAROO. -DBC_CART_TEST=1: como si no hubiera cartucho; 2: como si
 * estuviera mal puesto; 3: como si no aguantara el ritmo rápido.
 *
 * Lo incluye saturn/bc_main.c, después del CD y de bc_panel.h. */
enum{CART_SEGA,CART_BIOS,CART_SAROO};               /* bc_diag[D_CART], el byte bajo */
#define CART_ASR0 (*(volatile u32 *)0x25fe00b0u)
#define CART_AREF (*(volatile u32 *)0x25fe00b8u)
#define CART_ID (*(volatile u8 *)0x24ffffffu)       /* 5C, el de 4 MB; 5A, el de 1 */
#define CART_SAROO_ASR0 0x38803880u
#define CART_SAROO_REG (*(volatile u16 *)0x25807000u)
#define CART_BLOCKS 8u                              /* medios megabytes */
#define CART_BLOCK 8192u                            /* palabras de 32 bits que se prueban en cada uno */
#define CART_PATIENCE 150u                          /* barridos: uno recién metido puede tardar en hacer buen contacto */
#define CART_PICTURE 43008u                         /* 32 bytes de colores y 352x240 puntos, redondeado a sectores */
static void cart_timing(u32 kind)
{
    static const u32 asr0[3]={0x23301ff0u,0x1ff01ff0u,CART_SAROO_ASR0};
    CART_ASR0=asr0[kind];CART_AREF=kind==CART_SEGA?0x13u:0x1fu;
}
/* Distinto de 0 si algo de lo que se escribe no vuelve igual. Primero una palabra distinta en cada página de 4 KiB, todas
 * escritas antes de leer ninguna: si dos direcciones van al mismo sitio, sale. Es lo que pasa en el cartucho de 1 MB, que son
 * dos chips de medio megabyte repetidos cuatro veces cada uno: por eso el sitio dentro de la página tiene que ser el mismo cada medio
 * megabyte. Después, en cada medio megabyte, 32 KiB
 * seguidos, con cuatro dibujos de bits, escritos sin caché y leídos por ella, por líneas, que es como lee el juego. */
static u32 cart_bad(void)
{
    volatile u32 *const w=(volatile u32 *)(uintptr_t)(CART|0x20000000u);const volatile u32 *const r=(const volatile u32 *)(uintptr_t)CART;
    u32 b,i,x,bad=0;
#define CART_PAGE_WORD(i) ((i)*1024u+((((i)&127u)*13u)&1023u))
#define CART_BLOCK_WORD(b) ((b)*(0x80000u/4u)+(b)*CART_BLOCK)
    for(i=0;i<1024u;i++)w[CART_PAGE_WORD(i)]=(i*0x9e3779b9u)^0x5aa5c33cu;
    for(i=0;i<1024u;i++)bad|=w[CART_PAGE_WORD(i)]^((i*0x9e3779b9u)^0x5aa5c33cu);
    if(bad)return bad;
    for(b=0,x=0;b<CART_BLOCKS;b++,x+=0x55555555u)for(i=0;i<CART_BLOCK;i++)w[CART_BLOCK_WORD(b)+i]=(i*0x9e3779b9u)^x;
    cpu_cache_purge();
    for(b=0,x=0;b<CART_BLOCKS;b++,x+=0x55555555u)for(i=0;i<CART_BLOCK;i++)bad|=r[CART_BLOCK_WORD(b)+i]^((i*0x9e3779b9u)^x);
    cpu_cache_purge();
    return bad;
}
/* El aviso, para siempre. wrong: hay algo en la ranura, pero no va bien. */
static void cart_warning(int wrong) __attribute__((noreturn));
static void cart_warning(int wrong)
{
#ifdef BC_PADS
    const u32 language=pads_console_language();
#else
    const u32 language=0;
#endif
    const u32 picture=(language==5u?2u:language==3u?4u:0u)+(wrong?1u:0u);
    bc_diag[D_ERROR]=0x21;bc_diag[D_VALUE]=(u32)wrong;bc_diag[D_TEXT]=(u32)(uintptr_t)(wrong?"el cartucho no va bien":"no hay cartucho");
    if(file_notice.lba&&!cd_read(file_notice.lba+picture*(CART_PICTURE/2048u),GFX_LOW,CART_PICTURE)){
        const u8 *from=GFX_LOW+32u+8u*176u;u32 x,y,i;               /* de sus 240 líneas, las 224 del centro */
        panel_open(0);
        for(i=0;i<16u;i++)PANEL_COLOUR[i]=(u16)((GFX_LOW[2u*i]<<8)|GFX_LOW[2u*i+1u]);
        for(y=0;y<224u;y++)for(x=0;x<88u;x++,from+=2)PANEL_DOTS[y*PANEL_LINE+x]=(u16)((from[0]<<8)|from[1]);
    }else{
        panel_open(0);
        panel_text(1,2,"4MB RAM CARTRIDGE",PANEL_YELLOW);
        panel_text(1,3,wrong?"IS NOT INSERTED CORRECTLY.":"IS NOT INSERTED.",PANEL_WHITE);
        panel_text(1,4,"TURN THE POWER OFF AND",PANEL_WHITE);panel_text(1,5,"INSERT IT.",PANEL_WHITE);
        panel_text(1,8,"CARTUCHO DE RAM DE 4MB",PANEL_YELLOW);
        panel_text(1,9,wrong?"NO ESTA BIEN INSERTADO.":"NO ESTA INSERTADO.",PANEL_WHITE);
        panel_text(1,10,"APAGA LA CONSOLA",PANEL_WHITE);panel_text(1,11,"E INSERTALO.",PANEL_WHITE);
    }
    panel_show();
    bc_diag[D_ENDED]=bc_diag[D_BLANKS];bc_diag[D_PHASE]=6;
    halt();
}
/* Lo deja listo para usar, con el ritmo que aguanta. Si no puede ser, avisa y no vuelve. */
static void cart_open(void)
{
    const u32 since=bc_diag[D_BLANKS];u32 kind=CART_SEGA,tries=0,id;
    if((CART_SAROO_REG==0x5253u&&CART_SAROO_REG==0x5253u)||CART_ASR0==CART_SAROO_ASR0)kind=CART_SAROO;
#ifdef BC_SAROO_TEST
    kind=CART_SAROO;
#endif
    dram_cart_init();                               /* lo enciende; de su respuesta no se depende: la da con el ritmo rápido */
    cart_timing(kind);
    id=CART_ID;
#if defined BC_CART_TEST&&BC_CART_TEST<3
    if(bc_diag[D_PHASE]==2)cart_warning(BC_CART_TEST==2);       /* siempre; así el compilador no quita lo demás del programa */
#endif
    for(;;tries++){
        u32 bad=cart_bad();
#if defined BC_CART_TEST&&BC_CART_TEST==3
        if(kind==CART_SEGA)bad=1;
#endif
        if(!bad)break;
        if(kind==CART_SEGA)kind=CART_BIOS;          /* y con ese se queda: el rápido ya ha fallado una vez */
        else if(bc_diag[D_BLANKS]-since>CART_PATIENCE)cart_warning((id&0xffu)==0x5cu);
        else{const u32 now=bc_diag[D_BLANKS];while(bc_diag[D_BLANKS]==now){}}
        cart_timing(kind);
    }
    bc_diag[D_CART]=kind|((tries>255u?255u:tries)<<8)|((id&0xffu)<<16);
}
