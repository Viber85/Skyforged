import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import updater


class UpdaterTests(unittest.TestCase):
    def test_numeric_versions(self):
        self.assertGreater(updater.version_tuple("0.0.10"), updater.version_tuple("0.0.9"))
        with self.assertRaises(ValueError):
            updater.version_tuple("latest")

    def test_never_targets_local(self):
        for path in ("local/venv/file.py", "../tools/launcher.py", ".git/config", "/tools/a.py"):
            self.assertFalse(updater.allowed(path))
        self.assertTrue(updater.allowed("tools/launcher.py"))

    def test_archive_rejects_traversal_and_local(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            for name in ("repo/../oops.py", "repo/local/test.py"):
                archive = base / "bad.zip"
                with zipfile.ZipFile(archive, "w") as z:
                    z.writestr(name, "bad")
                with self.assertRaises(ValueError):
                    updater.extract(archive, base / "stage")

    def test_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "tools").symlink_to(base)
            with self.assertRaises(ValueError):
                updater.safe_target(base, "tools/launcher.py")

    def test_install_rolls_back_on_failed_smoke_check(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "tools").mkdir()
            (root / "local").mkdir()
            (root / "local/keep.txt").write_text("keep")
            (root / "tools/launcher.py").write_text("old")
            (root / "version.json").write_text('{"version":"0.0.9","impact":"launcher"}')
            info = dict(installed="0.0.9",latest="0.0.10",available=True,commit="a"*40,impact="launcher")
            def download(args, output=None):
                with zipfile.ZipFile(output, "w") as z:
                    for rel in updater.REQUIRED:
                        body = '{"version":"0.0.10","impact":"launcher"}' if rel == "version.json" else "# new"
                        z.writestr("repo/" + rel, body)
            with patch.object(updater,"check",return_value=info), patch.object(updater,"gh",side_effect=download), patch.object(updater.subprocess,"run",side_effect=[None,RuntimeError("bad smoke")]):
                with self.assertRaises(RuntimeError):
                    updater.install(root, expected=info["commit"])
            self.assertEqual((root / "tools/launcher.py").read_text(),"old")
            self.assertEqual((root / "local/keep.txt").read_text(),"keep")
            self.assertEqual(updater.installed(root)["version"],"0.0.9")
