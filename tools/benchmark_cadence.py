"""Windowed guest-flip and Vulkan queue-present cadence, host monotonic clock."""
import math
import statistics
import struct
from pathlib import Path

CAP=262144
FILES={"guest":"benchmark_flips.bin","host":"benchmark_presents.bin"}

def read_stream(path,origin_ns,start,end):
    path=Path(path)
    if not path.is_file() or path.is_symlink():
        raise ValueError("cadence stream missing")
    size=path.stat().st_size
    if size<16 or size%8 or size>=CAP*8:
        raise ValueError("cadence stream incomplete or capped")
    events=[v[0] for v in struct.iter_unpack("=Q",path.read_bytes())]
    if any(b<a for a,b in zip(events,events[1:])):
        raise ValueError("cadence clock order invalid")
    lo=origin_ns+round(start*1e9)
    hi=origin_ns+round(end*1e9)
    if events[0]>lo or events[-1]<hi:
        raise ValueError("cadence stream does not cover selected window")
    selected=[v for v in events if lo<=v<hi]
    gaps=[(b-a)/1e6 for a,b in zip(selected,selected[1:]) if b>a]
    if len(gaps)<10 or len(gaps)!=len(selected)-1:
        raise ValueError("insufficient or duplicate cadence events")
    slow=sorted(gaps,reverse=True)[:max(1,math.ceil(len(gaps)*.01))]
    return {"events":len(selected),"mean_fps":round(1000/statistics.mean(gaps),3),
            "median_ms":round(statistics.median(gaps),3),
            "one_percent_low_fps":round(1000/statistics.mean(slow),3)}

def window(folder,origin_ns,start,end):
    if type(origin_ns) is not int or origin_ns<=0 or not 0<=start<end:
        raise ValueError("invalid cadence clock/window")
    return {key:read_stream(folder/name,origin_ns,start,end) for key,name in FILES.items()}
