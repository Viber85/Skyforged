import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import vertex_stage_report as vs
import autobench as bench

class VertexStageTests(unittest.TestCase):
    def test_isolated_arms(self):
        self.assertEqual(bench.arm_flags("vertex-stage","control"),["--rsx-single-present-test"])
        self.assertEqual(bench.arm_flags("vertex-stage","candidate"),["--rsx-single-present-test","--rsx-vertex-stage-test"])
        self.assertEqual(bench.expected_mode("vertex-stage","candidate"),"rsx-vertex-stage-test")

    def test_window_and_format_weights(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/vs.TRACE
            origin=100000000000
            rows=[]
            for i in range(101):
                r=[origin+i*100000000,2,64,32,48,3,1,0]+[2000,1000]*7+[0]*58
                r[22+6]=1 # FLOAT32 x3
                r[22+9]=1 # HALF x2
                r[50+6]=1
                rows.append(r)
            p.write_bytes(b"".join(vs.ROW.pack(*r) for r in rows))
            meta=vs.metadata(["[sky-vprof] enabled period=256 schema=1",
                "[sky-vprof] final records=101 seen=25856 failed=0"])
            result=vs.summarize(p,origin,meta,2,8)
            self.assertEqual(result["status"],"observed")
            self.assertEqual(result["counts"]["ordinary_samples"],60)
            self.assertEqual(result["counts"]["source_refs"],3840)
            self.assertEqual(result["formats"][0]["sampled_attribute_values"],1920)
            self.assertEqual(result["formats"][0]["format"],"FLOAT32")
            self.assertEqual(result["stable_ordinary_share_percent"],33.333)
            self.assertEqual(result["stages"][0]["mean_cpu_us"],1.0)
            self.assertEqual(vs.summarize(p,origin,meta,2,12)["status"],"unavailable")
            self.assertEqual(vs.summarize(p,origin,dict(meta,records=100))["status"],"unavailable")
            rows[20][50+6]=2
            p.write_bytes(b"".join(vs.ROW.pack(*r) for r in rows))
            self.assertEqual(vs.summarize(p,origin,meta)["status"],"unavailable")
