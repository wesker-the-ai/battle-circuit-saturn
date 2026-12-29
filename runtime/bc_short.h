/* Memoria, registros y banderas del código traducido acortado (tools/lift_opt.py). Va detrás de la cabecera del C
 * traducido, en el PC y en la consola.
 *
 * QP            puntero ya resuelto que acompaña a un registro de direcciones: QSET(q,a) lo calcula, QADD(q,c) lo mueve
 *               con él y QCOPY(q,p,c) lo saca del de otro registro. QSETS es para A7, que siempre apunta a la RAM
 * MR16(q,k,a)   leer 16 bits en a+k por el puntero q de a; MW16(q,k,a,v), escribir. Igual con 8 y 32
 * A5MR16(k)...  en FF8000+k: A5 vale siempre FF8000
 * GMR16(a)...   en cualquier dirección, buscando la página. CMR16(a)..., en una dirección fija
 * SDW(n,v)      guardar en R la palabra baja de Dn; SDB(n,v), el byte bajo
 * CCGET(x)      leer una bandera guardada; CCDEAD(m), las banderas de m (1 Z, 2 N, 4 V, 8 C, 16 X) quedan sin guardar
 *
 * En la consola un puntero resuelto es la dirección de memoria. Sigue valiendo si el registro se mueve a otra página
 * del 68000 solo si las dos páginas van seguidas en la memoria de la consola. En el PC cada acceso lo comprueba: que el
 * puntero es el de ese registro, y que entre la dirección con la que se calculó y la del acceso no hay un corte
 * (opt_joined, que sale del reparto de la imagen: tools/build_host.py). También que A5 y A7 son lo que se supone, y que
 * nadie lee una bandera que se dejó sin guardar. */
#ifndef BC_SHORT_H
#define BC_SHORT_H
#ifdef HOST
#define CC_NONE 0x5a5au                             /* una bandera sin guardar */
typedef struct{u32 from,now;}QP;
extern void opt_fail(const char *,u32,u32);
extern void opt_cross(u32,u32);                     /* desde dónde se calculó el puntero y adónde llega el acceso */
extern const u8 opt_joined[256];                    /* 1: en la consola, la página siguiente va detrás */
static inline void opt_look(QP q,u32 a,u32 k)
{
    u32 p=(q.from>>16)&0xffu,t=((a+k)>>16)&0xffu;
    if(q.now!=a)opt_fail("puntero de otro registro",q.now,a);
#ifndef BC_SHORT_FLAT                               /* tools/lift_fuzz.py: la memoria va toda seguida */
    if(p!=t&&!(p+1u==t&&opt_joined[p])&&!(t+1u==p&&opt_joined[t]))opt_cross(q.from,a+k);
#endif
}
static inline u32 opt_a5(void){if(R->a[5]!=0xff8000u)opt_fail("A5 no vale FF8000",R->a[5],0);return 0xff8000u;}
#define QSET(q,a) ((q).from=(q).now=(a))
#define QSETS(q,a) do{(q).from=(q).now=(a);if((((a)>>16)&0xffu)!=0xffu)opt_fail("A7 fuera de la RAM",a,0);}while(0)
#define QADD(q,c) ((q).now+=(u32)(c))
#define QCOPY(q,p,c) ((q).from=(p).from,(q).now=(p).now+(u32)(c))
#define MR8(q,k,a) ({opt_look(q,a,(u32)(k));RD8((a)+(u32)(k));})
#define MR16(q,k,a) ({opt_look(q,a,(u32)(k));RD16((a)+(u32)(k));})
#define MR32(q,k,a) ({opt_look(q,a,(u32)(k));RD32((a)+(u32)(k));})
#define MW8(q,k,a,v) do{u32 v_=(v);opt_look(q,a,(u32)(k));WR8((a)+(u32)(k),v_);}while(0)
#define MW16(q,k,a,v) do{u32 v_=(v);opt_look(q,a,(u32)(k));WR16((a)+(u32)(k),v_);}while(0)
#define MW32(q,k,a,v) do{u32 v_=(v);opt_look(q,a,(u32)(k));WR32((a)+(u32)(k),v_);}while(0)
#define A5 opt_a5()
#define A5MR8(k) RD8(opt_a5()+(u32)(k))
#define A5MR16(k) RD16(opt_a5()+(u32)(k))
#define A5MR32(k) RD32(opt_a5()+(u32)(k))
#define A5MW8(k,v) WR8(opt_a5()+(u32)(k),v)
#define A5MW16(k,v) WR16(opt_a5()+(u32)(k),v)
#define A5MW32(k,v) WR32(opt_a5()+(u32)(k),v)
#define GMR8(a) RD8(a)
#define GMR16(a) RD16(a)
#define GMR32(a) RD32(a)
#define GMW8(a,v) WR8(a,v)
#define GMW16(a,v) WR16(a,v)
#define GMW32(a,v) WR32(a,v)
#define CMR8(a) RD8(a)
#define CMR16(a) RD16(a)
#define CMR32(a) RD32(a)
#define CMW8(a,v) WR8(a,v)
#define CMW16(a,v) WR16(a,v)
#define CMW32(a,v) WR32(a,v)
#define SDW(n,v) (*(u16 *)(void *)&R->d[n]=(u16)(v))
#define SDB(n,v) (*(u8 *)(void *)&R->d[n]=(u8)(v))
#define CCGET(x) ({u32 c_=(x);if(c_==CC_NONE)opt_fail("bandera que se dejo sin guardar",0,0);(int)c_;})
#define CCDEAD(m) do{if((m)&1)R->ccz=CC_NONE;if((m)&2)R->ccn=CC_NONE;if((m)&4)R->ccv=CC_NONE;if((m)&8)R->ccc=CC_NONE;\
    if((m)&16)R->ccx=CC_NONE;}while(0)
#else
typedef u8 *QP;
/* Está alineada (saturn/bc_main.c). Sin decirlo aquí, el compilador lee cada palabra de dirección fija en dos bytes. */
extern u8 RAMB[] __attribute__((aligned(4)));
#define QM8(p) (*(u8 *)(void *)(p))
#define QM16(p) (*(u16 *)(void *)(p))
#define QM32(p) (*(u32 *)(void *)(p))
static inline u32 q_r32(const u8 *p)                /* p es par: el 68000 no alinea a cuatro */
{
    u32 h=QM16(p),l=QM16(p+2);
    __asm__("shll16 %0\n\txtrct %1,%0":"+r"(l):"r"(h));
    return l;
}
static inline void q_w32(u8 *p,u32 v)
{
    u32 h;
    if(__builtin_constant_p(v))h=v>>16;else __asm__("swap.w %1,%0":"=r"(h):"r"(v));
    QM16(p)=(u16)h;QM16(p+2)=(u16)v;
}
#define QAT(a) (PAGE[((u32)(a)>>16)&0xffu]+((u32)(a)&0xffffu))
#define QSET(q,a) ((q)=QAT(a))
#define QSETS(q,a) ((q)=RAMB+((a)&0xffffu))
#define QADD(q,c) ((q)+=(c))
#define QCOPY(q,p,c) ((q)=(p)+(c))
#define MR8(q,k,a) QM8((q)+(k))
#define MR16(q,k,a) QM16((q)+(k))
#define MR32(q,k,a) q_r32((q)+(k))
#define MW8(q,k,a,v) (QM8((q)+(k))=(u8)(v))
#define MW16(q,k,a,v) (QM16((q)+(k))=(u16)(v))
#define MW32(q,k,a,v) q_w32((q)+(k),v)
/* Dirección que se sabe al compilar: en la RAM no hay nada que buscar, y se ve si es múltiplo de cuatro. */
#define QFIX(a) ((((u32)(a)>>16)&0xffu)==0xffu?RAMB+((u32)(a)&0xffffu):QAT(a))
#define A5 0xff8000u
#define A5MR8(k) CMR8(A5+(u32)(k))
#define A5MR16(k) CMR16(A5+(u32)(k))
#define A5MR32(k) CMR32(A5+(u32)(k))
#define A5MW8(k,v) CMW8(A5+(u32)(k),v)
#define A5MW16(k,v) CMW16(A5+(u32)(k),v)
#define A5MW32(k,v) CMW32(A5+(u32)(k),v)
#define GMR8(a) QM8(QAT(a))
#define GMR16(a) QM16(QAT(a))
#define GMR32(a) RD32(a)
#define GMW8(a,v) (QM8(QAT(a))=(u8)(v))
#define GMW16(a,v) (QM16(QAT(a))=(u16)(v))
#define GMW32(a,v) WR32(a,v)
#define CMR8(a) QM8(QFIX(a))
#define CMR16(a) QM16(QFIX(a))
#define CMR32(a) (((a)&2u)?q_r32(QFIX(a)):QM32(QFIX(a)))
#define CMW8(a,v) (QM8(QFIX(a))=(u8)(v))
#define CMW16(a,v) (QM16(QFIX(a))=(u16)(v))
#define CMW32(a,v) do{if((a)&2u)q_w32(QFIX(a),v);else QM32(QFIX(a))=(v);}while(0)
#undef OP8
#undef OP16
#undef OP32
#define OP8(a) QM8(OPB+((u32)(a)&0x3fffffu))
#define OP16(a) QM16(OPB+((u32)(a)&0x3fffffu))
#define OP32(a) q_r32(OPB+((u32)(a)&0x3fffffu))
#define SDW(n,v) (((u16 *)(void *)&R->d[n])[1]=(u16)(v))
#define SDB(n,v) (((u8 *)(void *)&R->d[n])[3]=(u8)(v))
#define CCGET(x) ((int)(x))
#define CCDEAD(m) ((void)0)
#endif
#endif
