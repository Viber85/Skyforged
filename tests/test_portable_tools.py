import os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import portable_tools as p

class PortableToolTests(unittest.TestCase):
    def test_prefixed_driver_and_no_host_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            b=Path(d)/"bin"; b.mkdir()
            cxx=b/"x86_64-conda-linux-gnu-clang++"
            cxx.write_text("#!/bin/sh\nexit 0\n"); cxx.chmod(0o755)
            with patch.dict(os.environ,{"SKYFORGED_PAYLOAD":"test","CONDA_PREFIX":d}), patch("shutil.which",return_value="/host/clang"):
                self.assertEqual(p.find_tool("clang++"),str(cxx))
                self.assertIsNone(p.find_tool("clang"))
                with self.assertRaisesRegex(RuntimeError,"cmake, clang"):
                    p.runtime_tools()
    def test_regular_path(self):
        with patch.dict(os.environ,{},clear=True),patch("shutil.which",return_value="/usr/bin/clang++"):
            self.assertEqual(p.find_tool("clang++"),"/usr/bin/clang++")
