/* Ayudas big-endian para el núcleo de tareas nativo. Lo incluyen el comprobador del PC y, más adelante, el
 * entorno de Saturn, después de definir:
 *   cpu        el Cpu (lvalue)
 *   RAMB       los 64 KiB de RAM de trabajo
 *   K_FLAG(x)  valor de verdad de una bandera guardada (opcional)
 * Todos los datos del núcleo están en la RAM de trabajo. Adaptado de saturn/punisher_kernel_mem.h (The Punisher). */
#ifndef K_FLAG
#define K_FLAG(x) ((x)!=0)
#endif
static u32 r16(u32 a){a&=0xffff;return (u32)RAMB[a]<<8|RAMB[(a+1)&0xffff];}
static u32 r32(u32 a){return r16(a)<<16|r16(a+2);}
static void w16(u32 a,u32 v){a&=0xffff;RAMB[a]=(u8)(v>>8);RAMB[(a+1)&0xffff]=(u8)v;}
static void w32(u32 a,u32 v){w16(a,v>>16);w16(a+2,v);}
static void setw(u32 *r,u32 v){*r=(*r&0xffff0000u)|(v&0xffff);}
static u32 ccr(void){return (u32)K_FLAG(cpu.ccx)<<4|(u32)K_FLAG(cpu.ccn)<<3|(u32)K_FLAG(cpu.ccz)<<2|(u32)K_FLAG(cpu.ccv)<<1|(u32)K_FLAG(cpu.ccc);}
static void setflags(u32 w){cpu.ccx=!!(w&16);cpu.ccn=!!(w&8);cpu.ccz=!!(w&4);cpu.ccv=!!(w&2);cpu.ccc=!!(w&1);}
