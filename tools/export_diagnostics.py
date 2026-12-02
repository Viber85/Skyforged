"""Export allowlisted diagnostics only, never raw logs, source or game files."""
import json
import zipfile
import os
from validate_build import completed_run, write_report

GRAPHICS_FIELDS = ("mode", "requested_driver", "actual_driver", "compiled", "window_created",
                   "window_flags", "surface_created", "swapchain_created", "swapchain", "gpu",
                   "frames_accepted", "expected_frames", "visual_confirmation", "display_set",
                   "wayland_display_set", "session_type", "return_code", "timed_out", "result")

FIELDS = {
    "controller_status.json": ("result", "initialized", "device_count", "devices", "evdev_devices", "evdev_input_observed", "seconds", "elapsed", "input_observed", "rumble_requested"),
    "sdl_graphics_status.json": GRAPHICS_FIELDS,
    "vulkan_graphics_status.json": GRAPHICS_FIELDS,
    "boot_status.json": ("mode", "runtime_variant", "spurs_admission", "runtime_patch", "runtime_libraries", "spu_signature_scan", "spu_discovery", "cpu_performance", "native_performance", "timer_test", "frame_timeline", "rsx_batch", "rsx_performance", "boot_id", "optimization", "diagnostics_mode", "fps_sample_count", "launcher_lines_suppressed", "detailed_diagnostics", "return_code", "exit_signal", "crash_debugger", "quiet_stall", "shutdown_reason", "elapsed_seconds", "timed_out", "forced_kill", "duration_limit", "requested_driver", "actual_window_driver", "window_requested", "swapchain", "headless_fallback", "visible_window_verified", "requested_rsx_engine", "last_rsx_fps", "shaders", "input", "frame", "milestones", "counts", "unknown_rsx", "missing_spu", "spin_functions", "log_truncated", "gameplay_verified"),
    "policy_status.json": ("result", "address", "fingerprint", "size", "load_base", "entry_candidate", "image_id", "extracted", "file_offset", "raw_sha256", "function_candidates", "covered_bytes", "lifted", "registered_source", "execution_verified"),
    "adaptive_build_status.json": ("configured","linked","variant","optimization","runtime_patch","build_plan","linker","build_monitor","previous_binary_restored","result"),
    "image2_entry_build_status.json": ("configured","linked","variant","optimization","runtime_patch","build_plan","linker","previous_binary_restored","result"),
    "roaming_build_status.json": ("configured","linked","variant","optimization","runtime_patch","build_plan","linker","previous_binary_restored","result"),
    "fast_build_status.json": ("configured","linked","variant","optimization","runtime_patch","build_plan","linker","previous_binary_restored","result"),
    "memory_accounting_build_status.json": ("configured","linked","variant","optimization","runtime_patch","previous_binary_restored","result"),
    "allocator_build_status.json": ("configured","linked","variant","optimization","runtime_patch","previous_binary_restored","result"),
    "gameplay_build_status.json": ("configured","linked","variant","optimization","runtime_patch","previous_binary_restored","result"),
    "lifecycle_build_status.json": ("configured","linked","variant","optimization","runtime_patch","previous_binary_restored","result"),
    "optimized_runtime_status.json": ("configured", "linked", "variant", "optimization", "compiler_jobs", "runtime_patch", "shader_build", "result"),
    "policy_runtime_status.json": ("configured", "linked", "execution_verified", "profile", "backend", "variant", "shader_build", "runtime_patch", "result"),
    "event_patch_build_status.json": ("configured", "linked", "variant", "runtime_patch", "previous_binary_restored", "result"),
    "spu_observed.json": ("address", "size", "fingerprint", "file_offset", "extracted", "lifted", "registered", "entry_verified"),
    "ppu_validation.json": ("schema", "revision", "game", "chunks", "source_lines", "source_bytes", "marker_counts", "todo_mnemonics", "spr_registers", "todo_functions_top", "examples", "todo_unclassified", "files", "warnings"),
    "spu_validation.json": ("images", "registry_generated", "roaming_spu_supported", "execution_verified"),
    "compile_status.json": ("compiler", "optimization", "total_chunks", "requested_chunks", "completed", "native_execution_verified", "linked", "result"),
    "runtime_build_status.json": ("configured", "linked", "execution_verified", "profile", "backend", "shader_build", "result"),
    "status.json": ("revision", "game", "lift_profile", "code_end_exclusive", "stage", "ppu_lift_completed", "native_execution_verified", "loader", "embedded_spu_images", "result"),
}


def export(run, boot_dir=None):
    run = completed_run(run)
    reports = {}
    boots = sorted((p for p in run.glob("boot-*") if p.is_dir() and not p.is_symlink() and (p/"boot.log").is_file() and p.name != "boot-empty"), key=lambda p:p.name, reverse=True)
    latest = boots[0] if boots else None
    if boot_dir is not None:
        latest = boot_dir.resolve(strict=True)
        if latest.parent != run or latest not in boots:
            raise ValueError("Invalid boot diagnostics directory")
    for filename, keys in FIELDS.items():
        path = (latest / filename if latest else run / filename) if filename == "boot_status.json" else run / filename
        if path.is_file():
            report = json.loads(path.read_text())
            reports[filename] = {key: report[key] for key in keys if key in report}
    result = {"schema": 1, "reports": reports, "latest_boot_id": latest.name if latest else None,
              "latest_boot_finalized": bool(latest and (latest/"boot_status.json").is_file()),
              "note": "Local generated metadata only. Review before sharing. Raw logs and compiler error strings excluded."}
    write_report(run, "skyforged_diagnostics.json", result)

    if latest:
        # Never combine a current log with a previous boot's JSON.
        # Only known diagnostic files, no game data, SPU binaries or generated source.
        names = ("boot.log","boot_status.json","boot_timeline.json","thread_samples.json",
                 "resource_reads.json","frame_history.json","fps_samples.json",
                 "stall_report.json","stall_backtrace.txt","session_status.json","boot_tail.txt","crash_report.json","crash_backtrace.txt","quiet_stall_report.json","spu_signature_report.json","spu_discovery_report.json","cpu_performance.json","native_performance.json","frame_timeline_report.json","rsx_performance_report.json")
        bundle = run / "skyforged_latest_boot.zip"
        temp = bundle.with_suffix(".tmp")
        try:
            with zipfile.ZipFile(temp,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
                z.write(run/"skyforged_diagnostics.json","skyforged_diagnostics.json")
                included = []
                for name in names:
                    p = latest/name
                    if p.is_file() and not p.is_symlink() and p.stat().st_size <= 20*1024*1024:
                        z.write(p,latest.name+"/"+name)
                        included.append(name)
                z.writestr("bundle_manifest.json",json.dumps({"boot_id":latest.name,
                    "finalized":"boot_status.json" in included, "included":included,
                    "note":"Review raw diagnostic logs before sharing. Frame images and game binaries excluded."},indent=2))
            os.replace(temp,bundle)
        finally:
            temp.unlink(missing_ok=True)
