import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import rsx_flush_patch as p

class FlushPatchTests(unittest.TestCase):
    def test_fail_closed(self):
        self.assertEqual(len(p.CALLS),16)
        self.assertEqual(len(p.BEGIN_CALLS),20)
        with self.assertRaises(ValueError):
            p.transform("static void vk_eng_flush(void);")
