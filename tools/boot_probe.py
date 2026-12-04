"""Local native boot diagnostics and disposable game data copies."""
import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import threading
from collections import Counter
from pathlib import Path
from validate_build import completed_run, write_report
from lift_fixes import EXPECTED_SHA
from progress import progress
from boot_observer import BootObserver
from stall_probe import Debugger
from crash_probe import CrashDebugger
from quiet_stall import QuietStall
from export_diagnostics import export
from portable_tools import game_library_env, prefer_host_radv
from spu_signature_scan import analyze as scan_spu_signatures, load_segments
from spu_discovery import collect as discover_spu, update_catalog
from cpu_probe import CPUProbe
from native_profile import NativeProfile
import frame_timeline
import rsx_perf_profile
import rsx_vertex_patch
import rsx_inflight_patch
import benchmark_checkpoint
import benchmark_scene
import rsx_benchmark_patch
import rsx_pipeline_memo_patch
import rsx_descriptor_memo_patch
import rsx_single_present_patch
import rsx_affinity_patch
import rsx_gpu_timestamp_patch
import gpu_timestamp_report
import rsx_vertex_stage_patch
import rsx_snorm_simd_patch
import rsx_packed_simd_patch
import rsx_remap_fast_patch
import rsx_vertex_reuse_patch
import vertex_stage_report
from runtime_registry import RUNTIMES, runtime_paths
import rsx_batch_test
from startup_confirm import StartupConfirm

ADDR, SIZE, FP = 0x100B2480, 11136, 0x6B514E2ED3D9A6C6


def verified_elf(path):
    path = Path(path).expanduser().resolve(strict=True)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != EXPECTED_SHA:
        raise ValueError("Select the decrypted 1.10 EBOOT.elf used for this lift.")
    return path, data


def extract_workload(data):
    off = struct.unpack_from(">Q", data, 32)[0]
    es, n = struct.unpack_from(">HH", data, 54)
    for i in range(n):
        typ, flags, pos, addr, _, fs, _, _ = struct.unpack_from(">IIQQQQQQ", data, off + i * es)
        if typ == 1 and addr <= ADDR and ADDR + SIZE <= addr + fs:
            start = pos + ADDR - addr
            raw = data[start:start + SIZE]
            h = 1469598103934665603
            for b in raw:
                h = ((h ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
            if len(raw) != SIZE or h != FP:
                raise ValueError("SPU workload fingerprint mismatch.")
            return raw, start
    raise ValueError("Workload not contained in a file-backed PT_LOAD.")


def workload(run, elf):
    progress(0, 1, "Verify and extract observed SPU workload")
    _, data = verified_elf(elf)
    raw, offset = extract_workload(data)
    out = run / "spu_observed"
    out.mkdir(exist_ok=True)
    (out / "workload_100b2480.bin").write_bytes(raw)
    write_report(run, "spu_observed.json", dict(address=hex(ADDR), size=SIZE, fingerprint=hex(FP),
                 file_offset=hex(offset), extracted=True, lifted=False, registered=False,
                 entry_verified=False))
    progress(1, 1, "SPU bytes verified; entry still unknown")


def copy_tree(source, destination):
    # Reflinks are copy-on-write, not hardlinks to the original. Dereference
    # symlinks so the guest cannot write through them to original assets.
    subprocess.run(["cp", "-aL", "--reflink=auto", "--no-preserve=ownership",
                    "--", str(source), str(destination)], check=True)


def prepare(run, disc, update):
    source = Path(disc).expanduser().resolve(strict=True)
    if source.name == "PS3_GAME":
        source = source.parent
    game = source / "PS3_GAME"
    if not (game / "USRDIR/HS").is_dir():
        raise ValueError("Choose the extracted Heavenly Sword disc root containing PS3_GAME/USRDIR/HS.")
    upd = Path(update).expanduser().resolve(strict=True) if update.strip() else None
    if upd and (upd.name != "BCES00078" or not (upd / "USRDIR").is_dir()):
        raise ValueError("Update directory must be BCES00078 containing USRDIR.")
    base = run / "asset-test"
    if base.exists():
        raise ValueError("asset-test already exists. Reuse it for boot, or rename it in Dolphin before preparing a new copy.")
    if base.is_relative_to(source) or (upd and base.is_relative_to(upd)):
        raise ValueError("Source must not contain the test workspace.")
    base.mkdir()
    total = 2 if upd else 1
    progress(0, total, "Copy disc assets (may require substantial disk space)")
    (base / "disc").mkdir()
    (base / "hdd0/game").mkdir(parents=True)
    copy_tree(game, base / "disc/PS3_GAME")
    progress(1, total, "Disc assets copied")
    if upd:
        copy_tree(upd, base / "hdd0/game/BCES00078")
        progress(2, total, "Update copied")
    # Refuse symlinks even if cp implementation behaved unexpectedly.
    if any(p.is_symlink() for p in base.rglob("*")):
        raise ValueError("Unexpected symlink in test copy; refusing to mark ready.")
    (base / "ready.json").write_text(json.dumps({"disc_copied": True, "update_copied": bool(upd)}))
    print("Asset test copy ready. Original files are not used by the guest.", flush=True)


MILESTONES = [
    ("loaded 4 PT_LOAD segments", "ELF loaded"),
    ("[ppu] run: code", "Guest PPU entry running"),
    ("Vulkan backend init OK", "Vulkan initialized"),
    ("[cellSpurs] Initialize", "SPURS initialized"),
    ("[cellPad] Init", "Controller initialized"),
    ("window: SDL video driver", "SDL window initialized"),
    ("window swapchain", "Window swapchain initialized"),
    ("[fs] read ", "First asset read"),
    ("[RSX] DRAW_ARRAYS", "First RSX draw command"),
    ("RUNNING lifted image entry", "Lifted SPU started"),
]


def shader_build_status(build_dir):
    """Inspect generated build metadata, not installed packages or the linked binary."""
    cache = build_dir / "CMakeCache.txt"
    glslang_dir = None
    if cache.is_file():
        for line in cache.read_text(errors="replace").splitlines():
            if line.startswith("glslang_DIR:"):
                value = line.partition("=")[2]
                glslang_dir = bool(value and not value.endswith("-NOTFOUND"))
                break
    defines = "PS3RECOMP_HAVE_SPIRV_TRANSLATION"
    compiled = None
    commands = build_dir / "compile_commands.json"
    if commands.is_file():
        try:
            rows = json.loads(commands.read_text())
            matches = [r for r in rows if Path(r.get("file", "")).name == "rsx_shader_spirv.cpp"]
            if matches:
                compiled = any(defines in (r.get("command", "") + " ".join(r.get("arguments", []))) for r in matches)
        except (ValueError, TypeError, OSError):
            pass
    if compiled is None:
        for path in build_dir.rglob("flags.make"):
            if path.parent.name != "ps3recomp_runtime.dir":
                continue
            flags = path.read_text(errors="replace")
            if defines in flags:
                compiled = True
                break
            if "rsx_shader_spirv.cpp" in flags:
                compiled = False
    return {"glslang_cmake_found": glslang_dir, "translation_build_flag": compiled}


def observe_shader_line(line, shaders, pipelines):
    if "guest programs: on (HLSL -> SPIR-V through glslang)" in line:
        shaders["initialized"] = True
    if "guest programs: setup failed" in line:
        shaders["setup_failed"] = True
    if "[RSX vulkan]" in line and "translation failed:" in line:
        shaders["translation_errors"] += 1
    if "[RSX vulkan]" in line and ("vkCreateGraphicsPipelines failed" in line or "vkCreateShaderModule failed" in line):
        shaders["vulkan_creation_errors"] += 1
    m = re.search(r"\[rsx engine\] pipeline ([0-9a-fA-F]+):.* -> (ok|FAILED \(draw dropped\))", line)
    if m:
        pipelines[m.group(1).lower()] = m.group(2) == "ok"
        shaders["pipeline_success_events" if pipelines[m.group(1).lower()] else "pipeline_failure_events"] += 1


def frame_summary(path):
    if not path.is_file():
        return {"captured": False}
    with path.open("rb") as f:
        try:
            if f.readline().strip() != b"P6":
                raise ValueError("Invalid PPM magic")
            w, h = map(int, f.readline().split())
            if not (0 < w <= 8192 and 0 < h <= 8192) or f.readline().strip() != b"255":
                raise ValueError("Invalid PPM dimensions or depth")
            data = f.read(w * h * 3 + 1)
            if len(data) != w * h * 3:
                raise ValueError("Incomplete PPM")
        except ValueError:
            return {"captured": False, "incomplete": True}
    nonblack = sum(any(data[i:i+3]) for i in range(0, len(data), 3))
    return {"captured": True, "width": w, "height": h, "nonblack_pixels": nonblack,
            "total_pixels": w*h, "all_black": nonblack == 0}


def validate_vertex_experiments(vertex_reuse, remap_fast, packed_simd, snorm_simd, vertex_stage, gpu_timestamp, single_present, full_boot_input, batch_1024, pipeline_memo, descriptor_memo, vertex_worker, vertex_fast, inflight, direct_present, present_thread, snapshot_batch, texture_retire, fast_discovery):
    if vertex_reuse and not remap_fast:
        raise ValueError("Vertex Reuse requires cumulative SIMD and Remap Fast baseline")
    if remap_fast and not packed_simd:
        raise ValueError("Remap Fast requires both SIMD baselines")
    if packed_simd and not snorm_simd:
        raise ValueError("Packed SIMD requires SNORM SIMD baseline")
    if snorm_simd and (not single_present or not full_boot_input or any((vertex_stage,gpu_timestamp,batch_1024,pipeline_memo,descriptor_memo,vertex_worker,vertex_fast,inflight,direct_present,present_thread,snapshot_batch,texture_retire,fast_discovery))):
        raise ValueError("SNORM SIMD requires isolated Single Present batch 512")
    if vertex_stage and (not single_present or not full_boot_input or any((gpu_timestamp,batch_1024,pipeline_memo,descriptor_memo,vertex_worker,vertex_fast,inflight,direct_present,present_thread,snapshot_batch,texture_retire,fast_discovery))):
        raise ValueError('Vertex stage profiling requires isolated Single Present batch 512; GPU queries off')
    if gpu_timestamp and (not single_present or not full_boot_input or any((batch_1024,pipeline_memo,descriptor_memo,vertex_worker,vertex_fast,inflight,direct_present,present_thread,snapshot_batch,texture_retire,fast_discovery))):
        raise ValueError('GPU timestamp profiling requires isolated Single Present batch 512 benchmark')


def boot(run, elf, mode, seconds=30, driver='auto', engine='vtable', pad_file=None, variant='baseline', detailed=False, crash_debug=False, real_admission=False, quiet_stall=False, dma_source=False, performance_test=False, low_latency=False, timeline_test=False, rsx_batch=False, direct_present=False, present_thread=False, batch_1024=False, snapshot_batch=False, color_init=False, texture_retire=False, fast_discovery=False, rsx_profiler=False, color_retire=False, vertex_fast=False, auto_confirm=False, menu_sequence=None, learn_menu=False, inflight=False, checkpoint_id=None, full_boot_input=False, vertex_worker=False, pipeline_memo=False, descriptor_memo=False, single_present=False, gpu_timestamp=False, vertex_stage=False, snorm_simd=False, packed_simd=False, remap_fast=False, vertex_reuse=False, rsx_affinity=False):
    if rsx_affinity and (not remap_fast or vertex_reuse):
        raise ValueError('RSX affinity requires Remap Fast without Vertex Reuse')
    if checkpoint_id is not None and mode != 'boot-assets':
        raise ValueError('Benchmark checkpoint requires a timed asset boot')
    # Only the explicitly selected combination of single present and pipeline memo
    # may overlap; all other renderer experiments remain mutually exclusive.
    if sum(bool(x) for x in (inflight,vertex_fast,vertex_worker,descriptor_memo, pipeline_memo or single_present))>1 or (single_present and pipeline_memo and not full_boot_input):
        raise ValueError('Choose one experimental renderer path')
    validate_vertex_experiments(vertex_reuse, remap_fast, packed_simd, snorm_simd, vertex_stage, gpu_timestamp, single_present, full_boot_input, batch_1024, pipeline_memo, descriptor_memo, vertex_worker, vertex_fast, inflight, direct_present, present_thread, snapshot_batch, texture_retire, fast_discovery)
    single_batch=bool(single_present and batch_1024 and full_boot_input and not pipeline_memo)
    if single_present and batch_1024 and not single_batch:
        raise ValueError('Batch 1024 with Single Present requires its isolated full-boot benchmark')
    if vertex_fast or inflight or vertex_worker or pipeline_memo or descriptor_memo or single_present:
        color_retire=True
    if color_retire:
        rsx_profiler=True
    if rsx_profiler:
        if fast_discovery or direct_present or present_thread or (batch_1024 and not single_batch) or snapshot_batch or texture_retire:
            raise ValueError('RSX profiler requires ordinary presentation and isolated batch profile')
        color_init=True
        rsx_batch=True
    if fast_discovery:
        if direct_present or present_thread or batch_1024 or snapshot_batch or texture_retire:
            raise ValueError('Fast SPU discovery requires ordinary batch 512; no other experimental renderer profile')
        rsx_batch=True
        color_init=True
    if texture_retire:
        color_init=True
    if color_init:
        if direct_present or present_thread or (batch_1024 and not single_batch) or snapshot_batch:
            raise ValueError('Color init experiment requires ordinary presentation and isolated batch profile')
        rsx_batch=True
    if snapshot_batch:
        if direct_present or present_thread or batch_1024:
            raise ValueError('Snapshot experiment requires batch 512 and ordinary presentation')
        rsx_batch=True
    if batch_1024:
        if direct_present or present_thread:
            raise ValueError('Batch 1024 test requires ordinary presentation')
        rsx_batch=True
    if direct_present and present_thread:
        raise ValueError('Choose a single presentation experiment')
    if present_thread:
        rsx_batch=True
    if direct_present:
        rsx_batch=True
    if rsx_batch:
        if engine != 'dispatch':
            raise ValueError('RSX batching requires the dispatch renderer.')
        timeline_test=True
    if timeline_test:
        low_latency=True
    if low_latency:
        performance_test=True
    if performance_test and (mode != 'boot-assets' or variant != 'optimized' or not real_admission or detailed or crash_debug or quiet_stall or dma_source):
        raise ValueError('Performance test requires Optimized O1, timed boot with assets and real SPURS.')
    if dma_source and (mode != 'boot-assets' or variant != 'optimized' or not real_admission or detailed or crash_debug or quiet_stall):
        raise ValueError('DMA source capture requires Optimized O1, timed boot with assets and real SPURS.')
    if crash_debug and real_admission and mode != "boot-assets":
        raise ValueError("Real-SPURS crash capture requires a timed boot with assets.")
    if quiet_stall and mode != 'boot-assets':
        raise ValueError('Quiet stall capture requires a timed boot with assets.')
    elf, elf_data = verified_elf(elf)
    status_path, binary = runtime_paths(run, variant)
    build_dir = binary.parent
    report = json.loads(status_path.read_text())
    if not report.get("linked"):
        raise ValueError("Build & link native runtime first.")


    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError("Linked MyGameRecomp executable missing.")
    if mode == "boot-empty":
        workspace = run / "boot-empty"
        for name in ("disc", "hdd0", "cache", "flash"):
            (workspace / name).mkdir(parents=True, exist_ok=True)
    else:
        workspace = run / "asset-test"
        if not (workspace / "ready.json").is_file():
            raise ValueError("Prepare asset test copy first.")
        (workspace / "cache").mkdir(exist_ok=True)
    (workspace / "flash").mkdir(exist_ok=True)
    if any(p.is_symlink() for p in workspace.rglob("*")):
        raise ValueError("Unexpected symlink in workspace.")
    out = run / ("boot-" + time.strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(3).hex())
    out.mkdir()
    write_report(out,"session_status.json",{"boot_id":out.name,"state":"starting","runtime_variant":variant,"runtime_patch":report.get("runtime_patch")})
    checkpoint = benchmark_checkpoint.prepare(run,out,checkpoint_id) if checkpoint_id is not None else None
    env, library_info = game_library_env(binary, os.environ.copy(), out / 'shader-libs')
    env.pop(rsx_affinity_patch.ENV, None)
    if rsx_affinity:
        if report.get("runtime_patch",{}).get("rsx_affinity_profile") != rsx_affinity_patch.PROFILE:
            raise ValueError("Build optimized runtime from 0.0.95 before RSX affinity")
        env[rsx_affinity_patch.ENV] = str(rsx_affinity_patch.choose_cpu())
    if full_boot_input or checkpoint:
        env['PS3_GAMEDATA_ROOT'] = str(out/'gamedata')
    if checkpoint:
        if len(os.fsencode(str(out/'gamedata'/benchmark_checkpoint.REL))) >= 1024:
            raise ValueError('Checkpoint path exceeds runtime save path capacity')
        print('Benchmark checkpoint isolated: '+checkpoint['id'][:12],flush=True)
    env, gpu_info = prefer_host_radv(env)
    library_info['vulkan_driver'] = gpu_info
    print("Runtime libraries: " + json.dumps(library_info), flush=True)
    # Explicitly disable the upstream redirected-stderr verbose default in quiet mode.
    env["PS3_VERBOSE"] = "1" if detailed and mode != "launch-game" else "0"
    # Bounded upstream DMA range trace; only the hottest verified candidate.
    # This is an observed PC envelope, NOT a proven module boundary.
    if dma_source:
        env["SPU_DMA_RANGE"] = "100f41c0-100f670c"
        print("DMA source capture: " + env["SPU_DMA_RANGE"], flush=True)
    # Real-SPURS crash capture retains the same task-pool settings as the quiet-stall test.
    performance = variant == "optimized" and not detailed and (not crash_debug or real_admission)
    if performance:
        env.setdefault("PS3RECOMP_SPU_TASK_POOL", "1")
        env.setdefault("SKY_TASK_LOG_SAMPLE", "1")
    else:
        env["PS3RECOMP_SPU_TASK_POOL"] = "0"
        env.pop("SKY_TASK_LOG_SAMPLE", None)
    print("Performance: SPU task pool=" + env["PS3RECOMP_SPU_TASK_POOL"], flush=True)
    env["SPURS_IDLE_PROBE"] = "0" if real_admission else "1"
    print("SPURS admission: " + ("ready-count / signal" if real_admission else "legacy idle probes"), flush=True)
    for key in ("FS_READ_ALL","FS_READ_PATH","SPU_DUMP_MISS","SPURS_PM_TRACE","SPURS_EF_STATS","MUTEX_WATCH","SPU_DMA_REPEAT_LOG","LV2_ERRDBG","PS3RECOMP_VK_DUMP","PS3RECOMP_VK_DUMP_EVERY"):
        env.pop(key, None)
    env.update(PS3_VFS_ROOT=str(workspace / "disc"), PS3_HDD0_ROOT=str(workspace / "hdd0"),
               PS3_HDD1_ROOT=str(workspace / "cache"), PS3_DEV_FLASH=str(workspace / "flash"),
               PS3_STDIO_UNBUFFERED="0" if performance else "1",
               PS3_TITLE="Skyforged — Heavenly Sword", PS3RECOMP_VK_WINDOW="1",
               PS3RECOMP_FULLSCREEN="0", PS3RECOMP_VK_FULLSCREEN="0",
               PS3RECOMP_RSX_ENGINE=engine, PS3RECOMP_VK_FPS="1",
               PS3RECOMP_VK_GUEST_PROGRAMS="1")
    if performance:
        env.pop("PS3_STDIO_UNBUFFERED", None)
    if crash_debug and not real_admission and mode != "launch-game":
        env.update(SPU_DMA_REPEAT_LOG="4", LV2_ERRDBG="1")
    if detailed and mode != "launch-game":
        (out/"missing-spu").mkdir()
        env.update(FS_READ_ALL="1", FS_READ_PATH="1", SPU_DUMP_MISS=str(out/"missing-spu"),
                   SPURS_PM_TRACE="1", SPURS_EF_STATS="1", MUTEX_WATCH="2",
                   SPU_DMA_REPEAT_LOG="4", LV2_ERRDBG="1")
    if detailed and mode != "launch-game":
        env.update(PS3RECOMP_VK_DUMP=str(out / "frame.ppm"), PS3RECOMP_VK_DUMP_EVERY="30",
                   PS3RECOMP_VK_DIRECT_PRESENT="0", PS3RECOMP_RSX_PRESENT_THREAD="0")
    env.pop("SKY_POLICY_TRACE",None)
    if (not performance_test or fast_discovery) and report.get("runtime_patch",{}).get("policy_trace") and mode != "launch-game":
        env["SKY_POLICY_TRACE"]="1"
    env.pop("SKY_SPU_DISCOVERY",None)
    env.pop("SKY_DISCOVERY_EA_RANGES",None)
    if (not performance_test or fast_discovery) and mode == "boot-assets" and real_admission and report.get("runtime_patch",{}).get("policy_trace") in ("discovery-policy-v4","discovery-policy-v5"):
        env["SKY_SPU_DISCOVERY"]="1"
        env["SKY_DISCOVERY_EA_RANGES"]=",".join(f"{ea:x}:{ea+n:x}" for _,ea,n in load_segments(elf_data)[:64])
    if fast_discovery and not env.get("SKY_SPU_DISCOVERY"):
        raise ValueError("Selected runtime lacks the SPU discovery instrumentation; build optimized runtime first")
    env.pop("SKY_ALLOC_TRACE",None)
    if not performance_test and report.get("runtime_patch",{}).get("allocator_trace") and mode != "launch-game":
        env["SKY_ALLOC_TRACE"]="1"
    if quiet_stall or (crash_debug and real_admission and mode == "boot-assets"):
        env.update(PS3RECOMP_VK_DUMP=str(out / "frame.ppm"), PS3RECOMP_VK_DUMP_EVERY="300")
    env["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"]="1"
    env["SDL_GAMECONTROLLER_USE_BUTTON_LABELS"]="0"
    env.pop("SKY_EVDEV_OFF",None)
    fast_launch=mode=="launch-game" and variant=="optimized" and real_admission and engine=="dispatch"
    if fast_launch:
        rsx_batch_test.configure(env,True)
        env["PS3RECOMP_USLEEP_SPIN_US"]="50"
        print("Launch profile: draw batching + low latency",flush=True)
    env.pop("SKY_VK_FLUSH_PROFILE",None)
    env.pop("SKY_VK_BATCH_SNAPSHOT",None)
    env.pop("SKY_VK_BATCH_COLOR_INIT",None)
    env.pop("SKY_VK_RETIRE_TEXTURE",None)
    env.pop("SKY_VK_RETIRE_COLOR",None)
    if color_retire and report.get("runtime_patch",{}).get("rsx_flush_profile")!="vk-flush-reasons-v5-color-retire":
        raise ValueError("Build optimized runtime before running color attachment retirement")
    env.pop("SKY_RSX_PERF",None)
    env.pop("SKY_VK_BATCH_INFLIGHT",None)
    if inflight:
        if report.get("runtime_patch",{}).get("rsx_inflight_profile")!=rsx_inflight_patch.PROFILE:
            raise ValueError("Build optimized runtime before running frames in flight")
        env["SKY_VK_BATCH_INFLIGHT"]="1"
    env.pop("SKY_BENCH_FIXED_WINDOW",None)
    env.pop("SKY_RSX_VERTEX_WORKER",None)
    for key in ("SKY_RSX_PIPELINE_MEMO","SKY_VK_DESCRIPTOR_MEMO","SKY_HOST_SINGLE_PRESENT","SKY_GPU_TIMESTAMP_PATH","SKY_VERTEX_PROFILE_PATH","SKY_RSX_SNORM_SIMD","SKY_RSX_PACKED_SIMD","SKY_RSX_REMAP_FAST","SKY_RSX_VERTEX_REUSE","SKY_BENCH_FLIP_TRACE","SKY_BENCH_PRESENT_TRACE","SKY_BENCH_ENGINE_PRESENT_TRACE"):
        env.pop(key,None)
    if single_present:
        if not full_boot_input or report.get("runtime_patch",{}).get("rsx_single_present_profile")!=rsx_single_present_patch.PROFILE:
            raise ValueError("Build optimized runtime from 0.0.80 and use the Single Present AutoBench test")
        env["SKY_HOST_SINGLE_PRESENT"]="1"
    if gpu_timestamp:
        if report.get("runtime_patch",{}).get("rsx_gpu_timestamp_profile")!=rsx_gpu_timestamp_patch.PROFILE:
            raise ValueError("Build optimized runtime from 0.0.83 before GPU timestamp profiling")
        env["SKY_GPU_TIMESTAMP_PATH"]=str(out/gpu_timestamp_report.TRACE)
    if snorm_simd:
        if report.get("runtime_patch",{}).get("rsx_snorm_simd_profile")!=rsx_snorm_simd_patch.PROFILE:
            raise ValueError("Build optimized runtime from 0.0.90 before SNORM SIMD")
        env["SKY_RSX_SNORM_SIMD"]="1"
    if packed_simd:
        if report.get("runtime_patch",{}).get("rsx_packed_simd_profile")!=rsx_packed_simd_patch.PROFILE:
            raise ValueError("Build optimized runtime from 0.0.91 before Packed SIMD")
        env["SKY_RSX_PACKED_SIMD"]="1"
    if remap_fast:
        if report.get("runtime_patch",{}).get("rsx_remap_fast_profile")!=rsx_remap_fast_patch.PROFILE:
            raise ValueError("Build optimized runtime from 0.0.92 before Remap Fast")
        env["SKY_RSX_REMAP_FAST"]="1"
    if vertex_reuse:
        if report.get("runtime_patch",{}).get("rsx_vertex_reuse_profile")!=rsx_vertex_reuse_patch.PROFILE:
            raise ValueError("Build optimized runtime from 0.0.93 before Vertex Reuse")
        env["SKY_RSX_VERTEX_REUSE"]="1"
    if vertex_stage:
        if report.get("runtime_patch",{}).get("rsx_vertex_stage_profile")!=rsx_vertex_stage_patch.PROFILE:
            raise ValueError("Build optimized runtime from 0.0.88 before vertex stage profiling")
        env["SKY_VERTEX_PROFILE_PATH"]=str(out/vertex_stage_report.TRACE)
    if descriptor_memo:
        if report.get("runtime_patch",{}).get("rsx_descriptor_memo_profile")!=rsx_descriptor_memo_patch.PROFILE:
            raise ValueError("Build optimized runtime from 0.0.79 before descriptor memo test")
        env["SKY_VK_DESCRIPTOR_MEMO"]="1"
    if pipeline_memo:
        if report.get("runtime_patch",{}).get("rsx_pipeline_memo_profile")!=rsx_pipeline_memo_patch.PROFILE:
            raise ValueError("Build optimized runtime from 0.0.78 before pipeline memo test")
        env["SKY_RSX_PIPELINE_MEMO"]="1"
    if full_boot_input:
        if report.get("runtime_patch",{}).get("benchmark_window_profile")!=rsx_benchmark_patch.WINDOW_PROFILE:
            raise ValueError("Build optimized runtime from 0.0.77 before benchmark")
        env["SKY_BENCH_FIXED_WINDOW"]="1"
        if report.get("runtime_patch",{}).get("benchmark_cadence_profile")==rsx_pipeline_memo_patch.CADENCE_PROFILE:
            env["SKY_BENCH_FLIP_TRACE"]=str(out/"benchmark_flips.bin")
            env["SKY_BENCH_PRESENT_TRACE"]=str(out/"benchmark_presents.bin")
        env.pop("PS3RECOMP_RSX_SINGLE_PRESENT",None)
        if report.get("runtime_patch",{}).get("benchmark_present_origin_profile")==rsx_descriptor_memo_patch.PRESENT_PROFILE:
            env["SKY_BENCH_ENGINE_PRESENT_TRACE"]=str(out/"benchmark_engine_presents.bin")
    if vertex_worker:
        if report.get("runtime_patch",{}).get("rsx_vertex_worker_profile")!=rsx_benchmark_patch.PROFILE:
            raise ValueError("Build optimized runtime before vertex worker test")
        env["SKY_RSX_VERTEX_WORKER"]="1"
    env.pop("SKY_RSX_VERTEX_FAST",None)
    if vertex_fast:
        if report.get("runtime_patch",{}).get("rsx_vertex_profile")!=rsx_vertex_patch.PROFILE:
            raise ValueError("Build optimized runtime before running vertex preparation test")
        env["SKY_RSX_VERTEX_FAST"]="1"
    env.pop("PS3RECOMP_RSX_TARGET_CHURN",None)
    if rsx_profiler:
        if report.get("runtime_patch",{}).get("rsx_perf_profile")!=rsx_perf_profile.PROFILE:
            raise ValueError("Build optimized runtime before running the RSX profiler")
        env["SKY_RSX_PERF"]="1"
        env["PS3RECOMP_RSX_TARGET_CHURN"]="1"
        print("RSX profiler: sampled wall/thread CPU timing and target churn enabled.",flush=True)
    batch_limit=1024 if batch_1024 else 512
    flush_profile=timeline_test and rsx_batch and not direct_present and not present_thread
    frame_timeline.configure(env,out/"frame_timeline.txt",timeline_test)
    if timeline_test:
        rsx_batch_test.configure(env,rsx_batch,direct=direct_present,present_thread=present_thread,max_draws=batch_limit,flush_profile=flush_profile,snapshot_batch=snapshot_batch,color_init=color_init,texture_retire=texture_retire,color_retire=color_retire,single_present_batch=single_batch)
        if present_thread:
            print("Present thread requested: depth 3; check displayed/dropped counters in addition to guest flips.",flush=True)
        if direct_present:
            print('Direct present requested; use guest flip intervals in Frame Timeline for comparison. Standard FPS counters may be absent.',flush=True)
        print("Vulkan draw batching: "+(f"requested ({batch_limit} max)" if rsx_batch else "disabled control"),flush=True)
    if performance_test:
        # Keep the control test independent of inherited shell settings.
        env["PS3RECOMP_USLEEP_SPIN_US"]="50" if low_latency else "0"
        print("Fast SPU discovery: discovery and policy trace enabled; allocator trace disabled; CPU sampling enabled." if fast_discovery else "Performance test: SPU discovery, policy and allocator trace disabled; CPU sampling enabled.",flush=True)
        print("Guest usleep yield threshold: "+env["PS3RECOMP_USLEEP_SPIN_US"]+" us",flush=True)
    if (auto_confirm or full_boot_input) and (mode != 'boot-assets' or pad_file is None):
        raise ValueError('Startup confirmation requires a timed asset boot with virtual pad')
    if pad_file is not None:
        pad_file = Path(pad_file).resolve(strict=True)
        if len(os.fsencode(pad_file)) >= 512 or not pad_file.is_file():
            raise ValueError("Invalid virtual pad file")
        env["PAD_FILE"] = str(pad_file)
        print("Virtual controller port 0: ready for launcher button presses", flush=True)
    else:
        env.pop("PAD_FILE", None)
    startup_confirm = StartupConfirm(pad_file, menu_sequence=menu_sequence, learn_menu=learn_menu, full_boot=full_boot_input) if (auto_confirm or full_boot_input) else None
    if driver == "auto":
        env.pop("SDL_VIDEODRIVER", None)
    else:
        env["SDL_VIDEODRIVER"] = driver
    print("Runtime patch: " + json.dumps(report.get("runtime_patch")), flush=True)
    args = [str(binary), str(elf)]
    seen = set()
    counts = Counter()
    rsx = Counter()
    missing = Counter()
    spin = Counter()
    started_ns = time.monotonic_ns()
    started = started_ns/1e9
    size = 0
    truncated = False
    timed = threading.Event()
    forced = threading.Event()
    shutdown_lock = threading.Lock()
    shutdown_reason = None
    window_driver = None
    swapchain = None
    scene_observer=benchmark_scene.SceneObserver() if full_boot_input else None
    headless = False
    last_fps = None
    fps_samples = []
    from collections import deque
    tail = deque(maxlen=150)
    last_live = started
    suppressed = 0
    shaders = dict(requested=True, initialized=False, setup_failed=False,
                   translation_errors=0, vulkan_creation_errors=0,
                   pipeline_success_events=0, pipeline_failure_events=0,
                   **shader_build_status(build_dir))
    pipelines = {}
    input_info = dict(virtual_enabled=pad_file is not None, admitted_presses=[], physical_connections=[], physical_input_observed=False, physical_input_samples=[], detection_messages=[], keyboard_fallback_observed=False)
    milestones = MILESTONES + [("guest programs: on (HLSL -> SPIR-V through glslang)", "Guest shaders initialized")]
    if engine == "dispatch":
        milestones = [(token, label) for token, label in milestones if label != "First RSX draw command"]
        milestones.append((" -> ok", "First dispatch pipeline created"))
    print("Guest shaders requested; build metadata: " + json.dumps(shaders), flush=True)
    progress(0, len(milestones), "Starting native process (boot milestones, not game completion)")
    print("Boot log: " + str(out / "boot.log"), flush=True)
    with (out / "boot.log").open("w", encoding="utf-8") as log:
        log.write("[Skyforged] boot_id=" + out.name + " runtime_patch=" + json.dumps(report.get("runtime_patch")) + " spurs_admission=" + ("ready-count" if real_admission else "legacy") + "\n")
        log.write("[Skyforged] runtime_libraries=" + json.dumps(library_info) + "\n")
        if dma_source:
            log.write("[Skyforged] DMA source capture range=" + env["SPU_DMA_RANGE"] + "\n")
        log.flush()
        crash = CrashDebugger(out) if crash_debug and mode != "launch-game" else None
        debugger = Debugger(out) if (detailed or quiet_stall) and mode != "launch-game" else None
        try:
            proc = subprocess.Popen((crash or debugger).wrap(args) if (crash or debugger) else args, cwd=out, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1)
        except BaseException:
            if debugger:
                debugger.close()
            if crash:
                crash.close()
            raise
        observer = BootObserver(out, proc, started, debugger) if detailed and debugger else None
        def shutdown(reason):
            nonlocal shutdown_reason
            with shutdown_lock:
                if proc.poll() is not None or shutdown_reason is not None:
                    return False
                shutdown_reason = reason
                if reason == "time_limit":
                    timed.set()
                print("Boot shutdown requested: " + reason, flush=True)
                try:
                    proc.terminate()
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    forced.set()
                    proc.kill()
                except ProcessLookupError:
                    pass
                return True
        def expire():
            shutdown("time_limit")
        cpu_probe = CPUProbe(proc.pid,started) if performance_test else None
        native_probe = NativeProfile(proc.pid,out) if performance_test else None
        quiet = QuietStall(out, proc, started, debugger, shutdown) if quiet_stall else None
        timer = None
        if mode != "launch-game":
            timer = threading.Timer(seconds, expire)
            timer.daemon = True
            timer.start()
        write_report(out,"session_status.json",{"boot_id":out.name,"state":"running","pid":proc.pid,"runtime_variant":variant})
        if startup_confirm:
            startup_confirm.start()
        for line in proc.stdout:
            if crash and "[boot] dispatching entry" in line:
                crash.start(proc.pid)
            tail.append(line.rstrip()[:500])
            now = time.monotonic()
            if now-last_live >= 5:
                log.flush()
                write_report(out,"fps_samples.json",{"boot_id":out.name,"samples":fps_samples,"partial":True,"note":"Host presentation samples, not verified gameplay FPS."})
                write_report(out,"session_status.json",{"boot_id":out.name,"state":"running","elapsed":round(now-started,2),"last_rsx_fps":last_fps,"counts":dict(counts)})
                last_live=now
            if observer:
                observer.observe(line)
            if quiet:
                quiet.observe(line)
            m = re.search(r"window: SDL video driver '([^']+)'", line)
            if m:
                window_driver = m.group(1)
            m = re.search(r"window swapchain (\d+x\d+, \d+ images, format \d+)", line)
            if m:
                swapchain = m.group(1)
            if "[RSX FPS]" in line:
                last_fps = line.strip()[:300]
                m_fps = re.search(r"display=([0-9.]+) guest=([0-9.]+)", line)
                if m_fps and len(fps_samples)<3600:
                    fps_samples.append({"t": round(time.monotonic()-started, 2), "display": float(m_fps[1]), "guest": float(m_fps[2])})
            if scene_observer:
                scene_observer.observe(line,now-started)
            if startup_confirm:
                startup_confirm.observe_line(line, now-started)
            if "window disabled, continuing headless" in line:
                headless = True
            if size < 16 * 1024 * 1024:
                log.write(line)
                size += len(line.encode("utf-8"))
            elif not truncated:
                log.write("\n[Skyforged] log capped at 16 MiB; counters continue.\n")
                truncated = True
            if '[cellPad] PAD_FILE press ' in line and len(input_info['admitted_presses']) < 256:
                input_info['admitted_presses'].append(line.strip().split('PAD_FILE press ', 1)[1][:20])
            if any(tag in line for tag in ('[cellPad] SDL controller connected','[cellPad] SDL controller reconnected','[cellPad] evdev controller connected')) and len(input_info['physical_connections']) < 32:
                input_info['physical_connections'].append(line.strip()[:250])
            if '[cellPad] physical input port 0 ' in line:
                input_info['physical_input_observed']=True
                if len(input_info['physical_input_samples'])<32:
                    input_info['physical_input_samples'].append(line.strip()[:250])
            if any(tag in line for tag in ('[cellPad] SDL scan:', '[cellPad] SDL unmapped', '[cellPad] SDL initialization failed', '[cellPad] evdev scan:', '[cellPad] SDL controller ')) and len(input_info['detection_messages'])<32:
                input_info['detection_messages'].append(line.strip()[:250])
            if '[cellPad] keyboard fallback active' in line:
                input_info['keyboard_fallback_observed'] = True
            observe_shader_line(line, shaders, pipelines)
            for token, label in milestones:
                if label == "First dispatch pipeline created" and "[rsx engine] pipeline " not in line:
                    continue
                if token in line and label not in seen:
                    seen.add(label)
                    progress(len(seen), len(milestones), label)
            for tag in ("[null-read]", "[null-write]", "[HOTREAD8]", "PM NOT LIFTED", "[fs] open FAIL", "[RSX] unknown method", "[RSX] DRAW_ARRAYS", "[RSX] CLEAR_SURFACE", "vkQueuePresentKHR failed", "vkAcquireNextImageKHR failed", "[sky-spu] bind", "[sky-spu] receive wait", "[sky-spu] receive reply", "[sky-spu-life] stop requested", "[sky-spu-life] reaped", "[sky-spu-life] terminated", "[sky-spu-life] stop timeout", "[sky-task] dispatch", "[sky-memory]", "[sky-alloc] return", "[sky-alloc] loop", "[sky-policy]", "[sky-roaming] verify", "[sky-roaming] mismatch", "[sky-roaming] resolve", "[sky-roaming] image=", "branched into unlifted LS", "[spu-spin]", "[dma-repeat]", "identical transfers"):
                if tag in line:
                    counts[tag] += 1
            m = re.search(r"\[RSX\] unknown method (0x[0-9A-Fa-f]+)", line)
            if m:
                rsx[m.group(1)] += 1
            m = re.search(r"PM NOT LIFTED \(fp=(0x[0-9A-Fa-f]+) size=(\d+)", line)
            if m:
                missing[m.group(1) + ":" + m.group(2)] += 1
            m = re.search(r"\[HOTREAD8\].*guest-fn=(0x[0-9A-Fa-f]+)", line)
            if m:
                spin[m.group(1)] += 1
            # Repeated waits can flood the launcher; full log is retained up to cap.
            if line.startswith(("[fs] read ", "        from /dev_", "[WAIT]", "[spurs-pm] RUN#", "[spurs-pm] END", "[spurs-pm] DMA", "[spurs-pm] exit-to-kernel", "[evt] port_send(")):
                suppressed += 1
                if suppressed > 20 and suppressed % 1000 != 0:
                    continue
            if "[HOTREAD8]" not in line or counts["[HOTREAD8]"] <= 10 or counts["[HOTREAD8]"] % 500 == 0:
                print(line, end="", flush=True)
        if startup_confirm:
            startup_confirm.close()
        code = proc.wait()
        cpu_report = cpu_probe.finish() if cpu_probe else None
        native_report = native_probe.finish() if native_probe else None
        if native_report is not None:
            write_report(out,"native_performance.json",native_report)
            print("Native sampling: "+native_report["status"],flush=True)
        if cpu_report is not None:
            write_report(out,"cpu_performance.json",cpu_report)
        import signal
        sig = None
        if code < 0:
            try: sig = signal.Signals(-code).name
            except ValueError: sig = str(-code)
        write_report(out,"session_status.json",{"boot_id":out.name,"state":"exited","return_code":code,"signal":sig,"timed_out":timed.is_set(),"forced_kill":forced.is_set(),"elapsed":round(time.monotonic()-started,2)})
        (out/"boot_tail.txt").write_text("\n".join(tail)+"\n",encoding="utf-8")
        if timer:
            timer.cancel()
            timer.join()
        crash_result = crash.finish() if crash else None
        observation = observer.finish() if observer else None
        quiet_result = quiet.finish() if quiet else None
        if observation and observation.get("stall"):
            print("Stall diagnostics: "+json.dumps(observation["stall"]), flush=True)
    shaders["distinct_successful_pipelines"] = sum(pipelines.values())
    shaders["distinct_failed_pipelines"] = sum(not ok for ok in pipelines.values())
    shaders["status"] = ("initialized" if shaders["initialized"] else
                         "setup_failed" if shaders["setup_failed"] else "not_observed")
    if not shaders["initialized"]:
        print("Guest shader initialization not observed. Check CMake glslang and translation build flag; a rebuild may be required.", flush=True)
    print("Shader diagnostics: " + json.dumps(shaders), flush=True)
    write_report(out, "fps_samples.json", {"boot_id":out.name,"samples":fps_samples,"note":"Host presentation samples, not verified gameplay FPS."})
    if startup_confirm:
        input_info["startup_confirm"] = startup_confirm.report()
    summary = dict(mode=mode, boot_id=out.name, optimization=report.get("optimization","O0"), diagnostics_mode="rsx-affinity-test" if rsx_affinity else "rsx-vertex-reuse-test" if vertex_reuse else "rsx-remap-fast-test" if remap_fast else "rsx-packed-simd-test" if packed_simd else "rsx-snorm-simd-test" if snorm_simd else "rsx-vertex-stage-test" if vertex_stage else "rsx-gpu-timestamp-test" if gpu_timestamp else "rsx-single-batch-1024-test" if single_batch else "rsx-single-pipeline-test" if single_present and pipeline_memo else "rsx-single-present-test" if single_present else "rsx-descriptor-memo-test" if descriptor_memo else "rsx-pipeline-memo-test" if pipeline_memo else "rsx-vertex-worker-test" if vertex_worker else "rsx-inflight-test" if inflight else "rsx-vertex-test" if vertex_fast else "rsx-color-retire-test" if color_retire else "rsx-profiler" if rsx_profiler else "fast-spu-discovery" if fast_discovery else "rsx-texture-retire-test" if texture_retire else "rsx-color-init-test" if color_init else "rsx-snapshot-batch-test" if snapshot_batch else "rsx-batch-1024-test" if batch_1024 else "rsx-present-thread-test" if present_thread else "rsx-direct-test" if direct_present else "rsx-batch-test" if rsx_batch else "timeline-test" if timeline_test else "low-latency-test" if low_latency else "performance-test" if performance_test else "quiet-stall" if quiet else "crash" if crash else "detailed" if detailed and mode != "launch-game" else "quiet", crash_debugger=crash_result, quiet_stall=quiet_result, shutdown_reason=shutdown_reason, fps_sample_count=len(fps_samples), launcher_lines_suppressed=suppressed, runtime_variant=variant, spurs_admission="ready-count" if real_admission else "legacy", runtime_patch=report.get("runtime_patch"), runtime_libraries=library_info, detailed_diagnostics=observation, return_code=code, exit_signal=sig, elapsed_seconds=round(time.monotonic()-started),
                   timed_out=timed.is_set(), forced_kill=forced.is_set(),
                   duration_limit=seconds if mode != "launch-game" else None,
                   requested_driver=driver, actual_window_driver=window_driver,
                   window_requested=True, swapchain=swapchain, headless_fallback=headless,
                   visible_window_verified=False, requested_rsx_engine=engine, last_rsx_fps=last_fps,
                   shaders=shaders, input=input_info, frame=frame_summary(out / 'frame.ppm'), milestones=sorted(seen),
                   counts=dict(counts), unknown_rsx=dict(rsx), missing_spu=dict(missing),
                   spin_functions=dict(spin), log_truncated=truncated, gameplay_verified=False)
    if timeline_test or fast_launch:
        try:
            with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
                summary["rsx_batch"]=rsx_batch_test.summarize(lines,rsx_batch or fast_launch,direct=direct_present,present_thread=present_thread,max_draws=batch_limit,flush_profile=flush_profile,snapshot_batch=snapshot_batch,color_init=color_init,texture_retire=texture_retire,color_retire=color_retire)
            print("RSX batch: "+json.dumps(summary["rsx_batch"]),flush=True)
        except OSError as error:
            summary["rsx_batch"]={"requested":rsx_batch or fast_launch,"activation":"unavailable","reason":str(error)[:240]}
    if rsx_profiler:
        try:
            with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
                summary["rsx_inflight"]=rsx_inflight_patch.summarize(lines)
                summary["rsx_inflight"]["requested"]=inflight
        except OSError:
            summary["rsx_inflight"]={"requested":inflight,"enabled":False,"submitted":0,"final":False}
        try:
            with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
                profile=rsx_perf_profile.summarize(lines,elapsed_seconds=summary['elapsed_seconds'])
        except OSError as error:
            profile={"schema":1,"status":"unavailable","reason":str(error)[:240]}
        write_report(out,"rsx_performance_report.json",profile)
        summary["rsx_performance"]={"status":profile["status"],"stages":len(profile.get("stages",[]))}
        print("RSX profiler: "+json.dumps(summary["rsx_performance"]),flush=True)
    if timeline_test:
        try:
            trace=frame_timeline.summarize(out/"frame_timeline.txt")
        except (OSError,ValueError,RuntimeError) as error:
            trace={"schema":1,"status":"unavailable","reason":str(error)[:240]}
        write_report(out,"frame_timeline_report.json",trace)
        summary["frame_timeline"]={k:trace[k] for k in ("status","parsed_spans","dropped","guest_flips","host_presents","reason") if k in trace}
        print("Frame timeline: "+json.dumps(summary["frame_timeline"]),flush=True)
    if performance_test:
        summary["timer_test"]={"requested_usleep_spin_us":50 if low_latency else 0,"note":"Existing upstream deadline-yield option; requested guest delay unchanged. Confirm activation in boot log."}
    if cpu_report is not None:
        summary["cpu_performance"]={"sample_count":cpu_report["sample_count"]}
    if native_report is not None:
        summary["native_performance"]={"status":native_report["status"]}
    # Scan only the verified local ELF after execution; never modify the runtime.
    try:
        _, elf_data = verified_elf(elf)
        with (out / "boot.log").open(encoding="utf-8", errors="replace") as lines:
            signature_report = scan_spu_signatures(elf_data, lines)
        write_report(out, "spu_signature_report.json", signature_report)
        summary["spu_signature_scan"] = {k: signature_report[k] for k in ("observed_samples", "unique_entry_signatures", "analyzed_entry_signatures", "matched_entry_signatures", "candidate_count")}
        print("SPU signature scan: " + json.dumps(summary["spu_signature_scan"]), flush=True)
        if env.get("SKY_SPU_DISCOVERY"):
            with (out / "boot.log").open(encoding="utf-8",errors="replace") as lines:
                discovery=discover_spu(elf_data,lines)
            write_report(out,"spu_discovery_report.json",discovery)
            catalog=update_catalog(run,out.name,discovery)
            summary["spu_discovery"]={k:catalog.get(k,0) for k in ("entry_count","unique_candidates","latest_sample_count","latest_dma_ranges")}
            print("SPU discovery: "+json.dumps(summary["spu_discovery"]),flush=True)
    except (OSError, ValueError, RuntimeError) as error:
        print("SPU signature scan unavailable: " + str(error), flush=True)
    if scene_observer:
        summary["benchmark_scene"]=scene_observer.report()
    if full_boot_input and "SKY_BENCH_FLIP_TRACE" in env:
        summary["benchmark_cadence_origin_ns"]=started_ns
    if single_present:
        with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
            summary["single_present"]=rsx_single_present_patch.summarize(lines)
    if rsx_affinity:
        with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
            summary["rsx_affinity"]=rsx_affinity_patch.summarize(lines)
        summary["rsx_affinity"]["requested_cpu"]=int(env[rsx_affinity_patch.ENV])
    if gpu_timestamp:
        with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
            gpu_meta=gpu_timestamp_report.metadata(lines)
        gpu_report=gpu_timestamp_report.summarize(out/gpu_timestamp_report.TRACE,started_ns,gpu_meta)
        write_report(out,gpu_timestamp_report.REPORT,gpu_report)
        summary["gpu_timestamp"]=gpu_report
    if rsx_profiler:
        with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
            summary["snorm_simd"]=rsx_snorm_simd_patch.summarize(lines)
        with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
            summary["packed_simd"]=rsx_packed_simd_patch.summarize(lines)
        with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
            summary["remap_fast"]=rsx_remap_fast_patch.summarize(lines)
        with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
            summary["vertex_reuse"]=rsx_vertex_reuse_patch.summarize(lines)
    if vertex_stage:
        with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
            vertex_meta=vertex_stage_report.metadata(lines)
        vertex_report=vertex_stage_report.summarize(out/vertex_stage_report.TRACE,started_ns,vertex_meta)
        write_report(out,vertex_stage_report.REPORT,vertex_report)
        summary["vertex_stage"]=vertex_report
    if descriptor_memo:
        with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
            summary["descriptor_memo"]=rsx_descriptor_memo_patch.summarize(lines)
    if pipeline_memo:
        with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
            summary["pipeline_memo"]=rsx_pipeline_memo_patch.summarize(lines)
    if vertex_worker:
        with (out/"boot.log").open(encoding="utf-8",errors="replace") as lines:
            summary["vertex_worker"]=rsx_benchmark_patch.summarize(lines)
    if checkpoint:
        summary["benchmark_checkpoint"] = checkpoint
    write_report(out, "boot_status.json", summary)
    write_report(run, "boot_status.json", summary)
    try:
        export(run, boot_dir=out)
        print("Diagnostics ZIP ready: " + str(run/"skyforged_latest_boot.zip"), flush=True)
    except (OSError, ValueError, RuntimeError) as error:
        print("Automatic diagnostics export failed: " + str(error), flush=True)
    if (code != 0 and not timed.is_set() and shutdown_reason != "stall_capture") or "Guest PPU entry running" not in seen:
        raise RuntimeError("Boot stopped before completion; inspect boot.log.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare-assets", "boot-empty", "boot-assets", "launch-game", "extract-workload"])
    parser.add_argument("run", type=Path)
    parser.add_argument("--elf", default="")
    parser.add_argument("--disc", default="")
    parser.add_argument("--update", default="")
    parser.add_argument("--seconds", type=int, choices=[30,60,120,180,300], default=30)
    parser.add_argument("--driver", choices=["auto","x11","wayland"], default="auto")
    parser.add_argument("--engine", choices=["vtable","dispatch"], default="vtable")
    parser.add_argument("--pad-file", type=Path)
    parser.add_argument("--variant", choices=tuple(RUNTIMES), default="baseline")
    parser.add_argument("--detailed", action="store_true")
    parser.add_argument("--crash-debug", action="store_true")
    parser.add_argument("--real-admission", action="store_true")
    parser.add_argument("--quiet-stall", action="store_true")
    parser.add_argument("--dma-source", action="store_true")
    parser.add_argument("--performance-test", action="store_true")
    parser.add_argument("--low-latency-test", action="store_true")
    parser.add_argument("--timeline-test", action="store_true")
    parser.add_argument("--rsx-batch-test", action="store_true")
    parser.add_argument("--rsx-direct-test", action="store_true")
    parser.add_argument("--rsx-present-thread-test", action="store_true")
    parser.add_argument("--rsx-batch-1024-test", action="store_true")
    parser.add_argument("--rsx-snapshot-batch-test", action="store_true")
    parser.add_argument("--rsx-color-init-test", action="store_true")
    parser.add_argument("--rsx-texture-retire-test", action="store_true")
    parser.add_argument("--fast-spu-discovery", action="store_true")
    parser.add_argument("--rsx-profiler", action="store_true")
    parser.add_argument("--rsx-color-retire-test", action="store_true")
    parser.add_argument("--rsx-vertex-test", action="store_true")
    parser.add_argument("--rsx-inflight-test", action="store_true")
    parser.add_argument("--auto-confirm-startup", action="store_true")
    parser.add_argument("--learn-menu", action="store_true")
    parser.add_argument("--menu-sequence", type=Path)
    parser.add_argument("--benchmark-checkpoint")
    parser.add_argument("--full-boot-input", action="store_true")
    parser.add_argument("--rsx-vertex-worker-test", action="store_true")
    parser.add_argument("--rsx-pipeline-memo-test", action="store_true")
    parser.add_argument("--rsx-descriptor-memo-test", action="store_true")
    parser.add_argument("--rsx-single-present-test", action="store_true")
    parser.add_argument("--rsx-gpu-timestamp-test", action="store_true")
    parser.add_argument("--rsx-vertex-stage-test", action="store_true")
    parser.add_argument("--rsx-snorm-simd-test", action="store_true")
    parser.add_argument("--rsx-packed-simd-test", action="store_true")
    parser.add_argument("--rsx-remap-fast-test", action="store_true")
    parser.add_argument("--rsx-vertex-reuse-test", action="store_true")
    parser.add_argument("--rsx-affinity-test", action="store_true")
    a = parser.parse_args()
    if a.quiet_stall and (a.detailed or a.crash_debug):
        parser.error("Choose one diagnostic mode.")
    if a.detailed and a.crash_debug:
        parser.error("Choose either detailed stall diagnostics or quiet crash capture.")
    try:
        run = completed_run(a.run)
        if a.action == "prepare-assets":
            prepare(run, a.disc, a.update)
        elif a.action == "extract-workload":
            workload(run, a.elf)
        else:
            boot(run, a.elf, a.action, a.seconds, a.driver, a.engine, a.pad_file, a.variant, a.detailed, a.crash_debug, a.real_admission, a.quiet_stall, a.dma_source, a.performance_test, a.low_latency_test, a.timeline_test, a.rsx_batch_test, a.rsx_direct_test, a.rsx_present_thread_test, a.rsx_batch_1024_test, a.rsx_snapshot_batch_test, a.rsx_color_init_test, a.rsx_texture_retire_test, a.fast_spu_discovery, a.rsx_profiler, a.rsx_color_retire_test, a.rsx_vertex_test, a.auto_confirm_startup, json.loads(a.menu_sequence.read_text()) if a.menu_sequence else None, a.learn_menu, a.rsx_inflight_test, a.benchmark_checkpoint, a.full_boot_input, a.rsx_vertex_worker_test, a.rsx_pipeline_memo_test, a.rsx_descriptor_memo_test, a.rsx_single_present_test, a.rsx_gpu_timestamp_test, a.rsx_vertex_stage_test, a.rsx_snorm_simd_test, a.rsx_packed_simd_test, a.rsx_remap_fast_test, a.rsx_vertex_reuse_test, a.rsx_affinity_test)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
        parser.exit(1, f"Skyforged: {e}\n")


if __name__ == "__main__":
    main()
