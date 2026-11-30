"""Bounded local diagnostics for boot transitions, I/O, frames and host threads."""
import hashlib
import json
import re
import shutil
import threading
import time
from collections import Counter
from pathlib import Path
from validate_build import write_report
from stall_probe import StallProbe

EVENTS = (
    ("[boot] dispatching entry", "Guest entry"),
    ("guest programs: on", "Guest shader setup"),
    ("PM NOT LIFTED", "Missing SPURS policy"),
    (" PM resolved ", "SPURS policy resolved"),
    ("[spurs-pm] RUN#", "SPURS policy execution reported"),
    ("[cellPad] PAD_FILE press", "Virtual button admitted"),
    ("[cellSaveData] SAVE complete", "Save completed"),
    ("[cellSaveData] stat callback returned error", "Save callback error"),
    ("SysCacheMount: host cache dir", "System cache mounted"),
    ("DataCheckCreate2: funcStat returned", "Game data callback"),
    ('name="InstallGameData"', "Game data installation started"),
    ("[cellFs] Truncate", "Install file truncate"),
    ("[rsx engine] pipeline ", "Graphics pipeline"),
    ("[quit] requested", "Shutdown requested"),
)
READ = re.compile(r"\[fs\] read fd=(\d+) nbytes=(\d+) -> (\d+)")
THREAD = re.compile(r'\[SYS\] sys_ppu_thread_create tid=(\d+) name="([^"]*)"')
HOST = re.compile(r"\[THREAD (\d+)\] host thread started,.*hosttid=(\d+)")
EXIT = re.compile(r"sys_ppu_thread_exit\(tid=(\d+) status=([^)]+)\)")
FRAME_LIMIT = 24


class BootObserver:
    def __init__(self, out, proc, started, debugger=None):
        self.out, self.proc, self.started = out, proc, started
        self.stop_event = threading.Event()
        self.timeline = []
        self.read_calls = self.read_bytes = self.short_reads = 0
        self.paths = Counter()
        self.threads = {}
        self.samples = []
        self.frames = []
        self.last_digest = None
        self.frame_sequence = 0
        self.last_fps_at = None
        self.monitor_error = None
        self.stall = StallProbe(out, proc, debugger) if debugger is not None else None
        self.worker = threading.Thread(target=self.monitor, daemon=True)
        self.worker.start()

    def elapsed(self):
        return round(time.monotonic() - self.started, 3)

    def event(self, label, detail=""):
        if len(self.timeline) < 400:
            self.timeline.append(dict(t=self.elapsed(), event=label, detail=detail[:200]))

    def observe(self, line):
        if self.stall:
            self.stall.observe(self.elapsed(), line)
        m = READ.search(line)
        if m:
            self.read_calls += 1
            asked, got = int(m[2]), int(m[3])
            self.read_bytes += got
            self.short_reads += int(got < asked)
        if line.startswith("        from /dev_"):
            self.paths[line.strip()[5:][:240]] += 1
        m = THREAD.search(line)
        if m:
            self.threads.setdefault(int(m[1]), {}).update(name=m[2][:100])
        m = HOST.search(line)
        if m:
            self.threads.setdefault(int(m[1]), {}).update(hosttid=int(m[2]))
        m = EXIT.search(line)
        if m:
            tid = int(m[1])
            row = self.threads.setdefault(tid, {})
            row.update(exit_status=m[2], exit_t=self.elapsed())
            self.event("PPU thread exit", f"tid={tid} {row.get('name','')} status={m[2]}")
        if "[RSX FPS]" in line:
            self.last_fps_at = self.elapsed()
        for token, label in EVENTS:
            if token in line:
                # Do not export arbitrary log text. Detailed local timeline only.
                self.event(label, line.strip())
                break

    def snapshot_frame(self):
        src = self.out / "frame.ppm"
        try:
            before = src.stat()
            data = src.read_bytes()
            after = src.stat()
            if (before.st_mtime_ns, before.st_size) != (after.st_mtime_ns, after.st_size):
                return
            # The pinned backend writes a fixed P6 header and RGB payload.
            header = data.split(b"\n", 3)
            if len(header) != 4 or header[0] != b"P6" or header[2] != b"255":
                return
            w,h = map(int, header[1].split())
            pixels = header[3]
            if not (0 < w <= 4096 and 0 < h <= 4096 and len(pixels) == w*h*3):
                return
            digest = hashlib.sha256(data).hexdigest()
            if digest == self.last_digest:
                return
            self.last_digest = digest
            self.frame_sequence += 1
            folder = self.out / "frames"
            folder.mkdir(exist_ok=True)
            name = f"frame-{self.frame_sequence:04d}.ppm"
            (folder/name).write_bytes(data)
            nonblack = sum(bool(pixels[i] | pixels[i+1] | pixels[i+2]) for i in range(0,len(pixels),3))
            self.frames.append(dict(t=self.elapsed(), file=name, width=w, height=h, nonblack_pixels=nonblack))
            # Preserve the first four changes and the most recent twenty.
            if len(self.frames) > FRAME_LIMIT:
                removed = self.frames.pop(4)
                (folder/removed["file"]).unlink(missing_ok=True)
        except (OSError, ValueError):
            return

    def snapshot_threads(self):
        rows = []
        for task in Path(f"/proc/{self.proc.pid}/task").glob("[0-9]*"):
            try:
                raw = (task/"stat").read_text()
                fields = raw[raw.rfind(")")+2:].split()
                rows.append(dict(hosttid=int(task.name), state=fields[0],
                                 comm=raw[raw.index("(")+1:raw.rfind(")")][:80],
                                 cpu_ticks=int(fields[11])+int(fields[12]),
                                 wait_channel=(task/"wchan").read_text().strip()[:100]))
            except (OSError, ValueError, IndexError):
                continue
        if rows:
            self.samples.append(dict(t=self.elapsed(), threads=rows[:128]))
            if len(self.samples)>60:
                self.samples.pop(0)

    def monitor(self):
        n = 0
        try:
            while not self.stop_event.wait(2):
                self.snapshot_frame()
                if n%2 == 0:
                    self.snapshot_threads()
                    if self.stall:
                        self.stall.tick(self.samples, self.frames, self.threads, self.last_fps_at)
                n += 1
        except Exception as e:
            self.monitor_error = type(e).__name__

    def finish(self):
        self.stop_event.set()
        self.worker.join()
        self.snapshot_frame()
        summary = dict(read_calls=self.read_calls, read_bytes=self.read_bytes,
                       short_reads=self.short_reads, observed_read_paths=len(self.paths),
                       frame_changes=self.frame_sequence, retained_frames=len(self.frames),
                       host_thread_samples=len(self.samples), ppu_threads_created=len(self.threads),
                       ppu_threads_exited=sum("exit_status" in x for x in self.threads.values()),
                       last_fps_at=self.last_fps_at, elapsed=self.elapsed(),
                       monitor_error=self.monitor_error)
        if self.stall:
            summary["stall"] = self.stall.finish()
        write_report(self.out,"boot_timeline.json",dict(events=self.timeline,summary=summary))
        write_report(self.out,"frame_history.json",dict(frames=self.frames,total_changes=self.frame_sequence))
        write_report(self.out,"thread_samples.json",dict(guest_threads=self.threads,host_samples=self.samples,
                         note="Host states/CPU ticks, not guest PC or proof of a deadlock."))
        write_report(self.out,"resource_reads.json",dict(summary=summary,guest_path_mentions=self.paths.most_common(100),
                         note="Counts reflect emitted logs; path mentions are independent of byte totals. Short reads may be EOF."))
        return summary
