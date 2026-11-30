"""Configure and build the upstream Linux port template without running the game."""
import argparse
import json
import shutil
import subprocess
from pathlib import Path
from validate_build import completed_run, check_upstream, write_report
from progress import progress
from boot_probe import shader_build_status
from recompile import ROOT


def runtime_probe(run, upstream, build, policy=False):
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
    try:
        cmake, cc, cxx = (shutil.which(x) for x in ("cmake", "clang", "clang++"))
        if not (cmake and cc and cxx):
            raise RuntimeError("Requires cmake, clang and clang++ on PATH. SPU musttail requires Clang. No host packages changed.")
        port = run / ("runtime_port_policy" if policy else "runtime_port")
        if not port.exists():
            shutil.copytree(upstream / "templates/project", port)
        build_dir = run / ("runtime_build_policy" if policy else "runtime_build")
        total = 2 if build else 1
        progress(0, total, "Configure native runtime (Vulkan)")
        cmd = [cmake, "-S", str(port), "-B", str(build_dir),
               "-DCMAKE_C_COMPILER=" + cc, "-DCMAKE_CXX_COMPILER=" + cxx,
               "-DPS3RECOMP_DIR=" + str(upstream), "-DRECOMP_DIR=" + str(run / "generated"),
               "-DSPU_DIR=" + str(spu), "-DPORT_ENABLE_SPU=ON",
               "-DPS3RECOMP_RSX_VULKAN=ON", "-DPS3RECOMP_BUILD_TESTS=OFF",
               "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON", "-DCMAKE_BUILD_TYPE=Debug", "-DCMAKE_C_FLAGS_DEBUG=-O0 -g0",
               "-DCMAKE_CXX_FLAGS_DEBUG=-O0 -g0"]
        subprocess.run(cmd, check=True)
        report["configured"] = True
        report["shader_build"] = shader_build_status(build_dir)
        print("Shader build metadata: " + json.dumps(report["shader_build"]), flush=True)
        if report["shader_build"]["translation_build_flag"] is not True:
            print("Guest shader translation not confirmed. Check glslang-devel and spirv-tools-devel before building.", flush=True)
        progress(1, total, "Native runtime configured")
        if build:
            subprocess.run([cmake, "--build", str(build_dir), "--parallel", "1",
                            "--target", "MyGameRecomp"], check=True)
            report["linked"] = True
            progress(2, total, "Native port target linked")
        report["result"] = "completed"
    except Exception as error:
        report["result"] = "failed"
        report["error"] = str(error)
        raise
    finally:
        write_report(run, "policy_runtime_status.json" if policy else "runtime_build_status.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--upstream", type=Path, default=ROOT / "local/ps3recomp")
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--policy", action="store_true")
    args = parser.parse_args()
    try:
        runtime_probe(completed_run(args.run), args.upstream.resolve(), args.build, args.policy)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Skyforged: {error}\n")


if __name__ == "__main__":
    main()
