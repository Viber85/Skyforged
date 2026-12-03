"""Conservative batch-local descriptor reuse and engine present classification."""
import re
from spu_event_patch import once

PROFILE="batch-exact-descriptor-v1"
PRESENT_PROFILE="engine-present-origin-v1"
VULKAN="libs/video/rsx_vulkan_backend.c"
ENGINE="libs/video/rsx_draw_engine.c"

# Cache only immutable descriptor sets in the current synchronous batch.
# CPU copies avoid reading write-combined GPU upload memory.
CACHE=r'''
#define SKY_DESC_SLOTS 4u
#define SKY_DESC_BYTES 32768u
static struct sky_desc_entry {
    VkDescriptorSet set;
    VkDescriptorPool pool;
    VkBuffer ubo;
    VkDescriptorSetLayout layout;
    VkDeviceSize vs_size,ps_size;
    VkImageView views[RSX_MAX_TEXTURES];
    VkSampler samplers[RSX_MAX_TEXTURES];
    u8 bytes[SKY_DESC_BYTES];
} sky_desc_entries[SKY_DESC_SLOTS];
static unsigned sky_desc_next;
static unsigned long long sky_desc_hits,sky_desc_misses,sky_desc_bypass;
static int sky_desc_enabled(void)
{
    static int enabled=-1;
    if (enabled<0) enabled=vk_env_on("SKY_VK_DESCRIPTOR_MEMO");
    return enabled && !sky_flight.enabled;
}
static void sky_desc_reset(void)
{
    for (unsigned i=0;i<SKY_DESC_SLOTS;++i)
        sky_desc_entries[i].set=VK_NULL_HANDLE;
    sky_desc_next=0;
}
static void sky_desc_report(int final)
{
    if (sky_desc_enabled())
        fprintf(stderr,"[sky-descriptor-memo] hits=%llu misses=%llu bypass=%llu final=%d\n",
            sky_desc_hits,sky_desc_misses,sky_desc_bypass,final);
}
static void sky_desc_note(int hit)
{
    if (hit) ++sky_desc_hits; else ++sky_desc_misses;
    if (sky_desc_hits+sky_desc_misses==1 || !((sky_desc_hits+sky_desc_misses)&65535ull))
        sky_desc_report(0);
}
static struct sky_desc_entry* sky_desc_find(VkDescriptorSetLayout layout,
    const VkDescriptorBufferInfo bi[2],const VkDescriptorImageInfo* ii,
    const VkDescriptorImageInfo* si,const u8* cpu)
{
    for (unsigned j=0;j<SKY_DESC_SLOTS;++j) {
        struct sky_desc_entry* e=&sky_desc_entries[j];
        if (!e->set || e->pool!=s_eb.pool || e->ubo!=bi[0].buffer ||
            e->layout!=layout || e->vs_size!=bi[0].range || e->ps_size!=bi[1].range)
            continue;
        unsigned u=0;
        for (;u<RSX_MAX_TEXTURES;++u)
            if (e->views[u]!=ii[u].imageView || e->samplers[u]!=si[u].sampler) break;
        if (u==RSX_MAX_TEXTURES &&
            !memcmp(e->bytes,cpu,(size_t)e->vs_size) &&
            !memcmp(e->bytes+e->vs_size,cpu+s_g.ps_off,(size_t)e->ps_size))
            return e;
    }
    return NULL;
}
static void sky_desc_store(VkDescriptorSet set,VkDescriptorSetLayout layout,
    const VkDescriptorBufferInfo bi[2],const VkDescriptorImageInfo* ii,
    const VkDescriptorImageInfo* si,const u8* cpu)
{
    struct sky_desc_entry* e=&sky_desc_entries[sky_desc_next++%SKY_DESC_SLOTS];
    e->pool=s_eb.pool; e->ubo=bi[0].buffer; e->layout=layout;
    e->vs_size=bi[0].range; e->ps_size=bi[1].range;
    for (unsigned u=0;u<RSX_MAX_TEXTURES;++u) {
        e->views[u]=ii[u].imageView; e->samplers[u]=si[u].sampler;
    }
    memcpy(e->bytes,cpu,(size_t)e->vs_size);
    memcpy(e->bytes+e->vs_size,cpu+s_g.ps_off,(size_t)e->ps_size);
    e->set=set;
}
'''

def transform_vulkan(src):
    # Forward declaration for release and flush paths preceding the cache.
    src=once(src,"static void sky_flight_wait(void);",
        "static void sky_flight_wait(void);\nstatic void sky_desc_reset(void);")
    # Cache references must never survive a pool reset, resource release,
    # bank swap, or shutdown. No new resource lifetime decisions.
    src=once(src,"static void vk_eng_flush(enum sky_flush_reason reason)\n{",
        "static void vk_eng_flush(enum sky_flush_reason reason)\n{\n    sky_desc_reset();")
    src=once(src,"static void vk_eng_release(void* user, u32 handle)\n{\n    (void)user;",
        "static void vk_eng_release(void* user, u32 handle)\n{\n    (void)user;\n    sky_desc_reset();")
    src=once(src,"    sky_flight_release();\n    sky_flush_report(1);",
        "    sky_desc_report(1);\n    sky_desc_reset();\n    sky_flight_release();\n    sky_flush_report(1);")
    # Helpers need the batch and flight state and sampler/UBO declarations.
    anchor="static int vk_eb_on(void)\n{"
    src=once(src,anchor,CACHE+"\n"+anchor)
    src=once(src,"static void sky_desc_reset(void);",
        "static void sky_desc_reset(void);\nstatic void sky_desc_report(int final);")
    sig="VkBuffer ubo, VkDeviceSize vs_off, VkDeviceSize ps_off)"
    if src.count(sig)!=2: raise ValueError("Unexpected descriptor signature")
    src=src.replace(sig,"VkBuffer ubo, VkDeviceSize vs_off, VkDeviceSize ps_off, int memo)")
    src=once(src,"return vk_eng_write_descriptors_to(P, set, s_g.ubo.buf, 0, s_g.ps_off);",
        "return vk_eng_write_descriptors_to(P, set, s_g.ubo.buf, 0, s_g.ps_off, 0);")
    src=once(src,"    if (!set) return VK_NULL_HANDLE;\n    const VkImageView dummy_cube",
        "    if (!set && !memo) return VK_NULL_HANDLE;\n    const VkImageView dummy_cube")
    anchor="    VkWriteDescriptorSet w[3 + RSX_MAX_TEXTURES];"
    src=once(src,anchor,r'''    const u8* cpu=NULL;
    VkDescriptorSetLayout memo_layout=VK_NULL_HANDLE;
    int eligible=0;
    if (memo) {
        if (!sky_desc_enabled() || ubo!=s_eb.ub.buf || !s_eb.pool || !(cpu=vk_eng_ucpu()))
            return VK_NULL_HANDLE;
        memo_layout=split?s_e2.split_layout:s_g.set_layout;
        eligible=bi[0].range+bi[1].range<=SKY_DESC_BYTES;
        if (eligible) {
            struct sky_desc_entry* e=sky_desc_find(memo_layout,bi,ii,si,cpu);
            if (e) { sky_desc_note(1); return e->set; }
            sky_desc_note(0);
        } else ++sky_desc_bypass;
        VkDescriptorSetAllocateInfo dai={.sType=VK_STRUCTURE_TYPE_DESCRIPTOR_SET_ALLOCATE_INFO,
            .descriptorPool=s_eb.pool,.descriptorSetCount=1,.pSetLayouts=&memo_layout};
        if (s_eb.sets>=VK_EB_MAX_SETS ||
            pvkAllocateDescriptorSets(s_vk.device,&dai,&set)!=VK_SUCCESS)
            return VK_NULL_HANDLE;
        ++s_eb.sets;
        memcpy((u8*)s_eb.ub.ptr+vs_off,cpu,(size_t)bi[0].range);
        memcpy((u8*)s_eb.ub.ptr+ps_off,cpu+s_g.ps_off,(size_t)bi[1].range);
    }
'''+anchor)
    src=once(src,"    pvkUpdateDescriptorSets(s_vk.device, n, w, 0, NULL);\n    return set;",
        "    pvkUpdateDescriptorSets(s_vk.device, n, w, 0, NULL);\n"
        "    if (memo && eligible) sky_desc_store(set,memo_layout,bi,ii,si,cpu);\n    return set;")
    src=once(src,"                VkDescriptorSetLayout lay = P->cube_mask ? s_e2.split_layout : s_g.set_layout;",
        r'''                if (sky_desc_enabled()) {
                    set=vk_eng_write_descriptors_to(P,VK_NULL_HANDLE,s_eb.ub.buf,uvs,ups,1);
                    if (set) {
                        s_eb.vb_head=vh; s_eb.ib_head=ih; s_eb.ub_head=uh;
                        break;
                    }
                } else {
                VkDescriptorSetLayout lay = P->cube_mask ? s_e2.split_layout : s_g.set_layout;''')
    src=once(src,"if (!vk_eng_write_descriptors_to(P, set, s_eb.ub.buf, uvs, ups)) return;\n                    break;\n                }\n                set = VK_NULL_HANDLE;",
        "if (!vk_eng_write_descriptors_to(P, set, s_eb.ub.buf, uvs, ups, 0)) return;\n                    break;\n                }\n                }\n                set = VK_NULL_HANDLE;")
    # A cached entry cannot outlive an aborted first command begin. Clear
    # before later use if the existing path reports failure.
    src=once(src,"        if (!s_eb_pending && vk_begin(SKY_FLUSH_BEGIN_BATCH_DRAW)) return;",
        "        if (!s_eb_pending && vk_begin(SKY_FLUSH_BEGIN_BATCH_DRAW)) { sky_desc_reset(); return; }")
    return src

PRESENT=r'''
/* Host-side observation, not a change to the SDK's presentation policy.
 * Each record: monotonic ns, engine flip serial, origin, surface, draws
 * since last engine present. Only contains timing and counters. */
#ifndef _WIN32
static pthread_once_t sky_pr_once=PTHREAD_ONCE_INIT;
static pthread_mutex_t sky_pr_mu=PTHREAD_MUTEX_INITIALIZER;
static FILE* sky_pr_file;
static unsigned sky_pr_n;
static void sky_pr_open(void)
{
    const char* p=getenv("SKY_BENCH_ENGINE_PRESENT_TRACE");
    if (p && *p) sky_pr_file=fopen(p,"wb");
}
static void sky_pr_note(u32 serial,u32 origin,u32 surface,u32 draws)
{
    pthread_once(&sky_pr_once,sky_pr_open);
    if (!sky_pr_file) return;
    pthread_mutex_lock(&sky_pr_mu);
    if (sky_pr_n<262144u) {
        struct timespec ts;
        if (!clock_gettime(CLOCK_MONOTONIC,&ts)) {
            uint64_t row[3]={(uint64_t)ts.tv_sec*1000000000ull+(uint64_t)ts.tv_nsec,
                ((uint64_t)serial<<32)|origin,((uint64_t)surface<<32)|draws};
            if (fwrite(row,sizeof row,1,sky_pr_file)==1 && !(++sky_pr_n&127u))
                fflush(sky_pr_file);
        }
    }
    pthread_mutex_unlock(&sky_pr_mu);
}
#else
#define sky_pr_note(a,b,c,d) ((void)0)
#endif
'''
def transform_engine(src):
    anchor="static void eng_present(u32 buffer_id)\n{"
    # Apply before profiler inserts its function scope.
    src=once(src,anchor,PRESENT+"\nstatic void eng_present(u32 buffer_id,u32 sky_origin)\n{")
    src=once(src,"    g.be->present(g.be->user, g.surfaces[target].handle);",
        "    sky_pr_note(s_eng_flip_serial,sky_origin,g.surfaces[target].handle,g.guest_draws);\n"
        "    g.be->present(g.be->user, g.surfaces[target].handle);")
    src=once(src,"    s_eng_flip_serial++;\n    eng_present(g.last_flip_buffer);\n    if (eng_single_present())",
        "    s_eng_flip_serial++;\n    eng_present(g.last_flip_buffer,1);\n    if (eng_single_present())")
    src=once(src,"    eng_present(g.last_flip_buffer);\n}\n\nvoid rsx_draw_engine_present_buffer",
        "    eng_present(g.last_flip_buffer,2);\n}\n\nvoid rsx_draw_engine_present_buffer")
    return once(src,"    s_eng_flip_serial++;\n    eng_present(g.last_flip_buffer);\n}",
        "    s_eng_flip_serial++;\n    eng_present(g.last_flip_buffer,3);\n}")

def summarize(lines):
    last={"hits":0,"misses":0,"bypass":0,"final":False}
    for line in lines:
        m=re.search(r"\[sky-descriptor-memo\] hits=(\d+) misses=(\d+) bypass=(\d+) final=([01])",line)
        if m:
            h,n,b,f=map(int,m.groups())
            last={"hits":h,"misses":n,"bypass":b,"final":bool(f)}
    return last
