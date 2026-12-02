"""Experimental one-shot startup confirmation, driven by observed display FPS."""
import virtual_pad

class StartupConfirm:
    def __init__(self, path, delay=10.0):
        self.path = path
        self.delay = delay
        self.first_display_s = None
        self.state = "waiting_for_display"
        self.sent_s = None
        self.admitted = False

    def observe(self, elapsed, display_fps=None, manual=False, admitted_mask=None):
        if admitted_mask is not None and self.state == "sent":
            if admitted_mask.lower().split()[:1] in (["0x4000"], ["4000"]):
                self.admitted = True
        if self.state not in ("waiting_for_display", "waiting_for_delay"):
            return
        if manual or admitted_mask is not None:
            self.state = "manual_input_observed"
            return
        if display_fps is None or display_fps <= 0:
            return
        if self.first_display_s is None:
            self.first_display_s = elapsed
            self.state = "waiting_for_delay"
        if elapsed - self.first_display_s < self.delay:
            return
        # A pending virtual command takes precedence over automation.
        try:
            if self.path.stat().st_size:
                self.state = "manual_input_pending"
                return
            virtual_pad.send(self.path, "cross")
        except (OSError, ValueError):
            self.state = "send_failed"
            return
        self.state = "sent"
        self.sent_s = round(elapsed, 2)
        print("AutoBench startup: queued one virtual Cross", flush=True)

    def report(self):
        return {"state": self.state, "delay_s": self.delay,
                "first_display_s": self.first_display_s, "sent_s": self.sent_s,
                "admitted": self.admitted, "screen_verified": False}
