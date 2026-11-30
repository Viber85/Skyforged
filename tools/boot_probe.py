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


def boot(run, elf, mode, seconds=30, driver='auto', engine='vtable'):
    elf, _ = verified_elf(elf)
    report = json.loads((run / "runtime_build_status.json").read_text())
    if not report.get("linked"):
        raise ValueError("Build & link native runtime first.")
    binary = run / "runtime_build/MyGameRecomp"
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
    env = os.environ.copy()
    env.update(PS3_VFS_ROOT=str(workspace / "disc"), PS3_HDD0_ROOT=str(workspace / "hdd0"),
               PS3_HDD1_ROOT=str(workspace / "cache"), PS3_DEV_FLASH=str(workspace / "flash"),
               PS3_STDIO_UNBUFFERED="1",
               PS3_TITLE="Skyforged — Heavenly Sword", PS3RECOMP_VK_WINDOW="1",
               PS3RECOMP_FULLSCREEN="0", PS3RECOMP_VK_FULLSCREEN="0",
               PS3RECOMP_RSX_ENGINE=engine, PS3RECOMP_VK_FPS="1")
    if mode != "launch-game":
        env.update(PS3RECOMP_VK_DUMP=str(out / "frame.ppm"), PS3RECOMP_VK_DUMP_EVERY="30",
                   PS3RECOMP_VK_DIRECT_PRESENT="0", PS3RECOMP_RSX_PRESENT_THREAD="0")
    if driver == "auto":
        env.pop("SDL_VIDEODRIVER", None)
    else:
        env["SDL_VIDEODRIVER"] = driver
    args = [str(binary), str(elf)]
    seen = set()
    counts = Counter()
    rsx = Counter()
    missing = Counter()
    spin = Counter()
    started = time.monotonic()
    size = 0
    truncated = False
    timed = threading.Event()
    forced = threading.Event()
    window_driver = None
    swapchain = None
    headless = False
    last_fps = None
    progress(0, len(MILESTONES), "Starting native process (boot milestones, not game completion)")
    print("Boot log: " + str(out / "boot.log"), flush=True)
    with (out / "boot.log").open("w", encoding="utf-8") as log:
        proc = subprocess.Popen(args, cwd=out, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1)
        def expire():
            if proc.poll() is not None:
                return
            timed.set()
            print("Boot test time limit reached; requesting shutdown.", flush=True)
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                forced.set()
                proc.kill()
            except ProcessLookupError:
                pass
        timer = None
        if mode != "launch-game":
            timer = threading.Timer(seconds, expire)
            timer.daemon = True
            timer.start()
        for line in proc.stdout:
            m = re.search(r"window: SDL video driver '([^']+)'", line)
            if m:
                window_driver = m.group(1)
            m = re.search(r"window swapchain (\d+x\d+, \d+ images, format \d+)", line)
            if m:
                swapchain = m.group(1)
            if "[RSX FPS]" in line:
                last_fps = line.strip()[:300]
            if "window disabled, continuing headless" in line:
                headless = True
            if size < 16 * 1024 * 1024:
                log.write(line)
                log.flush()
                size += len(line.encode("utf-8"))
            elif not truncated:
                log.write("\n[Skyforged] log capped at 16 MiB; counters continue.\n")
                truncated = True
            for token, label in MILESTONES:
                if token in line and label not in seen:
                    seen.add(label)
                    progress(len(seen), len(MILESTONES), label)
            for tag in ("[null-read]", "[null-write]", "[HOTREAD8]", "PM NOT LIFTED", "[fs] open FAIL", "[RSX] unknown method", "[RSX] DRAW_ARRAYS", "[RSX] CLEAR_SURFACE", "vkQueuePresentKHR failed", "vkAcquireNextImageKHR failed"):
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
            if "[HOTREAD8]" not in line or counts["[HOTREAD8]"] <= 10 or counts["[HOTREAD8]"] % 500 == 0:
                print(line, end="", flush=True)
        code = proc.wait()
        if timer:
            timer.cancel()
            timer.join()
    summary = dict(mode=mode, return_code=code, elapsed_seconds=round(time.monotonic()-started),
                   timed_out=timed.is_set(), forced_kill=forced.is_set(),
                   duration_limit=seconds if mode != "launch-game" else None,
                   requested_driver=driver, actual_window_driver=window_driver,
                   window_requested=True, swapchain=swapchain, headless_fallback=headless,
                   visible_window_verified=False, requested_rsx_engine=engine, last_rsx_fps=last_fps,
                   frame=frame_summary(out / 'frame.ppm'), milestones=sorted(seen),
                   counts=dict(counts), unknown_rsx=dict(rsx), missing_spu=dict(missing),
                   spin_functions=dict(spin), log_truncated=truncated, gameplay_verified=False)
    write_report(out, "boot_status.json", summary)
    write_report(run, "boot_status.json", summary)
    if (code != 0 and not timed.is_set()) or "Guest PPU entry running" not in seen:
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
    a = parser.parse_args()
    try:
        run = completed_run(a.run)
        if a.action == "prepare-assets":
            prepare(run, a.disc, a.update)
        elif a.action == "extract-workload":
            workload(run, a.elf)
        else:
            boot(run, a.elf, a.action, a.seconds, a.driver, a.engine)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
        parser.exit(1, f"Skyforged: {e}\n")


if __name__ == "__main__":
    main()
