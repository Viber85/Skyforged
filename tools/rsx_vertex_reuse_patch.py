"""Opt-in bounded exact CPU vertex reuse, with owned input snapshots."""
import re
from spu_event_patch import once

PROFILE="vertex-reuse-exact-v1"
SOURCE="libs/video/rsx_vertex_compact.c"

HELPER=r'''
#if defined(__GNUC__) || defined(__clang__)
#define SKY_REUSE_COUNT 2048u
#define SKY_REUSE_INPUT (64u*1024u)
#define SKY_REUSE_OUTPUT (256u*1024u)
#define SKY_REUSE_SLOTS 2u
/* No guest pointer is retained. The metadata describes only decoding of
 * the actual referenced range. Zero padding before byte comparisons. */
typedef struct {
    u32 attr,type,size,first,last,stride,elem_size,offset,bytes;
    float defaults[4];
} sky_reuse_attr;
typedef struct {
    u32 count,stride,slots,input_bytes;
    sky_reuse_attr a[RSX_DSP_NUM_VERTEX_ATTR];
} sky_reuse_key;
typedef struct {
    int valid;
    sky_reuse_key key;
    rsx_vertex_ref refs[SKY_REUSE_COUNT];
    u8 input[SKY_REUSE_INPUT],output[SKY_REUSE_OUTPUT];
} sky_reuse_entry;
static _Thread_local sky_reuse_entry* sky_reuse_cache;
static _Thread_local int sky_reuse_enabled=-1;
static _Thread_local unsigned sky_reuse_next;
static _Thread_local unsigned long long sky_reuse_hit,sky_reuse_miss,sky_reuse_bypass,sky_reuse_saved,sky_reuse_checked;
static int sky_reuse_on(void)
{
    if (sky_reuse_enabled<0) {
        const char* opt=getenv("SKY_RSX_VERTEX_REUSE");
        sky_reuse_enabled=opt && !strcmp(opt,"1");
        if (sky_reuse_enabled) fprintf(stderr,"[sky-reuse] enabled=1\n");
    }
    return sky_reuse_enabled;
}
static void sky_reuse_log(void)
{
    unsigned long long calls=sky_reuse_hit+sky_reuse_miss+sky_reuse_bypass;
    if ((calls&4095ull)==1)
        fprintf(stderr,"[sky-reuse] hit=%llu miss=%llu bypass=%llu saved_bytes=%llu checked_bytes=%llu\n",
            sky_reuse_hit,sky_reuse_miss,sky_reuse_bypass,sky_reuse_saved,sky_reuse_checked);
}
static void sky_reuse_clear(void)
{
    free(sky_reuse_cache);
    sky_reuse_cache=NULL;
    sky_reuse_next=0;
}
static int sky_reuse_make_key(const rsx_vertex_fetch_plan* plan,
    const rsx_vertex_ref* refs,u32 count,sky_reuse_key* key,const u8** source)
{
    if (!plan || !refs || count<16u || count>SKY_REUSE_COUNT ||
        plan->inline_data || !plan->layout.count ||
        plan->layout.count>RSX_DSP_NUM_VERTEX_ATTR ||
        plan->layout.stride!=plan->layout.count*16u ||
        (u64)count*plan->layout.stride>SKY_REUSE_OUTPUT)
        return 0;
    memset(key,0,sizeof *key);
    key->count=count; key->stride=plan->layout.stride; key->slots=plan->layout.count;
    u32 lo=UINT_MAX,hi=0;
    for (u32 i=0;i<count;++i) {
        u32 id=(refs[i].vertex_id+refs[i].base_index)&0x000fffffu;
        if (id<lo) lo=id;
        if (id>hi) hi=id;
    }
    if (hi-lo>=count*2u) return 0;
    for (u32 slot=0;slot<key->slots;++slot) {
        sky_reuse_attr* k=&key->a[slot];
        k->attr=plan->layout.attrs[slot];
        if (k->attr>=RSX_DSP_NUM_VERTEX_ATTR) return 0;
        const rsx_vertex_fetch_attr* a=&plan->attr[k->attr];
        k->type=a->desc.type; k->size=a->desc.size;
        if (!k->type || !k->size) {
            memcpy(k->defaults,a->default_value,16);
            source[slot]=NULL;
            continue;
        }
        if (k->type<RSX_VTX_TYPE_SNORM16 || k->type>RSX_VTX_TYPE_UINT8 ||
            k->size>4u || !a->stable_base || a->stable_first>lo ||
            a->stable_last<hi || !a->stride || !a->elem_size ||
            a->elem_size!=rsx_vertex_attrib_size(k->type,k->size) ||
            !rsx_vertex_freq_plain(a->desc.frequency,(plan->divider_mask>>k->attr)&1u))
            return 0;
        u64 bytes=(u64)(hi-lo)*a->stride+a->elem_size;
        if (bytes>SKY_REUSE_INPUT-key->input_bytes) return 0;
        k->first=lo; k->last=hi; k->stride=a->stride; k->elem_size=a->elem_size;
        k->offset=key->input_bytes; k->bytes=(u32)bytes;
        key->input_bytes+=k->bytes;
        source[slot]=a->stable_base+(u64)(lo-a->stable_first)*a->stride;
    }
    return key->input_bytes!=0;
}
/* Returns -1 for original-path fallback. The internal fetch retains every
 * existing SIMD path. A miss converts only owned bytes, ensuring cached
 * output corresponds exactly to the saved source, not a later guest read. */
static int sky_reuse_fetch(const rsx_vertex_fetch_plan* plan,
    const rsx_vertex_ref* refs,u32 count,u8* out)
{
    sky_reuse_key key;
    const u8* source[RSX_DSP_NUM_VERTEX_ATTR];
    if (!out || !sky_reuse_make_key(plan,refs,count,&key,source)) {
        ++sky_reuse_bypass; sky_reuse_log(); return -1;
    }
    if (!sky_reuse_cache) {
        sky_reuse_cache=calloc(SKY_REUSE_SLOTS,sizeof *sky_reuse_cache);
        if (!sky_reuse_cache) {
            ++sky_reuse_bypass; sky_reuse_log(); return -1;
        }
    }
    const size_t ref_bytes=(size_t)count*sizeof(*refs);
    const size_t out_bytes=(size_t)count*key.stride;
    sky_reuse_entry* replace=NULL;
    for (unsigned i=0;i<SKY_REUSE_SLOTS;++i) {
        sky_reuse_entry* e=&sky_reuse_cache[i];
        if (!e->valid || memcmp(&e->key,&key,sizeof key) ||
            memcmp(e->refs,refs,ref_bytes)) continue;
        replace=e;
        int equal=1;
        for (u32 slot=0;slot<key.slots;++slot) {
            const sky_reuse_attr* k=&key.a[slot];
            if (!k->bytes) continue;
            sky_reuse_checked+=k->bytes;
            if (memcmp(e->input+k->offset,source[slot],k->bytes)) { equal=0; break; }
        }
        if (equal) {
            memcpy(out,e->output,out_bytes);
            ++sky_reuse_hit; sky_reuse_saved+=out_bytes; sky_reuse_log();
            return 1;
        }
    }
    if (!replace) replace=&sky_reuse_cache[sky_reuse_next++%SKY_REUSE_SLOTS];
    replace->valid=0;
    rsx_vertex_fetch_plan snapshot=*plan;
    snapshot.guest_ptr=NULL;
    snapshot.guest_user=NULL;
    for (u32 slot=0;slot<key.slots;++slot) {
        const sky_reuse_attr* k=&key.a[slot];
        if (!k->bytes) continue;
        memcpy(replace->input+k->offset,source[slot],k->bytes);
        rsx_vertex_fetch_attr* a=&snapshot.attr[k->attr];
        a->stable_base=replace->input+k->offset;
        a->stable_first=k->first; a->stable_last=k->last;
    }
    ++sky_reuse_miss;
    if (!sky_vertex_fetch_many_internal(&snapshot,refs,count,out)) {
        sky_reuse_log(); return 0;
    }
    replace->key=key;
    memcpy(replace->refs,refs,ref_bytes);
    memcpy(replace->output,out,out_bytes);
    replace->valid=1;
    sky_reuse_log();
    return 1;
}
#endif
int rsx_vertex_fetch_many(const rsx_vertex_fetch_plan* plan,
    const rsx_vertex_ref* refs,u32 count,u8* out)
{
#if defined(__GNUC__) || defined(__clang__)
    if (sky_reuse_on()) {
        int result=sky_reuse_fetch(plan,refs,count,out);
        if (result>=0) return result;
    }
#endif
    return sky_vertex_fetch_many_internal(plan,refs,count,out);
}
'''

def transform(src):
    if "static int sky_remap_on" not in src:
        raise ValueError("Remap overlay required")
    src=once(src,"int rsx_vertex_fetch_many(\n","static int sky_vertex_fetch_many_internal(\n")
    src=once(src,"#undef RSX_FETCH_LOOP\n","#undef RSX_FETCH_LOOP\n"+HELPER)
    return once(src,"void rsx_vertex_remap_destroy(rsx_vertex_remap* remap)\n{",
        """void rsx_vertex_remap_destroy(rsx_vertex_remap* remap)
{
#if defined(__GNUC__) || defined(__clang__)
    sky_reuse_clear();
#endif""")

def summarize(lines):
    enabled=False
    latest={}
    for line in lines:
        if "[sky-reuse] enabled=1" in line:
            enabled=True
        match=re.search(r"\[sky-reuse\] hit=(\d+) miss=(\d+) bypass=(\d+) saved_bytes=(\d+) checked_bytes=(\d+)",line)
        if match:
            latest=dict(zip(("hit","miss","bypass","saved_bytes","checked_bytes"),map(int,match.groups())))
    if not enabled and not latest:
        return {}
    return {"enabled":enabled,"observed":bool(latest),**latest,
            "note":"Last periodic cumulative counters; checked_bytes is requested comparison length, saved_bytes is output reused, not GPU upload avoided."}
