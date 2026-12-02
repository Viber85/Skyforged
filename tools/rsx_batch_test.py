"""Controlled Vulkan draw batching experiment using pinned upstream settings."""
import re
ACTIVATION=re.compile(r"draw batching: on \(up to (\d+) draws per submission\)")
COUNTERS=re.compile(r"draw batching: (\d+) draws in (\d+) submissions")

def configure(env, enabled, direct=False, present_thread=False):
    if present_thread and (not enabled or direct):
        raise ValueError('Present thread requires batching without direct present')
    if direct and not enabled:
        raise ValueError('Direct-present experiment requires the batching profile')
    # Isolate batching from other optional renderer optimizations.
    env.update(VK_DRAW_BATCH="1" if enabled else "0",
               VK_DRAW_BATCH_MAX="512",
               PS3RECOMP_VK_DIRECT_PRESENT="1" if direct else "0",
               PS3RECOMP_RSX_PRESENT_THREAD="1" if present_thread else "0",
               PS3RECOMP_RSX_PRESENT_THREAD_DEPTH="3",
               PS3RECOMP_RSX_PRESENT_THREAD_REPORT_S="5")

THREAD_ON=re.compile(r"\[rsx present-thread\] on: (\d+) staging slots")
THREAD_STATS=re.compile(r"\[rsx present-thread\] (final )?staged=(\d+) presented=(\d+) dropped=(\d+) stage_failed=(\d+) show_failed=(\d+) discarded=(\d+) ring_max=(\d+)/(\d+) stage_ms avg=([\d.]+) max=([\d.]+) acquire_ms avg=([\d.]+) max=([\d.]+) blit_ms avg=([\d.]+) max=([\d.]+)")

def summarize(lines, requested, direct=False, present_thread=False):
    result={"requested":requested,"max_draws_requested":512,
            "activation":"not_observed" if requested else "disabled_control",
            "direct_present_requested":direct,"present_thread_requested":present_thread,
            "present_thread_activation":"not_observed" if present_thread else "disabled_control",
            "direct_present_activation":"not_instrumented" if direct else "disabled_control",
            "direct_submit_errors":0,"swapchain_errors":0}
    for line in lines:
        if present_thread:
            on=THREAD_ON.search(line)
            if on:
                result.update(present_thread_activation="confirmed",present_thread_depth=int(on[1]))
            elif "present thread unsupported on this backend" in line or "present thread could not start" in line:
                result["present_thread_activation"]="unavailable"
            m=THREAD_STATS.search(line)
            if m:
                keys=("staged","presented","dropped","stage_failed","show_failed","discarded","ring_max","ring_depth")
                row=dict(zip(keys,map(int,m.groups()[1:9])))
                row.update(dict(zip(("stage_avg_ms","stage_max_ms","acquire_avg_ms","acquire_max_ms","blit_avg_ms","blit_max_ms"),map(float,m.groups()[9:15]))))
                row["final"]=bool(m[1])
                result["present_thread_stats"]=row
                result["present_thread_activation"]="confirmed"
        if "vkQueueSubmit (direct present) failed" in line:
            result["direct_submit_errors"]+=1
        if "vkAcquireNextImageKHR failed" in line or "vkQueuePresentKHR failed" in line:
            result["swapchain_errors"]+=1
        m=ACTIVATION.search(line)
        if m:
            result.update(activation="confirmed",max_draws_observed=int(m[1]))
        elif "draw batching: no host-coherent ring memory, staying off" in line:
            result["activation"]="unavailable"
        m=COUNTERS.search(line)
        if m:
            result.update(reported_draws=int(m[1]),reported_submissions=int(m[2]))
    if result.get("reported_submissions",0)>0:
        result["draws_per_submission"]=round(result["reported_draws"]/result["reported_submissions"],2)
    return result
