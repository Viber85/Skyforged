"""Allocator trace source-overlay tests; no game code required."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import allocator_trace as p

class AllocatorTraceTests(unittest.TestCase):
    def test_scopes_and_loop_labels(self):
        src=("void func_00A77B74(ppu_context* ctx) {\n"
             "    PPU_MM_SNAP\n    return;\n}\n"
             "void func_00A7F3F8(ppu_context* ctx) {\n"
             "    PPU_MM_SNAP\nloc_00A7F494:\n    goto loc_00A7F494;\n}\n")
        out,hits,labels=p.transform(src)
        self.assertEqual(hits,["00A77B74","00A7F3F8"])
        self.assertEqual(labels,["00A7F494"])
        self.assertIn("sky_alloc_scope.loop(0,0x00A7F494u)",out)
        self.assertEqual(out.count('#include "sky_allocator_trace.hpp"'),1)
        self.assertIn("goto loc_00A7F494;",out)
        self.assertEqual(out.count("PPU_MM_SNAP"),2)
    def test_missing_loop_fails_closed(self):
        with self.assertRaises(ValueError):
            p.transform("void func_00A7F3F8(ppu_context* ctx) {\n    return;\n}\n")
    def test_unrelated_source_unchanged(self):
        src="void func_00000000(ppu_context* ctx) {\n    return;\n}\n"
        self.assertEqual(p.transform(src),(src,[],[]))
if __name__=="__main__":
    unittest.main()
