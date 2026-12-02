import sys,struct,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from spu_discovery import collect

class DiscoveryTests(unittest.TestCase):
    def test_exact_dma_source(self):
        data=bytearray(1024)
        data[:6]=b"\x7fELF\x02\x02"
        struct.pack_into(">Q",data,32,64)
        struct.pack_into(">HH",data,54,56,1)
        struct.pack_into(">IIQQQQQQ",data,64,1,5,256,0x10000,0,768,768,16)
        a=bytes(range(16)); b=bytes(range(16,32))
        data[288:304]=a; data[352:368]=b
        lines=["[sky-discovery-dma] img=4 ea=00010000 ls=04000 size=256",
               f"[sky-discovery] img=4 entry=04020 pc=04060 entry_sig={a.hex()} pc_sig={b.hex()}"]
        result=collect(bytes(data),lines+lines)
        self.assertEqual(result["sample_count"],1)
        self.assertEqual(result["entries"][0]["candidate_deltas"],["0xc000"])
        self.assertEqual(result["entries"][0]["status"],"unique_candidate")
        self.assertEqual(collect(bytes(data),lines[1:])["entries"][0]["status"],"unresolved")

    def test_pair_disambiguation_across_reused_entry(self):
        data=bytearray(1024)
        data[:6]=b"\x7fELF\x02\x02"
        struct.pack_into(">Q",data,32,64)
        struct.pack_into(">HH",data,54,56,1)
        struct.pack_into(">IIQQQQQQ",data,64,1,5,256,0x10000,0,768,768,16)
        a=bytes(range(16)); b=bytes(range(16,32)); c=bytes(range(32,48))
        data[288:304]=a; data[352:368]=b
        data[544:560]=a; data[608:624]=c
        lines=["[sky-discovery-dma] img=4 ea=00010000 ls=04000 size=256",
               "[sky-discovery-dma] img=4 ea=00010100 ls=04000 size=256",
               f"[sky-discovery] img=4 entry=04020 pc=04060 entry_sig={a.hex()} pc_sig={b.hex()}",
               f"[sky-discovery] img=4 entry=04020 pc=04060 entry_sig={a.hex()} pc_sig={c.hex()}"]
        result=collect(bytes(data),lines,include_pairs=True)
        self.assertEqual(result["entries"][0]["status"],"ambiguous")
        self.assertEqual(result["unique_pairs"],[(4,0x4020,0x4060,0xc000),(4,0x4020,0x4060,0xc100)])
