import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import spu_resident_evidence as p

class ResidentEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.raw=bytes(range(128))
        self.first="[sky-policy] image=4 pc=0x04020 word="+self.raw[32:36].hex()+" entry=0x04010 stop=0x00000 interval_steps=1000 interval_ms=2000"
        self.origin="[sky-spu-origin] pc=0x04020 entry=0x04010 entry_word="+self.raw[16:20].hex()+" task=0 ovl=0 slot=0,img=8,ea=00010000,ls=04000,size=80,verify=2 entry_bytes="+self.raw[16:32].hex()
    def test_owner_and_exact_local_bytes(self):
        owners=p.collect([self.first,self.origin])
        self.assertEqual(p.matched(owners,8,0x10000,self.raw),({0x4010},{0x4020}))
        self.assertEqual(p.matched(owners,10,0x10000,self.raw),(set(),set()))
        self.assertEqual(p.matched(owners,8,0x20000,self.raw),(set(),set()))
        self.assertEqual(p.matched(owners,8,0x10000,bytes(128)),(set(),set()))
    def test_reject_ambiguous_or_unverified(self):
        for origin in (self.origin.replace("verify=2","verify=1"),
                       self.origin.replace("pc=0x04020","pc=0x04024"),
                       self.origin.replace(" entry_bytes="," slot=1,img=9,ea=00020000,ls=04000,size=80,verify=2 entry_bytes="),
                       self.origin.replace("size=80","size=20")):
            self.assertFalse(p.collect([self.first,origin]))
        self.assertFalse(p.collect([self.first,"unrelated",self.origin]))
