"""Opt-in coalescing of host flip-pending and counter presentation triggers.

Do not modify GCM completion, callback, vblank, FIFO or GPU submission policy.
The original host path remains the control. Candidate consumes pending flip
generations using a serialized publication/consumption snapshot.
"""
import re
from spu_event_patch import once, write_if_changed

PROFILE="host-flip-generation-single-v1"
GCM="libs/video/cellGcmSys.c"
MAIN="templates/project/main.cpp"
MARK="// SKYFORGED_HOST_SINGLE_PRESENT_V1"

# The low 32 bits are the latest pending generation (0 = none); upper
# bits are the published request count. Wrap to 0 is intentionally treated
# as no usable generation; no suppression is attempted at that boundary.
STATE=r'''
/* Host presentation bookkeeping only. Use one atomic snapshot so a pending
 * request cannot be consumed against a different count during a guest race.
 * SetPrepareFlip advances the count but preserves any earlier pending ID. */
static uint64_t sky_flip_state;
static void sky_publish_flip(int pending)
{
    uint64_t old=__atomic_load_n(&sky_flip_state,__ATOMIC_ACQUIRE);
    uint64_t next;
    do {
        u32 count=(u32)(old>>32)+1u;
        next=((uint64_t)count<<32)|(pending?count:(u32)old);
    } while (!__atomic_compare_exchange_n(&sky_flip_state,&old,next,0,
              __ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE));
}
uint64_t sky_take_host_flip(void)
{
    uint64_t old=__atomic_load_n(&sky_flip_state,__ATOMIC_ACQUIRE);
    while ((u32)old) {
        uint64_t next=old&0xffffffff00000000ull;
        if (__atomic_compare_exchange_n(&sky_flip_state,&old,next,0,
                __ATOMIC_ACQ_REL,__ATOMIC_ACQUIRE)) break;
    }
    return old;
}
u32 sky_host_flip_count(void)
{
    return (u32)(__atomic_load_n(&sky_flip_state,__ATOMIC_ACQUIRE)>>32);
}
static int sky_single_host_enabled(void)
{
    static int enabled=-1;
    if (enabled<0) {
        const char* e=getenv("SKY_HOST_SINGLE_PRESENT");
        enabled=e && !strcmp(e,"1");
    }
    return enabled;
}
'''

def transform_gcm(src):
    src=once(src,"static volatile u32 s_flip_request_count = 0;",
        "static volatile u32 s_flip_request_count = 0;\n"+STATE)
    # Keep original count/flag for all existing consumers in both arms.
    # The candidate host clock exclusively uses the atomic mirror. When
    # candidate publishes, do so before exposing the old pending flag.
    src=once(src,"                s_flip_pending = 1;\n                s_flip_request_count++;",
        "                if (sky_single_host_enabled()) sky_publish_flip(1);\n"
        "                s_flip_pending = 1;\n                s_flip_request_count++;")
    src=once(src,"        s_flip_pending = 1;   /* ticker: present BEFORE the next drain */\n        s_flip_request_count++;",
        "        if (sky_single_host_enabled()) sky_publish_flip(1);\n"
        "        s_flip_pending = 1;   /* ticker: present BEFORE the next drain */\n        s_flip_request_count++;")
    src=once(src,"    s_flip_status = CELL_GCM_FLIP_STATUS_DONE;\n    s_flip_request_count++;",
        "    s_flip_status = CELL_GCM_FLIP_STATUS_DONE;\n"
        "    if (sky_single_host_enabled()) sky_publish_flip(0);\n"
        "    s_flip_request_count++;")
    return src

HELPER=r'''
// SKYFORGED_HOST_SINGLE_PRESENT_V1
extern "C" uint64_t sky_take_host_flip(void);
extern "C" uint32_t sky_host_flip_count(void);
static bool sky_single_host_enabled()
{
    const char* e=getenv("SKY_HOST_SINGLE_PRESENT");
    return e && e[0]=='1' && !e[1];
}

struct SkyHostPresent {
    unsigned last=0;
    unsigned long long pending=0,counter=0,skipped=0,ambiguous=0;
    bool enabled=false;
    // A pending ID equal to the latest already-accounted generation is
    // redundant. If a newer prepare flip or concurrent update made the
    // pending ID ambiguous, keep the present (conservative fallback).
    bool suppress(unsigned count,unsigned id) const {
        return id && count==id && last==id;
    }
    void report() const {
        fprintf(stderr,"[sky-host-single] pending=%llu counter=%llu skipped=%llu ambiguous=%llu\n",
            pending,counter,skipped,ambiguous);
    }
    void pending_present() {
        const uint64_t snapshot=sky_take_host_flip();
        const unsigned count=(unsigned)(snapshot>>32),id=(unsigned)snapshot;
        if (!id) return;
        // Clear legacy flag, since no other host loop uses it on this path.
        // The atomic mirror, not that flag, owns candidate pending requests.
        cellGcm_take_flip_pending();
        if (suppress(count,id)) {
            ++skipped;
        } else {
            if (count!=id) ++ambiguous;
            present_guest_frame();
            // The pending ID is known; do not claim a later request was
            // presented merely because the count advanced during the call.
            last=id;
            ++pending;
        }
        if (!((pending+counter+skipped)&127ull) || skipped==1) report();
    }
    void counter_present() {
        // Consume pending after drain before checking counter fallback.
        pending_present();
        const unsigned fc=sky_host_flip_count();
        if (fc!=last) {
            present_guest_frame();
            last=fc;
            ++counter;
            if (!((pending+counter+skipped)&127ull)) report();
        } else if (fc==0) rsx_backend_present();
    }
};
'''

def transform_main(src):
    if MARK in src:
        # Managed marker must include all three replacement sites.
        if src.count("sky_host.pending_present();")!=2 or src.count("sky_host.counter_present();")!=1:
            raise ValueError("Incomplete existing host single-present overlay")
        return src
    src=once(src,"static DWORD WINAPI frame_clock(LPVOID)\n{",HELPER+"\nstatic DWORD WINAPI frame_clock(LPVOID)\n{")
    src=once(src,"    unsigned  last_flip = 0;","    unsigned  last_flip = 0;\n    SkyHostPresent sky_host;\n    sky_host.enabled=sky_single_host_enabled();\n    if (sky_host.enabled) sky_host.report();")
    src=once(src,"            if (rsx_ok && cellGcm_take_flip_pending()) {",
        "            if (rsx_ok && sky_host.enabled) sky_host.pending_present();\n"
        "            else if (rsx_ok && cellGcm_take_flip_pending()) {")
    src=once(src,"            if (cellGcm_take_flip_pending()) {",
        "            if (sky_host.enabled) sky_host.pending_present();\n"
        "            else if (cellGcm_take_flip_pending()) {")
    src=once(src,"            unsigned fc = cellGcm_flip_request_count();\n            if (fc != last_flip) {",
        "            if (sky_host.enabled) { sky_host.counter_present(); continue; }\n"
        "            unsigned fc = cellGcm_flip_request_count();\n            if (fc != last_flip) {")
    return src

def prepare(port):
    main=port/"main.cpp"
    write_if_changed(main,transform_main(main.read_text()))

def summarize(lines):
    last={"observed":False,"pending":0,"counter":0,"skipped":0,"ambiguous":0}
    for line in lines:
        m=re.search(r"\[sky-host-single\] pending=(\d+) counter=(\d+) skipped=(\d+) ambiguous=(\d+)",line)
        if m:
            p,c,s,a=map(int,m.groups())
            last={"observed":True,"pending":p,"counter":c,"skipped":s,"ambiguous":a}
    return last
