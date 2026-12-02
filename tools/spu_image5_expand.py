"""Locally proven extension of the existing image 5, not a second registry."""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from spu_discovery import collect, SAMPLE
from spu_signature_scan import load_segments
import hot_spu_region

EA=0x10066D00
BASE=0x4000
OLD_SIZE=0xF780
SIZE=0x11300
ENTRY=0x13C20
TAIL=BASE+OLD_SIZE
POLICY=re.compile(r"\[sky-policy\] image=4 pc=0x([0-9A-Fa-f]+) word=([0-9A-Fa-f]{8}) entry=0x([0-9A-Fa-f]+)")
ORIGIN=re.compile(r"\[sky-spu-origin\] pc=0x([0-9A-Fa-f]+) entry=0x([0-9A-Fa-f]+).*?slot=\d+,img=5,ea=10066D00,ls=04000,size=F780,verify=2(?:\s|$)",re.I)

def evidence(data,run):
    from spu_batch import complete_transfer
    offsets={pos+EA-va for pos,va,n in load_segments(data) if va<=EA and EA+SIZE<=va+n}
    if len(offsets)!=1:
        return None
    off=offsets.pop()
    raw=data[off:off+SIZE]
    if len(raw)!=SIZE:
        return None
    pcs=set()
    sessions=0
    for folder in sorted(run.glob("boot-*"),reverse=True):
        log=folder/"boot.log"
        if folder.is_symlink() or log.is_symlink() or not log.is_file() or log.stat().st_size>64*1024*1024:
            continue
        lines=log.read_text(errors="replace").splitlines()
        if not complete_transfer(lines,EA,SIZE):
            continue
        pairs=set(map(tuple,collect(data,lines,include_pairs=True)["unique_pairs"]))
        matched=False
        for line in lines:
            m=SAMPLE.search(line)
            if not m or int(m[1])!=4 or int(m[2],16)!=ENTRY:
                continue
            pc=int(m[3],16)
            if (4,ENTRY,pc,EA-BASE) not in pairs or pc%4 or not TAIL<=pc<=BASE+SIZE-16:
                continue
            if raw[ENTRY-BASE:ENTRY-BASE+16]==bytes.fromhex(m[4]) and raw[pc-BASE:pc-BASE+16]==bytes.fromhex(m[5]):
                matched=True
                pcs.add(pc)
        if not matched:
            continue
        sessions+=1
        # Additional instruction addresses must have matching adjacent
        # residency metadata and an exact local word, in the same session.
        # The old residency span does NOT verify the tail by itself.
        for first,second in zip(lines,lines[1:]):
            p,o=POLICY.search(first),ORIGIN.search(second)
            if not p or not o:
                continue
            pc,entry=int(p[1],16),int(p[3],16)
            if entry!=ENTRY or int(o[1],16)!=pc or int(o[2],16)!=entry or pc%4 or not TAIL<=pc<=BASE+SIZE-4:
                continue
            if raw[pc-BASE:pc-BASE+4]==bytes.fromhex(p[2]):
                pcs.add(pc)
    if not sessions or len(pcs)<2:
        return None
    return {"size":SIZE,"sha256":hashlib.sha256(raw).hexdigest(),
            "entry":ENTRY,"pcs":sorted(pcs),"sessions":sessions,"offset":off}

def assert_preserved(prior,new,coverage_segments):
    old=prior["functions"]
    fresh=new["functions"]
    if not {a for a,b in old}.issubset({a for a,b in fresh}):
        raise ValueError("Image 5 expansion loses previous dispatch starts")
    before=coverage_segments(old,BASE,SIZE,maximum=len(old))
    after=coverage_segments(fresh,BASE,SIZE,maximum=len(fresh))
    if any(not any(c<=a and b<=d for c,d in after) for a,b in before):
        raise ValueError("Image 5 expansion loses previous code coverage")
    old_bad=prior.get("unsupported",{})
    new_bad=new.get("unsupported",{})
    if any(k not in old_bad or n>old_bad[k] for k,n in new_bad.items()):
        raise ValueError("Image 5 expansion introduces unsupported instructions")

def attempt(upstream,temp,dest,data,proof,coverage_segments):
    from spu_lifter import SPULifter,disassemble_spu
    from build_spu_workloads import debase_includes
    raw=data[proof["offset"]:proof["offset"]+SIZE]
    if hashlib.sha256(raw).hexdigest()!=proof["sha256"]:
        raise ValueError("Image 5 extension digest mismatch")
    prior=json.loads((dest/"lift_report.json").read_text())
    # Restrict discovery to the newly observed tail. Existing function
    # boundaries come from the already generated baseline, not a blind scan.
    tail=hot_spu_region.reachable(disassemble_spu(raw[OLD_SIZE:],TAIL),
        SPULifter._branch_target,TAIL,SIZE-OLD_SIZE,ENTRY,(),proof["pcs"])
    bounds=[tuple(r) for r in prior["functions"]]+tail
    coverage_segments(bounds,BASE,SIZE)
    work=temp/"image5_expansion"
    work.mkdir()
    source=work/"module.bin"
    funcs=work/"functions.json"
    source.write_bytes(raw)
    funcs.write_text(json.dumps([{"start":a,"end":b} for a,b in bounds]))
    subprocess.run([sys.executable,str(upstream/"tools/spu_lifter.py"),str(source),
        "--base",hex(BASE),"--functions",str(funcs),"--symbol-prefix","hs_roam5_",
        "--return-entries","--report",str(work/"lift_report.json"),"-o",str(work)],check=True)
    lifted=json.loads((work/"lift_report.json").read_text())
    assert_preserved(prior,lifted,coverage_segments)
    emitted=lifted["functions"]
    if ENTRY not in {a for a,b in emitted} or any(not any(a<=pc<b for a,b in emitted) for pc in proof["pcs"]):
        raise ValueError("Image 5 expansion misses observed execution")
    if any(a<TAIL<b for a,b in emitted):
        raise ValueError("Image 5 function crosses original region boundary")
    extra=[(a,b) for a,b in emitted if a>=TAIL]
    segments=[(BASE,TAIL)]+coverage_segments(extra,TAIL,SIZE-OLD_SIZE,maximum=7)
    if "hs_roam5_spu_recomp_register" not in (work/"spu_recomp.h").read_text():
        raise ValueError("Missing image 5 expansion registry")
    for n in ("spu_recomp.c","spu_recomp.h"):
        debase_includes(str(work/n))
    # Leave validated sources in their private staging directory. The caller
    # promotes them only after checking all previous coverage requirements.
    return {"status":"prepared","functions_before":len(prior["functions"]),
            "functions_after":len(emitted),"sampled_pcs":len(proof["pcs"]),
            "segments":segments,"span":max(b for a,b in segments)-BASE}
