"""First isolated Next Vulkan boot; Classic diagnostics and assets are not modified."""
import argparse
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from validate_build import completed_run
from boot_probe import verified_elf, copy_tree
from portable_tools import game_library_env
from next_runtime import NEXT_PIN

def launch(run,elf,seconds,driver):
    run=completed_run(run)
    elf,_=verified_elf(elf)
    status=json.loads((run/"next_runtime_status.json").read_text())
    binary=run/"runtime_build_next"/"MyGameRecomp"
    if not (status.get("linked") and status.get("next_vulkan_direct") and status.get("revision")==NEXT_PIN and status.get("result")=="completed" and binary.is_file() and os.access(binary,os.X_OK)):
        raise ValueError("Build Next Runtime again with 0.1.1 before launching")
    source=run/"asset-test"
    if not (source/"ready.json").is_file():
        raise ValueError("Prepare asset test copy first")
    if any(p.is_symlink() for p in (source,*source.rglob("*"))):
        raise ValueError("Unexpected symlink in asset source")
    out=run/("next-boot-"+time.strftime("%Y%m%d-%H%M%S")+"-"+os.urandom(3).hex())
    out.mkdir()
    print("Next boot log: "+str(out/"boot.log"),flush=True)
    for name in ("disc","hdd0","cache","flash"):
        dest=out/name
        if name in ("disc","hdd0") and (source/name).is_dir():
            copy_tree(source/name,dest)
        else:
            dest.mkdir()
    for name in ("savedata","state","home","xdg-cache","xdg-config","xdg-data"):
        (out/name).mkdir()
    env=dict(os.environ)
    for key in list(env):
        if key.startswith(("SKY_","RSX_","PS3RECOMP_","PS3_","SPURS_")) or key=="LD_PRELOAD":
            env.pop(key,None)
    env.update(PS3_VFS_ROOT=str(out/"disc"),PS3_HDD0_ROOT=str(out/"hdd0"),
        PS3_HDD1_ROOT=str(out/"cache"),PS3_DEV_FLASH=str(out/"flash"),
        PS3_SAVEDATA_ROOT=str(out/"savedata"),PS3_GAMEDATA_ROOT=str(out/"hdd0"/"game"),
        RSX_STATE_DIR=str(out/"state"),RSX_BACKEND="vulkan",
        HOME=str(out/"home"),XDG_CACHE_HOME=str(out/"xdg-cache"),
        XDG_CONFIG_HOME=str(out/"xdg-config"),XDG_DATA_HOME=str(out/"xdg-data"),
        PS3_TITLE="Skyforged Next",SDL_VIDEO_DRIVER=driver if driver!="auto" else "",
        PS3_STDIO_UNBUFFERED="1")
    if driver=="auto":
        env.pop("SDL_VIDEO_DRIVER",None)
        env.pop("SDL_VIDEODRIVER",None)
    else:
        env["SDL_VIDEODRIVER"]=driver
    env,libs=game_library_env(binary,env,out/"shader-libs")
    report={"runtime":"next","revision":NEXT_PIN,"renderer_requested":"Vulkan HAL",
            "renderer_initialized":False,"library_info":libs,"seconds":seconds}
    with (out/"boot.log").open("w") as log:
        proc=subprocess.Popen([str(binary),str(elf)],cwd=out,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            rc=proc.wait(timeout=seconds or None)
            report["return_code"]=rc
        except subprocess.TimeoutExpired:
            proc.terminate()
            try: proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            report["timed_out"]=True
            report["return_code"]=proc.returncode
        finally:
            if proc.poll() is None:
                proc.terminate()
                try: proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
    with (out/"boot.log").open(errors="replace") as log:
        report["renderer_initialized"]=any("Next Vulkan HAL backend init OK" in line for line in log)
    (out/"next_boot_status.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report),flush=True)
    print("Next boot results: "+str(out),flush=True)
    if not report["renderer_initialized"]:
        raise RuntimeError("Next Vulkan initialization not confirmed; inspect "+str(out/"boot.log"))
    if not report.get("timed_out") and report["return_code"]!=0:
        raise RuntimeError("Next exited with error; inspect "+str(out/"boot.log"))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    p.add_argument("--elf",required=True)
    p.add_argument("--seconds",type=int,choices=[0,30,60,120,180,300],default=60)
    p.add_argument("--driver",choices=["auto","x11","wayland"],default="x11")
    a=p.parse_args()
    launch(a.run,a.elf,a.seconds,a.driver)
