"""Isolated Next SDK compatibility build; never modifies Classic sources or binaries."""
import argparse
import json
import os
import time
import shutil
import subprocess
from pathlib import Path
from validate_build import completed_run
from portable_tools import runtime_tools
from fast_build import choose
from progress import progress

NEXT_URL = "https://github.com/JonathanDC64/ps3recomp.git"
NEXT_PIN = "20ad9960434a2b7863d3addb982b9a8f14009ed8"
ROOT = Path(__file__).resolve().parents[1]
NEXT = ROOT / "local" / "ps3recomp-next"

def route_template(source):
    anchor = "#if defined(_WIN32)\nextern \"C\" int  rsx_d3d12_backend_init"
    if source.count(anchor) != 1:
        raise ValueError("Unexpected Next template renderer selection")
    if source.count("    unsigned  last_flip = 0;") != 1:
        raise ValueError("Unexpected Next frame clock")
    patched = source.replace(anchor, """#if defined(__linux__) && defined(PS3RECOMP_RSX_HAL_VULKAN)
#include "rsx_out.h"
#  define rsx_backend_init rsxc_route_vk.backend_init
#  define rsx_backend_present rsxc_route_vk.backend_present
#  define rsx_backend_pump rsxc_route_vk.backend_pump_messages
#  define RSX_BACKEND_NAME "Next Vulkan HAL"
#elif defined(_WIN32)
extern "C" int  rsx_d3d12_backend_init""", 1)
    # Next's Linux template uses calloc, which is not guaranteed even
    # page-aligned. vm_commit uses mprotect(vm_base + guest offset), and
    # HLE pointer bridges require the low 32 bits of vm_base to be zero.
    old_vm = "    vm_base = (uint8_t*)calloc(1, 0xE0000000u);"
    if patched.count(old_vm) != 1:
        raise ValueError("Unexpected Next guest VM allocation")
    patched = patched.replace("#include <stdint.h>", "#include <stdint.h>\n#ifndef _WIN32\n#include <sys/mman.h>\n#endif", 1)
    patched = patched.replace(old_vm, """    const size_t span = 0xE0000000ull;
    const size_t alignment = 0x100000000ull;
    const size_t reserve = span + alignment;
    void* raw = mmap(nullptr, reserve, PROT_READ | PROT_WRITE,
                     MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (raw == MAP_FAILED) return false;
    uintptr_t begin = (uintptr_t)raw;
    uintptr_t aligned = (begin + alignment - 1) & ~(uintptr_t)(alignment - 1);
    size_t before = aligned - begin;
    size_t after = reserve - before - span;
    if (before) munmap(raw, before);
    if (after) munmap((void*)(aligned + span), after);
    vm_base = (uint8_t*)aligned;
    fprintf(stderr, "[next-vm] aligned guest arena base=%p size=0xE0000000\\n", (void*)vm_base);""", 1)
    return patched.replace('    unsigned  last_flip = 0;', '    if (!rsx_ok) { fprintf(stderr, "[next] Vulkan initialization failed; refusing fallback\\n"); exit(2); }\n    unsigned  last_flip = 0;', 1)

def soulbrandt_boot(source):
    """Use the pinned boot harness's FIFO wake and clock, plus its port's
    host-pad read API. Keep the Heavenly Sword ELF and VM bootstrap."""
    from next_startup_patch import once
    source=once(source,'#include "win32_compat.h"',
        '#include "win32_compat.h"\n#include "cellPad.h"')
    source=once(source,'unsigned cellGcm_flip_request_count(void);',
        'unsigned cellGcm_flip_request_count(void);\n'
        'void cellGcm_fifo_kick_wait(unsigned ms);\n'
        'extern volatile unsigned g_pad0_reads, g_pad0_empty_reads, g_pad0_buttons, g_pad0_lstick;')
    source=once(source,'static DWORD WINAPI frame_clock(LPVOID)',
        r'''/* The same host-pad API Soulbrandt's UI uses, independent of guest GetData.
 * No injection, no evdev grabs and no second SDL event pump. */
static void next_host_input_probe(void)
{
    static ULONGLONG last_sample = 0, last_stats = 0;
    static unsigned old_buttons[8] = {}, old_count = ~0u, reports = 0;
    static unsigned old_guest_buttons = ~0u, guest_reports = 0;
    static unsigned old_reads = 0, old_empty = 0;
    const ULONGLONG now = GetTickCount64();
    if (last_sample && now - last_sample < 32) return;
    last_sample = now;
    CellPadHostPad pads[8] = {};
    const int n = cellPad_host_pads(pads, 8);
    if ((unsigned)n != old_count) {
        fprintf(stderr, "[next-input] host devices=%d SDL=%d\n", n, cellPad_host_reader_sdl());
        old_count = (unsigned)n;
    }
    for (int i = 0; i < n; ++i) {
        if (pads[i].buttons != old_buttons[i] && reports < 120) {
            ++reports;
            fprintf(stderr, "[next-input] host %s buttons=0x%04X left=%u,%u right=%u,%u\n",
                pads[i].id, (unsigned)pads[i].buttons, (unsigned)pads[i].lx, (unsigned)pads[i].ly,
                (unsigned)pads[i].rx, (unsigned)pads[i].ry);
        }
        old_buttons[i] = pads[i].buttons;
    }
    for (int i = n; i < 8; ++i) old_buttons[i] = 0;
    const unsigned guest_buttons = g_pad0_buttons;
    if (guest_buttons != old_guest_buttons && guest_reports < 120) {
        ++guest_reports;
        fprintf(stderr, "[next-input] guest transition buttons=0x%04X reads=%u flips=%u presents=%u\n",
                guest_buttons, g_pad0_reads, cellGcm_flip_request_count(), ppu_boot_frames_presented());
        old_guest_buttons = guest_buttons;
    }
    if (!last_stats || now - last_stats >= 1000) {
        const unsigned reads = g_pad0_reads, empty = g_pad0_empty_reads;
        fprintf(stderr, "[next-input] guest reads=%u empty=%u buttons=0x%04X stick=0x%04X flips=%u presents=%u\n",
                reads-old_reads, empty-old_empty, g_pad0_buttons, g_pad0_lstick,
                cellGcm_flip_request_count(), ppu_boot_frames_presented());
        old_reads=reads; old_empty=empty; last_stats=now;
    }
}

static DWORD WINAPI frame_clock(LPVOID)''')
    source=once(source,'    ULONGLONG next_tick = GetTickCount64();',
        '''    LARGE_INTEGER qpf, qpc;
    QueryPerformanceFrequency(&qpf);
    QueryPerformanceCounter(&qpc);
    const long long tick_qpc = qpf.QuadPart * 1000 / 59940;
    long long next_tick = qpc.QuadPart;''')
    source=once(source,'        Sleep(4);\n        ULONGLONG now = GetTickCount64();',
        '''        cellGcm_fifo_kick_wait(1);
        QueryPerformanceCounter(&qpc);
        next_host_input_probe();''')
    source=once(source,'while ((long long)(now - next_tick) >= 0 && fired < 240)',
        'while (qpc.QuadPart - next_tick >= 0 && fired < 240)')
    source=once(source,'next_tick += 16;             /* ~60 Hz */','next_tick += tick_qpc;')
    source=once(source,'if (fired >= 240) next_tick = now;','if (fired >= 240) next_tick = qpc.QuadPart;')
    return source

def host_git_environment():
    # The portable launcher may export a Git helper path and shared-library
    # search paths belonging to its bundled tools. Do not mix those with
    # the system Git executable or its HTTPS transport.
    env=dict(os.environ,GIT_TERMINAL_PROMPT="0")
    for key in ("GIT_EXEC_PATH","LD_LIBRARY_PATH","LD_PRELOAD","GIT_TEMPLATE_DIR"):
        env.pop(key,None)
    env["PATH"]="/usr/bin:/bin:/usr/sbin:/sbin"
    executable=shutil.which("git",path=env["PATH"])
    if not executable:
        raise RuntimeError("System Git not found in /usr/bin or /bin")
    return executable,env

def git(*args):
    executable,env=host_git_environment()
    result=subprocess.run([executable,"-c","http.version=HTTP/1.1",*map(str,args)],
                          env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    if result.stdout:
        print(result.stdout,flush=True)
    if result.returncode:
        raise RuntimeError(f"Git {args[0]} failed ({result.returncode}): "+result.stdout[-6000:])
    return result.stdout.strip()

def check_git_https():
    helper=Path(git("--exec-path"))/"git-remote-https"
    if not helper.is_file() or not os.access(helper,os.X_OK):
        raise RuntimeError("System Git HTTPS helper missing: "+str(helper))
    print("System Git HTTPS helper: "+str(helper),flush=True)

def fetch_next():
    import tempfile
    with tempfile.TemporaryDirectory(prefix="next-fetch-",dir=NEXT.parent) as temp:
        check_git_https()
        checkout=Path(temp)/"sdk"
        checkout.mkdir()
        git("init",checkout)
        git("-C",checkout,"remote","add","origin",NEXT_URL)
        for attempt in range(3):
            try:
                git("-C",checkout,"fetch","--depth=1","--no-tags","origin",NEXT_PIN)
                break
            except RuntimeError as error:
                if attempt==2:
                    raise
                print(f"Next SDK fetch attempt {attempt+1} failed; retrying: {error}",flush=True)
                time.sleep(2*(attempt+1))
        git("-C",checkout,"checkout","--detach",NEXT_PIN)
        checkout.rename(NEXT)


def cmake_git_wrapper(port):
    executable,_=host_git_environment()
    import shlex
    wrapper=port/"next-host-git"
    wrapper.write_text("#!/bin/sh\n"
        "unset GIT_EXEC_PATH LD_LIBRARY_PATH LD_PRELOAD GIT_TEMPLATE_DIR\n"
        "export PATH=/usr/bin:/bin:/usr/sbin:/sbin GIT_TERMINAL_PROMPT=0\n"
        "exec "+shlex.quote(executable)+" -c http.version=HTTP/1.1 \"$@\"\n")
    wrapper.chmod(0o755)
    return wrapper

def run_logged(args,log):
    # Keep complete output on disk while forwarding it to the UI.
    with log.open("w",encoding="utf-8") as out:
        env=os.environ.copy()
        env.pop("LD_PRELOAD",None)
        proc=subprocess.Popen(args,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              text=True,errors="replace",bufsize=1)
        for line in proc.stdout:
            out.write(line)
            out.flush()
            print(line,end="",flush=True)
        rc=proc.wait()
    if rc:
        raise RuntimeError(f"CMake failed ({rc}); full log: {log}")

def build(run,jobs):
    run=completed_run(run)
    report_path=run/"next_runtime_status.json"
    build_dir=run/"runtime_build_next"
    port=run/"runtime_port_next"
    report=dict(revision=NEXT_PIN,variant="next",configured=False,linked=False,
                execution_verified=False,result="started")
    def save():
        temp=report_path.with_suffix(".tmp")
        temp.write_text(json.dumps(report,indent=2)+"\n")
        temp.replace(report_path)
    try:
        for p in (port,build_dir,NEXT,report_path):
            if p.is_symlink():
                raise ValueError("Unexpected symlink in Next paths")
        save()
        progress(0,4,"Fetch isolated Next SDK")
        if not NEXT.exists():
            # A failed clone cannot leave a partial checkout at the final path.
            fetch_next()
        head=git("-C",NEXT,"rev-parse","HEAD")
        dirty=git("-C",NEXT,"status","--porcelain","--untracked-files=no")
        if head!=NEXT_PIN or dirty:
            raise ValueError("Next SDK revision mismatch or modified tracked files; Classic unchanged")
        cmake,cc,cxx=runtime_tools()
        if not port.exists():
            shutil.copytree(NEXT/"templates/project",port)
        original=(NEXT/"templates/project/main.cpp").read_text()
        (port/"main.cpp").write_text(soulbrandt_boot(route_template(original)))
        # Copy generated game code so even an unexpected custom build step cannot
        # modify the Classic lift. Refresh only files inside Next-owned trees.
        for source,dest in ((run/"generated",port/"generated"),(run/"spu_policy_candidate",port/"spu")):
            if not source.is_dir():
                raise ValueError("Existing Classic generated PPU and SPU policy sources required")
            if any(p.is_symlink() for p in source.rglob("*")):
                raise ValueError("Unexpected symlink in generated source tree")
            if dest.exists() and any(p.is_symlink() for p in (dest,*dest.rglob("*"))):
                raise ValueError("Unexpected symlink in Next source tree")
            shutil.copytree(source,dest,dirs_exist_ok=True)
        # The Classic lift emits calls to the exact VMX inline helpers.
        # The Next SDK does not ship this standalone header. Copy only
        # this self-contained compatibility header into the isolated lift.
        classic_vmx=ROOT/"local"/"ps3recomp"/"runtime"/"ppu"/"ppu_vmx.h"
        if not classic_vmx.is_file():
            raise ValueError("Classic VMX compatibility header missing; run Setup tools")
        target=port/"generated"/"ppu_vmx.h"
        if not target.exists() or target.read_bytes()!=classic_vmx.read_bytes():
            shutil.copy2(classic_vmx,target)
        # Classic SPU_DIRECT's conservative fallback matches Next's
        # trampoline drain contract exactly; do not copy the Classic context ABI.
        next_context=(NEXT/"runtime/spu/spu_context.h").read_text()
        if "g_spu_trampoline_fn" not in next_context or "SPU_DRAIN" not in next_context:
            raise ValueError("Next SPU trampoline contract missing")
        for src in (port/"spu").rglob("*.c"):
            code=src.read_text()
            if "SPU_DIRECT(" not in code:
                continue
            compat="""/* Next-only compatibility: preserve guest PC and unwind to SPU_DRAIN. */
#ifndef SPU_DIRECT
#define SPU_DIRECT(ctx, PC, FN) do { (ctx)->pc = (PC); g_spu_trampoline_fn = (FN); return; } while (0)
#endif
"""
            # Macro may precede includes: its names resolve only at expansion.
            src.write_text(compat+code)
        # Classic lifted memory fast paths are not part of the Next ABI.
        # Keep both switches disabled so all accesses go through Next's
        # own out-of-line memory helpers, including reservation handling.
        # g_spu_coh_bits is never consulted by the disabled store path.
        compat_cpp=port/"generated"/"next_memory_compat.cpp"
        compat_code="""extern "C" {
int vm_inline_ok = 0;
int vm_inline_st_ok = 0;
const unsigned char* g_spu_coh_bits = nullptr;
}
"""
        if not compat_cpp.exists() or compat_cpp.read_text()!=compat_code:
            compat_cpp.write_text(compat_code)
        # The Next template generates its own canonical HLE registration
        # table when the Classic table is absent. Never register unsupported
        # Classic handlers or manufacture success-returning stubs.
        classic_nids=port/"generated"/"ppu_hle_nids.cpp"
        classic_nids.unlink(missing_ok=True)
        from next_startup_patch import prepare
        report["startup_patch"]=prepare(NEXT,port)
        progress(1,4,"Configure Next Vulkan HAL")
        wrapper=cmake_git_wrapper(port)
        args=[cmake,"-S",str(port),"-B",str(build_dir),
              "-DGIT_EXECUTABLE="+str(wrapper),
              "-DPython3_EXECUTABLE="+__import__("sys").executable,
              "-DCMAKE_DISABLE_FIND_PACKAGE_glslang=ON",
              "-DCMAKE_DISABLE_FIND_PACKAGE_SPIRV-Tools=ON",
              "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON",
              "-DCMAKE_C_COMPILER="+cc,"-DCMAKE_CXX_COMPILER="+cxx,
              "-DPS3RECOMP_DIR="+str(NEXT),"-DRECOMP_DIR="+str(port/"generated"),
              "-DSPU_DIR="+str(port/"spu"),"-DPORT_ENABLE_SPU=ON",
              "-DPS3RECOMP_RSX_HAL=ON","-DPS3RECOMP_RSX_HAL_VULKAN=ON",
              "-DPS3RECOMP_RSX_HAL_SPV=ON","-DPS3RECOMP_BUILD_TESTS=OFF",
              "-DCMAKE_BUILD_TYPE=Debug","-DCMAKE_C_FLAGS_DEBUG=-O1 -g0",
              "-DCMAKE_CXX_FLAGS_DEBUG=-O1 -g0"]
        run_logged(args,run/"next_configure.log")
        report["configured"]=True
        commands=json.loads((build_dir/"compile_commands.json").read_text())
        if not any("PS3RECOMP_RSX_HAL_SPV=1" in row.get("command","") for row in commands if "rsxc_vk.c" in row.get("file","")):
            raise RuntimeError("Next Vulkan shader compiler missing; refusing unusable build")
        pad_sources=[Path(row["file"]).resolve() for row in commands
                     if Path(row.get("file","")).name=="cellPad.c"]
        if pad_sources!=[(NEXT/"libs/input/cellPad.c").resolve()]:
            raise RuntimeError("Next build must use exactly the pinned native Soulbrandt cellPad source")
        report["native_pad_source_verified"]=True
        report["next_vulkan_direct"]=True
        progress(2,4,"Compile Next SDK")
        run_logged([cmake,"--build",str(build_dir),"--parallel",str(choose(jobs)["runtime_jobs"]),"--target","ps3recomp_runtime"],run/"next_sdk_build.log")
        progress(3,4,"Check PPU/SPU compatibility and link Next")
        run_logged([cmake,"--build",str(build_dir),"--parallel",str(choose(jobs)["ppu_jobs"]),"--target","MyGameRecomp"],run/"next_game_build.log")
        report["linked"]=(build_dir/"MyGameRecomp").is_file()
        if not report["linked"]:
            raise RuntimeError("Next executable missing")
        report["result"]="completed"
        progress(4,4,"Next compatibility build complete; gameplay not tested")
    except Exception as error:
        report.update(result="failed",error=str(error))
        raise
    finally:
        save()

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("--jobs",type=int,choices=[1,2,4,8,12],default=2)
    args=parser.parse_args()
    build(args.run,args.jobs)
