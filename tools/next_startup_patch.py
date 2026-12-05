"""Next-only startup compatibility; source anchors must match the pinned SDK."""
import re

def once(s, old, new):
    if s.count(old)!=1:
        raise ValueError("Next startup anchor mismatch: "+old[:100])
    return s.replace(old,new,1)

def write(path, content):
    path.parent.mkdir(parents=True,exist_ok=True)
    if not path.exists() or path.read_text()!=content:
        path.write_text(content)

def prepare(sdk,port):
    root=port/"next_startup_overlay"
    mem=(sdk/"runtime/syscalls/sys_memory.c").read_text()
    mem=once(mem,"#define SYS_MEM_USER_TOTAL  (213 * 1024 * 1024)","#define SYS_MEM_USER_TOTAL 0x0D100000u")
    mem=once(mem,"    s_total_allocated  = 0;","    s_total_allocated  = 0x013E0000u;")
    mem=once(mem,"        uint32_t total = SYS_MEM_USER_TOTAL;\n        uint32_t avail = total - s_total_allocated;",
        """        bump_lock();
        uint32_t total = SYS_MEM_USER_TOTAL;
        uint32_t used = s_total_allocated;
        for (int i=0; i<SYS_MEMORY_CONTAINER_MAX; ++i)
            if (g_sys_mem_containers[i].active) {
                uint32_t n = g_sys_mem_containers[i].total_size;
                total = n > total ? 0 : total - n;
                used = n > SYS_MEM_USER_TOTAL - (used > SYS_MEM_USER_TOTAL ? SYS_MEM_USER_TOTAL : used)
                    ? SYS_MEM_USER_TOTAL : used + n;
            }
        uint32_t avail = used >= SYS_MEM_USER_TOTAL ? 0 : SYS_MEM_USER_TOTAL - used;
        bump_unlock();""")
    mem=once(mem,"lv2_syscall_register(tbl, 341, sys_mmapper_allocate_memory);","lv2_syscall_register(tbl, 341, sys_memory_container_create);")
    mem=once(mem,"lv2_syscall_register(tbl, 342, sys_mmapper_allocate_memory_from_container);","lv2_syscall_register(tbl, 342, sys_memory_container_destroy);")
    loader=(sdk/"runtime/ppu/ppu_loader.cpp").read_text()
    loader=once(loader,'extern "C" int lv2_try_syscall(ppu_context* ctx);','extern "C" int lv2_try_syscall(ppu_context* ctx);\nextern "C" int64_t sys_memory_get_user_memory_size(ppu_context* ctx);')
    loader,n=re.subn(r"case 352: \{.*?\n    \}\n    case 330:",'case 352: {\n        ctx->gpr[3] = (uint64_t)sys_memory_get_user_memory_size(ctx);\n        return;\n    }\n    case 330:',loader,flags=re.S)
    if n!=1: raise ValueError("Next syscall 352 anchor mismatch")
    write(root/"sys_memory.c",mem)
    write(root/"ppu_loader.cpp",loader)
    pad=(sdk/"libs/input/cellPad.c").read_text()
    from next_classic_pad import transform, prepare_nids, PROFILE
    classic=sdk.parent/"ps3recomp"/"libs/input/cellPad.c"
    if not classic.is_file():
        raise ValueError("Classic controller source missing; run Setup tools")
    write(root/"cellPad.c",transform(pad,classic.read_text()))
    prepare_nids(sdk,port)
    cmake=port/"CMakeLists.txt"
    marker="# Skyforged Next startup overlay v1"
    original=cmake.read_text().split(marker)[0].rstrip()
    write(cmake,original+"\n"+marker+"\n"+'''get_target_property(_next_mem ps3recomp_runtime SOURCES)
list(REMOVE_ITEM _next_mem "${PS3RECOMP_DIR}/runtime/syscalls/sys_memory.c")
get_target_property(_next_old ps3recomp_runtime SOURCES)
if(_next_mem STREQUAL _next_old)
    message(FATAL_ERROR "Next memory source missing")
endif()
list(APPEND _next_mem "${CMAKE_CURRENT_LIST_DIR}/next_startup_overlay/sys_memory.c")
set_property(TARGET ps3recomp_runtime PROPERTY SOURCES "${_next_mem}")
target_include_directories(ps3recomp_runtime PRIVATE "${PS3RECOMP_DIR}/runtime/syscalls")
get_target_property(_next_pad ps3recomp_runtime SOURCES)
list(REMOVE_ITEM _next_pad "${PS3RECOMP_DIR}/libs/input/cellPad.c")
get_target_property(_next_old_pad ps3recomp_runtime SOURCES)
if(_next_pad STREQUAL _next_old_pad)
    message(FATAL_ERROR "Next controller source missing")
endif()
list(APPEND _next_pad "${CMAKE_CURRENT_LIST_DIR}/next_startup_overlay/cellPad.c")
set_property(TARGET ps3recomp_runtime PROPERTY SOURCES "${_next_pad}")
target_include_directories(ps3recomp_runtime PRIVATE "${PS3RECOMP_DIR}/libs/input")
get_target_property(_next_ppu MyGameRecomp SOURCES)
list(REMOVE_ITEM _next_ppu "${PS3RECOMP_DIR}/runtime/ppu/ppu_loader.cpp")
get_target_property(_next_old_ppu MyGameRecomp SOURCES)
if(_next_ppu STREQUAL _next_old_ppu)
    message(FATAL_ERROR "Next PPU loader source missing")
endif()
list(APPEND _next_ppu "${CMAKE_CURRENT_LIST_DIR}/next_startup_overlay/ppu_loader.cpp")
set_property(TARGET MyGameRecomp PROPERTY SOURCES "${_next_ppu}")
target_include_directories(MyGameRecomp PRIVATE "${PS3RECOMP_DIR}/runtime/ppu")
''')
    return {"profile":"next-hs-memory-v1","syscalls":[341,342,352],"controller":PROFILE}
