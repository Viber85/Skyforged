"""Boot confirmation and full timed virtual input capture/replay."""
import re
import threading
import time
import virtual_pad
from benchmark_scene import SceneObserver

MAX_COMMANDS = 8192
MAX_OFFSET = 300.0
FMV_GRACE = 1.5
FMV_RETRY = 1.0
FMV_MAX_STARTS = 20

class StartupConfirm:
    def __init__(self, path, clock=time.monotonic, menu_sequence=None, learn_menu=False, full_boot=False):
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
        self.full_boot = full_boot
        self.boundary_s = 0.0 if full_boot else None
        if full_boot:
            self.finished = True
            self.state = "manual_full_boot"
        self.learn_menu = learn_menu
        self.menu_sequence = menu_sequence or []
        self.menu_recorded = []
        self.menu_sent = []
        self.menu_index = 0
        self.menu_failed = False
        self.menu_pending_s = None
        self.menu_pending_mask = None
        self.menu_admitted = 0
        self.headless = False
        self.startup_pending = False
        self.recording_overflow = False
        self.ignored_shutdown_presses = 0
        # Replay only; manual learning stays byte-for-byte unchanged.
        self.fmv = SceneObserver() if full_boot and self.menu_sequence and not learn_menu else None
        self.fmv_attempts = []
        self.fmv_admitted = 0
        self.fmv_pending = False
        self.fmv_counts = {}
        self.last_start_s = -FMV_RETRY

    def start(self):
        self.worker = threading.Thread(target=self._loop, daemon=True)
        self.worker.start()

    def _loop(self):
        while not self.stop_event.wait(0.02):
            self.tick(self.clock()-self.started)

    def observe_line(self, line, elapsed):
        with self.lock:
            if self.fmv:
                self.fmv.observe(line, self.clock()-self.started)
            if "window swapchain " in line:
                self.display_ready = True
            if "[RSX FPS]" in line:
                m = re.search(r"display=([0-9.]+)", line)
                if m and float(m[1]) > 0:
                    self.display_ready = True
            if "window disabled, continuing headless" in line:
                self.finished = True
                self.state = "headless"
                self.headless = True
            if ("SysCacheMount:" in line and " ready" in line) or "DataCheckCreate2: funcStat returned result=0" in line:
                self.finished = True
                self.state = "startup_boundary_observed"
                if self.boundary_s is None:
                    self.boundary_s = self.clock()-self.started
                    print("AutoBench startup: menu phase anchor observed", flush=True)
            if "[cellPad] PAD_FILE press " in line:
                match = re.search(r"PAD_FILE press (0x[0-9a-fA-F]+)", line)
                if match:
                    if len(self.admissions) < MAX_COMMANDS + 16:
                        self.admissions.append({"t": round(elapsed,3), "mask":match[1]})
                    mask = int(match[1],16)
                    if mask == virtual_pad.MASKS["start"]:
                        self.last_start_s = self.clock()-self.started
                    if self.boundary_s is not None:
                        offset = self.clock()-self.started-self.boundary_s
                        button = next((k for k,v in virtual_pad.MASKS.items() if v == mask), None)
                        if self.learn_menu and not self.startup_pending:
                            if self.full_boot and offset > MAX_OFFSET:
                                self.ignored_shutdown_presses += 1
                            elif button and 0 <= offset <= MAX_OFFSET and len(self.menu_recorded) < MAX_COMMANDS:
                                self.menu_recorded.append({"offset_s": round(offset,3), "button":button})
                                if button == "start" or len(self.menu_recorded) % 25 == 0:
                                    print(f"AutoBench recorded #{len(self.menu_recorded)}: {button} at +{offset:.3f}s", flush=True)
                            else:
                                self.recording_overflow = True
                        if self.menu_pending_mask == mask:
                            if self.fmv_pending:
                                self.fmv_admitted += 1
                                self.fmv_pending = False
                            else:
                                self.menu_admitted += 1
                            self.menu_pending_mask = None
                            self.menu_pending_s = None
                    if mask == 0x4000:
                        self.startup_pending = False

    def tick(self, elapsed):
        with self.lock:
            if self.boundary_s is not None and not self.headless and (not self.full_boot or self.display_ready):
                self._menu_tick(elapsed)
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
            self.startup_pending = True
            self.attempts.append(round(elapsed,2))
            self.next_s = elapsed + 5.0
            self.state = "cross_queued"
            print(f"AutoBench startup: Cross #{len(self.attempts)} queued at {elapsed:.1f}s", flush=True)

    def _menu_tick(self, elapsed):
        if self.learn_menu or self.menu_failed:
            return
        if self.menu_pending_s is not None:
            if elapsed-self.menu_pending_s > 8:
                self.menu_failed = True
                print("AutoBench menu replay stopped: no input admission", flush=True)
            return
        event = self.menu_sequence[self.menu_index] if self.menu_index < len(self.menu_sequence) else None
        due = self.boundary_s + event["offset_s"] if event else float("inf")
        # A recorded Start due now or shortly takes priority. All other
        # recorded events remain queued in order; an extra Start is counted
        # independently and shares the same one-at-a-time admission gate.
        if not (event and event["button"] == "start" and due <= elapsed + 0.3):
            if self._fmv_tick(elapsed):
                return
        if event is None:
            return
        if elapsed < due:
            return
        if elapsed > due + 5:
            self.menu_failed = True
            return
        try:
            if self.path.stat().st_size:
                return
            virtual_pad.send(self.path, event["button"])
        except (OSError, ValueError):
            self.menu_failed = True
            return
        self.menu_pending_s = elapsed
        self.menu_pending_mask = virtual_pad.MASKS[event["button"]]
        self.menu_sent.append({"button":event["button"],"offset_s":round(elapsed-self.boundary_s,2)})
        self.menu_index += 1
        if event["button"] == "start" or self.menu_index % 25 == 0:
            print(f"AutoBench replay #{self.menu_index}: {event['button']} at +{elapsed-self.boundary_s:.3f}s", flush=True)

    def _fmv_tick(self, elapsed):
        if not self.fmv or self.fmv.uncertain or not self.fmv.movies or elapsed >= MAX_OFFSET-1:
            return False
        movie = self.fmv.movies[-1]
        # File open alone could be a preload. Require both named Bink
        # threads and stop immediately when either is observed to finish.
        if (movie["end_s"] is not None or set(movie["threads"]) != {"Audio", "IO"}
                or movie["finished"] or elapsed-movie["start_s"] < FMV_GRACE
                or elapsed-self.last_start_s < FMV_RETRY):
            return False
        index = len(self.fmv.movies)-1
        if self.fmv_counts.get(index, 0) >= FMV_MAX_STARTS:
            return False
        try:
            if self.path.stat().st_size:
                return False
            virtual_pad.send(self.path, "start")
        except (OSError, ValueError):
            self.menu_failed = True
            return False
        self.fmv_counts[index] = self.fmv_counts.get(index, 0)+1
        self.fmv_attempts.append({"movie": movie["name"], "movie_index": index,
                                  "offset_s": round(elapsed, 3)})
        self.fmv_pending = True
        self.menu_pending_s = elapsed
        self.menu_pending_mask = virtual_pad.MASKS["start"]
        self.last_start_s = elapsed
        print(f"AutoBench FMV skip: Start queued for {movie['name']} at +{elapsed:.3f}s", flush=True)
        return True

    def close(self):
        self.stop_event.set()
        if self.worker:
            self.worker.join(timeout=1)

    def report(self):
        with self.lock:
            return {"state": self.state, "display_ready": self.display_ready,
                    "attempts_s": list(self.attempts), "admissions": list(self.admissions),
                    "window_s": [28,55], "screen_verified": False,
                    "menu_anchor_observed": self.boundary_s is not None,
                    "menu_recorded": list(self.menu_recorded), "menu_sent": list(self.menu_sent),
                    "menu_expected": len(self.menu_sequence), "menu_admitted": self.menu_admitted,
                    "menu_failed": self.menu_failed or self.menu_pending_s is not None,
                    "recording_overflow": self.recording_overflow,
                    "ignored_shutdown_presses": self.ignored_shutdown_presses,
                    "fmv_auto_skip": {"enabled": self.fmv is not None,
                                      "attempts": list(self.fmv_attempts),
                                      "admitted": self.fmv_admitted,
                                      "pending": self.fmv_pending,
                                      "uncertain": bool(self.fmv and self.fmv.uncertain)},
                    "recording_schema": 3 if self.full_boot else 2,
                    "boundary_s": self.boundary_s,
                    "recorded_start_presses": sum(e["button"]=="start" for e in self.menu_recorded),
                    "replayed_start_presses": sum(e["button"]=="start" for e in self.menu_sent)}
