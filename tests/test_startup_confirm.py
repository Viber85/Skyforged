import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
from startup_confirm import StartupConfirm

class StartupConfirmTests(unittest.TestCase):
    def test_bounded_retries_and_boundary(self):
        with tempfile.TemporaryDirectory() as d:
            pad=Path(d)/"pad.txt"
            pad.touch()
            test=StartupConfirm(pad)
            test.tick(28)
            self.assertEqual(pad.read_text(),"")
            test.observe_line("window swapchain 1280x720",29)
            test.tick(29)
            self.assertEqual(pad.read_text(),"0x4000 12\n")
            test.tick(35)
            self.assertEqual(test.report()["attempts_s"],[29])
            pad.write_text("")
            test.observe_line("[cellPad] PAD_FILE press 0x4000",35)
            test.tick(36)
            self.assertEqual(test.report()["attempts_s"],[29,36])
            pad.write_text("")
            test.observe_line("[cellSysutil] SysCacheMount: host cache dir ready",37)
            test.tick(42)
            self.assertEqual(pad.read_text(),"")
            self.assertEqual(test.report()["state"],"startup_boundary_observed")

    def test_deadline(self):
        with tempfile.TemporaryDirectory() as d:
            pad=Path(d)/"pad.txt"
            pad.touch()
            test=StartupConfirm(pad)
            test.observe_line("[RSX FPS] display=20 guest=20",56)
            test.tick(56)
            self.assertEqual(pad.read_text(),"")
            self.assertEqual(test.report()["state"],"startup_window_expired")

    def test_learn_and_replay(self):
        with tempfile.TemporaryDirectory() as d:
            pad=Path(d)/"pad.txt"
            pad.touch()
            now=[0.0]
            learn=StartupConfirm(pad,clock=lambda:now[0],learn_menu=True)
            now[0]=40
            learn.observe_line("DataCheckCreate2: funcStat returned result=0",40)
            now[0]=70
            learn.observe_line("[cellPad] PAD_FILE press 0x0008",70)
            now[0]=75
            learn.observe_line("[cellPad] PAD_FILE press 0x4000",75)
            sequence=learn.report()["menu_recorded"]
            self.assertEqual(sequence,[{"offset_s":30.0,"button":"start"},{"offset_s":35.0,"button":"cross"}])
            now[0]=100
            replay=StartupConfirm(pad,clock=lambda:now[0],menu_sequence=sequence)
            now[0]=145
            replay.observe_line("DataCheckCreate2: funcStat returned result=0",45)
            replay.tick(74)
            self.assertEqual(pad.read_text(),"")
            replay.tick(75)
            self.assertEqual(pad.read_text(),"0x0008 12\n")
            pad.write_text("")
            replay.observe_line("[cellPad] PAD_FILE press 0x0008",75)
            replay.tick(80)
            self.assertEqual(pad.read_text(),"0x4000 12\n")
            pad.write_text("")
            replay.observe_line("[cellPad] PAD_FILE press 0x4000",80)
            self.assertEqual(replay.report()["menu_admitted"],2)

    def test_long_capture_and_acknowledgements(self):
        with tempfile.TemporaryDirectory() as d:
            pad=Path(d)/"pad.txt"
            pad.touch()
            now=[0.0]
            learn=StartupConfirm(pad,clock=lambda:now[0],learn_menu=True)
            now[0]=36
            learn.observe_line("DataCheckCreate2: funcStat returned result=0",36)
            for i in range(60):
                now[0]=40+i*3.5
                learn.observe_line("[cellPad] PAD_FILE press 0x0008",now[0])
            sequence=learn.report()["menu_recorded"]
            self.assertEqual(len(sequence),60)
            self.assertGreater(sequence[-1]["offset_s"],150)
            self.assertEqual(learn.report()["recorded_start_presses"],60)
            now[0]=400
            replay=StartupConfirm(pad,clock=lambda:now[0],menu_sequence=sequence)
            now[0]=436
            replay.observe_line("DataCheckCreate2: funcStat returned result=0",36)
            for event in sequence:
                elapsed=36+event["offset_s"]
                replay.tick(elapsed)
                self.assertEqual(pad.read_text(),"0x0008 12\n")
                pad.write_text("")
                replay.observe_line("[cellPad] PAD_FILE press 0x0008",elapsed)
            self.assertEqual(replay.report()["menu_admitted"],60)
            self.assertEqual(replay.report()["replayed_start_presses"],60)
            self.assertFalse(replay.report()["menu_failed"])

    def test_full_boot_ignores_shutdown_presses(self):
        with tempfile.TemporaryDirectory() as d:
            pad=Path(d)/"pad.txt"
            pad.touch()
            now=[0.0]
            learn=StartupConfirm(pad,clock=lambda:now[0],learn_menu=True,full_boot=True)
            now[0]=298.0
            learn.observe_line("[cellPad] PAD_FILE press 0x0008",298.0)
            now[0]=300.2
            learn.observe_line("[cellPad] PAD_FILE press 0x8000",300.2)
            result=learn.report()
            self.assertFalse(result["recording_overflow"])
            self.assertEqual(result["ignored_shutdown_presses"],1)
            self.assertEqual(result["menu_recorded"],[{"offset_s":298.0,"button":"start"}])
            now[0]=299
            learn.observe_line("[cellPad] PAD_FILE press 0xffff",299)
            self.assertTrue(learn.report()["recording_overflow"])

    def test_dynamic_fmv_skip_separate_admission_and_stop(self):
        with tempfile.TemporaryDirectory() as d:
            pad=Path(d)/"pad.txt"
            pad.touch()
            now=[0.0]
            replay=StartupConfirm(pad,clock=lambda:now[0],full_boot=True,
                menu_sequence=[{"offset_s":10.0,"button":"cross"}])
            def observe(line,elapsed):
                now[0]=elapsed
                replay.observe_line(line,elapsed)
            observe("window swapchain 1280x720",0.1)
            observe("[sys_fs] open OK: /fmv/late.bik",1)
            replay.tick(3)
            self.assertEqual(pad.read_text(),"")
            observe('[SYS] sys_ppu_thread_create tid=33 name="Bink Audio Thread"',3)
            replay.tick(4)
            self.assertEqual(pad.read_text(),"")
            observe('[SYS] sys_ppu_thread_create tid=34 name="Bink IO Thread"',4)
            replay.tick(4.1)
            self.assertEqual(pad.read_text(),"0x0008 12\n")
            replay.tick(4.5)
            self.assertEqual(len(replay.report()["fmv_auto_skip"]["attempts"]),1)
            pad.write_text("")
            observe("[cellPad] PAD_FILE press 0x0008",4.6)
            self.assertEqual(replay.report()["menu_admitted"],0)
            self.assertEqual(replay.report()["fmv_auto_skip"]["admitted"],1)
            replay.tick(5.1)
            self.assertEqual(pad.read_text(),"")
            observe("[THREAD 33] -- thread finished",5.5)
            replay.tick(6.6)
            self.assertEqual(pad.read_text(),"")
            observe("[THREAD 34] -- thread finished",7)
            replay.tick(10)
            self.assertEqual(pad.read_text(),"0x4000 12\n")
            pad.write_text("")
            observe("[cellPad] PAD_FILE press 0x4000",10.1)
            self.assertEqual(replay.report()["menu_admitted"],1)
            self.assertFalse(replay.report()["menu_failed"])

    def test_fmv_does_not_inject_in_manual_recording(self):
        with tempfile.TemporaryDirectory() as d:
            pad=Path(d)/"pad.txt"
            pad.touch()
            learn=StartupConfirm(pad,learn_menu=True,full_boot=True)
            learn.observe_line("window swapchain 1280x720",1)
            learn.observe_line("[sys_fs] open OK: /fmv/movie.bik",2)
            learn.observe_line('[SYS] sys_ppu_thread_create tid=33 name="Bink Audio Thread"',2)
            learn.observe_line('[SYS] sys_ppu_thread_create tid=34 name="Bink IO Thread"',2)
            learn.tick(10)
            self.assertEqual(pad.read_text(),"")
            self.assertFalse(learn.report()["fmv_auto_skip"]["enabled"])
