"""Regression fixtures for conservative build planning and policy sampling."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import fast_build
import policy_trace_patch

class FastBuildTests(unittest.TestCase):
    def test_available_ram_and_cpu_caps(self):
        p=fast_build.plan(8,24*1024**3,16)
        self.assertEqual((p["runtime_jobs"],p["ppu_jobs"]),(8,4))
        p=fast_build.plan(8,16*1024**3,16)
        self.assertEqual((p["runtime_jobs"],p["ppu_jobs"]),(8,2))
        p=fast_build.plan(8,2*1024**3,16)
        self.assertEqual((p["runtime_jobs"],p["ppu_jobs"]),(1,1))
        p=fast_build.plan(8,None,16)
        self.assertEqual((p["runtime_jobs"],p["ppu_jobs"]),(2,2))
        p=fast_build.plan(1,24*1024**3,16)
        self.assertEqual((p["runtime_jobs"],p["ppu_jobs"]),(1,1))
    def test_policy_overlay(self):
        original="uint32_t spu_interp_run_until(spu_context* ctx, uint32_t start_lsa, uint32_t stop_lsa) {\n    uint64_t steps = 0;\n        steps++;\n        if (interp_stats_on()) interp_stats_step(ctx);"
        updated=policy_trace_patch.transform(original)
        self.assertIn("static _Thread_local uint64_t sky_steps",updated)
        self.assertIn("ctx->image_id == 4",updated)
        self.assertIn("[sky-policy]",updated)
        self.assertIn("[sky-discovery]",updated)
        self.assertIn("steps == 1",updated)
        self.assertIn("sky_reports < 80",updated)
        self.assertEqual(updated.count("if (interp_stats_on()) interp_stats_step(ctx);"),1)
        with self.assertRaises(ValueError):
            policy_trace_patch.transform("wrong revision")

if __name__=="__main__":
    unittest.main()
