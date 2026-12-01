"""Resolve bundled compiler drivers without relying on Conda shell activation."""
import os
import re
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

def game_library_env(binary, env, isolated_dir=None):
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
    # The full Conda lib directory can shadow Mesa's LLVM and other driver
    # dependencies. First expose only the missing shader SONAMEs.
    if isolated_dir is not None and initial["missing"]:
        selective, detail = isolated_shader_env(binary, env, lib, Path(isolated_dir), initial)
        info["isolated"] = detail
        if selective is not None:
            info["mode"] = "portable-shaders"
            return selective, info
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

# Only the shader ABI family, never generic LLVM, libc, GL or Vulkan drivers.
SHADER_SONAME = re.compile(r"(?:libSPIRV(?:-Tools[-A-Za-z0-9]*)?|libglslang(?:-default-resource-limits)?|libshaderc(?:_shared)?|libSPVRemapper|libMachineIndependent|libOSDependent|libGenericCodeGen)\.so(?:\.[0-9]+)*")

def isolated_shader_env(binary, env, lib, directory, initial):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    candidate = dict(env)
    # This is a private per-boot directory, not the global environment.
    previous = env.get("LD_LIBRARY_PATH")
    candidate["LD_LIBRARY_PATH"] = str(directory) + (":" + previous if previous else "")
    probe = initial
    linked = []
    for _ in range(8):
        additions = []
        for name in probe.get("missing", []):
            if not SHADER_SONAME.fullmatch(name) or name in linked:
                continue
            source = lib / name
            if source.is_file():
                (directory / name).symlink_to(source.resolve())
                additions.append(name)
        if not additions:
            break
        linked.extend(additions)
        probe = dependency_probe(binary, candidate)
        if probe["status"] == "checked" and not probe["missing"]:
            return candidate, {"linked": linked, "probe": probe}
    return None, {"linked": linked, "probe": probe}

def prefer_host_radv(env, sys_drm=Path("/sys/class/drm"),
                     icd_dir=Path("/usr/share/vulkan/icd.d")):
    """On a portable AMD host prefer the installed RADV ICD over CPU Vulkan.
    Do not guess on other vendors or replace an explicit user driver override.
    """
    info = {"mode": "native-default"}
    if portable_prefix() is None:
        return env, info
    if env.get("VK_DRIVER_FILES") or env.get("VK_ICD_FILENAMES"):
        return env, {"mode": "explicit-override"}
    amd_nodes = []
    for node in sorted(sys_drm.glob("renderD*")):
        try:
            if (node / "device/vendor").read_text().strip().lower() == "0x1002":
                amd_nodes.append(node.name)
        except OSError:
            pass
    if not amd_nodes:
        return env, {"mode": "no-amd-render-node"}
    manifests = [icd_dir / n for n in ("radeon_icd.x86_64.json", "radeon_icd.json")]
    manifest = next((p for p in manifests if p.is_file()), None)
    if manifest is None:
        return env, {"mode": "host-radv-manifest-missing", "amd_nodes": amd_nodes}
    candidate = dict(env)
    candidate["VK_DRIVER_FILES"] = str(manifest)
    # Older loaders use the deprecated variable; identical paths are intentional.
    candidate["VK_ICD_FILENAMES"] = str(manifest)
    candidate.setdefault("VK_LOADER_DEBUG", "error,warn")
    return candidate, {"mode": "host-radv", "manifest": str(manifest), "amd_nodes": amd_nodes}
