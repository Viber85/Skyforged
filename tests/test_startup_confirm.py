import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from startup_confirm import StartupConfirm

class StartupConfirmTests(unittest.TestCase):
    def test_one_shot(self):
        with tempfile.TemporaryDirectory() as d:
            pad=Path(d)/"pad.txt"
            pad.touch()
            test=StartupConfirm(pad)
            test.observe(1,display_fps=0)
            test.observe(5,display_fps=20)
            test.observe(14,display_fps=20)
            self.assertEqual(pad.read_text(),"")
            test.observe(15,display_fps=20)
            self.assertEqual(pad.read_text(),"0x4000 12\n")
            pad.write_text("")
            test.observe(16,admitted_mask="0x4000")
            test.observe(30,display_fps=20)
            self.assertEqual(pad.read_text(),"")
            self.assertTrue(test.report()["admitted"])

    def test_manual(self):
        with tempfile.TemporaryDirectory() as d:
            pad=Path(d)/"pad.txt"
            pad.touch()
            test=StartupConfirm(pad)
            test.observe(5,display_fps=20)
            test.observe(8,manual=True)
            test.observe(20,display_fps=20)
            self.assertEqual(pad.read_text(),"")
            self.assertEqual(test.report()["state"],"manual_input_observed")
