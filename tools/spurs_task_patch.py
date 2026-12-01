"""Pinned SPURS task identity transport and bounded guest memory diagnostics."""
from spu_event_patch import once

FILES = ("libs/spurs/cellSpurs.c", "runtime/spu/spu_workload.c",
         "runtime/syscalls/sys_memory.c")
DECL = """int sky_spu_dispatch_task_async(const uint8_t* image, uint32_t image_size,
                                uint32_t args_ea, uint32_t taskset_ea,
                                uint32_t taskid);"""

def transform(path, src):
    if path == FILES[0]:
        src = once(src, '#include "spu_workload.h"   /* SPU image -> lifted-entry dispatch (runtime/spu) */',
                   '#include "spu_workload.h"   /* SPU image -> lifted-entry dispatch (runtime/spu) */\n'+DECL)
        src = once(src, 'printf("[cellSpurs] CreateTask(id=%u, entry=%p, arg=%08X %08X %08X %08X"',
                   'printf("[cellSpurs] CreateTask(seq=%u, slot=%u, taskset=0x%08X, entry=%p, arg=%08X %08X %08X %08X"')
        src = once(src, 's_tasks[i].id, elf, task_arg[0], task_arg[1], task_arg[2], task_arg[3],',
                   's_tasks[i].id, i, taskset_ea, elf, task_arg[0], task_arg[1], task_arg[2], task_arg[3],')
        src = once(src, 'spu_workload_dispatch_async(host_elf, (uint32_t)sz,\n                                                (uint32_t)(uintptr_t)context);',
                   'sky_spu_dispatch_task_async(host_elf, (uint32_t)sz,\n                                                (uint32_t)(uintptr_t)context, taskset_ea, i);')
        return src
    if path == FILES[1]:
        src = once(src, 'static void spu_taskset_task_exited(uint32_t taskset_ea, uint32_t done_task)',
                   DECL+'\n\nstatic void spu_taskset_task_exited(uint32_t taskset_ea, uint32_t done_task)')
        src = once(src, 'g_ydkj_real_taskset_ea = taskset_ea; g_ydkj_real_taskid = start_t[i];\n        spu_workload_dispatch_async(vm_base + start_elf[i], (uint32_t)start_sz[i], start_ctx[i]);',
                   'sky_spu_dispatch_task_async(vm_base + start_elf[i], (uint32_t)start_sz[i], start_ctx[i], taskset_ea, start_t[i]);')
        old = 'int spu_workload_dispatch_async(const uint8_t* image, uint32_t image_size,\n                                uint32_t args_ea)\n{'
        src = once(src, old, DECL[:-1]+'\n{\n    if (taskset_ea && taskid >= 128) return 0;')
        src = once(src, '{ extern uint32_t g_ydkj_real_taskset_ea, g_ydkj_real_taskid;\n      j->taskset_ea = g_ydkj_real_taskset_ea; j->taskid = g_ydkj_real_taskid; }',
                   'j->taskset_ea = taskset_ea; j->taskid = taskid;\n'
                   '    { static int n; if (PS3_LOG_FIRST(n, 128))\n'
                   '        fprintf(stderr, "[sky-task] dispatch taskset=0x%08X slot=%u image=%d args=0x%08X\\n", taskset_ea, taskid, image_id, args_ea); }')
        # Other upstream callers retain their existing legacy behaviour.
        src += '\n'+old+'''
    extern uint32_t g_ydkj_real_taskset_ea, g_ydkj_real_taskid;
    return sky_spu_dispatch_task_async(image, image_size, args_ea,
                                      g_ydkj_real_taskset_ea, g_ydkj_real_taskid);
}
'''
        src = once(src, 'fprintf(stderr, "[spu_workload] async image=%d RETURNED rc=%d "\n                    "(job ran to completion, did not loop)\\n", j->image_id, rc);',
                   'fprintf(stderr, "[spu_workload] async image=%d RETURNED rc=%d "\n                    "taskset=0x%08X slot=%u (runner returned)\\n", j->image_id, rc, j->taskset_ea, j->taskid);')
        anchor = 'static void spu_taskset_task_exited(uint32_t taskset_ea, uint32_t done_task)'
        src = once(src, anchor, "\n/* Skyforged: bounded hot-path logging; exact completion ordinal retained. */\nstatic int sky_task_log_sample(unsigned long long *counter, unsigned long long *ordinal)\n{\n    *ordinal = __atomic_add_fetch(counter, 1, __ATOMIC_RELAXED);\n    const char *enabled = ps3_env_once(\"SKY_TASK_LOG_SAMPLE\");\n    return !enabled || *ordinal <= 32 || *ordinal % 256 == 0;\n}\n" + anchor)
        for anchor in ('fprintf(stderr, "[taskset] start task',
                       'fprintf(stderr, "[taskset] built SpursTasksetContext',
                       'fprintf(stderr,\\n        "[spu_workload] dispatch HIT (async)'):
            src = once(src, anchor, '{ static unsigned long long sky_count; unsigned long long sky_n; if (sky_task_log_sample(&sky_count, &sky_n)) ' + anchor)
        for anchor in ('start_elf[i], done_task);', 'j->taskset_ea, j->taskid); fflush(stderr);', '(unsigned long long)fp, args_ea, image_id);'):
            src = once(src, anchor, anchor + ' }')
        src = once(src, 'fprintf(stderr, "[spu_workload] async image=%d RETURNED rc=%d "',
                   '{ static unsigned long long sky_returns; unsigned long long sky_n; if (sky_task_log_sample(&sky_returns, &sky_n)) fprintf(stderr, "[spu_workload] async image=%d RETURNED rc=%d "')
        src = once(src, 'taskset=0x%08X slot=%u (runner returned)\\\\n", j->image_id, rc, j->taskset_ea, j->taskid);',
                   'taskset=0x%08X slot=%u (runner returned) total=%llu\\\\n", j->image_id, rc, j->taskset_ea, j->taskid, sky_n); }')
        return src
    if path == FILES[2]:
        src = once(src, '        bump_unlock(); return (int64_t)(int32_t)CELL_ENOMEM;\n    }\n    int slot = -1;',
                   '        fprintf(stderr, "[sky-memory] pool exhausted requested=0x%X cid=%u available=0x%X\\n", size, cid, ct ? ct->total_size-ct->used_size : SYS_MEM_USER_TOTAL-s_total_allocated);\n'
                   '        bump_unlock(); return (int64_t)(int32_t)CELL_ENOMEM;\n    }\n    int slot = -1;')
        src = once(src, '    if (!addr || vm_commit(addr, size) != CELL_OK) {\n        bump_unlock(); return (int64_t)(int32_t)CELL_ENOMEM;',
                   '    if (!addr || vm_commit(addr, size) != CELL_OK) {\n'
                   '        fprintf(stderr, "[sky-memory] allocation failed requested=0x%X cid=%u slot=%d addr=0x%08X\\n", size, cid, slot, addr);\n'
                   '        bump_unlock(); return (int64_t)(int32_t)CELL_ENOMEM;')
        return src
    raise ValueError("Unknown SPURS overlay source")
