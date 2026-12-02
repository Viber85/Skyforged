import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import spu_auto_regions as a

def dma(ea,ls,size):
    return f"[sky-discovery-dma] img=4 ea={ea:08X} ls={ls:05X} size={size}"

class AutoRegionTests(unittest.TestCase):
    def test_strict_envelope(self):
        lines=[dma(0x10000,0x4000,0x4000),dma(0x14000,0x8000,0x100)]
        self.assertEqual(list(a.envelopes(lines)),[(0x10000,0x4100)])
        self.assertEqual(list(a.envelopes(lines[:1])),[])
        self.assertEqual(list(a.envelopes(lines[1:])),[])
        self.assertEqual(list(a.envelopes(lines+[dma(0x14000,0x8000,0x200)])),[])
    def test_exact_local_evidence(self):
        data=bytes(range(256))
        es=data[:16].hex()
        ps=data[32:48].hex()
        lines=[dma(0x10000,0x4000,256),
               f"[sky-discovery] img=4 entry=04000 pc=04020 entry_sig={es} pc_sig={ps}"]
        pairs={(4,0x4000,0x4020,0xc000)}
        p=a.collect_session(data,[(0,0x10000,256)],lines,pairs,[])
        self.assertEqual(p[(0x10000,256)]["pcs"],{0x4020})
        self.assertEqual(a.collect_session(data,[(0,0x10000,256)],lines,pairs,[(0x10000,128)]),{})
        self.assertEqual(a.collect_session(data,[(0,0x10000,256)],lines,set(),[]),{})
    def test_bounded_selection_and_stable_ids(self):
        candidates={(0x10000+i*0x1000,256):{"ea":0x10000+i*0x1000,"size":256,
            "entries":{0x4000,0x4010},"pcs":set(range(i+2))}
            for i in range(8)}
        chosen=a.select(candidates,[],[])
        self.assertEqual(len(chosen),4)
        self.assertEqual(chosen[0],(16,0x17000,256))
        later=a.select(candidates,chosen,[])
        self.assertEqual(later[:4],chosen)
        self.assertEqual(len(later),8)
        with self.assertRaises(ValueError):
            a.select({},chosen,[])
    def test_overlap_and_ambiguous_size(self):
        p={"ea":0x10000,"size":256,"entries":{1,2},"pcs":{1,2}}
        self.assertEqual(a.select({(0x10000,256):p},[],[(0x10080,256)]),[])
        q=dict(p,size=512)
        self.assertEqual(a.select({(0x10000,256):p,(0x10000,512):q},[],[]),[])
