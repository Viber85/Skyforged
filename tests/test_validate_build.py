import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import validate_build


class ValidationTests(unittest.TestCase):
    def test_marker_scan(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            generated = root / "generated"
            generated.mkdir()
            (generated / "ppu_recomp.h").write_text("")
            (generated / "ppu_recomp_000.cpp").write_text("/* TODO: test */;\n/* unsupported SPR */;\n")
            (root / "ppu_lift.log").write_text("WARNING: missing continuation\n")
            result = validate_build.validate(root)
            self.assertEqual(result["chunks"], 1)
            self.assertEqual(result["marker_counts"]["todo_instruction"], 1)
            self.assertEqual(result["marker_counts"]["unsupported_spr"], 1)
            self.assertEqual(len(result["warnings"]), 1)
            self.assertFalse(result["native_execution_verified"])

    def test_missing_source(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                validate_build.sources(Path(d))
