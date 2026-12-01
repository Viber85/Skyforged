"""Independent SDL and Vulkan output diagnostics."""
import argparse
import os
import re
import shlex
import shutil
from portable_tools import find_tool
import subprocess
import threading
from pathlib import Path
from progress import progress
from validate_build import completed_run, write_report

DRIVERS = ("auto", "x11", "wayland")


def probe(run, mode, driver):
    out = run / "graphics-test"
    out.mkdir(exist_ok=True)
    binary = out / "graphics_probe"
    report = dict(mode=mode, requested_driver=driver, compiled=False, window_created=False,
                  surface_created=False, swapchain_created=False, frames_accepted=0,
                  expected_frames=6, visual_confirmation=False, result="failed")
    log_path = out / (mode + ".log")
    with log_path.open("w", encoding="utf-8") as log:
        def emit(line):
            log.write(line + "\n")
            log.flush()
            print(line, flush=True)
        try:
            progress(0, 7, "Compile standalone graphics probe")
            compiler = find_tool("clang++") or find_tool("g++")
            pkg = shutil.which("pkg-config")
            if not compiler or not pkg:
                raise RuntimeError("C++ compiler and pkg-config required inside Distrobox.")
            flags = subprocess.check_output([pkg, "--cflags", "--libs", "sdl2", "vulkan"], text=True, stderr=subprocess.STDOUT)
            cmd = [compiler, "-std=c++17", "-O0", str(Path(__file__).with_name("graphics_probe.cpp")),
                   "-o", str(binary), *shlex.split(flags)]
            result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=90)
            if result.stdout:
                emit(result.stdout.rstrip())
            result.check_returncode()
            report["compiled"] = True
            progress(1, 7, "Open graphics test window")
            env = os.environ.copy()
            if driver == "auto":
                env.pop("SDL_VIDEODRIVER", None)
            else:
                env["SDL_VIDEODRIVER"] = driver
            report["display_set"] = bool(env.get("DISPLAY"))
            report["wayland_display_set"] = bool(env.get("WAYLAND_DISPLAY"))
            report["session_type"] = env.get("XDG_SESSION_TYPE", "unknown")
            p = subprocess.Popen([str(binary), mode], env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1)
            timed = threading.Event()
            def expire():
                if p.poll() is None:
                    timed.set()
                    p.kill()
            timer = threading.Timer(45, expire)
            timer.daemon = True
            timer.start()
            try:
                for line in p.stdout:
                    line = line.rstrip()
                    emit(line)
                    if line.startswith("DRIVER "):
                        report["actual_driver"] = line[7:]
                    elif line.startswith("WINDOW "):
                        report["window_created"] = True
                        report["window_flags"] = line[7:]
                    elif line == "SURFACE OK":
                        report["surface_created"] = True
                    elif line.startswith("GPU "):
                        report["gpu"] = line[4:]
                    elif line.startswith("SWAPCHAIN "):
                        report["swapchain_created"] = True
                        report["swapchain"] = line[10:]
                    elif re.fullmatch(r"FRAME [1-6]/6", line):
                        report["frames_accepted"] = int(line.split()[1].split("/")[0])
                        progress(1+report["frames_accepted"], 7,
                                 "Frame accepted by " + ("Vulkan present" if mode == "vulkan" else "SDL update"))
                report["return_code"] = p.wait()
            finally:
                timer.cancel()
                timer.join()
                if p.poll() is None:
                    p.kill()
                    p.wait()
            report["timed_out"] = timed.is_set()
            if report["return_code"] or report["frames_accepted"] != 6:
                raise RuntimeError("Graphics test did not finish. Inspect log.")
            report["result"] = "completed"
        except Exception as error:
            emit(str(error))
            report["error"] = str(error)
            raise
        finally:
            write_report(run, mode + "_graphics_status.json", report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("mode", choices=["sdl", "vulkan"])
    parser.add_argument("--driver", choices=DRIVERS, default="auto")
    a = parser.parse_args()
    try:
        probe(completed_run(a.run), a.mode, a.driver)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
        parser.exit(1, f"Skyforged: {e}\n")


if __name__ == "__main__":
    main()
