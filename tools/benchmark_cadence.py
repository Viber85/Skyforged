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


def present_origins(path,origin_ns,start,end):
    """Classify engine present calls; same serial/surface/no draws is a
    repeat candidate, not pixel identity or a confirmed displayed frame."""
    path=Path(path)
    if type(origin_ns) is not int or origin_ns<=0 or not 0<=start<end:
        raise ValueError("invalid present origin clock/window")
    if not path.is_file() or path.is_symlink():
        raise ValueError("engine present origin stream missing")
    size=path.stat().st_size
    if size<48 or size%24 or size>=CAP*24:
        raise ValueError("engine present origin stream incomplete or capped")
    rows=list(struct.iter_unpack("=QQQ",path.read_bytes()))
    if any(b[0]<=a[0] for a,b in zip(rows,rows[1:])):
        raise ValueError("engine present timestamps not strictly ordered")
    lo=origin_ns+round(start*1e9)
    hi=origin_ns+round(end*1e9)
    if rows[0][0]>lo or rows[-1][0]<hi:
        raise ValueError("engine present stream does not cover selected window")
    counts={"fifo":0,"host":0,"explicit_buffer":0}
    repeat=0
    same_serial=0
    nonzero_first=[]
    previous=None
    for t,tag,data in rows:
        serial,kind=tag>>32,tag&0xffffffff
        surface,draws=data>>32,data&0xffffffff
        if kind not in (1,2,3):
            raise ValueError("unknown engine present origin")
        if lo<=t<hi:
            counts[("fifo","host","explicit_buffer")[kind-1]]+=1
            if serial and (previous is None or serial!=previous[0]):
                nonzero_first.append(t)
            if serial and previous is not None and serial==previous[0]:
                same_serial+=1
                if kind==2 and surface==previous[1] and draws==0:
                    repeat+=1
        previous=(serial,surface)
    gaps=[(b-a)/1e6 for a,b in zip(nonzero_first,nonzero_first[1:])]
    return {"origin_counts":counts,"engine_present_calls":sum(counts.values()),
            "first_nonzero_serial_calls":len(nonzero_first),
            "same_serial_calls":same_serial,
            "host_repeat_candidates":repeat,
            "first_serial_mean_fps":round(1000/statistics.mean(gaps),3) if len(gaps)>=10 else None,
            "first_serial_median_ms":round(statistics.median(gaps),3) if len(gaps)>=10 else None,
            "note":"Engine calls, not successful GPU presents. Host repeat candidates have the same nonzero engine serial and surface as the immediately preceding call, with zero intervening counted draws. Other writes may still change pixels."}
