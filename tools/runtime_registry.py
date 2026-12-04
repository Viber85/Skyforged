"""Shared, explicit runtime registry. No local builds are deleted or renamed."""
import json
import os

# variant: (label, status filename, build directory, executable)
RUNTIMES = {
    "optimized-pre-rsx-affinity": ("Previous build (pre-RSX Affinity)", "optimized_pre_rsx_affinity_status.json", "runtime_build_optimized", "MyGameRecomp.pre-rsx-affinity"),
    "optimized": ("Optimized O1", "optimized_runtime_status.json", "runtime_build_optimized", "MyGameRecomp"),
    "optimized-pre-vertex-reuse": ("Previous build (pre-Vertex Reuse)", "optimized_pre_vertex_reuse_status.json", "runtime_build_optimized", "MyGameRecomp.pre-vertex-reuse"),
    "optimized-pre-remap-fast": ("Previous build (pre-Remap Fast)", "optimized_pre_remap_fast_status.json", "runtime_build_optimized", "MyGameRecomp.pre-remap-fast"),
    "optimized-pre-packed-simd": ("Previous build (pre-Packed SIMD)", "optimized_pre_packed_simd_status.json", "runtime_build_optimized", "MyGameRecomp.pre-packed-simd"),
    "optimized-pre-snorm-simd": ("Previous build (pre-SNORM SIMD)", "optimized_pre_snorm_simd_status.json", "runtime_build_optimized", "MyGameRecomp.pre-snorm-simd"),
    "optimized-pre-vertex-stage": ("Previous build (pre-vertex-stage)", "optimized_pre_vertex_stage_status.json", "runtime_build_optimized", "MyGameRecomp.pre-vertex-stage"),
    "optimized-pre-render-pass": ("Previous build (pre-render-pass)", "optimized_pre_render_pass_status.json", "runtime_build_optimized", "MyGameRecomp.pre-render-pass"),
    "optimized-pre-gpu-timestamp": ("Previous build (pre-GPU-timestamp)", "optimized_pre_gpu_timestamp_status.json", "runtime_build_optimized", "MyGameRecomp.pre-gpu-timestamp"),
    "optimized-pre-single-present": ("Previous build (pre-single-present)", "optimized_pre_single_present_status.json", "runtime_build_optimized", "MyGameRecomp.pre-single-present"),
    "optimized-pre-descriptor-memo": ("Previous build (pre-descriptor-memo)", "optimized_pre_descriptor_memo_status.json", "runtime_build_optimized", "MyGameRecomp.pre-descriptor-memo"),
    "optimized-pre-pipeline-memo": ("Previous build (pre-pipeline-memo)", "optimized_pre_pipeline_memo_status.json", "runtime_build_optimized", "MyGameRecomp.pre-pipeline-memo"),
    "optimized-pre-vertex-worker": ("Previous build (pre-vertex-worker)", "optimized_pre_vertex_worker_status.json", "runtime_build_optimized", "MyGameRecomp.pre-vertex-worker"),
    "optimized-pre-inflight": ("Previous build (pre-inflight)", "optimized_pre_inflight_status.json", "runtime_build_optimized", "MyGameRecomp.pre-inflight"),
    "baseline": ("Baseline", "runtime_build_status.json", "runtime_build", "MyGameRecomp"),
    "policy": ("Policy O0", "policy_runtime_status.json", "runtime_build_policy", "MyGameRecomp"),
    "optimized-pre-vertex-fast": ("Previous 0.0.63 runtime", "optimized_pre_vertex_fast_status.json", "runtime_build_optimized", "MyGameRecomp.pre-vertex-fast"),
    "optimized-pre-color-retire": ("Previous 0.0.62 runtime", "optimized_pre_color_retire_status.json", "runtime_build_optimized", "MyGameRecomp.pre-color-retire"),
    "optimized-pre-rsx-profiler": ("Previous optimized runtime (pre profiler)", "optimized_pre_rsx_profiler_status.json", "runtime_build_optimized", "MyGameRecomp.pre-rsx-profiler"),
    "optimized-pre-resident-evidence": ("Previous 0.0.60 runtime", "optimized_pre_resident_evidence_status.json", "runtime_build_optimized", "MyGameRecomp.pre-resident-evidence"),
    "optimized-pre-image5-expansion": ("Previous 0.0.59 runtime", "optimized_pre_image5_expansion_status.json", "runtime_build_optimized", "MyGameRecomp.pre-image5-expansion"),
    "optimized-pre-auto-spu": ("Previous 0.0.58 runtime", "optimized_pre_auto_spu_status.json", "runtime_build_optimized", "MyGameRecomp.pre-auto-spu"),
    "optimized-pre-texture-retire": ("Previous 0.0.56 runtime", "optimized_pre_texture_retire_status.json", "runtime_build_optimized", "MyGameRecomp.pre-texture-retire"),
    "optimized-pre-color-init": ("Previous 0.0.55 runtime", "optimized_pre_color_init_status.json", "runtime_build_optimized", "MyGameRecomp.pre-color-init"),
    "optimized-pre-snapshot-batch": ("Previous 0.0.54 runtime", "optimized_pre_snapshot_batch_status.json", "runtime_build_optimized", "MyGameRecomp.pre-snapshot-batch"),
    "optimized-pre-flush-profile": ("Previous 0.0.51 runtime", "optimized_pre_flush_profile_status.json", "runtime_build_optimized", "MyGameRecomp.pre-flush-profile"),
    "optimized-pre-controller": ("Previous 0.0.49 runtime", "optimized_pre_controller_status.json", "runtime_build_optimized", "MyGameRecomp.pre-controller"),
    "optimized-pre-timeline": ("Previous 0.0.45 runtime", "optimized_pre_timeline_status.json", "runtime_build_optimized", "MyGameRecomp.pre-timeline"),
    "optimized-pre-batch2": ("Previous 0.0.44 runtime", "optimized_pre_batch2_status.json", "runtime_build_optimized", "MyGameRecomp.pre-batch2"),
    "optimized-pre-batch": ("Previous 0.0.43 runtime", "optimized_pre_batch_status.json", "runtime_build_optimized", "MyGameRecomp.pre-batch"),
    "optimized-pre-discovery": ("Pre-discovery runtime", "optimized_pre_discovery_status.json", "runtime_build_optimized", "MyGameRecomp.pre-discovery"),
    "optimized-pre-image7-expansion": ("Previous 0.0.41 runtime", "optimized_pre_image7_expansion_status.json", "runtime_build_optimized", "MyGameRecomp.pre-image7-expansion"),
    "optimized-pre-dma-module": ("Previous 0.0.40 runtime", "optimized_pre_dma_module_status.json", "runtime_build_optimized", "MyGameRecomp.pre-dma-module"),
    "optimized-pre-hot-entries": ("Previous 0.0.28", "optimized_pre_hot_entries_status.json", "runtime_build_optimized", "MyGameRecomp.pre-hot-entries"),
    "optimized-pre-origin": ("Previous 0.0.27", "optimized_pre_origin_status.json", "runtime_build_optimized", "MyGameRecomp.pre-origin"),
    "optimized-pre-performance": ("Previous 0.0.25", "optimized_pre_performance_status.json", "runtime_build_optimized", "MyGameRecomp.pre-performance"),
    "optimized-pre-image2-v2": ("Previous 0.0.24", "optimized_pre_image2_v2_status.json", "runtime_build_optimized", "MyGameRecomp.pre-image2-v2"),
    "optimized-pre-boundary": ("Previous 0.0.23", "optimized_pre_code_boundary_status.json", "runtime_build_optimized", "MyGameRecomp.pre-code-boundary"),
    "optimized-pre-image2": ("Previous 0.0.22", "optimized_pre_image2_entry_status.json", "runtime_build_optimized", "MyGameRecomp.pre-image2-entry"),
    "optimized-pre-roaming": ("Previous 0.0.21", "optimized_pre_roaming_status.json", "runtime_build_optimized", "MyGameRecomp.pre-roaming"),
    "optimized-pre-policy": ("Previous 0.0.20", "optimized_pre_policy_trace_status.json", "runtime_build_optimized", "MyGameRecomp.pre-policy-trace"),
    "optimized-pre-memory": ("Pre-memory", "optimized_pre_memory_accounting_status.json", "runtime_build_optimized", "MyGameRecomp.pre-memory-accounting"),
    "optimized-pre-allocator": ("Pre-allocator", "optimized_pre_allocator_status.json", "runtime_build_optimized", "MyGameRecomp.pre-allocator"),
    "optimized-lifecycle": ("Pre-gameplay", "optimized_pre_gameplay_status.json", "runtime_build_optimized", "MyGameRecomp.pre-gameplay"),
    "optimized-previous": ("Previous 0.0.15", "optimized_pre_lifecycle_status.json", "runtime_build_optimized", "MyGameRecomp.pre-lifecycle"),
}

def runtime_paths(run, variant):
    if variant not in RUNTIMES:
        raise ValueError("Invalid runtime variant")
    _, status, directory, binary = RUNTIMES[variant]
    return run / status, run / directory / binary

def available_runtimes(run):
    """Offer the current build even before compilation; only show linked archives."""
    result = [{"key": "optimized", "label": RUNTIMES["optimized"][0]}]
    if run is None:
        return result
    for key, (label, _, _, _) in RUNTIMES.items():
        if key == "optimized":
            continue
        status, binary = runtime_paths(run, key)
        try:
            if binary.is_file() and os.access(binary, os.X_OK) and json.loads(status.read_text()).get("linked") is True:
                result.append({"key": key, "label": label})
        except (OSError, ValueError, AttributeError):
            continue
    return result
