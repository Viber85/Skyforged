"""Live build telemetry and per-file admission control for Linux CMake builds."""
import fcntl
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import tempfile
from pathlib import Path
from fast_build import available_bytes, MIB

def atomic(path, value):
    tmp=path.with_name(path.name+".tmp")
    tmp.write_text(json.dumps(value),encoding="utf-8")
    os.replace(tmp,path)

def records(directory):
    result=[]
    for p in directory.glob("job-*.json"):
        try:
            result.append(json.loads(p.read_text()))
        except (OSError,ValueError):
            pass
    return result

def source_name(args):
    if "-c" in args:
        i=args.index("-c")
        if i+1<len(args): return args[i+1]
    return next((a for a in reversed(args) if a.endswith((".c",".cpp",".cc",".cxx",".S"))),"unknown")

def heavy_source(source):
    try:
        return Path(source).name.startswith("ppu_recomp") or Path(source).stat().st_size>=12*MIB
    except OSError:
        return True

def alive(pid):
    try:
        os.kill(pid,0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True

def rss_tree(pid):
    # Approximate RSS of wrapper and children, including ccache/clang.
    # RSS may double-count shared pages; retain a conservative 25% margin.
    total=0
    pending=[pid]
    seen=set()
    while pending and len(seen)<64:
        p=pending.pop()
        if p in seen: continue
        seen.add(p)
        try:
            status=Path(f"/proc/{p}/status").read_text().splitlines()
            total+=int(next(l.split()[1] for l in status if l.startswith("VmRSS:")))*1024
        except (OSError,ValueError,StopIteration,IndexError): pass
        try:
            pending.extend(map(int,Path(f"/proc/{p}/task/{p}/children").read_text().split()))
        except (OSError,ValueError): pass
    return total

def estimate(heavy):
    return (5120 if heavy else 768)*MIB

def admit(heavy, running, available):
    # Admission only: running compilers are never suspended or killed.
    if not running: return True
    if heavy and sum(bool(r["heavy"]) for r in running)>=4: return False
    if available is None: return len(running)<2
    reserved=sum(max(256*MIB,estimate(r["heavy"])-rss_tree(r["pid"])*3//4) for r in running)
    return available >= 3072*MIB+estimate(heavy)+reserved

def launcher(mode,args):
    directory=os.getenv("SKY_BUILD_STATE")
    if not directory:
        return subprocess.call(args)
    directory=Path(directory)
    source=source_name(args) if mode=="compile" else "Native executable"
    heavy=mode=="compile" and heavy_source(source)
    entry={"pid":os.getpid(),"source":source,"heavy":heavy,"mode":mode,
           "state":"queued","started":None,"elapsed":0}
    path=directory/f"job-{os.getpid()}.json"
    atomic(path,entry)
    with (directory/"admission.lock").open("a") as lock:
        while True:
            fcntl.flock(lock,fcntl.LOCK_EX)
            try:
                running=[r for r in records(directory) if r["state"]=="running" and alive(r["pid"])]
                if mode=="link" or admit(heavy,running,available_bytes()):
                    entry.update(state="running",started=time.monotonic())
                    atomic(path,entry)
                    break
            finally:
                fcntl.flock(lock,fcntl.LOCK_UN)
            time.sleep(.5)
    code=1
    try:
        cache=shutil.which("ccache") if mode=="compile" and os.getenv("SKY_BUILD_CCACHE")=="1" else None
        code=subprocess.call(([cache] if cache else [])+args)
        return code
    finally:
        entry.update(state="completed" if code==0 else "failed",
                     elapsed=round(time.monotonic()-entry["started"],2),return_code=code)
        atomic(path,entry)

def cpu_ticks():
    try:
        a=list(map(int,Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
        return sum(a),a[3]+a[4]
    except (OSError,ValueError,IndexError):
        return None

class BuildMonitor:
    def __init__(self,run,jobs):
        self.run=run
        self.directory=Path(tempfile.mkdtemp(prefix="build-jobs-",dir=run))
        self.start=time.monotonic()
        self.stage_start=self.start
        self.stage_name="Preparing"
        self.phases=[]
        self.jobs=jobs
        self.ccache=bool(shutil.which("ccache"))
        self.done=threading.Event()
        self.lock=threading.Lock()
        self.last_cpu=cpu_ticks()
        os.environ["SKY_BUILD_STATE"]=str(self.directory)
        os.environ["SKY_BUILD_CCACHE"]="1" if self.ccache else "0"
        self.result="running"
        self.write()
        self.thread=threading.Thread(target=self.monitor,daemon=True)
        self.thread.start()
    def stage(self,name):
        with self.lock:
            now=time.monotonic()
            self.phases.append({"name":self.stage_name,"seconds":round(now-self.stage_start,2)})
            self.stage_name=name
            self.stage_start=now
    def write(self):
        rows=records(self.directory)
        now=time.monotonic()
        active=[dict(source=r["source"],heavy=r["heavy"],mode=r["mode"],seconds=round(now-r["started"],1))
                for r in rows if r["state"]=="running" and alive(r["pid"])]
        cpu=None
        ticks=cpu_ticks()
        if ticks and self.last_cpu and ticks[0]>self.last_cpu[0]:
            cpu=round(100*(1-(ticks[1]-self.last_cpu[1])/(ticks[0]-self.last_cpu[0])),1)
        self.last_cpu=ticks
        avail=available_bytes()
        total=None
        try:
            total=int(next(l for l in Path("/proc/meminfo").read_text().splitlines() if l.startswith("MemTotal:")).split()[1])//1024
        except (OSError,ValueError,StopIteration,IndexError): pass
        with self.lock:
            data=dict(result=self.result,started_monotonic=self.start,stage=self.stage_name,stage_seconds=round(now-self.stage_start,1),
                elapsed=round(now-self.start,1),phases=list(self.phases),requested_jobs=self.jobs,
                active=active,queued=sum(r["state"]=="queued" and alive(r["pid"]) for r in rows),
                completed=sum(r["state"]=="completed" and r["mode"]=="compile" for r in rows),
                failed=sum(r["state"]=="failed" for r in rows),
                cpu_percent=cpu,available_mib=avail//MIB if avail is not None else None,
                total_mib=total,ccache=self.ccache,linking=any(r["mode"]=="link" for r in active))
        atomic(self.run/"build_live.json",data)
    def monitor(self):
        while not self.done.wait(1):
            try: self.write()
            except (OSError,ValueError,KeyError): pass
    def finish(self,result):
        self.done.set()
        self.thread.join()
        self.stage(result)
        self.result=result
        self.write()
        os.environ.pop("SKY_BUILD_STATE",None)
        os.environ.pop("SKY_BUILD_CCACHE",None)
        shutil.rmtree(self.directory,ignore_errors=True)

if __name__=="__main__":
    if len(sys.argv)<3 or sys.argv[1] not in ("compile","link"):
        sys.exit("Expected compiler or linker command")
    sys.exit(launcher(sys.argv[1],sys.argv[2:]))
