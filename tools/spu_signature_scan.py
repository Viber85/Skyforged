"""Correlate sampled SPU entry signatures with file-backed ELF load segments.

Read-only analysis. Candidate EA-LS deltas are not verified DMA regions or
function boundaries. Never register or lift code based on this report alone.
"""
import re
import struct
from collections import Counter, defaultdict

ORIGIN = re.compile(r"\[sky-spu-origin\].*?\bentry=(0x[0-9A-Fa-f]+)\b.*?\bentry_bytes=([0-9A-Fa-f]{32})(?![0-9A-Fa-f])")
MAX_SIGNATURES=128
MAX_MATCHES=256
MAX_CANDIDATES=64

def load_segments(data):
    if len(data)<64 or data[:6]!=b"\x7fELF\x02\x02":
        raise ValueError("Expected big-endian ELF64")
    off=struct.unpack_from(">Q",data,32)[0]
    es,n=struct.unpack_from(">HH",data,54)
    if es<56 or n>4096 or off+n*es>len(data):
        raise ValueError("Invalid program header table")
    rows=[]
    for i in range(n):
        typ,flags,pos,ea,_,size,memsize,_=struct.unpack_from(">IIQQQQQQ",data,off+i*es)
        if typ!=1 or not size:
            continue
        if pos+size>len(data) or size>memsize:
            raise ValueError("Invalid file-backed load segment")
        rows.append((pos,ea,size))
    return rows

def analyze(data, lines):
    counts=Counter()
    for line in lines:
        m=ORIGIN.search(line)
        if m:
            ls=int(m[1],16)
            if ls%4==0 and 0<=ls<=0x3fff0:
                counts[(ls,m[2].upper())]+=1
    segments=load_segments(data)
    grouped=defaultdict(list)
    entries=[]
    cache={}
    for (ls,signature),count in counts.most_common(MAX_SIGNATURES):
        if signature not in cache:
            needle=bytes.fromhex(signature)
            found=set()
            capped=False
            for pos,ea,size in segments:
                start=pos
                while True:
                    hit=data.find(needle,start,pos+size)
                    if hit<0:
                        break
                    start=hit+1
                    address=ea+hit-pos
                    if address%4:
                        continue
                    found.add((hit,address))
                    if len(found)>MAX_MATCHES:
                        capped=True
                        break
                if capped:
                    break
            cache[signature]=(sorted(found)[:MAX_MATCHES],capped)
        hits,capped=cache[signature]
        entries.append({"entry":hex(ls),"signature":signature,"samples":count,
                        "match_count_lower_bound":len(hits)+int(capped),"capped":capped,
                        "matches":[{"file_offset":hex(o),"ea":hex(a)} for o,a in hits[:16]]})
        if not capped:
            for o,a in hits:
                grouped[a-ls].append((ls,signature,count,o,a))
    candidates=[]
    for delta,rows in grouped.items():
        distinct=len({r[1] for r in rows})
        if distinct<2:
            continue
        candidates.append({"ea_minus_ls":hex(delta),"distinct_signatures":distinct,
                           "distinct_entries":len({r[0] for r in rows}),
                           "sample_support":sum({(r[0],r[1]):r[2] for r in rows}.values()),
                           "matches":[{"entry":hex(r[0]),"file_offset":hex(r[3]),"ea":hex(r[4])}
                                      for r in rows[:32]]})
    candidates.sort(key=lambda c:(-c["distinct_signatures"],-c["sample_support"],c["ea_minus_ls"]))
    return {"schema":1,"observed_samples":sum(counts.values()),"unique_entry_signatures":len(counts),
            "analyzed_entry_signatures":len(entries),"matched_entry_signatures":sum(e["match_count_lower_bound"]>0 for e in entries),
            "candidate_count":len(candidates),"candidates":candidates[:MAX_CANDIDATES],"entries":entries,
            "note":"Exact sampled entry signatures in file-backed PT_LOAD segments. EA minus LS is a candidate translation, not a verified region. No executable code exported or modified."}
