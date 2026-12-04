"""Configure and build the upstream Linux port template without running the game."""
import argparse
import json
import os
import spu_event_patch
import allocator_trace
import memory_accounting_patch
import fast_build
from portable_tools import runtime_tools
import policy_trace_patch
import roaming_spu
import controller_patch
import rsx_flush_patch
import rsx_perf_profile
import rsx_vertex_patch
import rsx_inflight_patch
import rsx_benchmark_patch
import rsx_pipeline_memo_patch
import rsx_descriptor_memo_patch
import rsx_single_present_patch
import rsx_affinity_patch
import rsx_gpu_timestamp_patch
import rsx_vertex_stage_patch
import rsx_snorm_simd_patch
import rsx_packed_simd_patch
import rsx_remap_fast_patch
import rsx_vertex_reuse_patch
import spu_batch
import spu_image2_entry
from build_monitor import BuildMonitor
import shutil
import subprocess
from pathlib import Path
from validate_build import completed_run, check_upstream, write_report
from progress import progress
from boot_probe import shader_build_status
from recompile import ROOT


def runtime_probe(run, upstream, build, policy=False, optimized=False, jobs=1, elf=None):
    if optimized and not elf:
        raise ValueError('Select the verified decrypted 1.10 EBOOT.elf for the roaming SPU lift.')
    if optimized and not policy:
        raise ValueError('Optimized build requires the SPU policy candidate.')
    check_upstream(upstream)
    status = json.loads((run / "status.json").read_text())
    if status.get("lift_profile") != "bounded-timebase-v1":
        raise ValueError("Select the experimental fixed lift first.")
    validation = json.loads((run / "ppu_validation.json").read_text())
    if validation.get("schema") != 2 or validation.get("marker_counts", {}).get("unsupported_spr") != 0:
        raise ValueError("Validate this lift and review remaining SPR markers first.")
    spu = run / ("spu_policy_candidate" if policy else "spu_lifted")
    if policy:
        candidate = json.loads((run / "policy_status.json").read_text())
        if candidate.get("result") != "completed" or not candidate.get("registered_source"):
            raise ValueError("Generate the experimental policy candidate first.")
        if not (spu / "jobmods_register.c").is_file():
            raise ValueError("Experimental policy registry missing.")
    if not (spu / "spu_workloads.c").is_file() or len(list(spu.glob("*/spu_recomp.c"))) != (4 if policy else 3):
        raise ValueError("Generate the three embedded SPU programs for this lift first.")
    report = dict(configured=False, linked=False, execution_verified=False,
                  profile="bounded-timebase-v1", backend="Vulkan", variant="policy" if policy else "baseline", result="started")
    report["variant"] = "optimized" if optimized else report["variant"]
    report["optimization"] = "O1" if optimized else "O0"
    report["compiler_jobs"] = jobs
    previous = None
    monitor = None
    status_path = run / ("optimized_runtime_status.json" if optimized else "policy_runtime_status.json" if policy else "runtime_build_status.json")
    build_dir = run / ("runtime_build_optimized" if optimized else "runtime_build_policy" if policy else "runtime_build")
    binary = build_dir / "MyGameRecomp"
    backup = build_dir / ("MyGameRecomp.pre-inflight" if optimized else "MyGameRecomp.pre-event-fix")
    backup_status = run / ("optimized_pre_inflight_status.json" if optimized else "policy_pre_event_status.json")
    if policy and status_path.is_file():
        previous = json.loads(status_path.read_text())
    if optimized and previous and previous.get("runtime_patch",{}).get("rsx_inflight_profile")==rsx_inflight_patch.PROFILE:
        backup=build_dir/"MyGameRecomp.pre-vertex-worker"
        backup_status=run/"optimized_pre_vertex_worker_status.json"
    if optimized and previous and previous.get("runtime_patch",{}).get("rsx_vertex_worker_profile")==rsx_benchmark_patch.PROFILE:
        backup=build_dir/"MyGameRecomp.pre-pipeline-memo"
        backup_status=run/"optimized_pre_pipeline_memo_status.json"
    if optimized and previous and previous.get("runtime_patch",{}).get("rsx_pipeline_memo_profile")==rsx_pipeline_memo_patch.PROFILE:
        backup=build_dir/"MyGameRecomp.pre-descriptor-memo"
        backup_status=run/"optimized_pre_descriptor_memo_status.json"
    if optimized and previous and previous.get("runtime_patch",{}).get("rsx_descriptor_memo_profile")==rsx_descriptor_memo_patch.PROFILE:
        backup=build_dir/"MyGameRecomp.pre-single-present"
        backup_status=run/"optimized_pre_single_present_status.json"
    if optimized and previous and previous.get("runtime_patch",{}).get("rsx_single_present_profile")==rsx_single_present_patch.PROFILE:
        backup=build_dir/"MyGameRecomp.pre-gpu-timestamp"
        backup_status=run/"optimized_pre_gpu_timestamp_status.json"
    # Retain the proven pre-render-pass executable when rolling back 0.0.85/86.
    # Never archive either regressed build as a new known-good fallback.
    if optimized and ((build_dir/"MyGameRecomp.pre-render-pass").is_file() or
                      (previous and previous.get("runtime_patch",{}).get("rsx_render_pass_profile"))):
        backup=build_dir/"MyGameRecomp.pre-render-pass"
        backup_status=run/"optimized_pre_render_pass_status.json"
    if optimized and previous and previous.get("runtime_patch",{}).get("rsx_gpu_timestamp_profile")==rsx_gpu_timestamp_patch.PROFILE and not previous.get("runtime_patch",{}).get("rsx_render_pass_profile"):
        backup=build_dir/"MyGameRecomp.pre-vertex-stage"
        backup_status=run/"optimized_pre_vertex_stage_status.json"
    if optimized and previous and previous.get("runtime_patch",{}).get("rsx_vertex_stage_profile")==rsx_vertex_stage_patch.PROFILE:
        backup=build_dir/"MyGameRecomp.pre-snorm-simd"
        backup_status=run/"optimized_pre_snorm_simd_status.json"
    if optimized and previous and previous.get("runtime_patch",{}).get("rsx_snorm_simd_profile")==rsx_snorm_simd_patch.PROFILE:
        backup=build_dir/"MyGameRecomp.pre-packed-simd"
        backup_status=run/"optimized_pre_packed_simd_status.json"
    if optimized and previous and previous.get("runtime_patch",{}).get("rsx_packed_simd_profile")==rsx_packed_simd_patch.PROFILE:
        backup=build_dir/"MyGameRecomp.pre-remap-fast"
        backup_status=run/"optimized_pre_remap_fast_status.json"
    if optimized and previous and previous.get("runtime_patch",{}).get("rsx_remap_fast_profile")==rsx_remap_fast_patch.PROFILE:
        backup=build_dir/"MyGameRecomp.pre-vertex-reuse"
        backup_status=run/"optimized_pre_vertex_reuse_status.json"
    if optimized and previous and previous.get("runtime_patch",{}).get("rsx_vertex_reuse_profile")==rsx_vertex_reuse_patch.PROFILE:
        backup=build_dir/"MyGameRecomp.pre-rsx-affinity"
        backup_status=run/"optimized_pre_rsx_affinity_status.json"
    # A missing tool must not overwrite the last linked runtime's status.
    cmake, cc, cxx = runtime_tools()
    try:
        if optimized and build:
            monitor=BuildMonitor(run,jobs)
        port = run / ("runtime_port_optimized" if optimized else "runtime_port_policy" if policy else "runtime_port")
        if not port.exists():
            shutil.copytree(upstream / "templates/project", port)
        if policy:
            # Preserve the last known pre-overlay executable, without replacing
            # it on retries. The separate baseline remains untouched.
            if binary.is_file() and previous and previous.get("linked") and not backup.exists() and ((not previous.get("runtime_patch",{}).get("rsx_render_pass_profile") and not previous.get("runtime_patch",{}).get("rsx_affinity_profile")) if optimized else not previous.get("runtime_patch")):
                tmp = backup.with_suffix(".tmp")
                shutil.copy2(binary, tmp)
                os.replace(tmp, backup)
                write_report(run, backup_status.name, previous)
            report["runtime_patch"] = spu_event_patch.prepare(upstream, port, lifecycle=optimized, gameplay=optimized, memory_accounting=optimized, policy_trace=optimized, roaming=optimized, rsx_profile=optimized)
            print("SPU event patch prepared.", flush=True)
            if optimized:
                report["runtime_patch"]["allocator_trace"] = allocator_trace.prepare(run, port)
                print("Allocator trace overlay: " + json.dumps(report["runtime_patch"]["allocator_trace"]), flush=True)
                report["runtime_patch"]["memory_accounting"] = memory_accounting_patch.prepare_loader(upstream,port)
                print("Reference memory accounting: " + json.dumps(report["runtime_patch"]["memory_accounting"]), flush=True)
                report["runtime_patch"]["performance"] = "sampled-task-log-v1"
                report["runtime_patch"]["controller"] = controller_patch.PROFILE
                report["runtime_patch"]["rsx_flush_profile"] = rsx_flush_patch.PROFILE
                report["runtime_patch"]["rsx_perf_profile"] = rsx_perf_profile.PROFILE
                report["runtime_patch"]["rsx_vertex_profile"] = rsx_vertex_patch.PROFILE
                report["runtime_patch"]["rsx_inflight_profile"] = rsx_inflight_patch.PROFILE
                report["runtime_patch"]["rsx_vertex_worker_profile"] = rsx_benchmark_patch.PROFILE
                report["runtime_patch"]["benchmark_window_profile"] = rsx_benchmark_patch.WINDOW_PROFILE
                report["runtime_patch"]["rsx_pipeline_memo_profile"] = rsx_pipeline_memo_patch.PROFILE
                report["runtime_patch"]["benchmark_cadence_profile"] = rsx_pipeline_memo_patch.CADENCE_PROFILE
                report["runtime_patch"]["rsx_descriptor_memo_profile"] = rsx_descriptor_memo_patch.PROFILE
                report["runtime_patch"]["benchmark_present_origin_profile"] = rsx_descriptor_memo_patch.PRESENT_PROFILE
                rsx_single_present_patch.prepare(port)
                rsx_affinity_patch.prepare(port)
                report["runtime_patch"]["rsx_affinity_profile"] = rsx_affinity_patch.PROFILE
                report["runtime_patch"]["rsx_single_present_profile"] = rsx_single_present_patch.PROFILE
                report["runtime_patch"]["rsx_gpu_timestamp_profile"] = rsx_gpu_timestamp_patch.PROFILE
                report["runtime_patch"]["rsx_vertex_stage_profile"] = rsx_vertex_stage_patch.PROFILE
                report["runtime_patch"]["rsx_snorm_simd_profile"] = rsx_snorm_simd_patch.PROFILE
                report["runtime_patch"]["rsx_packed_simd_profile"] = rsx_packed_simd_patch.PROFILE
                report["runtime_patch"]["rsx_remap_fast_profile"] = rsx_remap_fast_patch.PROFILE
                report["runtime_patch"]["rsx_vertex_reuse_profile"] = rsx_vertex_reuse_patch.PROFILE
                report["runtime_patch"]["policy_trace"] = policy_trace_patch.PROFILE
                progress(0,4,"Generate or reuse verified roaming SPU sources")
                report["runtime_patch"]["roaming_spu"]=roaming_spu.prepare(upstream,port,elf)
                print("Roaming SPU: "+json.dumps(report["runtime_patch"]["roaming_spu"]),flush=True)
                report["runtime_patch"]["spu_batch"]=spu_batch.prepare(upstream,port,elf)
                print("SPU discovery batch: "+json.dumps(report["runtime_patch"]["spu_batch"]),flush=True)
                report["runtime_patch"]["image2_entry"]=spu_image2_entry.prepare(upstream,port,spu,elf)
                print("SPU image 2: "+json.dumps(report["runtime_patch"]["image2_entry"]),flush=True)
                fast_build.prepare(port)
                report["build_plan"] = {"requested":jobs,"queued_worker_limit":fast_build.worker_limit(jobs),
                    "heavy_job_limit":4,"admission":"per-file-memory-gate","initial_available_mib":fast_build.choose(jobs)["available_mib"]}
                report["linker"] = fast_build.linker(cxx)
                print("Adaptive build: " + json.dumps(report["build_plan"]) + "; linker=" + report["linker"], flush=True)
        total = (4 if optimized else 2) if build else (2 if optimized else 1)
        offset = 1 if optimized else 0
        progress(offset, total, "Configure native runtime (Vulkan)")
        cmd = [cmake, "-S", str(port), "-B", str(build_dir),
               "-DCMAKE_C_COMPILER=" + cc, "-DCMAKE_CXX_COMPILER=" + cxx,
               "-DPS3RECOMP_DIR=" + str(upstream), "-DRECOMP_DIR=" + str(run / "generated"),
               "-DSPU_DIR=" + str(spu), "-DPORT_ENABLE_SPU=ON",
               "-DPS3RECOMP_RSX_VULKAN=ON", "-DPS3RECOMP_BUILD_TESTS=OFF",
               "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON", "-DCMAKE_BUILD_TYPE=Debug",
               "-DCMAKE_C_FLAGS_DEBUG=" + ("-O1 -g0" if optimized else "-O0 -g0"),
               "-DCMAKE_CXX_FLAGS_DEBUG=" + ("-O1 -g0" if optimized else "-O0 -g0")]
        if optimized:
            cmd.append("-DSKYFORGED_USE_LLD=" + ("ON" if report["linker"]=="lld" else "OFF"))
            wrapper=str(Path(__file__).with_name("build_monitor.py").resolve())
            import sys
            for lang in ("C","CXX"):
                cmd.append(f"-DCMAKE_{lang}_COMPILER_LAUNCHER={sys.executable};{wrapper};compile")
                cmd.append(f"-DCMAKE_{lang}_LINKER_LAUNCHER={sys.executable};{wrapper};link")
        if monitor: monitor.stage("Configure")
        subprocess.run(cmd, check=True)
        report["configured"] = True
        report["shader_build"] = shader_build_status(build_dir)
        print("Shader build metadata: " + json.dumps(report["shader_build"]), flush=True)
        if report["shader_build"]["translation_build_flag"] is not True:
            print("Guest shader translation not confirmed. Check glslang-devel and spirv-tools-devel before building.", flush=True)
        progress(1+offset, total, "Native runtime configured")
        if build:
            if optimized:
                if monitor: monitor.stage("Runtime SDK")
                subprocess.run([cmake,"--build",str(build_dir),"--parallel",str(fast_build.worker_limit(jobs)),
                                "--target","ps3recomp_runtime"],check=True)
                progress(2+offset,total,"SDK runtime compiled; checking PPU/SPU and linking")
                # Re-evaluate free RAM before entering the heavy generated target.
                final_plan=fast_build.choose(jobs)
                report["build_plan"]["final_available_mib"]=final_plan["available_mib"]
                parallel=fast_build.worker_limit(jobs)
                report["build_plan"]["admission_limit"]=parallel
                if monitor: monitor.stage("PPU / SPU and link")
                print("Final target jobs: "+str(parallel),flush=True)
            else:
                parallel=1
            command=[cmake,"--build",str(build_dir),"--parallel",str(parallel),"--target","MyGameRecomp"]
            try:
                subprocess.run(command,check=True)
            except subprocess.CalledProcessError:
                if not optimized or report["linker"]!="lld":
                    raise
                # A tiny linker probe is not proof that the huge executable links.
                # Retry once with the prior linker; keep compiled objects.
                print("Fast-link build failed; retrying with default linker.",flush=True)
                cmd=[("-DSKYFORGED_USE_LLD=OFF" if a.startswith("-DSKYFORGED_USE_LLD=") else a) for a in cmd]
                if monitor: monitor.stage("Linker fallback")
                subprocess.run(cmd,check=True)
                report["linker"]="default-fallback"
                subprocess.run(command,check=True)
            report["linked"] = True
            progress(total, total, "Native port target linked")
        report["result"] = "completed"
    except Exception as error:
        report["result"] = "failed"
        report["error"] = str(error)
        if policy and backup.is_file() and backup_status.is_file():
            try:
                restored = binary.with_suffix(".restore")
                shutil.copy2(backup, restored)
                os.replace(restored, binary)
                report["previous_binary_restored"] = True
                previous = json.loads(backup_status.read_text())
                print("Experimental build failed; pre-event executable restored.", flush=True)
            except OSError:
                report["previous_binary_restored"] = False
        raise
    finally:
        if monitor:
            try:
                monitor.finish(report["result"])
                report["build_monitor"]=json.loads((run/"build_live.json").read_text())
            except (OSError,ValueError) as error:
                print("Build monitor finalization: "+str(error),flush=True)
        if optimized:
            write_report(run, "adaptive_build_status.json", report)
        elif policy:
            write_report(run, "event_patch_build_status.json", report)
        write_report(run, status_path.name, previous if report.get("previous_binary_restored") else report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--upstream", type=Path, default=ROOT / "local/ps3recomp")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--policy", action="store_true")
    parser.add_argument("--optimized", action="store_true")
    parser.add_argument("--elf", default=None)
    parser.add_argument("--jobs", type=int, choices=[1,2,4,8,12], default=1)
    args = parser.parse_args()
    try:
        runtime_probe(completed_run(args.run), args.upstream.resolve(), args.build, args.policy, args.optimized, args.jobs, args.elf)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Skyforged: {error}\n")


if __name__ == "__main__":
    main()
