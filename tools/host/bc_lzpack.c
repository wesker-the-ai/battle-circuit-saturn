/* bc_lzpack.c: comprime lo que lleva un paquete de gráficos de Saturn (fase 4) en el formato de
 * runtime/bc_unpack.h, y comprueba lo que ha hecho descomprimiéndolo con esa misma fuente, por tandas de un sector,
 * como lo recibe la consola.
 *
 * uso: bc_lzpack ENTRADA SALIDA [--parts A,B,...] [--skew N] [--depth N]
 *
 * ENTRADA: los bytes sin comprimir. SALIDA: el flujo comprimido (sin el relleno de BCU_TOKEN bytes que tiene que
 * llevar detrás: lo pone quien hace el paquete). --parts: lo que mide cada parte, para probar la entrega como en
 * la consola (por omisión, una sola). --skew: bytes del primer sector que ocupa la cabecera del paquete (por
 * omisión 128). --depth: candidatas que se miran por posición (por omisión 2048).
 *
 * Reparto casi óptimo: de atrás adelante, el coste más bajo de cada posición con las copias que hay (por cada
 * longitud, la más cercana), contando cada literal un byte, y dos o tres cada copia; lo que no cuenta —el byte de
 * más de las tandas largas de literales— es poco.
 * Imprime una línea: entrada, salida, testigos. Código de salida distinto de 0 si algo falla. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
#include "bc_unpack.h"

#define MIN_NEAR 3u
#define MIN_FAR 4u
#define NONE 0xffffffffu

static u8 *d;
static u32 n;

static u8 *out;
static u32 out_n, out_room, tokens;
static void put(u32 b)
{
    if (out_n == out_room) { out_room = out_room ? out_room * 2u : 1u << 16; out = realloc(out, out_room); if (!out) { fprintf(stderr, "sin memoria\n"); exit(2); } }
    out[out_n++] = (u8)b;
}
/* Un testigo: lits literales desde from y, si len no es 0, una copia de len bytes de off bytes atrás. */
static void emit(u32 from, u32 lits, u32 off, u32 len)
{
    u32 i, m;
    while (lits > BCU_LITERALS) {                   /* una tanda más larga de lo que cabe: testigos sin copia */
        put(0xf0); put(BCU_LITERALS - 15u);
        for (i = 0; i < BCU_LITERALS; i++) put(d[from + i]);
        put(0); put(0);
        from += BCU_LITERALS; lits -= BCU_LITERALS; tokens++;
    }
    if (!len && !lits) return;
    m = len ? len - (off <= BCU_NEAR ? MIN_NEAR : MIN_FAR) : 0;
    put(((lits < 15u ? lits : 15u) << 4) | (m < 15u ? m : 15u));
    if (lits >= 15u) put(lits - 15u);
    for (i = 0; i < lits; i++) put(d[from + i]);
    tokens++;
    if (!len) return;                               /* los últimos literales: ahí se acaba */
    if (off <= BCU_NEAR) put(0x80u | (off - 1u));
    else { put(off >> 8); put(off & 0xffu); }
    if (m >= 15u) put(m - 15u);
}
static void pack(u32 depth)
{
    u32 *head = malloc(sizeof(u32) * 65536u), *prev = malloc(sizeof(u32) * (n + 1u)), *cost = malloc(sizeof(u32) * (n + 1u));
    u16 *cl = calloc(n + 1u, sizeof(u16)), *co = calloc(n + 1u, sizeof(u16));
    u32 i;
    if (!head || !prev || !cost || !cl || !co) { fprintf(stderr, "sin memoria\n"); exit(2); }
    for (i = 0; i < 65536u; i++) head[i] = NONE;
    for (i = 0; i < n; i++) {                       /* la posición anterior con los mismos tres bytes */
        u32 h;
        if (i + 2u >= n) { prev[i] = NONE; continue; }
        h = (((u32)d[i] << 8) ^ ((u32)d[i + 1] << 4) ^ d[i + 2] ^ ((u32)d[i + 2] << 9)) & 0xffffu;
        prev[i] = head[h]; head[h] = i;
    }
    cost[n] = 0;
    for (i = n; i-- > 0;) {
        u32 best = MIN_NEAR - 1u, p = prev[i], looked = 0, max = n - i < BCU_COPY_FAR ? n - i : BCU_COPY_FAR, c = cost[i + 1] + 1u;
        u32 len_take = 0, off_take = 0;
        while (p != NONE && i - p < BCU_WINDOW && looked < depth && best < max) {
            looked++;
            if (d[p + best] == d[i + best]) {
                u32 l = 0;
                while (l < max && d[p + l] == d[i + l]) l++;
                if (l > best) {
                    const u32 off = i - p, near = off <= BCU_NEAR;
                    u32 len, top = near && l > BCU_COPY_NEAR ? BCU_COPY_NEAR : l;
                    for (len = best + 1u; len <= top; len++) {
                        u32 base, cc;
                        if (!near && len < MIN_FAR) continue;
                        base = near ? MIN_NEAR : MIN_FAR;
                        cc = cost[i + len] + (near ? 2u : 3u) + (len - base >= 15u ? 1u : 0u);
                        if (cc <= c) { c = cc; len_take = len; off_take = off; }
                    }
                    best = l;
                }
            }
            p = prev[p];
        }
        cost[i] = c; cl[i] = (u16)len_take; co[i] = (u16)off_take;
    }
    {
        u32 from = 0;
        i = 0;
        while (i < n) {
            if (!cl[i]) { i++; continue; }
            emit(from, i - from, co[i], cl[i]);
            i += cl[i]; from = i;
        }
        emit(from, n - from, 0, 0);
    }
    free(head); free(prev); free(cost); free(cl); free(co);
}

/* La prueba: lo descomprimido, parte por parte, tiene que ser la entrada. Cada parte se toma de una manera: la
 * 0 y las pares, en unidades de dos bytes; la 1, de cuatro; la última, a trozos desiguales que dejan hasta 137
 * bytes (como las casillas del almacén). */
typedef struct { u32 at, bad, calls, last_part, seed; } Check;
static u32 check_take(void *ctx, unsigned part, const u8 *data, u32 bytes, int last)
{
    Check *k = ctx;
    u32 take = bytes;
    k->calls++;
    if (!last) {
        if (part == k->last_part) { k->seed = k->seed * 1103515245u + 12345u; take = bytes - ((k->seed >> 16) % 138u < bytes ? (k->seed >> 16) % 138u : 0u); }
        else if (part == 1u) take = bytes & ~3u;
        else take = bytes & ~1u;
    }
    if (memcmp(data, d + k->at, take)) k->bad = 1;
    k->at += take;
    return take;
}
static int check(const u32 *sizes, unsigned parts, u32 skew)
{
    static u8 room[BCU_ROOM], in[2048u + 2048u];
    Bcu u;
    Check k = { 0, 0, 0, parts - 1u, 1u };
    u32 at = 0, carry = 0, total = out_n + BCU_TOKEN, first = 1;
    u8 *all = calloc(total + 4096u, 1);
    memcpy(all, out, out_n);
    bcu_begin(&u, room, sizes, parts, check_take, &k);
    while (u.left) {
        u32 now = first ? 2048u - skew : 2048u, used;
        first = 0;
        if (at >= total) { fprintf(stderr, "prueba: se acaba la entrada y faltan %u bytes\n", u.left); return 1; }
        memcpy(in + 2048u, all + at, now); at += now;      /* una tanda, con lo que sobró de la anterior delante */
        used = bcu_run(&u, in + 2048u - carry, carry + now);
        if (used == ~0u) { fprintf(stderr, "prueba: el descompresor dice %d\n", u.bad); return 1; }
        if (!u.left) break;                         /* ha salido todo: lo que sobra de la tanda es relleno */
        carry = carry + now - used;
        if (carry > 2048u) { fprintf(stderr, "prueba: sobran %u bytes de una tanda\n", carry); return 1; }
        memmove(in + 2048u - carry, in + 2048u + now - carry, carry);
    }
    free(all);
    if (k.bad || k.at != n || u.part != u.parts) { fprintf(stderr, "prueba: lo descomprimido no es la entrada (%u de %u bytes)\n", k.at, n); return 1; }
    return 0;
}
int main(int argc, char **argv)
{
    u32 sizes[BCU_PARTS], parts = 0, skew = 128, depth = 2048, sum = 0;
    FILE *f;
    long size;
    int a;
    if (argc < 3) { fprintf(stderr, "uso: bc_lzpack ENTRADA SALIDA [--parts A,B,...] [--skew N] [--depth N]\n"); return 2; }
    for (a = 3; a + 1 < argc; a += 2) {
        if (!strcmp(argv[a], "--skew")) skew = (u32)strtoul(argv[a + 1], 0, 0);
        else if (!strcmp(argv[a], "--depth")) depth = (u32)strtoul(argv[a + 1], 0, 0);
        else if (!strcmp(argv[a], "--parts")) {
            char *s = argv[a + 1];
            while (*s && parts < BCU_PARTS) { sizes[parts++] = (u32)strtoul(s, &s, 0); if (*s == ',') s++; }
            if (*s) { fprintf(stderr, "demasiadas partes\n"); return 2; }
        } else { fprintf(stderr, "no entiendo %s\n", argv[a]); return 2; }
    }
    f = fopen(argv[1], "rb");
    if (!f) { fprintf(stderr, "no se abre %s\n", argv[1]); return 2; }
    fseek(f, 0, SEEK_END); size = ftell(f); fseek(f, 0, SEEK_SET);
    d = malloc((size_t)size + 1u);
    n = (u32)fread(d, 1, (size_t)size, f);
    fclose(f);
    if (!parts) { sizes[0] = n; parts = 1; }
    for (a = 0; a < (int)parts; a++) sum += sizes[a];
    if (sum != n || skew >= 2048u) { fprintf(stderr, "las partes suman %u y la entrada mide %u\n", sum, n); return 2; }
    pack(depth);
    if (n && check(sizes, parts, skew)) return 1;
    f = fopen(argv[2], "wb");
    if (!f || fwrite(out, 1, out_n, f) != out_n) { fprintf(stderr, "no se escribe %s\n", argv[2]); return 2; }
    fclose(f);
    printf("entrada %u salida %u testigos %u\n", n, out_n, tokens);
    return 0;
}
