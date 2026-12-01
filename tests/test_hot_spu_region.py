import sys,unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from hot_spu_region import reachable

def ins(pc,mn,target=None):
    return SimpleNamespace(addr=pc,mnemonic=mn,target=target,raw=0)

class HotRegionTests(unittest.TestCase):
    def test_skip_data(self):
        instructions=[ins(0x4000,"br",0x400c),ins(0x4004,".word"),ins(0x4008,".word"),ins(0x400c,"ai"),ins(0x4010,"bi")]
        self.assertEqual(reachable(instructions,lambda i:i.target,0x4000,20,0x4000),[(0x4000,0x4004),(0x400c,0x4014)])
    def test_boundary(self):
        with self.assertRaises(ValueError):
            reachable([ins(0x4000,"ai")],lambda i:i.target,0x4000,4,0x4000)

    def test_multiple_entries_and_unreachable_observed_pc(self):
        instructions=[ins(0x4000,"bi"),ins(0x4004,".word"),ins(0x4008,"bi"),ins(0x400c,"ai"),ins(0x4010,"bi")]
        self.assertEqual(reachable(instructions,lambda i:i.target,0x4000,20,0x4000,[0x4008],[0x400c]),
                         [(0x4000,0x4004),(0x4008,0x400c),(0x400c,0x4014)])
    def test_does_not_split_already_reachable_sample(self):
        instructions=[ins(0x4000,"ai"),ins(0x4004,"bi")]
        self.assertEqual(reachable(instructions,lambda i:i.target,0x4000,8,0x4000,[],[0x4004]),
                         [(0x4000,0x4008)])
