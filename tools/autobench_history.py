"""Recover a candidate menu sequence from local, earlier boot reports.

Timing is exact only in boot_timeline.json. Otherwise use matched FPS log
samples to bracket event time; never manufacture a timestamp without bounds.
"""
import argparse
import json
import math
import re
from pathlib import Path
import virtual_pad

MASK_TO_BUTTON = {v:k for k,v in virtual_pad.MASKS.items()}
MENU = {"cross", "start", "up", "down", "left", "right", "circle"}
FPS = re.compile(r"display=([0-9.]+) guest=([0-9.]+)")
VIRTUAL = re.compile(r"\[cellPad\] PAD_FILE press (0x[0-9a-fA-F]+)")
PHYSICAL = re.compile(r"\[cellPad\] physical input port 0 buttons=(0x[0-9a-fA-F]+) lx=(\d+) ly=(\d+) rx=(\d+) ry=(\d+) l2=(\d+) r2=(\d+)")
MAX_BRACKET = 4.0

def read(path):
    return json.loads(path.read_text(encoding="utf-8"))

def anchor(line):
    return ("SysCacheMount:" in line and " ready" in line) or "DataCheckCreate2: funcStat returned result=0" in line

def input_event(line):
    m = VIRTUAL.search(line)
    if m:
        return MASK_TO_BUTTON.get(int(m[1],16),"unsupported")
    m = PHYSICAL.search(line)
    if m:
        axes = [int(x) for x in m.groups()[1:5]]
        triggers = [int(x) for x in m.groups()[5:]]
        if any(abs(x-128)>16 for x in axes) or any(x>24 for x in triggers):
            return "unsupported"
        return MASK_TO_BUTTON.get(int(m[1],16),"unsupported")
    return None

def exact_events(timeline):
    for e in timeline.get("events",[]):
        t = e.get("t")
        if type(t) not in (int,float) or not math.isfinite(t) or t<0:
            raise ValueError("Invalid timeline timestamp")
        line=e.get("detail","")
        if anchor(line) or input_event(line) is not None:
            yield (t,t,line)

def bracket_events(log, samples):
    if not samples or len(samples)>=3600:
        raise ValueError("Missing or capped FPS samples")
    stamps=[]
    for s in samples:
        t,d,g=s["t"],s["display"],s["guest"]
        if not all(type(v) in (float,int) and math.isfinite(v) and v>=0 for v in (t,d,g)):
            raise ValueError("Invalid FPS sample")
        if stamps and t<stamps[-1][0]:
            raise ValueError("Nonmonotonic FPS samples")
        stamps.append((t,d,g))
    i=0
    pending=[]
    out=[]
    prev=None
    for line in log:
        if "[RSX FPS]" in line:
            m=FPS.search(line)
            if not m:
                continue
            if i>=len(stamps) or (float(m[1]),float(m[2]))!=stamps[i][1:]:
                raise ValueError("FPS samples do not align with boot log")
            t=stamps[i][0]
            if prev is not None:
                out.extend((prev,t,entry) for entry in pending)
            pending=[]
            prev=t
            i+=1
        elif anchor(line) or input_event(line) is not None:
            pending.append(line)
    if i!=len(stamps):
        raise ValueError("Incomplete FPS log")
    # Events without both adjacent FPS observations cannot be timed.
    return out

def recover(events):
    origin=None
    sequence=[]
    for lo,hi,line in events:
        if origin is None:
            if anchor(line):
                if hi-lo>MAX_BRACKET:
                    raise ValueError("Startup boundary timing uncertain")
                origin=(lo,hi)
            continue
        button=input_event(line)
        if button is None:
            continue
        if button not in MENU:
            break
        low=max(0,lo-origin[1])
        high=hi-origin[0]
        if high>150:
            break
        if high-low>MAX_BRACKET:
            raise ValueError("Menu input timing uncertain")
        t=round((low+high)/2,2)
        if sequence and t-sequence[-1]["offset_s"]>15:
            break
        if sequence and t-sequence[-1]["offset_s"]<0.5:
            raise ValueError("Inputs too close to replay reliably")
        sequence.append({"offset_s":t,"button":button})
        if len(sequence)>6:
            raise ValueError("Menu sequence ambiguous: too many commands")
    if not sequence or not any(e["button"] in ("cross","start") for e in sequence):
        raise ValueError("No recoverable menu confirmation after startup")
    return sequence

def scan(run):
    rejected=[]
    for folder in sorted(run.glob("boot-*"),reverse=True):
        if not folder.is_dir() or folder.is_symlink():
            continue
        try:
            status=read(folder/"boot_status.json")
            if status.get("boot_id")!=folder.name or status.get("runtime_variant")!="optimized":
                continue
            if status.get("mode")!="boot-assets" or status.get("log_truncated") or status.get("headless_fallback") or status.get("forced_kill"):
                continue
            if status.get("input",{}).get("startup_confirm"):
                continue # Never train from automated runs.
            if not status.get("swapchain") or status.get("elapsed_seconds",0)<120:
                continue
            # Physical inputs are bounded in runtime logs; do not treat absent
            # later records as proof the controller was unused.
            try:
                timeline=read(folder/"boot_timeline.json")
                seq=recover(exact_events(timeline))
                method="timestamped_virtual_timeline"
            except (OSError,ValueError,TypeError,KeyError):
                fps=read(folder/"fps_samples.json")
                if fps.get("boot_id")!=folder.name or fps.get("partial"):
                    raise ValueError("Missing finalized FPS sample report")
                with (folder/"boot.log").open(encoding="utf-8",errors="replace") as log:
                    seq=recover(bracket_events(log,fps.get("samples",[])))
                method="fps_bracketed_log"
            return {"boot_id":folder.name,"method":method,"sequence":seq,
                    "scene_verified":False,"note":"First bounded menu-like cluster after startup; may include gameplay input. Visually verify before trusting performance."},rejected
        except (OSError,ValueError,TypeError,KeyError) as e:
            rejected.append({"boot_id":folder.name,"reason":str(e)[:160]})
    return None,rejected

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    a=p.parse_args()
    run=a.run.resolve(strict=True)
    target=run/"autobench_menu_sequence.json"
    if target.exists():
        p.exit(1,"Menu profile already exists; preserve it or rename it before recovering another.\n")
    result,rejected=scan(run)
    report=run/"autobench_history_import.json"
    report.write_text(json.dumps({"candidate":result,"rejected":rejected},indent=2)+"\n")
    if result is None:
        p.exit(1,"No reliably timed menu commands found. Use Learn menu sequence or inspect autobench_history_import.json.\n")
    # Explicit import action, no update or replacement of game assets.
    with target.open("x",encoding="utf-8") as f:
        json.dump(result["sequence"],f,indent=2)
        f.write("\n")
    print("Recovered candidate from "+result["boot_id"]+" using "+result["method"],flush=True)
    print(json.dumps(result["sequence"]),flush=True)
    print("Visually verify replay before using benchmark results. Select 300 seconds.",flush=True)

if __name__=="__main__":
    main()
