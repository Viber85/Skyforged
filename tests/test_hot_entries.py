import sys, unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from roaming_spu import matching_entries
class HotEntries(unittest.TestCase):
    def test_exact_word(self):
        self.assertEqual(matching_entries(bytes.fromhex("04002803"),0x49C0),[0x49C0])
        self.assertEqual(matching_entries(bytes.fromhex("04002802"),0x49C0),[])
    def test_short(self):
        self.assertEqual(matching_entries(b"\x04\x00",0x49C0),[])
