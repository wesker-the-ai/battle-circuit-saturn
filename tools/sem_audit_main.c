/* Banco de pruebas de la batería de semántica (tools/sem_audit.py). Solo para pruebas en el PC.
   Ejecuta unidades traducidas a C (una instrucción o un tramo), un caso por línea, y escribe registros, banderas
   X N Z V C (en el orden del SR), la dirección de 68000 a la que llega y los bytes de RAM que cambian.
   uso: audit.exe ram.bin program.bin opcodes.bin casos.txt > host.txt
   Las ayudas de tiempo de ejecución (división, BCD, rotación con X) se comprueban aquí contra el 68000 de MAME. */
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned char u8;
typedef unsigned int u32;
typedef struct { u32 d[8]; u32 a[8]; u32 ccz, ccn, ccc, ccv, ccx; } Cpu;
static Cpu cpu;
Cpu *R = &cpu;
u8 *PAGE[256];
u8 RAMB[0x10000];
u8 ROMB[0x400000];
static u8 OPBUF[0x400000];
u8 *OPB = OPBUF;
static u8 SCRATCH[0x10010], RAM0[0x10000], REF[0x10000], ROM0[0x400000];
/* Memoria que no es RAM de trabajo pero en MAME se comporta como memoria normal (salida de objetos, memoria
   añadida, RAM de vídeo): se prueba igual que la RAM, con lo que diga cada caso y a cero lo demás. */
#define NAUX 5
static const u8 AUXPAGE[NAUX] = {0x40, 0x66, 0x90, 0x91, 0x92};
static u8 AUX[NAUX][0x10010], AUXREF[NAUX][0x10010];
#define SPIN 0x37ff00u      /* huecos de espera de la referencia (BC_SEM_SPIN) */
u32 lift_return_pc, audit_pc;
static jmp_buf jb;
static const char *why;
static void stop(const char *w) { why = w; longjmp(jb, 1); }
void audit_reach(u32 a) { audit_pc = a; longjmp(jb, 2); }
void f_badjump(u32 a) { (void)a; stop("badjump"); }
void f_sysreg(void) { stop("sysreg"); }
void f_unhandled(u32 a) { (void)a; stop("unhandled"); }
void f_dispatch(u32 a) { audit_reach(a); }

/* Ninguna de estas ayudas recibe punteros: lo que no cabe en el resultado va en sus bits altos (ver
 * tools/prepare_translator.py: con la dirección de una variable local pasada, gcc no convierte en salto la llamada
 * final de la rutina). */
/* divu/divs: cociente en la palabra baja y resto en la alta; con desbordamiento el registro no cambia y el bit 32
 * del resultado va a uno. */
unsigned long long f_divu(u32 n, u32 d)
{
    u32 q;
    d &= 0xffff;
    if (!d) stop("div0");
    q = n / d;
    if (q > 0xffff) return (1ull << 32) | n;
    return ((n % d) << 16) | q;
}
unsigned long long f_divs(u32 n, u32 d)
{
    long long nn = (int)n, dv = (short)d, q;
    if (!dv) stop("div0");
    q = nn / dv;
    if (q > 32767 || q < -32768) return (1ull << 32) | n;
    return ((u32)((nn % dv) & 0xffff) << 16) | (u32)(q & 0xffff);
}
/* Rotación a través de X: w > 0 a la izquierda, w < 0 a la derecha; |w| es el ancho en bits. Devuelve el valor y,
 * en el bit 32, la X que queda. */
unsigned long long f_roxl(u32 o, int n, int w, int x)
{
    int left = w > 0, k;
    u32 m;
    if (!left) w = -w;
    m = w == 32 ? 0xffffffffu : (1u << w) - 1;
    o &= m;
    x = x != 0;
    for (k = n % (w + 1); k > 0; k--) {
        if (left) { int c = (o >> (w - 1)) & 1; o = ((o << 1) | (u32)x) & m; x = c; }
        else { int c = o & 1; o = (o >> 1) | ((u32)x << (w - 1)); x = c; }
    }
    return ((unsigned long long)x << 32) | o;
}
/* BCD como lo hace el 68000 también con dígitos no válidos. Devuelve el byte, la bandera V en el bit 8 (el
 * desbordamiento de la corrección decimal) y la X que queda en el bit 9; N es el bit 7 del byte. Motorola da N y V
 * por indefinidas; el chip y MAME las dejan así. */
u32 f_abcd(u32 d, u32 s, int x)
{
    u32 ss, bc, dc, corf, rr;
    d &= 0xff; s &= 0xff;
    ss = d + s + (u32)(x != 0);
    bc = ((s & d) | (~ss & s) | (~ss & d)) & 0x88;
    dc = (((ss + 0x66) ^ ss) & 0x110) >> 1;
    corf = (bc | dc) - ((bc | dc) >> 2);
    rr = ss + corf;
    return (rr & 0xff) | ((((~ss & rr) >> 7) & 1) << 8) | ((((bc | (ss & ~rr)) >> 7) & 1) << 9);
}
u32 f_sbcd(u32 d, u32 s, int x)
{
    u32 dd, bc, corf, rr;
    d &= 0xff; s &= 0xff;
    dd = d - s - (u32)(x != 0);
    bc = ((~d & s) | (dd & ~d) | (dd & s)) & 0x88;
    corf = bc - (bc >> 2);
    rr = dd - corf;
    return (rr & 0xff) | ((((dd & ~rr) >> 7) & 1) << 8) | ((((bc | (~dd & rr)) >> 7) & 1) << 9);
}
/* Entrada y salida: aquí es memoria, como la ve MAME en las páginas que se prueban (0x40 y 0x66). */
static u8 *io(u32 a) { return PAGE[(a >> 16) & 0xff] + (a & 0xffff); }
u32 IOR8(u32 a) { return *io(a); }
u32 IOR16(u32 a) { u8 *p = io(a); return ((u32)p[0] << 8) | p[1]; }
u32 IOR32(u32 a) { return (IOR16(a) << 16) | IOR16(a + 2); }
void IOW8(u32 a, u32 v) { *io(a) = (u8)v; }
void IOW16(u32 a, u32 v) { u8 *p = io(a); p[0] = (u8)(v >> 8); p[1] = (u8)v; }
void IOW32(u32 a, u32 v) { IOW16(a, v >> 16); IOW16(a + 2, v); }

typedef void (*VF)(void);
extern const VF ITAB[];
extern const int NUNITS;

static int load(const char *path, u8 *dst, size_t max)
{
    FILE *f = fopen(path, "rb");
    if (!f) return 0;
    fread(dst, 1, max, f);
    fclose(f);
    return 1;
}

int main(int c, char **v)
{
    static char line[8192];
    FILE *cf;
    int i;
    if (c < 5 || !load(v[1], RAM0, sizeof RAM0) || !load(v[2], ROMB, sizeof ROMB) || !load(v[3], OPBUF, sizeof OPBUF)) return 2;
    cf = fopen(v[4], "r");
    if (!cf) return 2;
    memcpy(ROM0, ROMB, sizeof ROM0);
    for (i = 0; i < 256; i++) PAGE[i] = SCRATCH;
    for (i = 0; i < 0x38; i++) PAGE[i] = ROMB + ((u32)i << 16);
    PAGE[0xff] = RAMB;
    for (i = 0; i < NAUX; i++) PAGE[AUXPAGE[i]] = AUX[i];
    /* La referencia deja "bra.s *" en los huecos de espera y, en cada caso, en la palabra de cada salida. Aquí se
       pone lo mismo en la vista de código: una lectura relativa al PC que caiga ahí lee lo mismo en los dos lados. */
    for (i = 0; i < 8; i++) { OPBUF[SPIN + 8 * i] = 0x60; OPBUF[SPIN + 8 * i + 1] = 0xfe; }
    while (fgets(line, sizeof line, cf)) {
        char id[32], *p = line;
        u32 unit, start, nx, fl, np, k, x, ex[64], sv[64], nex = 0;
        int n, r;
        if (sscanf(p, "%31s %x %x %x%n", id, &unit, &start, &nx, &n) != 4) continue;
        p += n;
        for (k = 0; k < nx; k++) {
            sscanf(p, "%x%n", &x, &n); p += n;
            if ((x < SPIN || x >= SPIN + 64) && x + 1 < sizeof OPBUF && nex < 64) {
                ex[nex] = x; sv[nex++] = ((u32)OPBUF[x] << 8) | OPBUF[x + 1];
                OPBUF[x] = 0x60; OPBUF[x + 1] = 0xfe;
            }
        }
        for (i = 0; i < 8; i++) { sscanf(p, "%x%n", &cpu.d[i], &n); p += n; }
        for (i = 0; i < 8; i++) { sscanf(p, "%x%n", &cpu.a[i], &n); p += n; }
        sscanf(p, "%x %x%n", &fl, &np, &n); p += n;
        memcpy(RAMB, RAM0, sizeof RAMB);
        memcpy(REF, RAM0, sizeof REF);
        memset(AUX, 0, sizeof AUX);
        for (k = 0; k < np; k++) {
            u32 ad, val;
            sscanf(p, "%x %x%n", &ad, &val, &n); p += n;
            if (ad >= 0xff0000u) RAMB[ad & 0xffff] = REF[ad & 0xffff] = (u8)val;
            else PAGE[(ad >> 16) & 0xff][ad & 0xffff] = (u8)val;      /* solo en páginas de memoria auxiliar */
        }
        memcpy(AUXREF, AUX, sizeof AUX);
        memset(SCRATCH, 0, sizeof SCRATCH);
        cpu.ccc = fl & 1; cpu.ccv = (fl >> 1) & 1; cpu.ccz = (fl >> 2) & 1; cpu.ccn = (fl >> 3) & 1; cpu.ccx = (fl >> 4) & 1;
        why = "ok";
        audit_pc = lift_return_pc = 0xffffffffu;
        if ((int)unit >= NUNITS || !ITAB[unit]) why = "sin_traducir";
        else {
            r = setjmp(jb);
            if (!r) ITAB[unit]();
        }
        if (audit_pc == 0xffffffffu) audit_pc = lift_return_pc;      /* la unidad acabó en un rts */
        printf("%s %s %x", id, why, audit_pc);
        for (i = 0; i < 8; i++) printf(" %x", cpu.d[i]);
        for (i = 0; i < 8; i++) printf(" %x", cpu.a[i]);
        printf(" %x - |", (!!cpu.ccc) | (!!cpu.ccv << 1) | (!!cpu.ccz << 2) | (!!cpu.ccn << 3) | (!!cpu.ccx << 4));
        for (k = 0; k < 0x10000; k++) if (RAMB[k] != REF[k]) printf(" %x:%x", k, RAMB[k]);
        for (i = 0; i < NAUX; i++)
            if (memcmp(AUX[i], AUXREF[i], 0x10000))
                for (k = 0; k < 0x10000; k++)
                    if (AUX[i][k] != AUXREF[i][k]) printf(" %x:%x", ((u32)AUXPAGE[i] << 16) | k, AUX[i][k]);
        printf("\n");
        while (nex) { nex--; OPBUF[ex[nex]] = (u8)(sv[nex] >> 8); OPBUF[ex[nex] + 1] = (u8)sv[nex]; }
        /* Un caso no válido puede escribir en el ROM (en la placa no pasa nada): se deja como estaba para el siguiente. */
        if (memcmp(ROMB, ROM0, sizeof ROM0)) memcpy(ROMB, ROM0, sizeof ROM0);
    }
    return 0;
}
