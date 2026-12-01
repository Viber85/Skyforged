"""Resolve bundled compiler drivers without relying on Conda shell activation."""
import os
import shutil
import subprocess
from pathlib import Path

NAMES = {
    "clang": ("clang", "x86_64-conda-linux-gnu-clang"),
    "clang++": ("clang++", "x86_64-conda-linux-gnu-clang++"),
}

def portable_prefix():
    if not os.environ.get("SKYFORGED_PAYLOAD"):
        return None
    raw = os.environ.get("CONDA_PREFIX")
    if not raw:
        raise RuntimeError("Portable toolchain prefix is missing; reopen the AppImage.")
    return Path(raw)

def find_tool(name):
    prefix = portable_prefix()
    if prefix is None:
        return shutil.which(name)
    for candidate in NAMES.get(name, (name,)):
        p = prefix / "bin" / candidate
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
    return None

def runtime_tools():
    names = ("cmake", "clang", "clang++")
    tools = tuple(find_tool(n) for n in names)
    missing = [n for n,p in zip(names,tools) if not p]
    if missing:
        prefix = portable_prefix()
        raise RuntimeError("Missing executable(s): " + ", ".join(missing) +
            (" in bundled toolchain " + str(prefix) + "/bin. Install the corrected AppImage." if prefix else
             " on PATH. Native SPU compilation requires Clang."))
    for name,p in zip(names,tools):
        print("Toolchain " + name + ": " + p, flush=True)
        try:
            subprocess.run([p,"--version"],check=True,stdout=subprocess.DEVNULL,
                           stderr=subprocess.PIPE,text=True,timeout=20)
        except (OSError,subprocess.SubprocessError) as e:
            raise RuntimeError(name + " cannot execute: " + str(e) + " " + str(getattr(e,"stderr","") or "")) from e
    return tools

def dependency_probe(binary, env):
    """Inspect a trusted locally built executable without starting gameplay."""
    ldd = Path("/usr/bin/ldd")
    if not ldd.is_file():
        return {"status": "unavailable", "missing": []}
    try:
        result = subprocess.run([str(ldd), str(binary)], env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as e:
        return {"status": "unavailable", "missing": [], "error": str(e)}
    missing = []
    for line in result.stdout.splitlines():
        if "=> not found" in line:
            missing.append(line.split("=>", 1)[0].strip())
    return {"status": "checked" if result.returncode == 0 else "loader-error",
            "missing": sorted(set(missing)), "return_code": result.returncode,
            "loader_errors": [line.strip() for line in result.stdout.splitlines()
                              if "not found" in line and "=> not found" not in line][:20]}

def game_library_env(binary, env):
    """Keep the original environment when possible (especially rollback binaries).
    Fall back to the extracted prefix for the game subprocess only, after probing.
    Never change os.environ or system loader configuration.
    """
    prefix = portable_prefix()
    if prefix is None:
        return env, {"mode": "native"}
    initial = dependency_probe(binary, env)
    info = {"mode": "native", "initial": initial}
    if initial["status"] == "checked" and not initial["missing"]:
        return env, info
    lib = prefix / "lib"
    if not lib.is_dir():
        info["mode"] = "missing-portable-lib"
        return env, info
    candidate = dict(env)
    previous = env.get("LD_LIBRARY_PATH")
    candidate["LD_LIBRARY_PATH"] = str(lib) + (":" + previous if previous else "")
    if candidate["LD_LIBRARY_PATH"] == previous:
        return env, info
    retry = dependency_probe(binary, candidate)
    info["portable"] = retry
    if retry["status"] == "checked" and not retry["missing"]:
        info["mode"] = "portable"
        return candidate, info
    # Prefer the original loader state if neither probe succeeds. Capture both
    # failures in boot.log so the exact missing SONAME/version can be diagnosed.
    info["mode"] = "unresolved"
    return env, info
