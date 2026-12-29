/* Simulador del sonido de Saturn en el PC (fase 4): las órdenes de una grabación por runtime/bc_sound.h.
 *
 * uso: bc_sndsim SOUND.BIN CENSO.bin DECISIONES.bin [ESCRITURAS.txt]
 *
 * CENSO.bin es lo que deja tools/sound_census.py: registros de 40 bytes (interrupción, escena, los 32 bytes de la
 * RAM compartida). El simulador hace lo que hará la consola: carga las muestras fijas, cambia de tabla y de
 * muestras cuando cambia la escena, apunta cada orden en su interrupción y llama a bsn_frame una vez por
 * interrupción. Deja un byte por orden con lo decidido (BSN_T_*) y, si se pide, lo que escribe en las voces
 * ("interrupción voz registro dato") y lo que manda al CD. Por la salida, los contadores en JSON.
 *
 * tools/sound_check.py compara las decisiones con lo que hace el programa de sonido de la placa en MAME con las
 * mismas órdenes. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef unsigned char u8;typedef unsigned short u16;typedef unsigned int u32;

static u8 RAM[0x80000];
static u16 SLOT[32][16];
static FILE *writes;
static u32 now,cd_plays,cd_pauses,cd_levels,cd_track,cd_once,cd_level=7;
static u8 *decided;static u32 decisions,records;
static void slot_put(u32 n,u32 r,u32 v)
{
    SLOT[n&31u][(r>>1)&15u]=(u16)v;
    if(writes)fprintf(writes,"%u %u %02x %04x\n",now,n,r,v);
}
static void cd_play(u32 track,u32 once)
{
    cd_plays++;cd_track=track;cd_once=once;
    if(writes)fprintf(writes,"%u cd pista %u %s\n",now,track,once?"una vez":"en bucle");
}
static void cd_pause(void){cd_pauses++;cd_track=0;if(writes)fprintf(writes,"%u cd pausa\n",now);}
static void cd_set_level(u32 level){cd_levels++;cd_level=level;if(writes)fprintf(writes,"%u cd nivel %u\n",now,level);}
static void trace(u32 code,u32 what){(void)code;if(decisions<records)decided[decisions++]=(u8)what;}

#define BSN_RAM16(o) ((u32)((RAM[(o)]<<8)|RAM[(o)+1u]))
#define BSN_SLOT_PUT(n,r,v) slot_put(n,r,v)
#define BSN_CD_PLAY(t,once) cd_play(t,once)
#define BSN_CD_PAUSE() cd_pause()
#define BSN_CD_LEVEL(l) cd_set_level(l)
#define BSN_TRACE(code,what) trace(code,what)
#include "../../runtime/bc_sound.h"

static u8 *file;static long file_bytes;
static BcSound S;
static BsnFile F;
static u32 be32(const u8 *p){return ((u32)p[0]<<24)|((u32)p[1]<<16)|((u32)p[2]<<8)|p[3];}
static int fits(u32 sector,u32 bytes){return (long)sector*2048+(long)bytes<=file_bytes;}
static int scene_load(u32 key)
{
    u32 first,table,clips;
    if(bsn_file_scene(file,&F,key,&first,&table,&clips))return 1;
    if(!fits(first,table)||!fits(first+((table+2047u)>>11),clips))return 2;
    bsn_hold(&S);
    memcpy(RAM+BSN_TABLE,file+(size_t)first*2048u,table);
    memcpy(RAM+F.scene_at,file+((size_t)first+((table+2047u)>>11))*2048u,clips);
    if(bsn_table(&S))return 3;
    return 0;
}

int main(int argc,char **argv)
{
    FILE *f;u8 *census;long census_bytes;u32 i,scene=0xfffffffeu,loads=0;
    static const char *names[BSN_STATS]={"ordenes","arrancadas","no_entran","desconocidas","sin_muestra","cortadas","musicas",
                                         "de_sistema","perdidas","dejadas_para_la_siguiente","no_hacen_nada","suma_de_escrituras"};
    if(argc<4){fprintf(stderr,"uso: bc_sndsim SOUND.BIN CENSO.bin DECISIONES.bin [ESCRITURAS.txt]\n");return 2;}
    f=fopen(argv[1],"rb");if(!f){fprintf(stderr,"no se puede leer %s\n",argv[1]);return 2;}
    fseek(f,0,SEEK_END);file_bytes=ftell(f);fseek(f,0,SEEK_SET);
    file=malloc((size_t)file_bytes);if(!file||fread(file,1,(size_t)file_bytes,f)!=(size_t)file_bytes)return 2;
    fclose(f);
    f=fopen(argv[2],"rb");if(!f){fprintf(stderr,"no se puede leer %s\n",argv[2]);return 2;}
    fseek(f,0,SEEK_END);census_bytes=ftell(f);fseek(f,0,SEEK_SET);
    census=malloc((size_t)census_bytes+1);if(!census||fread(census,1,(size_t)census_bytes,f)!=(size_t)census_bytes)return 2;
    fclose(f);
    records=(u32)(census_bytes/40);decided=calloc(records+1u,1);
    if(argc>4){writes=fopen(argv[4],"w");if(!writes){fprintf(stderr,"no se puede escribir %s\n",argv[4]);return 2;}}
    if(file_bytes<2048||bsn_file_head(file,&F)){fprintf(stderr,"%s no es un SOUND.BIN\n",argv[1]);return 2;}
    if(!fits(F.fixed_sector,F.fixed_bytes)){fprintf(stderr,"SOUND.BIN cortado\n");return 2;}
    /* como la consola al arrancar: el 68000 aparcado en los primeros bytes, las muestras fijas en su sitio */
    memcpy(RAM+BSN_CLIPS_AT,file+(size_t)F.fixed_sector*2048u,F.fixed_bytes);
    bsn_reset(&S);
    now=records?be32(census):0;
    for(i=0;i<records;i++){
        const u8 *r=census+(size_t)i*40u;u32 irq=be32(r),key=be32(r+4);
        while(now<irq){bsn_frame(&S);now++;}             /* las interrupciones sin orden */
        if(key!=scene){
            int bad=scene_load(key);
            if(bad){fprintf(stderr,"no se puede cargar la escena %04x (%d)\n",key,bad);return 2;}
            scene=key;loads++;
        }
        bsn_order(&S,r+8);
        bsn_frame(&S);now++;
    }
    for(i=0;i<600;i++){bsn_frame(&S);now++;}             /* que acabe lo que suena */
    f=fopen(argv[3],"wb");if(!f||fwrite(decided,1,records,f)!=records){fprintf(stderr,"no se puede escribir %s\n",argv[3]);return 2;}
    fclose(f);
    if(writes)fclose(writes);
    printf("{\"registros\": %u, \"decisiones\": %u, \"cargas_de_escena\": %u",records,decisions,loads);
    for(i=0;i<BSN_STATS;i++)printf(", \"%s\": %u",names[i],S.stat[i]);
    printf(", \"cd_pistas\": %u, \"cd_pausas\": %u, \"cd_niveles\": %u}\n",cd_plays,cd_pauses,cd_levels);
    return decisions==records?0:1;
}
