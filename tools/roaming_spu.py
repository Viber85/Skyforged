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

PROFILE="verified-roaming-spu-v1"
BASE=0x4000
MARK="# Skyforged verified roaming SPU v1"
ENTRIES={5:0x9518,6:0x5444}
# Reference RPCS3 roaming-code boundaries; actual 0.0.21 PC/word samples
# independently matched these exact ELF byte ranges at LS 0x4000.
REGIONS=(
    (5,0x10066D00,0xFC6D00,0xF780,"2571dcb468fd51ed7bde41fb40b0df9e21ec0e9b911dc8d47c54fade2a186314"),
    (6,0x100F7000,0x1057000,0x1A00,"2bbb1b79ee90331b917d88e186808e48e811d899f6a447ab284243e3b4ffbc1c"),
)

def prepare(upstream,port,elf):
    _,data=verified_elf(elf)
    target=port/"sky_roaming_spu"
    manifest={"profile":PROFILE,"regions":[]}
    for image,ea,off,size,digest in REGIONS:
        raw=data[off:off+size]
        if len(raw)!=size or hashlib.sha256(raw).hexdigest()!=digest:
            raise ValueError("Unexpected roaming SPU bytes at "+hex(ea))
        manifest["regions"].append(dict(image=image,source_ea=hex(ea),load_lsa=hex(BASE),size=size,sha256=digest))
    # Reuse exact generated files from a previous successful generation.
    marker=target/"manifest.json"
    files=["registry.c"]+[f"image{i}/{n}" for i,*_ in REGIONS for n in ("spu_recomp.c","spu_recomp.h")]
    cached=False
    if marker.is_file():
        try:
            old=json.loads(marker.read_text())
            cached=old.get("profile")==PROFILE and old.get("regions")==manifest["regions"] and all(
                (target/n).is_file() and hashlib.sha256((target/n).read_bytes()).hexdigest()==old.get("files",{}).get(n)
                for n in files)
        except (OSError,ValueError):
            pass
    if not cached:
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
            for image,ea,off,size,digest in REGIONS:
                raw=data[off:off+size]
                bounds,(_,base,length)=detect_functions(raw,base_override=BASE,raw=True)
                if base!=BASE or length!=size or not bounds:
                    raise ValueError("Invalid roaming function discovery")
                if any(not BASE<=a<b<=BASE+size for a,b in bounds):
                    raise ValueError("Roaming function outside code region")
                src=temp/f"image{image}.bin"
                funcs=temp/f"image{image}.json"
                src.write_bytes(raw)
                funcs.write_text(json.dumps([{"start":a,"end":b} for a,b in bounds]))
                dest=staged/f"image{image}"
                dest.mkdir()
                prefix=f"hs_roam{image}_"
                print("Generating verified roaming SPU image "+str(image)+": "+str(len(bounds))+" candidate functions",flush=True)
                subprocess.run([sys.executable,str(upstream/"tools/spu_lifter.py"),str(src),
                    "--base",hex(BASE),"--functions",str(funcs),"--symbol-prefix",prefix,
                    "--return-entries","--merge-chunks","--report",str(dest/"lift_report.json"),"-o",str(dest)],check=True)
                for n in ("spu_recomp.c","spu_recomp.h"):
                    if not (dest/n).is_file(): raise RuntimeError("Missing roaming SPU source")
                    debase_includes(str(dest/n))
                header=(dest/"spu_recomp.h").read_text()
                if prefix+"spu_recomp_register" not in header: raise RuntimeError("Missing roaming registry")
                observed=prefix+f"spu_func_{ENTRIES[image]:08X}"
                if observed not in header:
                    print("Warning: observed interpreter entry "+observed+" not emitted; other registered entries may still be used.",flush=True)
                # Bytes are produced locally from owned ELF, never in the repository.
                registry += [f"extern void {prefix}spu_recomp_register(void);",
                    f"static const uint8_t bytes{image}[] = {{"] + [
                    ",".join(f"0x{x:02X}" for x in raw[j:j+16])+"," for j in range(0,len(raw),16)
                    ]+["};",f"static const spu_overlay_code_segment seg{image} = {{0x4000u, sizeof bytes{image}, bytes{image}}};"]
                calls += [f"    spu_begin_image({image});",
                          f"    {prefix}spu_recomp_register();",
                          f"    int ok{image} = spu_overlay_register_verified_region(0x{ea:X}u,0x4000u,sizeof bytes{image},{image},&seg{image},1);",
                          f'    fprintf(stderr,"[sky-roaming] image={image} source=0x{ea:X} span=0x{size:X} registered=%d\\n",ok{image});']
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
    return {"profile":PROFILE,"regions":manifest["regions"],"cache_reused":cached}


def trace_residency(src):
    """Report a bounded number of actual verified resolver hits and rejects."""
    from spu_event_patch import once
    src=once(src,
        "        *state = match ? SPU_OVERLAY_VERIFIED : SPU_OVERLAY_REJECTED;",
        """        *state = match ? SPU_OVERLAY_VERIFIED : SPU_OVERLAY_REJECTED;
        if (ctx->resident_code[slot].image_id == 5 || ctx->resident_code[slot].image_id == 6) {
            static unsigned sky_checks[2];
            unsigned k = match ? 0u : 1u;
            if (__atomic_fetch_add(&sky_checks[k], 1, __ATOMIC_RELAXED) < 32)
                fprintf(stderr, "[sky-roaming] verify image=%d ls=0x%05X match=%d\\n",
                        ctx->resident_code[slot].image_id, ctx->resident_code[slot].lsa, match);
        }""")
    src=once(src,
        "            if (!canon)\n                return (spu_lifted_fn)spu_lookup_memoized(lsa, ctx->resident_code[slot].image_id);",
        """            if (!canon) {
                int image = ctx->resident_code[slot].image_id;
                spu_lifted_fn fn = (spu_lifted_fn)spu_lookup_memoized(lsa, image);
                if (fn && (image == 5 || image == 6)) {
                    static unsigned sky_hits[2];
                    if (__atomic_fetch_add(&sky_hits[image-5], 1, __ATOMIC_RELAXED) < 16)
                        fprintf(stderr, "[sky-roaming] resolve image=%d pc=0x%05X\\n", image, lsa);
                }
                return fn;
            }""")
    return src
