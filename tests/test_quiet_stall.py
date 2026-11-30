"""Regression checks for the quiet watchdog arming and FPS-silence threshold."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from quiet_stall import should_capture
class QuietStallTests(unittest.TestCase):
    def test_requires_post_intro_task_and_fps(self):
        self.assertFalse(should_capture(100,None,20))
        self.assertFalse(should_capture(100,50,None))
    def test_threshold_uses_latest_progress(self):
        self.assertFalse(should_capture(89.9,80,78))
        self.assertTrue(should_capture(90,80,78))
        self.assertFalse(should_capture(99,80,95))
        self.assertTrue(should_capture(105,80,95))
if __name__=="__main__":
    unittest.main()
