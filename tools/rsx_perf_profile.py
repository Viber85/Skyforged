"""Opt-in Linux RSX timing: sampled inclusive wall and host thread CPU time."""
import re
from collections import defaultdict
from spu_event_patch import once

PROFILE="rsx-wall-cpu-v1"
ENGINE="libs/video/rsx_draw_engine.c"
VULKAN="libs/video/rsx_vulkan_backend.c"
ENGINE_SCOPES=[["rsx_draw_engine_method","method",256],["sink_end","draw_frontend",32],["dc_fetch","vertex_prepare",32],["eng_texture_content_hash","texture_full_hash",16],["eng_texture_sparse_hash","texture_sparse_hash",32],["eng_texture_slot","texture_lookup",32],["eng_texture_upload","texture_decode_upload",8],["eng_pipeline_get","pipeline_lookup",32],["eng_current_target_set","target_lookup",32],["eng_present","engine_present",1]]
VK_SCOPES=[["vk_eng_draw","draw_backend",32],["vk_eng_write_descriptors_to","descriptor_write",32],["vk_eng_framebuffer","framebuffer_lookup",32],["vk_eng_color_target_create","color_create",8],["vk_eng_texture_create","texture_create",8],["vk_destroy_image","image_destroy",8],["vk_eng_drop_framebuffers","framebuffer_drop",8],["vk_eng_upload","upload",8],["vk_eng_depth_snapshot","depth_snapshot",8],["vk_eng_color_snapshot","color_snapshot",8],["vk_eng_present","present",1],["vk_present_wait_gpu","present_wait",1],["vk_submit_and_wait","submit_total",1],["vk_queue_submit","queue_submit",1]]

HELPER=r"""
#if defined(__linux__) && (defined(__GNUC__) || defined(__clang__))
#include <time.h>
#include <stdint.h>
typedef struct { unsigned long long calls,samples,wall,cpu,max_wall,max_cpu; } sky_perf_row;
typedef struct { unsigned stage; uint64_t wall,cpu; int active; } sky_perf_scope;
static _Thread_local int sky_perf_enabled=-1;
static _Thread_local sky_perf_row sky_perf_rows[SKY_STAGE_COUNT];
static _Thread_local uint64_t sky_perf_next;
static _Thread_local unsigned sky_perf_thread;
static unsigned sky_perf_threads;
static uint64_t sky_perf_clock(clockid_t id) {
    struct timespec t;
    if (clock_gettime(id,&t)!=0) return 0;
    return (uint64_t)t.tv_sec*1000000000ull+(uint64_t)t.tv_nsec;
}
static sky_perf_scope sky_perf_begin(unsigned stage,unsigned period) {
    sky_perf_scope s={stage,0,0,0};
    if (sky_perf_enabled<0) {
        const char* e=getenv("SKY_RSX_PERF");
        sky_perf_enabled=e && e[0]=='1' && !e[1];
    }
    if (!sky_perf_enabled) return s;
    sky_perf_row* r=&sky_perf_rows[stage];
    if ((r->calls++ % period)!=0) return s;
    s.wall=sky_perf_clock(CLOCK_MONOTONIC);
    s.cpu=sky_perf_clock(CLOCK_THREAD_CPUTIME_ID);
    s.active=s.wall!=0;
    return s;
}
static void sky_perf_end(sky_perf_scope* s) {
    if (!s->active) return;
    uint64_t cpu=sky_perf_clock(CLOCK_THREAD_CPUTIME_ID);
    uint64_t wall=sky_perf_clock(CLOCK_MONOTONIC);
    if (!wall || wall<s->wall || !cpu || cpu<s->cpu) return;
    sky_perf_row* r=&sky_perf_rows[s->stage];
    unsigned long long w=wall-s->wall,c=cpu-s->cpu;
    ++r->samples; r->wall+=w; r->cpu+=c;
    if (w>r->max_wall) r->max_wall=w;
    if (c>r->max_cpu) r->max_cpu=c;
    if (!sky_perf_thread)
        sky_perf_thread=__atomic_add_fetch(&sky_perf_threads,1,__ATOMIC_RELAXED);
    if (r->samples!=1 && wall<sky_perf_next) return;
    if (wall>=sky_perf_next) sky_perf_next=wall+5000000000ull;
    for (unsigned i=0;i<SKY_STAGE_COUNT;++i) {
        const sky_perf_row* q=&sky_perf_rows[i];
        if (!q->samples) continue;
        fprintf(stderr,"[sky-rsx-perf] unit=%s thread=%u stage=%s period=%u calls=%llu samples=%llu wall_ns=%llu cpu_ns=%llu max_wall_ns=%llu max_cpu_ns=%llu\n",
            SKY_UNIT,sky_perf_thread,sky_perf_names[i],sky_perf_periods[i],
            q->calls,q->samples,q->wall,q->cpu,q->max_wall,q->max_cpu);
    }
}
#define SKY_PERF_SCOPE(stage,period) \
    sky_perf_scope sky_perf_local __attribute__((cleanup(sky_perf_end)))=sky_perf_begin(stage,period)
#else
#define SKY_PERF_SCOPE(stage,period) ((void)0)
#endif
"""

def transform(path,src):
    if path not in (ENGINE,VULKAN):
        raise ValueError("Unexpected RSX performance source")
    scopes=ENGINE_SCOPES if path==ENGINE else VK_SCOPES
    stages=[(name,period) for _,name,period in scopes]
    if path==VULKAN:
        stages.extend((("fence_wait",1),("command_record",32)))
    enums="enum { "+", ".join("SKY_P_"+name.upper() for name,_ in stages)+", SKY_STAGE_COUNT };\n"
    names="static const char* const sky_perf_names[]={"+",".join('"'+n+'"' for n,_ in stages)+"};\n"
    periods="static const unsigned sky_perf_periods[]={"+",".join(str(p) for _,p in stages)+"};\n"
    unit='#define SKY_UNIT "'+("engine" if path==ENGINE else "vulkan")+'"\n'
    anchor="#include <string.h>\n"
    src=once(src,anchor,anchor+enums+names+periods+unit+HELPER)
    for func,name,period in scopes:
        pattern=re.compile(r"(?m)^(?:static |void )[^\n;{}]*\b"+re.escape(func)+r"\([^;{}]*\)\s*\{")
        matches=list(pattern.finditer(src))
        if len(matches)!=1:
            raise ValueError(f"Unexpected RSX scope anchor: {func} ({len(matches)})")
        m=matches[0]
        src=src[:m.end()]+f"\n    SKY_PERF_SCOPE(SKY_P_{name.upper()},{period});"+src[m.end():]
    if path==VULKAN:
        wait='    VK_CHECK(pvkWaitForFences(s_vk.device, 1, &s_vk.fence, VK_TRUE, UINT64_MAX), "vkWaitForFences");'
        src=once(src,wait,"    {\n        SKY_PERF_SCOPE(SKY_P_FENCE_WAIT,1);\n    "+wait+"\n    }")
        start="    /* Everything submitted before is complete (each submission is waited\n"
        src=once(src,start,"    {\n    SKY_PERF_SCOPE(SKY_P_COMMAND_RECORD,32);\n"+start)
        end="    pvkCmdEndRenderPass(s_vk.cmd);\n    if (!batched) { vk_submit_and_wait(); return; }"
        src=once(src,end,"    pvkCmdEndRenderPass(s_vk.cmd);\n    }\n    if (!batched) { vk_submit_and_wait(); return; }")
    return src

ROW=re.compile(r"\[sky-rsx-perf\] unit=(engine|vulkan) thread=(\d+) stage=([a-z_]+) period=(\d+) calls=(\d+) samples=(\d+) wall_ns=(\d+) cpu_ns=(\d+) max_wall_ns=(\d+) max_cpu_ns=(\d+)")
EXPECTED={(unit,name):period for unit,scopes in (("engine",ENGINE_SCOPES),("vulkan",VK_SCOPES)) for _,name,period in scopes}
EXPECTED.update({("vulkan","fence_wait"):1,("vulkan","command_record"):32})

def summarize(lines,elapsed_seconds=None):
    last={}
    rejected=0
    vertex_fast=None
    for line in lines:
        match=re.search(r"\[sky-vertex-fast\] draws=(\d+) remaps_skipped=(\d+) bulk_arrays=(\d+)",line)
        if match:
            a,b,c=map(int,match.groups())
            if b<=a and c<=a and (vertex_fast is None or a>=vertex_fast["draws"]):
                vertex_fast={"draws":a,"remaps_skipped":b,"bulk_arrays":c,"note":"Latest periodic counters; final partial interval may be missing."}
        if "[sky-rsx-perf]" not in line:
            continue
        m=ROW.search(line)
        if not m:
            rejected+=1
            continue
        unit,thread,stage=m[1],int(m[2]),m[3]
        period,calls,samples,wall,cpu,max_wall,max_cpu=map(int,m.groups()[3:])
        if (EXPECTED.get((unit,stage))!=period or thread<1 or samples<1 or samples>calls
                or max_wall>wall or max_cpu>cpu):
            rejected+=1
            continue
        key=(unit,thread,stage)
        row=(calls,samples,wall,cpu,max_wall,max_cpu)
        old=last.get(key)
        if old is not None and any(a<b for a,b in zip(row,old)):
            rejected+=1
            continue
        last[key]=row
    stages=defaultdict(list)
    for (unit,thread,stage),values in last.items():
        stages[(unit,stage)].append(values)
    result=[]
    for (unit,stage),rows in sorted(stages.items()):
        calls,samples,wall,cpu=(sum(r[i] for r in rows) for i in range(4))
        period=EXPECTED[(unit,stage)]
        estimate_cpu=cpu*calls/samples/1e6
        estimate_wall=wall*calls/samples/1e6
        unreliable=stage=='method' or (elapsed_seconds is not None and estimate_cpu>elapsed_seconds*1000*len(rows))
        result.append(dict(unit=unit,stage=stage,threads=len(rows),period=period,calls=calls,samples=samples,
            measured_wall_ms=wall/1e6,measured_cpu_ms=cpu/1e6,
            mean_wall_us=wall/samples/1e3,mean_cpu_us=cpu/samples/1e3,
            max_sample_wall_us=max(r[4] for r in rows)/1e3,max_sample_cpu_us=max(r[5] for r in rows)/1e3,
            estimated_wall_ms=None if unreliable else estimate_wall,estimated_cpu_ms=None if unreliable else estimate_cpu,
            estimate_warning='Short-scope timing overhead or implausible extrapolation; use counts and measured samples only' if unreliable else None))
    return {"schema":1,"profile":PROFILE,"status":"observed" if result else "not_observed",
            "stages":result,"thread_stage_rows":len(last),"rejected_rows":rejected,
            "vertex_fast":vertex_fast,
            "note":"Latest cumulative snapshots; last partial interval may be missing. Scopes overlap. CPU time is host thread execution; wall minus CPU includes descheduling and waits, not GPU-only time. Estimates extrapolate deterministic samples, not exact totals."}
