"""Conservative evidence from verified resident SPU images.

Address/signature collisions are common between streamed jobs. Use the
observed owner only when the adjacent policy and origin records agree,
exactly one resident slot covers both PCs, the owner was verified, and
the local entry signature and sampled instruction word match. Callers
must additionally require a full same-session DMA chain and a unique
file-backed source mapping. No native lookup or guest semantics change.
"""
import re
from collections import defaultdict

POLICY=re.compile(r"\[sky-policy\] image=4 pc=0x([0-9A-Fa-f]+) word=([0-9A-Fa-f]{8}) entry=0x([0-9A-Fa-f]+)\b")
ORIGIN=re.compile(r"\[sky-spu-origin\] pc=0x([0-9A-Fa-f]+) entry=0x([0-9A-Fa-f]+) entry_word=([0-9A-Fa-f]{8})\b")
SLOT=re.compile(r"\bslot=(\d+),img=(\d+),ea=([0-9A-Fa-f]{8}),ls=([0-9A-Fa-f]{5}),size=([0-9A-Fa-f]+),verify=(\d+)\b")
SIG=re.compile(r"\bentry_bytes=([0-9A-Fa-f]{32})(?:\s|$)")
BASE=0x4000

def collect(lines):
    found=defaultdict(set)
    for first,second in zip(lines,lines[1:]):
        p,o=POLICY.search(first),ORIGIN.search(second)
        if not p or not o:
            continue
        pc,entry=int(p[1],16),int(p[3],16)
        if pc%4 or entry%4 or pc!=int(o[1],16) or entry!=int(o[2],16):
            continue
        sig=SIG.search(second)
        if not sig or sig[1][:8].upper()!=o[3].upper():
            continue
        slots=[]
        for m in SLOT.finditer(second):
            slot,image,ea,ls,size,state=int(m[1]),int(m[2]),int(m[3],16),int(m[4],16),int(m[5],16),int(m[6])
            if slot<4 and ls<0x40000 and 0<size<=0x40000-ls and ls<=entry<=ls+size-16 and ls<=pc<=ls+size-4:
                slots.append((image,ea,ls,size,state))
        if len(slots)!=1:
            continue
        image,ea,ls,size,state=slots[0]
        if image<5 or ls!=BASE or state!=2:
            continue
        found[(image,ea)].add((entry,pc,sig[1].upper(),p[2].upper()))
    return found

def matched(records,image,ea,raw):
    entries=set()
    pcs=set()
    for entry,pc,sig,word in records.get((image,ea),()):
        if not BASE<=entry<=BASE+len(raw)-16 or not BASE<=pc<=BASE+len(raw)-4:
            continue
        if raw[entry-BASE:entry-BASE+16]==bytes.fromhex(sig) and raw[pc-BASE:pc-BASE+4]==bytes.fromhex(word):
            entries.add(entry)
            pcs.add(pc)
    return entries,pcs
