/* Accesos de 32 bits del código traducido y del intérprete en Saturn (fase 4).
 *
 * El traductor trae unas rutinas auxiliares que leen y escriben byte a byte y que el compilador deja, una copia por
 * archivo, junto al código que las usa: en el cartucho, que es de donde más cuesta traer código. Aquí hay una sola
 * copia, que va a la RAM alta con el resto del programa, y accede por palabras: el SH-2 y el 68000 guardan los
 * números en el mismo orden.
 *   dirección múltiplo de 4   un acceso de 32 bits (no puede cruzar de página)
 *   dirección par             dos accesos de 16 bits, cada uno por su página (la segunda mitad puede caer en la
 *                             página siguiente)
 *   dirección impar           el 68000 daría error de dirección; aquí lo da el SH-2 (bc_fault en bc_main.c). Un
 *                             juego correcto no lo hace.
 * Todas las páginas de PAGE[] empiezan en múltiplo de 4 (saturn/bc_main.c).
 * tools/build_saturn.py añade a la cabecera del C traducido las macros que llaman aquí (SATURN_MEM).
 */
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
extern u8 *PAGE[256];
#define PW(a) ((volatile u16 *)(void *)(PAGE[((a)>>16)&0xffu]+((a)&0xffffu)))

u32 bc_rd32(u32 a)
{
    if(!(a&2u))return *(volatile u32 *)(void *)PW(a);
    return ((u32)*PW(a)<<16)|*PW(a+2u);
}

void bc_wr32(u32 a,u32 v)
{
    if(!(a&2u)){*(volatile u32 *)(void *)PW(a)=v;return;}
    *PW(a)=(u16)(v>>16);
    *PW(a+2u)=(u16)v;
}
