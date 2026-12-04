"""Summarize bounded CPU vertex-stage observations, not GPU timings."""
import re
import struct
from collections import Counter
from pathlib import Path

PROFILE="vertex-stage-sample-v1"
TRACE="vertex_stage_trace.bin"
REPORT="vertex_stage_report.json"
ROW=struct.Struct("=80Q")
CAP=32000
PERIOD=256
STAGES=("array_refs","index_refs","remap","plan_init","plan_prepare","reserve_output","convert")
FORMATS=("SNORM16","FLOAT32","HALF","UNORM8","SINT16","CMP32","UINT8")
FINAL=re.compile(r"\[sky-vprof\] final records=(\d+) seen=(\d+) failed=(\d+)")

def metadata(lines):
    out={"enabled":False,"failed":False,"final":False,"period":PERIOD}
    for line in lines:
        if "[sky-vprof] enabled period=256 schema=1" in line:
            out["enabled"]=True
        if "[sky-vprof] disabled:" in line:
            out.update(failed=True,reason=line.split("disabled:",1)[1].strip()[:240])
        m=FINAL.search(line)
        if m:
            out.update(final=True,records=int(m[1]),seen=int(m[2]),failed=out["failed"] or int(m[3])!=0)
    return out

def summarize(path,origin_ns,meta,start=0,end=None):
    out={"schema":1,"profile":PROFILE,"metadata":meta,"status":"unavailable",
        "window_s":[start,end],"note":"One phase-varied sample per 256 dc_fetch calls; successful fetches only. Timings include sampling overhead and are not exact totals. Format counts are declared attribute values weighted by output vertices, not proof of actual successful element loads. Stable ordinary spans are potential SIMD candidates, not proven safe vector loads. Immediate data is timed separately. No GPU or upload timing."}
    try:
        if not meta.get("enabled") or meta.get("failed"):
            raise ValueError(meta.get("reason","vertex stage profiler inactive or failed"))
        path=Path(path)
        if not path.is_file() or path.is_symlink():
            raise ValueError("vertex trace missing")
        size=path.stat().st_size
        if not size or size%ROW.size or size>=CAP*ROW.size:
            raise ValueError("vertex trace empty, incomplete or capped")
        if type(origin_ns) is not int or origin_ns<=0 or start<0 or (end is not None and end<=start):
            raise ValueError("invalid vertex trace clock/window")
        rows=list(ROW.iter_unpack(path.read_bytes()))
        if meta.get("final") and (len(rows)!=meta.get("records") or len(rows)>(meta.get("seen",0)+255)//256):
            raise ValueError("vertex final count mismatch")
        if rows[0][0]<origin_ns or any(b[0]<a[0] for a,b in zip(rows,rows[1:])):
            raise ValueError("vertex clock order invalid")
        lo=origin_ns+round(start*1e9)
        hi=origin_ns+round(end*1e9) if end is not None else None
        if start and (rows[0][0]>lo or (hi is not None and rows[-1][0]<hi)):
            raise ValueError("vertex trace does not bracket window")
        totals=Counter()
        phase_wall=[0]*7
        phase_cpu=[0]*7
        formats=[0]*28
        stable=[0]*28
        declarations=[0]*28
        sources=Counter()
        sizes=Counter()
        for r in rows:
            t,flags,refs,verts,stride,active,default,unknown=r[:8]
            if (flags>8 or flags==8 and (any(r[10:78]) or default or unknown)
                or active>16 or stride!=active*16 or verts>refs
                or refs>0xffffffff or r[78] or r[79]
                or any(x>60_000_000_000 for x in r[8:22])
                or any(x>y for x,y in zip(r[50:78],r[22:50]))
                or flags!=8 and sum(r[22:50])+default+unknown!=active):
                raise ValueError("invalid vertex trace record")
            if t<lo or (hi is not None and t>=hi):
                continue
            totals["samples"]+=1
            totals["source_refs"]+=refs
            totals["output_vertices"]+=verts
            totals["output_bytes"]+=verts*stride
            sizes["0" if not verts else "1-63" if verts<64 else "64-255" if verts<256 else "256-1023" if verts<1024 else "1024+"]+=1
            sources["immediate" if flags==8 else "mixed" if flags&3==3 else "inline" if flags&4 else "indexed" if flags&2 else "arrays" if flags&1 else "other"]+=1
            if flags==8:
                totals["immediate_samples"]+=1
                totals["immediate_wall_ns"]+=r[8]
                totals["immediate_cpu_ns"]+=r[9]
                continue
            totals["ordinary_samples"]+=1
            totals["default_values"]+=verts*default
            totals["unknown_values"]+=verts*unknown
            for i in range(7):
                phase_wall[i]+=r[8+2*i]
                phase_cpu[i]+=r[9+2*i]
            for i in range(28):
                declarations[i]+=r[22+i]
                formats[i]+=verts*r[22+i]
                stable[i]+=verts*r[50+i]
        n=totals["ordinary_samples"]
        if n<20:
            raise ValueError("insufficient ordinary vertex samples")
        all_values=sum(formats)+totals["default_values"]+totals["unknown_values"]
        stages=[{"stage":name,"samples":n,"sampled_cpu_ms":round(phase_cpu[i]/1e6,5),
                  "sampled_wall_ms":round(phase_wall[i]/1e6,5),
                  "mean_cpu_us":round(phase_cpu[i]/n/1e3,5),
                  "mean_wall_us":round(phase_wall[i]/n/1e3,5),
                  "cpu_share_percent":round(100*phase_cpu[i]/max(1,sum(phase_cpu)),3)}
                for i,name in enumerate(STAGES)]
        mix=[{"format":FORMATS[i//4],"components":i%4+1,"sampled_declarations":declarations[i],
              "sampled_attribute_values":formats[i],"stable_ordinary_values":stable[i],
              "share_percent":round(100*formats[i]/max(1,all_values),3)}
             for i in range(28) if declarations[i]]
        out.update(status="observed",records=len(rows),counts=dict(totals),sources=dict(sources),
                   draw_size_histogram=dict(sizes),stages=stages,
                   formats=sorted(mix,key=lambda x:-x["sampled_attribute_values"]),
                   sampled_ordinary_cpu_ms=round(sum(phase_cpu)/1e6,5),
                   stable_ordinary_share_percent=round(100*sum(stable)/max(1,all_values),3),
                   all_declared_attribute_values=all_values)
    except (OSError,ValueError,TypeError) as error:
        out["reason"]=str(error)[:240]
    return out
