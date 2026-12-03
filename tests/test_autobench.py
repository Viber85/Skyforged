import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import autobench as bench

class AutoBenchTests(unittest.TestCase):
    def fixture(self, path, arm="control", timed=True):
        status = {"boot_id":path.name, "diagnostics_mode":bench.MODES[arm][2:],
                  "runtime_variant":"optimized", "rsx_inflight":{"enabled":False,"submitted":0,"waits":0,"pending":0,"final":False,"wait_us":0},"shutdown_reason":"time_limit" if timed else "exit",
                  "timed_out":timed,"swapchain":"1280x720","elapsed_seconds":180,"milestones":["Guest PPU entry running"]}
        profile = {"status":"observed","vertex_fast":None,
                   "stages":[{"stage":"vertex_prepare","mean_cpu_us":10 if arm=="control" else 8},
                             {"stage":"fence_wait","calls":1800,"mean_wall_us":25}]}
        values = {"boot_status.json":status,
                  "fps_samples.json":{"boot_id":path.name,"samples":[{"t":99,"display":99},{"t":101,"display":20},{"t":110,"display":30},{"t":120,"display":99}]},
                  "rsx_performance_report.json":profile,
                  "frame_timeline_report.json":{"status":"completed","dropped":0,"guest_flips":{"median_interval_ms":33}}}
        for name,value in values.items():
            (path/name).write_text(json.dumps(value))

    def test_comparison(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            self.fixture(folder)
            a=bench.collect(folder,180,"control",0)
            self.fixture(folder,"candidate")
            b=bench.collect(folder,180,"candidate",0)
            self.assertTrue(a["complete"])
            self.assertTrue(b["complete"])
            self.assertEqual(a["metrics"]["host_fps_sample_median_100_120s"],25)
            self.assertEqual(bench.comparison([a,b])["vertex_prepare_mean_cpu_us"]["delta_percent"],-20)
            b["trace_dropped"]=1
            self.assertIsNone(bench.comparison([a,b])["guest_flip_median_ms"]["candidate"])
            self.fixture(folder,"candidate",False)
            self.assertFalse(bench.collect(folder,180,"candidate",0)["complete"])

    def test_inflight_is_rejected_for_aa(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            self.fixture(folder,"candidate")
            self.assertEqual(bench.MODES["control"],bench.MODES["candidate"])
            status=json.loads((folder/"boot_status.json").read_text())
            status["rsx_inflight"].update(enabled=True,submitted=12,waits=12,final=True)
            (folder/"boot_status.json").write_text(json.dumps(status))
            self.assertFalse(bench.collect(folder,180,"candidate",0)["complete"])

    def test_archive_excludes_save_and_fmv_is_only_hint(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)/"boot-one"
            folder.mkdir()
            (folder/"boot.log").write_text("[sys_fs] open OK: /assets/chapter1/c1_00_01_intro.bik\n")
            (folder/"USERDATA.DAT").write_bytes(b"private")
            self.assertEqual(bench.fmv_events(folder),["c1_00_01_intro.bik"])
            path=Path(d)/bench.archive_boot(Path(d),folder)
            import zipfile
            with zipfile.ZipFile(path) as z:
                self.assertEqual(z.namelist(),["boot-one/boot.log"])

    def test_missing_display(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            self.fixture(folder)
            (folder/"fps_samples.json").write_text(json.dumps({"boot_id":folder.name,"samples":[]}))
            result=bench.collect(folder,180,"control",0)
            self.assertFalse(result["complete"])
            self.assertFalse(result["display_observed"])

    def test_stale(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            self.fixture(folder)
            (folder/"fps_samples.json").write_text('{"boot_id":"stale"}')
            with self.assertRaises(ValueError):
                bench.collect(folder,180,"control",0)

if __name__ == "__main__":
    unittest.main()
