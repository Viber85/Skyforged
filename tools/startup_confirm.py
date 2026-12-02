"""Bounded boot-only Cross attempts; no gameplay input replay or screen recognition."""
import re
import threading
import time
import virtual_pad

class StartupConfirm:
    def __init__(self, path, clock=time.monotonic):
        self.path = path
        self.clock = clock
        self.started = clock()
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.display_ready = False
        self.finished = False
        self.attempts = []
        self.admissions = []
        self.next_s = 28.0
        self.deadline_s = 55.0
        self.state = "waiting_for_startup"
        self.worker = None

    def start(self):
        self.worker = threading.Thread(target=self._loop, daemon=True)
        self.worker.start()

    def _loop(self):
        while not self.stop_event.wait(0.25):
            self.tick(self.clock()-self.started)

    def observe_line(self, line, elapsed):
        with self.lock:
            if "window swapchain " in line:
                self.display_ready = True
            if "[RSX FPS]" in line:
                m = re.search(r"display=([0-9.]+)", line)
                if m and float(m[1]) > 0:
                    self.display_ready = True
            if "window disabled, continuing headless" in line:
                self.finished = True
                self.state = "headless"
            if ("SysCacheMount:" in line and " ready" in line) or "DataCheckCreate2: funcStat returned result=0" in line:
                self.finished = True
                self.state = "startup_boundary_observed"
            if "[cellPad] PAD_FILE press " in line:
                match = re.search(r"PAD_FILE press (0x[0-9a-fA-F]+)", line)
                if match and len(self.admissions) < 32:
                    self.admissions.append({"t": round(elapsed,2), "mask":match[1]})

    def tick(self, elapsed):
        with self.lock:
            if self.finished:
                return
            if elapsed >= self.deadline_s:
                self.finished = True
                self.state = "startup_window_expired"
                return
            if len(self.attempts) >= 5:
                self.finished = True
                self.state = "attempt_limit"
                return
            if elapsed < self.next_s or not self.display_ready:
                return
            try:
                if self.path.stat().st_size:
                    self.state = "waiting_for_pad_consumption"
                    return
                virtual_pad.send(self.path, "cross")
            except (OSError, ValueError):
                self.state = "send_failed"
                self.next_s = elapsed + 5.0
                return
            self.attempts.append(round(elapsed,2))
            self.next_s = elapsed + 5.0
            self.state = "cross_queued"
            print(f"AutoBench startup: Cross #{len(self.attempts)} queued at {elapsed:.1f}s", flush=True)

    def close(self):
        self.stop_event.set()
        if self.worker:
            self.worker.join(timeout=1)

    def report(self):
        with self.lock:
            return {"state": self.state, "display_ready": self.display_ready,
                    "attempts_s": list(self.attempts), "admissions": list(self.admissions),
                    "window_s": [28,55], "screen_verified": False}
