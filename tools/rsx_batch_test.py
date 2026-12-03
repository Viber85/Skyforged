"""Controlled Vulkan draw batching experiment using pinned upstream settings."""
import re
ACTIVATION=re.compile(r"draw batching: on \(up to (\d+) draws per submission\)")
COUNTERS=re.compile(r"draw batching: (\d+) draws in (\d+) submissions")

def configure(env, enabled, direct=False, present_thread=False, max_draws=512, flush_profile=False, snapshot_batch=False, color_init=False, texture_retire=False, color_retire=False, single_present_batch=False):
    if single_present_batch and (not enabled or not color_retire or not color_init or not flush_profile or direct or present_thread or snapshot_batch or texture_retire):
        raise ValueError('Single Present batch experiment requires synchronous color retirement and profiling')
    if color_retire and (texture_retire or not color_init):
        raise ValueError('Color retirement requires isolated color-init profile')
    if texture_retire and not color_init:
        raise ValueError('Texture retirement experiment requires color-init profile')
    if color_init and (not enabled or direct or present_thread or not flush_profile or snapshot_batch or (max_draws!=512 and not single_present_batch)):
        raise ValueError('Color init experiment requires isolated ordinary batch 512 or explicit Single Present batch test with profiling')
    if snapshot_batch and (not enabled or direct or present_thread or not flush_profile):
        raise ValueError('Snapshot batching requires ordinary batched rendering with profiling')
    if max_draws not in (512,1024):
        raise ValueError('Unsupported batch limit')
    if flush_profile and (not enabled or direct or present_thread):
        raise ValueError('Flush profiling requires ordinary batched rendering')
    if present_thread and (not enabled or direct):
        raise ValueError('Present thread requires batching without direct present')
    if direct and not enabled:
        raise ValueError('Direct-present experiment requires the batching profile')
    # Isolate batching from other optional renderer optimizations.
    env.update(VK_DRAW_BATCH="1" if enabled else "0",
               VK_DRAW_BATCH_MAX=str(max_draws),
               SKY_VK_FLUSH_PROFILE="1" if flush_profile else "0",
               SKY_VK_BATCH_SNAPSHOT="1" if snapshot_batch else "0",
               SKY_VK_BATCH_COLOR_INIT="1" if color_init else "0",
               SKY_VK_RETIRE_TEXTURE="1" if texture_retire else "0",
               SKY_VK_RETIRE_COLOR="1" if color_retire else "0",
               PS3RECOMP_VK_DIRECT_PRESENT="1" if direct else "0",
               PS3RECOMP_RSX_PRESENT_THREAD="1" if present_thread else "0",
               PS3RECOMP_RSX_PRESENT_THREAD_DEPTH="3",
               PS3RECOMP_RSX_PRESENT_THREAD_REPORT_S="5")

THREAD_ON=re.compile(r"\[rsx present-thread\] on: (\d+) staging slots")
THREAD_STATS=re.compile(r"\[rsx present-thread\] (final )?staged=(\d+) presented=(\d+) dropped=(\d+) stage_failed=(\d+) show_failed=(\d+) discarded=(\d+) ring_max=(\d+)/(\d+) stage_ms avg=([\d.]+) max=([\d.]+) acquire_ms avg=([\d.]+) max=([\d.]+) blit_ms avg=([\d.]+) max=([\d.]+)")

FLUSH_ON=re.compile(r"\[sky-vk-flush\] enabled limit=(\d+)")
FLUSH_ROW=re.compile(r"\[sky-vk-flush\] final=([01]) t=([\d.]+) reason=([a-z_]+) n=(\d+) ops=(\d+) draws=(\d+) submit_us=(\d+) max_us=(\d+) errors=(\d+) max_ops=(\d+) vb=(\d+) ib=(\d+) ub=(\d+) sb=(\d+) sets=(\d+)")

def summarize(lines, requested, direct=False, present_thread=False, max_draws=512, flush_profile=False, snapshot_batch=False, color_init=False, texture_retire=False, color_retire=False):
    color_retirement={"requested":color_retire,"activation":"not_observed" if color_retire else "disabled_control"}
    retire={"requested":texture_retire,"activation":"not_observed" if texture_retire else "disabled_control"}
    color={"requested":color_init,"activation":"not_observed" if color_init else "disabled_control"}
    snapshot={"requested":snapshot_batch,"activation":"not_observed" if snapshot_batch else "disabled_control"}
    flush={"requested":flush_profile,"activation":"not_observed" if flush_profile else "disabled_control"}
    reasons={}
    result={"requested":requested,"max_draws_requested":max_draws,
            "activation":"not_observed" if requested else "disabled_control",
            "direct_present_requested":direct,"present_thread_requested":present_thread,
            "present_thread_activation":"not_observed" if present_thread else "disabled_control",
            "direct_present_activation":"not_instrumented" if direct else "disabled_control",
            "direct_submit_errors":0,"swapchain_errors":0}
    for line in lines:
        if color_retire:
            if "[sky-vk-color-retire] color attachment retirement active" in line:
                color_retirement["activation"]="confirmed"
            match=re.search(r"\[sky-vk-color-retire\] queued=(\d+) freed=(\d+) fallback=(\d+) framebuffers=(\d+) views=(\d+) peak_count=(\d+) peak_bytes=(\d+) pending=(\d+) failed=([01]) final=([01])",line)
            if match:
                color_retirement.update(dict(zip(("queued","freed","fallback","framebuffers","views","peak_count","peak_bytes","pending","failed"),map(int,match.groups()[:9]))),final=match[10]=="1")
                if color_retirement["queued"]:
                    color_retirement["activation"]="confirmed"
        if texture_retire:
            if "[sky-vk-retire] texture retirement active" in line:
                retire["activation"]="confirmed"
            match=re.search(r"\[sky-vk-retire\] queued=(\d+) freed=(\d+) peak_count=(\d+) peak_bytes=(\d+) pending=(\d+) failed=([01]) final=([01])",line)
            if match:
                retire.update(dict(zip(("queued","freed","peak_count","peak_bytes","pending","failed"),map(int,match.groups()[:6]))),final=match[7]=="1")
                if retire["queued"]:
                    retire["activation"]="confirmed"
        if color_init:
            if "[sky-vk-color-init] merged color target initialization active" in line:
                color["activation"]="confirmed"
            match=re.search(r"\[sky-vk-color-init\] total=(\d+) merged=(\d+) final=([01])",line)
            if match:
                total,merged=int(match[1]),int(match[2])
                color.update(total=total,merged=merged,final=match[3]=="1")
                if merged:
                    color["activation"]="confirmed"
                if total:
                    color["merged_pct"]=round(100*merged/total,2)
        if snapshot_batch:
            if "[sky-vk-snapshot] color snapshot batching active" in line:
                snapshot["activation"]="confirmed"
            match=re.search(r"\[sky-vk-snapshot\] batched=(\d+) merged=(\d+) final=([01])",line)
            if match:
                snapshot.update(activation="confirmed",batched=int(match[1]),merged=int(match[2]),final=match[3]=="1")
        if flush_profile:
            on=FLUSH_ON.search(line)
            if on:
                flush.update(activation="confirmed",observed_limit=int(on[1]))
                reasons.clear()
            row=FLUSH_ROW.search(line)
            if row:
                keys=("count","operations","draws","submit_us","max_submit_us","errors","max_operations","vb_high_water","ib_high_water","ub_high_water","staging_high_water","sets_high_water")
                values=dict(zip(keys,map(int,row.groups()[3:])))
                values.update(final=row[1]=="1",t_s=float(row[2]),reason=row[3])
                reasons[row[3]]=values
                flush["activation"]="confirmed"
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
    if reasons:
        rows=sorted(reasons.values(),key=lambda x:-x["submit_us"])
        flush.update(reasons=rows,flushes=sum(r["count"] for r in rows),
                     operations=sum(r["operations"] for r in rows),
                     draws=sum(r["draws"] for r in rows),
                     submit_wait_ms=round(sum(r["submit_us"] for r in rows)/1000,3),
                     errors=sum(r["errors"] for r in rows),
                     final=all(r["final"] for r in rows),
                     note="Cumulative per-reason counters. Operations include draws, texture copies and clears. Submit/wait is elapsed host time, not exclusive GPU execution time.")
        if flush["flushes"]:
            flush["draws_per_flush"]=round(flush["draws"]/flush["flushes"],2)
    result["color_retire"]=color_retirement
    result["texture_retire"]=retire
    result["color_init_batch"]=color
    result["snapshot_batch"]=snapshot
    result["flush_profile"]=flush
    return result
