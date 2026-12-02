"""Experimental native batch using local, independently matched DMA evidence."""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from spu_discovery import collect, SAMPLE, DMA
from spu_signature_scan import load_segments, analyze
from spu_event_patch import write_if_changed
import hot_spu_region
import spu_auto_regions as auto
import spu_resident_evidence as resident

PROFILE="verified-discovery-batch-v6-resident"
BASE=0x4000
REGIONS=((8,0x100D3C80,0x1D220),(9,0x100F0F00,0x2890),
         (10,0x100FD580,0x1D1A0),(11,0x1011A780,0x1CA0),
         (12,0x100C4280,0x8F00),(13,0x100F8A00,0x4B10),
         (14,0x100B5300,0xEF10),(15,0x100CD200,0x6A10))

def complete_transfer(lines,ea,size):
    intervals=set()
    for line in lines:
        m=DMA.search(line)
        if not m or int(m[1])!=4:
            continue
        src,ls,n=int(m[2],16),int(m[3],16),int(m[4])
        if src-ls==ea-BASE and BASE<=ls<BASE+size and 0<n<=16384 and ls+n<=BASE+size:
            intervals.add((ls,ls+n))
    end=BASE
    for a,b in sorted(intervals):
        if a>end:
            return False
        end=max(end,b)
    return end==BASE+size

def evidence(data,run,automatic=None):
    segments=load_segments(data)
    plans={}
    known=(*auto.LEGACY,*((ea,size) for _,ea,size in REGIONS))
    for image,ea,size in REGIONS:
        offsets={pos+ea-va for pos,va,n in segments if va<=ea and ea+size<=va+n}
        if len(offsets)==1:
            plans[image]={"ea":ea,"size":size,"off":offsets.pop(),"entries":set(),"pcs":set()}
    for folder in sorted(run.glob("boot-*"),reverse=True):
        log=folder/"boot.log"
        if folder.is_symlink() or log.is_symlink() or not log.is_file() or log.stat().st_size>64*1024*1024:
            continue
        with log.open(errors="replace") as f:
            lines=f.readlines()
        if not any("[sky-discovery-dma]" in l for l in lines):
            continue
        report=collect(data,lines,include_pairs=True)
        pairs=set(map(tuple,report["unique_pairs"]))
        if automatic is not None:
            for key,found in auto.collect_session(data,segments,lines,pairs,known).items():
                row=automatic.setdefault(key,dict(found,entries=set(),pcs=set(),sessions=0))
                row["entries"].update(found["entries"])
                row["pcs"].update(found["pcs"])
                row["sessions"]+=1
        correlated=analyze(data,lines).get("pc_correlations",[])
        owners=resident.collect(lines)
        unique={(r["image"],int(r["entry"],16)):int(r["candidate_deltas"][0],16)
                for r in report["entries"] if r["status"]=="unique_candidate"}
        for image,p in plans.items():
            ea,size,off=p["ea"],p["size"],p["off"]
            if not complete_transfer(lines,ea,size):
                continue
            raw=data[off:off+size]
            roots,observed=resident.matched(owners,image,ea,raw)
            p["entries"].update(roots)
            p["pcs"].update(observed)
            p.setdefault("resident_entries",set()).update(roots)
            p.setdefault("resident_pcs",set()).update(observed)
            for line in lines:
                m=SAMPLE.search(line)
                if not m or int(m[1])!=4:
                    continue
                entry,pc=int(m[2],16),int(m[3],16)
                if unique.get((4,entry))!=ea-BASE and (4,entry,pc,ea-BASE) not in pairs:
                    continue
                if entry%4 or pc%4 or not all(BASE<=a<=BASE+size-16 for a in (entry,pc)):
                    continue
                if raw[entry-BASE:entry-BASE+16]==bytes.fromhex(m[4]) and raw[pc-BASE:pc-BASE+16]==bytes.fromhex(m[5]):
                    p["entries"].add(entry)
                    p["pcs"].add(pc)
            # Periodic legacy samples remain useful when the discovery table
            # has filled. Require a unique exact ELF correlation AND the
            # same-session complete transfer; do not infer module ownership
            # from an LS address alone.
            for row in correlated:
                if row.get("consistent_count")!=1:
                    continue
                match=row["consistent"][0]
                if int(match["ea_minus_ls"],16)!=ea-BASE:
                    continue
                entry=int(row["entry"],16)
                pcs={int(pc,16) for pc in match["matched_pcs"]}
                if entry%4 or not BASE<=entry<=BASE+size-16 or len(pcs)<2:
                    continue
                if not all(pc%4==0 and BASE<=pc<=BASE+size-4 for pc in pcs):
                    continue
                if raw[entry-BASE:entry-BASE+16]!=bytes.fromhex(row["signature"]):
                    continue
                p["entries"].add(entry)
                p["pcs"].update(pcs)
    return plans

def prepare(upstream,port,elf):
    from boot_probe import verified_elf
    from roaming_spu import coverage_segments
    _,data=verified_elf(elf)
    automatic={}
    plans=evidence(data,port.parent,automatic)
    target=port/"sky_batch_spu"
    target.mkdir(parents=True,exist_ok=True)
    ledger=target/"automatic_regions.json"
    previous=[]
    if ledger.exists():
        saved=json.loads(ledger.read_text())
        if saved.get("schema")!=1:
            raise ValueError("Unsupported automatic SPU registry")
        previous=[tuple(r) for r in saved["regions"]]
        if any(len(r)!=3 or any(type(x) is not int for x in r) for r in previous):
            raise ValueError("Invalid automatic SPU registry")
    known=(*auto.LEGACY,*((ea,size) for _,ea,size in REGIONS))
    selected=auto.select(automatic,previous,known)
    for image,ea,size in selected:
        plans[image]=automatic[(ea,size)]
    regions=(*REGIONS,*selected)
    prior_ids={r[0] for r in previous}
    print(f"Automatic SPU discovery: {len(automatic)} new-region candidates; {len(selected)} selected ({len(previous)} previously accepted)",flush=True)
    sys.path.insert(0,str(upstream/"tools"))
    from build_spu_workloads import debase_includes
    from spu_lifter import SPULifter,disassemble_spu
    registry=['#include <stdio.h>','#include <stdlib.h>','#include "spu_overlay_residency.h"',
              'extern void spu_begin_image(int);']
    calls=[]
    sources=[]
    results=[]
    for image,ea,size in regions:
        p=plans.get(image)
        row={"image":image,"source_ea":hex(ea),"size":size,"status":"insufficient_evidence"}
        results.append(row)
        if image>=auto.FIRST_ID:
            row["automatic"]=True
            row["evidence_sessions"]=p.get("sessions",0) if p else 0
        if not p or len(p["entries"])<2 or len(p["pcs"])<2:
            continue
        entries=sorted(p["entries"])
        pcs=sorted(p["pcs"])
        raw=data[p["off"]:p["off"]+size]
        row.update(observed_entries=[hex(x) for x in entries],sampled_pcs=len(pcs),
                   resident_entries=[hex(x) for x in sorted(p.get("resident_entries",()))],
                   resident_sampled_pcs=len(p.get("resident_pcs",())))
        manifest={"profile":PROFILE,"sha256":hashlib.sha256(raw).hexdigest(),
                  "entries":entries,"pcs":pcs}
        dest=target/f"image{image}"
        prefix=f"hs_batch{image}_"
        files=("spu_recomp.c","spu_recomp.h","lift_report.json")
        old={}
        old_input={}
        intact=False
        try:
            old=json.loads((dest/"manifest.json").read_text())
            old_input=old.get("input",{})
            intact=(old_input.get("profile") in ("verified-discovery-batch-v1","verified-discovery-batch-v2","verified-discovery-batch-v3","verified-discovery-batch-v4","verified-discovery-batch-v5-auto",PROFILE)
                    and old_input.get("sha256")==manifest["sha256"]
                    and all((dest/n).is_file() and hashlib.sha256((dest/n).read_bytes()).hexdigest()
                            ==old.get("files",{}).get(n) for n in files))
        except (OSError,ValueError):
            intact=False
        cached=intact and old_input.get("entries")==entries and old_input.get("pcs")==pcs
        try:
            print(f"SPU batch image {image}: {len(entries)} entries, {len(pcs)} sampled PCs",flush=True)
            with tempfile.TemporaryDirectory(prefix=f"batch-{image}-",dir=port) as tmp:
                temp=Path(tmp)
                if not cached:
                    # Seed prior validated dispatch starts before exploring new
                    # paths. Expansions still pass the original strict coverage
                    # checks, and retain the prior lift if any check fails.
                    roots=set(entries)
                    observed=set(pcs)
                    if intact:
                        prior=json.loads((dest/"lift_report.json").read_text())
                        if prior.get("unsupported"):
                            raise ValueError("Prior lift contains unsupported instructions")
                        for a,b in prior["functions"]:
                            if a%4 or b%4 or not BASE<=a<b<=BASE+size:
                                raise ValueError("Invalid prior function bounds")
                            roots.add(a)
                            observed.add(b-4)
                    roots=sorted(roots)
                    bounds=hot_spu_region.reachable(disassemble_spu(raw,BASE),
                        SPULifter._branch_target,BASE,size,roots[0],roots[1:],observed)
                    src=temp/"module.bin"
                    funcs=temp/"functions.json"
                    src.write_bytes(raw)
                    funcs.write_text(json.dumps([{"start":a,"end":b} for a,b in bounds]))
                    subprocess.run([sys.executable,str(upstream/"tools/spu_lifter.py"),str(src),
                        "--base",hex(BASE),"--functions",str(funcs),"--symbol-prefix",prefix,
                        "--return-entries","--merge-chunks","--report",str(temp/"lift_report.json"),
                        "-o",str(temp)],check=True)
                    for n in files[:2]:
                        debase_includes(str(temp/n))
                generated=dest if cached else temp
                lift=json.loads((generated/"lift_report.json").read_text())
                emitted=lift["functions"]
                if lift.get("unsupported") or not set(entries).issubset({a for a,b in emitted}):
                    raise ValueError("Unsupported instruction or missing observed entry")
                if any(not any(a<=pc<b for a,b in emitted) for pc in pcs):
                    raise ValueError("Missing sampled execution coverage")
                segments=coverage_segments(emitted,BASE,size)
                span=max(b for a,b in segments)-BASE
                if intact and not cached:
                    prior_functions=json.loads((dest/"lift_report.json").read_text())["functions"]
                    # Every previous entry must still be dispatchable. Do not
                    # accept an expansion that silently shrinks native coverage.
                    if not {a for a,b in prior_functions}.issubset({a for a,b in emitted}):
                        raise ValueError("Expansion would remove prior dispatch entries")
                    old_code=coverage_segments(prior_functions,BASE,size,maximum=len(prior_functions))
                    new_code=coverage_segments(emitted,BASE,size,maximum=len(emitted))
                    if any(not any(c<=a and b<=d for c,d in new_code) for a,b in old_code):
                        raise ValueError("Expansion would remove prior native coverage")
                if not cached:
                    for n in files:
                        write_if_changed(dest/n,(temp/n).read_text())
                    write_if_changed(dest/"manifest.json",json.dumps({"input":manifest,
                        "files":{n:hashlib.sha256((dest/n).read_bytes()).hexdigest() for n in files}},indent=2))
            verified=sum(b-a for a,b in segments)
            row.update(status="prepared",verified_bytes=verified,covered_sampled_pcs=len(pcs),
                       functions=len(emitted),cache_reused=cached)
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,KeyError) as error:
            # Never discard the previous verified module just because a new
            # expansion failed. Recheck the cached source digests and coverage.
            reason=str(error)[:250]
            try:
                if not intact or not all(hashlib.sha256((dest/n).read_bytes()).hexdigest()
                            ==old.get("files",{}).get(n) for n in files):
                    raise ValueError("No intact prior module")
                old_entries=set(old_input["entries"])
                old_pcs=set(old_input["pcs"])
                if not old_entries.issubset(p["entries"]) or not old_pcs.issubset(p["pcs"]):
                    raise ValueError("Prior evidence no longer present")
                lift=json.loads((dest/"lift_report.json").read_text())
                emitted=lift["functions"]
                if lift.get("unsupported") or not old_entries.issubset({a for a,b in emitted}):
                    raise ValueError("Prior lift validation failed")
                if any(not any(a<=pc<b for a,b in emitted) for pc in old_pcs):
                    raise ValueError("Prior coverage incomplete")
                segments=coverage_segments(emitted,BASE,size)
                span=max(b for a,b in segments)-BASE
                verified=sum(b-a for a,b in segments)
                row.update(status="prepared",verified_bytes=verified,
                           covered_sampled_pcs=sum(any(a<=pc<b for a,b in emitted) for pc in pcs),
                           functions=len(emitted),cache_reused=True,expansion_rejected=reason)
                print(f"SPU batch image {image}: prior validated lift retained; {reason}",flush=True)
            except (OSError,ValueError,RuntimeError,KeyError):
                if image in prior_ids:
                    raise ValueError(f"Cannot retain prior automatic SPU image {image}: {reason}")
                row.update(status="skipped",reason=reason)
                print(f"SPU batch image {image} skipped: {reason}",flush=True)
                continue
        sources.append(f"sky_batch_spu/image{image}/spu_recomp.c")
        registry.append(f"extern void {prefix}spu_recomp_register(void);")
        for k,(a,b) in enumerate(segments):
            chunk=raw[a-BASE:b-BASE]
            registry += [f"static const uint8_t bytes{image}_{k}[] = {{"]+[
                ",".join(f"0x{x:02X}" for x in chunk[j:j+16])+"," for j in range(0,len(chunk),16)]+["};"]
        registry += [f"static const spu_overlay_code_segment seg{image}[] = {{"]+[
            f"{{0x{a:X}u,sizeof bytes{image}_{k},bytes{image}_{k}}}," for k,(a,b) in enumerate(segments)]+["};"]
        calls += [f"    spu_begin_image({image});",
                  f"    {prefix}spu_recomp_register();",
                  f"    int ok{image}=spu_overlay_register_verified_region(0x{ea:X}u,0x4000u,0x{span:X}u,{image},seg{image},{len(segments)});",
                  f'    fprintf(stderr,"[sky-roaming] image={image} source=0x{ea:X} span=0x{span:X} verified_bytes={verified} registered=%d\\n",ok{image});']
    accepted={r["image"] for r in results if r["status"]=="prepared"}
    if not prior_ids.issubset(accepted):
        raise ValueError("Automatic SPU expansion would remove a previously accepted module")
    registry += ["__attribute__((constructor)) static void register_batch(void) {",
                 '    if (getenv("SKY_BATCH_OFF") || getenv("SKY_ROAMING_OFF")) return;']+calls+["    spu_begin_image(0);","}"]
    write_if_changed(target/"registry.c","\n".join(registry)+"\n")
    sources.insert(0,"sky_batch_spu/registry.c")
    cmake=["set(_sky_batch"]+['    "${CMAKE_CURRENT_LIST_DIR}/'+n+'"' for n in sources]+[
        ')','target_sources(MyGameRecomp PRIVATE ${_sky_batch})',
        'set_source_files_properties(${_sky_batch} PROPERTIES',
        '    INCLUDE_DIRECTORIES "${PS3RECOMP_DIR}/runtime/spu"',
        '    COMPILE_DEFINITIONS SPU_USE_DISPATCH_MT COMPILE_OPTIONS "-O2")']
    write_if_changed(port/"sky_batch_spu.cmake","\n".join(cmake)+"\n")
    main=port/"CMakeLists.txt"
    original=main.read_text()
    include='\n# Skyforged discovery batch\ninclude("${CMAKE_CURRENT_LIST_DIR}/sky_batch_spu.cmake")\n'
    if "# Skyforged discovery batch" not in original:
        write_if_changed(main,original+include)
    elif include.strip() not in original:
        raise ValueError("Unexpected batch CMake marker")
    write_if_changed(ledger,json.dumps({"schema":1,"regions":[r for r in selected if r[0] in accepted]},indent=2)+"\n")
    candidates=[{"source_ea":hex(p["ea"]),"size":p["size"],"matched_entries":len(p["entries"]),
                 "matched_pcs":len(p["pcs"]),"sessions":p["sessions"]}
                for p in sorted(automatic.values(),key=lambda p:(-len(p["pcs"]),p["ea"]))]
    return {"profile":PROFILE,"modules":results,"prepared":len(accepted),
            "automatic":{"candidate_count":len(candidates),"candidates":candidates[:128],
                         "selected":len(selected),"prepared":sum(i>=auto.FIRST_ID for i in accepted),
                         "new_prepared":sum(i>=auto.FIRST_ID and i not in prior_ids for i in accepted)}}
