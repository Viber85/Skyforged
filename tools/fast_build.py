"""Conservative parallel build limits for the existing CMake generator."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from spu_event_patch import write_if_changed

MIB=1024*1024
MARK="# Skyforged incremental build options v1"

def available_bytes():
    try:
        row=next(l for l in Path("/proc/meminfo").read_text().splitlines() if l.startswith("MemAvailable:"))
        avail=int(row.split()[1])*1024
    except (OSError,ValueError,StopIteration,IndexError):
        return None
    # Account for an accessible cgroup v2 memory limit, including ancestors.
    try:
        entry=next(l.split(":",2)[2] for l in Path("/proc/self/cgroup").read_text().splitlines() if l.startswith("0::"))
        base=Path("/sys/fs/cgroup")
        group=(base/entry.lstrip("/")).resolve()
        if group.is_relative_to(base):
            for d in (group,*group.parents):
                if not d.is_relative_to(base): break
                maximum=d/"memory.max"
                current=d/"memory.current"
                if maximum.is_file() and current.is_file():
                    limit=maximum.read_text().strip()
                    if limit!="max":
                        avail=min(avail,max(0,int(limit)-int(current.read_text().strip())))
    except (OSError,ValueError,StopIteration):
        pass
    return avail

def plan(requested,avail,cpus):
    cap=max(1,min(requested,cpus,8))
    if avail is None:
        return {"requested":requested,"runtime_jobs":min(cap,2),
                "ppu_jobs":min(cap,2),"available_mib":None}
    usable=max(0,avail-3072*MIB)
    # Estimates, not hard guarantees. The huge generated TUs get a more
    # conservative budget than ordinary SDK sources. Never count swap as RAM.
    return {"requested":requested,"runtime_jobs":max(1,min(cap,usable//(1024*MIB))),
            "ppu_jobs":max(1,min(cap,4,usable//(5120*MIB))),
            "available_mib":avail//MIB}

def choose(requested):
    try:
        cpus=len(os.sched_getaffinity(0))
    except (AttributeError,OSError):
        cpus=os.cpu_count() or 1
    return plan(requested,available_bytes(),cpus)

def linker(cxx):
    if not shutil.which("ld.lld"):
        return "default"
    try:
        with tempfile.TemporaryDirectory(prefix="sky-link-") as d:
            proc=subprocess.run([cxx,"-fuse-ld=lld","-x","c++","-","-o",str(Path(d)/"probe")],
                                input="int main() { return 0; }\n",text=True,
                                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
            return "lld" if proc.returncode==0 else "default"
    except (OSError,subprocess.TimeoutExpired):
        return "default"

def prepare(port):
    # Link-only options; do not alter any PPU compile commands.
    main=port/"CMakeLists.txt"
    original=main.read_text()
    include='\n'+MARK+'\nif(SKYFORGED_USE_LLD)\n    target_link_options(MyGameRecomp PRIVATE -fuse-ld=lld)\nendif()\n'
    if MARK not in original:
        write_if_changed(main,original+include)
    elif include.strip() not in original:
        raise ValueError("Unexpected incremental-build marker")


def worker_limit(requested):
    try:
        cpus=len(os.sched_getaffinity(0))
    except (AttributeError,OSError):
        cpus=os.cpu_count() or 1
    return max(1,min(12,requested,cpus))
