import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from cpu_probe import parse_stat

class CPUProbeTests(unittest.TestCase):
    def test_parse_stat(self):
        fields=["S"]+["0"]*19
        fields[11]="20"
        fields[12]="7"
        fields[19]="999"
        row=parse_stat("42 (worker ) test) "+" ".join(fields))
        self.assertEqual(row,{"name":"worker ) test","state":"S","ticks":27,"start":999})
    def test_short(self):
        with self.assertRaises(ValueError):
            parse_stat("42 (worker) R")
