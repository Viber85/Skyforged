import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from rsx_batch_test import configure,summarize

class RSXBatchTests(unittest.TestCase):
    def test_isolated_settings(self):
        env={"PS3RECOMP_VK_DIRECT_PRESENT":"1","PS3RECOMP_RSX_PRESENT_THREAD":"1"}
        configure(env,True)
        self.assertEqual(env["VK_DRAW_BATCH"],"1")
        self.assertEqual(env["VK_DRAW_BATCH_MAX"],"512")
        self.assertEqual(env["PS3RECOMP_VK_DIRECT_PRESENT"],"0")
        self.assertEqual(env["PS3RECOMP_RSX_PRESENT_THREAD"],"0")
        configure(env,False)
        self.assertEqual(env["VK_DRAW_BATCH"],"0")

    def test_runtime_confirmation(self):
        self.assertEqual(summarize([],True)["activation"],"not_observed")
        self.assertEqual(summarize(["[RSX vulkan] draw batching: no host-coherent ring memory, staying off"],True)["activation"],"unavailable")
        result=summarize(["[RSX vulkan] draw batching: on (up to 512 draws per submission)",
                          "[RSX vulkan] draw batching: 65536 draws in 16384 submissions"],True)
        self.assertEqual(result["activation"],"confirmed")
        self.assertEqual(result["draws_per_submission"],4)

    def test_direct_present_is_opt_in(self):
        env={}
        configure(env,True,direct=True)
        self.assertEqual(env["VK_DRAW_BATCH"],"1")
        self.assertEqual(env["PS3RECOMP_VK_DIRECT_PRESENT"],"1")
        self.assertEqual(env["PS3RECOMP_RSX_PRESENT_THREAD"],"0")
        result=summarize(["[RSX vulkan] vkQueueSubmit (direct present) failed"],True,direct=True)
        self.assertTrue(result["direct_present_requested"])
        self.assertEqual(result["direct_present_activation"],"not_instrumented")
        self.assertEqual(result["direct_submit_errors"],1)
        configure(env,True)
        self.assertEqual(env["PS3RECOMP_VK_DIRECT_PRESENT"],"0")
        with self.assertRaises(ValueError):
            configure(env,False,direct=True)

    def test_present_thread_isolated_and_counters(self):
        env={}
        configure(env,True,present_thread=True)
        self.assertEqual(env["VK_DRAW_BATCH"],"1")
        self.assertEqual(env["PS3RECOMP_VK_DIRECT_PRESENT"],"0")
        self.assertEqual(env["PS3RECOMP_RSX_PRESENT_THREAD"],"1")
        self.assertEqual(env["PS3RECOMP_RSX_PRESENT_THREAD_DEPTH"],"3")
        result=summarize(["[rsx present-thread] on: 3 staging slots; presents leave the presenting thread",
                          "[rsx present-thread] final staged=100 presented=94 dropped=3 stage_failed=1 show_failed=2 discarded=0 ring_max=3/3 stage_ms avg=0.100 max=0.300 acquire_ms avg=2.000 max=9.000 blit_ms avg=0.500 max=1.500"],True,present_thread=True)
        self.assertEqual(result["present_thread_activation"],"confirmed")
        self.assertEqual(result["present_thread_stats"]["presented"],94)
        self.assertEqual(result["present_thread_stats"]["dropped"],3)
        self.assertTrue(result["present_thread_stats"]["final"])
        configure(env,True)
        self.assertEqual(env["PS3RECOMP_RSX_PRESENT_THREAD"],"0")
        with self.assertRaises(ValueError):
            configure(env,True,direct=True,present_thread=True)
