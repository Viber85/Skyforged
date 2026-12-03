import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import benchmark_checkpoint as cp

class CheckpointTests(unittest.TestCase):
    def fixture(self,root):
        boot=root/"boot-source"
        save=boot/"gamedata"/cp.REL/"BCES00078-GAMEAUTOSAVE"
        save.mkdir(parents=True)
        (save/"PARAM.SFO").write_bytes(b"fixture")
        (save/"DATA").write_bytes(b"initial")
        (boot/"session_status.json").write_text(json.dumps({"boot_id":boot.name,"state":"exited","forced_kill":False}))
        return boot,save

    def test_isolated_copies(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            boot,save=self.fixture(root)
            self.assertEqual(cp.candidates(root),[boot.name])
            meta=cp.pin(root,boot.name)
            for name in ("boot-a","boot-b"):
                out=root/name
                out.mkdir()
                proof=cp.prepare(root,out,meta["id"])
                self.assertTrue(proof["initial_hash_verified"])
                copy=out/"gamedata"/cp.REL/save.name/"DATA"
                self.assertEqual(copy.read_bytes(),b"initial")
                copy.write_bytes(b"changed")
            self.assertEqual((save/"DATA").read_bytes(),b"initial")
            self.assertEqual(cp.current(root)["id"],meta["id"])
    def test_reject_unsafe_and_corrupt(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            boot,save=self.fixture(root)
            (save/"link").symlink_to(save/"DATA")
            with self.assertRaises(ValueError):cp.pin(root,boot.name)
            (save/"link").unlink()
            meta=cp.pin(root,boot.name)
            (root/"benchmark_checkpoint"/meta["id"]/"savedata"/save.name/"DATA").write_bytes(b"corrupt")
            with self.assertRaises(ValueError):cp.prepare(root,root/"boot-a",meta["id"])
            with self.assertRaises(ValueError):cp.pin(root,"../escape")
