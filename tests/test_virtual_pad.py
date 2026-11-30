import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import virtual_pad


class VirtualPadTests(unittest.TestCase):
    def test_press_and_pending(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "pad.txt"
            p.touch()
            virtual_pad.send(p, "cross")
            self.assertEqual(p.read_text(), "0x4000 12\n")
            with self.assertRaises(ValueError):
                virtual_pad.send(p, "start")
            p.write_text("")
            virtual_pad.send(p, "start")
            self.assertEqual(p.read_text(), "0x0008 12\n")

    def test_invalid_button_or_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "pad.txt"
            with self.assertRaises(ValueError):
                virtual_pad.send(p, "cross")
            p.touch()
            with self.assertRaises(ValueError):
                virtual_pad.send(p, "../foo")
            self.assertEqual(p.read_text(), "")

    def test_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "pad.txt"
            target = Path(d) / "target"
            target.touch()
            p.symlink_to(target)
            with self.assertRaises(ValueError):
                virtual_pad.send(p, "cross")
