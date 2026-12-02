"""Summarize bounded upstream frame-trace spans without exporting raw traces."""
import collections
import math
import re
import statistics
from pathlib import Path

START=100
DURATION=20
CAP=262144
KINDS={1:"PPU syscall",2:"PPU usleep",3:"SPU channel wait",4:"SPU busy",
       5:"RSX acquire",6:"RSX acquire gave up",7:"RSX drain",8:"FIFO flip",
       9:"Guest flip request",10:"Host present",11:"GPU encode",12:"GPU wait",
       13:"Readback",14:"GPU execution",15:"HLE call"}
HEADER=re.compile(r"start_us=([\d.]+)\s+end_us=([\d.]+)\s+spans=(\d+)\s+dropped=(\d+)")

def configure(env,path,enabled):
    for key in ("PS3_FTRACE","PS3_FTRACE_MIN_US","PS3_FTRACE_MERGE_US","PS3_FTRACE_CAP"):
        env.pop(key,None)
    if enabled:
        env.update(PS3_FTRACE=f"{START}:{DURATION}:{path}",
                   PS3_FTRACE_MIN_US="20",PS3_FTRACE_MERGE_US="300",PS3_FTRACE_CAP=str(CAP))

def summarize(path):
    path=Path(path)
    result={"schema":1,"status":"unavailable","requested_start_s":START,
            "requested_duration_s":DURATION,
            "note":"Time relative to the runtime's first trace hook. Span durations overlap across threads and nested calls; sums are not exclusive frame costs. GPU-specific Metal spans may be absent on Vulkan."}
    if not path.is_file() or path.is_symlink():
        result["reason"]="Trace file not produced by runtime"
        return result
    if path.stat().st_size>64*1024*1024:
        result["reason"]="Trace exceeded local analysis limit"
        return result
    totals=collections.defaultdict(lambda:[0,0.0,0.0])
    sites=collections.defaultdict(lambda:[0,0.0])
    names={}
    flips=[]
    presents=[]
    invalid=0
    bounds=None
    with path.open(encoding="utf-8",errors="replace") as f:
        for i,line in enumerate(f):
            if i>CAP+512:
                result["reason"]="Trace row limit exceeded"
                return result
            if line.startswith("#"):
                m=HEADER.search(line)
                if m:
                    lo,hi=float(m[1]),float(m[2])
                    if math.isfinite(lo) and math.isfinite(hi) and 0<=lo<hi:
                        bounds=(lo,hi)
                        result.update(trace_start_s=lo/1e6,trace_end_s=hi/1e6,
                                      declared_spans=int(m[3]),dropped=int(m[4]))
                continue
            if line.startswith("T "):
                try:
                    _,who,name=line.rstrip().split(" ",2)
                    names[int(who)]=name[:64]
                except ValueError:
                    invalid+=1
                continue
            try:
                k,who,a,b,t0,t1=line.split()
                k,who,a,b=int(k),int(who),int(a,16),int(b,16)
                t0,t1=float(t0),float(t1)
                if not bounds or k not in KINDS or not math.isfinite(t0) or not math.isfinite(t1) or t1<t0:
                    raise ValueError("Invalid trace span")
            except ValueError:
                invalid+=1
                continue
            lo,hi=bounds
            if t1<lo or t0>hi:
                continue
            dur=max(0.0,min(t1,hi)-max(t0,lo))/1000
            row=totals[k]
            row[0]+=1
            row[1]+=dur
            row[2]=max(row[2],dur)
            if k in (1,2,3,4,5,6,7,10,12,13,15):
                key=(k,who,0 if k==2 else a,b if k in (1,2,3,4,5,6,15) else 0)
                item=sites[key]
                item[0]+=1
                item[1]+=dur
            if k==9 and lo<=t0<=hi:
                flips.append(t0)
            if k==10 and lo<=t1<=hi:
                presents.append(t1)
    if not bounds or not totals:
        result["reason"]="No valid spans in capture window"
        return result
    def cadence(times):
        values=sorted(set(times))
        gaps=[(b-a)/1000 for a,b in zip(values,values[1:]) if b>a]
        return {"events":len(values),"median_interval_ms":round(statistics.median(gaps),3) if gaps else None}
    result.update(status="completed",parsed_spans=sum(v[0] for v in totals.values()),
                  invalid_rows=invalid,guest_flips=cadence(flips),host_presents=cadence(presents),
                  kinds=[{"kind":KINDS[k],"count":v[0],"sum_ms":round(v[1],3),"max_ms":round(v[2],3)}
                         for k,v in sorted(totals.items())],
                  top_sites=[{"kind":KINDS[k],"who":who,
                              "thread_name":names.get(who,"") if k in (1,2,15) else "",
                              "a":hex(a),"b":hex(b),"count":v[0],"sum_ms":round(v[1],3)}
                             for (k,who,a,b),v in sorted(sites.items(),key=lambda x:-x[1][1])[:40]])
    return result
