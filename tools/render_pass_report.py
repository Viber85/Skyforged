"""Parse bounded submitted-main-command-buffer observations."""
import re
import struct
import statistics
from collections import Counter
from pathlib import Path

PROFILE="vk-render-pass-observe-v1"
TRACE="render_pass_trace.bin"
REPORT="render_pass_report.json"
ROW=struct.Struct("=32Q")
CAP=65536
FIELDS=("draws","pass_begins","pass_ends","barriers","all_commands_barriers",
        "transfer_clear_commands","adjacent_pairs","same_attachment_candidates",
        "target_changes","same_attachment_interrupted")
FINAL=re.compile(r"\[sky-pass\] final records=(\d+) failed=(\d+)")

def metadata(lines):
    out={"enabled":False,"failed":False,"final":False}
    for line in lines:
        if "[sky-pass] enabled group=8 bins=8" in line:
            out["enabled"]=True
        if "[sky-pass] disabled:" in line:
            out.update(failed=True,reason=line.split("disabled:",1)[1].strip()[:240])
        m=FINAL.search(line)
        if m:
            out.update(final=True,records=int(m[1]),failed=out["failed"] or int(m[2])!=0)
    return out

def summarize(path,origin_ns,meta,start=0,end=None,guest_events=None):
    out={"schema":1,"profile":PROFILE,"metadata":meta,"status":"unavailable",
         "window_s":[start,end],
         "note":"Submitted main command buffers only. Completion clock attribution; batches crossing the window start may be included. Same-attachment candidates are not proven safe merges. Existing barriers remain. GPU groups are the first uninterrupted eight same-attachment draws of selected batches, including intervening draw barriers. Not exclusive shader time; short or interrupted runs are not sampled. Dimension bins are bounded per submission."}
    try:
        if not meta.get("enabled") or meta.get("failed"):
            raise ValueError(meta.get("reason","render pass profiler not active or failed"))
        path=Path(path)
        if not path.is_file() or path.is_symlink():
            raise ValueError("render pass trace missing")
        size=path.stat().st_size
        if not size or size%ROW.size or size>=CAP*ROW.size:
            raise ValueError("render pass trace incomplete or capped")
        if type(origin_ns) is not int or origin_ns<=0 or start<0 or (end is not None and end<=start):
            raise ValueError("invalid render pass window")
        rows=list(ROW.iter_unpack(path.read_bytes()))
        if meta.get("final") and len(rows)!=meta.get("records"):
            raise ValueError("render pass final count mismatch")
        if rows[0][0]<origin_ns or any(b[0]<a[0] for a,b in zip(rows,rows[1:])):
            raise ValueError("invalid render pass completion clock")
        lo=origin_ns+round(start*1e9)
        hi=origin_ns+round(end*1e9) if end is not None else None
        if start and (rows[0][0]>lo or (hi is not None and rows[-1][0]<hi)):
            raise ValueError("render pass trace does not bracket window")
        total=Counter()
        dims=Counter()
        groups=[]
        selected=0
        for r in rows:
            t,draws,begins,ends,barriers,broad,other,adjacent,same,changes,interrupted,valid,ns,overflow,rejected,reserved=r[:16]
            if (begins!=ends or draws>begins or broad>barriers or
                same+changes+interrupted!=adjacent or adjacent>draws or
                valid not in (0,1) or rejected not in (0,1) or valid+rejected>1 or
                (valid and draws<8) or (not valid and ns) or ns>=60_000_000_000 or reserved):
                raise ValueError("invalid render pass counters")
            pairs=list(zip(r[16::2],r[17::2]))
            if sum(v for _,v in pairs)+overflow!=draws:
                raise ValueError("render target dimension counters mismatch")
            if not (t>=lo and (hi is None or t<hi)):
                continue
            selected+=1
            total.update(dict(zip(FIELDS,r[1:11])))
            total["dimension_overflow_draws"]+=overflow
            total["interrupted_group_attempts"]+=rejected
            for key,count in pairs:
                if count:
                    n=key>>56
                    w=(key>>24)&0xffffff
                    h=key&0xffffff
                    if not (1<=n<=4 and w and h):
                        raise ValueError("invalid target dimensions")
                    dims[(w,h,n)]+=count
            if valid: groups.append(ns/1e6)
        if not selected or not total["draws"] or not total["pass_begins"]:
            raise ValueError("no main draw observations in selected window")
        out.update(status="observed",records=len(rows),selected_submissions=selected,
            counts=dict(total),target_dimensions=[{"width":w,"height":h,"color_targets":n,"draws":v}
            for (w,h,n),v in dims.most_common()],
            candidate_share_of_draws=round(100*total["same_attachment_candidates"]/total["draws"],3),
            candidate_share_of_adjacent_pairs=round(100*total["same_attachment_candidates"]/max(1,total["adjacent_pairs"]),3),
            gpu_groups={"samples":len(groups),"draws_per_group":8,
                        "mean_ms":round(statistics.mean(groups),5) if groups else None,
                        "median_ms":round(statistics.median(groups),5) if groups else None,
                        "max_ms":round(max(groups),5) if groups else None})
        if type(guest_events) is int and guest_events>0:
            out["per_guest_flip_average"]={k:round(total[k]/guest_events,3)
                for k in ("draws","pass_begins","barriers","all_commands_barriers",
                          "target_changes","same_attachment_candidates")}
            out["guest_flip_events"]=guest_events
    except (OSError,ValueError,TypeError) as error:
        out["reason"]=str(error)[:240]
    return out
