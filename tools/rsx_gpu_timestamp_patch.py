"""Sample GPU timestamp spans on existing synchronous Vulkan submissions.

No additional fence waits, no query WAIT flag, no query use in async modes.
Three separate pairs of queries are owned by the existing command-buffer paths.
"""
from spu_event_patch import once

PROFILE="vk-sync-timestamp-v1"
SOURCE="libs/video/rsx_vulkan_backend.c"
HELPER=r'''
enum { SKY_GPU_MAIN, SKY_GPU_READBACK, SKY_GPU_WINDOW, SKY_GPU_LANES };
static struct {
    VkQueryPool pool;
    PFN_vkDestroyQueryPool destroy;
    PFN_vkCmdResetQueryPool reset;
    PFN_vkCmdWriteTimestamp stamp;
    PFN_vkGetQueryPoolResults read;
    FILE* file;
    unsigned bits, enabled, failed;
    double period;
    unsigned long long written;
    struct {
        unsigned long long seen;
        unsigned active,tag,ops,draws;
        uint64_t submit,wait;
    } lane[SKY_GPU_LANES];
} sky_gpu;
static uint64_t sky_gpu_clock(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC,&ts)) return 0;
    return (uint64_t)ts.tv_sec*1000000000ull+(uint64_t)ts.tv_nsec;
}
static void sky_gpu_fail(const char* why)
{
    if (!sky_gpu.failed) fprintf(stderr,"[sky-gpu-time] disabled: %s\n",why);
    sky_gpu.failed=1;
    sky_gpu.enabled=0;
}
static int sky_gpu_env(const char* key)
{
    const char* e=getenv(key);
    return e && !strcmp(e,"1");
}
static void sky_gpu_init(void)
{
    const char* path=getenv("SKY_GPU_TIMESTAMP_PATH");
    if (!path || !*path) return;
    if (sky_gpu_env("SKY_VK_BATCH_INFLIGHT") ||
        sky_gpu_env("PS3RECOMP_VK_DIRECT_PRESENT") ||
        sky_gpu_env("PS3RECOMP_RSX_PRESENT_THREAD")) {
        sky_gpu_fail("incompatible asynchronous presentation"); return;
    }
    u32 count=0;
    VkQueueFamilyProperties queues[64];
    VkPhysicalDeviceProperties props;
    pvkGetPhysicalDeviceQueueFamilyProperties(s_vk.phys,&count,NULL);
    if (!count || count>64 || s_vk.queue_family>=count) {
        sky_gpu_fail("invalid queue family"); return;
    }
    pvkGetPhysicalDeviceQueueFamilyProperties(s_vk.phys,&count,queues);
    pvkGetPhysicalDeviceProperties(s_vk.phys,&props);
    sky_gpu.bits=queues[s_vk.queue_family].timestampValidBits;
    sky_gpu.period=props.limits.timestampPeriod;
    if (!sky_gpu.bits || sky_gpu.bits>64 || !(sky_gpu.period>0.0)) {
        sky_gpu_fail("timestamps unsupported"); return;
    }
    PFN_vkCreateQueryPool create=(PFN_vkCreateQueryPool)pvkGetDeviceProcAddr(s_vk.device,"vkCreateQueryPool");
    sky_gpu.destroy=(PFN_vkDestroyQueryPool)pvkGetDeviceProcAddr(s_vk.device,"vkDestroyQueryPool");
    sky_gpu.reset=(PFN_vkCmdResetQueryPool)pvkGetDeviceProcAddr(s_vk.device,"vkCmdResetQueryPool");
    sky_gpu.stamp=(PFN_vkCmdWriteTimestamp)pvkGetDeviceProcAddr(s_vk.device,"vkCmdWriteTimestamp");
    sky_gpu.read=(PFN_vkGetQueryPoolResults)pvkGetDeviceProcAddr(s_vk.device,"vkGetQueryPoolResults");
    if (!create || !sky_gpu.destroy || !sky_gpu.reset || !sky_gpu.stamp || !sky_gpu.read) {
        sky_gpu_fail("query functions unavailable"); return;
    }
    VkQueryPoolCreateInfo ci={.sType=VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO,
        .queryType=VK_QUERY_TYPE_TIMESTAMP,.queryCount=2*SKY_GPU_LANES};
    if (create(s_vk.device,&ci,NULL,&sky_gpu.pool)!=VK_SUCCESS) {
        sky_gpu_fail("query pool allocation failed"); return;
    }
    sky_gpu.file=fopen(path,"wb");
    if (!sky_gpu.file) { sky_gpu_fail("trace open failed"); return; }
    sky_gpu.enabled=1;
    fprintf(stderr,"[sky-gpu-time] enabled bits=%u period_ns=%.9g sample=8\n",sky_gpu.bits,sky_gpu.period);
}
static void sky_gpu_begin(unsigned lane,VkCommandBuffer cb,unsigned tag)
{
    if (!sky_gpu.enabled) return;
    /* Each lane is reused only after its existing fence has completed.
     * Sample one of every eight recordings, with a different phase each
     * block to avoid always measuring the same repeated batch pattern. */
    unsigned long long seq=sky_gpu.lane[lane].seen++;
    unsigned sample=(unsigned)((seq>>3)*0x9e3779b9u);
    sample^=sample>>16;
    sky_gpu.lane[lane].active=((seq&7u)==(sample&7u));
    sky_gpu.lane[lane].tag=tag;
    sky_gpu.lane[lane].ops=sky_gpu.lane[lane].draws=0;
    sky_gpu.lane[lane].submit=sky_gpu.lane[lane].wait=0;
    if (!sky_gpu.lane[lane].active) return;
    sky_gpu.reset(cb,sky_gpu.pool,2*lane,2);
    sky_gpu.stamp(cb,VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT,sky_gpu.pool,2*lane);
}
static void sky_gpu_tag(unsigned lane,unsigned tag,unsigned ops,unsigned draws)
{
    if (!sky_gpu.enabled || !sky_gpu.lane[lane].active) return;
    sky_gpu.lane[lane].tag=tag;
    sky_gpu.lane[lane].ops=ops;
    sky_gpu.lane[lane].draws=draws;
}
static void sky_gpu_end(unsigned lane,VkCommandBuffer cb)
{
    if (sky_gpu.enabled && sky_gpu.lane[lane].active)
        sky_gpu.stamp(cb,VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT,sky_gpu.pool,2*lane+1);
}
static void sky_gpu_submit(unsigned lane)
{
    if (sky_gpu.enabled && sky_gpu.lane[lane].active)
        sky_gpu.lane[lane].submit=sky_gpu_clock();
}
static void sky_gpu_wait(unsigned lane)
{
    if (sky_gpu.enabled && sky_gpu.lane[lane].active)
        sky_gpu.lane[lane].wait=sky_gpu_clock();
}
static void sky_gpu_complete(unsigned lane,VkResult status)
{
    if (!sky_gpu.enabled) return;
    if (status!=VK_SUCCESS) { sky_gpu_fail("existing fence wait failed"); return; }
    if (!sky_gpu.lane[lane].active) return;
    sky_gpu.lane[lane].active=0;
    uint64_t end=sky_gpu_clock(),q[2];
    /* The existing fence succeeded. No VK_QUERY_RESULT_WAIT_BIT. */
    VkResult r=sky_gpu.read(s_vk.device,sky_gpu.pool,2*lane,2,sizeof q,q,sizeof(uint64_t),VK_QUERY_RESULT_64_BIT);
    if (r!=VK_SUCCESS) { sky_gpu_fail("query unavailable after fence"); return; }
    uint64_t ticks=q[1]-q[0];
    if (sky_gpu.bits<64) ticks&=(1ull<<sky_gpu.bits)-1ull;
    double ns=(double)ticks*sky_gpu.period;
    uint64_t submit=sky_gpu.lane[lane].submit,wait=sky_gpu.lane[lane].wait;
    if (!(ns>=0.0 && ns<60000000000.0) || !submit || wait<submit || end<wait) {
        sky_gpu_fail("invalid timestamp or host clock"); return;
    }
    /* Completion monotonic ns, category, GPU span ns, host submit wall ns,
     * existing fence wait wall ns, batch operations, batch draws. */
    uint64_t row[7]={end,sky_gpu.lane[lane].tag,(uint64_t)(ns+0.5),
        wait-submit,end-wait,sky_gpu.lane[lane].ops,sky_gpu.lane[lane].draws};
    if (sky_gpu.written>=262144ull ||
        fwrite(row,sizeof row,1,sky_gpu.file)!=1) {
        sky_gpu_fail("trace capped or write failed"); return;
    }
    ++sky_gpu.written;
    if (!(sky_gpu.written&63ull)) fflush(sky_gpu.file);
}
static void sky_gpu_shutdown(void)
{
    /* Called only after original device-idle teardown barrier. */
    if (sky_gpu.file) {
        fclose(sky_gpu.file);
        fprintf(stderr,"[sky-gpu-time] final records=%llu failed=%u\n",sky_gpu.written,sky_gpu.failed);
    }
    if (sky_gpu.pool) sky_gpu.destroy(s_vk.device,sky_gpu.pool,NULL);
    memset(&sky_gpu,0,sizeof sky_gpu);
}
'''

def transform(src):
    # Existing flush-reason enum is declared earlier in the composed source.
    anchor="static int vk_begin(enum sky_flush_reason reason)\n{"
    src=once(src,anchor,HELPER+"\n"+anchor)
    src=once(src,'    VK_CHECK(pvkBeginCommandBuffer(s_vk.cmd, &bi), "vkBeginCommandBuffer");',
        '    VK_CHECK(pvkBeginCommandBuffer(s_vk.cmd, &bi), "vkBeginCommandBuffer");\n'
        '    sky_gpu_begin(SKY_GPU_MAIN,s_vk.cmd,100u+(unsigned)reason);')
    src=once(src,'    VK_CHECK(pvkEndCommandBuffer(s_vk.cmd), "vkEndCommandBuffer");',
        '    sky_gpu_end(SKY_GPU_MAIN,s_vk.cmd);\n'
        '    VK_CHECK(pvkEndCommandBuffer(s_vk.cmd), "vkEndCommandBuffer");')
    src=once(src,'    VK_CHECK(vk_queue_submit(&si, s_vk.fence), "vkQueueSubmit");',
        '    sky_gpu_submit(SKY_GPU_MAIN);\n'
        '    VK_CHECK(vk_queue_submit(&si, s_vk.fence), "vkQueueSubmit");\n'
        '    sky_gpu_wait(SKY_GPU_MAIN);')
    src=once(src,'VK_CHECK(pvkWaitForFences(s_vk.device, 1, &s_vk.fence, VK_TRUE, UINT64_MAX), "vkWaitForFences");',
        'VkResult sky_gpu_rc=pvkWaitForFences(s_vk.device,1,&s_vk.fence,VK_TRUE,UINT64_MAX);\n'
        '    sky_gpu_complete(SKY_GPU_MAIN,sky_gpu_rc);\n'
        '    VK_CHECK(sky_gpu_rc,"vkWaitForFences");')
    # Preserve the existing batch statistics and distinguish flush reason
    # from one-shot command-buffer begin reason.
    src=once(src,'    const unsigned ops=s_eb_pending;',
        '    const unsigned ops=s_eb_pending;\n'
        '    sky_gpu_tag(SKY_GPU_MAIN,(unsigned)reason,ops,(unsigned)(s_eb.draws-sky_flush_last_draws));')
    # Ordinary present copy + readback.
    src=once(src,'    vk_cmd_after_everything(cb);\n    return cb;',
        '    if (!vk_present_direct_wanted()) sky_gpu_begin(SKY_GPU_READBACK,cb,200u);\n'
        '    vk_cmd_after_everything(cb);\n    return cb;')
    src=once(src,'    if (pvkEndCommandBuffer(cb) != VK_SUCCESS) { VK_LOG("vkEndCommandBuffer (present) failed\\n"); return; }',
        '    sky_gpu_end(SKY_GPU_READBACK,cb);\n'
        '    if (pvkEndCommandBuffer(cb) != VK_SUCCESS) { VK_LOG("vkEndCommandBuffer (present) failed\\n"); return; }')
    src=once(src,'    if (vk_queue_submit(&si, s_vk.present_fence) != VK_SUCCESS) {',
        '    sky_gpu_submit(SKY_GPU_READBACK);\n'
        '    if (vk_queue_submit(&si, s_vk.present_fence) != VK_SUCCESS) {')
    src=once(src,'    if (!s_vk.present_inflight) return;\n    pvkWaitForFences(s_vk.device, 1, &s_vk.present_fence, VK_TRUE, UINT64_MAX);',
        '    if (!s_vk.present_inflight) return;\n'
        '    sky_gpu_wait(SKY_GPU_READBACK);\n'
        '    VkResult sky_gpu_rc=pvkWaitForFences(s_vk.device,1,&s_vk.present_fence,VK_TRUE,UINT64_MAX);\n'
        '    sky_gpu_complete(SKY_GPU_READBACK,sky_gpu_rc);')
    # Window blit, on its own already-waited submission.
    src=once(src,'    vk_record_window_blit(cb, idx);\n    if (pvkEndCommandBuffer(cb)',
        '    sky_gpu_begin(SKY_GPU_WINDOW,cb,201u);\n'
        '    vk_record_window_blit(cb, idx);\n'
        '    sky_gpu_end(SKY_GPU_WINDOW,cb);\n    if (pvkEndCommandBuffer(cb)')
    src=once(src,'    if (vk_queue_submit(&si, s_vk.window_fence) != VK_SUCCESS) {',
        '    sky_gpu_submit(SKY_GPU_WINDOW);\n'
        '    if (vk_queue_submit(&si, s_vk.window_fence) != VK_SUCCESS) {')
    src=once(src,'    pvkWaitForFences(s_vk.device, 1, &s_vk.window_fence, VK_TRUE, UINT64_MAX);',
        '    sky_gpu_wait(SKY_GPU_WINDOW);\n'
        '    VkResult sky_gpu_rc=pvkWaitForFences(s_vk.device,1,&s_vk.window_fence,VK_TRUE,UINT64_MAX);\n'
        '    sky_gpu_complete(SKY_GPU_WINDOW,sky_gpu_rc);')
    src=once(src,'    pvkGetDeviceQueue(s_vk.device, s_vk.queue_family, 0, &s_vk.queue);',
        '    pvkGetDeviceQueue(s_vk.device, s_vk.queue_family, 0, &s_vk.queue);\n    sky_gpu_init();')
    # Color retirement already inserts sky_retire_drain between device idle
    # and guest shutdown. Match the composed overlay, not the original SDK.
    src=once(src,'        vk_device_idle();\n        sky_retire_drain();\n        vk_guest_shutdown();',
        '        vk_device_idle();\n        sky_gpu_shutdown();\n        sky_retire_drain();\n        vk_guest_shutdown();')
    return src
