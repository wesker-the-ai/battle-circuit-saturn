/* Imagen de la placa CPS-2 en el PC. Ver bc_picture.h.
 *
 * Sigue lo que hace MAME 0.289 (cps1_v.cpp, screen_update_cps2), que es la referencia del port:
 *  - tres fondos de casillas: fondo 1 de 8x8, fondo 2 de 16x16 (con desplazamiento por líneas) y fondo 3 de 32x32,
 *    512, 1024 y 2048 píxeles de lado; el color 15 de cada casilla es transparente;
 *  - el control de capas (CPS-B +26) da el orden de los fondos y cuáles están encendidos;
 *  - los objetos son casillas de 16x16 sueltas o en bloque, con una prioridad de 0 a 7 cada uno. Entre objetos
 *    manda el orden de la lista (ver ORDER más abajo); después, el píxel de objeto que queda se ve solo si su
 *    prioridad es mayor que la del fondo más alto que tenga un píxel opaco ahí (registro 400004). Un objeto de
 *    prioridad 0 no se ve nunca, pero tapa a los objetos que tiene detrás;
 *  - el fondo es negro.
 * Pantalla: 384x224; el píxel (0,0) es el (64,16) de la placa. */
#include <string.h>
#include "bc_picture.h"
#include "bc_gfxram.h"

typedef unsigned char u8;
typedef unsigned short u16;

static unsigned word(const u8 *p) { return (unsigned)p[0] << 8 | p[1]; }
/* Base de una tabla dentro de la RAM de vídeo: el registro da los 16 bits altos de la dirección. */
static unsigned base_of(unsigned reg, unsigned boundary) { return ((reg << 8) & ~(boundary - 1)) & 0x3ffffu; }
/* Lectura protegida de la RAM de vídeo: fuera de ella, cero. En los bancos que el juego no usa también hay ceros, y no
 * se leen (runtime/bc_gfxram.h). */
static unsigned ram_word(const u8 *gfxram, unsigned at) { return BCG_USED(at >> 14) ? word(gfxram + at) : 0; }

void bc_palette_copy(BcVideo *v, const u8 *gfxram, unsigned base_reg, unsigned control)
{
    unsigned start = base_of(base_reg, 0x400), at = start, page, i;
    for (page = 0; page < 6; page++) {
        if (control & (1u << page)) {
            if (at + 0x400 > 0x30000u) v->palette_out_of_ram++;
            for (i = 0; i < 0x200; i++) v->palette[page * 0x200 + i] = (u16)ram_word(gfxram, at + i * 2);
            at += 0x400;
        } else if (at != start) {
            at += 0x400;            /* una página apagada se salta en el origen solo si ya se ha copiado alguna */
        }
    }
}

void bc_objects_latch(BcVideo *v, const u8 *objram, const u8 *objout)
{
    memcpy(v->objects, objram, sizeof v->objects);
    v->pri_ctrl = word(objout + 4);
}

void bc_colour(unsigned raw, u8 *rgb)
{
    unsigned bright = 0x0f + ((raw >> 12) << 1);
    rgb[0] = (u8)(((raw >> 8) & 15) * 0x11 * bright / 0x2d);
    rgb[1] = (u8)(((raw >> 4) & 15) * 0x11 * bright / 0x2d);
    rgb[2] = (u8)((raw & 15) * 0x11 * bright / 0x2d);
}

void bc_picture_rgb(const BcVideo *v, const u16 *indices, u8 *rgb)
{
    unsigned i;
    for (i = 0; i < BC_PIC_W * BC_PIC_H; i++, rgb += 3) {
        if (indices[i] == BC_PIC_BLACK) rgb[0] = rgb[1] = rgb[2] = 0;
        else bc_colour(v->palette[indices[i]], rgb);
    }
}

/* Un píxel de una fila de gráficos: cuatro planos en cuatro bytes seguidos, el más alto en el último. */
static unsigned pen_at(const u8 *four, unsigned x)
{
    unsigned m = 0x80u >> x;
    return (four[3] & m ? 8u : 0) | (four[2] & m ? 4u : 0) | (four[1] & m ? 2u : 0) | (four[0] & m ? 1u : 0);
}

/* Un fondo entero sobre la imagen. bit: su marca en el mapa de prioridad (1, 2 o 4 según el orden). */
static void layer(const BcVideo *v, const u8 *gfxram, const u16 *a, int which, unsigned bit, u16 *idx, u8 *pri)
{
    static const unsigned reg_base[4] = {0, 0x02 / 2, 0x04 / 2, 0x06 / 2};
    unsigned base = base_of(a[reg_base[which]], 0x4000);
    unsigned sx = a[(0x0c + (which - 1) * 4) / 2], sy = a[(0x0e + (which - 1) * 4) / 2];
    unsigned other = base_of(a[0x08 / 2], 0x800), other_first = a[0x20 / 2];
    int lines = which == 2 && (a[0x22 / 2] & 1);
    unsigned x, y;
    for (y = 0; y < BC_PIC_H; y++) {
        unsigned Y = y + 16, row_sx = sx;
        if (lines) row_sx += ram_word(gfxram, other + ((Y + other_first) & 0x3ff) * 2);
        for (x = 0; x < BC_PIC_W; x++) {
            unsigned X = x + 64, tx, ty, col, row, index, code, attr, px, py, pen, colour;
            const u8 *data;
            if (which == 1) {
                tx = (X + row_sx) & 0x1ff; ty = (Y + sy) & 0x1ff; col = tx >> 3; row = ty >> 3;
                index = (row & 0x1f) + ((col & 0x3f) << 5) + ((row & 0x20) << 6);
                code = ram_word(gfxram, base + index * 4); attr = ram_word(gfxram, base + index * 4 + 2);
                px = tx & 7; py = ty & 7;
                if (attr & 0x20) px = 7 - px;
                if (attr & 0x40) py = 7 - py;
                /* Cada código son dos casillas de 8x8, una al lado de otra: las columnas pares usan la izquierda. */
                data = v->gfx + 0x800000u + code * 64u + py * 8u + (col & 1 ? 4u : 0u);
                pen = pen_at(data, px); colour = 0x200;
            } else if (which == 2) {
                tx = (X + row_sx) & 0x3ff; ty = (Y + sy) & 0x3ff; col = tx >> 4; row = ty >> 4;
                index = (row & 0x0f) + ((col & 0x3f) << 4) + ((row & 0x30) << 6);
                code = ram_word(gfxram, base + index * 4); attr = ram_word(gfxram, base + index * 4 + 2);
                px = tx & 15; py = ty & 15;
                if (attr & 0x20) px = 15 - px;
                if (attr & 0x40) py = 15 - py;
                data = v->gfx + (0x10000u + code) * 128u + py * 8u + (px >> 3) * 4u;
                pen = pen_at(data, px & 7); colour = 0x400;
            } else {
                tx = (X + row_sx) & 0x7ff; ty = (Y + sy) & 0x7ff; col = tx >> 5; row = ty >> 5;
                index = (row & 0x07) + ((col & 0x3f) << 3) + ((row & 0x38) << 6);
                code = ram_word(gfxram, base + index * 4) & 0x3fff; attr = ram_word(gfxram, base + index * 4 + 2);
                px = tx & 31; py = ty & 31;
                if (attr & 0x20) px = 31 - px;
                if (attr & 0x40) py = 31 - py;
                data = v->gfx + (0x4000u + code) * 512u + py * 16u + (px >> 3) * 4u;
                pen = pen_at(data, px & 7); colour = 0x600;
            }
            if (pen == 15) continue;
            idx[y * BC_PIC_W + x] = (u16)(colour + (attr & 0x1f) * 16 + pen);
            pri[y * BC_PIC_W + x] |= (u8)bit;
        }
    }
}

/* Una casilla de objeto en la posición (sx, sy) de la placa. */
static void tile(const BcVideo *v, unsigned code, unsigned palette, int flipx, int flipy, unsigned sx, unsigned sy,
                 unsigned pmask, u16 *idx, u8 *pri)
{
    const u8 *data = v->gfx + (size_t)(code & 0x1ffffu) * 128u;
    unsigned px, py;
    if (sx + 15 < 64 || sx >= 64 + BC_PIC_W || sy + 15 < 16 || sy >= 16 + BC_PIC_H) return;
    for (py = 0; py < 16; py++) {
        unsigned Y = sy + py, fy = flipy ? 15 - py : py;
        if (Y < 16 || Y >= 16 + BC_PIC_H) continue;
        for (px = 0; px < 16; px++) {
            unsigned X = sx + px, fx = flipx ? 15 - px : px, pen, at;
            if (X < 64 || X >= 64 + BC_PIC_W) continue;
            pen = pen_at(data + fy * 8 + (fx >> 3) * 4, fx & 7);
            if (pen == 15) continue;
            at = (Y - 16) * BC_PIC_W + (X - 64);
            if (!((1u << (pri[at] & 0x1f)) & pmask)) idx[at] = (u16)(palette * 16 + pen);
            pri[at] = 31;               /* el píxel queda ocupado: los objetos de detrás ya no pintan aquí */
        }
    }
}

/* La lista de objetos copiada, casilla a casilla. Con idx se dibuja; sin él solo se cuenta (stats). */
static void objects(const BcVideo *v, const u8 *objout, const unsigned *primask, u16 *idx, u8 *pri, BcObjectStats *stats)
{
    const u8 *b = v->objects;
    unsigned xo = word(objout + 8), yo = word(objout + 10);
    unsigned xoffs = 64u - xo, yoffs = 16u - yo;
    int last, i;
    for (last = 0; last < 0x400; last++)
        if (word(b + last * 8 + 2) >= 0x8000 || word(b + last * 8 + 6) >= 0xff00) break;
    if (stats) { memset(stats, 0, sizeof *stats); stats->objects = (unsigned)last; }
    /* ORDER: se pinta de la última entrada a la primera y el primero que pinta un píxel se lo queda. */
    for (i = last - 1; i >= 0; i--) {
        unsigned x = word(b + i * 8), y = word(b + i * 8 + 2), colour = word(b + i * 8 + 6);
        unsigned code = word(b + i * 8 + 4) + ((y & 0x6000) << 3), priority = (x >> 13) & 7, pal = colour & 0x1f;
        unsigned pmask = primask ? primask[priority] | 0x80000000u : 0;
        int fx = (colour & 0x20) != 0, fy = (colour & 0x40) != 0;
        unsigned nx = 1, ny = 1, nxs, nys;
        if (colour & 0x80) { x += xo; y += yo; }
        if (colour & 0xff00) { nx = ((colour >> 8) & 15) + 1; ny = ((colour >> 12) & 15) + 1; }
        for (nys = 0; nys < ny; nys++) {
            for (nxs = 0; nxs < nx; nxs++) {
                unsigned sx = (x + nxs * 16 + xoffs) & 0x3ff, sy = (y + nys * 16 + yoffs) & 0x3ff, c;
                if (!(colour & 0xff00)) c = code;
                else if (fy && fx) c = code + (nx - 1) - nxs + 0x10 * (ny - 1 - nys);
                else if (fy) c = code + nxs + 0x10 * (ny - 1 - nys);
                else if (fx) c = code + (nx - 1) - nxs + 0x10 * nys;
                else c = (code & ~0xfu) + ((code + nxs) & 0xf) + 0x10 * nys;
                if (stats) {
                    int in_y = sy + 15 >= 16 && sy < 16 + BC_PIC_H;
                    stats->tiles++;
                    if (in_y && sx + 15 >= 64 && sx < 64 + BC_PIC_W) { stats->visible++; stats->priorities |= 1u << priority; }
                    if (in_y && sx + 15 >= 64 + 16 && sx < 64 + 16 + 352) stats->visible352++;
                }
                if (idx) tile(v, c, pal, fx, fy, sx, sy, pmask, idx, pri);
            }
        }
    }
}

void bc_objects_stats(const BcVideo *v, const u8 *objout, BcObjectStats *s) { objects(v, objout, 0, 0, 0, s); }

void bc_picture_indices(BcVideo *v, const u8 *gfxram, const u16 *a, const u16 *b, const u8 *objout, u16 *out)
{
    static u8 pri[BC_PIC_W * BC_PIC_H];
    unsigned control = b[0x26 / 2], video = a[0x22 / 2], i;
    unsigned l[4], lp[4], primask[8];
    int on[4];
    for (i = 0; i < BC_PIC_W * BC_PIC_H; i++) out[i] = BC_PIC_BLACK;
    memset(pri, 0, sizeof pri);
    if (video & 0x8000) v->flip_screen++;
    on[0] = 0;
    on[1] = (control & 0x02) != 0;
    on[2] = (control & 0x04) && (video & 4);
    on[3] = (control & 0x08) && (video & 8);
    for (i = 0; i < 4; i++) { l[i] = (control >> (6 + 2 * i)) & 3; lp[i] = (v->pri_ctrl >> (4 * l[i])) & 15; }
    /* El hueco de los objetos de CPS-1 (capa 0) se quita: quedan tres fondos en orden, de abajo arriba. */
    if (l[0] == 0) { l[0] = l[1]; l[1] = 0; lp[0] = lp[1]; }
    if (l[1] == 0) { l[1] = l[2]; l[2] = 0; lp[1] = lp[2]; }
    if (l[2] == 0) { l[2] = l[3]; l[3] = 0; lp[2] = lp[3]; }
    if (!l[0] || !l[1] || !l[2]) v->odd_layer_control++;
    {
        unsigned mask0 = 0xaa, mask1 = 0xcc;
        if (lp[0] > lp[1]) mask0 &= ~0x88u;
        if (lp[0] > lp[2]) mask0 &= ~0xa0u;
        if (lp[1] > lp[2]) mask1 &= ~0xc0u;
        primask[0] = 0xff;
        for (i = 1; i < 8; i++) {
            if (i <= lp[0] && i <= lp[1] && i <= lp[2]) { primask[i] = 0xfe; continue; }
            primask[i] = 0;
            if (i <= lp[0]) primask[i] |= mask0;
            if (i <= lp[1]) primask[i] |= mask1;
            if (i <= lp[2]) primask[i] |= 0xf0;
        }
    }
    for (i = 0; i < 3; i++)
        if (l[i] && on[l[i]]) layer(v, gfxram, a, (int)l[i], 1u << i, out, pri);
    {
        BcObjectStats s;
        objects(v, objout, primask, out, pri, &s);
        v->last_objects = s.objects; v->last_tiles = s.tiles; v->last_tiles_visible = s.visible;
    }
}
