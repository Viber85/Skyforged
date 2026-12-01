"""Experimental native batch using local, independently matched DMA evidence."""
import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from spu_discovery import collect, SAMPLE, DMA
from spu_signature_scan import load_segments
from spu_event_patch import write_if_changed
import hot_spu_region

PROFILE="verified-discovery-batch-v1"
BASE=0x4000
REGIONS=((8,0x100D3C80,0x1D220),(9,0x100F0F00,0x2890),
         (10,0x100FD580,0x1D1A0),(11,0x1011A780,0x1CA0))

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

def evidence(data,run):
    segments=load_segments(data)
    plans={}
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
        report=collect(data,lines)
        unique={(r["image"],int(r["entry"],16)):int(r["candidate_deltas"][0],16)
                for r in report["entries"] if r["status"]=="unique_candidate"}
        for p in plans.values():
            ea,size,off=p["ea"],p["size"],p["off"]
            if not complete_transfer(lines,ea,size):
                continue
            raw=data[off:off+size]
            for line in lines:
                m=SAMPLE.search(line)
                if not m or int(m[1])!=4:
                    continue
                entry,pc=int(m[2],16),int(m[3],16)
                if unique.get((4,entry))!=ea-BASE:
                    continue
                if entry%4 or pc%4 or not all(BASE<=a<=BASE+size-16 for a in (entry,pc)):
                    continue
                if raw[entry-BASE:entry-BASE+16]==bytes.fromhex(m[4]) and raw[pc-BASE:pc-BASE+16]==bytes.fromhex(m[5]):
                    p["entries"].add(entry)
                    p["pcs"].add(pc)
    return plans

def prepare(upstream,port,elf):
    from boot_probe import verified_elf
    from roaming_spu import coverage_segments
    _,data=verified_elf(elf)
    plans=evidence(data,port.parent)
    target=port/"sky_batch_spu"
    target.mkdir(parents=True,exist_ok=True)
    sys.path.insert(0,str(upstream/"tools"))
    from build_spu_workloads import debase_includes
    from spu_lifter import SPULifter,disassemble_spu
    registry=['#include <stdio.h>','#include <stdlib.h>','#include "spu_overlay_residency.h"',
              'extern void spu_begin_image(int);']
    calls=[]
    sources=[]
    results=[]
    for image,ea,size in REGIONS:
        p=plans.get(image)
        row={"image":image,"source_ea":hex(ea),"size":size,"status":"insufficient_evidence"}
        results.append(row)
        if not p or len(p["entries"])<2 or len(p["pcs"])<2:
            continue
        entries=sorted(p["entries"])
        pcs=sorted(p["pcs"])
        raw=data[p["off"]:p["off"]+size]
        row.update(observed_entries=[hex(x) for x in entries],sampled_pcs=len(pcs))
        manifest={"profile":PROFILE,"sha256":hashlib.sha256(raw).hexdigest(),
                  "entries":entries,"pcs":pcs}
        dest=target/f"image{image}"
        prefix=f"hs_batch{image}_"
        files=("spu_recomp.c","spu_recomp.h","lift_report.json")
        try:
            old=json.loads((dest/"manifest.json").read_text())
            cached=old.get("input")==manifest and all((dest/n).is_file() and
                hashlib.sha256((dest/n).read_bytes()).hexdigest()==old.get("files",{}).get(n) for n in files)
        except (OSError,ValueError):
            cached=False
        try:
            print(f"SPU batch image {image}: {len(entries)} entries, {len(pcs)} sampled PCs",flush=True)
            with tempfile.TemporaryDirectory(prefix=f"batch-{image}-",dir=port) as tmp:
                temp=Path(tmp)
                if not cached:
                    bounds=hot_spu_region.reachable(disassemble_spu(raw,BASE),
                        SPULifter._branch_target,BASE,size,entries[0],entries[1:],pcs)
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
                if not cached:
                    for n in files:
                        write_if_changed(dest/n,(temp/n).read_text())
                    write_if_changed(dest/"manifest.json",json.dumps({"input":manifest,
                        "files":{n:hashlib.sha256((dest/n).read_bytes()).hexdigest() for n in files}},indent=2))
            verified=sum(b-a for a,b in segments)
            row.update(status="prepared",verified_bytes=verified,covered_sampled_pcs=len(pcs),
                       functions=len(emitted),cache_reused=cached)
        except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,KeyError) as error:
            row.update(status="skipped",reason=str(error)[:250])
            print(f"SPU batch image {image} skipped: {error}",flush=True)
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
    return {"profile":PROFILE,"modules":results,"prepared":sum(r["status"]=="prepared" for r in results)}
