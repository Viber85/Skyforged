"""Conservative local discovery of previously unknown fixed-base SPU images.

A contiguous DMA chain is a candidate envelope, not proof every byte is code.
Only independently unique entry/PC signatures and the existing lift/runtime
verification gates can promote a candidate. No game bytes are stored in Git.
"""
from collections import defaultdict
from spu_discovery import DMA, SAMPLE

BASE=0x4000
FIRST_ID=16
MAX_AUTO=32
NEW_PER_BUILD=4
MAX_NEW_BYTES=512*1024
# Reserve the entire observed DMA envelope of legacy image 5, not just
# its currently lifted prefix. Image 6's historical span includes data.
LEGACY=((0x10066D00,0x11300),(0x100F7000,0x1A00),(0x100F3800,0x37A0))

def overlap(ea,size,known):
    return any(ea<b+n and b<ea+size for b,n in known)

def envelopes(lines):
    """Require a chain of full 16 KiB GETs followed by a short terminal GET.
    Exact-multiple, overlapping, incomplete and ambiguous chains are not
    admitted automatically. Only the image-4 job buffer is in scope.
    """
    groups=defaultdict(set)
    for line in lines:
        m=DMA.search(line)
        if not m or int(m[1])!=4:
            continue
        ea,ls,n=int(m[2],16),int(m[3],16),int(m[4])
        if BASE<=ls<0x40000 and 128<=n<=0x4000 and ls+n<=0x40000 and not (ea%16 or ls%16 or n%16):
            groups[ea-ls].add((ls,n))
    for delta,chunks in sorted(groups.items()):
        end=BASE
        rows=sorted(chunks)
        if not rows or rows[-1][1]==0x4000:
            continue
        valid=True
        for i,(ls,n) in enumerate(rows):
            if ls!=end or (i<len(rows)-1 and n!=0x4000):
                valid=False
                break
            end+=n
        ea=delta+BASE
        if valid and 0<ea<=0xffffffff and ea+end-BASE<=0x100000000:
            yield ea,end-BASE

def collect_session(data,segments,lines,pairs,known):
    by_delta=defaultdict(set)
    for image,entry,pc,delta in pairs:
        if image==4:
            by_delta[delta].add((entry,pc))
    samples=defaultdict(set)
    for line in lines:
        m=SAMPLE.search(line)
        if m and int(m[1])==4:
            samples[(int(m[2],16),int(m[3],16))].add((m[4],m[5]))
    results={}
    for ea,size in envelopes(lines):
        if overlap(ea,size,known):
            continue
        offsets={off+ea-va for off,va,n in segments if va<=ea and ea+size<=va+n}
        if len(offsets)!=1:
            continue
        off=offsets.pop()
        raw=data[off:off+size]
        if len(raw)!=size:
            continue
        entries=set()
        pcs=set()
        for entry,pc in by_delta[ea-BASE]:
            if entry%4 or pc%4 or not all(BASE<=x<=BASE+size-16 for x in (entry,pc)):
                continue
            if any(raw[entry-BASE:entry-BASE+16]==bytes.fromhex(es) and
                   raw[pc-BASE:pc-BASE+16]==bytes.fromhex(ps)
                   for es,ps in samples[(entry,pc)]):
                entries.add(entry)
                pcs.add(pc)
        if entries and pcs:
            results[(ea,size)]={"ea":ea,"size":size,"off":off,"entries":entries,"pcs":pcs}
    return results

def select(candidates,previous,known):
    """Prior accepted IDs remain stable. Rank by distinct matched PCs and
    entries, not execution frequency. Admit at most four new images/build.
    """
    selected=[]
    occupied=list(known)
    used=set()
    for row in previous:
        image,ea,size=row
        if not FIRST_ID<=image<FIRST_ID+MAX_AUTO or image in used or overlap(ea,size,occupied):
            raise ValueError("Invalid prior automatic SPU image registry")
        p=candidates.get((ea,size))
        if not p or len(p["entries"])<2 or len(p["pcs"])<2:
            raise ValueError("Prior automatic SPU image lacks local evidence; retain previous runtime")
        selected.append((image,ea,size))
        occupied.append((ea,size))
        used.add(image)
    ranked=sorted(candidates.values(),key=lambda p:(-len(p["pcs"]),-len(p["entries"]),p["size"],p["ea"]))
    added=0
    budget=MAX_NEW_BYTES
    for p in ranked:
        ea,size=p["ea"],p["size"]
        if len(p["entries"])<2 or len(p["pcs"])<2 or overlap(ea,size,occupied):
            continue
        # A conflicting observed extent for the same source is ambiguous.
        if sum(1 for a,n in candidates if a==ea)>1:
            continue
        if added>=NEW_PER_BUILD or len(used)>=MAX_AUTO or size>budget:
            continue
        image=next(i for i in range(FIRST_ID,FIRST_ID+MAX_AUTO) if i not in used)
        selected.append((image,ea,size))
        occupied.append((ea,size))
        used.add(image)
        added+=1
        budget-=size
    return selected
