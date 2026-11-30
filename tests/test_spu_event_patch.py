"""Test guarded overlay generation and the actual new C event service in isolation."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import spu_event_patch as p

PREAMBLE = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <pthread.h>
#include <errno.h>
#include <time.h>
#include <unistd.h>
#define SYS_EVENT_QUEUE_MAX 2
#define SYS_SPU_QUEUE 2
#define CELL_ESRCH 0x80010005
#define CELL_EINVAL 0x80010002
#define CELL_EBUSY 0x8001000A
#define CELL_EAGAIN 0x80010001
#define CELL_ECANCELED 0x8001000C
#define SPU_STATUS_RUNNING 1
#define PS3_LOG_FIRST(n,k) ((n)++ < (k))
typedef struct { uint64_t source,data1,data2,data3; } sys_event_t;
typedef struct { int active,type,cancelled,count,waiters,head,capacity;
    pthread_mutex_t lock; pthread_cond_t not_empty; sys_event_t buffer[4];
} sys_event_queue_info;
static sys_event_queue_info qs[2];
static int event_queue_begin(uint32_t id, sys_event_queue_info** q) {
    if (!id || id>2 || !qs[id-1].active) return 0;
    *q=&qs[id-1]; return 1;
}
static void event_queue_end(uint32_t id) { (void)id; }
typedef struct { uint32_t count,head,value; } chan;
#define SPU_CH_LOCK(ch) ((void)(ch))
#define SPU_CH_UNLOCK(ch) ((void)(ch))
static uint32_t spu_channel_read(chan* ch) { ch->count--; return ch->value; }
typedef struct {
    int policy_mode; uint32_t spu_id; chan ch_out_mbox,ch_in_mbox;
    int rcv_evt_n,rcv_evt_i; uint32_t rcv_evt[4],status; volatile int stop_request;
} spu_context;
typedef struct { uint64_t gpr[32]; } ppu_context;
typedef struct { spu_context* sctx;
    struct { uint32_t key,queue; uint64_t generation; } sky_in_queue[32];
} spu_thread_t;
static spu_thread_t thread;
static spu_thread_t* spu_find_thread(uint32_t id) { return id==0x2000 ? &thread : 0; }
static pthread_rwlock_t s_spu_port_lock=PTHREAD_RWLOCK_INITIALIZER;
#define AcquireSRWLockExclusive pthread_rwlock_wrlock
#define AcquireSRWLockShared pthread_rwlock_rdlock
#define ReleaseSRWLockExclusive pthread_rwlock_unlock
#define ReleaseSRWLockShared pthread_rwlock_unlock
int (*g_sky_spu_receive_hook)(spu_context*);
'''
BODY = r'''
static void send_event(void) {
    sys_event_queue_info* q=&qs[0];
    pthread_mutex_lock(&q->lock);
    q->buffer[0]=(sys_event_t){0,0x1234,0x5678,0x9abc};
    q->head=0; q->count=1;
    pthread_cond_signal(&q->not_empty);
    pthread_mutex_unlock(&q->lock);
}
static void* producer(void* arg) { (void)arg; usleep(30000); send_event(); return 0; }
static void request(spu_context* s) {
    s->ch_out_mbox.count=1; s->ch_out_mbox.value=9; s->rcv_evt_n=0;
    assert(sky_spu_receive_stop(s)==1);
    assert(s->status==SPU_STATUS_RUNNING);
    assert(s->ch_out_mbox.count==0);
}
int main(void) {
    for(int i=0;i<2;i++) {
        qs[i].active=1; qs[i].type=i?1:SYS_SPU_QUEUE; qs[i].capacity=4;
        pthread_mutex_init(&qs[i].lock,0); pthread_cond_init(&qs[i].not_empty,0);
        sky_event_generation[i]=1;
    }
    spu_context s={0}; s.spu_id=0x2000; thread.sctx=&s;
    ppu_context c={0}; c.gpr[3]=0x2000; c.gpr[4]=1; c.gpr[5]=9;
    assert(sky_spu_bind_queue(&c)==0);
    assert(sky_spu_bind_queue(&c)==(int32_t)CELL_EBUSY);
    c.gpr[4]=2; c.gpr[5]=10;
    assert(sky_spu_bind_queue(&c)==(int32_t)CELL_EINVAL);
    pthread_t t; assert(pthread_create(&t,0,producer,0)==0);
    request(&s);
    assert(s.rcv_evt_n==4 && s.rcv_evt[0]==0 && s.rcv_evt[1]==0x1234
        && s.rcv_evt[2]==0x5678 && s.rcv_evt[3]==0x9abc && qs[0].count==0);
    pthread_join(t,0);
    qs[0].cancelled=1;
    request(&s); assert(s.rcv_evt_n==1 && s.rcv_evt[0]==CELL_ECANCELED);
    qs[0].cancelled=0; sky_event_generation[0]++;
    send_event();
    request(&s); assert(s.rcv_evt_n==1 && s.rcv_evt[0]==CELL_ESRCH && qs[0].count==1);
    c.gpr[4]=9; assert(sky_spu_unbind_queue(&c)==0);
    request(&s); assert(s.rcv_evt_n==1 && s.rcv_evt[0]==CELL_EINVAL);
    s.policy_mode=1; assert(sky_spu_receive_stop(&s)==0);
    return 0;
}
'''

class EventPatchTests(unittest.TestCase):
    def test_exact_anchor(self):
        src="void spu_stop(spu_context* ctx)\n{"
        self.assertIn("ctx->stop_code == 0x110u",p.transform(p.FILES[0],src))
        with self.assertRaises(ValueError):
            p.transform(p.FILES[0],src+src)
        with self.assertRaises(ValueError):
            p.transform(p.FILES[0],"missing")

    @unittest.skipUnless(shutil.which("cc") and sys.platform.startswith("linux"),"requires Linux C compiler")
    def test_real_c_service(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            source=root/"test.c"
            source.write_text(PREAMBLE+p.QUEUE_IMPL+p.BIND_IMPL+BODY)
            subprocess.run(["cc","-std=gnu17","-pthread",str(source),"-o",str(root/"test")],check=True,timeout=30)
            subprocess.run([str(root/"test")],check=True,timeout=5)

if __name__=="__main__":
    unittest.main()
