import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import rsx_flush_patch
import rsx_perf_profile
import rsx_inflight_patch as p

class InflightPatchTests(unittest.TestCase):
    def test_fail_closed(self):
        with self.assertRaises(ValueError):
            p.transform("not the pinned renderer")

    def test_final_counters(self):
        lines=["[sky-vk-flight] enabled banks=2 upload_extra_mib=176",
               "[sky-vk-flight] submitted=3 waits=2 wait_us=700 fallback=4 pending=1 final=0",
               "[sky-vk-flight] submitted=3 waits=3 wait_us=800 fallback=5 pending=0 final=1"]
        r=p.summarize(lines)
        self.assertTrue(r["enabled"])
        self.assertTrue(r["final"])
        self.assertEqual(r["submitted"],r["waits"])
        self.assertEqual(r["pending"],0)
        self.assertEqual(r["wait_us"],800)

    def test_pinned_overlay_if_sdk_present(self):
        source=Path(__file__).resolve().parents[1]/"local/ps3recomp"/p.SOURCE
        if not source.is_file():
            self.skipTest("Pinned SDK not checked out")
        s=rsx_perf_profile.transform(p.SOURCE,rsx_flush_patch.transform(source.read_text()))
        out=p.transform(s)
        self.assertIn("sky_flight_try_submit(reason)?0:vk_submit_and_wait()",out)
        self.assertIn("sky_flight_prepare(&pci)",out)
        self.assertIn("SKY_SWAP(VkFence,s_vk.fence,sky_flight.fence)",out)
        self.assertIn("else sky_flight_wait()",out)

if __name__=="__main__":
    unittest.main()
