"""Local-only allocator tracing in selected generated C++ units.

No guest instruction is replaced. Original generated files stay unchanged.
"""
import re
from pathlib import Path
from spu_event_patch import write_if_changed

TARGETS = ("00A77B74", "00A7F3F8", "00A7EF84", "00A37758")
LOOPS = ("00A7F494","00A7F508","00A7F7A0","00A7F984","00A7F9C0",
         "00A7FA24","00A7FA50","00A7FA90","00A7FB84","00A7FBF8")
MARK = "# Skyforged allocator observation v1"
HEADER = r'''
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <atomic>
namespace sky_alloc {
static inline bool enabled() {
    static const bool on = std::getenv("SKY_ALLOC_TRACE") != nullptr;
    return on;
}
static inline bool admit(std::atomic<unsigned>& n, unsigned cap) {
    return n.fetch_add(1,std::memory_order_relaxed) < cap;
}
struct Scope {
    ppu_context* ctx;
    uint32_t fn, a, b, lr;
    bool on;
    unsigned visits[10] = {};
    Scope(ppu_context* c,uint32_t f):ctx(c),fn(f),a((uint32_t)c->gpr[3]),
        b((uint32_t)c->gpr[4]),lr((uint32_t)c->lr),on(enabled()) {}
    ~Scope() {
        if (!on || g_trampoline_fn) return;
        const uint32_t result=(uint32_t)ctx->gpr[3];
        static std::atomic<unsigned> failures{0}, selected{0};
        if ((!result && admit(failures,256)) ||
            (fn==0xA77B74u && a==16 && admit(selected,96))) {
            std::fprintf(stderr,"[sky-alloc] return fn=0x%08X arg3=0x%08X arg4=0x%08X lr=0x%08X result=0x%08X\n",
                         fn,a,b,lr,result);
        }
    }
    void loop(unsigned slot,uint32_t pc) {
        if (!on) return;
        unsigned n=++visits[slot];
        if (n!=4096 && n!=65536 && n!=1048576 && n!=16777216) return;
        static std::atomic<unsigned> reports{0};
        if (!admit(reports,96)) return;
        std::fprintf(stderr,"[sky-alloc] loop fn=0x%08X pc=0x%08X visits=%u arg3=0x%08X arg4=0x%08X lr=0x%08X CR=0x%08X",
                     fn,pc,n,a,b,lr,(uint32_t)ctx->cr);
        for(unsigned r=0;r<32;r++)
            std::fprintf(stderr," r%u=%08X",r,(uint32_t)ctx->gpr[r]);
        std::fputc('\n',stderr);
    }
};
}
'''

def transform(src):
    hits=[]
    labels=[]
    for addr in TARGETS:
        pattern = re.compile(r"^void (?:__attribute__\(\(weak\)\) )?func_"+addr+r"\(ppu_context\* ctx\) \{\n", re.M)
        matches=list(pattern.finditer(src))
        if not matches: continue
        if len(matches)!=1: raise ValueError("Ambiguous allocator function "+addr)
        m=matches[0]
        # Lifter definitions terminate with an unindented brace.
        end=src.find("\n}",m.end())
        if end<0: raise ValueError("Missing function end "+addr)
        body=src[m.end():end]
        body="    sky_alloc::Scope sky_alloc_scope(ctx,0x"+addr+"u);\n"+body
        if addr=="00A7F3F8":
            for i,pc in enumerate(LOOPS):
                marker="loc_"+pc+":"
                if body.count(marker)==1:
                    body=body.replace(marker,marker+"\n    sky_alloc_scope.loop("+str(i)+",0x"+pc+"u);")
                    labels.append(pc)
            if not labels: raise ValueError("No matching allocator loop labels")
        src=src[:m.end()]+body+src[end:]
        hits.append(addr)
    if hits:
        # Include after the generated declarations of ppu_context and trampoline.
        anchor=re.search(r"^void (?:__attribute__\(\(weak\)\) )?func_[0-9A-F]{8}\(ppu_context\* ctx\) \{",src,re.M)
        if not anchor: raise ValueError("Missing generated function definition")
        src=src[:anchor.start()]+'#include "sky_allocator_trace.hpp"\n\n'+src[anchor.start():]
    return src,hits,labels

def prepare(run,port):
    generated=run/"generated"
    root=port/"sky_allocator_overlay"
    results=[]
    found=[]
    loops=[]
    for path in sorted(generated.glob("*.cpp")):
        src=path.read_text()
        # Avoid processing unrelated generated units.
        if not any("func_"+a+"(ppu_context* ctx) {" in src for a in TARGETS):
            continue
        patched,hits,labels=transform(src)
        if hits:
            results.append((path.name,patched))
            found.extend(hits); loops.extend(labels)
    required={"00A77B74","00A7F3F8"}
    if not required.issubset(found) or len(found)!=len(set(found)):
        raise ValueError("Required allocator definitions missing or duplicated: "+str(found))
    write_if_changed(root/"sky_allocator_trace.hpp",HEADER)
    cmake=["get_target_property(_sky_ppu MyGameRecomp SOURCES)"]
    for name,src in results:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+\.cpp",name):
            raise ValueError("Unexpected generated source filename")
        write_if_changed(root/name,src)
        cmake.extend([
            'list(FIND _sky_ppu "${RECOMP_DIR}/'+name+'" _sky_idx)',
            'if(_sky_idx EQUAL -1)',
            '  message(FATAL_ERROR "Skyforged allocator source missing from target: '+name+'")',
            'endif()',
            'list(REMOVE_ITEM _sky_ppu "${RECOMP_DIR}/'+name+'")',
            'list(APPEND _sky_ppu "${CMAKE_CURRENT_LIST_DIR}/sky_allocator_overlay/'+name+'")',
            'set_source_files_properties("${CMAKE_CURRENT_LIST_DIR}/sky_allocator_overlay/'+name+'" PROPERTIES COMPILE_OPTIONS "-w;-ffp-contract=off")',
        ])
    cmake.append('set_property(TARGET MyGameRecomp PROPERTY SOURCES "${_sky_ppu}")')
    write_if_changed(port/"sky_allocator_overlay.cmake","\n".join(cmake)+"\n")
    main=port/"CMakeLists.txt"
    original=main.read_text()
    include='\n'+MARK+'\ninclude("${CMAKE_CURRENT_LIST_DIR}/sky_allocator_overlay.cmake")\n'
    if MARK not in original:
        write_if_changed(main,original+include)
    elif include.strip() not in original:
        raise ValueError("Unexpected allocator overlay marker")
    return {"profile":"allocator-observation-v1","functions":found,"loop_labels":loops,
            "changed_chunks":[name for name,_ in results],
            "missing_optional_functions":sorted(set(TARGETS)-set(found))}
