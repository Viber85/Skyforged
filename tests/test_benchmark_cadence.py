import struct
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import benchmark_cadence as cadence
import rsx_pipeline_memo_patch as memo

class CadenceTests(unittest.TestCase):
    def test_exact_common_window(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            origin=100000000000
            for name in cadence.FILES.values():
                events=[origin+i*25000000 for i in range(161)]
                (folder/name).write_bytes(b"".join(struct.pack("=Q",v) for v in events))
            result=cadence.window(folder,origin,1,3)
            for stream in result.values():
                self.assertEqual(stream,{"events":80,"mean_fps":40.0,"median_ms":25.0,"one_percent_low_fps":40.0})
    def test_reject_incomplete_or_unordered(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"trace.bin"
            p.write_bytes(struct.pack("=QQ",1000000000,2000000000))
            with self.assertRaises(ValueError):cadence.read_stream(p,1000000000,0,2)
            p.write_bytes(struct.pack("=QQ",2000000000,1000000000))
            with self.assertRaises(ValueError):cadence.read_stream(p,1000000000,0,1)
    def test_memo_counters(self):
        self.assertEqual(memo.summarize(["[sky-pipeline-memo] hits=23 misses=2 final=0",
            "[sky-pipeline-memo] hits=49 misses=3 final=1"]),{"hits":49,"misses":3,"final":True})
