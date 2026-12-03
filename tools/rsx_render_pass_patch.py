"""Read-only render-pass diagnostics on the synchronous timestamp path.

Counts are for submitted main command buffers, not all Vulkan queue work.
A candidate is an adjacent same-framebuffer/pass draw with no counted
intervening transfer or clear. This is NOT a proven legal pass merge.
"""
from spu_event_patch import once

PROFILE="vk-render-pass-observe-v1"
SOURCE="libs/video/rsx_vulkan_backend.c"
STATE=r'''
#define SKY_PASS_BINS 8u
#define SKY_PASS_GROUP 8u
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
    unsigned prev_valid,group_state,group_draws;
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
    sky_pass.file=fopen(path,"wb");
    if (!sky_pass.file) { sky_pass_fail("trace open failed"); return; }
    sky_pass.enabled=1;
    fprintf(stderr,"[sky-pass] enabled group=%u bins=%u\n",SKY_PASS_GROUP,SKY_PASS_BINS);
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
#define pvkCmdPipelineBarrier(cb,src,dst,...) \
    (sky_pass_barrier((cb),(src),(dst)),(pvkCmdPipelineBarrier)((cb),(src),(dst),__VA_ARGS__))
#define pvkCmdBeginRenderPass(cb,...) \
    (sky_pass_boundary((cb),1),(pvkCmdBeginRenderPass)((cb),__VA_ARGS__))
#define pvkCmdEndRenderPass(cb) \
    (sky_pass_boundary((cb),0),(pvkCmdEndRenderPass)((cb)))
#define SKY_PASS_OTHER(name,cb,...) (sky_pass_other((cb)),(name)((cb),__VA_ARGS__))
#define pvkCmdClearColorImage(cb,...) SKY_PASS_OTHER(pvkCmdClearColorImage,cb,__VA_ARGS__)
#define pvkCmdClearDepthStencilImage(cb,...) SKY_PASS_OTHER(pvkCmdClearDepthStencilImage,cb,__VA_ARGS__)
#define pvkCmdCopyImageToBuffer(cb,...) SKY_PASS_OTHER(pvkCmdCopyImageToBuffer,cb,__VA_ARGS__)
#define pvkCmdCopyBufferToImage(cb,...) SKY_PASS_OTHER(pvkCmdCopyBufferToImage,cb,__VA_ARGS__)
#define pvkCmdCopyImage(cb,...) SKY_PASS_OTHER(pvkCmdCopyImage,cb,__VA_ARGS__)
#define pvkCmdBlitImage(cb,...) SKY_PASS_OTHER(pvkCmdBlitImage,cb,__VA_ARGS__)
'''
HELPER=r'''
static void sky_pass_begin(VkCommandBuffer cb)
{
    if (!sky_pass.enabled || !sky_gpu.enabled) return;
    sky_pass.active=1;
    sky_pass.begins=sky_pass.ends=sky_pass.barriers=sky_pass.broad=sky_pass.other=0;
    sky_pass.draws=sky_pass.adjacent=sky_pass.same=sky_pass.changes=sky_pass.interrupted=0;
    sky_pass.overflow=0;
    memset(sky_pass.dims,0,sizeof sky_pass.dims);
    memset(sky_pass.dim_counts,0,sizeof sky_pass.dim_counts);
    sky_pass.prev_valid=sky_pass.group_state=sky_pass.group_draws=0;
    if (sky_gpu.lane[SKY_GPU_MAIN].active)
        sky_gpu.reset(cb,sky_gpu.pool,2*SKY_GPU_LANES,2);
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
    if (sky_gpu.lane[SKY_GPU_MAIN].active && !sky_pass.group_state && batched) {
        sky_pass.group_state=1;
        sky_pass.group_draws=1;
        sky_gpu.stamp(s_vk.cmd,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,sky_gpu.pool,2*SKY_GPU_LANES);
    } else if (sky_pass.group_state==1) {
        if (!same || !adjacent) sky_pass.group_state=3;
        else ++sky_pass.group_draws;
    }
    sky_pass.prev_fb=fb; sky_pass.prev_rp=rp; sky_pass.prev_depth=depth;
    sky_pass.prev_n=n; sky_pass.prev_w=w; sky_pass.prev_h=h;
    if (n<=4) memcpy(sky_pass.prev_rt,rt,n*sizeof(u32));
    sky_pass.prev_ops=ops;
    sky_pass.prev_other=sky_pass.other;
    sky_pass.prev_valid=n<=4;
}
static void sky_pass_draw_end(void)
{
    if (sky_pass.active && sky_pass.group_state==1 && sky_pass.group_draws==SKY_PASS_GROUP) {
        sky_gpu.stamp(s_vk.cmd,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,sky_gpu.pool,2*SKY_GPU_LANES+1);
        sky_pass.group_state=2;
    }
}
static void sky_pass_complete(VkResult status)
{
    if (!sky_pass.active) return;
    sky_pass.active=0;
    if (status!=VK_SUCCESS || !sky_gpu.enabled) { sky_pass_fail("GPU/fence failure"); return; }
    uint64_t group_ns=0;
    unsigned group_valid=sky_pass.group_state==2;
    if (group_valid) {
        uint64_t q[2];
        VkResult r=sky_gpu.read(s_vk.device,sky_gpu.pool,2*SKY_GPU_LANES,2,
                                sizeof q,q,sizeof(uint64_t),VK_QUERY_RESULT_64_BIT);
        if (r!=VK_SUCCESS) { sky_pass_fail("group query unavailable after fence"); return; }
        uint64_t ticks=q[1]-q[0];
        if (sky_gpu.bits<64) ticks&=(1ull<<sky_gpu.bits)-1ull;
        double ns=(double)ticks*sky_gpu.period;
        if (!(ns>=0.0 && ns<60000000000.0)) { sky_pass_fail("invalid group timestamp"); return; }
        group_ns=(uint64_t)(ns+0.5);
    }
    /* 32 u64 words, capped at 16 MiB. No Vulkan handles or guest addresses. */
    uint64_t row[32]={sky_gpu_clock(),sky_pass.draws,sky_pass.begins,sky_pass.ends,
        sky_pass.barriers,sky_pass.broad,sky_pass.other,sky_pass.adjacent,sky_pass.same,
        sky_pass.changes,sky_pass.interrupted,group_valid,group_ns,sky_pass.overflow,
        sky_pass.group_state==3,0};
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
    # Macros wrap existing command calls only, not Vulkan function loading.
    anchor="static void vk_cmd_after_everything(VkCommandBuffer cb)\n{"
    src=once(src,anchor,STATE+"\n"+anchor)
    src=once(src,".queryType=VK_QUERY_TYPE_TIMESTAMP,.queryCount=2*SKY_GPU_LANES};",
        ".queryType=VK_QUERY_TYPE_TIMESTAMP,.queryCount=2*SKY_GPU_LANES+(sky_pass.enabled?2u:0u)};")
    anchor="static int vk_begin(enum sky_flush_reason reason)\n{"
    src=once(src,anchor,HELPER+"\n"+anchor)
    src=once(src,"    sky_gpu_begin(SKY_GPU_MAIN,s_vk.cmd,100u+(unsigned)reason);",
        "    sky_gpu_begin(SKY_GPU_MAIN,s_vk.cmd,100u+(unsigned)reason);\n    sky_pass_begin(s_vk.cmd);")
    src=once(src,"    sky_gpu_complete(SKY_GPU_MAIN,sky_gpu_rc);",
        "    sky_pass_complete(sky_gpu_rc);\n    sky_gpu_complete(SKY_GPU_MAIN,sky_gpu_rc);")
    src=once(src,"    /* Everything submitted before is complete (each submission is waited",
        "    sky_pass_draw(fb,rp,dview,s_eng_bound.rt,n,w,h,s_eb_pending,batched);\n"
        "    /* Everything submitted before is complete (each submission is waited")
    src=once(src,"    pvkCmdEndRenderPass(s_vk.cmd);\n    }\n    if (!batched)",
        "    pvkCmdEndRenderPass(s_vk.cmd);\n    sky_pass_draw_end();\n    }\n    if (!batched)")
    src=once(src,"    sky_gpu_init();","    sky_pass_init();\n    sky_gpu_init();")
    src=once(src,"        sky_gpu_shutdown();","        sky_pass_shutdown();\n        sky_gpu_shutdown();")
    return src
