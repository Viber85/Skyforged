"""Counter-only render-pass diagnostics on the synchronous main submission path.

Counts are for submitted main command buffers, not all Vulkan queue work.
A candidate is an adjacent same-framebuffer/pass draw with no counted
intervening transfer or clear. This is NOT a proven legal pass merge.
"""
import re
from spu_event_patch import once

PROFILE="vk-render-pass-count-v2"
SOURCE="libs/video/rsx_vulkan_backend.c"
STATE=r'''
#define SKY_PASS_BINS 8u
static struct {
    FILE* file;
    int enabled,active,failed;
    unsigned long long written;
    uint64_t begins,ends,barriers,broad,other,draws,adjacent,same,changes,interrupted;
    uint64_t dims[SKY_PASS_BINS],dim_counts[SKY_PASS_BINS],overflow;
    VkFramebuffer prev_fb;
    VkRenderPass prev_rp;
    VkImageView prev_depth;
    u32 prev_rt[4],prev_n,prev_w,prev_h,prev_ops;
    uint64_t prev_other;
    unsigned prev_valid;
} sky_pass;
static void sky_pass_fail(const char* why)
{
    if (!sky_pass.failed) fprintf(stderr,"[sky-pass] disabled: %s\n",why);
    sky_pass.failed=1;
    sky_pass.enabled=sky_pass.active=0;
}
static void sky_pass_init(void)
{
    const char* path=getenv("SKY_RENDER_PASS_PATH");
    if (!path || !*path) return;
    if (sky_gpu_env("SKY_VK_BATCH_INFLIGHT") || sky_gpu_env("PS3RECOMP_VK_DIRECT_PRESENT") || sky_gpu_env("PS3RECOMP_RSX_PRESENT_THREAD")) {
        sky_pass_fail("incompatible asynchronous mode"); return;
    }
    sky_pass.file=fopen(path,"wb");
    if (!sky_pass.file) { sky_pass_fail("trace open failed"); return; }
    sky_pass.enabled=1;
    fprintf(stderr,"[sky-pass] enabled counters=2 bins=%u\n",SKY_PASS_BINS);
}
static void sky_pass_barrier(VkCommandBuffer cb,VkPipelineStageFlags src,VkPipelineStageFlags dst)
{
    if (!sky_pass.active || cb!=s_vk.cmd) return;
    ++sky_pass.barriers;
    if ((src&VK_PIPELINE_STAGE_ALL_COMMANDS_BIT) && (dst&VK_PIPELINE_STAGE_ALL_COMMANDS_BIT))
        ++sky_pass.broad;
}
static void sky_pass_other(VkCommandBuffer cb)
{
    if (sky_pass.active && cb==s_vk.cmd) ++sky_pass.other;
}
static void sky_pass_boundary(VkCommandBuffer cb,int begin)
{
    if (!sky_pass.active || cb!=s_vk.cmd) return;
    if (begin) ++sky_pass.begins; else ++sky_pass.ends;
}
'''
HELPER=r'''
static void sky_pass_begin(void)
{
    if (!sky_pass.enabled) return;
    sky_pass.active=1;
    sky_pass.begins=sky_pass.ends=sky_pass.barriers=sky_pass.broad=sky_pass.other=0;
    sky_pass.draws=sky_pass.adjacent=sky_pass.same=sky_pass.changes=sky_pass.interrupted=0;
    sky_pass.overflow=0;
    memset(sky_pass.dims,0,sizeof sky_pass.dims);
    memset(sky_pass.dim_counts,0,sizeof sky_pass.dim_counts);
    sky_pass.prev_valid=0;
}
static void sky_pass_draw(VkFramebuffer fb,VkRenderPass rp,VkImageView depth,
                          const u32* rt,u32 n,u32 w,u32 h,u32 ops,int batched)
{
    if (!sky_pass.active) return;
    int same=0,adjacent=0;
    if (sky_pass.prev_valid) {
        same=fb==sky_pass.prev_fb && rp==sky_pass.prev_rp && depth==sky_pass.prev_depth &&
             n==sky_pass.prev_n && w==sky_pass.prev_w && h==sky_pass.prev_h &&
             n<=4 && !memcmp(rt,sky_pass.prev_rt,n*sizeof(u32));
        adjacent=batched && ops==sky_pass.prev_ops+1u && sky_pass.other==sky_pass.prev_other;
        ++sky_pass.adjacent;
        if (!same) ++sky_pass.changes;
        else if (adjacent) ++sky_pass.same;
        else ++sky_pass.interrupted;
    }
    ++sky_pass.draws;
    uint64_t key=((uint64_t)n<<56)|((uint64_t)(w&0xffffffu)<<24)|(h&0xffffffu);
    unsigned b=0;
    for (;b<SKY_PASS_BINS;++b) {
        if (!sky_pass.dim_counts[b] || sky_pass.dims[b]==key) {
            sky_pass.dims[b]=key;
            ++sky_pass.dim_counts[b];
            break;
        }
    }
    if (b==SKY_PASS_BINS) ++sky_pass.overflow;
    sky_pass.prev_fb=fb; sky_pass.prev_rp=rp; sky_pass.prev_depth=depth;
    sky_pass.prev_n=n; sky_pass.prev_w=w; sky_pass.prev_h=h;
    if (n<=4) memcpy(sky_pass.prev_rt,rt,n*sizeof(u32));
    sky_pass.prev_ops=ops;
    sky_pass.prev_other=sky_pass.other;
    sky_pass.prev_valid=n<=4;
}
static void sky_pass_complete(VkResult status)
{
    if (!sky_pass.active) return;
    sky_pass.active=0;
    if (status!=VK_SUCCESS) { sky_pass_fail("existing fence failed"); return; }
    /* 32 u64 words, capped at 16 MiB. No Vulkan handles or guest addresses. */
    uint64_t row[32]={sky_gpu_clock(),sky_pass.draws,sky_pass.begins,sky_pass.ends,
        sky_pass.barriers,sky_pass.broad,sky_pass.other,sky_pass.adjacent,sky_pass.same,
        sky_pass.changes,sky_pass.interrupted,0,0,sky_pass.overflow,0,0};
    for (unsigned i=0;i<SKY_PASS_BINS;++i) {
        row[16+2*i]=sky_pass.dims[i]; row[17+2*i]=sky_pass.dim_counts[i];
    }
    if (sky_pass.written>=65536ull || fwrite(row,sizeof row,1,sky_pass.file)!=1) {
        sky_pass_fail("trace capped or write failed"); return;
    }
    ++sky_pass.written;
    if (!(sky_pass.written&63ull)) fflush(sky_pass.file);
}
static void sky_pass_shutdown(void)
{
    if (sky_pass.file) {
        fclose(sky_pass.file);
        fprintf(stderr,"[sky-pass] final records=%llu failed=%d\n",sky_pass.written,sky_pass.failed);
    }
    memset(&sky_pass,0,sizeof sky_pass);
}
'''

def transform(src):
    # Explicit, adjacent counter hooks only. No replacement of Vulkan
    # function pointers, no macros, no added Vulkan commands or queries.
    # Require simple standalone calls; leave original arguments untouched.
    rules={
        "pvkCmdPipelineBarrier": (r"([A-Za-z_][A-Za-z_0-9.]*)\s*,\s*([A-Za-z_][A-Za-z_0-9]*)\s*,\s*([A-Za-z_][A-Za-z_0-9]*)\s*,", "sky_pass_barrier({0},{1},{2});"),
        "pvkCmdBeginRenderPass": (r"([A-Za-z_][A-Za-z_0-9.]*)\s*,", "sky_pass_boundary({0},1);"),
        "pvkCmdEndRenderPass": (r"([A-Za-z_][A-Za-z_0-9.]*)\s*\)", "sky_pass_boundary({0},0);"),
    }
    for name in ("ClearColorImage","ClearDepthStencilImage","CopyImageToBuffer","CopyBufferToImage","CopyImage","BlitImage"):
        rules["pvkCmd"+name]=(r"([A-Za-z_][A-Za-z_0-9.]*)\s*,","sky_pass_other({0});")
    for name,(args,hook) in rules.items():
        pattern=re.compile(r"(?m)^([ \t]+)"+name+r"\("+args)
        expected=len(re.findall(r"\b"+name+r"\(",src))
        def add(m):
            return m[1]+ "if (sky_pass.active) "+hook.format(*m.groups()[1:])+"\n"+m[0]
        src,count=pattern.subn(add,src)
        if not count or count!=expected:
            raise ValueError(f"Unexpected render pass counter sites: {name} ({count}/{expected})")
    # Helpers need the existing clock/env helpers, but their declaration
    # precedes the first observed call.
    anchor="static void vk_cmd_after_everything(VkCommandBuffer cb)\n{"
    # sky_gpu_env is defined below this position in the timestamp overlay.
    src=once(src,anchor,"static int sky_gpu_env(const char* key);\n"+STATE+"\n"+anchor)
    anchor="static int vk_begin(enum sky_flush_reason reason)\n{"
    src=once(src,anchor,HELPER+"\n"+anchor)
    src=once(src,"    sky_gpu_begin(SKY_GPU_MAIN,s_vk.cmd,100u+(unsigned)reason);",
        "    sky_gpu_begin(SKY_GPU_MAIN,s_vk.cmd,100u+(unsigned)reason);\n    if (sky_pass.enabled) sky_pass_begin();")
    src=once(src,"    sky_gpu_complete(SKY_GPU_MAIN,sky_gpu_rc);",
        "    sky_gpu_complete(SKY_GPU_MAIN,sky_gpu_rc);\n    if (sky_pass.active) sky_pass_complete(sky_gpu_rc);")
    src=once(src,"    /* Everything submitted before is complete (each submission is waited",
        "    if (sky_pass.active) sky_pass_draw(fb,rp,dview,s_eng_bound.rt,n,w,h,s_eb_pending,batched);\n"
        "    /* Everything submitted before is complete (each submission is waited")
    src=once(src,"    sky_gpu_init();","    sky_pass_init();\n    sky_gpu_init();")
    src=once(src,"        sky_gpu_shutdown();","        sky_pass_shutdown();\n        sky_gpu_shutdown();")
    return src
