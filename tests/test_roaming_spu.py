"""Verify roaming overlay metadata and bounded resolver instrumentation."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import roaming_spu as p

class RoamingTests(unittest.TestCase):
    def test_regions(self):
        for image,ea,off,size,digest in p.REGIONS:
            self.assertEqual(ea-0x10000000+0xF60000,off)
            self.assertTrue(p.BASE<=p.ENTRIES[image]<p.BASE+size<=0x40000)
            self.assertEqual(len(bytes.fromhex(digest)),32)
        self.assertEqual({r[0] for r in p.REGIONS},{5,6})
    def test_resolver_patch(self):
        original=("    spu_ovl_dump(ctx, ea, lsa, ls, size);\n"
                  "        *state = match ? SPU_OVERLAY_VERIFIED : SPU_OVERLAY_REJECTED;\n"
                  "            if (!canon)\n"
                  "                return (spu_lifted_fn)spu_lookup_memoized(lsa, ctx->resident_code[slot].image_id);")
        updated=p.trace_residency(original)
        self.assertIn("spu_lookup_memoized(lsa, image)",updated)
        self.assertIn("[sky-roaming] verify",updated)
        self.assertIn("[sky-discovery-dma]",updated)
        self.assertIn("SKY_DISCOVERY_EA_RANGES",updated)
        self.assertIn("[sky-roaming] resolve",updated)
        self.assertIn("return fn;",updated)
        with self.assertRaises(ValueError):
            p.trace_residency("wrong revision")

if __name__=="__main__":
    unittest.main()
