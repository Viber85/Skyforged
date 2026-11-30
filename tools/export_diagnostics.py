"""Export allowlisted diagnostics only, never raw logs, source or game files."""
import json
from validate_build import completed_run, write_report

GRAPHICS_FIELDS = ("mode", "requested_driver", "actual_driver", "compiled", "window_created",
                   "window_flags", "surface_created", "swapchain_created", "swapchain", "gpu",
                   "frames_accepted", "expected_frames", "visual_confirmation", "display_set",
                   "wayland_display_set", "session_type", "return_code", "timed_out", "result")

FIELDS = {
    "controller_status.json": ("result", "initialized", "device_count", "devices", "evdev_devices", "evdev_input_observed", "seconds", "elapsed", "input_observed", "rumble_requested"),
    "sdl_graphics_status.json": GRAPHICS_FIELDS,
    "vulkan_graphics_status.json": GRAPHICS_FIELDS,
    "boot_status.json": ("mode", "runtime_variant", "runtime_patch", "boot_id", "detailed_diagnostics", "return_code", "elapsed_seconds", "timed_out", "forced_kill", "duration_limit", "requested_driver", "actual_window_driver", "window_requested", "swapchain", "headless_fallback", "visible_window_verified", "requested_rsx_engine", "last_rsx_fps", "shaders", "input", "frame", "milestones", "counts", "unknown_rsx", "missing_spu", "spin_functions", "log_truncated", "gameplay_verified"),
    "policy_status.json": ("result", "address", "fingerprint", "size", "load_base", "entry_candidate", "image_id", "extracted", "file_offset", "raw_sha256", "function_candidates", "covered_bytes", "lifted", "registered_source", "execution_verified"),
    "policy_runtime_status.json": ("configured", "linked", "execution_verified", "profile", "backend", "variant", "shader_build", "runtime_patch", "result"),
    "event_patch_build_status.json": ("configured", "linked", "variant", "runtime_patch", "previous_binary_restored", "result"),
    "spu_observed.json": ("address", "size", "fingerprint", "file_offset", "extracted", "lifted", "registered", "entry_verified"),
    "ppu_validation.json": ("schema", "revision", "game", "chunks", "source_lines", "source_bytes", "marker_counts", "todo_mnemonics", "spr_registers", "todo_functions_top", "examples", "todo_unclassified", "files", "warnings"),
    "spu_validation.json": ("images", "registry_generated", "roaming_spu_supported", "execution_verified"),
    "compile_status.json": ("compiler", "optimization", "total_chunks", "requested_chunks", "completed", "native_execution_verified", "linked", "result"),
    "runtime_build_status.json": ("configured", "linked", "execution_verified", "profile", "backend", "shader_build", "result"),
    "status.json": ("revision", "game", "lift_profile", "code_end_exclusive", "stage", "ppu_lift_completed", "native_execution_verified", "loader", "embedded_spu_images", "result"),
}


def export(run):
    run = completed_run(run)
    reports = {}
    for filename, keys in FIELDS.items():
        path = run / filename
        if path.is_file():
            report = json.loads(path.read_text())
            reports[filename] = {key: report[key] for key in keys if key in report}
    result = {"schema": 1, "reports": reports,
              "note": "Local generated metadata only. Review before sharing. Raw logs and compiler error strings excluded."}
    write_report(run, "skyforged_diagnostics.json", result)
