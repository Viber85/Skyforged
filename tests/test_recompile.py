import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from tools import recompile


class IntegrationTests(unittest.TestCase):
    def test_reject_unknown_elf(self):
        with tempfile.TemporaryDirectory() as d:
            elf = Path(d) / "EBOOT.elf"
            elf.write_bytes(b"not the game")
            with self.assertRaisesRegex(ValueError, "Unsupported ELF"):
                recompile.verify(elf, Path(d))

    def test_reject_output_outside_local(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with self.assertRaisesRegex(ValueError, "Output must"):
                recompile.run_pipeline(root / "EBOOT.elf", root, root / "output", 2)

    def test_stage_error(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            with patch.object(recompile.subprocess, "run") as mock:
                mock.return_value.returncode = 2
                with self.assertRaisesRegex(RuntimeError, "loader exited"):
                    recompile.run_stage(path, path, "loader", "ppu_loader.py", [])
            self.assertTrue((path / "loader.log").exists())
