"""First isolated Next Vulkan boot; Classic diagnostics and assets are not modified."""
import argparse
from collections import Counter
import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from validate_build import completed_run
from boot_probe import verified_elf, copy_tree
from portable_tools import game_library_env, prefer_host_radv, portable_prefix, dependency_probe
from next_runtime import NEXT_PIN

def launch(run,elf,seconds,driver):
    run=completed_run(run)
    elf,_=verified_elf(elf)
    status=json.loads((run/"next_runtime_status.json").read_text())
    binary=run/"runtime_build_next"/"MyGameRecomp"
    if not (status.get("linked") and status.get("next_vulkan_direct") and status.get("revision")==NEXT_PIN and status.get("result")=="completed" and binary.is_file() and os.access(binary,os.X_OK)):
        raise ValueError("Build Next Runtime again with 0.1.1 before launching")
    if status.get("startup_patch",{}).get("controller")!="soulbrandt-native-v1" or not status.get("native_pad_source_verified"):
        raise ValueError("Build Next Runtime again with 0.1.14 before launching")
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
        PS3_TITLE="Skyforged Next",SDL_VIDEO_DRIVER=driver if driver!="auto" else "",
        PS3_STDIO_UNBUFFERED="1")
    # Keep the actual desktop session paths, just as Classic does. SDL and
    # Steam may use those paths to discover the user's controller configuration.
    # Guest disc, HDD, savedata and RSX state remain explicitly isolated above.
    host_input_context={
        "home_preserved":env.get("HOME")==os.environ.get("HOME"),
        "xdg_preserved":all(env.get(k)==os.environ.get(k) for k in
            ("XDG_RUNTIME_DIR","XDG_CONFIG_HOME","XDG_DATA_HOME","XDG_CACHE_HOME")),
        "steam_appid_present":bool(env.get("SteamAppId") or env.get("SteamGameId")),
        "steam_deck_env":bool(env.get("SteamDeck")),
        "gamepad_ui_env":bool(env.get("STEAM_GAMEPADUI")),
    }
    print("Next host input context: "+json.dumps(host_input_context),flush=True)
    if driver=="auto":
        env.pop("SDL_VIDEO_DRIVER",None)
        env.pop("SDL_VIDEODRIVER",None)
    else:
        env["SDL_VIDEODRIVER"]=driver
    # Next requires libiconv, but exposing the whole portable prefix shadows
    # host Mesa's libdrm. Supply only the needed SONAME in a private directory.
    prefix=portable_prefix()
    if prefix is not None:
        isolated=out/"next-libs"
        isolated.mkdir()
        original=env.get("LD_LIBRARY_PATH","")
        env["LD_LIBRARY_PATH"]=":".join([str(isolated)]+[p for p in original.split(":") if p and not Path(p).resolve().is_relative_to(prefix.resolve())])
        probe=dependency_probe(binary,env)
        linked=[]
        for name in ("libiconv.so.2",):
            if name in probe.get("missing",[]):
                source_lib=prefix/"lib"/name
                if source_lib.is_file():
                    (isolated/name).symlink_to(source_lib.resolve())
                    linked.append(name)
        final=dependency_probe(binary,env)
        libs={"mode":"next-isolated","initial":probe,"linked":linked,"final":final}
        print("Next library selection: "+json.dumps(libs),flush=True)
        if final.get("missing"):
            raise RuntimeError("Next isolated dependencies missing: "+str(final["missing"]))
    else:
        env,libs=game_library_env(binary,env,out/"shader-libs")
    env,gpu_info=prefer_host_radv(env)
    env.pop("LD_PRELOAD",None)
    shader_root=out/"disc/PS3_GAME/USRDIR/HS/content_ps3"
    expected=("passthrough_pos_tex_vp.sho","pip_composite_fp.sho",
              "lowhealth_composite_fp.sho","screensprite_downsample_fp.sho",
              "resample_4tap_vp.sho","simpletexture4_lerp_fp.sho",
              "fullscreen_vp.sho","rotscreensprite_vp.sho")
    # Only use files at the corresponding title-update path, never guess
    # from unrelated shader names or manufacture dummy shader contents.
    update_root=out/"hdd0/game/BCES00078/USRDIR/HS/content_ps3"
    restored=[]
    for name in expected:
        dst=shader_root/"cg/rsx"/name
        src=update_root/"cg/rsx"/name
        if not dst.exists() and src.is_file():
            dst.parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(src,dst)
            restored.append(name)
    print("Next update shaders restored: "+json.dumps(restored),flush=True)
    env["PS3_VERBOSE"]="0"
    env["PAD_TRACE"]="1"
    env["SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS"]="1"
    env["SDL_GAMECONTROLLER_USE_BUTTON_LABELS"]="0"
    env["SDL_GAMEPAD_USE_BUTTON_LABELS"]="0"
    env["PAD_FOCUS_ONLY"]="0"
    env["PAD_KEYBOARD_WITH_PAD"]="0"
    # Soulbrandt defaults: follow the last-used controller, or a named
    # device supplied by the user. Leave the game-specific anti-deadzone alone.
    env.setdefault("PAD_CONTROLLER","auto")
    env["PAD_FOLLOW"]="1"
    env["PAD_GLYPH_LOG"]="1"
    env.pop("PAD_ALWAYS_CHANGE",None)
    host_input_context["pad_controller"]=env["PAD_CONTROLLER"]
    host_input_context["pad_follow"]=True
    candidates={}
    for p in (p for root in (out/"disc",out/"hdd0") for p in root.rglob("*")):
        if p.is_file() and p.name.lower() in expected:
            candidates.setdefault(p.name.lower(),[]).append(str(p.relative_to(out)))
    assets={name:{"exact":(shader_root/"cg/rsx"/name).is_file(),
                  "matches":candidates.get(name,[])} for name in expected}
    (out/"next_asset_check.json").write_text(json.dumps(assets,indent=2))
    print("Next GPU selection: "+json.dumps(gpu_info),flush=True)
    print("Next shader asset check: "+json.dumps(assets),flush=True)
    report={"host_input_context":host_input_context,"gpu_selection":gpu_info,"shader_assets":assets,"restored_shaders":restored,"runtime":"next","revision":NEXT_PIN,"renderer_requested":"Vulkan HAL",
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
        report["gpu_devices"]=[]
        for line in log:
            if "Next Vulkan HAL backend init OK" in line:
                report["renderer_initialized"]=True
            if "[VK] device:" in line:
                report["gpu_devices"].append(line.strip())
        report["software_vulkan"]=any("llvmpipe" in line.lower() or "lavapipe" in line.lower() for line in report["gpu_devices"])
    counts=Counter()
    evidence=[]
    pad_evidence=[]
    packet_evidence=[]
    host_evidence=[]
    with (out/"boot.log").open(errors="replace") as log:
        for line in log:
            if "[next-input]" in line:
                if "guest reads=" in line:
                    counts["input_samples"]+=1
                    if len(host_evidence)<10 or counts["input_samples"]%10==0:
                        host_evidence.append(line.rstrip()[:1000])
                else:
                    host_evidence.append(line.rstrip()[:1000])
            if any(k in line for k in ("[cellPad] guest packet","[cellPad] physical input","[cellPad] direct candidate","[cellPad] direct grab","[cellPad] evdev controller")):
                if len(packet_evidence)<140:
                    packet_evidence.append(line.rstrip()[:1000])
            if "[cellPad]" in line and len(pad_evidence)<100:
                pad_evidence.append(line.rstrip()[:1000])
            if "[HOTREAD8]" in line:
                counts["HOTREAD8"]+=1
                continue
            if "[HOTREAD]" in line:
                counts["HOTREAD"]+=1
                continue
            if "[sys_memory] allocate(size=" in line:
                counts["allocation_requests"]+=1
            if "[sys_memory] allocate ->" in line:
                counts["allocation_successes"]+=1
            if "[fs] open FAIL" in line:
                counts["file_open_failures"]+=1
            if any(k in line for k in ("[next-vm]","[VK] device:","backend init","[fs] open","global.wad","[null-read]","[null-write]","ERROR","[sky-memory]")) and len(evidence)<180:
                evidence.append(line.rstrip()[:1000])
    report["diagnostic_counts"]=dict(counts)
    (out/"boot-summary.txt").write_text(json.dumps(report,indent=2)+"\n\n"+"\n".join(evidence)+"\n\nController:\n"+"\n".join(pad_evidence)+"\n\nInput packets:\n"+"\n".join(packet_evidence)+"\n\nNative host and guest input:\n"+"\n".join(host_evidence)+"\n")
    print("Next compact diagnostics: "+str(out/"boot-summary.txt"),flush=True)
    (out/"next_boot_status.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report),flush=True)
    print("Next boot results: "+str(out),flush=True)
    if report["software_vulkan"]:
        raise RuntimeError("Next selected software Vulkan; inspect GPU selection in next_boot_status.json")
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
