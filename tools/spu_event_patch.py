"""Local source overlay for the pinned SDK: managed SPU receive-event ABI.

No upstream checkout, ELF or generated game code is modified. Only three
runtime translation units are replaced in the existing policy CMake target.
"""
from pathlib import Path
import os

FILES = ("runtime/spu/spu_channels.c", "runtime/syscalls/sys_event.c",
         "runtime/syscalls/lv2_register.c")
MARK = "# Skyforged managed SPU receive-event overlay v1"

QUEUE_IMPL = r'''
/* Skyforged: queue identity survives numeric slot reuse. The existing table
 * admission pin prevents destruction of the native synchronization objects. */
static uint64_t sky_event_generation[SYS_EVENT_QUEUE_MAX];

int32_t sky_spu_queue_identity(uint32_t id, uint64_t* generation)
{
    sys_event_queue_info* q;
    if (!event_queue_begin(id, &q)) return (int32_t)CELL_ESRCH;
    pthread_mutex_lock(&q->lock);
    int32_t rc = !q->active ? (int32_t)CELL_ESRCH :
        q->type != SYS_SPU_QUEUE ? (int32_t)CELL_EINVAL : 0;
    if (!rc) *generation = sky_event_generation[id - 1];
    pthread_mutex_unlock(&q->lock);
    event_queue_end(id);
    return rc;
}

int32_t sky_spu_queue_receive(uint32_t id, uint64_t generation,
                              uint32_t reply[3], volatile int* stop)
{
    sys_event_queue_info* q;
    if (!event_queue_begin(id, &q)) return (int32_t)CELL_ESRCH;
    pthread_mutex_lock(&q->lock);
    int32_t rc = 0;
    if (!q->active || sky_event_generation[id - 1] != generation)
        rc = (int32_t)CELL_ESRCH;
    else if (q->type != SYS_SPU_QUEUE)
        rc = (int32_t)CELL_EINVAL;
    else {
        q->waiters++;
        while (!q->count && q->active && !q->cancelled && !*stop) {
            /* Bounded wait slice only to observe a thread stop request;
             * the guest receive itself has no timeout. */
            struct timespec ts;
            clock_gettime(CLOCK_REALTIME, &ts);
            ts.tv_nsec += 100000000L;
            if (ts.tv_nsec >= 1000000000L) {
                ts.tv_sec++; ts.tv_nsec -= 1000000000L;
            }
            int err = pthread_cond_timedwait(&q->not_empty, &q->lock, &ts);
            if (err && err != ETIMEDOUT) { rc = (int32_t)CELL_ECANCELED; break; }
        }
        if (!rc) {
            if (!q->active || q->cancelled || *stop)
                rc = (int32_t)CELL_ECANCELED;
            else if (q->count) {
                sys_event_t evt = q->buffer[q->head];
                q->head = (q->head + 1) % q->capacity;
                q->count--;
                reply[0] = (uint32_t)evt.data1;
                reply[1] = (uint32_t)evt.data2;
                reply[2] = (uint32_t)evt.data3;
            } else rc = (int32_t)CELL_ECANCELED;
        }
        q->waiters--;
    }
    pthread_mutex_unlock(&q->lock);
    event_queue_end(id);
    return rc;
}
'''

BIND_IMPL = r'''
extern int32_t sky_spu_queue_identity(uint32_t, uint64_t*);
extern int32_t sky_spu_queue_receive(uint32_t, uint64_t, uint32_t[3], volatile int*);
extern int (*g_sky_spu_receive_hook)(spu_context*);

static int64_t sky_spu_bind_queue(ppu_context* ctx)
{
    uint32_t tid = (uint32_t)ctx->gpr[3], q = (uint32_t)ctx->gpr[4];
    uint32_t key = (uint32_t)ctx->gpr[5];
    spu_thread_t* t = spu_find_thread(tid);
    uint64_t generation = 0;
    int32_t rc = t ? sky_spu_queue_identity(q, &generation) : (int32_t)CELL_ESRCH;
    if (!rc) {
        AcquireSRWLockExclusive(&s_spu_port_lock);
        int slot = -1;
        for (int i = 0; i < 32; ++i) {
            if (!t->sky_in_queue[i].queue) { if (slot < 0) slot = i; }
            else if (t->sky_in_queue[i].key == key ||
                     (t->sky_in_queue[i].queue == q && t->sky_in_queue[i].generation == generation)) {
                rc = (int32_t)CELL_EBUSY; break;
            }
        }
        if (!rc && slot < 0) rc = (int32_t)CELL_EAGAIN;
        if (!rc) {
            t->sky_in_queue[slot].key = key;
            t->sky_in_queue[slot].queue = q;
            t->sky_in_queue[slot].generation = generation;
        }
        ReleaseSRWLockExclusive(&s_spu_port_lock);
    }
    fprintf(stderr, "[sky-spu] bind tid=0x%X queue=%u key=0x%X rc=0x%08X\n",
            tid, q, key, (uint32_t)rc);
    return (int64_t)rc;
}

static int64_t sky_spu_unbind_queue(ppu_context* ctx)
{
    spu_thread_t* t = spu_find_thread((uint32_t)ctx->gpr[3]);
    uint32_t key = (uint32_t)ctx->gpr[4];
    int32_t rc = (int32_t)CELL_ESRCH;
    if (t) {
        AcquireSRWLockExclusive(&s_spu_port_lock);
        for (int i = 0; i < 32; ++i)
            if (t->sky_in_queue[i].queue && t->sky_in_queue[i].key == key) {
                memset(&t->sky_in_queue[i], 0, sizeof(t->sky_in_queue[i]));
                rc = 0; break;
            }
        ReleaseSRWLockExclusive(&s_spu_port_lock);
    }
    return (int64_t)rc;
}

static int sky_spu_receive_stop(spu_context* spu)
{
    /* Only ordinary, managed, lifted LV2 threads. Keep SPURS, raw SPUs and
     * unrelated stop codes on the original execution path. */
    if (spu->policy_mode) return 0;
    spu_thread_t* t = spu_find_thread(spu->spu_id);
    if (!t || t->sctx != spu) return 0;
    uint32_t key = 0, q = 0, reply[3] = {0, 0, 0};
    uint64_t generation = 0;
    int32_t rc = 0;
    if (!spu->ch_out_mbox.count) rc = (int32_t)CELL_EINVAL;
    else {
        key = spu_channel_read(&spu->ch_out_mbox);
        if (spu->ch_in_mbox.count || spu->rcv_evt_n) {
            /* An occupied inbound mailbox yields one error word, not stale
             * data appended after that word. Serialize with host producers. */
            SPU_CH_LOCK(&spu->ch_in_mbox);
            spu->ch_in_mbox.count = 0;
            spu->ch_in_mbox.head = 0;
            spu->ch_in_mbox.value = 0;
            SPU_CH_UNLOCK(&spu->ch_in_mbox);
            rc = (int32_t)CELL_EBUSY;
        } else {
            AcquireSRWLockShared(&s_spu_port_lock);
            for (int i = 0; i < 32; ++i)
                if (t->sky_in_queue[i].queue && t->sky_in_queue[i].key == key) {
                    q = t->sky_in_queue[i].queue;
                    generation = t->sky_in_queue[i].generation;
                    break;
                }
            ReleaseSRWLockShared(&s_spu_port_lock);
            if (!q) rc = (int32_t)CELL_EINVAL;
            else {
                static int n;
                if (PS3_LOG_FIRST(n, 32))
                    fprintf(stderr, "[sky-spu] receive wait tid=0x%X key=0x%X q=%u\n", spu->spu_id, key, q);
                rc = sky_spu_queue_receive(q, generation, reply, &spu->stop_request);
            }
        }
    }
    /* No invented completions: success is only a dequeued real event.
     * The SPU reads the return code and (only on success) three data words. */
    spu->rcv_evt[0] = (uint32_t)rc;
    spu->rcv_evt[1] = reply[0]; spu->rcv_evt[2] = reply[1]; spu->rcv_evt[3] = reply[2];
    spu->rcv_evt_i = 0;
    spu->rcv_evt_n = rc ? 1 : 4;
    spu->status = SPU_STATUS_RUNNING;
    { static int n;
      if (PS3_LOG_FIRST(n, 64))
        fprintf(stderr, "[sky-spu] receive reply tid=0x%X key=0x%X q=%u rc=0x%08X words=%d\n",
                spu->spu_id, key, q, (uint32_t)rc, spu->rcv_evt_n); }
    return 1;
}
'''

def once(src, old, new):
    if src.count(old) != 1:
        raise ValueError("Pinned SDK overlay anchor missing or ambiguous: " + old[:100])
    return src.replace(old, new, 1)


def transform(path, src):
    if path == FILES[0]:
        src = once(src, "void spu_stop(spu_context* ctx)\n{",
                   "int (*g_sky_spu_receive_hook)(spu_context*) = 0;\n\nvoid spu_stop(spu_context* ctx)\n{\n"
                   "    if (ctx->stop_code == 0x110u && g_sky_spu_receive_hook && g_sky_spu_receive_hook(ctx)) return;")
    elif path == FILES[1]:
        anchor = "static void event_queue_native_init(sys_event_queue_info* q, int slot)\n{"
        src = once(src, anchor, QUEUE_IMPL + "\n" + anchor +
                   "\n    ++sky_event_generation[slot];")
    elif path == FILES[2]:
        src = once(src, "    int                 evt_bind_n;",
                   "    int                 evt_bind_n;\n"
                   "    struct { uint32_t key, queue; uint64_t generation; } sky_in_queue[32];")
        anchor = "static int64_t sys_spu_thread_group_disconnect_event_handler(ppu_context* ctx)"
        src = once(src, anchor, BIND_IMPL + "\n" + anchor)
        src = once(src, "SYS_SPU_THREAD_BIND_QUEUE,      sys_spu_thread_stub",
                   "SYS_SPU_THREAD_BIND_QUEUE,      sky_spu_bind_queue")
        src = once(src, "SYS_SPU_THREAD_UNBIND_QUEUE,    sys_spu_thread_stub",
                   "SYS_SPU_THREAD_UNBIND_QUEUE,    sky_spu_unbind_queue")
        src = once(src, "g_spu_user_event_hook = spu_deliver_user_event; }",
                   "g_spu_user_event_hook = spu_deliver_user_event; }\n"
                   "    g_sky_spu_receive_hook = sky_spu_receive_stop;")
    else:
        raise ValueError("Unknown overlay file")
    return src


def write_if_changed(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_text() == content:
        return
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def prepare(upstream, port, lifecycle=False, gameplay=False, memory_accounting=False, policy_trace=False, roaming=False, rsx_profile=False):
    # Compute every replacement before changing the local port.
    from spu_lifecycle_patch import transform as lifecycle_transform
    replacements = {p: transform(p, (upstream/p).read_text()) for p in FILES}
    if lifecycle:
        replacements = {p: lifecycle_transform(p, src) for p, src in replacements.items()}
    if gameplay:
        import spurs_task_patch
        replacements.update({p: spurs_task_patch.transform(p, (upstream/p).read_text()) for p in spurs_task_patch.FILES})
    if memory_accounting:
        import memory_accounting_patch as mp
        if mp.MAIN_SOURCE not in replacements:
            raise ValueError("Reference memory accounting requires gameplay overlay")
        replacements[mp.MAIN_SOURCE] = mp.transform_memory(replacements[mp.MAIN_SOURCE])
    if policy_trace:
        import policy_trace_patch as pt
        replacements[pt.SOURCE] = pt.transform((upstream/pt.SOURCE).read_text())
    if roaming:
        import roaming_spu
        path="runtime/spu/spu_channels.c"
        replacements[path]=roaming_spu.trace_residency(replacements[path])
    if gameplay:
        import controller_patch
        replacements[controller_patch.SOURCE]=controller_patch.transform((upstream/controller_patch.SOURCE).read_text())
    if rsx_profile:
        import rsx_flush_patch
        import rsx_perf_profile
        import rsx_inflight_patch
        import rsx_benchmark_patch
        import rsx_pipeline_memo_patch as memo
        import rsx_descriptor_memo_patch as desc
        replacements[rsx_flush_patch.SOURCE]=rsx_benchmark_patch.transform_vulkan(rsx_inflight_patch.transform(rsx_perf_profile.transform(rsx_flush_patch.SOURCE,rsx_flush_patch.transform((upstream/rsx_flush_patch.SOURCE).read_text()))))
        import rsx_vertex_patch
        replacements[rsx_perf_profile.ENGINE]=rsx_perf_profile.transform(rsx_perf_profile.ENGINE,desc.transform_engine(rsx_benchmark_patch.transform_engine(rsx_vertex_patch.transform((upstream/rsx_perf_profile.ENGINE).read_text()))))
        replacements[memo.ENGINE]=memo.transform_engine(replacements[memo.ENGINE])
        import rsx_vertex_stage_patch as vertex_stage
        replacements[vertex_stage.SOURCE]=vertex_stage.transform(replacements[vertex_stage.SOURCE])
        import rsx_snorm_simd_patch as snorm
        replacements[snorm.SOURCE]=snorm.transform((upstream/snorm.SOURCE).read_text())
        import rsx_packed_simd_patch as packed
        replacements[packed.SOURCE]=packed.transform(replacements[packed.SOURCE])
        import rsx_remap_fast_patch as remap_fast
        replacements[remap_fast.SOURCE]=remap_fast.transform(replacements[remap_fast.SOURCE])
        import rsx_vertex_reuse_patch as reuse
        replacements[reuse.SOURCE]=reuse.transform(replacements[reuse.SOURCE])
        replacements[memo.VULKAN]=desc.transform_vulkan(memo.transform_vulkan(replacements[memo.VULKAN]))
        replacements[memo.GCM]=memo.transform_gcm(replacements.get(memo.GCM,(upstream/memo.GCM).read_text()))
        import rsx_single_present_patch as single
        replacements[memo.GCM]=single.transform_gcm(replacements[memo.GCM])
        import rsx_gpu_timestamp_patch as gpu_time
        replacements[gpu_time.SOURCE]=gpu_time.transform(replacements[gpu_time.SOURCE])
    root = port / "skyforged_event_overlay"
    for p, content in replacements.items():
        write_if_changed(root/p, content)
    cmake = [MARK, 'get_target_property(_sky_sources ps3recomp_runtime SOURCES)']
    for p in replacements:
        parent = str(Path(p).parent)
        cmake.extend([
            'list(FIND _sky_sources "${PS3RECOMP_DIR}/'+p+'" _sky_index)',
            'if(_sky_index EQUAL -1)',
            '  message(FATAL_ERROR "Skyforged overlay: original source not in runtime target: '+p+'")',
            'endif()',
            'list(REMOVE_ITEM _sky_sources "${PS3RECOMP_DIR}/'+p+'")',
            'list(APPEND _sky_sources "${CMAKE_CURRENT_LIST_DIR}/skyforged_event_overlay/'+p+'")',
            'set_property(SOURCE "${CMAKE_CURRENT_LIST_DIR}/skyforged_event_overlay/'+p+
            '" TARGET_DIRECTORY ps3recomp_runtime APPEND PROPERTY INCLUDE_DIRECTORIES "${PS3RECOMP_DIR}/'+parent+'")',
        ])
    if policy_trace:
        cmake.append('set_property(SOURCE "${CMAKE_CURRENT_LIST_DIR}/skyforged_event_overlay/runtime/spu/spu_interp.c" TARGET_DIRECTORY ps3recomp_runtime APPEND PROPERTY COMPILE_OPTIONS "-O3")')
    cmake += ['set_property(TARGET ps3recomp_runtime PROPERTY SOURCES "${_sky_sources}")',
              'message(STATUS "Skyforged: managed SPU event overlay enabled")']
    write_if_changed(port/"skyforged_event_overlay.cmake", "\n".join(cmake)+"\n")
    main = port/"CMakeLists.txt"
    original = main.read_text()
    include = '\n'+MARK+'\ninclude("${CMAKE_CURRENT_LIST_DIR}/skyforged_event_overlay.cmake")\n'
    if MARK not in original:
        write_if_changed(main, original+include)
    elif include.strip() not in original:
        raise ValueError("Unexpected existing Skyforged CMake overlay marker")
    return {"profile": "managed-spu-event-v6" if roaming else "managed-spu-event-v5" if policy_trace else "managed-spu-event-v4" if memory_accounting else "managed-spu-event-v3" if gameplay else "managed-spu-event-v2" if lifecycle else "managed-spu-event-v1", "sources": list(replacements), **({"lifecycle": "cooperative-terminate-v1"} if lifecycle else {}), **({"task_dispatch": "explicit-taskset-slot-v1", "memory_diagnostics": True} if gameplay else {})}
