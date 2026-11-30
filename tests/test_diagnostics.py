"""Offline regression tests for boot observation and evdev diagnostics."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from boot_observer import BootObserver
import evdev_probe

class DiagnosticsTests(unittest.TestCase):
    def test_observer_counts_and_frame(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            obs=BootObserver(root,SimpleNamespace(pid=os.getpid()),time.monotonic())
            try:
                obs.observe("[fs] read fd=3 nbytes=16 -> 12\n")
                obs.observe('        from /dev_bdvd/PS3_GAME/USRDIR/file\n')
                obs.observe('[SYS] sys_ppu_thread_create tid=2 name="InstallGameData"\n')
                obs.observe('[SYS] sys_ppu_thread_exit(tid=2 status=0)\n')
                (root/"frame.ppm").write_bytes(b"P6\n2 1\n255\n"+bytes([0,0,0,12,0,0]))
                obs.snapshot_frame()
                obs.snapshot_frame()
            finally:
                report=obs.finish()
            self.assertEqual(report["read_calls"],1)
            self.assertEqual(report["read_bytes"],12)
            self.assertEqual(report["short_reads"],1)
            self.assertEqual(report["ppu_threads_exited"],1)
            self.assertEqual(report["retained_frames"],1)
            self.assertEqual(obs.frames[0]["nonblack_pixels"],1)

    def test_evdev_bitmap_and_packet(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"bits"
            p.write_text("1 0")
            self.assertEqual(evdev_probe.bits(p),1 << (8*__import__("struct").calcsize("L")))
        r,w=os.pipe()
        try:
            os.set_blocking(r,False)
            d={"buttons_seen":[],"axes_seen":[]}
            os.write(w,evdev_probe.EVENT.pack(0,0,1,0x130,1)+evdev_probe.EVENT.pack(0,0,3,0,42))
            evdev_probe.poll({r:d})
            self.assertEqual(d["buttons_seen"],[0x130])
            self.assertEqual(d["axes_seen"],[0])
        finally:
            os.close(r);os.close(w)

if __name__=="__main__":
    unittest.main()
