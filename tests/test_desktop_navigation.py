"""Verify the monitor cannot displace navigation and footer in a small window."""
import os
import sys
import unittest
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
try:
    from PySide6.QtWidgets import QApplication
    from desktop import Window
except ModuleNotFoundError as e:
    if e.name!="PySide6": raise
    QApplication=None

@unittest.skipIf(QApplication is None,"Qt not installed")
class DesktopNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_build_navigation_and_completion(self):
        class FakeWindow(Window):
            payload=dict(busy=False,action="",result="Idle")
            def request(self,route,data=None):
                return self.payload
            def post(self,action,**kw):
                return {}
        w=FakeWindow("http://localhost/","test")
        w.timer.stop()
        try:
            w.resize(720,520)
            w.show()
            w.payload=dict(busy=True,action="optimized-build",result="Running",elapsed=90,
                build_live=dict(stage="Compiling",active=[dict(source="/tmp/generated/file_%d.cpp"%i,mode="compile",seconds=i) for i in range(12)],
                                phases=[dict(name="A very long phase "+str(i),seconds=i) for i in range(12)]))
            w.refresh(); self.app.processEvents()
            self.assertEqual(w.nav.currentItem().text(),"Build")
            self.assertTrue(w.stack.isVisible())
            self.assertTrue(w.build_panel.isVisible())
            self.assertTrue(w.cancel.isEnabled())
            self.assertTrue(w.cancel.isVisible())
            self.assertTrue(w.rect().contains(w.cancel.mapTo(w,w.cancel.rect().bottomRight())))
            w.log_toggle.setChecked(True)
            self.app.processEvents()
            self.assertTrue(w.rect().contains(w.cancel.mapTo(w,w.cancel.rect().bottomRight())))
            w.nav.setCurrentRow(list(w.pages).index("Controllers"))
            w.refresh(); self.app.processEvents()
            self.assertEqual(w.nav.currentItem().text(),"Controllers")
            self.assertTrue(w.stack.isVisible())
            self.assertFalse(w.build_panel.isVisible())
            for result in ("Completed","Failed","Cancelled"):
                w.payload=dict(w.payload,busy=False,result=result)
                w.refresh(); self.app.processEvents()
                self.assertTrue(w.stack.isVisible())
                self.assertFalse(w.cancel.isEnabled())
                self.assertIn(result,w.build_summary.text())
                self.assertTrue(next(btn for btn,a in w.actions if a=="optimized-build").isEnabled())
            w.nav.setCurrentRow(list(w.pages).index("Build"))
            self.app.processEvents()
            self.assertEqual(w.build_panel.table.rowCount(),0)
        finally:
            w.state={"busy":False}
            w.close()

if __name__=="__main__":
    unittest.main()
