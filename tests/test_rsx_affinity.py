import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import rsx_affinity_patch as affinity
import rsx_single_present_patch as single

class AffinityTests(unittest.TestCase):
    def test_selection_and_log(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for cpu,freq in ((2,3000),(5,5000),(7,5000),(9,6000)):
                p=root/f"cpu{cpu}/cpufreq"
                p.mkdir(parents=True)
                (p/"cpuinfo_max_freq").write_text(str(freq))
            self.assertEqual(affinity.choose_cpu({2,5,7},root),5)
            self.assertEqual(affinity.choose_cpu({3,4},root),3)
            with self.assertRaises(ValueError):
                affinity.choose_cpu({2},root)
        self.assertEqual(affinity.summarize(["[sky-affinity] cpu=5 before=8 verified=1 errno=0"]),
                         dict(cpu=5,before=8,verified=True,errno=0))
        self.assertFalse(affinity.summarize(["[sky-affinity] cpu=5 before=8 verified=0 errno=22"])["verified"])

    def test_pinned_source_overlay(self):
        source=Path(__file__).resolve().parents[1]/"local/ps3recomp/templates/project/main.cpp"
        if not source.exists():
            self.skipTest("Pinned source not checked out")
        original=single.transform_main(source.read_text())
        patched=affinity.transform(original)
        self.assertEqual(affinity.transform(patched),patched)
        self.assertEqual(patched.count("if (rsx_ok) sky_rsx_affinity();"),1)
        self.assertLess(patched.index("int rsx_ok ="),patched.index("if (rsx_ok) sky_rsx_affinity();"))

    @unittest.skipUnless(sys.platform=="linux","Linux only")
    def test_native_thread_mask(self):
        allowed=os.sched_getaffinity(0)
        if len(allowed)<2:
            self.skipTest("Need at least two allowed CPUs")
        cpu=min(allowed)
        with tempfile.TemporaryDirectory() as directory:
            src=Path(directory)/"affinity.cpp"
            exe=src.with_suffix("")
            src.write_text('#include <cstdio>\n#include <cstdlib>\n#include <thread>\n'+affinity.HELPER+r'''
int main() {
    cpu_set_t before, after;
    CPU_ZERO(&before); CPU_ZERO(&after);
    if (sched_getaffinity(0,sizeof(before),&before)) return 1;
    std::thread worker(sky_rsx_affinity);
    worker.join();
    if (sched_getaffinity(0,sizeof(after),&after)) return 2;
    return CPU_EQUAL(&before,&after)?0:3;
}
''')
            subprocess.run(["c++","-std=c++17","-pthread",str(src),"-o",str(exe)],check=True)
            env=dict(os.environ,SKY_RSX_AFFINITY_CPU=str(cpu))
            result=subprocess.run([str(exe)],env=env,capture_output=True,text=True,check=True)
            self.assertTrue(affinity.summarize(result.stderr.splitlines())["verified"])
            env.pop(affinity.ENV)
            result=subprocess.run([str(exe)],env=env,capture_output=True,text=True,check=True)
            self.assertEqual(result.stderr,"")
