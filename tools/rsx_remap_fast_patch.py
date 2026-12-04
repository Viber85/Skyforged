"""Opt-in exact first-use remapping for dense single-base vertex references."""
import re
from spu_event_patch import once

PROFILE="vertex-remap-dense-v1"
SOURCE="libs/video/rsx_vertex_compact.c"

HELPER=r'''
#if defined(__GNUC__) || defined(__clang__)
static _Thread_local int sky_remap_enabled=-1;
static _Thread_local unsigned long long sky_remap_identity,sky_remap_dense,sky_remap_hash;
static _Thread_local unsigned long long sky_remap_identity_refs,sky_remap_dense_refs,sky_remap_hash_refs;
static int sky_remap_on(void)
{
    if (sky_remap_enabled<0) {
        const char* opt=getenv("SKY_RSX_REMAP_FAST");
        sky_remap_enabled=opt && !strcmp(opt,"1");
        if (sky_remap_enabled) fprintf(stderr,"[sky-remap] enabled=1\n");
    }
    return sky_remap_enabled;
}
/* Read-only classification before mutating refs. No truncated vertex IDs,
 * wraparound, or collapsing equal effective indices across different bases. */
static int sky_remap_classify(const rsx_vertex_ref* refs,u32 count,u32* first)
{
    if (!count) return 0;
    u32 base=refs[0].base_index,lo=refs[0].vertex_id,hi=lo,prev=lo;
    int increasing=1;
    for (u32 i=1;i<count;++i) {
        if (refs[i].base_index!=base) return 0;
        u32 id=refs[i].vertex_id;
        if (id<=prev) increasing=0;
        if (id<lo) lo=id;
        if (id>hi) hi=id;
        prev=id;
    }
    *first=lo;
    if (increasing) return 1;
    /* Bound direct indexing to 2*count slots, even if an old draw
     * allocated a much larger table. Caller already checked overflow. */
    return hi-lo<count*2u?2:0;
}
static void sky_remap_count(int mode,u32 count)
{
    if (mode==1) { ++sky_remap_identity; sky_remap_identity_refs+=count; }
    else if (mode==2) { ++sky_remap_dense; sky_remap_dense_refs+=count; }
    else { ++sky_remap_hash; sky_remap_hash_refs+=count; }
    unsigned long long calls=sky_remap_identity+sky_remap_dense+sky_remap_hash;
    if ((calls&4095ull)==1)
        fprintf(stderr,"[sky-remap] identity=%llu dense=%llu hash=%llu identity_refs=%llu dense_refs=%llu hash_refs=%llu\n",
            sky_remap_identity,sky_remap_dense,sky_remap_hash,
            sky_remap_identity_refs,sky_remap_dense_refs,sky_remap_hash_refs);
}
/* Uses the existing slot allocation and the freshly advanced generation.
 * Each id has a unique direct slot for this draw, so neither hash nor key
 * comparison is needed. The next draw advances generation as before. */
static u32 sky_remap_dense_build(rsx_vertex_remap* remap,rsx_vertex_ref* refs,u32 count,u32 first)
{
    u32 unique=0;
    for (u32 i=0;i<count;++i) {
        const rsx_vertex_ref ref=refs[i];
        rsx_vertex_remap_slot* slot=&remap->slots[ref.vertex_id-first];
        if (slot->generation!=remap->generation) {
            slot->generation=remap->generation;
            slot->value=unique;
            refs[unique++]=ref;
        }
        remap->occurrence_to_unique[i]=slot->value;
    }
    return unique;
}
#endif
'''

def transform(src):
    if "static u32 sky_packed_prefix" not in src:
        raise ValueError("Packed SIMD overlay required")
    src=once(src,"static u64 rsx_vertex_remap_hash(u64 value)",HELPER+"\nstatic u64 rsx_vertex_remap_hash(u64 value)")
    # Keep upstream overflow rejection, including maximum power-of-two table
    # size, before accepting identity. Original allocation failures still
    # return failure, except a needless hash allocation is intentionally avoided.
    src=once(src,"    if (slot_capacity > remap->slot_capacity) {","""#if defined(__GNUC__) || defined(__clang__)
    const int sky_fast=sky_remap_on();
    u32 sky_first_id=0;
    const int sky_mode=sky_fast && count>=8u?sky_remap_classify(refs,count,&sky_first_id):0;
    if (sky_mode==1) {
        for (u32 i=0;i<count;++i) remap->occurrence_to_unique[i]=i;
        sky_remap_count(1,count);
        return 1;
    }
#endif
    if (slot_capacity > remap->slot_capacity) {""")
    src=once(src,"    u32 unique = 0;\n    const u32 mask = remap->slot_capacity - 1u;","""#if defined(__GNUC__) || defined(__clang__)
    if (sky_mode==2) {
        *unique_count=sky_remap_dense_build(remap,refs,count,sky_first_id);
        sky_remap_count(2,count);
        return 1;
    }
    if (sky_fast) sky_remap_count(0,count);
#endif
    u32 unique = 0;
    const u32 mask = remap->slot_capacity - 1u;""")
    return src

def summarize(lines):
    enabled=False
    latest={}
    for line in lines:
        if "[sky-remap] enabled=1" in line:
            enabled=True
        match=re.search(r"\[sky-remap\] identity=(\d+) dense=(\d+) hash=(\d+) identity_refs=(\d+) dense_refs=(\d+) hash_refs=(\d+)",line)
        if match:
            latest=dict(zip(("identity","dense","hash","identity_refs","dense_refs","hash_refs"),map(int,match.groups())))
    if not enabled and not latest:
        return {}
    return {"enabled":enabled,"observed":bool(latest),**latest,
            "note":"Last periodic cumulative counters, not exact final counts; refs count occurrences before deduplication."}
