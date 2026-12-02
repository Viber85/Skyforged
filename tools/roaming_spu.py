"""Locally lift two observed streamed SPU code regions of verified HS 01.10."""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from boot_probe import verified_elf
from spu_event_patch import write_if_changed
import hot_spu_region as hot_region
import spu_image5_expand as image5_expand

PROFILE="verified-roaming-spu-v7-image5"
BASE=0x4000
MARK="# Skyforged verified roaming SPU v1"
ENTRIES={5:0x9518,6:0x5444,7:hot_region.ENTRY}
# Observed entry words from 0.0.28. Never seed a mismatching address.
HOT_WORDS={0xC86C:0x32800054,0x49C0:0x04002803,0x8544:0x32800054,0x803C:0x3881AC07,0x8154:0x3EC02A84,0x9834:0x040001DA,0x41B0:0x040001D2,0x5058:0x18372C95,0x4364:0x38816802,0xA4A4:0x32800054,0x1185C:0x32800054,0x11AAC:0x3FE10182,0xC088:0x01A00452,0x801C:0x040001D1,0x1187C:0x32800059,0xAF68:0x04003083}

def matching_entries(code,base=BASE):
    return sorted(pc for pc,word in HOT_WORDS.items() if base<=pc<=base+len(code)-4 and int.from_bytes(code[pc-base:pc-base+4],"big")==word)

# Image 6: executable ends at 0x5920; constants and writable workspace follow.
# Reference 0x57E0 code writes 0x5990/0x59A0 and uses 0x59B0..0x59F0 as data.
CODE_END={6:0x5920}
# Reference RPCS3 roaming-code boundaries; actual 0.0.21 PC/word samples
# independently matched these exact ELF byte ranges at LS 0x4000.
REGIONS=(
    (5,0x10066D00,0xFC6D00,0xF780,"2571dcb468fd51ed7bde41fb40b0df9e21ec0e9b911dc8d47c54fade2a186314"),
    (6,0x100F7000,0x1057000,0x1A00,"2bbb1b79ee90331b917d88e186808e48e811d899f6a447ab284243e3b4ffbc1c"),
)

def coverage_segments(functions, base, size, maximum=8):
    """Cover every reported lifted instruction; merge only gaps if needed.

    The registry has at most eight segments. Non-code gaps can be omitted,
    but no reported lifted byte may be left out.
    """
    if not functions or maximum<1:
        raise ValueError("Missing lifted instruction coverage")
    ranges=[]
    for a,b in sorted(functions):
        if not (base<=a<b<=base+size and a%4==0 and b%4==0):
            raise ValueError("Invalid emitted SPU code range")
        if ranges and a<=ranges[-1][1]:
            ranges[-1]=(ranges[-1][0],max(ranges[-1][1],b))
        else:
            ranges.append((a,b))
    while len(ranges)>maximum:
        i=min(range(len(ranges)-1),key=lambda j:ranges[j+1][0]-ranges[j][1])
        ranges[i:i+2]=[(ranges[i][0],ranges[i+1][1])]
    return ranges

def prepare(upstream,port,elf):
    _,data=verified_elf(elf)
    target=port/"sky_roaming_spu"
    off, observed_entries, observed_pcs=hot_region.evidence(data,port.parent)
    raw7=data[off:off+hot_region.SIZE]
    regions=(*REGIONS,(7,hot_region.EA,off,hot_region.SIZE,hashlib.sha256(raw7).hexdigest()))
    proof5=image5_expand.evidence(data,port.parent)
    manifest={"profile":PROFILE,"regions":[],"image5_evidence":proof5}
    old={}
    old_expanded=False
    for image,ea,off,size,digest in regions:
        raw=data[off:off+size]
        if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=digest:
            raise ValueError("Unexpected roaming SPU bytes at "+hex(ea))
        manifest["regions"].append(dict(image=image,source_ea=hex(ea),load_lsa=hex(BASE),size=size,sha256=digest,code_end_exclusive=None if image==7 else hex(CODE_END.get(image,BASE+size))))
    manifest["regions"][-1]["observed_entries"]=[hex(x) for x in sorted(observed_entries)]
    manifest["regions"][-1]["observed_pcs"]=[hex(x) for x in sorted(observed_pcs)]
    # Reuse exact generated files from a previous successful generation.
    marker=target/"manifest.json"
    files=["registry.c"]+[f"image{i}/{n}" for i,*_ in regions for n in ("spu_recomp.c","spu_recomp.h","lift_report.json")]
    cached=False
    if marker.is_file():
        try:
            old=json.loads(marker.read_text())
            old_expanded=old.get("image5_extension",{}).get("status")=="prepared"
            cached=old.get("profile")==PROFILE and old.get("regions")==manifest["regions"] and old.get("image5_evidence")==proof5 and all(
                (target/n).is_file() and hashlib.sha256((target/n).read_bytes()).hexdigest()==old.get("files",{}).get(n)
                for n in files)
        except (OSError,ValueError):
            pass
    if cached:
        manifest["image5_extension"]=old.get("image5_extension",{"status":"insufficient_evidence"})
    if not cached:
        if old_expanded and not proof5:
            raise ValueError("Image 5 extension evidence missing; retain existing runtime")
        sys.path.insert(0,str(upstream/"tools"))
        from find_spu_functions import detect_functions
        from build_spu_workloads import debase_includes
        with tempfile.TemporaryDirectory(prefix="roaming-",dir=port) as temp:
            temp=Path(temp)
            staged=temp/"output"
            staged.mkdir()
            registry=['#include <stdio.h>','#include <stdlib.h>','#include "spu_overlay_residency.h"',
                      'extern void spu_begin_image(int);']
            calls=[]
            for image,ea,off,size,digest in regions:
                raw=data[off:off+size]
                code=raw[:CODE_END.get(image,BASE+size)-BASE]
                if image==7:
                    bounds=hot_region.discover(code,observed_entries,observed_pcs)
                    base,length=BASE,len(code)
                else:
                    bounds,(_,base,length)=detect_functions(code,base_override=BASE,raw=True)
                if base!=BASE or length!=len(code) or not bounds:
                    raise ValueError("Invalid roaming function discovery")
                if any(not BASE<=a<b<=BASE+len(code) for a,b in bounds):
                    raise ValueError("Roaming function outside code region")
                src=temp/f"image{image}.bin"
                funcs=temp/f"image{image}.json"
                src.write_bytes(code)
                funcs.write_text(json.dumps([{"start":a,"end":b} for a,b in bounds]))
                dest=staged/f"image{image}"
                dest.mkdir()
                prefix=f"hs_roam{image}_"
                print("Generating verified roaming SPU image "+str(image)+": "+str(len(bounds))+" candidate functions",flush=True)
                command=[sys.executable,str(upstream/"tools/spu_lifter.py"),str(src),
                    "--base",hex(BASE),"--functions",str(funcs),"--symbol-prefix",prefix,
                    "--return-entries","--merge-chunks","--report",str(dest/"lift_report.json"),"-o",str(dest)]
                hot=sorted(observed_entries) if image==7 else matching_entries(code)
                print(f"Image {image}: matching hot entries: {[hex(x) for x in hot]}",flush=True)
                seeds=sorted(set(hot)|({ENTRIES[image]} if image==6 else set()))
                if seeds:
                    command.extend(["--extra-funcs",",".join(hex(x) for x in seeds)])
                if image==6:
                    command.extend(["--code-end",hex(CODE_END[image])])
                subprocess.run(command,check=True)
                for n in ("spu_recomp.c","spu_recomp.h"):
                    if not (dest/n).is_file(): raise RuntimeError("Missing roaming SPU source")
                    debase_includes(str(dest/n))
                header=(dest/"spu_recomp.h").read_text()
                if prefix+"spu_recomp_register" not in header: raise RuntimeError("Missing roaming registry")
                observed=prefix+f"spu_func_{ENTRIES[image]:08X}"
                if observed not in header:
                    if image in (6,7):
                        raise ValueError(f"Observed image {image} entry was not emitted")
                    print("Warning: observed interpreter entry "+observed+" not emitted; other registered entries may still be used.",flush=True)
                lift=json.loads((dest/"lift_report.json").read_text())
                emitted=lift["functions"]
                if image==7:
                    if lift.get("unsupported") or not observed_entries.issubset({a for a,b in emitted}):
                        raise ValueError("Image 7 lift has unsupported instructions or missing entry")
                    if any(not any(a<=pc<b for a,b in emitted) for pc in observed_pcs):
                        raise ValueError("Image 7 lift misses sampled hot PCs")
                coverage=coverage_segments(emitted,BASE,len(code))
                # Image 5 already passes full-span checks; retain that policy.
                segments=coverage if image in (6,7) else [(BASE,BASE+size)]
                span=max(b for a,b in segments)-BASE if image==7 else CODE_END.get(image,BASE+size)-BASE
                if image==5:
                    extension={"status":"insufficient_evidence"}
                    if proof5:
                        try:
                            extension=image5_expand.attempt(upstream,temp,dest,data,proof5,coverage_segments)
                            if old_expanded:
                                # Never replace an accepted extension with a
                                # smaller native region on a later build.
                                prior_path=target/"image5"/"lift_report.json"
                                if hashlib.sha256(prior_path.read_bytes()).hexdigest()!=old["files"]["image5/lift_report.json"]:
                                    raise ValueError("Prior image 5 report integrity mismatch")
                                image5_expand.assert_preserved(json.loads(prior_path.read_text()),
                                    json.loads((temp/"image5_expansion"/"lift_report.json").read_text()),coverage_segments)
                        except (OSError,ValueError,RuntimeError,KeyError,subprocess.SubprocessError) as error:
                            if old_expanded:
                                raise
                            extension={"status":"rejected","reason":str(error)[:250]}
                    if extension["status"]=="prepared":
                        # Promotion is outside the recovery block. A failed
                        # write aborts the whole staged build; it must never
                        # register a mix of old and expanded generated files.
                        for n in ("spu_recomp.c","spu_recomp.h","lift_report.json"):
                            (dest/n).write_bytes((temp/"image5_expansion"/n).read_bytes())
                        segments=extension["segments"]
                        span=extension["span"]
                        raw=data[proof5["offset"]:proof5["offset"]+proof5["size"]]
                        size=proof5["size"]
                    manifest["image5_extension"]=extension
                    print("Image 5 extension: "+json.dumps(extension),flush=True)
                verified=sum(b-a for a,b in segments)
                print(f"Image {image}: verifying {verified}/{size} bytes across {len(segments)} segments",flush=True)
                # All lifted instruction bytes are checked. Only uncovered gaps
                # may be excluded; their contents remain guest data.
                registry += [f"extern void {prefix}spu_recomp_register(void);"]
                for k,(a,b) in enumerate(segments):
                    chunk=raw[a-BASE:b-BASE]
                    registry += [f"static const uint8_t bytes{image}_{k}[] = {{"]+[
                        ",".join(f"0x{x:02X}" for x in chunk[j:j+16])+"," for j in range(0,len(chunk),16)]+["};"]
                registry += [f"static const spu_overlay_code_segment seg{image}[] = {{"]+[
                    f"{{0x{a:X}u, sizeof bytes{image}_{k}, bytes{image}_{k}}}," for k,(a,b) in enumerate(segments)]+["};"]
                if image==7:
                    calls += ['    if (!getenv("SKY_ROAMING7_OFF")) {']
                calls += [f"    spu_begin_image({image});",
                          f"    {prefix}spu_recomp_register();",
                          f"    int ok{image} = spu_overlay_register_verified_region(0x{ea:X}u,0x4000u,0x{span:X}u,{image},seg{image},{len(segments)});",
                          f'    fprintf(stderr,"[sky-roaming] image={image} source=0x{ea:X} span=0x{span:X} verified_bytes={verified} registered=%d\\n",ok{image});']
                if image==7:
                    calls += ["    }"]
            registry+=["__attribute__((constructor)) static void register_roaming(void) {",
                       '    if (getenv("SKY_ROAMING_OFF")) return;']+calls+["    spu_begin_image(0);","}"]
            (staged/"registry.c").write_text("\n".join(registry)+"\n")
            manifest["files"]={n:hashlib.sha256((staged/n).read_bytes()).hexdigest() for n in files}
            (staged/"manifest.json").write_text(json.dumps(manifest,indent=2))
            if target.exists():
                # Copy only changed generated files, retain mtimes for incremental builds.
                for n in [*files,"manifest.json"]:
                    write_if_changed(target/n,(staged/n).read_text())
            else:
                staged.rename(target)
    cmake=["set(_sky_roaming"]
    cmake += ['    "${CMAKE_CURRENT_LIST_DIR}/sky_roaming_spu/'+n+'"' for n in files if n.endswith(".c")]
    cmake+=[')','target_sources(MyGameRecomp PRIVATE ${_sky_roaming})',
            'set_source_files_properties(${_sky_roaming} PROPERTIES',
            '    INCLUDE_DIRECTORIES "${PS3RECOMP_DIR}/runtime/spu"',
            '    COMPILE_DEFINITIONS SPU_USE_DISPATCH_MT COMPILE_OPTIONS "-O2")']
    write_if_changed(port/"sky_roaming_spu.cmake","\n".join(cmake)+"\n")
    main=port/"CMakeLists.txt"
    original=main.read_text()
    include='\n'+MARK+'\ninclude("${CMAKE_CURRENT_LIST_DIR}/sky_roaming_spu.cmake")\n'
    if MARK not in original:
        write_if_changed(main,original+include)
    elif include.strip() not in original:
        raise ValueError("Unexpected roaming CMake marker")
    summaries=[]
    for image,ea,off,size,digest in regions:
        emitted=json.loads((target/f"image{image}/lift_report.json").read_text())["functions"]
        segments=coverage_segments(emitted,BASE,CODE_END.get(image,BASE+size)-BASE) if image in (6,7) else [(BASE,BASE+size)]
        if image==5 and manifest.get("image5_extension",{}).get("status")=="prepared":
            segments=manifest["image5_extension"]["segments"]
        summaries.append({"image":image,"matching_hot_entries":[hex(x) for x in (sorted(observed_entries) if image==7 else matching_entries(data[off:off+CODE_END.get(image,BASE+size)-BASE]))],"verified_bytes":sum(b-a for a,b in segments),"segments":[[hex(a),hex(b)] for a,b in segments]})
        if image==7:
            summaries[-1]["sampled_pcs"]=len(observed_pcs)
            summaries[-1]["covered_sampled_pcs"]=sum(any(a<=pc<b for a,b in emitted) for pc in observed_pcs)
    return {"profile":PROFILE,"regions":manifest["regions"],"verification":summaries,"cache_reused":cached,
            "image5_extension":manifest.get("image5_extension",{"status":"insufficient_evidence"})}


def trace_residency(src):
    """Report a bounded number of actual verified resolver hits and rejects."""
    from spu_event_patch import once
    anchor="    spu_ovl_dump(ctx, ea, lsa, ls, size);"
    src=once(src,anchor,anchor+"\n"+"    /* Observe distinct real GET ranges without modifying residency. */\n    {\n        static _Thread_local int enabled=-1;\n        typedef struct { uint32_t ea,lsa,size; int image,used; } sky_dma_record;\n        static _Thread_local sky_dma_record seen[512];\n        static unsigned records;\n        static _Thread_local uint64_t lo[64],hi[64];\n        static _Thread_local unsigned range_count;\n        if (enabled<0) {\n            enabled=getenv(\"SKY_SPU_DISCOVERY\") != NULL;\n            const char* p=getenv(\"SKY_DISCOVERY_EA_RANGES\");\n            while (p && *p && range_count<64u) {\n                char* q;\n                uint64_t a=strtoull(p,&q,16);\n                if (q==p || *q!=':') break;\n                p=q+1;\n                uint64_t b=strtoull(p,&q,16);\n                if (q==p || b<=a || (*q && *q!=',')) break;\n                lo[range_count]=a; hi[range_count++]=b;\n                p=*q ? q+1 : q;\n            }\n        }\n        int file_backed=0;\n        if (enabled && size>=128 && lsa>=0x1000u)\n            for (unsigned r=0;r<range_count;++r)\n                if ((uint64_t)ea>=lo[r] && (uint64_t)ea+size<=hi[r]) { file_backed=1; break; }\n        if (file_backed &&\n            __atomic_load_n(&records,__ATOMIC_RELAXED)<4096u) {\n            unsigned h=(ea*2654435761u)^(lsa*2246822519u)^size^(unsigned)ctx->image_id;\n            for (unsigned p=0;p<512;++p) {\n                sky_dma_record* s=&seen[(h+p)&511u];\n                if (s->used) {\n                    if (s->ea==ea && s->lsa==lsa && s->size==size && s->image==ctx->image_id) break;\n                    continue;\n                }\n                s->used=1; s->ea=ea; s->lsa=lsa; s->size=size; s->image=ctx->image_id;\n                if (__atomic_fetch_add(&records,1,__ATOMIC_RELAXED)<4096u)\n                    fprintf(stderr,\"[sky-discovery-dma] img=%d ea=%08X ls=%05X size=%u\\n\",ctx->image_id,ea,lsa,size);\n                break;\n            }\n        }\n    }\n")
    src=once(src,
        "        *state = match ? SPU_OVERLAY_VERIFIED : SPU_OVERLAY_REJECTED;",
        """        *state = match ? SPU_OVERLAY_VERIFIED : SPU_OVERLAY_REJECTED;
        if (ctx->resident_code[slot].image_id >= 5 && ctx->resident_code[slot].image_id <= 47) {
            static unsigned sky_checks[43][2];
            unsigned k = match ? 0u : 1u;
            unsigned j = (unsigned)ctx->resident_code[slot].image_id - 5u;
            if (__atomic_fetch_add(&sky_checks[j][k], 1, __ATOMIC_RELAXED) < 16) {
                fprintf(stderr, "[sky-roaming] verify image=%d ls=0x%05X match=%d\\n",
                        ctx->resident_code[slot].image_id, ctx->resident_code[slot].lsa, match);
                if (!match) {
                    unsigned count=0, first=0, expected=0, actual=0;
                    for (unsigned j=0; j<o->code_count; ++j) {
                        const spu_overlay_code_segment* seg=&o->code[j];
                        for (unsigned n=0; n<seg->size; ++n) {
                            uint8_t got=ctx->ls[seg->lsa+n];
                            if (got!=seg->bytes[n]) {
                                if (!count) { first=seg->lsa+n; expected=seg->bytes[n]; actual=got; }
                                ++count;
                            }
                        }
                    }
                    fprintf(stderr,"[sky-roaming] mismatch image=%d pc=0x%05X first_ls=0x%05X differing_bytes=%u expected=%02X actual=%02X\\n",
                            ctx->resident_code[slot].image_id,ctx->pc,first,count,expected,actual);
                }
            }
        }""")
    src=once(src,
        "            if (!canon)\n                return (spu_lifted_fn)spu_lookup_memoized(lsa, ctx->resident_code[slot].image_id);",
        """            if (!canon) {
                int image = ctx->resident_code[slot].image_id;
                spu_lifted_fn fn = (spu_lifted_fn)spu_lookup_memoized(lsa, image);
                if (fn && (image >= 5 && image <= 47)) {
                    static unsigned sky_hits[43];
                    if (__atomic_fetch_add(&sky_hits[image-5], 1, __ATOMIC_RELAXED) < 16)
                        fprintf(stderr, "[sky-roaming] resolve image=%d pc=0x%05X\\n", image, lsa);
                }
                return fn;
            }""")
    return src
