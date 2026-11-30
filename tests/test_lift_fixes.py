import struct
import unittest
from tools.lift_fixes import executable_ranges, patch_source, ANCHOR


class LiftFixTests(unittest.TestCase):
    def test_patch(self):
        patched = patch_source(ANCHOR)
        self.assertIn('("TBL", "268", "0X10C")', patched)
        self.assertIn("ppu_timebase_now() >> 32", patched)
        with self.assertRaises(ValueError):
            patch_source("unrecognized")

    def test_ranges(self):
        data = bytearray(256)
        data[:6] = b"\x7fELF\x02\x02"
        struct.pack_into(">H", data, 18, 21)
        struct.pack_into(">Q", data, 40, 64)
        struct.pack_into(">HH", data, 58, 64, 2)
        struct.pack_into(">IIQQQQ", data, 64, 0, 1, 6, 0x1000, 192, 16)
        struct.pack_into(">IIQQQQ", data, 128, 0, 1, 2, 0x1010, 208, 16)
        self.assertEqual(executable_ranges(data), [(0x1000, 0x1010)])
