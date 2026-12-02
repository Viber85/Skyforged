"""Controlled Vulkan draw batching experiment using pinned upstream settings."""
import re
ACTIVATION=re.compile(r"draw batching: on \(up to (\d+) draws per submission\)")
COUNTERS=re.compile(r"draw batching: (\d+) draws in (\d+) submissions")

def configure(env, enabled, direct=False):
    if direct and not enabled:
        raise ValueError('Direct-present experiment requires the batching profile')
    # Isolate batching from other optional renderer optimizations.
    env.update(VK_DRAW_BATCH="1" if enabled else "0",
               VK_DRAW_BATCH_MAX="512",
               PS3RECOMP_VK_DIRECT_PRESENT="1" if direct else "0",
               PS3RECOMP_RSX_PRESENT_THREAD="0")

def summarize(lines, requested, direct=False):
    result={"requested":requested,"max_draws_requested":512,
            "activation":"not_observed" if requested else "disabled_control",
            "direct_present_requested":direct,"present_thread_requested":False,
            "direct_present_activation":"not_instrumented" if direct else "disabled_control",
            "direct_submit_errors":0,"swapchain_errors":0}
    for line in lines:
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
