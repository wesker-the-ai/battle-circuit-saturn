/* Pilas nativas de las tareas en el SH-2 (fase 4).
 *
 * Cada tarea del juego lleva su propia pila de C, porque el código traducido guarda en ella las cadenas de
 * llamadas del 68000 (runtime/bc_kernel_body.h). Aquí está el cambio de una pila a otra: cooperativo, sin nada
 * de interrupciones (las del SH-2 se sirven en la pila que esté puesta y guardan lo que tocan: véase bc_interrupt).
 *
 *   void bc_co_switch(void **guardar, void *const *poner)
 *       r4 = dónde dejar el puntero de pila de quien cede, r5 = dónde está el de quien sigue.
 *       Lo que el convenio de C conserva entre llamadas (r8-r14 y PR) se queda en la pila de cada uno.
 *   void bc_co_restart(u32 pila, void (*rutina)(void))
 *       Deja atrás todo lo que haya en la pila principal y sigue en esa rutina, que no vuelve. Para volver a arrancar
 *       la máquina desde dentro de una interrupción del juego.
 *   bc_co_first
 *       dirección de vuelta de una pila recién hecha: llama a la rutina de r8 con el argumento de r9.
 *
 * Una pila nueva se prepara en C (saturn/bc_main.c, co_create) con el mismo dibujo que deja bc_co_switch:
 * de abajo arriba r8, r9, r10, r11, r12, r13, r14, PR. r14 es el puntero a los registros del 68000 (-ffixed-r14):
 * vale lo mismo en todas las pilas. */
    .text
    .align 2
    .global _bc_co_switch
    .type _bc_co_switch,@function
_bc_co_switch:
    sts.l   pr,@-r15
    mov.l   r14,@-r15
    mov.l   r13,@-r15
    mov.l   r12,@-r15
    mov.l   r11,@-r15
    mov.l   r10,@-r15
    mov.l   r9,@-r15
    mov.l   r8,@-r15
    mov.l   r15,@r4
    mov.l   @r5,r15
    mov.l   @r15+,r8
    mov.l   @r15+,r9
    mov.l   @r15+,r10
    mov.l   @r15+,r11
    mov.l   @r15+,r12
    mov.l   @r15+,r13
    mov.l   @r15+,r14
    lds.l   @r15+,pr
    rts
    nop
    .size _bc_co_switch,.-_bc_co_switch

    .align 2
    .global _bc_co_first
    .type _bc_co_first,@function
_bc_co_first:
    jsr     @r8
    mov     r9,r4
1:  bra     1b
    nop
    .size _bc_co_first,.-_bc_co_first

    .align 2
    .global _bc_co_restart
    .type _bc_co_restart,@function
_bc_co_restart:
    mov     r4,r15
    jmp     @r5
    nop
    .size _bc_co_restart,.-_bc_co_restart

/* void bc_interrupt(void *rutina): llama a la rutina con el resultado del multiplicador a salvo. Por aquí pasa todo lo
 * nuestro que se llama desde una interrupción. La BIOS guarda al entrar r0-r7, PR y GBR, y C guarda los demás; MACH y
 * MACL no los guarda nadie: si la interrupción cae entre una multiplicación del juego y la instrucción que recoge su
 * resultado, y dentro se multiplica, el juego recoge el resultado de otro. */
    .align 2
    .global _bc_interrupt
    .type _bc_interrupt,@function
_bc_interrupt:
    sts.l   mach,@-r15
    sts.l   macl,@-r15
    sts.l   pr,@-r15
    jsr     @r4
    nop
    lds.l   @r15+,pr
    lds.l   @r15+,macl
    rts
    lds.l   @r15+,mach
    .size _bc_interrupt,.-_bc_interrupt

/* u32 bc_same(const u32 *a, const u32 *b, u32 n): cuántas de las n palabras largas son iguales, seguidas desde la
 * primera. Es con lo que se repasan en cada imagen los mapas de los fondos y la paleta (runtime/bc_screen.h, BCS_SAME):
 * unas 2.800 palabras. De cuatro en cuatro, a cinco ciclos cada una más lo que tarden las dos lecturas. Empieza en
 * línea de la caché.
 *   r4, r5  por dónde va cada una   r6  las que quedan   r7  n   r3  3 */
    .align 4
    .global _bc_same
    .type _bc_same,@function
_bc_same:
    mov     #3,r3
    cmp/hi  r3,r6
    bf/s    2f
    mov     r6,r7
1:  mov.l   @r4+,r0
    mov.l   @r5+,r1
    cmp/eq  r0,r1
    bf      4f
    mov.l   @r4+,r0
    mov.l   @r5+,r1
    cmp/eq  r0,r1
    bf      5f
    mov.l   @r4+,r0
    mov.l   @r5+,r1
    cmp/eq  r0,r1
    bf      6f
    mov.l   @r4+,r0
    mov.l   @r5+,r1
    cmp/eq  r0,r1
    bf      7f
    add     #-4,r6
    cmp/hi  r3,r6               /* ¿quedan cuatro o más? */
    bt      1b
2:  tst     r6,r6
    bt      8f
3:  mov.l   @r4+,r0
    mov.l   @r5+,r1
    cmp/eq  r0,r1
    bf      4f
    dt      r6
    bf      3b
8:  rts
    mov     r7,r0
7:  add     #-1,r6
6:  add     #-1,r6
5:  add     #-1,r6
4:  mov     r7,r0
    rts
    sub     r6,r0
    .size _bc_same,.-_bc_same

/* Excepciones de los dos SH-2 (las del segundo, con 10 hexadecimal más): el procesador ha apilado el SR y, encima, el PC. Se
 * guardan los registros en bc_fault_regs (r0 a r15 y PR; r15, después de apilar aquí otros dos) y se llama a
 * bc_fault(pc, cuál), que no vuelve. */
    .macro  FAULT kind
    .align  2
    .global _bc_fault_\kind
_bc_fault_\kind:
    mov.l   r0,@-r15
    bra     1f
    mov     #0x\kind,r0
    .endm
    FAULT   4
    FAULT   6
    FAULT   9
    FAULT   14
    FAULT   16
    FAULT   19
1:  mov.l   r1,@-r15
    mov.l   3f,r1
    sts.l   pr,@-r1
    mov.l   r15,@-r1
    mov.l   r14,@-r1
    mov.l   r13,@-r1
    mov.l   r12,@-r1
    mov.l   r11,@-r1
    mov.l   r10,@-r1
    mov.l   r9,@-r1
    mov.l   r8,@-r1
    mov.l   r7,@-r1
    mov.l   r6,@-r1
    mov.l   r5,@-r1
    mov.l   r4,@-r1
    mov.l   r3,@-r1
    mov.l   r2,@-r1
    mov.l   @r15+,r2            /* el r1 de antes */
    mov.l   r2,@-r1
    mov.l   @r15+,r2            /* y el r0 */
    mov.l   r2,@-r1
    mov.l   @r15,r4
    mov     r0,r5
    mov.l   2f,r0
    jmp     @r0
    nop
    .align 2
2:  .long   _bc_fault
3:  .long   _bc_fault_regs+68   /* detrás de la última */
