"""Reference accounting regression, including the actual C query body."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import memory_accounting_patch as p

class MemoryAccountingTests(unittest.TestCase):
    def test_reference_budget(self):
        self.assertEqual(p.TOTAL-p.BOOT_RESERVED,0x0BD20000)
        used=p.BOOT_RESERVED+0x100000
        self.assertEqual(p.TOTAL-used,0x0BC20000)
        container=0x400000
        total=p.TOTAL-container
        avail=p.TOTAL-used-container
        self.assertEqual((total,avail),(0x0CD00000,0x0B820000))
        requested=(0x0D000000-(total-avail+0x700000)) & ~0xFFFFF
        self.assertEqual(requested,0x0B400000)
        self.assertEqual(avail-requested,0x420000)
    @unittest.skipUnless(shutil.which("cc"),"requires C compiler")
    def test_query_c_body(self):
        preamble=r'''
#include <stdint.h>
#include <stdio.h>
#include <assert.h>
#define SYS_MEM_USER_TOTAL 0x0D100000u
#define SYS_MEMORY_CONTAINER_MAX 16
#define CELL_OK 0
static uint32_t s_total_allocated;
static struct { int active; uint32_t total_size; } g_sys_mem_containers[16];
static unsigned locked;
static uint32_t words[2];
static void bump_lock(void) { assert(!locked); locked=1; }
static void bump_unlock(void) { assert(locked); locked=0; }
static void write_be32(uint32_t addr,uint32_t value) {
    assert(!locked && (addr==4 || addr==8));
    words[(addr-4)/4]=value;
}
static int query(uint32_t out_addr) {
'''
        body=r'''
}
static void check(uint32_t total,uint32_t avail) {
    assert(query(4)==0 && !locked);
    assert(words[0]==total && words[1]==avail);
}
int main(void) {
    s_total_allocated=0x013E0000;
    check(0x0D100000,0x0BD20000);
    s_total_allocated+=0x100000;
    check(0x0D100000,0x0BC20000);
    g_sys_mem_containers[0].active=1;
    g_sys_mem_containers[0].total_size=0x400000;
    s_total_allocated+=0x400000;
    check(0x0CD00000,0x0B820000);
    s_total_allocated+=0x0B400000;
    check(0x0CD00000,0x420000);
    g_sys_mem_containers[0].active=0;
    s_total_allocated-=0x400000;
    check(0x0D100000,0x820000);
    return 0;
}
'''
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/"test.c").write_text(preamble+p.NEW_QUERY+body)
            subprocess.run(["cc","-std=c17","-Wall","-Wextra","-Werror",str(root/"test.c"),"-o",str(root/"test")],check=True,timeout=30)
            subprocess.run([str(root/"test")],check=True,timeout=5)

if __name__=="__main__":
    unittest.main()
