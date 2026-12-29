#!/usr/bin/env python3
"""Compara, función a función y con entradas al azar, el C del traductor y el acortado (tools/lift_opt.py).

Cada entrada se ejecuta dos veces desde el mismo estado (registros, banderas y 16 MiB de memoria del 68000): una con el
código del traductor y otra con el acortado. Las dos veces tiene que pasar lo mismo y en el mismo orden:

  - las mismas instrucciones del 68000 (los avisos P(dirección))
  - las mismas escrituras en memoria y en la placa (dirección, tamaño y valor)
  - las mismas llamadas a otras funciones, saltos calculados y trampas, con los mismos registros. Las banderas, las que
    el código acortado dice que ha guardado: las demás tienen que ser de las que nadie lee (la marca CC_NONE)
  - al volver, los mismos registros, y las banderas igual

Las funciones a las que se llama no se ejecutan: en su lugar se revuelven los registros, las banderas y algo de
memoria, igual las dos veces, y casi siempre se vuelve a donde toca (algunas veces no, como cuando una rutina suelta su
retorno). Los accesos a memoria que se cruzan de página no se miran aquí (eso lo hace la partida en el PC): la memoria es
seguida. Una entrada al azar puede dar un bucle que no acaba: a las --steps instrucciones se corta, en el mismo sitio.

Dice también qué parte de las instrucciones de cada función se ha llegado a ejecutar.

uso: lift_fuzz.py --native LISTA --roots ENTRADAS [--runs 400] [--only DIRECCIÓN,...]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import re
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_host  # noqa: E402
import lift_opt  # noqa: E402
import sem_audit  # noqa: E402
import sh2_measure  # noqa: E402

HARNESS = r'''
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned long long u64;
/* ---- estado ---- */
Cpu cpu_;Cpu *R=&cpu_;u8 *PAGE[256];u8 *OPB;u32 lift_return_pc;u8 RAMB_[1];
static u8 *MEM;static u32 seed_now;static jmp_buf out;static int second;static u32 steps,steps_most=20000;
extern const u8 opt_joined[256];const u8 opt_joined[256]={0};
static u32 mix(u32 x){x^=x>>16;x*=0x7feb352du;x^=x>>15;x*=0x846ca68bu;x^=x>>16;return x;}
static u32 rnd_state;static u32 rnd(void){rnd_state=rnd_state*1664525u+1013904223u;return mix(rnd_state);}
/* ---- lo que pasa: un registro de sucesos por vuelta ---- */
#define EVENTS 60000u
typedef struct{u32 kind,a,b,c;}Event;
static Event log_[2][EVENTS];static u32 logged[2];
typedef struct{u32 r[16];u32 f[5];}Regs;
static Regs regs_[2][4096];static u32 kept[2];
static void event(u32 kind,u32 a,u32 b,u32 c){Event *e;if(logged[second]>=EVENTS)longjmp(out,2);e=&log_[second][logged[second]++];e->kind=kind;e->a=a;e->b=b;e->c=c;}
static void keep(void)
{
    Regs *r;if(kept[second]>=4096u)longjmp(out,2);
    r=&regs_[second][kept[second]++];memcpy(r->r,R->d,32);memcpy(r->r+8,R->a,32);
    r->f[0]=R->ccz;r->f[1]=R->ccn;r->f[2]=R->ccv;r->f[3]=R->ccc;r->f[4]=R->ccx;
}
static u8 *seen;                                                /* instrucciones ejecutadas (cobertura) */
void irq_check(u32 a){if(!second)seen[a&0xffffffu]=1;event(1,a,0,0);if(++steps>steps_most)longjmp(out,1);}
/* ---- memoria: 16 MiB seguidos; las escrituras se deshacen ---- */
typedef struct{u32 at;u32 old;}Undo;static Undo undo[EVENTS*4];static u32 undone;
static void put8(u32 a,u32 v){a&=0xffffffu;if(undone<EVENTS*4u){undo[undone].at=a;undo[undone++].old=MEM[a];}else longjmp(out,2);MEM[a]=(u8)v;}
u32 mem_r(u32 a,u32 n){u32 v=0,i;for(i=0;i<n;i++)v=(v<<8)|MEM[(a+i)&0xffffffu];return v;}
void mem_w(u32 a,u32 n,u32 v){u32 i;event(2,a&0xffffffu,n,n==1u?v&0xffu:n==2u?v&0xffffu:v);for(i=0;i<n;i++)put8(a+i,v>>(8u*(n-1u-i)));}
static u32 io_count;
u32 IOR8(u32 a){event(3,a,1,0);return mix(a^seed_now^io_count++)&0xffu;}
u32 IOR16(u32 a){event(3,a,2,0);return mix(a^seed_now^io_count++)&0xffffu;}
u32 IOR32(u32 a){event(3,a,4,0);return mix(a^seed_now^io_count++);}
void IOW8(u32 a,u32 v){event(4,a,1,v&0xffu);}
void IOW16(u32 a,u32 v){event(4,a,2,v&0xffffu);}
void IOW32(u32 a,u32 v){event(4,a,4,v);}
/* ---- salidas: en lugar de la función llamada ---- */
static u32 calls;
static u32 near_value(void){u32 k=rnd();switch(k&7u){case 0:return 0;case 1:return rnd()&0xfu;case 2:return 0xffff8000u|(rnd()&0x7ffeu);case 3:return 0xff8000u+(rnd()&0x7ffeu);
    case 4:return (u32)(s32)(s16)(rnd()&0xffu);case 5:return rnd()&0xfffffeu;case 6:return (rnd()&0xffff0000u)|(rnd()&0x1fu);default:return rnd();}}
static void shuffle(void)
{
    int i;u32 n;
    for(i=0;i<8;i++)if(rnd()&1u)R->d[i]=near_value();
    for(i=0;i<7;i++)if(i!=5&&(rnd()&1u))R->a[i]=near_value()&~1u;
    R->ccz=rnd()&1u;R->ccn=rnd()&1u;R->ccv=rnd()&1u;R->ccc=rnd()&1u;R->ccx=rnd()&1u;
    for(n=rnd()&3u;n;n--)put8(0xff8000u+(rnd()&0x7fffu),near_value());
}
void bc_leave(u32 kind,u32 at)                                  /* 5: llamada por su nombre; 6: despachador; 7: trampa; 8: SR */
{
    u32 k;
    event(kind,at,0,0);keep();
    rnd_state=mix(seed_now+0x9e3779b9u*++calls);
    if(kind>=7u){shuffle();return;}                             /* una trampa sigue por la instrucción siguiente */
    k=rnd()&63u;
    lift_return_pc=mem_r(R->a[7],4);R->a[7]+=4;                 /* RTS */
    if(k==0){lift_return_pc=mem_r(R->a[7],4);R->a[7]+=4;}       /* suelta su retorno: vuelve un nivel más allá */
    shuffle();
}
int lift_ret(u32 call_sp,u32 next){event(9,call_sp,next,lift_return_pc);keep();return R->a[7]!=call_sp||(rnd()&1u);}
void f_dispatch(u32 a){bc_leave(6,a);}
void lift_trap(int n,u32 a){bc_leave(7,((u32)n<<24)|a);}
void lift_sr_write(u32 v){bc_leave(8,v);}
void f_sysreg(void){bc_leave(8,0x1000000u);}
void f_badjump(u32 a){event(10,a,0,0);longjmp(out,3);}
void f_unhandled(u32 a){event(11,a,0,0);longjmp(out,3);}
static char fail_text[200];
void opt_cross(u32 from,u32 to){(void)from;(void)to;}
void opt_fail(const char *text,u32 a,u32 b){sprintf(fail_text,"%s (%x, %x)",text,a,b);longjmp(out,9);}
#define BC_FAIL(text,value) do{event(13,value,0,0);longjmp(out,3);}while(0)
#include "bc_arith.h"
typedef struct{u32 key;void(*first)(void),(*other)(void);u32 lines;}Pair;
extern const Pair pairs[];
extern const u32 line_at[];
/* ---- una vuelta ---- */
static int once(void(*run)(void),const Cpu *from,int which)
{
    int how;
    second=which;logged[which]=kept[which]=undone=steps=calls=io_count=0;cpu_=*from;lift_return_pc=0x123456u;
    rnd_state=mix(seed_now);
    how=setjmp(out);
    if(!how)run();
    if(!how){event(12,lift_return_pc,0,0);keep();}
    while(undone){undone--;MEM[undo[undone].at]=(u8)undo[undone].old;}
    return how;
}
static int same_regs(const Regs *a,const Regs *b)
{
    int i;
    if(memcmp(a->r,b->r,sizeof a->r))return 0;
    for(i=0;i<5;i++)if(b->f[i]!=CC_NONE&&a->f[i]!=CC_NONE&&!a->f[i]!=!b->f[i])return 0;
    return 1;
}
static void state(Cpu *c)
{
    int i;
    rnd_state=mix(seed_now^0x55aa1234u);
    for(i=0;i<8;i++){c->d[i]=near_value();c->a[i]=near_value()&~1u;}
    c->a[5]=0xff8000u;c->a[7]=0xff6000u+(rnd()&0x1ffeu);
    c->ccz=rnd()&1u;c->ccn=rnd()&1u;c->ccc=rnd()&1u;c->ccv=rnd()&1u;c->ccx=rnd()&1u;
}
static void memory(u32 seed)
{
    u32 i;rnd_state=mix(seed);
    for(i=0;i<0x1000000u;i+=4){u32 k=rnd(),v=near_value();if((k&3u)==0)v=(v<<16)|(near_value()&0xffffu);else if((k&3u)==1u)v=(v<<16)|(v&0xffu);
        MEM[i]=(u8)(v>>24);MEM[i+1]=(u8)(v>>16);MEM[i+2]=(u8)(v>>8);MEM[i+3]=(u8)v;}
}
int main(int argc,char **argv)
{
    u32 k,runs=(u32)atoi(argv[1]),from=(u32)atoi(argv[2]),step=(u32)atoi(argv[3]),i,total=0,cut=0,flags=0;
    if(argc>4)steps_most=(u32)atoi(argv[4]);
    MEM=malloc(0x1000000u);seen=calloc(0x1000000u,1);OPB=MEM;for(i=0;i<256u;i++)PAGE[i]=MEM+(i<<16);
    {u32 part,parts=4;                                          /* cuatro memorias al azar: rellenarla cuesta */
    for(part=0;part<parts;part++){
        memory(part*77u+from+1u);
        for(k=from;pairs[k].key;k++){
            u32 r;
            if((k-from)%step)continue;
            for(r=part*runs/parts;r<(part+1u)*runs/parts;r++){
                Cpu c;int a,b;u32 n;
                seed_now=mix(pairs[k].key*31u+r*0x10001u+7u);state(&c);
                a=once(pairs[k].first,&c,0);b=once(pairs[k].other,&c,1);total++;
                if(a==1)cut++;
                if(b==9){printf("%x vuelta %u: %s\n",pairs[k].key,r,fail_text);break;}
                n=logged[0]<logged[1]?logged[0]:logged[1];
                if(a==2||b==2)continue;                          /* no cabe en el registro */
                for(i=0;i<n;i++)if(memcmp(&log_[0][i],&log_[1][i],sizeof(Event)))break;
                if(a!=b||i<n||logged[0]!=logged[1]){
                    printf("%x vuelta %u: salidas %d %d, suceso %u de %u y %u:",pairs[k].key,r,a,b,i,logged[0],logged[1]);
                    if(i<n)printf(" %u %x %x %x / %u %x %x %x",log_[0][i].kind,log_[0][i].a,log_[0][i].b,log_[0][i].c,log_[1][i].kind,log_[1][i].a,log_[1][i].b,log_[1][i].c);
                    while(i&&log_[0][--i].kind!=1){}
                    printf(" tras %x\n",log_[0][i].a);break;
                }
                for(i=0;i<kept[0];i++){int j;for(j=0;j<5;j++)if(regs_[1][i].f[j]==CC_NONE)flags++;if(!same_regs(&regs_[0][i],&regs_[1][i]))break;}
                if(i<kept[0]){
                    int j;printf("%x vuelta %u: registros en la salida %u de %u:",pairs[k].key,r,i+1u,kept[0]);
                    for(j=0;j<16;j++)if(regs_[0][i].r[j]!=regs_[1][i].r[j])printf(" %c%d %x/%x",j<8?'d':'a',j&7,regs_[0][i].r[j],regs_[1][i].r[j]);
                    for(j=0;j<5;j++)if(regs_[1][i].f[j]!=CC_NONE&&!regs_[0][i].f[j]!=!regs_[1][i].f[j])printf(" bandera %c",'z'*(j==0)+'n'*(j==1)+'v'*(j==2)+'c'*(j==3)+'x'*(j==4));
                    printf("\n");break;
                }
            }
        }
    }}
    {u32 lines=0,hit=0,at=0,few=0;
    for(k=0;pairs[k].key;k++){
        u32 h=0;
        for(i=0;i<pairs[k].lines;i++)h+=seen[line_at[at+i]];
        if(!((k-from)%step)&&k>=from){lines+=pairs[k].lines;hit+=h;if(h*2u<pairs[k].lines){few++;}}
        at+=pairs[k].lines;
    }
    printf("fin %u %u %u %u %u %u\n",total,cut,flags,lines,hit,few);}
    return 0;
}
'''
MEMORY = r'''
extern u32 mem_r(u32,u32);extern void mem_w(u32,u32,u32);extern void bc_leave(u32,u32);extern void lift_trap(int,u32);extern void lift_sr_write(u32);
#undef RD8
#undef RD16
#undef RD32
#undef WR8
#undef WR16
#undef WR32
#undef ROM8
#undef ROM16
#undef ROM32
#undef RAM8
#undef RAM16
#undef RAM32
#undef RAMW8
#undef RAMW16
#undef RAMW32
#undef OP8
#undef OP16
#undef OP32
#define RD8(a) ((u8)mem_r((u32)(a),1))
#define RD16(a) ((u16)mem_r((u32)(a),2))
#define RD32(a) mem_r((u32)(a),4)
#define WR8(a,v) mem_w((u32)(a),1,(v))
#define WR16(a,v) mem_w((u32)(a),2,(v))
#define WR32(a,v) mem_w((u32)(a),4,(v))
#define ROM8(a) RD8(a)
#define ROM16(a) RD16(a)
#define ROM32(a) RD32(a)
#define RAM8(o) RD8(0xff0000u+(o))
#define RAM16(o) RD16(0xff0000u+(o))
#define RAM32(o) RD32(0xff0000u+(o))
#define RAMW8(o,v) WR8(0xff0000u+(o),v)
#define RAMW16(o,v) WR16(0xff0000u+(o),v)
#define RAMW32(o,v) WR32(0xff0000u+(o),v)
#define OP8(a) RD8((u32)(a)&0x3fffffu)
#define OP16(a) RD16((u32)(a)&0x3fffffu)
#define OP32(a) RD32((u32)(a)&0x3fffffu)
#undef P
'''


def join_original(root: int, functions, parts) -> str:
    """El C del traductor de una entrada y de los trozos que se le han unido, con saltos entre ellos en vez de llamadas:
    así las dos versiones llaman y vuelven en los mismos sitios. El resto queda tal cual."""
    out = []
    inside = set(parts)
    for f in parts:
        body = functions[f]
        body = re.sub(r"\bL([0-9a-f]+)\b", rf"L\1_{f:x}", body)
        body = re.sub(r"f_([0-9a-f]+)\(\);(?:CCAFTER\(\);)?return;", lambda m: f"goto T_{m[1]};" if int(m[1], 16) in inside else m[0], body)
        out.append(f"T_{f:x}:;\n{body}\nreturn;\n")
    return f"static void o_{root:x}(void){{\nint fz=0,fn=0,fc=0,fv=0,fx=0;\n" + "".join(out) + "}\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--map", default="f2-5")
    ap.add_argument("--native", required=True)
    ap.add_argument("--roots", required=True)
    ap.add_argument("--runs", type=int, default=400)
    ap.add_argument("--steps", type=int, default=3000)
    ap.add_argument("--jobs", type=int, default=12)
    ap.add_argument("--only", default="")
    ap.add_argument("--opt", default="-O1")
    a = ap.parse_args(argv)
    t0 = time.time()
    gcc = sem_audit.find_gcc(None)
    text = (ROOT / "work" / "lift" / f"{a.map}-host" / "lifted_mem.c").read_text()
    header, _ = sh2_measure.split_blocks(text)
    read = lambda p: {int(w, 16) for line in pathlib.Path(p).read_text().splitlines() for w in line.split("#")[0].split()[:1]}
    blocks, info, merged = lift_opt.build(text, read(a.native), read(a.roots), kernel=build_host.NATIVE)
    print(json.dumps(info, ensure_ascii=False))
    functions = {int(n, 16): b for n, b in re.findall(r"^void f_([0-9a-f]+)\(void\)\{(.*?)^\}", text, re.M | re.S)}
    only = {int(x, 16) for x in a.only.split(",") if x}
    if only:
        blocks = [(r, t) for r, t in blocks if r in only]
    out = ROOT / "work" / "lift-fuzz"
    out.mkdir(parents=True, exist_ok=True)
    base = header + MEMORY + "extern void irq_check(u32);\n"
    names = [r for r, _ in blocks]
    called = sorted({int(x, 16) for r, t in blocks for x in re.findall(r"\bf_([0-9a-f]+)\(\)", t)}
                    | {int(x, 16) for r, _ in blocks for p in merged[r].parts for x in re.findall(r"\bf_([0-9a-f]+)\(\)", functions[p])})
    chunks = []
    per = max(1, -(-len(blocks) // 24))
    first = re.compile(r"^(.*?)\n", re.S)
    for k in range(0, len(blocks), per):
        body = base + "#define P(a) do{CCOUT();irq_check(a);}while(0)\n"
        body += "".join(f"#define {c}{n} (R->{c}[{n}])\n" for c in "da" for n in range(8))
        for r, _ in blocks[k:k + per]:
            joined = []
            for f in merged[r].parts:
                b = functions[f]
                decl, _, rest = b.partition("\n")
                joined.append((f, rest))
            decl = functions[r].partition("\n")[0]
            body += join_original(r, dict(joined), merged[r].parts).replace("int fz=0,fn=0,fc=0,fv=0,fx=0;", decl if decl.strip() else "int fz=0,fn=0,fc=0,fv=0,fx=0;", 1)
        body += "".join(f"#undef {c}{n}\n" for c in "da" for n in range(8))
        body += "#undef P\n#define P(a) irq_check(a)\n#include \"bc_short.h\"\n"
        for r, t in blocks[k:k + per]:
            body += t.replace(f"void f_{r:x}(void)", f"static void s_{r:x}(void)", 1)
        body += "".join(f"void o__{r:x}(void){{o_{r:x}();}}void s__{r:x}(void){{s_{r:x}();}}\n" for r, _ in blocks[k:k + per])
        chunks.append((f"fuzz_{k // per:02d}", body))
    lines, table = [], []
    for r in names:
        at = sorted({x.pc for x in merged[r].lines if x.pc is not None})
        table.append(f"{{0x{r:x}u,o__{r:x},s__{r:x},{len(at)}u}},")
        lines += at
    main_c = (base + "#define P(a)\n#include \"bc_short.h\"\n" + HARNESS
              + "".join(f"void f_{x:x}(void){{bc_leave(5,0x{x:x}u);}}\n" for x in called)
              + "".join(f"extern void o__{r:x}(void),s__{r:x}(void);\n" for r in names)
              + "const Pair pairs[]={\n" + "\n".join(table) + "\n{0,0,0,0}};\n"
              + "const u32 line_at[]={" + ",".join(f"0x{x:x}u" for x in lines) + ",0};\n")
    chunks.append(("main", main_c))
    for old in out.glob("fuzz_*.*"):
        old.unlink()

    def compile_(job):
        name, body = job
        src = out / f"{name}.c"
        src.write_text(body, newline="\n")
        r = subprocess.run([gcc, a.opt, "-fno-strict-aliasing", "-DHOST", "-DPREEMPT", "-DBC_SHORT_FLAT", "-w", "-I", str(ROOT / "runtime"), "-c", str(src),
                            "-o", str(out / f"{name}.o")], capture_output=True, text=True)
        return name, r.returncode, r.stderr[-3000:]

    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        for name, rc, err in pool.map(compile_, chunks):
            if rc:
                print(f"FALLO {name}:\n{err}")
                return 1
    exe = out / "lift_fuzz.exe"
    r = subprocess.run([gcc, *[str(out / f"{n}.o") for n, _ in chunks], "-Wl,--stack,33554432", "-o", str(exe)], capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-3000:])
        return 1
    built = time.time() - t0
    jobs = min(a.jobs, len(names))
    runs = [subprocess.Popen([str(exe), str(a.runs), str(k), str(jobs), str(a.steps)], stdout=subprocess.PIPE, text=True) for k in range(jobs)]
    wrong, total = [], [0] * 6
    for p in runs:
        text_out = p.communicate()[0]
        done = False
        for line in text_out.splitlines():
            if line.startswith("fin "):
                done = True
                total = [x + int(y) for x, y in zip(total, line.split()[1:])]
            else:
                wrong.append(line)
        if not done:
            wrong.append(f"un proceso no ha terminado (código {p.returncode}): {text_out[-200:]}")
    result = dict(veredicto="PASA" if not wrong else "FALLA", funciones=len(names), vueltas=total[0], cortadas=total[1],
                  banderas_no_guardadas=total[2], instrucciones=total[3], ejecutadas=total[4],
                  funciones_con_menos_de_la_mitad=total[5], fallos=len(wrong), segundos=[round(built), round(time.time() - t0)])
    for line in wrong[:40]:
        print(line)
    print(json.dumps(result, ensure_ascii=False))
    (out / "resultado.json").write_text(json.dumps(dict(result, detalle=wrong), indent=1, ensure_ascii=False), encoding="utf-8")
    return 0 if not wrong else 1


if __name__ == "__main__":
    sys.exit(main())
