import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import benchmark_scene as scene

class SceneTests(unittest.TestCase):
    def observed(self, movie="intro.bik", resize=False, finish=True):
        s=scene.SceneObserver()
        s.observe("[RSX vulkan] window swapchain 1280x720, 4 images, format 44",1)
        s.observe("[fs] open '/dev_bdvd/USRDIR/content_neutral/levels/ch1/fort_global.wad' -> fd 3",10)
        s.observe("[sys_fs] open OK: /local/fmv/chapter1/"+movie,25)
        s.observe('[SYS] sys_ppu_thread_create tid=33 name="Bink Audio Thread" entry=0x00F0CBC8',26)
        s.observe('[SYS] sys_ppu_thread_create tid=34 name="Bink IO Thread" entry=0x00F0CE70',27)
        s.observe("[THREAD 33] entry RETURNED (r3=0x0) -- thread finished",110)
        if finish:
            s.observe("[THREAD 34] entry RETURNED (r3=0x0) -- thread finished",112)
        if resize:
            s.observe("[RSX vulkan] window swapchain 853x720, 4 images, format 44",160)
        return s.report()

    def test_wait_for_both_bink_threads(self):
        r=self.observed()
        self.assertEqual(r["movies"],[{"name":"intro.bik","start_s":25,"end_s":112}])
        self.assertFalse(r["gameplay_verified"])
        self.assertIsNotNone(scene.window_reason(r,100,120))
        self.assertEqual(scene.pair_window(r,r,300),((128,148),None))
        self.assertIsNotNone(scene.pair_window(r,r,140)[1])

    def test_reject_resize_unfinished_and_different_movies(self):
        r=self.observed()
        for bad in (self.observed(resize=True),self.observed(finish=False),self.observed(movie="other.bik")):
            window,reason=scene.pair_window(r,bad,300)
            self.assertIsNone(window)
            self.assertTrue(reason)
