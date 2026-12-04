"""Opt-in CPU-only sampled dc_fetch observation. No Vulkan changes."""
from spu_event_patch import once

PROFILE="vertex-stage-sample-v1"
SOURCE="libs/video/rsx_draw_engine.c"
HELPER=r'''
#if defined(__linux__) && (defined(__GNUC__) || defined(__clang__))
/* Same recording thread and lifetime as the existing dc state.
 * No guest-memory reads, no changes to any geometry or fetch result. */
static struct {
    FILE* file;
    int enabled,failed;
    uint64_t seen,written,wall,cpu,delta[14];
    unsigned phase;
} sky_vprof={.enabled=-1};
static void sky_vprof_fail(const char* why)
{
    if (!sky_vprof.failed) fprintf(stderr,"[sky-vprof] disabled: %s\n",why);
    sky_vprof.failed=1; sky_vprof.enabled=0;
}
static int sky_vprof_begin(void)
{
    if (sky_vprof.enabled<0) {
        const char* path=getenv("SKY_VERTEX_PROFILE_PATH");
        sky_vprof.enabled=0;
        if (path && *path) {
            sky_vprof.file=fopen(path,"wb");
            if (!sky_vprof.file) sky_vprof_fail("trace open failed");
            else {
                sky_vprof.enabled=1;
                fprintf(stderr,"[sky-vprof] enabled period=256 schema=1\n");
            }
        }
    }
    if (!sky_vprof.enabled) return 0;
    uint64_t seq=sky_vprof.seen++;
    unsigned mix=(unsigned)((seq>>8)*0x9e3779b9u);
    mix^=mix>>16;
    if ((seq&255u)!=(mix&255u)) return 0;
    memset(sky_vprof.delta,0,sizeof sky_vprof.delta);
    sky_vprof.phase=0;
    sky_vprof.wall=sky_perf_clock(CLOCK_MONOTONIC);
    sky_vprof.cpu=sky_perf_clock(CLOCK_THREAD_CPUTIME_ID);
    return sky_vprof.wall && sky_vprof.cpu;
}
static void sky_vprof_mark(void)
{
    if (!sky_vprof.enabled || sky_vprof.phase>=7) return;
    uint64_t cpu=sky_perf_clock(CLOCK_THREAD_CPUTIME_ID);
    uint64_t wall=sky_perf_clock(CLOCK_MONOTONIC);
    if (!cpu || !wall || cpu<sky_vprof.cpu || wall<sky_vprof.wall) {
        sky_vprof_fail("invalid host clock"); return;
    }
    unsigned p=sky_vprof.phase++;
    sky_vprof.delta[2*p]=wall-sky_vprof.wall;
    sky_vprof.delta[2*p+1]=cpu-sky_vprof.cpu;
    sky_vprof.wall=sky_perf_clock(CLOCK_MONOTONIC);
    sky_vprof.cpu=sky_perf_clock(CLOCK_THREAD_CPUTIME_ID);
}
static void sky_vprof_finish(const rsx_vertex_layout_plan* layout,int immediate)
{
    if (!sky_vprof.enabled) return;
    if (sky_vprof.phase!=(immediate?1u:7u)) {
        sky_vprof_fail("unexpected phase count"); return;
    }
    /* 80 u64 fields: timestamp, flags, source refs, output vertices, stride,
     * active/default/unknown counts, seven wall/CPU pairs, format histogram,
     * stable ordinary format histogram, two reserved fields. */
    unsigned flags=immediate?8u:((dc.n_arr?1u:0u)|(dc.n_idx?2u:0u)|(dc.inl_bytes?4u:0u));
    uint64_t row[80]={sky_vprof.wall,flags,dc.n_source_refs,dc.n_verts,
                       layout->stride,layout->count,0,0};
    memcpy(row+8,sky_vprof.delta,sizeof sky_vprof.delta);
    if (!immediate) for (u32 slot=0;slot<layout->count;++slot) {
        u32 attr=layout->attrs[slot];
        const rsx_vertex_fetch_attr* a=&dc.fetch_plan.attr[attr];
        u32 type=a->desc.type,n=a->desc.size;
        if (!type || !n) { ++row[6]; continue; }
        if (type>7 || n>4 || !a->elem_size) { ++row[7]; continue; }
        unsigned bin=(type-1u)*4u+n-1u;
        ++row[22+bin];
        if (a->stable_base && a->stable_last>=a->stable_first &&
            rsx_vertex_freq_plain(a->desc.frequency,(dc.fetch_plan.divider_mask>>attr)&1u))
            ++row[50+bin];
    }
    if (sky_vprof.written>=32000ull || fwrite(row,sizeof row,1,sky_vprof.file)!=1) {
        sky_vprof_fail("trace capped or write failed"); return;
    }
    ++sky_vprof.written;
    if (!(sky_vprof.written&63ull)) fflush(sky_vprof.file);
}
static void sky_vprof_shutdown(void)
{
    if (sky_vprof.file) {
        fclose(sky_vprof.file);
        fprintf(stderr,"[sky-vprof] final records=%llu seen=%llu failed=%d\n",
            (unsigned long long)sky_vprof.written,(unsigned long long)sky_vprof.seen,sky_vprof.failed);
    }
    memset(&sky_vprof,0,sizeof sky_vprof);
    sky_vprof.enabled=-1;
}
#else
#define sky_vprof_begin() 0
#define sky_vprof_mark() ((void)0)
#define sky_vprof_finish(layout,immediate) ((void)0)
#define sky_vprof_shutdown() ((void)0)
#endif
'''

def transform(src):
    anchor="static void dc_fetch(const rsx_vertex_layout_plan* layout, int allow_remap)\n{"
    src=once(src,anchor,HELPER+"\n"+anchor+"\n    const int sky_vp_sample=sky_vprof_begin();")
    # Restrict anchors to dc_fetch body to avoid other fetch_ok branches.
    start=src.index(anchor)
    end=src.index("/* ---- sink",start)
    body=src[start:end]
    body=once(body,"        dc.n_verts = dc.n_immediate;\n        return;",
        "        dc.n_verts = dc.n_immediate;\n        if (sky_vp_sample) { sky_vprof_mark(); sky_vprof_finish(layout,1); }\n        return;")
    body=once(body,"    if (dc.n_idx && dc.fetch_ok) {",
        "    if (sky_vp_sample) sky_vprof_mark();\n    if (dc.n_idx && dc.fetch_ok) {")
    body=once(body,"    if (!dc.fetch_ok) return;\n\n    dc.n_source_refs",
        "    if (!dc.fetch_ok) return;\n    if (sky_vp_sample) sky_vprof_mark();\n\n    dc.n_source_refs")
    body=once(body,"    dc.layout = *layout;",
        "    if (sky_vp_sample) sky_vprof_mark();\n    dc.layout = *layout;")
    body=once(body,"    rsx_vertex_fetch_plan_prepare(&dc.fetch_plan, dc.refs, dc.n_refs);",
        "    if (sky_vp_sample) sky_vprof_mark();\n    rsx_vertex_fetch_plan_prepare(&dc.fetch_plan, dc.refs, dc.n_refs);\n    if (sky_vp_sample) sky_vprof_mark();")
    body=once(body,"    if (!sky_vw_fetch(&dc.fetch_plan, dc.refs, dc.n_refs,",
        "    if (sky_vp_sample) sky_vprof_mark();\n    if (!sky_vw_fetch(&dc.fetch_plan, dc.refs, dc.n_refs,")
    body=once(body,"    dc.n_verts = dc.n_refs;",
        "    dc.n_verts = dc.n_refs;\n    if (sky_vp_sample) { sky_vprof_mark(); sky_vprof_finish(layout,0); }")
    src=src[:start]+body+src[end:]
    src=once(src,"    sky_vw_shutdown();","    sky_vprof_shutdown();\n    sky_vw_shutdown();")
    return src
