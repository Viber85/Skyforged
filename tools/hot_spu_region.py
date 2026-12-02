"""Locally verify a sampled streamed SPU region before attempting native generation."""
import re
from spu_signature_scan import analyze, load_segments

EA=0x100F3800
BASE=0x4000
SIZE=14240
ENTRY=0x49C0
DMA=re.compile(r"\[dma-range\] pc=0x[0-9a-fA-F]+ cmd=0x40 lsa=0x04000 ea=0x100F3800 size=14240\b",re.I)

def evidence(data,run):
    offsets={pos+EA-va for pos,va,size in load_segments(data) if va<=EA and EA+SIZE<=va+size}
    if len(offsets)!=1:
        raise ValueError("Image 7 has no unique file-backed source")
    off=offsets.pop()
    from spu_discovery import collect, SAMPLE
    from spu_batch import complete_transfer
    raw=data[off:off+SIZE]
    original=False
    entries=set()
    pcs=set()
    # Correlate independently in each boot; require the original DMA proof.
    # No game bytes or signatures are stored in the repository.
    for folder in sorted(run.glob("boot-*"),reverse=True):
        log=folder/"boot.log"
        if folder.is_symlink() or log.is_symlink() or not log.is_file() or log.stat().st_size>64*1024*1024:
            continue
        with log.open(errors="replace") as f:
            text=f.read()
        has_dma=bool(DMA.search(text))
        lines=text.splitlines()
        # Discovery also supplies independently unique entry/PC signatures.
        # Require a full same-session DMA transfer and exact local bytes;
        # the original image 7 provenance requirement below is unchanged.
        if "[sky-discovery-dma]" in text and complete_transfer(lines,EA,SIZE):
            pairs=set(map(tuple,collect(data,lines,include_pairs=True)["unique_pairs"]))
            for line in lines:
                m=SAMPLE.search(line)
                if not m or int(m[1])!=4:
                    continue
                entry,pc=int(m[2],16),int(m[3],16)
                if (4,entry,pc,EA-BASE) not in pairs:
                    continue
                if entry%4 or pc%4 or not all(BASE<=x<=BASE+SIZE-16 for x in (entry,pc)):
                    continue
                if raw[entry-BASE:entry-BASE+16]==bytes.fromhex(m[4]) and raw[pc-BASE:pc-BASE+16]==bytes.fromhex(m[5]):
                    entries.add(entry)
                    pcs.add(pc)
        if not has_dma and "[sky-spu-origin]" not in text:
            continue
        report=analyze(data,lines)
        for row in report.get("pc_correlations",[]):
            entry=int(row["entry"],16)
            if row["consistent_count"]!=1 or not BASE<=entry<=BASE+SIZE-16:
                continue
            match=row["consistent"][0]
            if int(match["ea_minus_ls"],16)!=EA-BASE:
                continue
            observed={int(p,16) for p in match["matched_pcs"]}
            if len(observed)<2 or not all(BASE<=p<BASE+SIZE for p in observed):
                continue
            if has_dma and entry==ENTRY and len(observed)>=8:
                original=True
            entries.add(entry)
            pcs.update(observed)
    if not original:
        raise ValueError("Image 7 requires original local DMA capture and matching SPU signature evidence")
    return off,entries,pcs

DIRECT={"br","bra","brsl","brasl","brz","brnz","brhz","brhnz"}
TERMINAL={"br","bra","bi","iret","stopd"}
CALLS={"brsl","brasl","bisl","bisled"}
RESUMING={0x100,0x110,0x111}

def reachable(insns,target,base,size,entry,additional=(),observed=()):
    """Follow direct branches and fallthrough from the observed entry only.
    Indirect targets are resolved by the existing runtime, not guessed here.
    """
    end=base+size
    by_pc={i.addr:i for i in insns if base<=i.addr<end}
    visited=set()
    leaders={entry,*additional}
    pending=sorted(leaders,reverse=True)
    seeds=iter(sorted(set(observed)))
    while True:
        if not pending:
            seed=next(seeds,None)
            if seed is None:
                break
            if seed in visited:
                continue
            leaders.add(seed)
            pending.append(seed)
        pc=pending.pop()
        if pc in visited:
            continue
        ins=by_pc.get(pc)
        if ins is None or pc%4 or ins.mnemonic.startswith(".") or ins.mnemonic in ("unknown","invalid"):
            raise ValueError("Undecodable reachable instruction at "+hex(pc))
        visited.add(pc)
        mn=ins.mnemonic
        if mn in DIRECT:
            dest=target(ins)
            if dest is None:
                raise ValueError("Unresolved branch at "+hex(pc))
            dest &= 0x3fffc
            if base<=dest<end:
                leaders.add(dest)
                pending.append(dest)
        falls=mn not in TERMINAL and not (mn=="stop" and (ins.raw&0x3fff) not in RESUMING)
        if falls:
            nxt=pc+4
            if nxt>=end:
                raise ValueError("Fallthrough crosses DMA boundary")
            if mn in CALLS or mn in DIRECT or mn in ("biz","binz","bihz","bihnz","stop"):
                leaders.add(nxt)
            pending.append(nxt)
    bounds=[]
    for pc in sorted(visited):
        if bounds and bounds[-1][1]==pc and pc not in leaders:
            bounds[-1]=(bounds[-1][0],pc+4)
        else:
            bounds.append((pc,pc+4))
    return bounds

def discover(raw,entries,observed):
    from spu_lifter import SPULifter, disassemble_spu
    return reachable(disassemble_spu(raw,BASE),SPULifter._branch_target,BASE,len(raw),ENTRY,entries,observed)
