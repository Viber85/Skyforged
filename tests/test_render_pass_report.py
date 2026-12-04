import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import render_pass_report as rp
import autobench as bench

class RenderPassTests(unittest.TestCase):
    def test_isolated_arms(self):
        self.assertEqual(bench.arm_flags("render-pass","control"),
            ["--rsx-single-present-test"])
        self.assertEqual(bench.arm_flags("render-pass","candidate"),
            ["--rsx-single-present-test","--rsx-render-pass-test"])
        self.assertEqual(bench.expected_mode("render-pass","control"),"rsx-single-present-test")
        self.assertEqual(bench.expected_mode("render-pass","candidate"),"rsx-render-pass-test")

    def test_window_counts_without_gpu_queries(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/rp.TRACE
            origin=100000000000
            key=(1<<56)|(1280<<24)|720
            rows=[]
            for i in range(41):
                row=[origin+i*100000000,16,16,16,32,32,0,15,12,2,1,
                     0,0,0,0,0,key,16]+[0]*14
                rows.append(row)
            p.write_bytes(b"".join(rp.ROW.pack(*r) for r in rows))
            meta=rp.metadata(["[sky-pass] enabled counters=2 bins=8",
                "[sky-pass] final records=41 failed=0"])
            result=rp.summarize(p,origin,meta,1,3,guest_events=10)
            self.assertEqual(result["status"],"observed")
            self.assertEqual(result["counts"]["draws"],320)
            self.assertEqual(result["counts"]["same_attachment_candidates"],240)
            self.assertEqual(result["candidate_share_of_draws"],75)
            self.assertEqual(result["per_guest_flip_average"]["pass_begins"],32)
            self.assertEqual(result["target_dimensions"],[{"width":1280,"height":720,"color_targets":1,"draws":320}])
            self.assertEqual(result["gpu_groups"],{"status":"disabled","samples":0})
            rows[20][11]=1
            p.write_bytes(b"".join(rp.ROW.pack(*r) for r in rows))
            self.assertEqual(rp.summarize(p,origin,meta)["status"],"unavailable")
            rows[20][11]=0
            p.write_bytes(b"".join(rp.ROW.pack(*r) for r in rows))
            self.assertEqual(rp.summarize(p,origin,meta,1,5)["status"],"unavailable")
            self.assertEqual(rp.summarize(p,origin,dict(meta,records=40))["status"],"unavailable")
            rows[20][8]=99
            p.write_bytes(b"".join(rp.ROW.pack(*r) for r in rows))
            self.assertEqual(rp.summarize(p,origin,meta)["status"],"unavailable")
