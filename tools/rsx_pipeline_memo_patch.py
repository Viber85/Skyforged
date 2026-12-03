"""Opt-in exact-byte shader scan memo and bounded benchmark cadence streams."""
import re
from spu_event_patch import once

PROFILE="fp-exact-scan-memo-v1"
CADENCE_PROFILE="host-monotonic-cadence-v1"
ENGINE="libs/video/rsx_draw_engine.c"
VULKAN="libs/video/rsx_vulkan_backend.c"
GCM="libs/video/cellGcmSys.c"

MEMO=r'''
/* Cache only shader-analysis results, never pipeline handles, texture state,
 * inline constant values or guest pointers used for reading later. A hit
 * requires matching bytes, not a pointer or hash alone. FIFO thread only. */
#define SKY_FP_MEMO_SLOTS 16u
static struct sky_fp_scan {
    const u8* identity;
    u32 bytes, sampled, gamma, expand;
    u8 copy[ENG_FP_MAX_BYTES];
} sky_fp_memo[SKY_FP_MEMO_SLOTS];
static unsigned long long sky_fp_hits,sky_fp_misses;
static int sky_fp_enabled(void)
{
    static int enabled=-1;
    if (enabled<0) {
        const char* e=getenv("SKY_RSX_PIPELINE_MEMO");
        enabled=e && e[0]=='1' && !e[1];
    }
    return enabled;
}
static void sky_fp_report(int final)
{
    if (sky_fp_enabled())
        fprintf(stderr,"[sky-pipeline-memo] hits=%llu misses=%llu final=%d\n",
                sky_fp_hits,sky_fp_misses,final);
}
static const struct sky_fp_scan* sky_fp_scan_get(const u8* uc,u32 bytes)
{
    if (!sky_fp_enabled() || !uc || !bytes || bytes>ENG_FP_MAX_BYTES) return NULL;
    const unsigned slot=(unsigned)(((uintptr_t)uc>>4)^((uintptr_t)uc>>12)^bytes)&(SKY_FP_MEMO_SLOTS-1);
    struct sky_fp_scan* m=&sky_fp_memo[slot];
    if (m->identity==uc && m->bytes==bytes && !memcmp(m->copy,uc,bytes)) {
        ++sky_fp_hits;
    } else {
        static const u8 all[16]={1,1,1,1,1,1,1,1,1,1,1,1,1,1,1,1};
        memcpy(m->copy,uc,bytes);
        m->sampled=rsx_fp_texture_units(m->copy,bytes);
        m->gamma=rsx_fp_texture_gamma_units(m->copy,bytes,all);
        m->expand=rsx_fp_texture_expand_units(m->copy,bytes,all);
        m->identity=uc;
        m->bytes=bytes;
        ++sky_fp_misses;
    }
    if (sky_fp_hits+sky_fp_misses==1 || !((sky_fp_hits+sky_fp_misses)&65535ull))
        sky_fp_report(0);
    return m;
}
static u32 sky_fp_mask_units(u32 units,const u8 masks[16])
{
    u32 enabled=0;
    for (u32 u=0;u<16;++u) if (masks[u]) enabled|=1u<<u;
    return units&enabled;
}
'''

def transform_engine(src):
    anchor="static u32 eng_pipeline_get(const rsx_vertex_layout_plan* layout,"
    src=once(src,anchor,MEMO+"\n"+anchor)
    src=once(src,"    const u32 sampled_units = fixed ? 0 : rsx_fp_texture_units(fp_uc, fp_size);",
        "    const struct sky_fp_scan* sky_scan=fixed?NULL:sky_fp_scan_get(fp_uc,fp_size);\n"
        "    const u32 sampled_units = fixed ? 0 : sky_scan?sky_scan->sampled:rsx_fp_texture_units(fp_uc, fp_size);")
    src=once(src,"const u32 gamma_units = fixed ? 0 : rsx_fp_texture_gamma_units(fp_uc, fp_size, gamma_masks);",
        "const u32 gamma_units = fixed ? 0 : sky_scan?sky_fp_mask_units(sky_scan->gamma,gamma_masks):rsx_fp_texture_gamma_units(fp_uc, fp_size, gamma_masks);")
    src=once(src,"const u32 expand_units = fixed ? 0 : rsx_fp_texture_expand_units(fp_uc, fp_size, expand_masks);",
        "const u32 expand_units = fixed ? 0 : sky_scan?sky_fp_mask_units(sky_scan->expand,expand_masks):rsx_fp_texture_expand_units(fp_uc, fp_size, expand_masks);")
    src=once(src,"    sky_vw_shutdown();","    sky_fp_report(1);\n    memset(sky_fp_memo,0,sizeof sky_fp_memo);\n    sky_fp_hits=sky_fp_misses=0;\n    sky_vw_shutdown();")
    return src

# Separate translation units and files, same CLOCK_MONOTONIC as the launcher.
# Fixed maximum 2 MiB per stream; no per-frame stdout or guest payload.
CADENCE=r'''
#ifndef _WIN32
#include <pthread.h>
#include <stdint.h>
#include <time.h>
static pthread_once_t sky_cd_once=PTHREAD_ONCE_INIT;
static pthread_mutex_t sky_cd_lock=PTHREAD_MUTEX_INITIALIZER;
static FILE* sky_cd_file;
static unsigned sky_cd_count;
static void sky_cd_open(void)
{
    const char* path=getenv("@ENV@");
    if (path && *path) sky_cd_file=fopen(path,"wb");
}
static void sky_cd_note(void)
{
    pthread_once(&sky_cd_once,sky_cd_open);
    if (!sky_cd_file) return;
    pthread_mutex_lock(&sky_cd_lock);
    if (sky_cd_count<262144u) {
        struct timespec ts;
        if (!clock_gettime(CLOCK_MONOTONIC,&ts)) {
            uint64_t n=(uint64_t)ts.tv_sec*1000000000ull+(uint64_t)ts.tv_nsec;
            if (fwrite(&n,sizeof n,1,sky_cd_file)==1) {
                ++sky_cd_count;
                if (!(sky_cd_count&127u)) fflush(sky_cd_file);
            }
        }
    }
    pthread_mutex_unlock(&sky_cd_lock);
}
#else
#define sky_cd_note() ((void)0)
#endif
'''

def transform_vulkan(src):
    anchor="static VkResult vk_queue_present(const VkPresentInfoKHR* pi)"
    src=once(src,anchor,CADENCE.replace("@ENV@","SKY_BENCH_PRESENT_TRACE")+"\n"+anchor)
    return once(src,"    const VkResult r = pvkQueuePresentKHR(s_vk.queue, pi);",
        "    const VkResult r = pvkQueuePresentKHR(s_vk.queue, pi);\n"
        "    if (r==VK_SUCCESS || r==VK_SUBOPTIMAL_KHR) sky_cd_note();")

def transform_gcm(src):
    anchor='#include "ps3emu/log_first.h"'
    src=once(src,anchor,anchor+"\n"+CADENCE.replace("@ENV@","SKY_BENCH_FLIP_TRACE"))
    anchor="    if (PS3_FT_ON()) { const uint64_t t = ps3_ft_now();\n                       ps3_ft_span(PS3_FT_FLIP_REQ, 0, bufferId, (uint32_t)in_fifo, t, t); }"
    return once(src,anchor,"    sky_cd_note();\n"+anchor)

def summarize(lines):
    last={"hits":0,"misses":0,"final":False}
    for line in lines:
        m=re.search(r"\[sky-pipeline-memo\] hits=(\d+) misses=(\d+) final=([01])",line)
        if m:
            h,n,f=map(int,m.groups())
            last={"hits":h,"misses":n,"final":bool(f)}
    return last
