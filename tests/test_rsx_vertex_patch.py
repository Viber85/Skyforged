import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import rsx_vertex_patch as p
import rsx_perf_profile as perf

class VertexFastTests(unittest.TestCase):
    def test_patch_anchors(self):
        src="\n".join(old for old,new in p.PATCHES)
        patched=p.transform(src)
        self.assertIn("sky_vertex_active_plan(&dc.fetch_plan,layout)",patched)
        self.assertIn("dc.n_arr==1 && !dc.n_idx && !dc.inl_bytes",patched)
        self.assertIn("dc_reserve_refs(dc.arr[b].count)",patched)
        with self.assertRaises(ValueError):
            p.transform("wrong revision")
    def test_counters(self):
        result=perf.summarize(["[sky-vertex-fast] draws=65536 remaps_skipped=123 bulk_arrays=456"])
        self.assertEqual(result["vertex_fast"]["remaps_skipped"],123)
        self.assertEqual(result["vertex_fast"]["bulk_arrays"],456)
        self.assertIsNone(perf.summarize([])["vertex_fast"])
