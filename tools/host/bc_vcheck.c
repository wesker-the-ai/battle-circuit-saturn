/* La imagen que dará Saturn, dibujada en el PC, contra la imagen de la placa (fase 4). Ver bc_vcheck.h.
 *
 * Dos comprobaciones, las dos contra el modelo de la placa (tools/host/bc_picture.c, validado contra MAME):
 *
 * A. EL REPARTO (sin --vcheck-packs). Un VDP2 y un VDP1 de juguete, con lo justo:
 *   - tres planos de casillas que solo se ponen al día en la ventana que se ve (runtime/bc_video.h, bcv_cells), como
 *     hará la consola; el del fondo 3 es de 1024 puntos de lado y da la vuelta, como el plano de VDP2;
 *   - una memoria de imagen de objetos donde cada casilla pinta encima de las anteriores (VDP1);
 *   - en cada punto gana el número de prioridad mayor (VDP2), con los números de bc_video.h.
 *   Los puntos de las casillas salen de los gráficos de la placa: lo que se comprueba es el reparto (ventanas,
 *   vueltas, prioridades, orden de los objetos, recorte a 352 columnas). La capa de los textos, en la imagen de la placa y
 *   en los planos, va recolocada como irá en Saturn (runtime/bc_fit.h, bce_screen: rehecha entera en cada imagen; la
 *   consola llega a lo mismo rehaciendo solo lo que cambia, y eso es lo que se comprueba en B), y los nombres de la pantalla
 *   de elegir también (bce_name). De paso anota qué casillas se ven en cada escena (nivel y zona) y cuántas veces: de ahí
 *   salen los paquetes de gráficos del disco (tools/gfx_packs.py).
 *
 * B. LA MEMORIA DE VÍDEO (con --vcheck-packs PACKS.BIN). Lo que hará la consola, con su misma fuente
 *   (runtime/bc_screen.h): al cambiar de escena carga su paquete en una memoria de VDP2 y de VDP1 de mentira,
 *   escribe nombres de patrón, tabla de líneas, órdenes de VDP1 y memoria de color, y aquí se dibuja como dibujan
 *   los dos chips, leyendo solo esa memoria y los registros (bcs_regs):
 *   - VDP1: recorre la tabla de órdenes desde la 0 (recorte, coordenadas locales, sprites normales de 16 colores
 *     por banco) y pinta en una memoria de imagen de 16 bits;
 *   - VDP2: NBG0 y NBG1 con caracteres de 2x2 casillas y plano de 2x2 páginas, NBG2 con casillas sueltas, nombres
 *     de dos palabras, desplazamiento por líneas en NBG0, sprites de tipo 1 con sus ocho registros de prioridad;
 *     gana el número mayor y, a igualdad, sprite, NBG0, NBG1, NBG2.
 *   La imagen se compara cuando llega la interrupción siguiente, con la paleta de entonces: es la que habrá en la
 *   memoria de color cuando la consola enseñe esa imagen (y la que usa la placa: tools/host/bc_host.c).
 *   Una imagen distinta en la que no falta ninguna casilla es un fallo. Las que tienen casillas que el paquete no
 *   lleva se cuentan aparte, y también la primera tras cargar un paquete (sale sin objetos). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "bc_picture.h"
typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
static void missed(unsigned kind, u32 key);
#define BCS_MISSED(code) missed(0, code)
#define BCS_MISSED_BG(layer, code) missed(layer, code)
#include "bc_screen.h"
#include "bc_scene.h"
#include "bc_vcheck.h"

#define SCENES 256u
#define KINDS 4u                                   /* 0 objetos, 1 a 3 los fondos */
#define NONE 0xffffu
static const u32 kind_keys[KINDS] = {0x20000u, 0x20000u, 0x10000u, 0x4000u};
static u8 *gfx;
static BcVideo ref;
static u16 ref_idx[BC_PIC_W * BC_PIC_H];
static u16 out_sat[BCV_W * BCV_H], out_ref[BCV_W * BCV_H];
static unsigned every = 1, frames, compared, different, shown_ppm;
static unsigned long long different_pixels, lit_pixels;
static unsigned first_different = ~0u;
static unsigned show_at[4096], shows, parts_on, skip_every;
static const char *ppm_dir;

/* ---- los textos recolocados ---- */
static u8 text_ram[BCG_BANK_COUNT * BCG_BANK];     /* la memoria de vídeo de la placa, con ellos en su sitio de Saturn */
static u32 text_map[64 * 64];
static unsigned text_frames, text_plain;           /* imágenes con la capa, y las que la llevan movida de lado: van tal cual */
static void text_put(void *ctx, u32 row, const u32 *cells)
{
    u8 *map = ctx;
    u32 c;
    for (c = 0; c < BCE_SEEN; c++) {
        u8 *p = map + (bce_at(row, c + BCE_FIRST) << 2);
        p[0] = (u8)(cells[c] >> 24); p[1] = (u8)(cells[c] >> 16); p[2] = (u8)(cells[c] >> 8); p[3] = (u8)cells[c];
    }
}
/* La lista de objetos con los nombres de la pantalla de elegir y los textos en el sitio que tendrán en Saturn. */
static const u8 *named(const u8 *list, const u8 *objout)
{
    static u8 moved[0x2000];
    static u32 entry[0x400][2];
    const u32 xo = (u32)objout[8] << 8 | objout[9], yo = (u32)objout[10] << 8 | objout[11];
    u32 n, i, select = 0;
    for (n = 0; n < 0x400u; n++) {
        const u8 *p = list + 8 * n;
        if (p[2] >= 0x80 || p[6] == 0xff) break;
        entry[n][0] = (u32)p[0] << 24 | (u32)p[1] << 16 | (u32)p[2] << 8 | p[3];
        entry[n][1] = (u32)p[4] << 24 | (u32)p[5] << 16 | (u32)p[6] << 8 | p[7];
        select |= entry[n][1] == BCE_SELECT;
    }
    if (select)
        for (i = 0; i < n; i++) entry[i][0] += (u32)bce_name(((entry[i][0] >> 16) + 64u - xo) & 0x3ffu, entry[i][1]) << 16;
    bce_texts(entry, n, xo, yo);
    memcpy(moved, list, sizeof moved);
    for (i = 0; i < n; i++) {
        u8 *p = moved + 8 * i;
        p[0] = (u8)(entry[i][0] >> 24); p[1] = (u8)(entry[i][0] >> 16); p[2] = (u8)(entry[i][0] >> 8); p[3] = (u8)entry[i][0];
    }
    return moved;
}
static const u8 *fitted(const u8 *gfxram, const BcvFrame *f)
{
    BcvWindow w;
    const u8 *from;
    unsigned i;
    if (!f->on[0] && !f->on[1] && !f->on[2]) return gfxram;
    for (i = 0; i < 3 && !(f->on[i] && f->order[i] == 1); i++) ;
    if (i == 3) return gfxram;
    bcv_window(f, 1u, 0, 0, &w);
    text_frames++;
    if (w.col != BCE_FIRST || w.cols != BCE_SEEN) { text_plain++; return gfxram; }
    for (i = 0; i < BCG_BANK_COUNT; i++) if (BCG_USED(i)) memcpy(text_ram + i * BCG_BANK, gfxram + i * BCG_BANK, BCG_BANK);
    from = gfxram + f->base[1];
    for (i = 0; i < 64 * 64; i++, from += 4) text_map[i] = (u32)from[0] << 24 | (u32)from[1] << 16 | (u32)from[2] << 8 | from[3];
    bce_screen(text_map, w.row, text_put, text_ram + f->base[1]);
    return text_ram;
}
/* Las casillas del rótulo de la tienda que no están en los gráficos del juego: las dos palabras del medio, corridas 5 y 3 puntos.
 * Aquí se hacen punto a punto en la copia de los gráficos, aparte de como las hace tools/gfx_packs.py, que es lo que se
 * comprueba. 0 si el hueco donde van está libre. */
static int title_tiles(void)
{
    static const char *const word[2] = {"YOUR", "UPGRADE"};
    unsigned n, x, y, k, i;
    u8 *to = gfx + 0x800000u + BCE_DRAWN * 64u;
    for (i = 0; i < 2 * BCE_DRAWN_ROW * 64; i++) if (to[i] != 0xff) return -1;
    for (n = 0; n < 2 * BCE_DRAWN_ROW; n++) {
        const unsigned col = BCE_WORD2 + n % BCE_DRAWN_ROW, half = n / BCE_DRAWN_ROW, w = col > BCE_WORD2_END;
        for (y = 0; y < 8; y++) for (x = 0; x < 8; x++) {
            const int at = (int)(8 * (col - (w ? BCE_WORD3 : BCE_WORD2)) + x) - (w ? 3 : 5);
            unsigned pen = 15;
            if (at >= 0 && at < 16 * (int)strlen(word[w])) {
                const unsigned letter = (unsigned)(word[w][at >> 4] - 'A') + 10u;
                const unsigned code = 0x300u + (letter & 7) * 2 + (letter >> 3) * 0x20 + ((at >> 3) & 1) + half * 0x10;
                const u8 *d = gfx + 0x800000u + code * 64u + y * 8u;
                for (pen = 0, k = 0; k < 4; k++) if (d[k] & (0x80u >> (at & 7))) pen |= 1u << k;
            }
            for (k = 0; k < 4; k++) if (!(pen >> k & 1)) {
                to[n * 64 + y * 8 + k] &= (u8)~(0x80u >> x);
                to[n * 64 + y * 8 + 4 + k] &= (u8)~(0x80u >> x);
            }
        }
    }
    return 0;
}

/* ---- A: el reparto ---- */
static u32 plane[4][64 * 64];                      /* lo escrito en cada casilla del plano: código << 16 | atributos */
static BcvTile tiles[1024];                        /* los objetos copiados en el borrado anterior */
static unsigned tile_count, tile_cut;
static u16 fb[BCV_W * BCV_H];
static u32 *seen[SCENES][KINDS];                   /* imágenes en las que se ha visto cada casilla en cada escena */
static u32 scene_frames[SCENES], scene_key[SCENES], scene_first[SCENES];
static unsigned scene_count;
static u32 *stamp[KINDS], stamp_now;               /* para contar casillas distintas por imagen */
static unsigned inexact, odd, cut_frames, most_tiles, different_exact, different_inexact;
static unsigned first_exact = ~0u;                 /* la primera distinta con prioridades que VDP2 sí da: un fallo */
static FILE *frame_log;                            /* vcheck_log: un apunte por imagen */
static unsigned most_distinct[KINDS];
static unsigned scene_now, distinct_now[KINDS];

/* ---- B: la memoria de vídeo ---- */
static u8 *packs, *packs_file[2];                  /* el archivo de paquetes abierto; los dos */
static unsigned packs_set, packs_want;
static BcScreen scr;
static BcScreenHot hot;
static u32 b_shadow[2][BCS_SHADOW / 4u];           /* lo escrito en los planos de los fondos 1 y 2 */
static u32 b_window[(BCU_ROOM + 3u) / 4u];         /* la ventana del descompresor */
static BcsObjects b_objects;
static BcsSprites sprites;
static BcsStore b_store;                           /* el almacén: los tramos de la consola, seguidos en un solo bloque */
static BcsHeld b_held;                             /* los paquetes que esperan al final de esos tramos */
static unsigned b_held_loads;                      /* cargas desde ahí, sin leer del disco */
static unsigned b_store_kept_max, b_store_bytes_max;   /* las casillas que más ha habido en un paquete, y lo que más han ocupado */
static unsigned b_unsent, b_skipped;               /* la última lista de objetos no se ha mandado (vcheck_skip); cuántas */
static unsigned b_listed_max, b_cut_lists, b_uploads_max, b_uploads_over32, b_cache_busy_max, b_upload_frames;
static u16 vram2[0x40000], vram1[0x40000];
static void objects_out(void)                      /* lo que deja apuntado bcs_objects_put, a la memoria de VDP1 */
{
    bcs_objects_run(vram1, b_store.origin, b_store.where, &sprites, sprites.room);
    static unsigned cut;
    if (sprites.count > b_listed_max) b_listed_max = sprites.count;
    if (sprites.cut_tiles != cut) { cut = sprites.cut_tiles; b_cut_lists++; }       /* no han cabido todas: BCS_LIST_TILES */
    if (sprites.uploads > b_uploads_max) b_uploads_max = sprites.uploads;
    if (sprites.uploads > 32) b_uploads_over32++;
    if (sprites.uploads) b_upload_frames++;
    {   /* sitios de caché que no se pueden tocar: los que usan esta lista o la anterior */
        unsigned i, busy = 0;
        for (i = 0; i < BCS_CACHE; i++) if (sprites.owner[i] != 0xffffu && (u16)(sprites.now - sprites.stamp[i]) < 2u) busy++;
        if (busy > b_cache_busy_max) b_cache_busy_max = busy;
    }
}
static BcsRegs b_regs;
static BcScene b_rule;
static BcHave b_have;                              /* lo que hay cargado, y las cargas de cada clase: enteras, de escena y de personaje */
static unsigned b_split, b_whole_loads, b_part_loads, b_fighter_loads, b_mid_loads;     /* b_mid_loads: de personaje, a mitad de una escena */
/* Los rótulos de las cargas, como en la consola (saturn/bc_main.c, video_sign): cuántas veces sale cada uno. b_ram: la RAM
 * del juego, que hace falta para saber cuál toca (vcheck_ram); sin ella no se cuentan. */
static const u8 *b_ram;
static unsigned b_signs[2], b_loaded, b_load_irq, b_squash[3];
static FILE *b_load_log;
typedef char same_keys[BC_PART == BCS_KEY_PART && BC_FIGHTER == BCS_KEY_FIGHTER && BC_TRIMMED == BCS_KEY_SHORT && BC_PEOPLE == BCS_PEOPLE &&
                       BC_SLOTS < BCS_FIGHTERS ? 1 : -1];
static unsigned b_dim, b_menu;                     /* de la imagen pendiente: lo que se le resta al color; no se compara */
static unsigned b_menu_frames, b_menu_missing;     /* imágenes con la rejilla del menú, y casillas suyas que no estaban en el paquete */
static u16 b_idx[BCV_W * BCV_H], b_fb[BCV_W * BCV_H];
static unsigned b_pending, b_irq, b_show, b_missing, b_fresh, b_list_missing, b_scene = ~0u, b_just_loaded;
static unsigned b_loads, b_no_pack, b_different_missing, b_different_fresh, b_different_clean, b_frames_missing, v1_odd;
static unsigned b_first_clean = ~0u;
/* Casillas del fondo 3 que se ven con algún carácter que no es el suyo, sino el más parecido (BCS_QUAD_NEAR): en la imagen de ahora;
 * imágenes comparadas en las que las hay y no falta nada; las que salen distintas de ellas, con cuántos puntos, y la peor. */
static unsigned b_near, b_frames_near, b_different_near, b_near_points_max;
static unsigned long long b_near_points;
static unsigned b_exact = 1, b_different_inexact;  /* distintas sin faltar nada, con prioridades que VDP2 no da igual */
static unsigned base_lo[5] = {~0u, ~0u, ~0u, ~0u, ~0u}, base_hi[5];   /* mapas de los fondos 1 a 3, líneas y paleta */
static void base_note(unsigned which, unsigned at)
{
    if (at < base_lo[which]) base_lo[which] = at;
    if (at > base_hi[which]) base_hi[which] = at;
}

static u8 *packs_read(const char *path)
{
    FILE *f = fopen(path, "rb");
    u8 *p;
    long size;
    if (!f) return 0;
    fseek(f, 0, SEEK_END); size = ftell(f); fseek(f, 0, SEEK_SET);
    p = malloc((size_t)size + 1u);
    if (p && fread(p, 1, (size_t)size, f) != (size_t)size) { free(p); p = 0; }
    fclose(f);
    return p;
}
int vcheck_open(const char *gfx_path, unsigned check_every, const char *ppm, const char *show, const char *packs_path,
                const char *packs_japan, unsigned store0, unsigned store1)
{
    FILE *f = fopen(gfx_path, "rb");
    unsigned k;
    while (show && *show && shows < sizeof show_at / sizeof *show_at) {
        show_at[shows++] = (unsigned)strtoul(show, 0, 10);
        show = strchr(show, ',');
        if (show) show++;
    }
    if (!f) return -1;
    gfx = malloc(0x1000000);
    if (!gfx || fread(gfx, 1, 0x1000000, f) != 0x1000000) { fclose(f); return -1; }
    fclose(f);
    if (title_tiles()) return -4;
    memset(&ref, 0, sizeof ref);
    ref.gfx = gfx; ref.gfx_bytes = 0x1000000;
    memset(plane, 0xff, sizeof plane);
    for (k = 0; k < KINDS; k++) stamp[k] = calloc(kind_keys[k], 4);
    every = check_every ? check_every : 1;
    ppm_dir = ppm;
    if (packs_path) {
        packs = packs_file[0] = packs_read(packs_path);
        if (!packs || (packs_japan && !(packs_file[1] = packs_read(packs_japan)))) return -2;
        bcs_init(&scr, &hot, b_shadow[0], b_shadow[1], (u8 *)b_window, &sprites, vram2, vram1);
        /* Los tramos del almacén, del tamaño de los de la consola: lo que cabe es lo mismo aquí y allí. */
        if (store0 & 3u) return -3;
        b_store.origin = malloc((size_t)store0 + store1 + 16u);
        if (!b_store.origin) return -3;
        b_store.at[0] = 0; b_store.room[0] = store0;
        b_store.at[1] = store0; b_store.room[1] = store1;
        b_held.full[0] = store0; b_held.full[1] = store1;
        bc_have_none(&b_have);
        b_split = bcs_dir_find(packs, BC_FIGHTER) != 0;
    }
    return 0;
}

void vcheck_palette(const u8 *gfxram, const u8 *io)
{
    unsigned base = (unsigned)io[0x10a] << 8 | io[0x10b], control = (unsigned)io[0x170] << 8 | io[0x171];
    if (!gfx) return;
    bc_palette_copy(&ref, gfxram, base, control);
    if (packs) bcs_palette(&scr, gfxram, io);
}

static void ppm(const char *name, unsigned irq, const u16 *p)
{
    char path[600];
    FILE *f;
    unsigned i;
    if (irq == ~0u) snprintf(path, sizeof path, "%s/%s.ppm", ppm_dir, name);
    else snprintf(path, sizeof path, "%s/%06u-%s.ppm", ppm_dir, irq, name);
    f = fopen(path, "wb");
    if (!f) return;
    fprintf(f, "P6\n%u %u\n255\n", BCV_W, BCV_H);
    for (i = 0; i < BCV_W * BCV_H; i++) {
        u8 rgb[3] = {(u8)((p[i] & 31) << 3), (u8)(((p[i] >> 5) & 31) << 3), (u8)(((p[i] >> 10) & 31) << 3)};
        fwrite(rgb, 1, 3, f);
    }
    fclose(f);
}
/* out_sat y out_ref ya en color: cuenta y, si toca, guarda. Devuelve los puntos distintos. */
static unsigned settle(unsigned irq, int show)
{
    unsigned i, bad = 0;
    for (i = 0; i < BCV_W * BCV_H; i++) { bad += out_sat[i] != out_ref[i]; lit_pixels += out_sat[i] != 0; }
    compared++;
    if (show && ppm_dir) ppm("saturn", irq, out_sat);
    if (bad) {
        different++; different_pixels += bad;
        if (first_different == ~0u) first_different = irq;
    }
    return bad;
}
static void save_different(unsigned irq)
{
    if (ppm_dir && shown_ppm < 12) { ppm("distinta-saturn", irq, out_sat); ppm("distinta-placa", irq, out_ref); shown_ppm++; }
}

static unsigned pen_at(const u8 *four, unsigned x)
{
    unsigned m = 0x80u >> x;
    return (four[3] & m ? 8u : 0) | (four[2] & m ? 4u : 0) | (four[1] & m ? 2u : 0) | (four[0] & m ? 1u : 0);
}

/* ================= A ================= */
static void note(unsigned kind, unsigned key)
{
    if (key >= kind_keys[kind]) return;
    if (!seen[scene_now][kind]) seen[scene_now][kind] = calloc(kind_keys[kind], 4);
    if (stamp[kind][key] != stamp_now) { stamp[kind][key] = stamp_now; distinct_now[kind]++; seen[scene_now][kind][key]++; }
}
/* Una casilla de un fondo que toca la ventana: se apunta en el plano, como hará la consola, y en el censo. */
typedef struct { unsigned which; } CellCtx;
static void cell(void *ctx, u32 col, u32 row, u32 code, u32 attr)
{
    unsigned which = ((CellCtx *)ctx)->which;
    if (which == 3) plane[3][(row & 31) * 32 + (col & 31)] = code << 16 | attr;
    else plane[which][row * 64 + col] = code << 16 | attr;
    note(which, which == 1 ? code * 2 + (col & 1) : code);
}
/* El punto (x, y) de la pantalla de Saturn en el plano del fondo which: índice de la paleta de la placa, o NONE. */
static unsigned layer_pixel(const BcvFrame *f, const u8 *gfxram, unsigned which, unsigned x, unsigned y)
{
    unsigned sx = f->sx[which], px, py, col, row, entry, code, attr, ix, iy, pen;
    const u8 *data;
    if (which == 2 && f->lines) sx += bcv_line(f, gfxram, y);
    if (which == 1) {
        px = (x + BCV_X0 + sx) & 0x1ff; py = (y + BCV_Y0 + f->sy[1]) & 0x1ff; col = px >> 3; row = py >> 3;
        entry = plane[1][row * 64 + col]; code = entry >> 16; attr = entry & 0xffff;
        ix = px & 7; iy = py & 7;
        if (attr & 0x20) ix = 7 - ix;
        if (attr & 0x40) iy = 7 - iy;
        data = gfx + 0x800000u + code * 64u + iy * 8u + (col & 1 ? 4u : 0u);
        pen = pen_at(data, ix);
    } else if (which == 2) {
        px = (x + BCV_X0 + sx) & 0x3ff; py = (y + BCV_Y0 + f->sy[2]) & 0x3ff; col = px >> 4; row = py >> 4;
        entry = plane[2][row * 64 + col]; code = entry >> 16; attr = entry & 0xffff;
        ix = px & 15; iy = py & 15;
        if (attr & 0x20) ix = 15 - ix;
        if (attr & 0x40) iy = 15 - iy;
        data = gfx + (0x10000u + code) * 128u + iy * 8u + (ix >> 3) * 4u;
        pen = pen_at(data, ix & 7);
    } else {
        px = (x + BCV_X0 + sx) & 0x3ff; py = (y + BCV_Y0 + f->sy[3]) & 0x3ff; col = px >> 5; row = py >> 5;
        entry = plane[3][row * 32 + col]; code = entry >> 16; attr = entry & 0xffff;
        ix = px & 31; iy = py & 31;
        if (attr & 0x20) ix = 31 - ix;
        if (attr & 0x40) iy = 31 - iy;
        data = gfx + (0x4000u + (code & 0x3fff)) * 512u + iy * 16u + (ix >> 3) * 4u;
        pen = pen_at(data, ix & 7);
    }
    if (entry == ~0u || pen == 15) return NONE;
    return 0x200u * which + (attr & 0x1f) * 16 + pen;
}
static void frame_a(unsigned irq, const u8 *gfxram, const u8 *io, const u8 *shown, const u8 *objout, unsigned scene, int check, int show)
{
    BcvFrame f;
    CellCtx ctx;
    unsigned k, i, x, y;
    int lo, hi;
    for (scene_now = 0; scene_now < scene_count && scene_key[scene_now] != scene; scene_now++) ;
    if (scene_now == scene_count) {
        if (scene_count < SCENES) { scene_key[scene_count] = scene; scene_first[scene_count] = irq; scene_count++; }
        else scene_now = SCENES - 1;
    }
    scene_frames[scene_now]++;
    stamp_now++;
    memset(distinct_now, 0, sizeof distinct_now);
    bcv_frame(io, ref.pri_ctrl, &f);
    if (!f.exact) inexact++;
    if (f.odd) odd++;
    gfxram = fitted(gfxram, &f);
    /* Los planos, en la ventana que se ve. */
    for (k = 0; k < 3; k++) {
        if (!f.on[k]) continue;
        ctx.which = f.order[k];
        lo = hi = 0;
        if (ctx.which == 2) bcv_line_range(&f, gfxram, &lo, &hi);
        bcv_cells(&f, gfxram, ctx.which, lo, hi, cell, &ctx);
    }
    /* Los objetos: los copiados en el borrado anterior, como en la placa. */
    if (tile_cut) cut_frames++;
    if (tile_count > most_tiles) most_tiles = tile_count;
    for (i = 0; i < tile_count; i++) note(0, tiles[i].code);
    for (k = 0; k < KINDS; k++) if (distinct_now[k] > most_distinct[k]) most_distinct[k] = distinct_now[k];
    if (frame_log) {
        u16 rec[4] = {(u16)scene, (u16)tile_count, (u16)distinct_now[0], (u16)distinct_now[1]};
        u32 at = irq;
        fwrite(&at, 4, 1, frame_log); fwrite(rec, 2, 4, frame_log);
    }
    if (check) {
        u16 a[0x20], b[0x20];
        for (i = 0; i < 0x20; i++) {
            a[i] = (u16)(io[0x100 + 2 * i] << 8 | io[0x101 + 2 * i]);
            b[i] = (u16)(io[0x140 + 2 * i] << 8 | io[0x141 + 2 * i]);
        }
        bc_picture_indices(&ref, gfxram, a, b, objout, ref_idx);
        memset(fb, 0, sizeof fb);
        for (i = 0; i < tile_count; i++) {
            const BcvTile *t = &tiles[i];
            const u8 *data = gfx + (size_t)t->code * 128u;
            unsigned px, py;
            for (py = 0; py < 16; py++) {
                int Y = t->y + (int)py;
                unsigned fy = t->flip & 2 ? 15 - py : py;
                if (Y < 0 || Y >= (int)BCV_H) continue;
                for (px = 0; px < 16; px++) {
                    int X = t->x + (int)px;
                    unsigned fx = t->flip & 1 ? 15 - px : px, pen;
                    if (X < 0 || X >= (int)BCV_W) continue;
                    pen = pen_at(data + fy * 8 + (fx >> 3) * 4, fx & 7);
                    if (pen == 15) continue;
                    fb[Y * BCV_W + X] = (u16)(0x8000u | t->priority << 12 | t->palette << 4 | pen);
                }
            }
        }
        for (y = 0; y < BCV_H; y++) {
            for (x = 0; x < BCV_W; x++) {
                unsigned best = 0, index = NONE, at = y * BCV_W + x, r = ref_idx[y * BC_PIC_W + x + 16];
                for (k = 0; k < 3; k++) {
                    unsigned c;
                    if (!f.on[k]) continue;
                    c = layer_pixel(&f, gfxram, f.order[k], x, y);
                    if (c != NONE && BCV_LAYER_PRIORITY(k) > best) { best = BCV_LAYER_PRIORITY(k); index = c; }
                }
                if (fb[at]) {
                    unsigned p = BCV_CLASS_PRIORITY(f.cls[(fb[at] >> 12) & 7u]);
                    if (p > best) { best = p; index = fb[at] & 0x1ff; }
                }
                out_sat[at] = (u16)(index == NONE ? 0 : bcv_colour(ref.palette[index]));
                out_ref[at] = (u16)(r == BC_PIC_BLACK ? 0 : bcv_colour(ref.palette[r]));
            }
        }
        if (settle(irq, show)) {
            /* Con prioridades que VDP2 no puede dar igual es un límite conocido; con las otras, un fallo. */
            if (f.exact) { different_exact++; if (first_exact == ~0u) first_exact = irq; save_different(irq); }
            else { different_inexact++; if (different_inexact <= 4) save_different(irq); }
        }
    }
    /* El borrado vertical: la placa copia la lista de objetos del banco que se ve. */
    tile_count = bcv_objects(shown, objout, tiles, 1024, &tile_cut);
    bc_objects_latch(&ref, shown, objout);
}

/* ================= B ================= */
/* VDP1: la tabla de órdenes desde la 0, sobre una memoria de imagen a cero. */
static void v1_draw(u16 *image)
{
    unsigned at = 0, guard = 0;
    int ox = 0, oy = 0;
    memset(image, 0, sizeof(u16) * BCV_W * BCV_H);
    while (guard++ < 4096 && at + 32 <= 0x80000) {
        const u16 *c = vram1 + (at >> 1);
        unsigned ctrl = c[0];
        if (ctrl & 0x8000) break;
        switch (ctrl & 0xf) {
        case 0x9: if (c[10] != BCV_W - 1 || c[11] != BCV_H - 1) v1_odd++; break;
        case 0xa: ox = (short)c[6]; oy = (short)c[7]; break;
        case 0x0: {
            unsigned w = ((c[5] >> 8) & 0x3f) * 8, h = c[5] & 0xff, src = c[4] * 8u, tx, ty;
            int x0 = ox + (short)c[6], y0 = oy + (short)c[7];
            if ((c[2] & 0x38) || !(c[2] & 0x80) || (c[2] & 0x40) || src + w * h / 2 > 0x80000) { v1_odd++; break; }
            for (ty = 0; ty < h; ty++) {
                int Y = y0 + (int)ty;
                unsigned sy = ctrl & 0x20 ? h - 1 - ty : ty;
                if (Y < 0 || Y >= (int)BCV_H) continue;
                for (tx = 0; tx < w; tx++) {
                    int X = x0 + (int)tx;
                    unsigned sx = ctrl & 0x10 ? w - 1 - tx : tx, texel;
                    if (X < 0 || X >= (int)BCV_W) continue;
                    texel = (vram1[(src >> 1) + sy * (w >> 2) + (sx >> 2)] >> (12 - 4 * (sx & 3))) & 15;
                    if (texel) image[Y * BCV_W + X] = (u16)((c[3] & 0xfff0) | texel);
                }
            }
            break; }
        default: v1_odd++;
        }
        switch ((ctrl >> 12) & 7) {
        case 0: at += 32; break;
        case 1: at = c[1] * 8u; break;
        default: v1_odd++; at += 32;
        }
    }
}
/* VDP2: el punto (x, y) de NBG n: posición en la memoria de color, o 0 si es transparente. */
static unsigned v2_pixel(const BcsRegs *r, unsigned n, unsigned x, unsigned y)
{
    unsigned X, Y, cx, cy, at, hi, lo, ix, iy, addr, texel;
    if (n == 2) {
        X = (x + r->scx[2]) & 511; Y = (y + r->scy[2]) & 511; cx = X >> 3; cy = Y >> 3;
        at = (BCS_NAMES1 >> 1) + 2 * (cy * 64 + cx);
        hi = vram2[at]; lo = vram2[at + 1];
        ix = X & 7; iy = Y & 7;
        if (hi & 0x4000) ix ^= 7;
        if (hi & 0x8000) iy ^= 7;
        addr = (lo & 0x7fff) * 32 + iy * 4;
    } else {
        unsigned sx = r->scx[n];
        if (!n && r->lines) sx += vram2[(BCS_LINES >> 1) + 2 * y] & 0x7ff;
        X = (x + sx) & 1023; Y = (y + r->scy[n]) & 1023; cx = X >> 4; cy = Y >> 4;
        at = ((n ? BCS_NAMES3 : BCS_NAMES2) >> 1) + ((((cy >> 5) << 1) | (cx >> 5)) << 11) + 2 * ((cy & 31) * 32 + (cx & 31));
        hi = vram2[at]; lo = vram2[at + 1];
        ix = X & 15; iy = Y & 15;
        if (hi & 0x4000) ix ^= 15;
        if (hi & 0x8000) iy ^= 15;
        addr = (lo & 0x7fff) * 32 + ((iy >> 3) * 2 + (ix >> 3)) * 32 + (iy & 7) * 4;
        ix &= 7;
    }
    if (addr + 4 > 0x80000) return 0;
    texel = (vram2[(addr >> 1) + (ix >> 2)] >> (12 - 4 * (ix & 3))) & 15;
    return texel ? (hi & 0x7f) << 4 | texel : 0;
}
/* Lo mismo que compose, pero de los fondos solos: el que se ve en cada punto y su prioridad (0: ninguno). */
static void grounds(const BcsRegs *r, u8 *priority, u16 *out)
{
    unsigned x, y, n;
    for (y = 0; y < BCV_H; y++)
        for (x = 0; x < BCV_W; x++) {
            unsigned best = 0, index = NONE, at = y * BCV_W + x;
            for (n = 0; n < 3; n++) {
                unsigned c;
                if (!r->on[n] || r->priority[n] <= best) continue;
                c = v2_pixel(r, n, x, y);
                if (c) { best = r->priority[n]; index = c; }
            }
            priority[at] = (u8)best; out[at] = (u16)index;
        }
}
static void compose(const BcsRegs *r, const u16 *image, u16 *out)
{
    unsigned x, y, n;
    for (y = 0; y < BCV_H; y++)
        for (x = 0; x < BCV_W; x++) {
            unsigned best = 0, index = NONE, at = y * BCV_W + x;
            for (n = 0; n < 3; n++) {
                unsigned c;
                if (!r->on[n] || r->priority[n] <= best) continue;
                c = v2_pixel(r, n, x, y);
                if (c) { best = r->priority[n]; index = c; }
            }
            if (image[at]) {
                unsigned p = r->sprite[image[at] >> 13];
                if (p && p >= best) { best = p; index = image[at] & 0x7ff; }
            }
            out[at] = (u16)index;
        }
}
/* Palabras de la memoria de vídeo a un archivo, como están en la consola (big-endian). */
static void final_memory(const char *name, const u16 *words, unsigned count)
{
    char path[600];
    FILE *f;
    unsigned i;
    snprintf(path, sizeof path, "%s/%s", ppm_dir, name);
    f = fopen(path, "wb");
    if (!f) return;
    for (i = 0; i < count; i++) { fputc(words[i] >> 8, f); fputc(words[i] & 255, f); }
    fclose(f);
}
static void final_regs(void)
{
    char path[600];
    FILE *f;
    snprintf(path, sizeof path, "%s/final-regs.json", ppm_dir);
    f = fopen(path, "w");
    if (!f) return;
    fprintf(f, "{\"se_ve\":[%u,%u,%u],\"prioridad\":[%u,%u,%u],\"x\":[%u,%u,%u],\"y\":[%u,%u,%u],\"lineas\":%u,"
        "\"prioridad_de_sprites\":[%u,%u,%u,%u,%u,%u,%u,%u],\"escena\":%u}\n",
        b_regs.on[0], b_regs.on[1], b_regs.on[2], b_regs.priority[0], b_regs.priority[1], b_regs.priority[2],
        b_regs.scx[0], b_regs.scx[1], b_regs.scx[2], b_regs.scy[0], b_regs.scy[1], b_regs.scy[2], b_regs.lines,
        b_regs.sprite[0], b_regs.sprite[1], b_regs.sprite[2], b_regs.sprite[3], b_regs.sprite[4], b_regs.sprite[5],
        b_regs.sprite[6], b_regs.sprite[7], b_scene);
    fclose(f);
}
/* La imagen pendiente, con la paleta de ahora. */
static void colours_b(void)
{
    unsigned i, k;
    for (i = 0; i < BCV_W * BCV_H; i++) {
        unsigned c = b_idx[i] == NONE ? 0 : hot.cram[b_idx[i]];
        if (b_dim && (b_idx[i] >> 9) != 1u) {       /* todo menos el fondo 1, que es el del menú: con el color restado */
            unsigned out = 0;
            for (k = 0; k < 15; k += 5) {
                int v = (int)(((c >> k) & 31u) << 3) - (int)b_dim;
                if (v > 0) out |= (unsigned)(v >> 3) << k;
            }
            c = out;
        }
        out_sat[i] = (u16)c;
    }
}
/* La imagen por partes (vcheck_parts), en ppm_dir/NNNNNN-partes.bin, del PC: 16 bytes con la prioridad de los ocho
 * registros de los objetos y lo que se le resta al color; por punto, la prioridad del fondo que se ve (u8), los índices de
 * color de los fondos (u16) y lo que ha pintado VDP1 (u16); y los 2.048 colores (u16), que son los de la imagen. */
static u8 p_head[16], p_priority[BCV_W * BCV_H];
static u16 p_grounds[BCV_W * BCV_H], p_objects[BCV_W * BCV_H];
static void parts_out(void)
{
    char path[600];
    FILE *f;
    snprintf(path, sizeof path, "%s/%06u-partes.bin", ppm_dir, b_irq);
    f = fopen(path, "wb");
    if (!f) return;
    fwrite(p_head, 1, sizeof p_head, f); fwrite(p_priority, 1, sizeof p_priority, f); fwrite(p_grounds, 1, sizeof p_grounds, f);
    fwrite(p_objects, 1, sizeof p_objects, f); fwrite(hot.cram, 2, 0x800, f);
    fclose(f);
}
static void finish_b(void)
{
    unsigned x, y, bad;
    colours_b();
    if (b_show && ppm_dir && parts_on) parts_out();
    if (b_menu) {                                   /* con el menú no hay imagen de la placa con la que comparar */
        if (b_show && ppm_dir) ppm("saturn", b_irq, out_sat);
        b_pending = 0;
        return;
    }
    for (y = 0; y < BCV_H; y++)
        for (x = 0; x < BCV_W; x++) {
            unsigned r = ref_idx[y * BC_PIC_W + x + 16];
            out_ref[y * BCV_W + x] = (u16)(r == BC_PIC_BLACK ? 0 : bcv_colour(ref.palette[r]));
        }
    bad = settle(b_irq, (int)b_show);
    if (b_missing) b_frames_missing++; else if (b_near) b_frames_near++;
    if (bad) {
        if (b_missing) b_different_missing++;      /* falta alguna casilla en el paquete: el límite de memoria */
        else if (b_near) { b_different_near++; b_near_points += bad; if (bad > b_near_points_max) b_near_points_max = bad; }
        else if (b_fresh) { b_different_fresh++; if (b_different_fresh <= 4) save_different(b_irq); }
        else if (!b_exact) { b_different_inexact++; if (b_different_inexact <= 4) save_different(b_irq); }
        else {
            b_different_clean++;
            if (b_first_clean == ~0u) b_first_clean = b_irq;
            save_different(b_irq);
        }
    }
    b_pending = 0;
}
/* Como en la consola (saturn/bc_main.c, pack_load): el paquete llega por tandas de sectores enteros, por orden, a
 * la misma función de carga (runtime/bc_screen.h), que lo descomprime y pone cada cosa en su sitio; cuando el
 * almacén ya no quiere más se deja de leer. En la consola cada tanda trae los sectores que el lector tiene listos,
 * de 1 a 5; aquí, de 1 a 5 por turno. Los paquetes que se leen con él (runtime/bc_screen.h, bcs_held) se copian al
 * final de los tramos del almacén, y cuando toca su escena se cargan de esa copia, de una vez: si algo la hubiera
 * pisado, la suma no saldría. */
static void pack_install(unsigned scene, unsigned slot)
{
    static u8 work[BCS_PACK_ROOM + 5u * 2048u];
    static const u8 turns[5] = { 1, 5, 2, 4, 3 };
    u32 sectors, at, from, sum = 0, turn = 0;
    BcsPackLoad l;
    const u8 *p, *e = bcs_dir_find(packs, scene);
    int state = 0;
    if (!e) { b_no_pack++; return; }
    sectors = BCS_DIR_BYTES(e) >> 11;
    from = bcs_held(&b_held, &b_store, e);
    if (from) { p = b_store.origin + from; b_held_loads++; }
    else {
        p = packs + (size_t)BCS_DIR_FIRST(e) * 2048u;
        for (at = 0; at < BCS_RUNS; at++)
            if (b_held.first[at])
                memcpy(b_store.origin + b_store.at[at] + b_store.room[at], packs + (size_t)b_held.first[at] * 2048u,
                       b_held.full[at] - b_store.room[at]);
    }
    bcs_pack_open(&l, &scr, &b_store, scene, slot, 0);
    if (from) { state = bcs_pack_feed(&l, b_store.origin + from, sectors * 2048u); at = sectors; }
    else for (at = 0; at < sectors && !state; turn++) {
        u32 now = turns[turn % 5u];
        if (now > sectors - at) now = sectors - at;
        memcpy(work + BCS_PACK_ROOM, p + (size_t)at * 2048u, (size_t)now * 2048u);
        state = bcs_pack_feed(&l, work + BCS_PACK_ROOM, now * 2048u);
        at += now;
    }
    if (state != 1) { fprintf(stderr, "paquete de la escena %04x mal formado (%d, sector %u de %u)\n", scene, l.bad, at, sectors); exit(2); }
    for (at = BCS_PACK_HEAD; at < sectors * 2048u; at += 4u) sum = ((sum << 1) | (sum >> 31)) + bcs_be32(p + at);
    if (sum != l.h.sum) { fprintf(stderr, "paquete de la escena %04x: la suma no es la de su cabecera\n", scene); exit(2); }
    if (b_store.kept > b_store_kept_max) b_store_kept_max = b_store.kept;
    if (b_store.bytes + 4u * b_store.numbers > b_store_bytes_max) b_store_bytes_max = b_store.bytes + 4u * b_store.numbers;
    b_loads++; b_just_loaded = 1;
    if (scene >= BC_FIGHTER) b_fighter_loads++; else if (scene >= BC_PART) b_part_loads++; else b_whole_loads++;
}
/* Los paquetes que falten para esa escena con esos personajes (runtime/bc_scene.h, bc_need), como en la consola (saturn/bc_main.c,
 * packs_load). Si solo falta un personaje, lo que se ve no cambia: ni los planos ni las casillas que hay en VDP1. */
static void packs_load(unsigned scene, unsigned who)
{
    u32 slot = 0, pack = bc_need(&b_have, scene, who, b_split, &slot);
    const int soft = (int)bc_soft(&b_have, scene, pack);
    const u32 sign = b_ram ? bc_sign(!b_loaded, &b_have, scene, b_ram) : BC_SIGN_LOADING, had = b_have.scene;
    unsigned before;
    if (pack == BC_NOTHING) return;
    b_loaded = 1;
    if (b_ram) b_signs[sign]++;
    if (b_load_log) fprintf(b_load_log, "%u graficos %04x %04x %d %s\n", b_load_irq, scene, had & 0xffffu, soft,
                            !b_ram ? "-" : sign == BC_SIGN_WAIT ? "PLEASE-WAIT" : "NOW-LOADING");
    if (!soft) { bcs_lists(&scr); b_unsent = 0; } else b_mid_loads++;       /* las órdenes que hubiera apuntan a las casillas de antes */
    for (; pack != BC_NOTHING; pack = bc_need(&b_have, scene, who, b_split, &slot)) {
        pack_install(pack, slot);
        bc_got(&b_have, pack, slot);
    }
    /* la lista que toca ver ahora (la copiada en el borrado anterior), otra vez, con las casillas de lo cargado */
    before = sprites.miss_spr + sprites.cache_full + sprites.cut_tiles;
    b_objects.again = b_unsent; b_unsent = 0;
    bcs_objects_put(&sprites, &b_objects);
    objects_out();
    b_list_missing = sprites.miss_spr + sprites.cache_full + sprites.cut_tiles - before;
}
/* Las casillas que faltan, por escena, donde el reparto apunta las que se ven: vcheck_close las escribe igual. */
static void missed(unsigned kind, u32 key)
{
    unsigned s;
    for (s = 0; s < scene_count && scene_key[s] != b_scene; s++) ;
    if (s == scene_count) { if (s == SCENES) return; scene_key[scene_count++] = b_scene; }
    if (key >= kind_keys[kind]) return;
    if (!seen[s][kind] && !(seen[s][kind] = calloc(kind_keys[kind], sizeof(u32)))) { fprintf(stderr, "sin memoria para las faltas\n"); exit(2); }
    seen[s][kind][key]++;
}
static void miss1(void *ctx, u32 col, u32 row, u32 code, u32 attr)
{ (void)row; (void)attr; if (!bcs_char1(&scr, code, col & 1u)) (*(unsigned *)ctx)++; }
static void miss2(void *ctx, u32 col, u32 row, u32 code, u32 attr)
{ (void)col; (void)row; (void)attr; if (bcs_find16(scr.codes2, scr.n2, code) == ~0u) (*(unsigned *)ctx)++; }
static void miss3(void *ctx, u32 col, u32 row, u32 code, u32 attr)
{
    const u32 i = bcs_find16(scr.codes3, scr.n3, code);
    const u16 *q = scr.quad3 + 4u * i;
    (void)col; (void)row; (void)attr;
    if (i == ~0u) (*(unsigned *)ctx)++;
    else if ((q[0] | q[1] | q[2] | q[3]) & BCS_QUAD_NEAR) b_near++;
}
static void frame_b(unsigned irq, const u8 *gfxram, const u8 *io, const u8 *shown, const u8 *objout, unsigned scene, unsigned who, int check, int show)
{
    BcvFrame f;
    unsigned k, i, before;
    if (b_pending) finish_b();
    if (scr.cover) {                                /* el juego corre sin verse: la última imagen o nada, con el menú encima */
        before = scr.miss_bg;
        bcs_frame(&scr, io, 0, gfxram, &f, &b_regs);
        bcs_ready(&scr); bcs_flush(&scr);
        if (scr.grid) { b_menu_frames++; b_menu_missing += scr.miss_bg - before; }
        if (show) {
            if (scr.cover != BCS_STILL) memset(b_fb, 0, sizeof b_fb);
            compose(&b_regs, b_fb, b_idx);
            b_pending = 1; b_irq = irq; b_show = 1; b_dim = b_regs.dim; b_menu = 1;
        }
        return;
    }
    if (scr.grid && !show) check = 0;
    /* Cambio de escena: su paquete, si lo hay. La escena en vigor es la de runtime/bc_scene.h, como en la consola: un
     * cambio de nivel espera una interrupción, y la imagen de esa interrupción no se enseña (ni se compara aquí). */
    scene = bc_scene(&b_rule, scene);
    if (b_rule.waiting && !show) check = 0;
    if (packs_want != packs_set) {                  /* como en la consola (packs_open): el otro archivo de paquetes */
        packs_set = packs_want; packs = packs_file[packs_set];
        for (i = 0; i < BCS_RUNS; i++) b_held.first[i] = 0;
        bc_have_none(&b_have); b_split = bcs_dir_find(packs, BC_FIGHTER) != 0;
    }
    b_scene = scene; b_load_irq = irq;
    packs_load(scene, who);
    if (b_unsent) check = 0;                        /* se siguen viendo los objetos de antes */
    before = scr.miss_bg;
    bcs_frame(&scr, io, ref.pri_ctrl, gfxram, &f, &b_regs);
    if (scr.grid) { b_menu_frames++; b_menu_missing += scr.miss_bg - before; }
    if (b_regs.squash) { if (!b_squash[0]) b_squash[1] = irq; b_squash[0]++; b_squash[2] = irq; }
    if (b_rule.waiting) { b_regs.on[0] = b_regs.on[1] = b_regs.on[2] = 0; for (i = 0; i < 8; i++) b_regs.sprite[i] = 0; }
    bcs_ready(&scr); bcs_flush(&scr);               /* el borrado vertical: entra lo apuntado, con los registros */
    for (k = 0; k < 3; k++) if (f.on[k]) base_note(f.order[k] - 1, f.base[f.order[k]]);
    if (f.lines) base_note(3, f.line_base);
    base_note(4, bcv_base((unsigned)io[0x10a] << 8 | io[0x10b], 0x400u));
    if (check) {
        u16 a[0x20], b[0x20];
        unsigned missing = b_list_missing;
        int lo = 0, hi = 0;
        for (i = 0; i < 0x20; i++) {
            a[i] = (u16)(io[0x100 + 2 * i] << 8 | io[0x101 + 2 * i]);
            b[i] = (u16)(io[0x140 + 2 * i] << 8 | io[0x141 + 2 * i]);
        }
        gfxram = fitted(gfxram, &f);
        bc_picture_indices(&ref, gfxram, a, b, objout, ref_idx);
        v1_draw(b_fb);                              /* la lista enlazada: los objetos del borrado anterior */
        compose(&b_regs, b_fb, b_idx);
        b_near = 0;
        for (k = 0; k < 3; k++) {
            if (!f.on[k]) continue;
            if (f.order[k] == 1) bcv_cells(&f, gfxram, 1, 0, 0, miss1, &missing);
            else if (f.order[k] == 2) { bcv_line_range(&f, gfxram, &lo, &hi); bcv_cells(&f, gfxram, 2, lo, hi, miss2, &missing); }
            else bcv_cells(&f, gfxram, 3, 0, 0, miss3, &missing);
        }
        b_pending = 1; b_irq = irq; b_show = (unsigned)show; b_missing = missing; b_fresh = b_just_loaded; b_exact = f.exact;
        b_dim = b_regs.dim; b_menu = scr.grid != 0;
        if (show && parts_on) {
            for (i = 0; i < 8; i++) p_head[i] = b_regs.sprite[i];
            p_head[8] = (u8)b_dim;
            grounds(&b_regs, p_priority, p_grounds);
            memcpy(p_objects, b_fb, sizeof p_objects);
        }
    }
    b_just_loaded = 0;
    /* El borrado vertical: los objetos del banco que se ve pasan a la lista de órdenes. */
    before = sprites.miss_spr + sprites.cache_full + sprites.cut_tiles;    /* no están en el paquete, no tienen sitio de caché o no caben en la lista */
    bcs_objects_take(&b_objects, shown, objout);
    b_objects.again = b_unsent;
    bcs_objects_put(&sprites, &b_objects);
    b_unsent = skip_every && (irq * 2654435761u >> 16) % skip_every == 0;           /* esta no se manda (vcheck_skip) */
    if (!b_unsent) objects_out(); else b_skipped++;
    b_list_missing = sprites.miss_spr + sprites.cache_full + sprites.cut_tiles - before;
    bc_objects_latch(&ref, named(shown, objout), objout);
}

void vcheck_front(const unsigned short *grid, unsigned cover, unsigned dim)
{
    if (!gfx || !packs) return;
    if (cover == BCS_STILL && scr.cover != BCS_STILL) v1_draw(b_fb);        /* los objetos de la imagen que se queda */
    bcs_front(&scr, grid, cover, dim);
}
void vcheck_again(void) { bc_scene_again(&b_rule); }
void vcheck_parts(void) { parts_on = 1; }
void vcheck_skip(unsigned n) { skip_every = n; }
unsigned vcheck_set(unsigned japanese) { packs_want = japanese && packs_file[1]; return packs_set; }
void vcheck_ram(const unsigned char *ram) { b_ram = ram; }
unsigned vcheck_signs(unsigned wait) { return b_signs[wait ? 1 : 0]; }
unsigned vcheck_squash(unsigned what) { return b_squash[what]; }
void vcheck_load_log(FILE *to) { b_load_log = to; }

static int by_who;
void vcheck_by_who(void) { by_who = 1; }
void vcheck_latch(unsigned irq, const u8 *gfxram, const u8 *io, const u8 *shown, const u8 *objout, unsigned scene, unsigned who)
{
    if (!gfx) return;
    if (packs) { frame_b(irq, gfxram, io, shown, objout, scene, who, 0, 0); return; }
    shown = named(shown, objout);
    tile_count = bcv_objects(shown, objout, tiles, 1024, &tile_cut);
    bc_objects_latch(&ref, shown, objout);
}

int vcheck_log(const char *path)
{
    if (packs) return -1;
    frame_log = fopen(path, "wb");
    return frame_log ? 0 : -1;
}

void vcheck_frame(unsigned irq, const u8 *gfxram, const u8 *io, const u8 *shown, const u8 *objout, unsigned scene, unsigned who)
{
    unsigned i, show = 0;
    if (!gfx) return;
    frames++;
    for (i = 0; i < shows; i++) show |= show_at[i] == irq;
    if (packs) frame_b(irq, gfxram, io, shown, objout, scene, who, show || (irq % every) == 0, (int)show);
    else frame_a(irq, gfxram, io, named(shown, objout), objout, by_who ? who << 16 | scene : scene, show || (irq % every) == 0, (int)show);
}

void vcheck_close(const char *tiles_path, FILE *summary)
{
    unsigned s, k, key;
    if (!gfx) return;
    if (frame_log) { fclose(frame_log); frame_log = 0; }
    if (packs) {
        if (b_pending) finish_b();
        /* Lo que queda en pantalla al parar: los últimos registros, la lista enlazada y la memoria de color de ahora. */
        if (ppm_dir) {
            v1_draw(b_fb); compose(&b_regs, b_fb, b_idx);
            b_dim = b_regs.dim; colours_b();
            ppm("final-saturn", ~0u, out_sat);
            /* Y la memoria de vídeo tal como queda, para compararla con la de la consola (tools/saturn_run.py). */
            final_memory("final-vram2.bin", vram2, 0x40000);
            final_memory("final-vram1.bin", vram1, 0x40000);
            final_memory("final-cram.bin", hot.cram, 0x800);
            final_regs();
        }
        if (summary)
            fprintf(summary, "{\"imagenes\":%u,\"comparadas\":%u,\"distintas\":%u,\"distintas_sin_faltar_nada\":%u,\"primera_distinta_sin_faltar_nada\":%d,"
                "\"distintas_con_casillas_que_faltan\":%u,\"distintas_recien_cargado_el_paquete\":%u,\"imagenes_con_casillas_que_faltan\":%u,"
                "\"imagenes_con_fondos_parecidos\":%u,\"distintas_por_los_fondos_parecidos\":%u,\"puntos_distintos_en_esas\":%llu,"
                "\"puntos_distintos_en_la_peor_de_esas\":%u,"
                "\"puntos_distintos\":%llu,\"puntos_con_color\":%llu,\"faltas_de_fondo\":%u,\"faltas_de_objeto\":%u,\"objetos_recortados\":%u,"
                "\"nombres_escritos\":%u,\"objetos_en_lista\":%u,\"copias_de_paleta\":%u,\"colores_cambiados\":%u,\"paquetes_cargados\":%u,"
                "\"paquetes_que_esperaban_en_memoria\":%u,\"paquetes_enteros\":%u,\"partes_de_escena\":%u,\"partes_de_personaje\":%u,"
                "\"personajes_cargados_a_mitad_de_una_escena\":%u,"
                "\"cambios_a_escena_sin_paquete\":%u,\"ordenes_raras_de_vdp1\":%u,\"nombres_escritos_antes_del_borrado\":%u,"
                "\"donde_estan_en_la_memoria_de_video\":{\"mapa_1\":[%u,%u],\"mapa_2\":[%u,%u],\"mapa_3\":[%u,%u],\"lineas\":[%u,%u],\"paleta\":[%u,%u]},"
                "\"objetos_en_la_lista_mas_larga\":%u,\"listas_recortadas\":%u,\"listas_sin_mandar\":%u,"
                "\"distintas_sin_faltar_nada_con_prioridades_que_vdp2_no_da_igual\":%u,"
                "\"casillas_subidas_del_almacen\":%u,\"subidas_en_la_peor_imagen\":%u,\"imagenes_con_mas_de_32_subidas\":%u,"
                "\"casillas_sin_sitio_de_cache\":%u,\"imagenes_con_subidas\":%u,"
                "\"sitios_de_cache_ocupados_como_mucho\":%u,\"casillas_en_el_almacen_como_mucho\":%u,"
                "\"bytes_del_almacen_como_mucho\":%u,\"tramos_del_almacen\":[%u,%u],\"imagenes_con_el_menu\":%u,\"faltas_con_el_menu\":%u,\"paquetes_japoneses\":%u,"
                "\"imagenes_con_textos\":%u,\"imagenes_con_los_textos_sin_recolocar\":%u}\n",
                frames, compared, different, b_different_clean, b_first_clean == ~0u ? -1 : (int)b_first_clean, b_different_missing,
                b_different_fresh, b_frames_missing, b_frames_near, b_different_near, b_near_points, b_near_points_max, different_pixels, lit_pixels, scr.miss_bg, sprites.miss_spr, sprites.cut_tiles,
                scr.names_written, sprites.sprites_listed, scr.palette_copies, scr.colours_changed, b_loads, b_held_loads,
                b_whole_loads, b_part_loads, b_fighter_loads, b_mid_loads, b_no_pack, v1_odd,
                scr.queue_full, base_lo[0], base_hi[0], base_lo[1], base_hi[1], base_lo[2], base_hi[2], base_lo[3], base_hi[3],
                base_lo[4], base_hi[4], b_listed_max, b_cut_lists, b_skipped, b_different_inexact,
                sprites.uploaded, b_uploads_max, b_uploads_over32, sprites.cache_full, b_upload_frames, b_cache_busy_max, b_store_kept_max,
                b_store_bytes_max, b_held.full[0], b_held.full[1], b_menu_frames, b_menu_missing, packs_set, text_frames, text_plain);
    }
    if (tiles_path) {
        FILE *f = fopen(tiles_path, "wb");
        if (f) {
            /* Registros de cuatro u32 en el orden de la máquina. Cabecera de escena: FFFFFFFF, clave, imágenes,
             * primera interrupción. Casilla: clave de la escena, clase (0 objetos, 1 a 3 fondos), casilla, imágenes
             * en las que se ha visto. Con paquetes, solo las casillas que faltan y las veces que se piden. */
            for (s = 0; s < scene_count; s++) {
                u32 head[4] = {0xffffffffu, scene_key[s], scene_frames[s], scene_first[s]};
                fwrite(head, 4, 4, f);
                for (k = 0; k < KINDS; k++) {
                    if (!seen[s][k]) continue;
                    for (key = 0; key < kind_keys[k]; key++)
                        if (seen[s][k][key]) { u32 rec[4] = {scene_key[s], k, key, seen[s][k][key]}; fwrite(rec, 4, 4, f); }
                }
            }
            fclose(f);
        }
    }
    if (summary && !packs)
        fprintf(summary, "{\"imagenes\":%u,\"comparadas\":%u,\"distintas\":%u,\"puntos_distintos\":%llu,\"primera_distinta\":%d,\"puntos_con_color\":%llu,"
            "\"distintas_con_prioridades_que_vdp2_si_da\":%u,\"primera_de_esas\":%d,\"distintas_con_prioridades_que_vdp2_no_da_igual\":%u,"
            "\"prioridades_que_vdp2_no_da_igual\":%u,\"control_de_capas_raro\":%u,\"imagenes_con_mas_de_1024_casillas_de_objeto\":%u,"
            "\"mas_casillas_de_objeto_en_una_imagen\":%u,\"mas_casillas_distintas_en_una_imagen\":{\"objetos\":%u,\"fondo_1\":%u,\"fondo_2\":%u,\"fondo_3\":%u},"
            "\"escenas\":%u}\n",
            frames, compared, different, different_pixels, first_different == ~0u ? -1 : (int)first_different, lit_pixels,
            different_exact, first_exact == ~0u ? -1 : (int)first_exact, different_inexact, inexact, odd,
            cut_frames, most_tiles, most_distinct[0], most_distinct[1], most_distinct[2], most_distinct[3], scene_count);
}
