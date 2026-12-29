/* Instrucciones que la imagen única no lleva como código (fase 4).
 *
 * Saturn lleva una sola imagen del programa (tools/saturn_image.py). En unos pocos bytes el juego lee sus propias
 * instrucciones como datos: ahí la imagen lleva el dato, que es lo que leen el código traducido y el intérprete
 * sin coste alguno. Lo único que necesita esas instrucciones como código es el intérprete cuando las ejecuta, y
 * para eso van aparte, en tramos: cada uno cubre bloques enteros de 64 bytes más un margen para la instrucción
 * que empiece al final del último.
 *
 * El intérprete mira en bc_fix_map (un bit por bloque de 64 bytes de los 4 MB del programa) antes de cada
 * instrucción; si el bloque está marcado, lee las palabras de esa instrucción del tramo (bc_fix_base) en vez de la
 * imagen. Sin tramos cargados (el comprobador del PC con las dos vistas) el mapa está a cero y no cambia nada.
 *
 * Formato de los tramos (big-endian), el que escribe tools/saturn_image.py:
 *   u32 dirección del primer byte (múltiplo de 64), u32 largo en bytes (par), los bytes; termina con 0xFFFFFFFF.
 * Quien lo incluye define u8 y u32. Una sola vez por programa. */
#define BC_FIX_SPANS 32
#define BC_FIX_MARGIN 16u
u8 bc_fix_map[8192];
static struct{u32 base,bytes;const u8 *data;}bc_fix_span[BC_FIX_SPANS];static unsigned bc_fix_spans;
static u32 bc_fix_be32(const u8 *p){return ((u32)p[0]<<24)|((u32)p[1]<<16)|((u32)p[2]<<8)|p[3];}
/* data: los tramos tal como están en el archivo, en una dirección par. Devuelve cuántos hay, o -1 si no caben. */
static int bc_fix_load(const u8 *data)
{
    bc_fix_spans=0;
    for(;;){
        u32 base=bc_fix_be32(data),bytes,block;
        if(base==0xffffffffu)return (int)bc_fix_spans;
        bytes=bc_fix_be32(data+4);
        if(bc_fix_spans>=BC_FIX_SPANS||(base&63u)||(bytes&1u)||bytes<=BC_FIX_MARGIN||base+bytes>0x400000u)return -1;
        bc_fix_span[bc_fix_spans].base=base;bc_fix_span[bc_fix_spans].bytes=bytes;bc_fix_span[bc_fix_spans].data=data+8;bc_fix_spans++;
        for(block=base>>6;block<(base+bytes-BC_FIX_MARGIN)>>6;block++)bc_fix_map[block>>3]|=(u8)(1u<<(block&7u));
        data+=8u+bytes;
    }
}
/* Para una instrucción que empieza en pc dentro de un bloque marcado: puntero p tal que p+dirección da el byte de
 * código de esa dirección. 0 si pc no está en ningún tramo. */
const u8 *bc_fix_base(u32 pc)
{
    unsigned i;
    for(i=0;i<bc_fix_spans;i++)if(pc-bc_fix_span[i].base<bc_fix_span[i].bytes-BC_FIX_MARGIN)return bc_fix_span[i].data-bc_fix_span[i].base;
    return 0;
}
