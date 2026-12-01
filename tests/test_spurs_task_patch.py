"""Regression fixtures for the pinned explicit task dispatch path."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import spurs_task_patch as p

class TaskPatchTests(unittest.TestCase):
    def test_create_call_passes_task_identity(self):
        src = ('#include "spu_workload.h"   /* SPU image -> lifted-entry dispatch (runtime/spu) */\n'
               'printf("[cellSpurs] CreateTask(id=%u, entry=%p, arg=%08X %08X %08X %08X"'
               's_tasks[i].id, elf, task_arg[0], task_arg[1], task_arg[2], task_arg[3],'
               'spu_workload_dispatch_async(host_elf, (uint32_t)sz,\n'
               '                                                (uint32_t)(uintptr_t)context);')
        new=p.transform(p.FILES[0],src)
        self.assertIn('context, taskset_ea, i);',new)
        self.assertIn('seq=%u, slot=%u',new)
        self.assertRaises(ValueError,p.transform,p.FILES[0],src+src)

    def test_dispatch_worker_gets_explicit_slot(self):
        src = ('static void spu_taskset_task_exited(uint32_t taskset_ea, uint32_t done_task)\n'
               'fprintf(stderr, "[taskset] start task %u of taskset 0x%08X elf=0x%08X "\n'
               '                        "(after task %u exited)\\n", start_t[i], taskset_ea, start_elf[i], done_task);\n'
               'g_ydkj_real_taskset_ea = taskset_ea; g_ydkj_real_taskid = start_t[i];\n'
               '        spu_workload_dispatch_async(vm_base + start_elf[i], (uint32_t)start_sz[i], start_ctx[i]);\n'
               'int spu_workload_dispatch_async(const uint8_t* image, uint32_t image_size,\n'
               '                                uint32_t args_ea)\n{\n'
               '{ extern uint32_t g_ydkj_real_taskset_ea, g_ydkj_real_taskid;\n'
               '      j->taskset_ea = g_ydkj_real_taskset_ea; j->taskid = g_ydkj_real_taskid; }\n'
               'fprintf(stderr, "[taskset] built SpursTasksetContext image=%d "\n'
               '                            "taskset=0x%08X task=%u\\n", j->image_id,\n'
               '                            j->taskset_ea, j->taskid); fflush(stderr);\n'
               'fprintf(stderr,\n'
               '        "[spu_workload] dispatch HIT (async) fp=0x%016llX args=0x%08X image=%d -> spawning thread\\n",\n'
               '        (unsigned long long)fp, args_ea, image_id);\n'
               'fprintf(stderr, "[spu_workload] async image=%d RETURNED rc=%d "\n'
               '                    "(job ran to completion, did not loop)\\n", j->image_id, rc);'
               '\n}\n')
        new=p.transform(p.FILES[1],src)
        self.assertIn('j->taskset_ea = taskset_ea; j->taskid = taskid;',new)
        self.assertIn('start_ctx[i], taskset_ea, start_t[i]);',new)
        self.assertIn('int spu_workload_dispatch_async(',new)
        self.assertIn('runner returned',new)
        self.assertNotIn('job ran to completion',new)
        self.assertEqual(new.count('if (sky_task_log_sample('),4)
        self.assertIn('total=%llu',new)
        self.assertIn('sky_n); }',new)
        self.assertRaises(ValueError,p.transform,p.FILES[1],src.replace('[taskset] start task','[taskset] changed task'))

    def test_memory_error_remains_error(self):
        src=('        bump_unlock(); return (int64_t)(int32_t)CELL_ENOMEM;\n'
             '    }\n    int slot = -1;\n'
             '    if (!addr || vm_commit(addr, size) != CELL_OK) {\n'
             '        bump_unlock(); return (int64_t)(int32_t)CELL_ENOMEM;')
        new=p.transform(p.FILES[2],src)
        self.assertEqual(new.count('return (int64_t)(int32_t)CELL_ENOMEM;'),2)
        self.assertEqual(new.count('[sky-memory]'),2)

if __name__=="__main__":
    unittest.main()
