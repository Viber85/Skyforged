import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import rsx_perf_profile as p

class RSXPerformanceTests(unittest.TestCase):
    def row(self,thread,calls,samples,wall,cpu):
        return f"[sky-rsx-perf] unit=engine thread={thread} stage=vertex_prepare period=32 calls={calls} samples={samples} wall_ns={wall} cpu_ns={cpu} max_wall_ns=1000 max_cpu_ns=500"
    def test_latest_rows_and_thread_aggregation(self):
        r=p.summarize([self.row(1,32,1,1000,500),self.row(1,64,2,2000,1000),
                       self.row(2,32,1,1000,500),self.row(1,32,1,1000,500)])
        self.assertEqual(r["status"],"observed")
        self.assertEqual(r["rejected_rows"],1)
        s=r["stages"][0]
        self.assertEqual((s["calls"],s["samples"],s["threads"]),(96,3,2))
        self.assertAlmostEqual(s["measured_wall_ms"],.003)
        self.assertAlmostEqual(s["estimated_wall_ms"],.096)
    def test_invalid_or_missing(self):
        self.assertEqual(p.summarize([])["status"],"not_observed")
        self.assertEqual(p.summarize([self.row(1,32,1,1000,500).replace("period=32","period=1")])["rejected_rows"],1)
    def test_engine_anchors(self):
        src="#include <string.h>\n"+"\n".join(f"static void {fn}(void)\n{{\n    return;\n}}" for fn,_,_ in p.ENGINE_SCOPES)
        patched=p.transform(p.ENGINE,src)
        self.assertIn("SKY_PERF_SCOPE(SKY_P_VERTEX_PREPARE,32);",patched)
        with self.assertRaises(ValueError):
            p.transform(p.ENGINE,"#include <string.h>\n")
