import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import autobench_history as history

ANCHOR="[cellGame] DataCheckCreate2: funcStat returned result=0"
CROSS="[cellPad] PAD_FILE press 0x4000"
START="[cellPad] physical input port 0 buttons=0x0008 lx=128 ly=128 rx=128 ry=128 l2=0 r2=0"
ANALOG="[cellPad] physical input port 0 buttons=0x0000 lx=255 ly=128 rx=128 ry=128 l2=0 r2=0"

class HistoryTests(unittest.TestCase):
    def test_exact(self):
        events=[{"t":30,"detail":CROSS},{"t":36.5,"detail":ANCHOR},{"t":61,"detail":CROSS},{"t":68,"detail":CROSS}]
        self.assertEqual(history.recover(history.exact_events({"events":events})),[
            {"offset_s":24.5,"button":"cross"},{"offset_s":31.5,"button":"cross"}])

    def test_bracketed_physical(self):
        lines=["[RSX FPS] display=10 guest=10",ANCHOR,"[RSX FPS] display=11 guest=11",
               "[RSX FPS] display=12 guest=12",START,"[RSX FPS] display=13 guest=13",
               CROSS,"[RSX FPS] display=14 guest=14",ANALOG,"[RSX FPS] display=15 guest=15"]
        samples=[{"t":t,"display":i,"guest":i} for t,i in zip([36,37,59,60,61,62],range(10,16))]
        self.assertEqual(history.recover(history.bracket_events(lines,samples)),[
            {"offset_s":23.0,"button":"start"},{"offset_s":24.0,"button":"cross"}])
        samples[0]["display"]=99
        with self.assertRaises(ValueError):
            history.bracket_events(lines,samples)

    def test_no_menu_or_uncertain_time(self):
        with self.assertRaises(ValueError):
            history.recover([(30,30,CROSS),(36,36,ANCHOR)])
        with self.assertRaises(ValueError):
            history.recover([(36,37,ANCHOR),(60,66,CROSS)])
