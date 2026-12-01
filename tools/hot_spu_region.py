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
    for folder in sorted(run.glob("boot-*"),reverse=True):
        log=folder/"boot.log"
        if folder.is_symlink() or log.is_symlink() or not log.is_file() or log.stat().st_size>64*1024*1024:
            continue
        with log.open(errors="replace") as f:
            if not any(DMA.search(line) for line in f):
                continue
        with log.open(errors="replace") as f:
            report=analyze(data,f)
        for row in report.get("pc_correlations",[]):
            if int(row["entry"],16)!=ENTRY or row["consistent_count"]!=1:
                continue
            match=row["consistent"][0]
            if int(match["ea_minus_ls"],16)!=EA-BASE or len(match["matched_pcs"])<8:
                continue
            pcs={int(p,16) for p in match["matched_pcs"]}
            if all(BASE<=p<BASE+SIZE for p in pcs):
                return off,pcs
    raise ValueError("Image 7 requires a local DMA capture and matching SPU signature evidence; keep the previous runtime.")

DIRECT={"br","bra","brsl","brasl","brz","brnz","brhz","brhnz"}
TERMINAL={"br","bra","bi","iret","stopd"}
CALLS={"brsl","brasl","bisl","bisled"}
RESUMING={0x100,0x110,0x111}

def reachable(insns,target,base,size,entry):
    """Follow direct branches and fallthrough from the observed entry only.
    Indirect targets are resolved by the existing runtime, not guessed here.
    """
    end=base+size
    by_pc={i.addr:i for i in insns if base<=i.addr<end}
    visited=set()
    leaders={entry}
    pending=[entry]
    while pending:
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

def discover(raw):
    from spu_lifter import SPULifter, disassemble_spu
    return reachable(disassemble_spu(raw,BASE),SPULifter._branch_target,BASE,len(raw),ENTRY)
