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
