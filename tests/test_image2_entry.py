"""Regression fixtures for SPU coverage and embedded-image registry identity."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from roaming_spu import coverage_segments
import spu_image2_entry as image2

class CoverageTests(unittest.TestCase):
    def test_merge_and_cover(self):
        funcs=[(0x4000,0x4010),(0x4008,0x4020),(0x4030,0x4040),(0x4080,0x4090)]
        result=coverage_segments(funcs,0x4000,0x100,2)
        self.assertEqual(result,[(0x4000,0x4040),(0x4080,0x4090)])
        self.assertTrue(all(any(x<=a<b<=y for x,y in result) for a,b in funcs))
    def test_keep_gaps_when_possible(self):
        self.assertEqual(coverage_segments([(0x4000,0x4010),(0x4080,0x4090)],0x4000,0x100),
                         [(0x4000,0x4010),(0x4080,0x4090)])
    def test_invalid_fails_closed(self):
        for f in ([],[(0x3ffc,0x4004)],[(0x4000,0x4104)],[(0x4002,0x4010)]):
            with self.assertRaises(ValueError):
                coverage_segments(f,0x4000,0x100)
    def test_image_identity(self):
        self.assertEqual(image2.ENTRY,0x1B438)
        self.assertEqual(image2.ENTRIES,(0x1B438,0x1ADE0))
        self.assertEqual(image2.SIZE,147528)
        self.assertEqual(len(bytes.fromhex(image2.SHA)),32)
        self.assertEqual(image2.FP,"8A01B7767C3C759E")

if __name__=="__main__":
    unittest.main()
