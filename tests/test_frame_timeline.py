import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from frame_timeline import summarize, configure

class FrameTimelineTests(unittest.TestCase):
    def test_window_and_overlapping_spans(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/"trace.txt"
            p.write_text("# ps3_ftrace start_us=100000000 end_us=120000000 spans=5 dropped=2\n"
                         "T 1 Main\n"
                         "1 1 5c ab 99999000 100002000\n"
                         "3 0 1 4000 100001000 100004000\n"
                         "9 0 0 0 100001000 100001000\n"
                         "9 0 0 0 100041000 100041000\n"
                         "invalid\n")
            r=summarize(p)
            self.assertEqual(r["status"],"completed")
            self.assertEqual(r["dropped"],2)
            self.assertEqual(r["parsed_spans"],4)
            self.assertEqual(r["invalid_rows"],1)
            self.assertEqual(r["guest_flips"]["median_interval_ms"],40)
            self.assertEqual(r["kinds"][0]["sum_ms"],2)
    def test_configuration(self):
        e={"PS3_FTRACE":"old"}
        configure(e,"/tmp/local-trace",False)
        self.assertNotIn("PS3_FTRACE",e)
        configure(e,"/tmp/local-trace",True)
        self.assertEqual(e["PS3_FTRACE"],"100:20:/tmp/local-trace")
