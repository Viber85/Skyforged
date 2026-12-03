import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from runtime_registry import RUNTIMES, runtime_paths, available_runtimes

class RuntimeRegistryTests(unittest.TestCase):
    def test_available_linked_archives_only(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.assertEqual([x["key"] for x in available_runtimes(root)],["optimized"])
            status, binary=runtime_paths(root,"optimized-pre-inflight")
            self.assertEqual(status.name,"optimized_pre_inflight_status.json")
            self.assertEqual(binary.name,"MyGameRecomp.pre-inflight")
            binary.parent.mkdir()
            binary.touch()
            binary.chmod(0o700)
            status.write_text(json.dumps({"linked":True}))
            self.assertEqual([x["key"] for x in available_runtimes(root)],["optimized","optimized-pre-inflight"])
            status.write_text(json.dumps({"linked":False}))
            self.assertEqual(len(available_runtimes(root)),1)
            with self.assertRaises(ValueError):
                runtime_paths(root,"../bad")
    def test_legacy_mapping(self):
        root=Path("/example")
        s,b=runtime_paths(root,"optimized-pre-boundary")
        self.assertEqual(s.name,"optimized_pre_code_boundary_status.json")
        self.assertEqual(b.name,"MyGameRecomp.pre-code-boundary")
