import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import export_diagnostics as e

class BundleTests(unittest.TestCase):
    def test_latest_incomplete_does_not_export_stale_status(self):
        with tempfile.TemporaryDirectory() as d:
            run=Path(d)
            old=run/"boot-20261130-100000-aaaaaa"
            new=run/"boot-20261130-110000-bbbbbb"
            for p in (old,new):
                p.mkdir()
                (p/"boot.log").write_text(p.name)
            (old/"boot_status.json").write_text(json.dumps({"boot_id":old.name}))
            (run/"boot_status.json").write_text(json.dumps({"boot_id":old.name}))
            (new/"policy.bin").write_bytes(b"not diagnostic")
            with patch.object(e,"completed_run",return_value=run):
                e.export(run)
            report=json.loads((run/"skyforged_diagnostics.json").read_text())
            self.assertEqual(report["latest_boot_id"],new.name)
            self.assertFalse(report["latest_boot_finalized"])
            self.assertNotIn("boot_status.json",report["reports"])
            with zipfile.ZipFile(run/"skyforged_latest_boot.zip") as z:
                self.assertEqual(set(z.namelist()),{"skyforged_diagnostics.json","bundle_manifest.json",new.name+"/boot.log"})
                self.assertFalse(json.loads(z.read("bundle_manifest.json"))["finalized"])
            (new/"boot_status.json").write_text(json.dumps({"boot_id":new.name,"optimization":"O1"}))
            with patch.object(e,"completed_run",return_value=run):
                e.export(run)
            report=json.loads((run/"skyforged_diagnostics.json").read_text())
            self.assertTrue(report["latest_boot_finalized"])
            self.assertEqual(report["reports"]["boot_status.json"]["boot_id"],new.name)

if __name__=="__main__":
    unittest.main()
