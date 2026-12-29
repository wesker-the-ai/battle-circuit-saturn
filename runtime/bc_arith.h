/* Ayudas aritméticas que el traductor deja fuera, para Saturn y para la ejecución libre del PC. Son las mismas que
 * lleva tools/host/bc_host.c (el comprobador contra MAME) y que prueba la batería de semántica.
 * Ninguna recibe punteros: lo que no cabe en el resultado va en sus bits altos (desbordamiento de la división y X de
 * la rotación en el bit 32; en BCD, V en el bit 8 y X en el bit 9).
 * Quien lo incluye define antes u32 y BC_FAIL(texto,valor), que no vuelve. */
unsigned long long f_divu(u32 n,u32 d){u32 q;d&=0xffff;if(!d)BC_FAIL("division por cero",0);q=n/d;if(q>0xffff)return (1ull<<32)|n;return ((n%d)<<16)|q;}
unsigned long long f_divs(u32 n,u32 d){long long nn=(int)n,dv=(short)d,q;if(!dv)BC_FAIL("division por cero",0);q=nn/dv;if(q>32767||q<-32768)return (1ull<<32)|n;return ((u32)((nn%dv)&0xffff)<<16)|(u32)(q&0xffff);}
unsigned long long f_roxl(u32 o,int n,int w,int x)
{
    int left=w>0,k;u32 m;
    if(!left)w=-w;
    x=x!=0;
    m=w==32?0xffffffffu:(1u<<w)-1;o&=m;
    for(k=n%(w+1);k>0;k--){
        if(left){int c=(o>>(w-1))&1;o=((o<<1)|(u32)x)&m;x=c;}
        else{int c=o&1;o=(o>>1)|((u32)x<<(w-1));x=c;}
    }
    return ((unsigned long long)x<<32)|o;
}
u32 f_abcd(u32 d,u32 s,int x)
{
    u32 ss,bc,dc,corf,rr;
    d&=0xff;s&=0xff;ss=d+s+(u32)(x!=0);
    bc=((s&d)|(~ss&s)|(~ss&d))&0x88;dc=(((ss+0x66)^ss)&0x110)>>1;
    corf=(bc|dc)-((bc|dc)>>2);rr=ss+corf;
    return (rr&0xff)|((((~ss&rr)>>7)&1)<<8)|((((bc|(ss&~rr))>>7)&1)<<9);
}
u32 f_sbcd(u32 d,u32 s,int x)
{
    u32 dd,bc,corf,rr;
    d&=0xff;s&=0xff;dd=d-s-(u32)(x!=0);
    bc=((~d&s)|(dd&~d)|(dd&s))&0x88;corf=bc-(bc>>2);rr=dd-corf;
    return (rr&0xff)|((((dd&~rr)>>7)&1)<<8)|((((bc|(~dd&rr))>>7)&1)<<9);
}
