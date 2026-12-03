import struct
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import gpu_timestamp_report as gpu
import autobench as bench

class GpuTimestampTests(unittest.TestCase):
    def test_isolated_arms(self):
        self.assertEqual(bench.arm_flags("gpu-timestamp","control"),["--rsx-single-present-test"])
        self.assertEqual(bench.arm_flags("gpu-timestamp","candidate"),
            ["--rsx-single-present-test","--rsx-gpu-timestamp-test"])
        self.assertEqual(bench.expected_mode("gpu-timestamp","candidate"),"rsx-gpu-timestamp-test")

    def test_window_and_categories(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/gpu.TRACE
            origin=100000000000
            rows=[]
            for i in range(121):
                t=origin+i*100000000
                for j,tag in enumerate((6,200,201)):
                    rows.append((t+10000000+j*1000000,tag,2000000,100000,3000000,
                                 512 if tag==6 else 0,500 if tag==6 else 0))
            p.write_bytes(b"".join(gpu.ROW.pack(*r) for r in rows))
            meta=gpu.metadata(["[sky-gpu-time] enabled bits=64 period_ns=1 sample=8",
                "[sky-gpu-time] final records="+str(len(rows))+" failed=0"])
            result=gpu.summarize(p,origin,meta,2,10)
            self.assertEqual(result["status"],"observed")
            self.assertEqual(result["groups"]["batch"]["samples"],80)
            self.assertEqual(result["groups"]["batch"]["gpu_span"]["mean_ms"],2)
            self.assertEqual(result["groups"]["window_blit"]["host_fence_wait"]["mean_ms"],3)
            self.assertIn("batch:op_limit",result["reasons"])
            self.assertEqual(gpu.summarize(p,origin,meta,2,20)["status"],"unavailable")
            self.assertEqual(gpu.summarize(p,origin,dict(meta,failed=True))["status"],"unavailable")
            p.write_bytes(p.read_bytes()+b"x")
            self.assertEqual(gpu.summarize(p,origin,meta)["status"],"unavailable")

    def test_unknown_categories_and_final_count(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/gpu.TRACE
            p.write_bytes(gpu.ROW.pack(1000000000,99,1,1,1,0,0))
            meta={"enabled":True,"sample_period":8,"valid_bits":64,"period_ns":1}
            self.assertEqual(gpu.summarize(p,100,meta)["status"],"unavailable")
