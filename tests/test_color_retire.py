import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import rsx_batch_test as b
import rsx_perf_profile as p

class ColorRetireTests(unittest.TestCase):
    def test_isolated_profile(self):
        env={}
        b.configure(env,True,flush_profile=True,color_init=True,color_retire=True)
        self.assertEqual(env["SKY_VK_RETIRE_COLOR"],"1")
        self.assertEqual(env["SKY_VK_RETIRE_TEXTURE"],"0")
        b.configure(env,True)
        self.assertEqual(env["SKY_VK_RETIRE_COLOR"],"0")
        with self.assertRaises(ValueError):
            b.configure(env,True,color_retire=True)
        with self.assertRaises(ValueError):
            b.configure(env,True,flush_profile=True,color_init=True,texture_retire=True,color_retire=True)
    def test_counters(self):
        line="[sky-vk-color-retire] queued=42 freed=40 fallback=3 framebuffers=50 views=2 peak_count=4 peak_bytes=20000000 pending=2 failed=0 final=0"
        r=b.summarize([line],True,flush_profile=True,color_init=True,color_retire=True)["color_retire"]
        self.assertEqual((r["activation"],r["queued"],r["pending"],r["peak_count"]),("confirmed",42,2,4))
    def test_unreliable_method_extrapolation(self):
        line="[sky-rsx-perf] unit=engine thread=1 stage=method period=256 calls=256 samples=1 wall_ns=1000 cpu_ns=500 max_wall_ns=1000 max_cpu_ns=500"
        r=p.summarize([line],elapsed_seconds=300)["stages"][0]
        self.assertIsNone(r["estimated_cpu_ms"])
        self.assertEqual(r["calls"],256)
