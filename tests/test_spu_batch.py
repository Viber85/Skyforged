import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from spu_batch import complete_transfer

class BatchTests(unittest.TestCase):
    def test_requires_contiguous_transfer(self):
        lines=["[sky-discovery-dma] img=4 ea=00010000 ls=04000 size=256",
               "[sky-discovery-dma] img=4 ea=00010100 ls=04100 size=128"]
        self.assertTrue(complete_transfer(lines,0x10000,384))
        self.assertFalse(complete_transfer(lines[:1],0x10000,384))
        self.assertFalse(complete_transfer(lines,0x10000,512))
    def test_wrong_image_or_source(self):
        lines=["[sky-discovery-dma] img=3 ea=00010000 ls=04000 size=256"]
        self.assertFalse(complete_transfer(lines,0x10000,256))
        self.assertFalse(complete_transfer(["[sky-discovery-dma] img=4 ea=00011000 ls=04000 size=256"],0x10000,256))
