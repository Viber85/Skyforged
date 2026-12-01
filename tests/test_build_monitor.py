"""Build monitor regression: CMake wrapper and no-op incremental build."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import build_monitor as m

class BuildMonitorTests(unittest.TestCase):
    def test_admission(self):
        pid=os.getpid()
        with patch.object(m,"rss_tree",return_value=0):
            self.assertTrue(m.admit(False,[],None))
            self.assertFalse(m.admit(False,[{"heavy":False,"pid":pid}]*2,None))
            self.assertFalse(m.admit(True,[{"heavy":True,"pid":pid}]*4,32*1024*m.MIB))
            self.assertFalse(m.admit(True,[{"heavy":True,"pid":pid}],6*1024*m.MIB))
            self.assertTrue(m.admit(False,[{"heavy":False,"pid":pid}],16*1024*m.MIB))
    @unittest.skipUnless(shutil.which("cmake") and shutil.which("cc") and shutil.which("c++"),"requires CMake and compilers")
    def test_incremental(self):
        with tempfile.TemporaryDirectory(prefix="sky build test ") as temp:
            root=Path(temp)
            src=root/"src"; src.mkdir()
            build=root/"build"
            run=root/"run"; run.mkdir()
            (src/"CMakeLists.txt").write_text("cmake_minimum_required(VERSION 3.21)\nproject(SkyTest LANGUAGES C CXX)\nadd_library(sdk STATIC a.c b.c)\nadd_executable(MyGameRecomp main.cpp c.c)\ntarget_link_libraries(MyGameRecomp PRIVATE sdk)\n")
            for name in "abc":
                (src/(name+".c")).write_text("int "+name+"(void) {return 1;}\n")
            (src/"main.cpp").write_text("int main(){return 0;}\n")
            wrapper=str(Path(m.__file__).resolve())
            opts=[f"-DCMAKE_{lang}_{kind.upper()}_LAUNCHER={sys.executable};{wrapper};"+("compile" if kind=="compiler" else "link")
                  for lang in ("C","CXX") for kind in ("compiler","linker")]
            for i in range(2):
                monitor=m.BuildMonitor(run,4)
                result="failed"
                try:
                    subprocess.run(["cmake","-S",str(src),"-B",str(build),"-G","Unix Makefiles",*opts],check=True,timeout=60)
                    for target in ("sdk","MyGameRecomp"):
                        subprocess.run(["cmake","--build",str(build),"--parallel","4","--target",target],check=True,timeout=60)
                    rows=m.records(monitor.directory)
                    self.assertEqual(sum(r["mode"]=="compile" and r["state"]=="completed" for r in rows),4 if i==0 else 0)
                    self.assertEqual(sum(r["mode"]=="link" and r["state"]=="completed" for r in rows),1 if i==0 else 0)
                    result="completed"
                finally:
                    monitor.finish(result)
                data=json.loads((run/"build_live.json").read_text())
                self.assertEqual(data["result"],"completed")
                self.assertEqual(data["completed"],4 if i==0 else 0)
                subprocess.run([str(build/"MyGameRecomp")],check=True,timeout=10)
if __name__=="__main__":
    unittest.main()
