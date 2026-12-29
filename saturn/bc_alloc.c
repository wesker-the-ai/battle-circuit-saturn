/* La reserva de memoria de libyaul, sin sus 40 KiB de RAM alta (fase 4).
 *
 * La biblioteca aparta 0xA000 bytes para lo que ella misma pide. Aquí solo pide dos cosas, las dos al arrancar y para
 * siempre: la tabla de la DMA con la que pasa los registros de VDP2 en el borrado vertical y la lista de rutinas a las
 * que avisa. No llegan a 1 KiB. Definiendo aquí los mismos nombres, el enlazador no trae su archivo (kernel/mm,
 * internal.c y tlsf.c) y esos 40 KiB quedan para el juego.
 *
 * Se da memoria de corrido y no se recupera: free solo devuelve lo último que se dio. Si algún día no bastara, la
 * biblioteca recibe un 0 y bc_alloc_failed lo cuenta (tools/saturn_run.py lo mira). El programa no usa malloc.
 *
 * Para la tabla de la DMA la biblioteca pide 128 bytes y puede escribir 192 (dma-queue-internal.c: multiplica por lo que
 * mide la cola, 8 bytes, y no por lo que mide una transferencia, 12). Por eso cada petición lleva aquí ALLOC_SLACK
 * bytes más. */
#include <stddef.h>
#include <stdint.h>
#define ALLOC_ROOM 1536u
#define ALLOC_SLACK 128u
static uint8_t pool[ALLOC_ROOM] __attribute__((aligned(256)));
static size_t used,last;
volatile uint32_t bc_alloc_used,bc_alloc_failed;

void __mm_init(void){used=last=0;}
void *__memalign(size_t align,size_t n)
{
    size_t at;
    if(align<16u)align=16u;
    at=(used+align-1u)&~(align-1u);
    if(align>256u||n>ALLOC_ROOM||at+n+ALLOC_SLACK>ALLOC_ROOM){bc_alloc_failed++;return 0;}
    last=at;used=at+n+ALLOC_SLACK;
    bc_alloc_used=(uint32_t)used;
    return pool+at;
}
void *__malloc(size_t n){return __memalign(16u,n);}
void __free(void *p){if(p&&(uint8_t *)p==pool+last)used=last;}
void *__realloc(void *old,size_t n)
{
    uint8_t *to=__malloc(n);size_t i;
    if(to&&old)for(i=0;i<n&&(uint8_t *)old+i<pool+ALLOC_ROOM;i++)to[i]=((uint8_t *)old)[i];
    return to;
}
/* Lo que pediría el programa con malloc: nada. */
void *__user_malloc(size_t n){return __malloc(n);}
void *__user_realloc(void *old,size_t n){return __realloc(old,n);}
void *__user_memalign(size_t align,size_t n){return __memalign(align,n);}
void __user_free(void *p){__free(p);}
void __mm_stats_walk(void *walker,void *work){(void)walker;(void)work;}
void __mm_stats_private_walk(void *walker,void *work){(void)walker;(void)work;}
