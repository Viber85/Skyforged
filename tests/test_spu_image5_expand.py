import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import spu_image5_expand as p
from roaming_spu import coverage_segments

class Image5ExpansionTests(unittest.TestCase):
    def test_preserve_dispatch_and_coverage(self):
        old={"functions":[[0x4000,0x4010],[0x4020,0x4030]],"unsupported":{}}
        new={"functions":[[0x4000,0x4008],[0x4008,0x4010],[0x4020,0x4030],[p.ENTRY,p.ENTRY+4]],"unsupported":{}}
        p.assert_preserved(old,new,coverage_segments)
        with self.assertRaises(ValueError):
            p.assert_preserved(old,dict(new,functions=[[0x4000,0x4010],[p.ENTRY,p.ENTRY+4]]),coverage_segments)
        with self.assertRaises(ValueError):
            p.assert_preserved(old,dict(new,unsupported={"unknown":1}),coverage_segments)
    def test_tail_bounds(self):
        self.assertTrue(p.TAIL<=p.ENTRY<p.BASE+p.SIZE)
        self.assertEqual(p.SIZE-p.OLD_SIZE,7040)
