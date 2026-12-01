"""Correlate sampled SPU entry signatures with file-backed ELF load segments.

Read-only analysis. Candidate EA-LS deltas are not verified DMA regions or
function boundaries. Never register or lift code based on this report alone.
"""
import re
import struct
from collections import Counter, defaultdict

ORIGIN = re.compile(r"\[sky-spu-origin\].*?\bentry=(0x[0-9A-Fa-f]+)\b.*?\bentry_bytes=([0-9A-Fa-f]{32})(?![0-9A-Fa-f])")
POLICY = re.compile(r"\[sky-policy\].*?\bpc=(0x[0-9A-Fa-f]+)\s+word=([0-9A-Fa-f]{8})\s+entry=(0x[0-9A-Fa-f]+)")
ORIGIN_PC = re.compile(r"\[sky-spu-origin\].*?\bpc=(0x[0-9A-Fa-f]+)")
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
    words=defaultdict(set)
    previous=None
    for line in lines:
        m=ORIGIN.search(line)
        if m:
            ls=int(m[1],16)
            if ls%4==0 and 0<=ls<=0x3fff0:
                key=(ls,m[2].upper())
                counts[key]+=1
                pc=ORIGIN_PC.search(line)
                # Only pair adjacent records with the same PC and entry.
                # Concurrent log records can interleave; do not infer missing pairs.
                if pc and previous:
                    address=int(pc[1],16)
                    if address==int(previous[1],16) and ls==int(previous[3],16) and address%4==0 and 0<=address<=0x3fffc:
                        if not ls<=address<ls+16 and len(words[key])<128:
                            words[key].add((address,int(previous[2],16)))
        previous=POLICY.search(line)
    segments=load_segments(data)
    grouped=defaultdict(list)
    entries=[]
    cache={}
    correlations=[]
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
        observed=sorted(words.get((ls,signature),()))
        if observed and not capped:
            ranked=[]
            for o,a in hits:
                delta=a-ls
                matched=[]; mismatched=[]; unmapped=[]
                for pc,word in observed:
                    address=delta+pc
                    actual={int.from_bytes(data[pos+address-ea:pos+address-ea+4],"big")
                            for pos,ea,size in segments if ea<=address<=ea+size-4}
                    if word in actual:
                        matched.append(hex(pc))
                    elif actual:
                        mismatched.append(hex(pc))
                    else:
                        unmapped.append(hex(pc))
                ranked.append({"entry_ea":hex(a),"file_offset":hex(o),"ea_minus_ls":hex(delta),
                               "matched_pcs":sorted(set(matched)),"mismatched_pcs":sorted(set(mismatched)),
                               "unmapped_pcs":sorted(set(unmapped))})
            ranked.sort(key=lambda r:(-len(r["matched_pcs"]),len(r["mismatched_pcs"]),len(r["unmapped_pcs"]),r["entry_ea"]))
            consistent=[r for r in ranked if len(r["matched_pcs"])>=2 and not r["mismatched_pcs"] and not r["unmapped_pcs"]]
            correlations.append({"entry":hex(ls),"signature":signature,
                                 "observed_words":[{"pc":hex(pc),"word":f"{word:08X}"} for pc,word in observed],
                                 "consistent_count":len(consistent),"consistent":consistent[:16],
                                 "ranked_matches":ranked[:32]})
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
    return {"schema":2,"pc_correlations":correlations,"observed_samples":sum(counts.values()),"unique_entry_signatures":len(counts),
            "analyzed_entry_signatures":len(entries),"matched_entry_signatures":sum(e["match_count_lower_bound"]>0 for e in entries),
            "candidate_count":len(candidates),"candidates":candidates[:MAX_CANDIDATES],"entries":entries,
            "note":"Exact sampled entry signatures and adjacent observed PC words in file-backed PT_LOAD segments. Consistency assumes one EA-LS translation; code may be streamed separately or modified. No executable code exported or modified."}

if __name__=="__main__":
    import argparse
    import json
    from pathlib import Path
    from boot_probe import verified_elf
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--elf",required=True)
    parser.add_argument("--log",required=True,type=Path)
    args=parser.parse_args()
    _,data=verified_elf(args.elf)
    with args.log.open(encoding="utf-8",errors="replace") as lines:
        print(json.dumps(analyze(data,lines),indent=2))
