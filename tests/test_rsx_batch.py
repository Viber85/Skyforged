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

    def test_batch_limit_and_cumulative_profile(self):
        env={}
        configure(env,True,max_draws=1024,flush_profile=True)
        self.assertEqual(env["VK_DRAW_BATCH_MAX"],"1024")
        self.assertEqual(env["SKY_VK_FLUSH_PROFILE"],"1")
        result=summarize([
            "[sky-vk-flush] enabled limit=1024",
            "[sky-vk-flush] final=0 t=5.000 reason=present n=10 ops=200 draws=180 submit_us=3000 max_us=400 errors=0 max_ops=40 vb=100 ib=20 ub=30 sb=40 sets=40",
            "[sky-vk-flush] final=1 t=10.000 reason=present n=20 ops=400 draws=360 submit_us=6000 max_us=500 errors=0 max_ops=40 vb=200 ib=20 ub=30 sb=40 sets=40",
            "[sky-vk-flush] final=1 t=10.000 reason=op_limit n=1 ops=1024 draws=1000 submit_us=900 max_us=900 errors=0 max_ops=1024 vb=100 ib=20 ub=30 sb=40 sets=1000"],True,max_draws=1024,flush_profile=True)
        p=result["flush_profile"]
        self.assertEqual(p["activation"],"confirmed")
        self.assertEqual(p["flushes"],21)
        self.assertEqual(p["draws"],1360)
        self.assertEqual(p["submit_wait_ms"],6.9)
        self.assertTrue(p["final"])
        configure(env,True)
        self.assertEqual(env["SKY_VK_FLUSH_PROFILE"],"0")
        with self.assertRaises(ValueError):
            configure(env,True,max_draws=2048)

    def test_snapshot_batch_isolated_and_counters(self):
        env={}
        configure(env,True,flush_profile=True,snapshot_batch=True)
        self.assertEqual(env["VK_DRAW_BATCH_MAX"],"512")
        self.assertEqual(env["SKY_VK_BATCH_SNAPSHOT"],"1")
        result=summarize(["[sky-vk-snapshot] color snapshot batching active",
                          "[sky-vk-snapshot] batched=100 merged=90 final=0",
                          "[sky-vk-snapshot] batched=200 merged=170 final=1"],True,flush_profile=True,snapshot_batch=True)
        self.assertEqual(result["snapshot_batch"]["activation"],"confirmed")
        self.assertEqual(result["snapshot_batch"]["merged"],170)
        self.assertTrue(result["snapshot_batch"]["final"])
        configure(env,True)
        self.assertEqual(env["SKY_VK_BATCH_SNAPSHOT"],"0")
        with self.assertRaises(ValueError):
            configure(env,True,snapshot_batch=True)

    def test_color_init_isolated_and_counters(self):
        env={}
        configure(env,True,flush_profile=True,color_init=True)
        self.assertEqual(env["VK_DRAW_BATCH_MAX"],"512")
        self.assertEqual(env["SKY_VK_BATCH_COLOR_INIT"],"1")
        self.assertEqual(env["SKY_VK_BATCH_SNAPSHOT"],"0")
        result=summarize(["[sky-vk-color-init] total=200 merged=0 final=0"],True,flush_profile=True,color_init=True)
        self.assertEqual(result["color_init_batch"]["activation"],"not_observed")
        result=summarize(["[sky-vk-color-init] merged color target initialization active",
                          "[sky-vk-color-init] total=200 merged=170 final=1"],True,flush_profile=True,color_init=True)
        self.assertEqual(result["color_init_batch"]["activation"],"confirmed")
        self.assertEqual(result["color_init_batch"]["merged_pct"],85.0)
        self.assertTrue(result["color_init_batch"]["final"])
        configure(env,True)
        self.assertEqual(env["SKY_VK_BATCH_COLOR_INIT"],"0")
        with self.assertRaises(ValueError):
            configure(env,True,flush_profile=True,color_init=True,snapshot_batch=True)

    def test_texture_retirement_isolated_and_counters(self):
        env={}
        configure(env,True,flush_profile=True,color_init=True,texture_retire=True)
        self.assertEqual(env["SKY_VK_RETIRE_TEXTURE"],"1")
        self.assertEqual(env["SKY_VK_BATCH_COLOR_INIT"],"1")
        result=summarize(["[sky-vk-retire] texture retirement active",
                          "[sky-vk-retire] queued=100 freed=95 peak_count=16 peak_bytes=1048576 pending=5 failed=0 final=0"],True,flush_profile=True,color_init=True,texture_retire=True)
        self.assertEqual(result["texture_retire"]["activation"],"confirmed")
        self.assertEqual(result["texture_retire"]["pending"],5)
        configure(env,True)
        self.assertEqual(env["SKY_VK_RETIRE_TEXTURE"],"0")
        with self.assertRaises(ValueError):
            configure(env,True,texture_retire=True)
