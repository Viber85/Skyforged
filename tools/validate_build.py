"""Inspect and compile local Skyforged lift output without executing guest code."""
import argparse
import hashlib
import json
import re
import shutil
from portable_tools import find_tool
import subprocess
import sys
import time
from pathlib import Path
from recompile import PIN, ROOT
from progress import progress
from collections import Counter

MARKERS = {
    "todo_instruction": re.compile(r"/\*\s*TODO:"),
    "unhandled_operands": re.compile(r"unhandled operands:"),
    "unsupported_spr": re.compile(r"unsupported SPR"),
}
BASE_SHA = "fa79594375749fb096b3fe161786fcb1c595878731f496aa12ca6baf6c1200b3"


def completed_run(path):
    run = Path(path).resolve(strict=True)
    if not run.is_relative_to((ROOT / "local").resolve()):
        raise ValueError("Select an existing lift run inside local/.")
    status = json.loads((run / "status.json").read_text())
    if (status.get("revision") != PIN or status.get("game") != "BCES00078 01.10"
            or status.get("result") != "completed_requested_stages"
            or not status.get("ppu_lift_completed") or status.get("stage") != "hle_table"):
        raise ValueError("The selected run did not complete PPU generation.")
    return run


def sources(run):
    generated = run / "generated"
    result = sorted(generated.glob("ppu_recomp_[0-9]*.cpp"))
    if not result or not (generated / "ppu_recomp.h").is_file():
        raise ValueError("Generated PPU chunks or header missing.")
    return result


def validate(run):
    counts = dict.fromkeys(MARKERS, 0)
    lines = size = 0
    details = []
    chunks = sources(run)
    mnemonics = Counter()
    spr = Counter()
    functions = Counter()
    examples = {}
    func_re = re.compile(r"^\s*(?:extern\s+\"C\"\s+)?(?:static\s+)?(?:inline\s+)?void\s+(func_[0-9A-Fa-f]{8})\s*\([^;]*\)")
    todo_re = re.compile(r"/\*\s*TODO:\s*([A-Za-z0-9_.+-]+)")
    spr_re = re.compile(r"/\*\s*(mf|mt)spr\s+([^*]*?):\s*unsupported SPR")
    progress(0, len(chunks), "Scanning PPU chunks")
    for idx, path in enumerate(chunks, 1):
        function = "unknown"
        local = dict.fromkeys(MARKERS, 0)
        n = 0
        with path.open(encoding="utf-8", errors="replace") as stream:
            for n, line in enumerate(stream, 1):
                for key, pattern in MARKERS.items():
                    if pattern.search(line):
                        local[key] += 1
                found = func_re.search(line)
                if found:
                    function = found.group(1).upper()
                m = todo_re.search(line)
                if m:
                    mnemonic = m.group(1).lower()
                    mnemonics[mnemonic] += 1
                    functions[function] += 1
                    bucket = examples.setdefault(mnemonic, [])
                    if len(bucket) < 8:
                        bucket.append(dict(chunk=path.name, line=n, function=function))
                m = spr_re.search(line)
                if m:
                    # Only register token, not full disassembly or source text.
                    operands = m.group(2).split(",")
                    reg = (operands[-1] if m.group(1) == "mf" else operands[0]).strip()
                    if re.fullmatch(r"[A-Za-z0-9_+-]{1,24}", reg):
                        spr[m.group(1) + "spr:" + reg] += 1
                    else:
                        spr["unparsed"] += 1
        lines += n
        size += path.stat().st_size
        for key in counts:
            counts[key] += local[key]
        details.append(dict(file=path.name, lines=n, markers=local))
        progress(idx, len(chunks), 'Scanned ' + path.name)
    log = (run / "ppu_lift.log").read_text(encoding="utf-8", errors="replace")
    warnings = [line.strip() for line in log.splitlines() if "WARNING:" in line]
    return dict(schema=2, revision=PIN, game="BCES00078 01.10", chunks=len(details),
                source_lines=lines, source_bytes=size, marker_counts=counts,
                warnings=warnings, files=details, native_execution_verified=False,
                todo_mnemonics=dict(mnemonics.most_common()), spr_registers=dict(spr.most_common()),
                todo_functions_top=dict(functions.most_common(100)), examples=examples,
                todo_unclassified=counts["todo_instruction"] - sum(mnemonics.values()),
                note="Marker scan only; no proof of instruction or control-flow correctness.")


def write_report(run, name, data):
    path = run / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    print(json.dumps(data, indent=2), flush=True)


def check_upstream(upstream):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(upstream), *args], text=True).strip()
    if git("rev-parse", "HEAD") != PIN or git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("Expected a clean pinned upstream checkout.")


def build_spu(run, upstream):
    check_upstream(upstream)
    images = sorted((run / "spu").glob("*.elf"))
    if len(images) != 3:
        raise ValueError("Expected three extracted SPU ELF images.")
    out = run / "spu_lifted"
    out.mkdir(exist_ok=True)
    cmd = [sys.executable, str(upstream / "tools/build_spu_workloads.py"),
           "--images", str(run / "spu"), "--lifted", str(out),
           "--out", str(out / "spu_workloads.c"), "--constructor", "--relift"]
    progress(0, 1, "Generating embedded SPU sources and registry")
    subprocess.run(cmd, cwd=upstream, check=True)
    missing = [p.stem for p in images if not (out / p.stem / "spu_recomp.c").is_file()]
    if missing or not (out / "spu_workloads.c").is_file():
        raise RuntimeError("Missing SPU source or registry: " + ", ".join(missing))
    progress(1, 1, "SPU source and registry generated")
    write_report(run, "spu_validation.json", dict(images=len(images), registry_generated=True,
                 roaming_spu_supported=False, execution_verified=False))


def hash_file(path, digest):
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)


def compile_ppu(run, upstream, first_only):
    check_upstream(upstream)
    compiler = find_tool("clang++") or find_tool("g++")
    if not compiler:
        raise RuntimeError("No clang++ or g++ on PATH. Use a development environment with a C++ compiler (e.g. Fedora Distrobox). No system packages were installed.")
    version = subprocess.check_output([compiler, "--version"], text=True)
    generated = run / "generated"
    out = run / "objects"
    out.mkdir(exist_ok=True)
    flags = ["-std=c++20", "-O0", "-g0", "-fwrapv", "-fno-strict-aliasing", "-ffp-contract=off", "-w"]
    include = [generated, upstream / "include", upstream / "runtime/ppu", upstream / "runtime/spu",
               upstream / "runtime/memory", upstream / "runtime/syscalls", upstream / "runtime/platform"]
    for folder in include:
        flags.extend(["-I", str(folder)])
    base = hashlib.sha256(json.dumps([PIN, compiler, version, flags]).encode())
    for header in sorted(generated.glob("*.h")):
        base.update(header.name.encode())
        hash_file(header, base)
    # Include upstream header contents, not just revision, in cache identity.
    for header in sorted({p for folder in include[1:] for p in folder.rglob("*.h")}):
        base.update(str(header.relative_to(upstream)).encode())
        hash_file(header, base)
    all_sources = sources(run)
    selected = all_sources[:1] if first_only else all_sources
    report = dict(compiler=version.splitlines()[0], optimization="O0 diagnostic only",
                  total_chunks=len(all_sources), requested_chunks=len(selected), completed=[],
                  native_execution_verified=False, linked=False)
    try:
        progress(0, len(selected), 'Preparing object compilation')
        for i, source in enumerate(selected, 1):
            digest = base.copy()
            hash_file(source, digest)
            key = digest.hexdigest()
            obj = out / (source.stem + ".o")
            stamp = obj.with_suffix(".sha256")
            if obj.is_file() and obj.stat().st_size and stamp.is_file() and stamp.read_text() == key:
                print(f"[{i}/{len(selected)}] Cached {source.name}", flush=True)
            else:
                print(f"[{i}/{len(selected)}] Compile {source.name}", flush=True)
                stamp.unlink(missing_ok=True)
                tmp = obj.with_suffix(".o.tmp")
                tmp.unlink(missing_ok=True)
                try:
                    subprocess.run([compiler, *flags, "-c", str(source), "-o", str(tmp)], check=True)
                    tmp.replace(obj)
                    stamp.write_text(key)
                finally:
                    tmp.unlink(missing_ok=True)
            report["completed"].append(source.name)
            progress(i, len(selected), "Completed " + source.name)
        report["result"] = "object_compile_completed"
    except Exception as error:
        report["result"] = "failed"
        report["error"] = str(error)
        raise
    finally:
        write_report(run, "compile_status.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["validate", "spu", "compile-first", "compile-all"])
    parser.add_argument("run", type=Path)
    parser.add_argument("--upstream", type=Path, default=ROOT / "local/ps3recomp")
    args = parser.parse_args()
    try:
        run = completed_run(args.run)
        if args.action == "validate":
            write_report(run, "ppu_validation.json", validate(run))
        elif args.action == "spu":
            build_spu(run, args.upstream.resolve())
        else:
            compile_ppu(run, args.upstream.resolve(), args.action == "compile-first")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Skyforged: {error}\n")


if __name__ == "__main__":
    main()
