"""Qt build monitor smoke test; standard CI skips if Qt is unavailable."""
import os,sys,unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
try:
    from PySide6.QtWidgets import QApplication
    from desktop_build_monitor import BuildPanel,duration
except ModuleNotFoundError as e:
    if e.name!="PySide6":raise
    QApplication=None
@unittest.skipIf(QApplication is None,"Qt not installed")
class BuildPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def test_real_telemetry_and_stopped_state(self):
        p=BuildPanel()
        m=dict(stage="PPU / SPU and link",elapsed=73,stage_seconds=61,cpu_percent=63.5,
            available_mib=8192,total_mib=32768,requested_jobs=8,completed=16,failed=0,
            queued=3,ccache=True,active=[dict(source="/tmp/generated/ppu_recomp_001.cpp",heavy=True,mode="compile",seconds=30)])
        s=dict(action="optimized-build",busy=True,build_live=m)
        p.update_state(s)
        self.assertFalse(p.isHidden())
        self.assertEqual(p.elapsed.text(),"01:13")
        self.assertEqual(p.jobs.text(),"1 / 8")
        self.assertEqual(p.ram_bar.value(),25)
        self.assertEqual(p.table.rowCount(),1)
        self.assertIn("16 successful",p.count.text())
        p.update_state(dict(s,busy=False,result="Cancelled"))
        self.assertEqual(p.table.rowCount(),0)
        self.assertIn("Cancelled",p.stage.text())
        p.update_state(dict(action="boot-assets"))
        self.assertTrue(p.isHidden())
        p.show()
        self.app.processEvents()
        p.grab()
        p.close()
