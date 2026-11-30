"""Regression tests for the post-GameData detector; no live game required."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from stall_probe import StallProbe, rank_threads

def sample(t, busy, idle):
    return {"t":t,"threads":[
        {"hosttid":10,"cpu_ticks":busy,"state":"R","wait_channel":"0","comm":"worker"},
        {"hosttid":11,"cpu_ticks":idle,"state":"S","wait_channel":"futex_do_wait"}]}

class StallTests(unittest.TestCase):
    def test_cpu_delta_and_guest_mapping(self):
        rows=rank_threads(sample(10,100,0),sample(14,500,0),
                          {2:{"hosttid":11,"name":"Loader Thread"}},100)
        self.assertEqual(rows[0]["hosttid"],10)
        self.assertAlmostEqual(rows[0]["cpu_percent"],100)
        self.assertIsNone(rows[0]["guest_tid"])
        self.assertEqual(rows[1]["guest_name"],"Loader Thread")

    def test_targeted_capture_once_and_recent_hotread(self):
        with tempfile.TemporaryDirectory() as d:
            debugger=Mock()
            debugger.status={"status":"ready"}
            proc=SimpleNamespace(pid=42,poll=lambda:None)
            p=StallProbe(Path(d),proc,debugger)
            p.hz=100
            frames=[{"t":37.1}]
            samples=[sample(49,1200,0),sample(53,1600,0)]
            p.tick(samples,frames,{},36.4)
            self.assertFalse(p.detected)
            p.observe(36.53,"DataCheckCreate2: funcStat returned result=0")
            p.tick(samples,frames,{},52)
            self.assertFalse(p.detected)
            p.observe(51,"[HOTREAD8] guest-fn=0x1234")
            p.observe(52,"[LWM-BLOCK] tid=2")
            p.tick(samples,frames,{},36.4)
            self.assertTrue(p.detected)
            self.assertEqual(p.snapshots[0]["recent_hotread"],[("0x1234",1)])
            self.assertEqual(p.snapshots[0]["hottest_threads"][0]["cpu_percent"],100)
            p.tick([sample(53,1600,0),sample(57,2000,0)],frames,{},36.4)
            debugger.capture.assert_called_once_with(42)
            report=json.loads((Path(d)/"stall_report.json").read_text())
            self.assertTrue(report["suspected_stall"])
            self.assertEqual(len(report["snapshots"]),2)

    def test_frame_changes_prevent_false_trigger(self):
        with tempfile.TemporaryDirectory() as d:
            p=StallProbe(Path(d),SimpleNamespace(pid=42,poll=lambda:None),Mock())
            p.observe(36,"DataCheckCreate2: funcStat returned result=0")
            p.tick([sample(49,100,0),sample(53,500,0)],[{"t":51}],{},36)
            self.assertFalse(p.detected)

if __name__=="__main__":
    unittest.main()
