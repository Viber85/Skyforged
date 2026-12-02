"""Controlled Vulkan draw batching experiment using pinned upstream settings."""
import re
ACTIVATION=re.compile(r"draw batching: on \(up to (\d+) draws per submission\)")
COUNTERS=re.compile(r"draw batching: (\d+) draws in (\d+) submissions")

def configure(env, enabled):
    # Isolate batching from other optional renderer optimizations.
    env.update(VK_DRAW_BATCH="1" if enabled else "0",
               VK_DRAW_BATCH_MAX="512",
               PS3RECOMP_VK_DIRECT_PRESENT="0",
               PS3RECOMP_RSX_PRESENT_THREAD="0")

def summarize(lines, requested):
    result={"requested":requested,"max_draws_requested":512,
            "activation":"not_observed" if requested else "disabled_control",
            "direct_present_requested":False,"present_thread_requested":False}
    for line in lines:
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
