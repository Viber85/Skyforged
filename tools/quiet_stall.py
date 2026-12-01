"""Low-overhead post-intro stall detection independent of stdout activity."""
import os
import re
import threading
import time
from collections import deque
from pathlib import Path
from stall_probe import rank_threads
from validate_build import write_report

THRESHOLD = 10
ACTIVE_GRACE = 30
QUIET_GRACE = 3
INTRO = "c1_00_01_intro.bik"

def should_capture(now, armed_at, fps_at):
    return armed_at is not None and fps_at is not None and now-max(armed_at,fps_at)>=THRESHOLD

class QuietStall:
    def __init__(self,out,proc,started,debugger,stop_game):
        self.out,self.proc,self.started,self.debugger=out,proc,started,debugger
        self.stop_game=stop_game
        self.lock=threading.Lock()
        self.done=threading.Event()
        self.samples=deque(maxlen=32)
        self.recent=deque(maxlen=100)
        self.guest={}
        self.intro_seen=False
        self.armed_at=None
        self.fps_at=None
        self.detected=False
        self.auto_stopped=False
        self.snapshot=None
        self.error=None
        self.task_returns=0
        self.last_task_return_at=None
        self.grace_seconds=0
        self.worker=threading.Thread(target=self.monitor,daemon=True)
        self.worker.start()

    def elapsed(self):
        return round(time.monotonic()-self.started,3)

    def observe(self,line):
        t=self.elapsed()
        with self.lock:
            if INTRO in line: self.intro_seen=True
            # Require positive evidence that level task initialization began.
            # Do not stop at language prompts, menus, or during movie playback.
            if self.intro_seen and self.armed_at is None and (
                    "[sky-task] dispatch" in line or "[cellSpurs] CreateTask(seq=" in line):
                self.armed_at=t
            if "[RSX FPS]" in line: self.fps_at=t
            if "[spu_workload] async image=" in line and " RETURNED " in line:
                total=re.search(r" total=(\d+)",line)
                self.task_returns=max(self.task_returns,int(total[1])) if total else self.task_returns+1
                self.last_task_return_at=t
            m=re.search(r'\[SYS\] sys_ppu_thread_create tid=(\d+) name="([^"]*)"',line)
            if m: self.guest.setdefault(m[1],{})["name"]=m[2][:100]
            m=re.search(r"\[THREAD (\d+)\] host thread started,.*hosttid=(\d+)",line)
            if m: self.guest.setdefault(m[1],{})["hosttid"]=int(m[2])
            if any(k in line for k in ("[SPU]","[sky-task]","[spu]","[spurs-pm]","[mfc-list]","[rsx engine]","[RSX FPS]","[null-","[sky-memory]","[sky-alloc]","[sky-policy]","ReadyCountStore","[spu_workload] async image=")):
                self.recent.append({"t":t,"line":line.strip()[:400]})

    def sample(self):
        rows=[]
        for task in Path(f"/proc/{self.proc.pid}/task").glob("[0-9]*"):
            try:
                raw=(task/"stat").read_text()
                fields=raw[raw.rfind(")")+2:].split()
                rows.append(dict(hosttid=int(task.name),state=fields[0],
                    comm=raw[raw.index("(")+1:raw.rfind(")")][:80],
                    cpu_ticks=int(fields[11])+int(fields[12]),
                    wait_channel=(task/"wchan").read_text().strip()[:100]))
            except (OSError,ValueError,IndexError):
                continue
        if rows: self.samples.append({"t":self.elapsed(),"threads":rows[:256]})

    def save(self):
        with self.lock:
            report=dict(boot_id=self.out.name,threshold_seconds=THRESHOLD,
                intro_seen=self.intro_seen,armed_at=self.armed_at,last_fps_at=self.fps_at,
                suspected_stall=self.detected,auto_stopped=self.auto_stopped,
                snapshot=self.snapshot,debugger=dict(self.debugger.status),monitor_error=self.error,
                task_runner_returns=self.task_returns,last_task_return_at=self.last_task_return_at,
                grace_seconds=self.grace_seconds,active_grace_limit=ACTIVE_GRACE,
                note="FPS silence after intro and task creation is a heuristic, not proof of deadlock. Frame dumps are sampled, not live.")
        write_report(self.out,"quiet_stall_report.json",report)
        write_report(self.out,"thread_samples.json",{"samples":list(self.samples),"guest_threads":self.guest.copy()})

    def monitor(self):
        try:
            while not self.done.wait(1):
                if self.proc.poll() is not None: break
                self.sample()
                now=self.elapsed()
                with self.lock:
                    candidate=not self.detected and should_capture(now,self.armed_at,self.fps_at)
                    if candidate:
                        self.detected=True
                        before=self.fps_at
                        before_returns=self.task_returns
                        history=list(self.samples)
                        self.snapshot=dict(t=now,seconds_without_fps=round(now-before,2),
                            hottest_threads=rank_threads(history[-2] if len(history)>1 else None,
                                history[-1] if history else None,self.guest,os.sysconf("SC_CLK_TCK")),
                            recent_events=list(self.recent),task_runner_returns=before_returns)
                if candidate:
                    print("[Skyforged] Post-intro FPS silence >=10s; capturing all native thread stacks.",flush=True)
                    self.save()
                    self.debugger.capture(self.proc.pid)
                    self.save()
                    # Runner returns are only evidence of activity, not progress.
                    # Allow bounded extra time if they continue after the first snapshot.
                    grace_start=self.elapsed()
                    while not self.done.wait(1):
                        self.sample()
                        t=self.elapsed()
                        with self.lock:
                            still_silent=self.fps_at==before
                            active=self.task_returns>before_returns and self.last_task_return_at is not None and t-self.last_task_return_at<QUIET_GRACE
                            self.grace_seconds=round(t-grace_start,2)
                        if not still_silent or self.proc.poll() is not None: break
                        if self.grace_seconds>=ACTIVE_GRACE or (self.grace_seconds>=QUIET_GRACE and not active): break
                        if int(t)%5==0: self.save()
                    if self.done.is_set(): break
                    with self.lock:
                        still_silent=self.fps_at==before
                    if self.debugger.status.get("status")=="captured" and still_silent and self.proc.poll() is None:
                        self.auto_stopped=bool(self.stop_game("stall_capture"))
                        self.save()
                        break
                if int(now)%5==0: self.save()
        except Exception as e:
            self.error=type(e).__name__

    def finish(self):
        self.done.set()
        self.worker.join()
        self.debugger.close()
        self.save()
        return dict(suspected_stall=self.detected,auto_stopped=self.auto_stopped,
                    debugger=dict(self.debugger.status),monitor_error=self.error,grace_seconds=self.grace_seconds,task_runner_returns=self.task_returns)
