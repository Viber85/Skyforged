"""Linux managed lifted SPU lifecycle fix, layered on event overlay v1."""
from spu_event_patch import once

HELPERS = r'''
/* Only the managed lifted path owns this joinable handle. A stop request
 * is cooperative: never free the context until the native worker has exited. */
static int sky_spu_reap(spu_thread_t* t, int wait_ms)
{
    if (!t->sky_joinable) return 1;
    pthread_mutex_lock(&t->finish_event.mu);
    if (wait_ms < 0) {
        while (!t->finish_event.done)
            pthread_cond_wait(&t->finish_event.cv, &t->finish_event.mu);
    } else if (wait_ms > 0) {
        struct timespec ts;
        clock_gettime(CLOCK_REALTIME, &ts);
        ts.tv_sec += wait_ms / 1000;
        ts.tv_nsec += (long)(wait_ms % 1000) * 1000000L;
        if (ts.tv_nsec >= 1000000000L) { ts.tv_sec++; ts.tv_nsec -= 1000000000L; }
        while (!t->finish_event.done) {
            if (pthread_cond_timedwait(&t->finish_event.cv, &t->finish_event.mu, &ts))
                break;
        }
    }
    int done = t->finish_event.done;
    pthread_mutex_unlock(&t->finish_event.mu);
    if (!done) return 0;
    if (pthread_join(t->host_thread, NULL) != 0) return 0;
    pthread_mutex_destroy(&t->finish_event.mu);
    pthread_cond_destroy(&t->finish_event.cv);
    t->sky_joinable = 0;
    fprintf(stderr, "[sky-spu-life] reaped tid=0x%X\n", t->tid);
    return 1;
}

static int sky_spu_terminate_managed(spu_group_t* g, int32_t status)
{
    int managed = 0;
    /* Do not claim to stop an unrelated interpreter/fallback worker. */
    for (uint32_t i=0; i<g->num_threads && i<8; ++i) {
        uint32_t idx=g->thread_indices[i];
        if (idx>=MAX_SPU_THREADS) continue;
        spu_thread_t* t=&s_spu_threads[idx];
        if (!t->in_use) continue;
        if (t->sky_joinable && t->sctx) managed=1;
        else if (t->running) return -1;
    }
    if (!managed) return -1;
    for (uint32_t i=0; i<g->num_threads && i<8; ++i) {
        uint32_t idx=g->thread_indices[i];
        if (idx>=MAX_SPU_THREADS) continue;
        spu_thread_t* t=&s_spu_threads[idx];
        if (t->in_use && t->sky_joinable && t->sctx) {
            __atomic_store_n(&t->sctx->stop_request, 1, __ATOMIC_RELEASE);
            fprintf(stderr, "[sky-spu-life] stop requested tid=0x%X group=0x%X\n", t->tid,g->id);
        }
    }
    for (uint32_t i=0; i<g->num_threads && i<8; ++i) {
        uint32_t idx=g->thread_indices[i];
        if (idx>=MAX_SPU_THREADS) continue;
        spu_thread_t* t=&s_spu_threads[idx];
        if (t->in_use && !sky_spu_reap(t,2000)) {
            fprintf(stderr,"[sky-spu-life] stop timeout tid=0x%X; context retained\n",t->tid);
            return 0;
        }
    }
    g->state=SPU_GROUP_STATE_STOPPED;
    g->cause=SPU_GROUP_CAUSE_TERMINATED;
    g->exit_status=status;
    fprintf(stderr,"[sky-spu-life] terminated group=0x%X status=%d\n",g->id,status);
    return 1;
}
'''

def transform(path, src):
    if path == "runtime/spu/spu_channels.c":
        # The receive hook has already dropped the queue pin and lock.
        return once(src, "if (ctx->stop_code == 0x110u && g_sky_spu_receive_hook && g_sky_spu_receive_hook(ctx)) return;",
                    "if (ctx->stop_code == 0x110u && g_sky_spu_receive_hook && g_sky_spu_receive_hook(ctx)) {\n"
                    "        if (__atomic_load_n(&ctx->stop_request, __ATOMIC_ACQUIRE)) {\n"
                    "            ctx->status = SPU_STATUS_STOPPED;\n"
                    "            spu_halt(ctx);\n"
                    "        }\n        return;\n    }")
    if path == "runtime/syscalls/sys_event.c":
        return src.replace("!*stop", "!__atomic_load_n(stop, __ATOMIC_ACQUIRE)").replace("|| *stop)", "|| __atomic_load_n(stop, __ATOMIC_ACQUIRE))")
    if path != "runtime/syscalls/lv2_register.c":
        return src
    src = once(src,"#include <string.h>","#include <string.h>\n#include <time.h>")
    src = once(src,"    int                 evt_bind_n;","    int                 evt_bind_n;\n    int sky_joinable;")
    # Keep the original fallback callers working; check actual creation on the lifted path.
    src = once(src,"static void spu_spawn_host_thread(","static int spu_spawn_host_thread(")
    src = once(src,"    if (rc != 0)\n        pthread_create(out, NULL, fn, arg);",
               "    if (rc != 0)\n        rc = pthread_create(out, NULL, fn, arg);\n    return rc;")
    anchor = "static int64_t sys_spu_thread_group_start_handler(ppu_context* ctx)"
    src = once(src,anchor,HELPERS+"\n"+anchor)
    src = once(src,"    g->state = SPU_GROUP_STATE_RUNNING;\n    /* This run",
               """    for (uint32_t i=0; i<g->num_threads && i<8; ++i) {
        uint32_t idx=g->thread_indices[i];
        if (idx<MAX_SPU_THREADS && s_spu_threads[idx].in_use &&
            !sky_spu_reap(&s_spu_threads[idx],0))
            return (int64_t)(int32_t)CELL_ESTAT;
    }
    g->state = SPU_GROUP_STATE_RUNNING;
    /* This run""")
    src = once(src,"                spu_spawn_host_thread(&t->host_thread, spu_exec_thread_proc, t);",
               """                int spawn_rc=spu_spawn_host_thread(&t->host_thread, spu_exec_thread_proc, t);
                if (spawn_rc) {
                    t->running=0;
                    pthread_mutex_destroy(&t->finish_event.mu);
                    pthread_cond_destroy(&t->finish_event.cv);
                    fprintf(stderr,"[sky-spu-life] host creation failed tid=0x%X rc=%d\\n",t->tid,spawn_rc);
                    return (int64_t)(int32_t)CELL_EAGAIN;
                }
                t->sky_joinable=1;""")
    src = once(src,"            if (t->running) {\n#ifdef _WIN32\n                if (t->finish_event)",
               """            if (t->sky_joinable) {
                if (!sky_spu_reap(t,-1)) return (int64_t)(int32_t)CELL_EBUSY;
            } else if (t->running) {
#ifdef _WIN32
                if (t->finish_event)""")
    src = once(src,"        for (int i = 0; i < 8 && i < (int)g->num_threads; i++) {\n            uint32_t idx = g->thread_indices[i];\n            if (idx < MAX_SPU_THREADS) {\n                spu_thread_t* t = &s_spu_threads[idx];\n                if (t->local_store)",
               """        /* Reap every managed native handle before freeing any context. */
        for (uint32_t i=0; i<g->num_threads && i<8; ++i) {
            uint32_t idx=g->thread_indices[i];
            if (idx<MAX_SPU_THREADS && s_spu_threads[idx].in_use &&
                !sky_spu_reap(&s_spu_threads[idx],0))
                return (int64_t)(int32_t)CELL_EBUSY;
        }
        for (int i = 0; i < 8 && i < (int)g->num_threads; i++) {
            uint32_t idx = g->thread_indices[i];
            if (idx < MAX_SPU_THREADS) {
                spu_thread_t* t = &s_spu_threads[idx];
                if (t->local_store)""")
    src = once(src,"    if (g) {\n        g->state = SPU_GROUP_STATE_STOPPED;\n        g->cause = SPU_GROUP_CAUSE_TERMINATED;",
               """    if (g) {
        int managed=sky_spu_terminate_managed(g,status);
        if (managed==1) return 0;
        if (managed==0) return (int64_t)(int32_t)CELL_EBUSY;
        g->state = SPU_GROUP_STATE_STOPPED;
        g->cause = SPU_GROUP_CAUSE_TERMINATED;""")
    return src
