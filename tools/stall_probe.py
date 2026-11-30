"""Targeted post-GameData stall observation, with optional one-shot GDB capture."""
import ctypes
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter, deque
from pathlib import Path

from validate_build import write_report

THRESHOLD = 15
HOT = re.compile(r"\[HOTREAD8\].*guest-fn=(0x[0-9a-fA-F]+)")
SYNC = re.compile(r"\[(?:LWM-[A-Z]+|[^\]]*(?:mutex|semaphore|event.?flag|event.?queue|spurs-pm|SPU)[^\]]*)\]|sys_(?:lwmutex|mutex|semaphore|event_flag|event_queue|cond)_[a-z_]+", re.I)


def rank_threads(previous, current, guest, hz):
    if not previous or not current or hz <= 0:
        return []
    dt = current["t"] - previous["t"]
    if dt <= 0:
        return []
    old = {r["hosttid"]: r["cpu_ticks"] for r in previous["threads"]}
    names = {r["hosttid"]: (tid, r.get("name", "")) for tid, r in guest.items() if "hosttid" in r}
    rows = []
    for r in current["threads"]:
        tid = r["hosttid"]
        if tid not in old or r["cpu_ticks"] < old[tid]:
            continue
        gt, name = names.get(tid, (None, ""))
        rows.append(dict(hosttid=tid, guest_tid=gt, guest_name=name,
                         comm=r.get("comm", ""), state=r["state"], wait_channel=r["wait_channel"],
                         cpu_percent=round(100*(r["cpu_ticks"]-old[tid])/(hz*dt), 1)))
    return sorted(rows, key=lambda x: x["cpu_percent"], reverse=True)[:12]


class Debugger:
    """Prestart a single trusted debugger helper; permit only that PID in the game."""
    def __init__(self, out):
        self.out = out
        self.proc = None
        self.file = None
        self.status = {"status": "gdb_not_installed"}
        exe = shutil.which("gdb")
        if not exe:
            return
        try:
            self.file = (out/"stall_backtrace.txt").open("w", encoding="utf-8")
            self.proc = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--debugger", exe],
                                         stdin=subprocess.PIPE, stdout=self.file, stderr=subprocess.STDOUT,
                                         text=True, env={**os.environ, "DEBUGINFOD_URLS": ""})
            self.status = {"status": "ready"}
        except OSError as e:
            self.status = {"status": "unavailable", "reason": type(e).__name__}
            if self.file:
                self.file.close()
                self.file = None

    def wrap(self, args):
        if self.proc is None:
            return args
        return [sys.executable, str(Path(__file__).resolve()), "--exec", str(self.proc.pid), *args]

    def capture(self, pid):
        if self.status["status"] != "ready":
            return
        self.status = {"status": "capturing"}
        try:
            self.proc.communicate(str(pid)+"\n", timeout=15)
            self.file.flush()
            # Read only bounded local text; no memory dumps or register values.
            with (self.out/"stall_backtrace.txt").open(errors="replace") as f:
                data = f.read(1024*1024)
            frames = len(re.findall(r"^#\d+\s", data, re.M))
            self.status = {"status": "captured" if frames else "no_stack",
                           "return_code": self.proc.returncode, "stack_frames": frames}
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
            self.status = {"status": "timeout"}
        except (OSError, ValueError) as e:
            self.status = {"status": "failed", "reason": type(e).__name__}

    def close(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        if self.file:
            self.file.close()
        if self.status["status"] == "ready":
            self.status = {"status": "not_triggered"}


class StallProbe:
    def __init__(self, out, proc, debugger):
        self.out, self.proc, self.debugger = out, proc, debugger
        self.lock = threading.Lock()
        self.recent = deque(maxlen=2000)
        self.sync_counts = Counter()
        self.hot = deque(maxlen=4000)
        self.game_data_at = None
        self.snapshots = []
        self.detected = False
        self.hz = os.sysconf("SC_CLK_TCK")

    def observe(self, t, line):
        m = HOT.search(line)
        s = SYNC.search(line)
        data = "DataCheckCreate2: funcStat returned result=0" in line
        with self.lock:
            if data:
                self.game_data_at = t
            if m:
                self.hot.append((t,m[1]))
            if s:
                self.sync_counts[s[0][:100]] += 1
                self.recent.append((t,line.strip()[:400]))
            if data or "[cellSaveData]" in line or "SysCacheMount" in line:
                self.recent.append((t,line.strip()[:400]))

    def tick(self, samples, frames, guest, fps_at):
        if len(samples) < 2 or not frames or fps_at is None or self.proc.poll() is not None:
            return
        now = samples[-1]["t"]
        with self.lock:
            ready = self.game_data_at
            if ready is None or now-max(ready, frames[-1]["t"], fps_at) < THRESHOLD:
                return
            recent = [dict(t=t,line=line) for t,line in self.recent if now-10 <= t <= now][-100:]
            hot = Counter(fn for t,fn in self.hot if now-10 <= t <= now)
            last_sync = [dict(t=t,line=line) for t,line in list(self.recent)[-30:]]
        row = dict(t=now, seconds_without_frame_change=round(now-frames[-1]["t"],2),
                   seconds_without_fps_log=round(now-fps_at,2),
                   hottest_threads=rank_threads(samples[-2],samples[-1],guest,self.hz),
                   wait_channels=Counter(r["wait_channel"] for r in samples[-1]["threads"]),
                   recent_hotread=hot.most_common(15), recent_sync=recent, last_sync=last_sync)
        first = not self.detected
        self.detected = True
        self.snapshots.append(row)
        if len(self.snapshots)>12:
            self.snapshots.pop(1)
        if first:
            top = row["hottest_threads"][0] if row["hottest_threads"] else {}
            print("[Skyforged stall] No new FPS logs or changed frame samples for >=15s after GameData; "
                  "top host thread: "+str(top.get("hosttid","unknown"))+
                  ", CPU: "+str(top.get("cpu_percent","unknown"))+"%. Capturing diagnostic report.", flush=True)
            self.save()
            self.debugger.capture(self.proc.pid)
        self.save()

    def save(self):
        with self.lock:
            report = dict(suspected_stall=self.detected, threshold_seconds=THRESHOLD,
                          game_data_at=self.game_data_at, snapshots=self.snapshots,
                          sync_counts=self.sync_counts.most_common(80), debugger=dict(self.debugger.status),
                          note="Observed silence after GameData, not proof of deadlock. CPU is percentage of one logical CPU. Logs may be rate limited. Unknown guest_tid means no PPU mapping observed.")
        write_report(self.out,"stall_report.json",report)

    def finish(self):
        self.debugger.close()
        self.save()
        return dict(suspected_stall=self.detected, stall_snapshots=len(self.snapshots),
                    debugger=dict(self.debugger.status))


def helper():
    if len(sys.argv)>2 and sys.argv[1]=="--debugger":
        exe=sys.argv[2]
        pid=sys.stdin.readline().strip()
        if not pid.isdecimal() or int(pid)<=1:
            return
        os.execv(exe,[exe,"--batch","-nx","-nh",
                    "-iex","set auto-load off","-iex","set debuginfod enabled off",
                    "-ex","set pagination off","-ex","set print frame-arguments none",
                    "-ex","attach "+pid,"-ex","info threads","-ex","thread apply all bt 12",
                    "-ex","detach"])
    if len(sys.argv)>3 and sys.argv[1]=="--exec":
        pid=int(sys.argv[2])
        libc=ctypes.CDLL(None,use_errno=True)
        libc.prctl.argtypes=[ctypes.c_int,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_ulong,ctypes.c_ulong]
        libc.prctl.restype=ctypes.c_int
        # PR_SET_PTRACER permits only the prestarted debugger and its descendants.
        if libc.prctl(0x59616d61,pid,0,0,0)!=0:
            print("[Skyforged stall] Targeted debugger authorization failed: errno "+str(ctypes.get_errno()),flush=True)
        os.execv(sys.argv[3],sys.argv[3:])


if __name__=="__main__":
    helper()
