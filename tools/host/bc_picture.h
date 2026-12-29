/* Imagen de la placa CPS-2 en el PC (fase 4): la referencia con la que se comparará la capa de vídeo de Saturn,
 * comparada ella misma, píxel a píxel, con las imágenes de MAME 0.289 (tools/mame/pictures.lua).
 * No lleva ningún dato del juego: gráficos, memoria de vídeo y registros se le pasan desde fuera. */
#ifndef BC_PICTURE_H
#define BC_PICTURE_H

#define BC_PIC_W 384
#define BC_PIC_H 224
#define BC_PIC_BLACK 0xffffu            /* índice de color del fondo: la placa CPS-2 lo deja en negro */

typedef struct {
    const unsigned char *gfx;           /* región de gráficos tal como la tiene MAME (":gfx"), 16 MB */
    unsigned gfx_bytes;
    unsigned short palette[0xc00];      /* paleta de la placa: 6 páginas de 512 colores, copiadas de la RAM de vídeo */
    unsigned char objects[0x2000];      /* lista de objetos copiada en un borrado vertical */
    unsigned pri_ctrl;                  /* registro de prioridades (400004), copiado con la lista */
    /* contadores, por si el juego usa algo que este modelo no hace */
    unsigned odd_layer_control;         /* imágenes cuyo control de capas no deja el hueco de los objetos una sola vez */
    unsigned flip_screen;               /* imágenes con la pantalla girada (bit 15 del control de vídeo) */
    unsigned palette_out_of_ram;        /* copias de paleta con la base fuera de la RAM de vídeo */
    /* medidas de la última imagen dibujada */
    unsigned last_objects;              /* entradas de la lista antes de la marca de final */
    unsigned last_tiles;                /* casillas de 16x16 de esos objetos */
    unsigned last_tiles_visible;        /* las que tocan la pantalla */
} BcVideo;

/* El juego ha escrito el registro de base de la paleta: la placa copia las páginas activas. */
void bc_palette_copy(BcVideo *v, const unsigned char *gfxram, unsigned base_reg, unsigned control);
/* Borrado vertical: la placa copia la lista de objetos del banco que se está mostrando y el registro de prioridades. */
void bc_objects_latch(BcVideo *v, const unsigned char *objram, const unsigned char *objout);
/* Índices de color de la imagen (0..0xbff, o BC_PIC_BLACK), 384x224. */
void bc_picture_indices(BcVideo *v, const unsigned char *gfxram, const unsigned short *cps_a,
                        const unsigned short *cps_b, const unsigned char *objout, unsigned short *out);
/* De índices a color con la paleta de este momento: 3 bytes por píxel (rojo, verde, azul). */
void bc_picture_rgb(const BcVideo *v, const unsigned short *indices, unsigned char *rgb);
void bc_colour(unsigned word, unsigned char *rgb);

/* Recuento de la lista de objetos copiada, sin dibujar nada. */
typedef struct {
    unsigned objects;       /* entradas antes de la marca de final */
    unsigned tiles;         /* casillas de 16x16 */
    unsigned visible;       /* las que tocan la pantalla de 384 */
    unsigned visible352;    /* las que tocan las 352 columnas centrales (16 a 367) */
    unsigned priorities;    /* máscara de las prioridades (0 a 7) de las casillas visibles */
} BcObjectStats;
void bc_objects_stats(const BcVideo *v, const unsigned char *objout, BcObjectStats *s);

#endif
