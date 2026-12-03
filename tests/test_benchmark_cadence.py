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

    def test_present_origin_repeat_candidates(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"origins.bin"
            origin=100000000000
            rows=[]
            for i in range(81):
                rows.append((origin+i*50000000,(i+1)<<32|1,7<<32|24))
                rows.append((origin+i*50000000+1000000,(i+1)<<32|2,7<<32))
            p.write_bytes(b"".join(struct.pack("=QQQ",*v) for v in rows))
            result=cadence.present_origins(p,origin,1,3)
            self.assertEqual(result["origin_counts"],{"fifo":40,"host":40,"explicit_buffer":0})
            self.assertEqual(result["host_repeat_candidates"],40)
            self.assertEqual(result["first_nonzero_serial_calls"],40)
            self.assertEqual(result["first_serial_mean_fps"],20.0)
            rows[41]=(rows[41][0],rows[41][1],8<<32)
            p.write_bytes(b"".join(struct.pack("=QQQ",*v) for v in rows))
            self.assertEqual(cadence.present_origins(p,origin,1,3)["host_repeat_candidates"],39)
            with self.assertRaises(ValueError):
                cadence.present_origins(p,origin,1,5)

    def test_descriptor_memo_counters(self):
        import rsx_descriptor_memo_patch as desc
        self.assertEqual(desc.summarize(["[sky-descriptor-memo] hits=12 misses=5 bypass=1 final=0",
            "[sky-descriptor-memo] hits=25 misses=7 bypass=3 final=1"]),
            {"hits":25,"misses":7,"bypass":3,"final":True})
