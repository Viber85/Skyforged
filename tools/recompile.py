"""Run a pinned ps3recomp pipeline locally. No game code is uploaded."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
if __package__:
    from .progress import progress
else:
    from progress import progress

PIN = "e85647a33ce5f9391788f0e3f52ab395a7fe6a89"
GAME_SHA = "77f6024f89a7de4ab8e397209309a2f5df575b9b1731dc5f610e5223a3a19f15"
ROOT = Path(__file__).resolve().parents[1]


def verify(elf, upstream):
    if hashlib.sha256(elf.read_bytes()).hexdigest() != GAME_SHA:
        raise ValueError("Unsupported ELF; expected BCES00078 APP_VER 01.10.")
    revision = subprocess.check_output(["git", "-C", str(upstream), "rev-parse", "HEAD"], text=True).strip()
    if revision != PIN:
        raise ValueError("Wrong ps3recomp revision; see docs/recompiler.md.")
    if subprocess.check_output(["git", "-C", str(upstream), "status", "--porcelain", "--untracked-files=no"], text=True).strip():
        raise ValueError("Upstream tracked files have local changes.")


def run_stage(upstream, out, name, script, args):
    if script == "skyforged_lift_fixes":
        command = [sys.executable, "-u", str(ROOT / "tools/lift_fixes.py"),
                   str(upstream / "tools/ppu_lifter.py"), *map(str, args)]
    else:
        command = [sys.executable, "-u", str(upstream / "tools" / script), *map(str, args)]
    print(f"Running {name}...", flush=True)
    with (out / (name + ".log")).open("w", encoding="utf-8") as log:
        proc = subprocess.run(command, cwd=upstream, stdout=log, stderr=subprocess.STDOUT)
    if proc.returncode:
        raise RuntimeError(f"{name} exited with {proc.returncode}; see {name}.log")


def run_pipeline(elf, upstream, out, jobs, lift=False, fixed=False):
    elf, upstream, out = elf.resolve(), upstream.resolve(), out.resolve()
    # Restrict generated proprietary code and diagnostics to the ignored local tree.
    if not out.is_relative_to(ROOT / "local") or out == ROOT / "local":
        raise ValueError("Output must be a new subdirectory of Skyforged/local.")
    verify(elf, upstream)
    if fixed and not lift:
        raise ValueError("The fixed lift requires --lift.")
    out.mkdir(parents=True, exist_ok=False)
    loader, generated, spu = out / "ppu", out / "generated", out / "spu"
    for folder in (loader, generated, spu):
        folder.mkdir()
    status = {"revision": PIN, "game": "BCES00078 01.10", "stage": "starting",
              "ppu_lift_completed": False, "native_execution_verified": False}
    if fixed:
        if __package__:
            from .lift_fixes import code_end
        else:
            from lift_fixes import code_end
        status["lift_profile"] = "bounded-timebase-v1"
        status["code_end_exclusive"] = hex(code_end(elf))
    total = 4 if lift else 2
    try:
        progress(0, total, "PPU loader")
        run_stage(upstream, out, "ppu_loader", "ppu_loader.py", [elf, "-o", loader])
        stem = elf.stem
        metadata = json.loads((loader / (stem + ".loader.json")).read_text())
        functions = loader / (stem + ".functions.json")
        imports = loader / (stem + ".imports.json")
        if not json.loads(functions.read_text()) or not json.loads(imports.read_text()):
            raise RuntimeError("Empty function or import inventory; inspect loader output.")
        if int(metadata["entry_code"], 16) != 0x12f90 or int(metadata["entry_toc"], 16) != 0xf167e0:
            raise RuntimeError("Entry descriptor resolution differs from reference.")
        status["loader"] = metadata
        status["stage"] = "ppu_analysis"
        progress(1, total, "Extracting embedded SPU images")
        run_stage(upstream, out, "spu_extract", "extract_spu_images.py", [elf, "-o", spu])
        status["embedded_spu_images"] = len(list(spu.glob("*.elf")))
        status["stage"] = "spu_extraction"
        progress(2, total, "SPU extraction complete")
        if lift:
            run_stage(upstream, out, "ppu_lift", "skyforged_lift_fixes" if fixed else "ppu_lifter.py",
                      [elf, "--functions", functions, "--hle-stubs", imports,
                       "--output", generated, "--jobs", jobs])
            if not any(p.suffix in (".c", ".cpp") for p in generated.rglob("*")):
                raise RuntimeError("Lifter did not produce source files.")
            status["ppu_lift_completed"] = True
            status["stage"] = "ppu_lift"
            progress(3, total, "Generating HLE table")
            run_stage(upstream, out, "hle_nids", "gen_hle_nids.py",
                      ["--all", "--out", generated / "ppu_hle_nids.cpp"])
            status["stage"] = "hle_table"
            progress(4, total, "HLE table generated")
        status["result"] = "completed_requested_stages"
    except Exception as exc:
        status["result"] = "failed"
        status["error"] = str(exc)
        raise
    finally:
        (out / "status.json").write_text(json.dumps(status, indent=2) + "\n")
    print("Local report: " + str(out / "status.json"))
    print("No native game execution has been verified.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--lift", action="store_true", help="Also generate PPU source and HLE table")
    parser.add_argument("--fixed", action="store_true", help="Experimental bounded lift and Time Base fix")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    try:
        run_pipeline(args.elf, args.upstream, args.output, args.jobs, args.lift, fixed=args.fixed)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Skyforged: {error}\n")


if __name__ == "__main__":
    main()
