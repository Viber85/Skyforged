"""Title-specific LV2 memory accounting for verified BCES00078 01.10.

The calibration comes from the user's RPCS3 reference run, not host RAM size.
It reserves the measured already-used guest budget without mapping dummy pages.
"""
from spu_event_patch import once, write_if_changed

PROFILE = "hs-0110-reference-memory-v1"
TOTAL = 0x0D100000
BOOT_RESERVED = 0x013E0000
MAIN_SOURCE = "runtime/syscalls/sys_memory.c"
LOADER_SOURCE = "runtime/ppu/ppu_loader.cpp"
MARK = "# Skyforged reference memory accounting v1"

OLD_QUERY = r'''    fprintf(stderr, "[sys_memory] get_user_memory_size()\n");
    if (out_addr != 0) {
        uint32_t total = SYS_MEM_USER_TOTAL;
        uint32_t avail = total - s_total_allocated;
        write_be32(out_addr + 0, total);
        write_be32(out_addr + 4, avail);
    }

    return CELL_OK;'''
NEW_QUERY = r'''    bump_lock();
    uint32_t total = SYS_MEM_USER_TOTAL;
    for (int i=0; i<SYS_MEMORY_CONTAINER_MAX; ++i)
        if (g_sys_mem_containers[i].active)
            total -= g_sys_mem_containers[i].total_size;
    uint32_t avail = SYS_MEM_USER_TOTAL - s_total_allocated;
    bump_unlock();
    if (out_addr != 0) {
        write_be32(out_addr + 0, total);
        write_be32(out_addr + 4, avail);
    }
    fprintf(stderr, "[sky-memory] query total=0x%08X available=0x%08X\n", total, avail);
    return CELL_OK;'''

def transform_memory(src):
    src = once(src, "#define SYS_MEM_USER_TOTAL  (213 * 1024 * 1024)",
               "#define SYS_MEM_USER_TOTAL  0x0D100000u\n"
               "#define SKY_HS_BOOT_RESERVED 0x013E0000u")
    src = once(src, "    s_total_allocated  = 0;\n    s_mapper_bump_ptr = SYS_MAPPER_BASE;",
               "    /* Measured pre-existing guest footprint from BCES00078 reference. */\n"
               "    s_total_allocated  = SKY_HS_BOOT_RESERVED;\n"
               "    s_mapper_bump_ptr = SYS_MAPPER_BASE;")
    src = once(src, OLD_QUERY, NEW_QUERY)
    src = once(src,
               "    uint32_t size        = LV2_ARG_U32(ctx, 1);\n\n    bump_lock();\n    int slot = -1;",
               "    uint32_t size        = LV2_ARG_U32(ctx, 1) & ~0xFFFFFu;\n"
               "    if (!size) return (int64_t)(int32_t)CELL_ENOMEM;\n\n"
               "    bump_lock();\n    int slot = -1;")
    src = once(src,
               "    uint32_t container_id = (uint32_t)(slot + 1);\n    if (id_out_addr != 0) {",
               '    uint32_t container_id = (uint32_t)(slot + 1);\n'
               '    fprintf(stderr, "[sky-memory] container create id=%u size=0x%08X\\n", container_id, size);\n'
               '    if (id_out_addr != 0) {')
    src = once(src,
               "    s_total_allocated -= c->total_size;\n    bump_unlock();\n    return CELL_OK;",
               '    s_total_allocated -= c->total_size;\n    bump_unlock();\n'
               '    fprintf(stderr, "[sky-memory] container destroy id=%u\\n", container_id);\n'
               '    return CELL_OK;')
    src = once(src, '''    if (container_id == SYS_MEMORY_CONTAINER_DEFAULT) {
        if (out_addr != 0) {
            bump_lock();
            const uint32_t avail = SYS_MEM_USER_TOTAL - s_total_allocated;
            bump_unlock();
            write_be32(out_addr + 0, SYS_MEM_USER_TOTAL);
            write_be32(out_addr + 4, avail);
        }
        return CELL_OK;
    }''', '''    if (container_id == SYS_MEMORY_CONTAINER_DEFAULT)
        return sys_memory_get_user_memory_size(ctx);''')
    src = once(src, "    lv2_syscall_register(tbl, 341, sys_mmapper_allocate_memory);",
               "    lv2_syscall_register(tbl, 341, sys_memory_container_create);")
    src = once(src, "    lv2_syscall_register(tbl, 342, sys_mmapper_allocate_memory_from_container);",
               "    lv2_syscall_register(tbl, 342, sys_memory_container_destroy);")
    return src

def transform_loader(src):
    src = once(src, 'extern "C" int lv2_try_syscall(ppu_context* ctx);',
               'extern "C" int lv2_try_syscall(ppu_context* ctx);\n'
               'extern "C" int64_t sys_memory_get_user_memory_size(ppu_context* ctx);')
    src = once(src, '''    case 352: {   /* sys_memory_get_user_memory_size(sys_memory_info_t* info)
                   * info = { u32 total_user_memory; u32 available_user_memory } */
        uint32_t info = (uint32_t)ctx->gpr[3];
        if (info) { vm_write32(info + 0, 0x10000000u);   /* 256 MB total */
                    vm_write32(info + 4, 0x0C000000u); } /* 192 MB available */
        ctx->gpr[3] = 0;
        return;
    }''', '''    case 352: {
        ctx->gpr[3] = (uint64_t)sys_memory_get_user_memory_size(ctx);
        return;
    }''')
    return src

def prepare_loader(upstream,port):
    source = transform_loader((upstream/LOADER_SOURCE).read_text())
    root=port/"sky_memory_overlay"
    write_if_changed(root/LOADER_SOURCE,source)
    cmake = r'''
get_target_property(_sky_mem_src MyGameRecomp SOURCES)
list(FIND _sky_mem_src "${PS3RECOMP_DIR}/runtime/ppu/ppu_loader.cpp" _sky_mem_idx)
if(_sky_mem_idx EQUAL -1)
  message(FATAL_ERROR "Skyforged: original PPU loader not in target")
endif()
list(REMOVE_ITEM _sky_mem_src "${PS3RECOMP_DIR}/runtime/ppu/ppu_loader.cpp")
list(APPEND _sky_mem_src "${CMAKE_CURRENT_LIST_DIR}/sky_memory_overlay/runtime/ppu/ppu_loader.cpp")
set_source_files_properties("${CMAKE_CURRENT_LIST_DIR}/sky_memory_overlay/runtime/ppu/ppu_loader.cpp"
    PROPERTIES INCLUDE_DIRECTORIES "${PS3RECOMP_DIR}/runtime/ppu")
set_property(TARGET MyGameRecomp PROPERTY SOURCES "${_sky_mem_src}")
'''
    write_if_changed(port/"sky_memory_overlay.cmake",cmake)
    main=port/"CMakeLists.txt"
    original=main.read_text()
    include='\n'+MARK+'\ninclude("${CMAKE_CURRENT_LIST_DIR}/sky_memory_overlay.cmake")\n'
    if MARK not in original:
        write_if_changed(main,original+include)
    elif include.strip() not in original:
        raise ValueError("Unexpected memory accounting overlay marker")
    return {"profile":PROFILE,"total_bytes":TOTAL,"boot_reserved_bytes":BOOT_RESERVED,
            "reference_main_pool_bytes":0x0B400000,
            "calibration":"BCES00078 01.10 RPCS3 reference pre-game allocations",
            "syscalls":[341,342,352]}
