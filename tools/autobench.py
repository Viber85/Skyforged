#!/usr/bin/env python3
"""Local A/B benchmark of the opt-in vertex path; never uploads game data."""
import argparse
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
import virtual_pad
import benchmark_checkpoint
import benchmark_scene
import benchmark_cadence
import rsx_pipeline_memo_patch
import rsx_descriptor_memo_patch
import rsx_single_present_patch
import rsx_gpu_timestamp_patch
import gpu_timestamp_report
import rsx_vertex_stage_patch
import rsx_snorm_simd_patch
import rsx_packed_simd_patch
import rsx_remap_fast_patch
import rsx_vertex_reuse_patch
import vertex_stage_report
import rsx_benchmark_patch
import re
import signal
from startup_confirm import MAX_COMMANDS, MAX_OFFSET

TOOLS = Path(__file__).resolve().parent
MODES = {"control": "--rsx-color-retire-test", "candidate": "--rsx-color-retire-test"}
WINDOW = (100, 120)
EXPERIMENTS=("aa","vertex-worker","pipeline-memo","descriptor-memo","single-present","single-pipeline","single-batch","gpu-timestamp","vertex-stage","snorm-simd","packed-simd","remap-fast","vertex-reuse")
PRIMARY_METRIC="guest_post_fmv_mean_fps"

def arm_flags(experiment,arm):
    if experiment=="vertex-reuse":
        return ["--rsx-single-present-test","--rsx-snorm-simd-test","--rsx-packed-simd-test","--rsx-remap-fast-test"] + (["--rsx-vertex-reuse-test"] if arm=="candidate" else [])
    if experiment=="remap-fast":
        return ["--rsx-single-present-test","--rsx-snorm-simd-test","--rsx-packed-simd-test"] + (["--rsx-remap-fast-test"] if arm=="candidate" else [])
    if experiment=="packed-simd":
        return ["--rsx-single-present-test","--rsx-snorm-simd-test"] + (["--rsx-packed-simd-test"] if arm=="candidate" else [])
    if experiment=="snorm-simd":
        return ["--rsx-single-present-test"] + (["--rsx-snorm-simd-test"] if arm=="candidate" else [])
    if experiment=="vertex-stage":
        return ["--rsx-single-present-test"] + (["--rsx-vertex-stage-test"] if arm=="candidate" else [])
    if experiment=="gpu-timestamp":
        return ["--rsx-single-present-test"] + (["--rsx-gpu-timestamp-test"] if arm=="candidate" else [])
    if experiment=="single-batch":
        return ["--rsx-single-present-test"] + (["--rsx-batch-1024-test"] if arm=="candidate" else [])
    if experiment=="single-pipeline":
        return ["--rsx-single-present-test"] + (["--rsx-pipeline-memo-test"] if arm=="candidate" else [])
    flags={"vertex-worker":"--rsx-vertex-worker-test","pipeline-memo":"--rsx-pipeline-memo-test",
           "descriptor-memo":"--rsx-descriptor-memo-test","single-present":"--rsx-single-present-test"}
    return [flags.get(experiment,MODES[arm]) if arm=="candidate" else MODES[arm]]

def expected_mode(experiment,arm):
    if experiment=="vertex-reuse":
        return "rsx-vertex-reuse-test" if arm=="candidate" else "rsx-remap-fast-test"
    if experiment=="remap-fast":
        return "rsx-remap-fast-test" if arm=="candidate" else "rsx-packed-simd-test"
    if experiment=="packed-simd":
        return "rsx-packed-simd-test" if arm=="candidate" else "rsx-snorm-simd-test"
    if experiment=="snorm-simd":
        return "rsx-snorm-simd-test" if arm=="candidate" else "rsx-single-present-test"
    if experiment=="vertex-stage":
        return "rsx-vertex-stage-test" if arm=="candidate" else "rsx-single-present-test"
    if experiment=="gpu-timestamp":
        return "rsx-gpu-timestamp-test" if arm=="candidate" else "rsx-single-present-test"
    if experiment=="single-batch":
        return "rsx-single-batch-1024-test" if arm=="candidate" else "rsx-single-present-test"
    if experiment=="single-pipeline":
        return "rsx-single-pipeline-test" if arm=="candidate" else "rsx-single-present-test"
    return arm_flags(experiment,arm)[0][2:]

def read_json(path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)

def write_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    tmp.replace(path)

def number(v):
    return type(v) in (float, int) and math.isfinite(v) and v >= 0

def median(values):
    values = [v for v in values if number(v)]
    return round(statistics.median(values), 4) if values else None

# Fixed capacities from pinned SDK rsx_vulkan_backend.c (VK_EB_*).
BATCH_CAPACITY={"vb_high_water":64<<20,"ib_high_water":16<<20,
                "ub_high_water":32<<20,"staging_high_water":64<<20,
                "sets_high_water":1024}

def batch_diagnostics(batch):
    flush=batch.get("flush_profile",{})
    rows=flush.get("reasons",[])
    if not rows:
        return {}
    high={k:max(r[k] for r in rows) for k in BATCH_CAPACITY
          if all(number(r.get(k)) for r in rows)}
    return {"limit_requested":batch.get("max_draws_requested"),
            "limit_observed":batch.get("max_draws_observed"),
            "flush_limit_observed":flush.get("observed_limit"),
            "final":flush.get("final",False),"errors":flush.get("errors"),
            "flushes":flush.get("flushes"),"operations":flush.get("operations"),
            "submit_wait_ms":flush.get("submit_wait_ms"),
            "reported_draws":batch.get("reported_draws"),
            "reported_submissions":batch.get("reported_submissions"),
            "high_water":high,"capacity":dict(BATCH_CAPACITY),
            "utilization_percent":{k:round(100*v/BATCH_CAPACITY[k],2) for k,v in high.items()},
            "reasons":rows,"color_retire":batch.get("color_retire",{}),
            "note":"Last observed cumulative counters; not necessarily final. Buffer peaks describe observed batches, not allocation totals or exclusive GPU time."}

def valid_batch_profile(batch,diag,limit):
    color=diag.get("color_retire",{})
    return (batch.get("activation")=="confirmed"
            and diag.get("limit_requested")==limit
            and diag.get("limit_observed")==limit
            and diag.get("flush_limit_observed")==limit
            and diag.get("errors")==0
            and batch.get("direct_submit_errors")==0
            and batch.get("swapchain_errors")==0
            and not batch.get("direct_present_requested")
            and not batch.get("present_thread_requested")
            and color.get("requested") is True
            and color.get("activation")=="confirmed"
            and color.get("failed")==0
            and set(diag.get("high_water",{}))==set(BATCH_CAPACITY)
            and all(0<=v<=BATCH_CAPACITY[k] for k,v in diag["high_water"].items())
            and number(diag.get("flushes")) and diag["flushes"]>0
            and all(number(r.get("max_operations")) and r["max_operations"]<=limit
                    for r in diag.get("reasons",[])))

def collect(folder, seconds, arm, rc, experiment="aa"):
    status = read_json(folder / "boot_status.json")
    fps = read_json(folder / "fps_samples.json")
    profile = read_json(folder / "rsx_performance_report.json")
    timeline = read_json(folder / "frame_timeline_report.json")
    if status.get("boot_id") != folder.name or fps.get("boot_id") != folder.name or fps.get("partial"):
        raise ValueError("Missing or stale boot report")
    expected = expected_mode(experiment,arm)
    if status.get("diagnostics_mode") != expected or status.get("runtime_variant") != "optimized":
        raise ValueError("Unexpected boot configuration")
    samples = [s for s in fps.get("samples", []) if number(s.get("t")) and WINDOW[0] <= s["t"] < WINDOW[1]]
    stages = {s["stage"]: s for s in profile.get("stages", [])}
    def stage_metric(stage, field):
        value = stages.get(stage, {}).get(field)
        return value if number(value) else None
    def trace_metric(key):
        value = timeline.get(key, {}).get("median_interval_ms")
        return value if timeline.get("status") == "completed" and number(value) and value > 0 else None
    elapsed = status.get("elapsed_seconds")
    vertex = profile.get("vertex_fast")
    flight = status.get("rsx_inflight", {})
    display_observed = any(number(s.get("display")) and s["display"] > 0 for s in fps.get("samples", []))
    complete = (display_observed and bool(status.get("swapchain")) and rc == 0 and status.get("shutdown_reason") == "time_limit"
                and status.get("timed_out") is True and not status.get("forced_kill")
                and not status.get("headless_fallback") and not status.get("log_truncated")
                and number(elapsed) and elapsed >= seconds
                and "Guest PPU entry running" in status.get("milestones", [])
                and profile.get("status") == "observed"
                and vertex is None and not flight.get("enabled") and not flight.get("submitted") )
    worker=status.get("vertex_worker",{})
    if experiment=="vertex-worker" and arm=="candidate":
        complete=complete and number(worker.get("jobs")) and worker["jobs"]>0
    else:
        complete=complete and not worker.get("jobs")
    memo=status.get("pipeline_memo",{})
    if experiment in ("pipeline-memo","single-pipeline") and arm=="candidate":
        complete=complete and number(memo.get("hits")) and memo["hits"]>0
    else:
        complete=complete and not memo.get("hits") and not memo.get("misses")
    desc=status.get("descriptor_memo",{})
    if experiment=="descriptor-memo" and arm=="candidate":
        complete=complete and number(desc.get("misses")) and (desc["misses"]+desc.get("hits",0))>0
    else:
        complete=complete and not desc.get("hits") and not desc.get("misses")
    single=status.get("single_present",{})
    if experiment in ("single-pipeline","single-batch","gpu-timestamp","vertex-stage","snorm-simd","packed-simd","remap-fast","vertex-reuse") or (experiment=="single-present" and arm=="candidate"):
        complete=complete and single.get("observed") is True and number(single.get("pending")) and number(single.get("counter")) and (single["pending"]+single["counter"])>0
    else:
        complete=complete and not single.get("observed")
    batch=status.get("rsx_batch",{})
    batch_diag=batch_diagnostics(batch)
    gpu=status.get("gpu_timestamp",{})
    if experiment=="gpu-timestamp" and arm=="candidate":
        complete=complete and gpu.get("status")=="observed"
    else:
        complete=complete and not gpu
    snorm=status.get("snorm_simd",{})
    if experiment in ("packed-simd","remap-fast","vertex-reuse") or (experiment=="snorm-simd" and arm=="candidate"):
        complete=complete and snorm.get("enabled") is True and snorm.get("observed") is True and (snorm.get("v2",0)+snorm.get("v4",0)>0)
    else:
        complete=complete and not snorm
    packed=status.get("packed_simd",{})
    if experiment in ("remap-fast","vertex-reuse") or (experiment=="packed-simd" and arm=="candidate"):
        complete=complete and packed.get("enabled") is True and packed.get("observed") is True and all(packed.get(k,0)>0 for k in ("cmp","uint","unorm"))
    else:
        complete=complete and not packed
    remap=status.get("remap_fast",{})
    if experiment=="vertex-reuse" or (experiment=="remap-fast" and arm=="candidate"):
        complete=complete and remap.get("enabled") is True and remap.get("observed") is True and (remap.get("identity",0)+remap.get("dense",0)>0)
    else:
        complete=complete and not remap
    reuse=status.get("vertex_reuse",{})
    if experiment=="vertex-reuse" and arm=="candidate":
        complete=complete and reuse.get("enabled") is True and reuse.get("observed") is True and (reuse.get("hit",0)+reuse.get("miss",0)>0)
    else:
        complete=complete and not reuse
    vertex_stage=status.get("vertex_stage",{})
    if experiment=="vertex-stage" and arm=="candidate":
        complete=complete and vertex_stage.get("status")=="observed"
    else:
        complete=complete and not vertex_stage
    if experiment in ("gpu-timestamp","vertex-stage","snorm-simd","packed-simd","remap-fast","vertex-reuse"):
        complete=complete and valid_batch_profile(batch,batch_diag,512)
    if experiment=="single-batch":
        complete=complete and valid_batch_profile(batch,batch_diag,1024 if arm=="candidate" else 512)
    metrics = {
        "host_fps_sample_median_100_120s": median([s.get("display") for s in samples]),
        "guest_fps_sample_median_100_120s": median([s.get("guest") for s in samples]),
        "guest_flip_median_ms": trace_metric("guest_flips"),
        "host_present_median_ms": trace_metric("host_presents"),
        "inflight_submissions": flight.get("submitted",0),
        "inflight_wait_total_ms": round(flight["wait_us"]/1000,3) if number(flight.get("wait_us")) else None,
        "pipeline_lookup_mean_cpu_us":stage_metric("pipeline_lookup","mean_cpu_us"),
        "pipeline_lookup_mean_wall_us":stage_metric("pipeline_lookup","mean_wall_us"),
        "pipeline_lookup_calls":stage_metric("pipeline_lookup","calls"),
        "descriptor_write_mean_cpu_us": stage_metric("descriptor_write","mean_cpu_us"),
        "descriptor_write_mean_wall_us": stage_metric("descriptor_write","mean_wall_us"),
        "descriptor_write_calls": stage_metric("descriptor_write","calls"),
        "vertex_prepare_mean_cpu_us": stage_metric("vertex_prepare", "mean_cpu_us"),
        "vertex_prepare_mean_wall_us": stage_metric("vertex_prepare", "mean_wall_us"),
        "fence_wait_mean_wall_us": stage_metric("fence_wait", "mean_wall_us"),
        "fence_wait_calls_per_second": (round(stage_metric("fence_wait", "calls") / elapsed, 4)
           if number(elapsed) and elapsed > 0 and stage_metric("fence_wait", "calls") is not None else None),
    }
    if batch_diag:
        for k in ("flushes","operations","submit_wait_ms","reported_draws","reported_submissions"):
            metrics["batch_"+k]=batch_diag.get(k)
        for k,v in batch_diag["high_water"].items():
            metrics["batch_"+k]=v
        for reason in ("op_limit","present","staging_full","draw_alloc_retry"):
            row=next((r for r in batch_diag["reasons"] if r.get("reason")==reason),{})
            metrics["batch_"+reason+"_count"]=row.get("count",0)
            metrics["batch_"+reason+"_submit_us"]=row.get("submit_us",0)
    # Whole-boot sampled stages are diagnostic only. Retain the exact source
    # fields rather than treating overlapping estimates as independent costs.
    texture_stages={key:stages.get(key,{}) for key in ("texture_lookup","texture_full_hash","texture_sparse_hash","texture_decode_upload")}
    for key in texture_stages:
        for field in ("calls","mean_cpu_us","mean_wall_us"):
            metrics[key+"_"+field]=stage_metric(key,field)
    return {"arm": arm, "boot_id": folder.name, "complete": complete,
            "texture_hash_diagnostics":texture_stages,"batch_diagnostics":batch_diag,"gpu_timestamp":gpu,"vertex_stage":vertex_stage,"snorm_simd":snorm,"packed_simd":packed,"remap_fast":remap,"vertex_reuse":reuse,
            "return_code": rc, "shutdown_reason": status.get("shutdown_reason"),
            "elapsed_seconds": elapsed, "fps_window_samples": len(samples),
            "display_observed": display_observed, "swapchain_observed": bool(status.get("swapchain")),
            "virtual_pad_enabled": bool(status.get("input", {}).get("virtual_enabled")),
            "virtual_pad_presses": len(status.get("input", {}).get("admitted_presses", [])),
            "startup_confirm": status.get("input", {}).get("startup_confirm"),
            "trace_status": timeline.get("status"), "trace_dropped": timeline.get("dropped"),
            "vertex_fast": vertex, "inflight": flight, "metrics": metrics,
            "benchmark_checkpoint": status.get("benchmark_checkpoint"),
            "fmv_open_events": fmv_events(folder),
            "benchmark_scene":status.get("benchmark_scene"),"vertex_worker":worker,
            "pipeline_memo":memo,"descriptor_memo":desc,"single_present":single,"benchmark_cadence_origin_ns":status.get("benchmark_cadence_origin_ns"),
            "scene_verified": False}

def fmv_events(folder):
    # File opens are hints, NOT cutscene start/end or gameplay proof.
    events=[]
    try:
        with (folder/"boot.log").open(errors="replace") as f:
            for line in f:
                if "[sys_fs] open OK:" in line:
                    m=re.search(r"([^/\\\\\s]+\.bik)\s*$",line,re.I)
                    if m and len(events)<256:
                        events.append(m.group(1))
    except OSError:
        pass
    return events

DIAGNOSTIC_FILES=("boot.log","boot_status.json","session_status.json","boot_tail.txt",
    "boot_timeline.json","fps_samples.json","frame_timeline_report.json",
    "rsx_performance_report.json","crash_report.json","crash_backtrace.txt",
    "benchmark_flips.bin","benchmark_presents.bin","benchmark_engine_presents.bin",gpu_timestamp_report.TRACE,gpu_timestamp_report.REPORT,vertex_stage_report.TRACE,vertex_stage_report.REPORT)

def archive_boot(out,folder):
    dest=out/(folder.name+".zip")
    with zipfile.ZipFile(dest,"w",compression=zipfile.ZIP_DEFLATED) as z:
        for name in DIAGNOSTIC_FILES:
            p=folder/name
            if p.is_file() and not p.is_symlink() and p.stat().st_size<=20*1024*1024:
                z.write(p,folder.name+"/"+name)
    return dest.name

def comparison(rows):
    results = {}
    groups = {arm: [r for r in rows if r["arm"] == arm and r.get("complete")] for arm in MODES}
    for key in sorted({k for r in rows for k in r.get("metrics", {})}):
        def vals(arm):
            return [r["metrics"].get(key) for r in groups[arm]
                    if not (key in ("guest_flip_median_ms", "host_present_median_ms")
                            and r.get("trace_dropped") != 0)]
        a, b = vals("control"), vals("candidate")
        x, y = median(a), median(b)
        results[key] = {"control": x, "candidate": y,
                        "control_n": sum(number(v) for v in a),
                        "candidate_n": sum(number(v) for v in b),
                        "delta_percent": round((y-x)/x*100, 2) if x and y is not None else None}
    return results

def valid_sequence(sequence):
    if not isinstance(sequence,list) or not 1 <= len(sequence) <= MAX_COMMANDS:
        raise ValueError(f"Input sequence must contain 1–{MAX_COMMANDS} virtual presses")
    last = -1
    for event in sequence:
        if not isinstance(event,dict) or event.get("button") not in virtual_pad.MASKS:
            raise ValueError("Invalid recorded menu button")
        t = event.get("offset_s")
        if not number(t) or t > MAX_OFFSET or t < last:
            raise ValueError("Invalid recorded menu timing")
        last = t
    return sequence

def recover_shutdown_recording(menu):
    """Recover only a schema-3 recording proven to have lost no in-window admissions."""
    if (menu.get("recording_schema")!=3 or menu.get("boundary_s")!=0
            or menu.get("attempts_s")!=[] or menu.get("menu_expected")!=0
            or menu.get("menu_failed") or menu.get("recording_overflow") is not True):
        raise ValueError("Not a recoverable full-boot shutdown overflow")
    recorded=valid_sequence(menu.get("menu_recorded"))
    admissions=menu.get("admissions")
    # Reject potentially truncated admission lists, malformed timestamps and
    # every mismatch within the measurement window. Never invent commands.
    if not isinstance(admissions,list) or len(admissions)>=MAX_COMMANDS+16:
        raise ValueError("Admission history unavailable or truncated")
    inside=[]; late=0; last=-1
    for event in admissions:
        t=event.get("t")
        if not number(t) or t<last:
            raise ValueError("Invalid admission timing")
        last=t
        if t>MAX_OFFSET:
            late+=1
        else:
            inside.append(event)
    if not late or len(inside)!=len(recorded):
        raise ValueError("Overflow not exclusively during shutdown")
    for event,command in zip(inside,recorded):
        if int(event["mask"],16)!=virtual_pad.MASKS[command["button"]] or abs(event["t"]-command["offset_s"])>0.02:
            raise ValueError("Recorded command differs from admission history")
    return recorded,late

def restore_full_boot(run,checkpoint_id,profile_path,metadata_path,driver):
    # Existing recordings are never replaced. Require matching checkpoint
    # identity, renderer, driver and a finalized successful timed boot.
    if profile_path.exists() or metadata_path.exists():
        return False
    for folder in sorted(run.glob("boot-*"),reverse=True):
        if folder.is_symlink() or not folder.is_dir():
            continue
        try:
            status=read_json(folder/"boot_status.json")
            proof=status.get("benchmark_checkpoint") or {}
            if proof.get("id")!=checkpoint_id or (checkpoint_id and
                (proof.get("isolated") is not True or proof.get("initial_hash_verified") is not True)):
                continue
            if (status.get("duration_limit")!=300 or status.get("requested_driver")!=driver
                    or status.get("return_code")!=0):
                continue
            row=collect(folder,300,"control",0)
            if not row.get("complete"):
                continue
            recorded,late=recover_shutdown_recording(row.get("startup_confirm") or {})
        except (OSError,ValueError,TypeError,KeyError,AttributeError):
            continue
        write_json(profile_path,recorded)
        write_json(metadata_path,{"schema":3,"source":"shutdown_overflow_recovery",
            "boot_id":folder.name,"checkpoint_id":checkpoint_id,"ignored_shutdown_presses":late,
            "fmv_open_events":row["fmv_open_events"]})
        print(f"AutoBench recovered {len(recorded)} recorded commands from {folder.name}; ignored {late} shutdown admissions.",flush=True)
        return True
    return False

def run_suite(run, elf, seconds, pairs, driver, pad_file, learn_menu=False, no_checkpoint=False, experiment="aa"):
    run = run.resolve(strict=True)
    elf = Path(elf).expanduser().resolve(strict=True)
    pad_file = Path(pad_file).resolve(strict=True)
    if not pad_file.is_file():
        raise ValueError("Invalid virtual pad file")
    runtime = read_json(run / "optimized_runtime_status.json")
    if not runtime.get("linked") or runtime.get("runtime_patch", {}).get("rsx_flush_profile") != "vk-flush-reasons-v5-color-retire":
        raise ValueError("Build optimized runtime with color retirement support before AutoBench")
    if experiment not in EXPERIMENTS or (learn_menu and experiment!="aa"):
        raise ValueError("Invalid benchmark experiment")
    patch=runtime.get("runtime_patch",{})
    if patch.get("benchmark_window_profile")!=rsx_benchmark_patch.WINDOW_PROFILE or (experiment=="vertex-worker" and patch.get("rsx_vertex_worker_profile")!=rsx_benchmark_patch.PROFILE):
        raise ValueError("Build optimized runtime from 0.0.77 before benchmark")
    if patch.get("benchmark_cadence_profile")!=rsx_pipeline_memo_patch.CADENCE_PROFILE or (experiment in ("pipeline-memo","single-pipeline") and patch.get("rsx_pipeline_memo_profile")!=rsx_pipeline_memo_patch.PROFILE):
        raise ValueError("Build optimized runtime from 0.0.78 before benchmark")
    if patch.get("benchmark_present_origin_profile")!=rsx_descriptor_memo_patch.PRESENT_PROFILE or (experiment=="descriptor-memo" and patch.get("rsx_descriptor_memo_profile")!=rsx_descriptor_memo_patch.PROFILE):
        raise ValueError("Build optimized runtime from 0.0.79 before benchmark")
    if patch.get("rsx_single_present_profile")!=rsx_single_present_patch.PROFILE:
        raise ValueError("Build optimized runtime from 0.0.80 before benchmark")
    if experiment=="gpu-timestamp" and patch.get("rsx_gpu_timestamp_profile")!=rsx_gpu_timestamp_patch.PROFILE:
        raise ValueError("Build optimized runtime from 0.0.83 before GPU timestamp profiling")
    if experiment=="vertex-reuse" and patch.get("rsx_vertex_reuse_profile")!=rsx_vertex_reuse_patch.PROFILE:
        raise ValueError("Build optimized runtime from 0.0.93 before Vertex Reuse")
    if experiment in ("remap-fast","vertex-reuse") and patch.get("rsx_remap_fast_profile")!=rsx_remap_fast_patch.PROFILE:
        raise ValueError("Build optimized runtime from 0.0.92 before Remap Fast")
    if experiment in ("packed-simd","remap-fast","vertex-reuse") and patch.get("rsx_packed_simd_profile")!=rsx_packed_simd_patch.PROFILE:
        raise ValueError("Build optimized runtime from 0.0.91 before Packed SIMD")
    if experiment in ("snorm-simd","packed-simd","remap-fast","vertex-reuse") and patch.get("rsx_snorm_simd_profile")!=rsx_snorm_simd_patch.PROFILE:
        raise ValueError("Build optimized runtime from 0.0.90 before SNORM SIMD")
    if experiment=="vertex-stage" and patch.get("rsx_vertex_stage_profile")!=rsx_vertex_stage_patch.PROFILE:
        raise ValueError("Build optimized runtime from 0.0.88 before vertex stage profiling")
    checkpoint = None if no_checkpoint else benchmark_checkpoint.current(run)
    checkpoint_id = checkpoint["id"] if checkpoint else None
    # Schema 3 captures the entire boot, separate from legacy anchor-relative recordings.
    profile_path = run/"autobench_full_boot_sequence.json" if not checkpoint else run/"benchmark_checkpoint"/checkpoint_id/"full_boot_sequence.json"
    metadata_path = profile_path.with_name(profile_path.stem+"_meta.json")
    sequence = None
    if not learn_menu:
        restore_full_boot(run,checkpoint_id,profile_path,metadata_path,driver)
        if not profile_path.is_file() or not metadata_path.is_file():
            raise ValueError("Record full session once in this save mode before A/A")
        metadata=read_json(metadata_path)
        if metadata.get("schema")!=3 or metadata.get("checkpoint_id")!=checkpoint_id:
            raise ValueError("Recording does not match the selected save mode")
        sequence=valid_sequence(read_json(profile_path))
        if seconds<300:
            raise ValueError("Full session replay requires 300 seconds")
    out = run / ("autobench-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
    out.mkdir(mode=0o700)
    summary = {"schema": 1, "state": "running", "seconds_per_run": seconds, "pairs": pairs,
               "driver": driver, "engine": "dispatch", "runtime": "optimized",
               "note": "A/A repeatability only: identical synchronous color-retirement profiles; frames in flight and vertex fast disabled. Shared asset workspace and caches; save copies isolated when pinned. Full boot input capture/replay, no automatic Cross. FMV file opens are hints only; no scene verification or performance winner.",
               "runs": [], "comparison": {}}
    def save():
        eligible=[r for r in summary["runs"] if r.get("pair_valid")]
        all_metrics=comparison(eligible)
        summary["comparison"]={k:v for k,v in all_metrics.items() if "_post_fmv_" in k}
        summary["whole_boot_diagnostic_comparison"]={k:v for k,v in all_metrics.items() if k not in summary["comparison"]}
        summary["primary_metric"]=PRIMARY_METRIC
        summary["primary_comparison"]=summary["comparison"].get(PRIMARY_METRIC)
        summary["secondary_metrics"]=["guest_post_fmv_one_percent_low_fps","guest_post_fmv_median_ms","engine_first_serial_post_fmv_mean_fps","engine_host_repeat_candidates_post_fmv_count"]
        write_json(out / "autobench_report.json", summary)
    summary["experiment"] = "aa-repeatability" if experiment=="aa" else experiment+"-ab"
    summary["fmv_skip_policy"]="confirmed-bink-start-v1"
    summary["note"]+=" During replay, both arms may receive extra Start presses while both Bink threads are observed active. Extra admissions are separate from recorded commands; total input streams may differ. No in-engine scene detection."
    summary["pairs_validated"]=[]
    summary["note"]="Same optimized binary and color retirement. Frames in Flight disabled. "+({"aa":"A/A repeatability.","vertex-worker":"A/B: bounded single vertex worker only in B.","pipeline-memo":"A/B: exact shader scan memo only in B.","descriptor-memo":"A/B: batch-local exact descriptor memo only in B.","single-present":"A/B: coalesce host flip generations only in B.","single-pipeline":"A/B: Single Present in both arms, exact shader analysis memo only in B.","single-batch":"A/B: Single Present and synchronous color retirement in both arms; batch cap 512 in A and 1024 in B. Pipeline Memo off.","gpu-timestamp":"Diagnostic A/B: Single Present batch 512 in both arms; sampled GPU timestamps only in B. Comparison measures instrumentation overhead, not optimization gains.","vertex-stage":"Diagnostic A/B: Single Present batch 512 in both arms; sampled CPU vertex stages and format observations only in B. GPU timestamp queries off. No geometry changes.","snorm-simd":"A/B: exact AVX2 SNORM16 x2/x4 stable-range conversion only in B; both Single Present batch 512, no vertex or GPU stage diagnostics.","packed-simd":"A/B: SNORM16 AVX2 in both arms, CMP32 x1 and UINT8/UNORM8 x4 AVX2 only in B. Single Present batch 512 in both; no vertex or GPU stage diagnostics.","remap-fast":"A/B: all previous SIMD paths, Single Present batch 512 in both. Only B enables exact single-base identity and dense direct remap, with original hash fallback.","vertex-reuse":"A/B: all previous SIMD paths and Remap Fast, Single Present batch 512 in both. Only B enables bounded exact-byte CPU vertex reuse."}[experiment])+" Shared post-FMV sample and monotonic cadence window; FMV and level log markers are not verified gameplay. Whole-boot profiler and legacy fixed-window trace are diagnostic only. No automatic winner."
    summary["benchmark_checkpoint"] = checkpoint
    summary["save_mode"] = "checkpoint" if checkpoint else "fresh"
    summary["menu_mode"] = "learn" if learn_menu else "replay" if sequence else "startup_only"
    save()
    before = None
    # Alternate order to reduce systematic warm-up bias.
    try:
        for i in range(pairs):
            order = ("control",) if learn_menu else ("control", "candidate") if i % 2 == 0 else ("candidate", "control")
            for arm in order:
                print(f"AutoBench pair {i+1}/{pairs}: {arm} ({seconds}s)", flush=True)
                # Do not carry queued commands into the next boot.
                pad_file.write_text("", encoding="ascii")
                before = {p.name for p in run.glob("boot-*") if p.is_dir()}
                cmd = [sys.executable, str(TOOLS / "boot_probe.py"), "boot-assets", str(run),
                       "--elf", str(elf), "--seconds", str(seconds), "--driver", driver,
                       "--engine", "dispatch", "--variant", "optimized", "--real-admission",
                       "--pad-file", str(pad_file), "--full-boot-input"] + arm_flags(experiment,arm)
                if checkpoint_id:
                    cmd.extend(["--benchmark-checkpoint",checkpoint_id])
                if learn_menu:
                    cmd.append("--learn-menu")
                    print("AutoBench: use virtual Controller buttons throughout the entire boot, including gameplay and cutscene skips. Let the timed boot finish.", flush=True)
                elif sequence:
                    cmd.extend(["--menu-sequence", str(profile_path)])
                # Same process group as launcher so its existing Cancel stops both processes.
                rc = subprocess.run(cmd, check=False).returncode
                new = [p for p in run.glob("boot-*") if p.is_dir() and p.name not in before]
                try:
                    if len(new) != 1:
                        raise ValueError("Expected exactly one new boot directory")
                    row = collect(new[0], seconds, arm, rc, experiment)
                except (OSError, ValueError, KeyError, TypeError) as e:
                    row = {"arm": arm, "complete": False, "return_code": rc,
                           "error": str(e), "boot_id": new[0].name if len(new) == 1 else None}
                if checkpoint_id:
                    proof=row.get("benchmark_checkpoint") or {}
                    if proof.get("id")!=checkpoint_id or proof.get("isolated") is not True or proof.get("initial_hash_verified") is not True:
                        row["complete"]=False
                        row["error"]="Checkpoint identity or isolation not verified"
                if len(new)==1:
                    row["diagnostics_zip"]=archive_boot(out,new[0])
                before=None
                menu = row.get("startup_confirm") or {}
                if sequence and (menu.get("menu_failed") or menu.get("menu_admitted") != len(sequence)):
                    row["complete"] = False
                    row["error"] = "Recorded menu sequence was not fully admitted"
                if sequence:
                    skip=menu.get("fmv_auto_skip") or {}
                    if (skip.get("enabled") is not True or skip.get("pending")
                            or skip.get("admitted") != len(skip.get("attempts", []))):
                        row["complete"]=False
                        row["error"]="FMV skip admissions incomplete or missing"
                if learn_menu and row.get("complete"):
                    try:
                        if menu.get("recording_schema")!=3:
                            raise ValueError("Unexpected recording schema")
                        if menu.get("recording_overflow"):
                            learned,late=recover_shutdown_recording(menu)
                        else:
                            learned=valid_sequence(menu.get("menu_recorded"))
                            late=menu.get("ignored_shutdown_presses",0)
                        write_json(profile_path, learned)
                        write_json(metadata_path,{"schema":3,"source":"full_boot_learning","boot_id":row["boot_id"],"checkpoint_id":checkpoint_id,"ignored_shutdown_presses":late,"fmv_open_events":row["fmv_open_events"]})
                        print(f"AutoBench: saved {len(learned)} commands, including {sum(e['button']=='start' for e in learned)} Start presses.", flush=True)
                    except (ValueError, OSError) as exc:
                        row["complete"] = False
                        row["error"] = str(exc)
                row["pair"]=i+1
                row["pair_valid"]=False
                summary["runs"].append(row)
                save()
                if not row.get("complete"):
                    print("AutoBench stopped: incomplete or invalid run. Inspect report and local boot logs.", flush=True)
                    summary["state"] = "incomplete"
                    save()
                    return out, False
            if not learn_menu:
                group=summary["runs"][-2:]
                window,reason=benchmark_scene.pair_window(group[0].get("benchmark_scene"),group[1].get("benchmark_scene"),seconds)
                if window:
                    for row in group:
                        fps=read_json(run/row["boot_id"]/"fps_samples.json")["samples"]
                        samples=[s for s in fps if number(s.get("t")) and window[0]<=s["t"]<window[1]]
                        display=median([s.get("display") for s in samples])
                        guest=median([s.get("guest") for s in samples])
                        row["measurement_window_s"]=list(window)
                        row["measurement_sample_count"]=len(samples)
                        row["metrics"]["host_fps_post_fmv_sample_median"]=display
                        row["metrics"]["guest_fps_post_fmv_sample_median"]=guest
                        row["metrics"].pop("host_fps_sample_median_100_120s",None)
                        row["metrics"].pop("guest_fps_sample_median_100_120s",None)
                        if len(samples)<3 or not display or not guest:
                            reason="insufficient positive FPS samples in shared window"
                        try:
                            cadence=benchmark_cadence.window(run/row["boot_id"],row.get("benchmark_cadence_origin_ns"),*window)
                            row["window_cadence"]=cadence
                            origins=benchmark_cadence.present_origins(run/row["boot_id"]/"benchmark_engine_presents.bin",row.get("benchmark_cadence_origin_ns"),*window)
                            row["engine_present_origins"]=origins
                            if experiment=="vertex-stage" and row["arm"]=="candidate":
                                vertex_window=vertex_stage_report.summarize(run/row["boot_id"]/vertex_stage_report.TRACE,row.get("benchmark_cadence_origin_ns"),row["vertex_stage"]["metadata"],*window)
                                row["vertex_stage_window"]=vertex_window
                                if vertex_window["status"]!="observed":
                                    reason="Vertex stage window unavailable: "+vertex_window.get("reason","unknown")
                            if experiment=="gpu-timestamp" and row["arm"]=="candidate":
                                gpu_window=gpu_timestamp_report.summarize(run/row["boot_id"]/gpu_timestamp_report.TRACE,row.get("benchmark_cadence_origin_ns"),row["gpu_timestamp"]["metadata"],*window)
                                row["gpu_timestamp_window"]=gpu_window
                                if gpu_window["status"]!="observed":
                                    reason="GPU timestamp window unavailable: "+gpu_window.get("reason","unknown")
                            row["metrics"]["engine_first_serial_post_fmv_mean_fps"]=origins["first_serial_mean_fps"]
                            row["metrics"]["engine_first_serial_post_fmv_median_ms"]=origins["first_serial_median_ms"]
                            row["metrics"]["engine_host_repeat_candidates_post_fmv_count"]=origins["host_repeat_candidates"]
                            for kind,stats in cadence.items():
                                for metric in ("mean_fps","median_ms","one_percent_low_fps"):
                                    row["metrics"][kind+"_post_fmv_"+metric]=stats[metric]
                        except (OSError,ValueError) as error:
                            row["cadence_error"]=str(error)
                            reason="missing or incomplete aligned cadence: "+str(error)
                valid=window is not None and reason is None
                for row in group:
                    row["pair_valid"]=valid
                summary["pairs_validated"].append({"pair":i+1,"valid":valid,"window_s":list(window) if window else None,"reason":reason})
                save()
                if not valid:
                    summary["state"]="incomplete"
                    save()
                    print("AutoBench pair rejected: "+str(reason),flush=True)
                    return out,False
        summary["state"] = "completed"
        save()
        return out, True
    finally:
        # Preserve a partial boot even if the launcher cancels the group.
        if before is not None:
            for folder in run.glob("boot-*"):
                if folder.is_dir() and folder.name not in before:
                    archive_boot(out,folder)
        # Aggregate report stays separate from allowlisted diagnostic logs.
        if summary["state"] == "running":
            summary["state"] = "incomplete"
            save()
        with zipfile.ZipFile(out / "autobench_report.zip", "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.write(out / "autobench_report.json", "autobench_report.json")
        print("AutoBench report: " + str(out / "autobench_report.zip"), flush=True)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run", type=Path)
    p.add_argument("--elf", required=True)
    p.add_argument("--seconds", type=int, choices=(180,300), default=180)
    p.add_argument("--pairs", type=int, choices=(1,3), default=1)
    p.add_argument("--driver", choices=("x11","wayland","auto"), default="x11")
    p.add_argument("--pad-file", type=Path)
    p.add_argument("--learn-menu", action="store_true")
    p.add_argument("--no-checkpoint", action="store_true")
    p.add_argument("--experiment",choices=EXPERIMENTS,default="aa")
    a = p.parse_args()
    def interrupted(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupted)
    try:
        if a.pad_file is not None:
            _, ok = run_suite(a.run, a.elf, 300 if a.learn_menu else a.seconds, 1 if a.learn_menu else a.pairs, a.driver, a.pad_file, a.learn_menu, a.no_checkpoint, a.experiment)
        else:
            with tempfile.TemporaryDirectory(prefix="sky-pad-") as directory:
                pad = Path(directory) / "pad.txt"
                pad.touch(mode=0o600)
                _, ok = run_suite(a.run, a.elf, 300 if a.learn_menu else a.seconds, 1 if a.learn_menu else a.pairs, a.driver, pad, a.learn_menu, a.no_checkpoint, a.experiment)
    except KeyboardInterrupt:
        p.exit(130,"AutoBench cancelled\n")
    except (OSError, ValueError, RuntimeError) as e:
        p.exit(1, f"AutoBench: {e}\n")
    if not ok:
        p.exit(1, "AutoBench incomplete\n")

if __name__ == "__main__":
    main()
