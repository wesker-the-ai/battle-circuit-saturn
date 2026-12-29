/* Intérprete de 68000 para las rutinas que no van como código traducido (fase 4).
 *
 * Adaptado de saturn/punisher_interp.h (The Punisher). Se incluye al final de un trozo del C traducido, así que usa
 * el mismo bloque de registros (R), las mismas macros de memoria y las mismas puertas que las rutinas traducidas,
 * en el comprobador del PC y en la consola.
 *
 * bc_interp(pc) se comporta como una rutina traducida a la que se entra por pc: vuelve a quien la llamó en C cuando
 * el código del 68000 retorna por encima del nivel de pila con el que entró, y deja la continuación en
 * lift_return_pc. Dentro, las llamadas entre rutinas interpretadas son planas (sin recursión en C); una llamada a
 * una rutina traducida la ejecuta nativa. Las banderas viven en R->cc* todo el tiempo, que es como las deja y las
 * espera el código traducido en sus llamadas (CCOUT, CCAFTER).
 *
 * CPS-2: las palabras de la instrucción y los operandos relativos a PC (e inmediatos) se leen de la vista de código
 * descifrada (OP8, OP16, OP32); todo lo demás, de la vista de datos (RD8...), igual que hace el código traducido.
 *
 * Lo que el traductor no hace con las banderas "sin definir" del 68000 de MAME, aquí se hace igual que en el código
 * traducido: N y V tras ABCD y SBCD, y N=1, Z=0 tras un DIVU que desborda. */
extern int f_dispatch_try(u32);
void bc_interp(u32 pc);
#define I_DEPTH 24u
#define I_KERNEL 0x1170u                 /* entrada del planificador: la lleva el núcleo nativo (runtime/bc_kernel_body.h) */
#ifdef CC_NONE                           /* PC, con el código traducido acortado (bc_short.h): que esté guardada */
#define i_flag(f) ((u32)(CCGET(f)!=0))
#else
#define i_flag(f) ((u32)((f)!=0))
#endif
#ifdef HOST
#ifdef PREEMPT
#undef P
#define P(a) irq_check(a)                /* las banderas ya están en R */
#endif
#endif
/* Cualquier acceso puede dar en la placa: el intérprete no conoce sus sitios, así que mira la página en todos y los
 * de la placa pasan por IOR/IOW (el modelo de la placa), igual en el PC que en la consola. Son las mismas páginas
 * que el traductor manda por IOR/IOW cuando la dirección es fija. */
#ifndef IO_PAGE
#define IO_PAGE(a) ((((u32)(a)>>16)&0xffu)==0x80u||(((u32)(a)>>16)&0xffu)==0x70u||(((u32)(a)>>16)&0xffu)==0x61u||(((u32)(a)>>16)&0xffu)==0x40u||(((u32)(a)>>16)&0xffu)==0x66u)
#endif
static u32 i_r8(u32 a){return IO_PAGE(a)?(IOR8(a&0xffffffu)&0xffu):(u32)RD8(a);}
static u32 i_r16(u32 a){return IO_PAGE(a)?(IOR16(a&0xffffffu)&0xffffu):(u32)RD16(a);}
static u32 i_r32(u32 a){if(IO_PAGE(a)){u32 h=IOR16(a&0xffffffu)&0xffffu;return (h<<16)|(IOR16((a+2u)&0xffffffu)&0xffffu);}return RD32(a);}
static void i_w8(u32 a,u32 v){if(IO_PAGE(a))IOW8(a&0xffffffu,v&0xffu);else WR8(a,(u8)v);}
static void i_w16(u32 a,u32 v){if(IO_PAGE(a))IOW16(a&0xffffffu,v&0xffffu);else WR16(a,(u16)v);}
static void i_w32(u32 a,u32 v){if(IO_PAGE(a)){IOW16(a&0xffffffu,v>>16);IOW16((a+2u)&0xffffffu,v&0xffffu);}else WR32(a,v);}
/* Palabras de la instrucción en curso. Salen de la vista de código (OPB) salvo en los pocos bloques donde la imagen
 * única de Saturn lleva datos en lugar de código: ahí, de los tramos de runtime/bc_fix.h. i_fb se fija antes de
 * cada instrucción. Los operandos relativos a PC no pasan por aquí: esos se leen siempre de OPB. */
extern u8 bc_fix_map[];extern const u8 *bc_fix_base(u32 pc);
static const u8 *i_fb;
static const u8 i_bit[8]={1,2,4,8,16,32,64,128};   /* el SH-2 no desplaza un número variable de bits de una vez */
/* Un bit por cada 16 bytes del primer MiB: ahí empieza alguna rutina traducida (lo genera el despachador:
 * tools/build_host.py). El intérprete lo mira en cada instrucción: si llega a una entrada traducida por un salto
 * corto, o porque la rutina anterior cae en ella, sigue en código traducido. */
extern const u8 bc_native_map[];
#define I_NATIVE_NEAR(pc) ((pc)<0x100000u&&(bc_native_map[(pc)>>7]&i_bit[((pc)>>4)&7u]))
#ifdef HOST
#ifdef ROM_SEEN
#define I_OP16(a) ({u32 a_=(u32)(a)&0x3fffffu;const u8 *p_=i_fb+a_;ROM_SEEN(a_,2,2);((u32)p_[0]<<8)|p_[1];})
#else
#define I_OP16(a) ({const u8 *p_=i_fb+((u32)(a)&0x3fffffu);((u32)p_[0]<<8)|p_[1];})
#endif
#else
#define I_OP16(a) ((u32)*(const u16*)(i_fb+((u32)(a)&0x3fffffu)))
#endif
#define I_FETCH_FROM(pc) do{i_fb=(const u8*)OPB;if(bc_fix_map[((pc)>>9)&0x1fffu]&i_bit[((pc)>>6)&7u]){const u8 *f_=bc_fix_base((pc)&0x3fffffu);if(f_)i_fb=f_;}}while(0)
static u32 i_rd(u32 a,u32 size){return size==1u?i_r8(a):size==2u?i_r16(a):i_r32(a);}
static void i_wr(u32 a,u32 size,u32 v){if(size==1u)i_w8(a,v&0xffu);else if(size==2u)i_w16(a,v&0xffffu);else i_w32(a,v);}
/* Operando en la vista de código: relativo a PC. Con BC_OP_END (Saturn: la imagen va empaquetada y solo sus
 * primeras páginas van seguidas desde OPB, tools/saturn_image.py), lo que no caiga entero antes de ahí se lee por
 * la tabla de páginas, que da los mismos bytes de la imagen. Solo llega tan lejos un índice de 32 bits. */
#ifdef BC_OP_END
static u32 i_opr(u32 a,u32 size)
{
    a&=0x3fffffu;
    if(a>BC_OP_END-4u)return i_rd(a,size);
    return size==1u?(u32)OP8(a):size==2u?(u32)OP16(a):(u32)OP32(a);
}
#else
static u32 i_opr(u32 a,u32 size){return size==1u?(u32)OP8(a):size==2u?(u32)OP16(a):(u32)OP32(a);}
#endif
#define I_PCMODE(mode,reg) ((mode)==7u&&(reg)>=2u)
static u32 i_ext(u32 *pc){u32 v=I_OP16(*pc);*pc+=2u;return v;}
static u32 i_imm(u32 size,u32 *pc){u32 v=i_ext(pc);if(size==1u)return v&0xffu;if(size==4u){v<<=16;v|=i_ext(pc);}return v;}
static u32 i_index(u32 base,u32 e)
{
    u32 x=(e&0x8000u)?R->a[(e>>12)&7u]:R->d[(e>>12)&7u];
    if(!(e&0x800u))x=(u32)(s32)(s16)x;
    return base+(u32)(s32)(s8)e+x;
}
static u32 i_step(u32 reg,u32 size){return (reg==7u&&size==1u)?2u:size;}
/* Dirección de un operando en memoria (modos 2..7). Dato inmediato: su dirección dentro de la instrucción. */
static u32 i_ea(u32 mode,u32 reg,u32 size,u32 *pc)
{
    u32 a,*A=&R->a[reg];
    switch(mode){
    case 2:return *A;
    case 3:a=*A;*A=a+i_step(reg,size);return a;
    case 4:*A-=i_step(reg,size);return *A;
    case 5:return *A+(u32)(s32)(s16)i_ext(pc);
    case 6:a=i_ext(pc);return i_index(*A,a);
    default:
        switch(reg){
        case 0:return (u32)(s32)(s16)i_ext(pc);
        case 1:a=i_ext(pc)<<16;a|=i_ext(pc);return a;
        case 2:a=*pc;return a+(u32)(s32)(s16)i_ext(pc);
        case 3:{u32 base=*pc;a=i_ext(pc);return i_index(base,a);}
        default:a=*pc;*pc+=size==4u?4u:2u;return size==1u?a+1u:a;
        }
    }
}
static u32 i_mask(u32 size){return size==1u?0xffu:size==2u?0xffffu:0xffffffffu;}
static u32 i_get(u32 mode,u32 reg,u32 size,u32 *pc,u32 *ea)
{
    if(mode==0u)return R->d[reg]&i_mask(size);
    if(mode==1u)return R->a[reg]&i_mask(size);
    *ea=i_ea(mode,reg,size,pc);
    return I_PCMODE(mode,reg)?i_opr(*ea,size):i_rd(*ea,size);
}
static void i_setd(u32 reg,u32 size,u32 v){u32 m=i_mask(size);R->d[reg]=(R->d[reg]&~m)|(v&m);}
static void i_put(u32 mode,u32 reg,u32 size,u32 ea,u32 v)
{
    if(mode==0u)i_setd(reg,size,v);else if(mode==1u)R->a[reg]=v;else i_wr(ea,size,v);
}
static void i_nz(u32 v,u32 size){R->ccz=!(v&i_mask(size));R->ccn=(v>>(size*8u-1u))&1u;}
static void i_log(u32 v,u32 size){i_nz(v,size);R->ccc=0;R->ccv=0;}
/* how: 1 X sigue a C; 2 Z solo se borra (ADDX, SUBX, NEGX). Operandos ya recortados a su tamaño. */
static u32 i_addf(u32 o,u32 s,u32 cin,u32 size,u32 how)
{
    u32 sh=size*8u-1u,v=(o+s+cin)&i_mask(size),c=cin?v<=o:v<o;
    if(how&2u){if(v)R->ccz=0;}else R->ccz=!v;
    R->ccn=v>>sh;R->ccv=((o^v)&(s^v))>>sh;R->ccc=c;if(how&1u)R->ccx=c;
    return v;
}
static u32 i_subf(u32 o,u32 s,u32 cin,u32 size,u32 how)
{
    u32 sh=size*8u-1u,v=(o-s-cin)&i_mask(size),c=cin?o<=s:o<s;
    if(how&2u){if(v)R->ccz=0;}else R->ccz=!v;
    R->ccn=v>>sh;R->ccv=((o^s)&(o^v))>>sh;R->ccc=c;if(how&1u)R->ccx=c;
    return v;
}
static int i_cond(u32 cc)
{
#define I_Z i_flag(R->ccz)
#define I_N i_flag(R->ccn)
#define I_C i_flag(R->ccc)
#define I_V i_flag(R->ccv)
    switch(cc){
    case 0:return 1;
    case 1:return 0;
    case 2:return !I_C&&!I_Z;
    case 3:return I_C||I_Z;
    case 4:return !I_C;
    case 5:return (int)I_C;
    case 6:return !I_Z;
    case 7:return (int)I_Z;
    case 8:return !I_V;
    case 9:return (int)I_V;
    case 10:return !I_N;
    case 11:return (int)I_N;
    case 12:return I_N==I_V;
    case 13:return I_N!=I_V;
    case 14:return !I_Z&&I_N==I_V;
    default:return I_Z||I_N!=I_V;
    }
}
/* type: 0 aritmético, 1 lógico, 2 rotación a través de X, 3 rotación. */
static u32 i_shift(u32 type,u32 left,u32 o,u32 n,u32 size)
{
    u32 bits=size*8u,m=i_mask(size),v=o,c=0,ov=0,top=o>>(bits-1u);
    if(type==2u){
        unsigned long long t=f_roxl(o,(int)n,left?(int)bits:-(int)bits,(int)i_flag(R->ccx));
        u32 x=(u32)(t>>32)&1u;
        v=(u32)t&m;R->ccx=x;i_nz(v,size);R->ccv=0;R->ccc=x;return v;
    }
    if(type==3u){
        u32 r=n%bits;
        if(left){if(r)v=((o<<r)|(o>>(bits-r)))&m;c=n?v&1u:0u;}
        else{if(r)v=((o>>r)|(o<<(bits-r)))&m;c=n?v>>(bits-1u):0u;}
        i_nz(v,size);R->ccv=0;R->ccc=c;return v;
    }
    if(left){
        v=n>=bits?0u:(o<<n)&m;
        c=(n&&n<=bits)?(o>>(bits-n))&1u:0u;
        if(type==0u&&n){
            if(n>=bits)ov=o!=0u;
            else{u32 high=m&~(m>>(n+1u));ov=(o&high)!=0u&&(o&high)!=high;}
        }
    }else if(type==1u){
        v=n>=bits?0u:o>>n;
        c=(n&&n<=bits)?(o>>(n-1u))&1u:0u;
    }else{
        u32 k=n>bits-1u?bits-1u:n;
        v=o>>k;if(top&&k)v|=m&~(m>>k);
        c=n?(n<bits?(o>>(n-1u))&1u:top):0u;
    }
    i_nz(v,size);R->ccv=ov;R->ccc=c;if(n)R->ccx=c;
    return v;
}
static void i_ccr_set(u32 v){R->ccc=v&1u;R->ccv=(v>>1)&1u;R->ccz=(v>>2)&1u;R->ccn=(v>>3)&1u;R->ccx=(v>>4)&1u;}
/* kind: 0 OR, 1 AND, 5 EOR con los cinco bits bajos de v. */
static void i_ccr_op(u32 kind,u32 v)
{
    u32 *flag[5],i;
    flag[0]=&R->ccc;flag[1]=&R->ccv;flag[2]=&R->ccz;flag[3]=&R->ccn;flag[4]=&R->ccx;
    for(i=0;i<5u;i++){
        u32 bit=(v>>i)&1u;
        if(kind==0u){if(bit)*flag[i]=1;}
        else if(kind==1u){if(!bit)*flag[i]=0;}
        else if(bit)*flag[i]=!i_flag(*flag[i]);
    }
}
#ifdef BC_INTERP_NOTE                    /* herramienta del PC: qué direcciones ejecuta el intérprete */
void bc_interp_note(u32 at);
#define I_NOTE(a) bc_interp_note(a)
#else
#define I_NOTE(a) ((void)0)
#endif
#ifdef BC_INTERP_STEP                    /* herramienta del PC: cuántas veces interpreta cada instrucción */
void bc_interp_step(u32 at);
#define I_STEP(a) bc_interp_step(a)
#else
#define I_STEP(a) ((void)0)
#endif
void bc_interp(u32 pc)
{
    static const u8 SIZE[4]={1,2,4,0};
    u32 shadow[I_DEPTH],depth=0,sp0=R->a[7];
    I_NOTE(pc);
    for(;;){
        u32 at=pc,op,mode,reg,size,ea=0,v,s,o,k,dr,target;
        if(pc==I_KERNEL){lift_kernel();return;}
        /* Una entrada de código traducido: acaba como un retorno de ese código (igual que un JMP a ella). */
        if(I_NATIVE_NEAR(pc)&&f_dispatch_try(pc)){s=R->a[7]-4u;v=lift_return_pc;goto returned;}
        I_STEP(at);
        P(at);
        I_FETCH_FROM(pc);
        op=I_OP16(pc);pc+=2u;mode=(op>>3)&7u;reg=op&7u;dr=(op>>9)&7u;k=(op>>6)&7u;size=SIZE[k&3u];
        switch(op>>12){
        case 0:
            if(op&0x100u){
                if(mode==1u){                          /* MOVEP */
                    u32 a=R->a[reg]+(u32)(s32)(s16)i_ext(&pc),d=R->d[dr];
                    if(k==4u){v=i_r8(a)<<8;v|=i_r8(a+2u);i_setd(dr,2,v);}
                    else if(k==5u){v=i_r8(a)<<24;v|=i_r8(a+2u)<<16;v|=i_r8(a+4u)<<8;v|=i_r8(a+6u);R->d[dr]=v;}
                    else if(k==6u){i_w8(a,(d>>8)&0xffu);i_w8(a+2u,d&0xffu);}
                    else{i_w8(a,d>>24);i_w8(a+2u,(d>>16)&0xffu);i_w8(a+4u,(d>>8)&0xffu);i_w8(a+6u,d&0xffu);}
                    continue;
                }
                s=R->d[dr];goto bit;
            }
            if(dr==4u){s=i_ext(&pc);goto bit;}
            if(!size||dr==7u)goto bad;
            if((op&0x3fu)==0x3cu){                     /* a CCR (byte) o a SR (palabra) */
                if(dr!=0u&&dr!=1u&&dr!=5u)goto bad;
                s=i_ext(&pc);
                if(size==1u)i_ccr_op(dr,s);
                else if(size==2u){if(dr==0u)lift_sr_or(s);else if(dr==1u)lift_sr_and(s);else lift_sr_eor(s);}
                else goto bad;
                continue;
            }
            s=i_imm(size,&pc);o=i_get(mode,reg,size,&pc,&ea);
            if(dr==0u){v=o|s;i_log(v,size);}
            else if(dr==1u){v=o&s;i_log(v,size);}
            else if(dr==2u)v=i_subf(o,s,0,size,1);
            else if(dr==3u)v=i_addf(o,s,0,size,1);
            else if(dr==5u){v=o^s;i_log(v,size);}
            else{i_subf(o,s,0,size,0);continue;}       /* CMPI */
            i_put(mode,reg,size,ea,v);continue;
        bit:
            k&=3u;                                     /* 0 BTST 1 BCHG 2 BCLR 3 BSET */
            if(mode==0u){
                s&=31u;o=R->d[reg];R->ccz=!((o>>s)&1u);
                if(k==1u)o^=1u<<s;else if(k==2u)o&=~(1u<<s);else if(k==3u)o|=1u<<s;
                if(k)R->d[reg]=o;
            }else{
                if(mode==1u)goto bad;
                s&=7u;ea=i_ea(mode,reg,1,&pc);o=I_PCMODE(mode,reg)?(u32)OP8(ea):i_r8(ea);R->ccz=!((o>>s)&1u);
                if(k==1u)o^=1u<<s;else if(k==2u)o&=~(1u<<s);else if(k==3u)o|=1u<<s;
                if(k)i_w8(ea,o&0xffu);
            }
            continue;
        case 1:case 2:case 3:                          /* MOVE, MOVEA */
            size=(op>>12)==1u?1u:(op>>12)==3u?2u:4u;
            v=i_get(mode,reg,size,&pc,&ea);
            if(k==1u){R->a[dr]=size==2u?(u32)(s32)(s16)v:v;continue;}
            if(k==0u)i_setd(dr,size,v);else i_wr(i_ea(k,dr,size,&pc),size,v);
            i_log(v,size);continue;
        case 4:
            if(op==0x4e75u){s=R->a[7];v=i_r32(s);R->a[7]=s+4u;goto returned;}       /* RTS */
            if(op==0x4e71u||op==0x4e70u)continue;                                    /* NOP, RESET */
            if(op==0x4e73u)return;                                                   /* RTE: quien entra en la interrupción desapila */
            if(op==0x4e72u){s=i_ext(&pc);lift_stop(s,pc);continue;}
            if((op&0xfff0u)==0x4e40u){lift_trap((int)(op&15u),pc);continue;}
            if((op&0xfff8u)==0x4e50u){R->a[7]-=4u;i_w32(R->a[7],R->a[reg]);R->a[reg]=R->a[7];R->a[7]+=(u32)(s32)(s16)i_ext(&pc);continue;}
            if((op&0xfff8u)==0x4e58u){R->a[7]=R->a[reg];v=i_r32(R->a[7]);R->a[7]+=4u;R->a[reg]=v;continue;}
            if((op&0xfff0u)==0x4e60u){f_sysreg();continue;}                          /* MOVE USP */
            if((op&0xffc0u)==0x4e80u){if(mode<2u||mode==3u||mode==4u)goto bad;target=i_ea(mode,reg,4,&pc);goto call;}
            if((op&0xffc0u)==0x4ec0u){
                if(mode<2u||mode==3u||mode==4u)goto bad;
                target=i_ea(mode,reg,4,&pc);
                /* Un salto puede irse a código traducido: acaba entonces como un retorno de ese código. */
                if(f_dispatch_try(target)){s=R->a[7]-4u;v=lift_return_pc;goto returned;}
                pc=target;continue;
            }
            if((op&0xf1c0u)==0x41c0u){if(mode<2u||mode==3u||mode==4u)goto bad;R->a[dr]=i_ea(mode,reg,4,&pc);continue;}   /* LEA */
            if((op&0xffc0u)==0x40c0u){                                               /* MOVE SR,ea */
                v=lift_sr_read();
                if(mode==0u)i_setd(reg,2,v);else{if(mode==1u)goto bad;i_w16(i_ea(mode,reg,2,&pc),v);}
                continue;
            }
            if((op&0xffc0u)==0x44c0u){i_ccr_set(i_get(mode,reg,2,&pc,&ea));continue;}
            if((op&0xffc0u)==0x46c0u){v=i_get(mode,reg,2,&pc,&ea);lift_sr_write(v);continue;}
            if((op&0xff00u)==0x4000u&&size){o=i_get(mode,reg,size,&pc,&ea);v=i_subf(0,o,i_flag(R->ccx),size,3);i_put(mode,reg,size,ea,v);continue;}
            if((op&0xff00u)==0x4200u&&size){i_get(mode,reg,size,&pc,&ea);i_put(mode,reg,size,ea,0);R->ccz=1;R->ccn=0;R->ccc=0;R->ccv=0;continue;}
            if((op&0xff00u)==0x4400u&&size){o=i_get(mode,reg,size,&pc,&ea);v=i_subf(0,o,0,size,1);i_put(mode,reg,size,ea,v);continue;}
            if((op&0xff00u)==0x4600u&&size){v=~i_get(mode,reg,size,&pc,&ea)&i_mask(size);i_put(mode,reg,size,ea,v);i_log(v,size);continue;}
            if((op&0xfff8u)==0x4840u){v=R->d[reg];v=(v<<16)|(v>>16);R->d[reg]=v;i_log(v,4);continue;}                     /* SWAP */
            if((op&0xffc0u)==0x4840u){if(mode<2u||mode==3u||mode==4u)goto bad;v=i_ea(mode,reg,4,&pc);R->a[7]-=4u;i_w32(R->a[7],v);continue;}   /* PEA */
            if((op&0xfff8u)==0x4880u){v=(u32)(s32)(s8)R->d[reg];i_setd(reg,2,v);i_log(v,2);continue;}                      /* EXT.W */
            if((op&0xfff8u)==0x48c0u){v=(u32)(s32)(s16)R->d[reg];R->d[reg]=v;i_log(v,4);continue;}                        /* EXT.L */
            if((op&0xfb80u)==0x4880u){                                               /* MOVEM */
                u32 list=i_ext(&pc),i,*r=&R->d[0],step=(op&0x40u)?4u:2u;
                if(!(op&0x400u)){                      /* registros a memoria */
                    if(mode==4u){
                        u32 p=R->a[reg];
                        for(i=0;i<16u;i++)if(list&(1u<<i)){p-=step;i_wr(p,step,r[15u-i]);}   /* el propio registro: su valor de antes */
                        R->a[reg]=p;
                    }else{
                        u32 p;
                        if(mode<2u||mode==3u)goto bad;
                        p=i_ea(mode,reg,4,&pc);
                        for(i=0;i<16u;i++)if(list&(1u<<i)){i_wr(p,step,r[i]);p+=step;}
                    }
                }else{
                    u32 p,code=I_PCMODE(mode,reg);
                    if(mode<2u||mode==4u)goto bad;
                    p=mode==3u?R->a[reg]:i_ea(mode,reg,4,&pc);
                    for(i=0;i<16u;i++)if(list&(1u<<i)){v=code?i_opr(p,step):i_rd(p,step);r[i]=step==2u?(u32)(s32)(s16)v:v;p+=step;}
                    if(mode==3u)R->a[reg]=p;
                }
                continue;
            }
            if((op&0xffc0u)==0x4ac0u){if(op==0x4afcu)goto bad;v=i_get(mode,reg,1,&pc,&ea);i_log(v,1);i_put(mode,reg,1,ea,v|0x80u);continue;}   /* TAS */
            if((op&0xff00u)==0x4a00u&&size){v=i_get(mode,reg,size,&pc,&ea);i_log(v,size);continue;}                         /* TST */
            goto bad;                                  /* CHK, NBCD, TRAPV, RTR, ILLEGAL */
        case 5:
            if(!size){
                u32 cc=(op>>8)&15u;
                if(mode==1u){                          /* DBcc */
                    u32 base=pc,d=(u32)(s32)(s16)i_ext(&pc);
                    if(!i_cond(cc)){v=(R->d[reg]-1u)&0xffffu;i_setd(reg,2,v);if(v!=0xffffu)pc=base+d;}
                    continue;
                }
                v=i_cond(cc)?0xffu:0u;                 /* Scc: el 68000 lee antes de escribir */
                if(mode==0u)i_setd(reg,1,v);else{ea=i_ea(mode,reg,1,&pc);i_r8(ea);i_w8(ea,v);}
                continue;
            }
            s=dr?dr:8u;
            if(mode==1u){if(op&0x100u)R->a[reg]-=s;else R->a[reg]+=s;continue;}
            o=i_get(mode,reg,size,&pc,&ea);
            v=(op&0x100u)?i_subf(o,s,0,size,1):i_addf(o,s,0,size,1);
            i_put(mode,reg,size,ea,v);continue;
        case 6:{
            u32 cc=(op>>8)&15u,base=pc,d=(u32)(s32)(s8)op;
            if(!(op&0xffu))d=(u32)(s32)(s16)i_ext(&pc);
            if(cc==1u){target=base+d;goto call;}       /* BSR */
            if(cc==0u||i_cond(cc))pc=base+d;
            continue;}
        case 7:
            if(op&0x100u)goto bad;
            v=(u32)(s32)(s8)op;R->d[dr]=v;i_log(v,4);continue;
        case 8:case 12:
            if(k==3u||k==7u){
                s=i_get(mode,reg,2,&pc,&ea);
                if((op>>12)==12u){                     /* MULU, MULS */
                    v=k==3u?(u32)(u16)R->d[dr]*(u32)(u16)s:(u32)((s32)(s16)R->d[dr]*(s32)(s16)s);
                    R->d[dr]=v;i_log(v,4);
                }else{                                 /* DIVU, DIVS: las banderas, como las deja el código traducido */
                    unsigned long long t=k==3u?f_divu(R->d[dr],s):f_divs(R->d[dr],s);
                    u32 ov=(u32)(t>>32)&1u;
                    R->d[dr]=v=(u32)t;R->ccv=ov;R->ccc=0;
                    if(!ov){R->ccz=!(v&0xffffu);R->ccn=(v>>15)&1u;}else{R->ccz=0;R->ccn=1;}
                }
                continue;
            }
            if((op&0x1f0u)==0x100u){                   /* ABCD, SBCD */
                if(mode==0u){s=R->d[reg]&0xffu;o=R->d[dr]&0xffu;}
                else{R->a[reg]-=i_step(reg,1);R->a[dr]-=i_step(dr,1);ea=R->a[dr];o=i_r8(ea);s=i_r8(R->a[reg]);}
                v=(op>>12)==12u?f_abcd(o,s,(int)i_flag(R->ccx)):f_sbcd(o,s,(int)i_flag(R->ccx));
                if(mode==0u)i_setd(dr,1,v);else i_w8(ea,v&0xffu);
                if(v&0xffu)R->ccz=0;
                R->ccx=(v>>9)&1u;R->ccc=R->ccx;R->ccn=(v>>7)&1u;R->ccv=(v>>8)&1u;continue;
            }
            if((op>>12)==12u&&(op&0x130u)==0x100u){    /* EXG */
                u32 *x,*y;
                if((op&0xf8u)==0x40u){x=&R->d[dr];y=&R->d[reg];}
                else if((op&0xf8u)==0x48u){x=&R->a[dr];y=&R->a[reg];}
                else if((op&0xf8u)==0x88u){x=&R->d[dr];y=&R->a[reg];}
                else goto bad;
                v=*x;*x=*y;*y=v;continue;
            }
            if(k<3u){
                s=i_get(mode,reg,size,&pc,&ea);o=R->d[dr]&i_mask(size);
                v=(op>>12)==12u?o&s:o|s;i_setd(dr,size,v);
            }else{
                if(mode<2u)goto bad;
                o=i_get(mode,reg,size,&pc,&ea);s=R->d[dr]&i_mask(size);
                v=(op>>12)==12u?o&s:o|s;i_wr(ea,size,v);
            }
            i_log(v,size);continue;
        case 9:case 13:{
            u32 add=(op>>12)==13u;
            if(k==3u||k==7u){                          /* ADDA, SUBA */
                s=i_get(mode,reg,k==3u?2u:4u,&pc,&ea);if(k==3u)s=(u32)(s32)(s16)s;
                if(add)R->a[dr]+=s;else R->a[dr]-=s;
                continue;
            }
            if(k>=4u&&mode<2u){                        /* ADDX, SUBX */
                u32 x;
                if(mode==0u){s=R->d[reg]&i_mask(size);o=R->d[dr]&i_mask(size);}
                else{R->a[reg]-=i_step(reg,size);s=i_rd(R->a[reg],size);R->a[dr]-=i_step(dr,size);ea=R->a[dr];o=i_rd(ea,size);}
                x=i_flag(R->ccx);
                v=add?i_addf(o,s,x,size,3):i_subf(o,s,x,size,3);
                if(mode==0u)i_setd(dr,size,v);else i_wr(ea,size,v);
                continue;
            }
            if(k<3u){
                s=i_get(mode,reg,size,&pc,&ea);o=R->d[dr]&i_mask(size);
                v=add?i_addf(o,s,0,size,1):i_subf(o,s,0,size,1);i_setd(dr,size,v);
            }else{
                o=i_get(mode,reg,size,&pc,&ea);s=R->d[dr]&i_mask(size);
                v=add?i_addf(o,s,0,size,1):i_subf(o,s,0,size,1);i_wr(ea,size,v);
            }
            continue;}
        case 11:
            if(k==3u||k==7u){                          /* CMPA */
                s=i_get(mode,reg,k==3u?2u:4u,&pc,&ea);if(k==3u)s=(u32)(s32)(s16)s;
                i_subf(R->a[dr],s,0,4,0);continue;
            }
            if(k<3u){s=i_get(mode,reg,size,&pc,&ea);i_subf(R->d[dr]&i_mask(size),s,0,size,0);continue;}
            if(mode==1u){                              /* CMPM */
                s=i_rd(R->a[reg],size);R->a[reg]+=i_step(reg,size);
                o=i_rd(R->a[dr],size);R->a[dr]+=i_step(dr,size);
                i_subf(o,s,0,size,0);continue;
            }
            o=i_get(mode,reg,size,&pc,&ea);v=o^(R->d[dr]&i_mask(size));     /* EOR */
            i_put(mode,reg,size,ea,v);i_log(v,size);continue;
        case 14:
            if(!size){                                 /* en memoria: un bit, palabra */
                if(mode<2u||(op&0x800u))goto bad;
                ea=i_ea(mode,reg,2,&pc);o=i_r16(ea);
                v=i_shift(dr&3u,op&0x100u,o,1,2);i_w16(ea,v);
            }else{
                u32 n=(op&0x20u)?R->d[dr]&63u:(dr?dr:8u);
                o=R->d[reg]&i_mask(size);
                v=i_shift(mode&3u,op&0x100u,o,n,size);i_setd(reg,size,v);
            }
            continue;
        default:goto bad;
        }
    call:
        /* JSR o BSR a target; pc es la instrucción siguiente. */
        R->a[7]-=4u;i_w32(R->a[7],pc);s=R->a[7];
        if(f_dispatch_try(target)||(depth==I_DEPTH&&(bc_interp(target),1))){
            /* Rutina nativa: acabó con un RTS (o soltando niveles) que dejó A7 por encima del hueco que tomó. */
            v=lift_return_pc;
            if(R->a[7]==s+4u){pc=v;continue;}
            s=R->a[7]-4u;goto returned;
        }
        shadow[depth++]=s;pc=target;continue;
    returned:
        /* Un RTS ha tomado la palabra larga de s y sigue en v. Los marcos por debajo de s ya no existen. */
        while(depth&&shadow[depth-1u]<s)depth--;
        if(depth&&shadow[depth-1u]==s){depth--;pc=v;continue;}
        if(!depth&&s-sp0<0x80000000u){lift_return_pc=v;return;}   /* por encima del nivel de entrada: el retorno de quien llamó en C */
        pc=v;continue;                                 /* una dirección que apiló el propio código */
    bad:
        f_unhandled(at);return;
    }
}
