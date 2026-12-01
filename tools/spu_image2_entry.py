"""Re-lift only the embedded image with an observed missing indirect entry."""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from boot_probe import verified_elf
from spu_event_patch import write_if_changed

PROFILE="image2-observed-entry-v2"
OFFSET=0xFEE400
SIZE=147528
SHA="e0182ccc0361a9427a69c126d02e6db68b69141683d19515fe8be0f0ff4e8efe"
FP="8A01B7767C3C759E"
ENTRY=0x1B438
ENTRIES=(ENTRY,0x1ADE0)
MARK="# Skyforged image2 entry overlay v1"

def prepare(upstream,port,spu,elf):
    _,data=verified_elf(elf)
    raw=data[OFFSET:OFFSET+SIZE]
    if hashlib.sha256(raw).hexdigest()!=SHA:
        raise ValueError("Embedded SPU image 2 fingerprint mismatch")
    registry=(spu/"spu_workloads.c").read_text()
    m=re.search(r'spu_workload_register_img\(0x'+FP+r'ULL,\s*([A-Za-z0-9_]+)spu_func_([0-9A-Fa-f]{8}),\s*2,\s*"([A-Za-z0-9_.-]+)"\)',registry,re.I)
    if not m: raise ValueError("Original image 2 registry identity not found")
    prefix,original_entry,name=m.groups()
    old=spu/name/"spu_recomp.c"
    if not old.is_file():
        raise ValueError("Original SPU image 2 source not found")
    target=port/"sky_image2"
    meta={"profile":PROFILE,"sha256":SHA,"entry":hex(ENTRY),"entries":[hex(e) for e in ENTRIES],"image":2,
          "source_name":name,"original_entry":original_entry}
    files=("spu_recomp.c","spu_recomp.h")
    marker=target/"manifest.json"
    reuse=False
    if marker.is_file():
        try:
            saved=json.loads(marker.read_text())
            reuse=saved.get("identity")==meta and all(
                (target/n).is_file() and hashlib.sha256((target/n).read_bytes()).hexdigest()==saved["files"].get(n)
                for n in files)
        except (OSError,ValueError,KeyError): pass
    if not reuse:
        sys.path.insert(0,str(upstream/"tools"))
        from build_spu_workloads import debase_includes
        with tempfile.TemporaryDirectory(prefix="image2-",dir=port) as t:
            t=Path(t)
            path=t/"image.elf"
            path.write_bytes(raw)
            dest=t/"lift"
            subprocess.run([sys.executable,str(upstream/"tools/spu_lifter.py"),str(path),
                "--auto-functions",str(path),"--symbol-prefix",prefix,
                "--extra-funcs",",".join(hex(e) for e in ENTRIES),"--report",str(t/"report.json"),"-o",str(dest)],check=True)
            report=json.loads((t/"report.json").read_text())
            if not all(any(a==entry and b>a for a,b in report["functions"]) for entry in ENTRIES):
                raise ValueError("Observed image 2 entry was not emitted")
            for n in files:
                debase_includes(str(dest/n))
            header=(dest/"spu_recomp.h").read_text()
            if any(prefix+f"spu_func_{entry:08X}" not in header for entry in ENTRIES) or prefix+"spu_func_"+original_entry not in header:
                raise ValueError("Missing new or original SPU entry")
            for n in files:
                write_if_changed(target/n,(dest/n).read_text())
            write_if_changed(marker,json.dumps({"identity":meta,"files":{
                n:hashlib.sha256((target/n).read_bytes()).hexdigest() for n in files}},indent=2))
    cmake=[
        'get_target_property(_sky_img2 MyGameRecomp SOURCES)',
        'list(FIND _sky_img2 "${SPU_DIR}/'+name+'/spu_recomp.c" _sky_img2_idx)',
        'if(_sky_img2_idx EQUAL -1)',
        '  message(FATAL_ERROR "Skyforged: original SPU image 2 source missing")',
        'endif()',
        'list(REMOVE_ITEM _sky_img2 "${SPU_DIR}/'+name+'/spu_recomp.c")',
        'list(APPEND _sky_img2 "${CMAKE_CURRENT_LIST_DIR}/sky_image2/spu_recomp.c")',
        'set_source_files_properties("${CMAKE_CURRENT_LIST_DIR}/sky_image2/spu_recomp.c" PROPERTIES',
        '  INCLUDE_DIRECTORIES "${PS3RECOMP_DIR}/runtime/spu"',
        '  COMPILE_DEFINITIONS SPU_USE_DISPATCH_MT COMPILE_OPTIONS "-O2")',
        'set_property(TARGET MyGameRecomp PROPERTY SOURCES "${_sky_img2}")']
    write_if_changed(port/"sky_image2.cmake","\n".join(cmake)+"\n")
    main=port/"CMakeLists.txt"
    original=main.read_text()
    include='\n'+MARK+'\ninclude("${CMAKE_CURRENT_LIST_DIR}/sky_image2.cmake")\n'
    if MARK not in original:
        write_if_changed(main,original+include)
    elif include.strip() not in original:
        raise ValueError("Unexpected image 2 CMake marker")
    return dict(meta,cache_reused=reuse)
