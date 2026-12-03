"""Opt-in bounded vertex worker and benchmark SDL size lock.

Inspired by Soulbrandt's VP_FETCH_THREADS. Unlike its cross-draw queue,
this experiment joins each draw before returning; no deferred guest reads.
"""
import re
from spu_event_patch import once

PROFILE="vertex-single-worker-join-v1"
WINDOW_PROFILE="sdl-benchmark-720p-v1"
ENGINE="libs/video/rsx_draw_engine.c"
VULKAN="libs/video/rsx_vulkan_backend.c"

WORKER=r'''
#ifndef _WIN32
/* Only the FIFO caller owns this state. The worker receives a prepared,
 * immutable fetch plan and disjoint output vertices. No Vulkan operations,
 * guest resolver callbacks or references may escape a single draw. */
static struct {
    pthread_mutex_t lock;
    pthread_cond_t job, done;
    pthread_t thread;
    int live, stop, pending, result;
    rsx_vertex_fetch_plan plan;
    const rsx_vertex_ref* refs;
    u32 count;
    u8* out;
    unsigned long long jobs, vertices, fallback;
} sky_vw = {
    .lock=PTHREAD_MUTEX_INITIALIZER, .job=PTHREAD_COND_INITIALIZER,
    .done=PTHREAD_COND_INITIALIZER
};

static int sky_vw_enabled(void)
{
    static int enabled=-1;
    if (enabled<0) {
        const char* e=getenv("SKY_RSX_VERTEX_WORKER");
        enabled=e && e[0]=='1' && !e[1];
    }
    return enabled;
}

static void sky_vw_report(int final)
{
    if (sky_vw_enabled())
        fprintf(stderr,"[sky-vertex-worker] jobs=%llu vertices=%llu fallback=%llu final=%d\n",
            sky_vw.jobs,sky_vw.vertices,sky_vw.fallback,final);
}

static void* sky_vw_main(void* unused)
{
    (void)unused;
    pthread_mutex_lock(&sky_vw.lock);
    for (;;) {
        while (!sky_vw.pending && !sky_vw.stop)
            pthread_cond_wait(&sky_vw.job,&sky_vw.lock);
        if (sky_vw.stop) break;
        pthread_mutex_unlock(&sky_vw.lock);
        int result=rsx_vertex_fetch_many(&sky_vw.plan,sky_vw.refs,sky_vw.count,sky_vw.out);
        pthread_mutex_lock(&sky_vw.lock);
        sky_vw.result=result;
        sky_vw.pending=0;
        pthread_cond_signal(&sky_vw.done);
    }
    pthread_mutex_unlock(&sky_vw.lock);
    return NULL;
}

static void sky_vw_shutdown(void)
{
    if (sky_vw.live) {
        pthread_mutex_lock(&sky_vw.lock);
        sky_vw.stop=1;
        pthread_cond_signal(&sky_vw.job);
        pthread_mutex_unlock(&sky_vw.lock);
        pthread_join(sky_vw.thread,NULL);
        sky_vw.live=sky_vw.stop=0;
    }
    sky_vw_report(1);
    sky_vw.jobs=sky_vw.vertices=sky_vw.fallback=0;
}

static int sky_vw_eligible(const rsx_vertex_fetch_plan* plan,
                           const rsx_vertex_ref* refs,u32 count)
{
    /* Avoid dispatch overhead for small draws. Inline and unstable spans
     * keep the original synchronous path. prepare() checked complete ranges;
     * independently verify actual referenced elements before disabling
     * callbacks on the worker. */
    if (count<512 || (u64)count*plan->layout.stride<65536u ||
        !plan->layout.stride || plan->inline_data)
        return 0;
    u32 plain_first=0xffffffffu,plain_last=0;
    int plain_known=0;
    for (u32 slot=0;slot<plan->layout.count;++slot) {
        u32 attr=plan->layout.attrs[slot];
        const rsx_vertex_fetch_attr* a=&plan->attr[attr];
        if (!a->desc.type || !a->desc.size) continue;
        if (!a->stable_base || a->stable_last<a->stable_first ||
            !rsx_vertex_freq_plain(a->desc.frequency,(plan->divider_mask>>attr)&1u))
            return 0;
        if (!plain_known) {
            for (u32 i=0;i<count;++i) {
                u32 e=(refs[i].vertex_id+refs[i].base_index)&0x000fffffu;
                if (e<plain_first) plain_first=e;
                if (e>plain_last) plain_last=e;
            }
            plain_known=1;
        }
        if (plain_first<a->stable_first || plain_last>a->stable_last) return 0;
    }
    return plain_known;
}

static int sky_vw_fetch(const rsx_vertex_fetch_plan* plan,
                        const rsx_vertex_ref* refs,u32 count,u8* out)
{
    if (!sky_vw_enabled()) return rsx_vertex_fetch_many(plan,refs,count,out);
    if (!sky_vw_eligible(plan,refs,count) || !out) {
        ++sky_vw.fallback;
        return rsx_vertex_fetch_many(plan,refs,count,out);
    }
    if (!sky_vw.live) {
        if (pthread_create(&sky_vw.thread,NULL,sky_vw_main,NULL)!=0) {
            ++sky_vw.fallback;
            return rsx_vertex_fetch_many(plan,refs,count,out);
        }
        sky_vw.live=1;
    }
    /* Split at a four-vertex boundary, so outputs have disjoint cache lines
     * when the original vertex buffer is suitably aligned. */
    u32 split=(count/2u)&~3u;
    pthread_mutex_lock(&sky_vw.lock);
    sky_vw.plan=*plan;
    sky_vw.plan.guest_ptr=NULL;
    sky_vw.plan.guest_user=NULL;
    sky_vw.refs=refs+split;
    sky_vw.count=count-split;
    sky_vw.out=out+(size_t)split*plan->layout.stride;
    sky_vw.pending=1;
    pthread_cond_signal(&sky_vw.job);
    pthread_mutex_unlock(&sky_vw.lock);
    int left=rsx_vertex_fetch_many(plan,refs,split,out);
    pthread_mutex_lock(&sky_vw.lock);
    while (sky_vw.pending)
        pthread_cond_wait(&sky_vw.done,&sky_vw.lock);
    int right=sky_vw.result;
    pthread_mutex_unlock(&sky_vw.lock);
    ++sky_vw.jobs;
    sky_vw.vertices+=count;
    if (sky_vw.jobs==1 || !(sky_vw.jobs&1023ull)) sky_vw_report(0);
    return left && right;
}
#else
#define sky_vw_fetch rsx_vertex_fetch_many
#define sky_vw_shutdown() ((void)0)
#endif
'''

def transform_engine(src):
    src=once(src,'#include <time.h>','#include <time.h>\n#ifndef _WIN32\n#include <pthread.h>\n#endif')
    src=once(src,'static void dc_fetch(const rsx_vertex_layout_plan* layout, int allow_remap)\n{',
             WORKER+'\nstatic void dc_fetch(const rsx_vertex_layout_plan* layout, int allow_remap)\n{')
    src=once(src,'    if (!rsx_vertex_fetch_many(&dc.fetch_plan, dc.refs, dc.n_refs,',
             '    if (!sky_vw_fetch(&dc.fetch_plan, dc.refs, dc.n_refs,')
    return once(src,'    free(dc.refs); free(dc.cuts); free(dc.verts); free(dc.immediate);',
                '    sky_vw_shutdown();\n    free(dc.refs); free(dc.cuts); free(dc.verts); free(dc.immediate);')

def transform_vulkan(src):
    src=once(src,'    Uint32 flags = SDL_WINDOW_VULKAN | SDL_WINDOW_SHOWN | SDL_WINDOW_RESIZABLE;',
        '    const int sky_fixed=vk_env_on("SKY_BENCH_FIXED_WINDOW");\n'
        '    Uint32 flags = SDL_WINDOW_VULKAN | SDL_WINDOW_SHOWN | (sky_fixed?0:SDL_WINDOW_RESIZABLE);')
    src=once(src,'    if (vk_env_on("PS3RECOMP_FULLSCREEN") || vk_env_on("PS3RECOMP_VK_FULLSCREEN")) flags |= SDL_WINDOW_FULLSCREEN_DESKTOP;',
        '    if (!sky_fixed && (vk_env_on("PS3RECOMP_FULLSCREEN") || vk_env_on("PS3RECOMP_VK_FULLSCREEN"))) flags |= SDL_WINDOW_FULLSCREEN_DESKTOP;')
    src=once(src,'                                   (int)s_vk.width, (int)s_vk.height, flags);',
        '                                   sky_fixed?1280:(int)s_vk.width, sky_fixed?720:(int)s_vk.height, flags);')
    src=once(src,'    SDL_SetWindowMinimumSize(s_vk.window, 320, 180);',
        '    if (sky_fixed) {\n        SDL_SetWindowMinimumSize(s_vk.window,1280,720);\n'
        '        SDL_SetWindowMaximumSize(s_vk.window,1280,720);\n'
        '        VK_LOG("benchmark window size locked to 1280x720\\n");\n'
        '    } else SDL_SetWindowMinimumSize(s_vk.window, 320, 180);')
    return once(src,'else if (e.type == SDL_KEYDOWN && !e.key.repeat && s_vk.window &&',
        'else if (e.type == SDL_KEYDOWN && !e.key.repeat && s_vk.window && !vk_env_on("SKY_BENCH_FIXED_WINDOW") &&')

def summarize(lines):
    last={"jobs":0,"vertices":0,"fallback":0,"final":False}
    for line in lines:
        m=re.search(r"\[sky-vertex-worker\] jobs=(\d+) vertices=(\d+) fallback=(\d+) final=([01])",line)
        if m:
            jobs,vertices,fallback,final=map(int,m.groups())
            last={"jobs":jobs,"vertices":vertices,"fallback":fallback,"final":bool(final)}
    return last
