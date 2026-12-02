import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from startup_confirm import StartupConfirm

class StartupConfirmTests(unittest.TestCase):
    def test_bounded_retries_and_boundary(self):
        with tempfile.TemporaryDirectory() as d:
            pad=Path(d)/"pad.txt"
            pad.touch()
            test=StartupConfirm(pad)
            test.tick(28)
            self.assertEqual(pad.read_text(),"")
            test.observe_line("window swapchain 1280x720",29)
            test.tick(29)
            self.assertEqual(pad.read_text(),"0x4000 12\n")
            test.tick(35)
            self.assertEqual(test.report()["attempts_s"],[29])
            pad.write_text("")
            test.observe_line("[cellPad] PAD_FILE press 0x4000",35)
            test.tick(36)
            self.assertEqual(test.report()["attempts_s"],[29,36])
            pad.write_text("")
            test.observe_line("[cellSysutil] SysCacheMount: host cache dir ready",37)
            test.tick(42)
            self.assertEqual(pad.read_text(),"")
            self.assertEqual(test.report()["state"],"startup_boundary_observed")

    def test_deadline(self):
        with tempfile.TemporaryDirectory() as d:
            pad=Path(d)/"pad.txt"
            pad.touch()
            test=StartupConfirm(pad)
            test.observe_line("[RSX FPS] display=20 guest=20",56)
            test.tick(56)
            self.assertEqual(pad.read_text(),"")
            self.assertEqual(test.report()["state"],"startup_window_expired")
