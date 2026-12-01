import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from native_profile import NativeProfile

class NativeProfileTests(unittest.TestCase):
    def test_missing_perf_is_nonfatal(self):
        with tempfile.TemporaryDirectory() as folder, patch("native_profile.shutil.which",return_value=None):
            p=NativeProfile(123,folder)
            self.assertEqual(p.finish()["status"],"unavailable")
            self.assertFalse(list(Path(folder).iterdir()))
