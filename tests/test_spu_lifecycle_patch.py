"""Isolated test of cooperative SPU termination with a real pthread worker."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import spu_lifecycle_patch as p

PREAMBLE = r'''
#include <stdint.h>
#include <stdio.h>
#include <pthread.h>
#include <time.h>
#include <unistd.h>
#include <assert.h>
#define MAX_SPU_THREADS 2
#define SPU_GROUP_STATE_STOPPED 3
#define SPU_GROUP_CAUSE_TERMINATED 4
typedef struct { volatile int stop_request; } spu_context;
typedef struct { pthread_mutex_t mu; pthread_cond_t cv; int done; } event;
typedef struct { int in_use, running, sky_joinable; uint32_t tid;
    pthread_t host_thread; event finish_event; spu_context* sctx;
} spu_thread_t;
typedef struct { uint32_t id,num_threads,thread_indices[8]; int state,cause,exit_status; } spu_group_t;
static spu_thread_t s_spu_threads[MAX_SPU_THREADS];
'''
BODY = r'''
static void* worker(void* arg) {
    spu_thread_t* t=(spu_thread_t*)arg;
    while (!__atomic_load_n(&t->sctx->stop_request,__ATOMIC_ACQUIRE)) usleep(1000);
    pthread_mutex_lock(&t->finish_event.mu);
    t->running=0; t->finish_event.done=1;
    pthread_cond_broadcast(&t->finish_event.cv);
    pthread_mutex_unlock(&t->finish_event.mu);
    return 0;
}
int main(void) {
    spu_context ctx={0};
    spu_thread_t* t=&s_spu_threads[0];
    t->in_use=1;t->running=1;t->sky_joinable=1;t->tid=0x2000;t->sctx=&ctx;
    assert(!pthread_mutex_init(&t->finish_event.mu,0));
    assert(!pthread_cond_init(&t->finish_event.cv,0));
    assert(!pthread_create(&t->host_thread,0,worker,t));
    assert(!sky_spu_reap(t,0));
    spu_group_t g={.id=0x1000,.num_threads=1,.state=2};
    assert(sky_spu_terminate_managed(&g,17)==1);
    assert(g.state==SPU_GROUP_STATE_STOPPED && g.cause==SPU_GROUP_CAUSE_TERMINATED);
    assert(g.exit_status==17 && !t->running && !t->sky_joinable && ctx.stop_request);
    assert(sky_spu_reap(t,0));
    return 0;
}
'''

class LifecycleTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("cc") and sys.platform.startswith("linux"),"requires Linux C compiler")
    def test_cooperative_termination(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); src=root/"test.c"
            src.write_text(PREAMBLE+p.HELPERS+BODY)
            subprocess.run(["cc","-std=gnu17","-pthread",str(src),"-o",str(root/"test")],check=True,timeout=30)
            subprocess.run([str(root/"test")],check=True,timeout=5)

    def test_cancelled_receive_halts_only_after_hook(self):
        old="if (ctx->stop_code == 0x110u && g_sky_spu_receive_hook && g_sky_spu_receive_hook(ctx)) return;"
        new=p.transform("runtime/spu/spu_channels.c",old)
        self.assertIn("spu_halt(ctx)",new)
        self.assertIn("__atomic_load_n",new)
        with self.assertRaises(ValueError):
            p.transform("runtime/spu/spu_channels.c","missing")

if __name__=="__main__":
    unittest.main()
