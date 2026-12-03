"""Read bounded native timestamp records in the host boot clock.

The measured GPU spans include pipeline dependencies and possible queue
stalls. They are not exclusive shader time or device utilization.
"""
import math
import re
import statistics
import struct
from collections import defaultdict
from pathlib import Path

PROFILE="vk-sync-timestamp-v1"
TRACE="gpu_timestamps.bin"
REPORT="gpu_timestamp_report.json"
ROW=struct.Struct("=7Q")
CAP=262144
REASONS=("image_destroy","buffer_destroy","command_begin","guest_sync","present_thread","present",
         "op_limit","framebuffer_drop","pipeline_release","shutdown","staging_full","draw_alloc_retry",
         "unbatched_draw","begin_texture_legacy_upload","begin_guest_legacy_draw","begin_legacy_draw",
         "begin_legacy_clear","begin_upload_fallback","begin_color_create","begin_depth_create",
         "begin_color_clear","begin_depth_clear","begin_color_readback","begin_texture_create",
         "begin_color_snapshot","begin_depth_snapshot_create","begin_depth_snapshot_copy",
         "begin_depth_readback","begin_scratch_depth","begin_batch_upload","begin_batch_draw",
         "begin_draw_fallback","begin_init")
ENABLED=re.compile(r"\[sky-gpu-time\] enabled bits=(\d+) period_ns=([\d.eE+-]+) sample=(\d+)")
FINAL=re.compile(r"\[sky-gpu-time\] final records=(\d+) failed=(\d+)")

def category(tag):
    if 0<=tag<len(REASONS):
        return "batch",REASONS[tag]
    if 100<=tag<100+len(REASONS):
        return "one_shot",REASONS[tag-100]
    if tag==200:
        return "present_readback","present_readback"
    if tag==201:
        return "window_blit","window_blit"
    raise ValueError("unknown GPU trace category")

def metadata(lines):
    out={"enabled":False,"final":False,"failed":False}
    for line in lines:
        if "[sky-gpu-time] disabled:" in line:
            out.update(failed=True,reason=line.split("disabled:",1)[1].strip()[:240])
        m=ENABLED.search(line)
        if m:
            out.update(enabled=True,valid_bits=int(m[1]),period_ns=float(m[2]),sample_period=int(m[3]))
        m=FINAL.search(line)
        if m:
            out.update(final=True,records=int(m[1]),failed=out["failed"] or int(m[2])!=0)
    return out

def read_rows(path):
    path=Path(path)
    if not path.is_file() or path.is_symlink():
        raise ValueError("GPU timestamp trace missing")
    size=path.stat().st_size
    if not size or size%ROW.size or size>=CAP*ROW.size:
        raise ValueError("GPU timestamp trace empty, incomplete or capped")
    rows=list(ROW.iter_unpack(path.read_bytes()))
    for t,tag,gpu,submit,wait,ops,draws in rows:
        category(tag)
        if not t or gpu>=60_000_000_000 or submit+wait>t or draws>ops or ops>1024:
            raise ValueError("invalid GPU timestamp record")
    if any(b[0]<a[0] for a,b in zip(rows,rows[1:])):
        raise ValueError("GPU timestamp host clock out of order")
    return rows

def stats(rows):
    if not rows:
        return {}
    def metric(idx):
        vals=sorted(r[idx]/1e6 for r in rows)
        return {"mean_ms":round(statistics.mean(vals),5),
                "median_ms":round(statistics.median(vals),5),
                "p95_ms":round(vals[max(0,math.ceil(.95*len(vals))-1)],5),
                "sampled_total_ms":round(sum(vals),3)}
    return {"samples":len(rows),"gpu_span":metric(2),
            "host_submit_to_wait":metric(3),"host_fence_wait":metric(4),
            "sampled_operations":sum(r[5] for r in rows),
            "sampled_draws":sum(r[6] for r in rows)}

def summarize(path,origin_ns,meta,start=0,end=None):
    report={"schema":1,"profile":PROFILE,"metadata":meta,
        "status":"unavailable","window_s":[start,end],
        "note":"Sampled top-to-bottom GPU spans and existing host fence wait, not exclusive shader time or utilization. Submit-to-wait includes host work between submit and wait. Groups and reasons are alternative breakdowns, not additive. Samples use fence completion host timestamps; boundary-crossing samples are excluded."}
    try:
        if not meta.get("enabled") or meta.get("failed"):
            raise ValueError(meta.get("reason","GPU timestamp profiler not active or failed"))
        if meta.get("sample_period")!=8 or not 1<=meta.get("valid_bits",0)<=64 or not 0<meta.get("period_ns",0)<100000:
            raise ValueError("unexpected GPU timestamp metadata")
        if type(origin_ns) is not int or origin_ns<=0 or start<0 or (end is not None and end<=start):
            raise ValueError("invalid GPU trace clock/window")
        rows=read_rows(path)
        if meta.get("final") and len(rows)!=meta.get("records"):
            raise ValueError("final GPU trace count mismatch")
        lo=origin_ns+round(start*1e9)
        hi=origin_ns+round(end*1e9) if end is not None else None
        if rows[0][0]<origin_ns:
            raise ValueError("GPU trace precedes boot clock")
        if start and (rows[0][0]>lo or rows[-1][0]<hi):
            raise ValueError("GPU trace does not bracket benchmark window")
        selected=[r for r in rows if r[0]-r[3]-r[4]>=lo and (hi is None or r[0]<hi)]
        by_group=defaultdict(list)
        by_reason=defaultdict(list)
        for row in selected:
            group,reason=category(row[1])
            by_group[group].append(row)
            by_reason[group+":"+reason].append(row)
        if any(len(by_group[k])<5 for k in ("batch","present_readback","window_blit")):
            raise ValueError("insufficient samples in required GPU groups")
        report.update(status="observed",records=len(rows),selected_samples=len(selected),
                      groups={k:stats(v) for k,v in by_group.items()},
                      reasons={k:stats(v) for k,v in by_reason.items()})
    except (OSError,ValueError,TypeError) as error:
        report["reason"]=str(error)[:240]
    return report
