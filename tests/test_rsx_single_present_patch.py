import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import rsx_single_present_patch as single

class SinglePresentTests(unittest.TestCase):
    def test_counters(self):
        self.assertFalse(single.summarize([])["observed"])
        self.assertEqual(single.summarize(["[sky-host-single] pending=128 counter=0 skipped=0 ambiguous=0"]),
                         {"observed":True,"pending":128,"counter":0,"skipped":0,"ambiguous":0})

    @unittest.skipUnless(shutil.which("cc") and shutil.which("c++"),"native compilers unavailable")
    def test_compiled_generation_and_host_logic(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)
            (p/"state.c").write_text(
                "#include <stdint.h>\n#include <stdlib.h>\n#include <string.h>\ntypedef uint32_t u32;\n"+
                single.STATE+"\nvoid test_publish(int pending) { sky_publish_flip(pending); }\n")
            (p/"host.cpp").write_text(r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <cassert>
extern "C" void test_publish(int);
static unsigned presented=0, boot_presents=0;
static bool publish_during_present=false;
static int cellGcm_take_flip_pending() { return 1; }
static void present_guest_frame() {
    ++presented;
    if (publish_during_present) {
        publish_during_present=false;
        test_publish(1);
    }
}
static void rsx_backend_present() { ++boot_presents; }
'''+single.HELPER+r'''
int main() {
    SkyHostPresent host;
    host.counter_present();
    assert(boot_presents==1 && presented==0);
    test_publish(1);
    host.counter_present(); // after FIFO drain, pending and count coalesce
    assert(host.last==1 && presented==1 && host.pending==1 && host.counter==0);
    host.pending_present();
    assert(presented==1);
    test_publish(1);
    host.last=2; // count path has already accounted for this pending ID
    host.pending_present();
    assert(presented==1 && host.skipped==1);
    test_publish(1);
    publish_during_present=true;
    host.pending_present();
    assert(host.last==3 && sky_host_flip_count()==4 && presented==2);
    host.pending_present();
    assert(host.last==4 && presented==3);
    test_publish(0); // prepare-only flip remains eligible via counter
    host.counter_present();
    assert(host.last==5 && host.counter==1 && presented==4);
    test_publish(1);
    test_publish(0); // pending ID differs from latest count: conservative
    host.counter_present();
    assert(host.last==7 && host.ambiguous==1 && presented==6);
    host.counter_present();
    assert(presented==6);
    return 0;
}
''')
            subprocess.run(["cc","-std=gnu17","-c","state.c","-o","state.o"],cwd=p,check=True)
            subprocess.run(["c++","-std=c++17","host.cpp","state.o","-o","host"],cwd=p,check=True)
            subprocess.run([str(p/"host")],cwd=p,check=True)

    def test_pinned_sources_when_available(self):
        root=Path(__file__).resolve().parents[1]/"local/ps3recomp"
        if not (root/single.MAIN).is_file():
            self.skipTest("pinned SDK checkout unavailable")
        main=single.transform_main((root/single.MAIN).read_text())
        self.assertEqual(single.transform_main(main),main)
        self.assertEqual(main.count("sky_host.pending_present();"),2)
        self.assertEqual(main.count("sky_host.counter_present();"),1)
        gcm=single.transform_gcm((root/single.GCM).read_text())
        self.assertEqual(gcm.count("if (sky_single_host_enabled()) sky_publish_flip(1);"),2)
        self.assertEqual(gcm.count("if (sky_single_host_enabled()) sky_publish_flip(0);"),1)
