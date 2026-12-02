"""Read-only local SPU discovery catalog. Candidate matches are not verified lifts."""
import json
import re
from collections import defaultdict
from pathlib import Path
from spu_signature_scan import load_segments
from validate_build import write_report

SAMPLE=re.compile(r"\[sky-discovery\] img=(-?\d+) entry=([0-9A-Fa-f]{5}) pc=([0-9A-Fa-f]{5}) entry_sig=([0-9A-Fa-f]{32}) pc_sig=([0-9A-Fa-f]{32})")
DMA=re.compile(r"\[sky-discovery-dma\] img=(-?\d+) ea=([0-9A-Fa-f]{8}) ls=([0-9A-Fa-f]{5}) size=(\d+)")
LIMIT=4096

def collect(data,lines,include_pairs=False):
    segments=load_segments(data)
    samples=set()
    transfers=set()
    def file_offset(ea,size):
        hits={pos+ea-va for pos,va,n in segments if va<=ea and ea+size<=va+n}
        return next(iter(hits)) if len(hits)==1 else None
    for line in lines:
        m=SAMPLE.search(line)
        if m and len(samples)<LIMIT:
            image=int(m[1]); entry=int(m[2],16); pc=int(m[3],16)
            if entry%4==0 and pc%4==0 and max(entry,pc)<=0x3fff0:
                samples.add((image,entry,pc,m[4].upper(),m[5].upper()))
        m=DMA.search(line)
        if m and len(transfers)<LIMIT:
            image=int(m[1]); ea=int(m[2],16); ls=int(m[3],16); size=int(m[4])
            if 128<=size<=16384 and ls+size<=0x40000:
                off=file_offset(ea,size)
                if off is not None:
                    transfers.add((image,ea,ls,size,off))
    # Index actual file-backed transfers by LS page. Compare exact entry and PC
    # bytes, requiring both to share the same EA-LS translation. Independent
    # transfers may be contiguous parts of one image; no module boundary inferred.
    pages=defaultdict(list)
    for image,ea,ls,size,off in sorted(transfers):
        for page in range(ls//4096,(ls+size-1)//4096+1):
            pages[(image,page)].append((ea,ls,size,off))
    def candidates(image,ls,sig):
        needle=bytes.fromhex(sig)
        return {ea-base for ea,base,size,off in pages[(image,ls//4096)]
                if base<=ls and ls+16<=base+size and data[off+ls-base:off+ls-base+16]==needle}
    found=defaultdict(lambda:{"pcs":set(),"deltas":set(),"matched_pcs":set()})
    pairs=set()
    for image,entry,pc,es,ps in sorted(samples):
        row=found[(image,entry)]
        row["pcs"].add(pc)
        matched=candidates(image,entry,es)&candidates(image,pc,ps)
        if matched:
            row["matched_pcs"].add(pc)
            row["deltas"].update(matched)
            if include_pairs and len(matched)==1:
                pairs.add((image,entry,pc,next(iter(matched))))
    rows=[]
    for (image,entry),r in sorted(found.items()):
        rows.append({"image":image,"entry":hex(entry),"sampled_pcs":len(r["pcs"]),
                     "matched_pcs":len(r["matched_pcs"]),"candidate_deltas":[hex(x) for x in sorted(r["deltas"])],
                     "status":"unique_candidate" if len(r["deltas"])==1 else "ambiguous" if r["deltas"] else "unresolved"})
    rows.sort(key=lambda r:(-r["matched_pcs"],-r["sampled_pcs"],r["image"],r["entry"]))
    return {**({"unique_pairs":sorted(pairs)} if include_pairs else {}),"schema":1,"sample_count":len(samples),"file_backed_dma_ranges":len(transfers),
            "entries":rows,"note":"Observed signatures and DMA candidates only. No automatic registration, module boundary proof or measured call counts."}

def update_catalog(run,boot_id,report):
    path=run/"spu_discovery_db.json"
    try:
        old=json.loads(path.read_text())
        if old.get("schema")!=1: old={}
    except (OSError,ValueError):
        old={}
    sessions=old.get("sessions",[])
    if boot_id in sessions:
        return old
    if not report["sample_count"]:
        return old
    by_key={(r["image"],r["entry"]):r for r in old.get("entries",[])}
    for row in report["entries"]:
        key=(row["image"],row["entry"])
        prior=by_key.get(key,{})
        deltas=sorted(set(prior.get("candidate_deltas",[]))|set(row["candidate_deltas"]))
        by_key[key]={**row,"candidate_deltas":deltas,
                     "sampled_pcs":max(row["sampled_pcs"],prior.get("sampled_pcs",0)),
                     "matched_pcs":max(row["matched_pcs"],prior.get("matched_pcs",0)),
                     "sessions":prior.get("sessions",0)+1,
                     "status":"unique_candidate" if len(deltas)==1 else "ambiguous" if deltas else "unresolved"}
    rows=sorted(by_key.values(),key=lambda r:(-r["matched_pcs"],-r["sampled_pcs"],r["image"],r["entry"]))
    result={"schema":1,"sessions":(sessions+[boot_id])[-256:],"entry_count":len(rows),
            "unique_candidates":sum(r["status"]=="unique_candidate" for r in rows),
            "entries":rows[:8192],"latest_sample_count":report["sample_count"],
            "latest_dma_ranges":report["file_backed_dma_ranges"]}
    write_report(run,"spu_discovery_db.json",result)
    return result
