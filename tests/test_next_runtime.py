import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import next_runtime

class NextRuntimeTests(unittest.TestCase):
    def test_route_template(self):
        src='#if defined(_WIN32)\nextern "C" int  rsx_d3d12_backend_init(uint32_t w, uint32_t h, const char* title);\n#endif\n    unsigned  last_flip = 0;'
        src='#include <stdint.h>\n'+src+'\n    vm_base = (uint8_t*)calloc(1, 0xE0000000u);'
        patched=next_runtime.route_template(src)
        self.assertIn('MAP_ANONYMOUS',patched)
        self.assertIn('0x100000000ull',patched)
        self.assertNotIn('calloc(1, 0xE0000000u)',patched)
        self.assertIn("rsxc_route_vk.backend_init",patched)
        self.assertIn("PS3RECOMP_RSX_HAL_VULKAN",patched)
        self.assertIn('#elif defined(_WIN32)',patched)
        self.assertIn('extern "C" int  rsx_d3d12_backend_init',patched)
        with self.assertRaises(ValueError):
            next_runtime.route_template("unexpected")
    def test_separate_sdk(self):
        self.assertEqual(next_runtime.NEXT.name,"ps3recomp-next")
        self.assertEqual(len(next_runtime.NEXT_PIN),40)
