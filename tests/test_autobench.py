import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import autobench as bench

class AutoBenchTests(unittest.TestCase):
    def test_all_experiment_flag_contracts(self):
        # Independent expected CLI flags and diagnostic mode names.
        cases = {
            "aa": ("color-retire", "color-retire", "color-retire"),
            "vertex-worker": ("color-retire", "vertex-worker", "vertex-worker"),
            "pipeline-memo": ("color-retire", "pipeline-memo", "pipeline-memo"),
            "descriptor-memo": ("color-retire", "descriptor-memo", "descriptor-memo"),
            "single-present": ("color-retire", "single-present", "single-present"),
            "single-pipeline": ("single-present", "single-present pipeline-memo", "single-pipeline"),
            "single-batch": ("single-present", "single-present batch-1024", "single-batch-1024"),
            "gpu-timestamp": ("single-present", "single-present gpu-timestamp", "gpu-timestamp"),
            "vertex-stage": ("single-present", "single-present vertex-stage", "vertex-stage"),
            "snorm-simd": ("single-present", "single-present snorm-simd", "snorm-simd"),
            "packed-simd": ("single-present snorm-simd", "single-present snorm-simd packed-simd", "packed-simd"),
            "remap-fast": ("single-present snorm-simd packed-simd", "single-present snorm-simd packed-simd remap-fast", "remap-fast"),
            "affinity": ("single-present snorm-simd packed-simd remap-fast", "single-present snorm-simd packed-simd remap-fast affinity", "affinity"),
            "vertex-reuse": ("single-present snorm-simd packed-simd remap-fast", "single-present snorm-simd packed-simd remap-fast vertex-reuse", "vertex-reuse"),
        }
        self.assertEqual(set(cases), set(bench.EXPERIMENTS))
        for experiment, (control, candidate, mode) in cases.items():
            for arm, flags, expected in (("control", control, control.split()[-1]),
                                         ("candidate", candidate, mode)):
                with self.subTest(experiment=experiment, arm=arm):
                    self.assertEqual(bench.arm_flags(experiment, arm),
                                     ["--rsx-" + flag + "-test" for flag in flags.split()])
                    self.assertEqual(bench.expected_mode(experiment, arm),
                                     "rsx-" + expected + "-test")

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

    def test_recover_shutdown_overflow(self):
        menu={"recording_schema":3,"boundary_s":0.0,"attempts_s":[],
              "menu_expected":0,"menu_failed":False,"recording_overflow":True,
              "menu_recorded":[{"offset_s":5.722,"button":"start"},
                               {"offset_s":298.245,"button":"triangle"}],
              "admissions":[{"t":5.722,"mask":"0x0008"},{"t":298.244,"mask":"0x1000"},
                            {"t":300.214,"mask":"0x8000"}]}
        recorded,late=bench.recover_shutdown_recording(menu)
        self.assertEqual(recorded,menu["menu_recorded"])
        self.assertEqual(late,1)
        menu["admissions"][1]["mask"]="0x4000"
        with self.assertRaises(ValueError):
            bench.recover_shutdown_recording(menu)
        menu["admissions"][1]["mask"]="0x1000"
        menu["admissions"][-1]["t"]=299.0
        with self.assertRaises(ValueError):
            bench.recover_shutdown_recording(menu)

    def test_restore_local_recording_and_preserve_existing(self):
        with tempfile.TemporaryDirectory() as d:
            run=Path(d)
            folder=run/"boot-source"
            folder.mkdir()
            self.fixture(folder)
            status=json.loads((folder/"boot_status.json").read_text())
            status.update(duration_limit=300,elapsed_seconds=303,requested_driver="x11",return_code=0,
                input={"startup_confirm":{"recording_schema":3,"boundary_s":0.0,"attempts_s":[],
                    "menu_expected":0,"menu_failed":False,"recording_overflow":True,
                    "menu_recorded":[{"offset_s":5.722,"button":"start"}],
                    "admissions":[{"t":5.722,"mask":"0x0008"},{"t":300.214,"mask":"0x8000"}]}})
            (folder/"boot_status.json").write_text(json.dumps(status))
            profile=run/"sequence.json"
            meta=run/"sequence_meta.json"
            self.assertFalse(bench.restore_full_boot(run,None,profile,meta,"wayland"))
            self.assertTrue(bench.restore_full_boot(run,None,profile,meta,"x11"))
            self.assertEqual(json.loads(profile.read_text()),[{"offset_s":5.722,"button":"start"}])
            self.assertEqual(json.loads(meta.read_text())["ignored_shutdown_presses"],1)
            self.assertFalse(bench.restore_full_boot(run,None,profile,meta,"x11"))

    def test_descriptor_experiment_requires_isolated_attempts(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            self.fixture(folder,"candidate")
            status=json.loads((folder/"boot_status.json").read_text())
            status.update(diagnostics_mode="rsx-descriptor-memo-test",
                descriptor_memo={"hits":0,"misses":12,"bypass":0})
            (folder/"boot_status.json").write_text(json.dumps(status))
            self.assertTrue(bench.collect(folder,180,"candidate",0,"descriptor-memo")["complete"])
            status["descriptor_memo"]["misses"]=0
            (folder/"boot_status.json").write_text(json.dumps(status))
            self.assertFalse(bench.collect(folder,180,"candidate",0,"descriptor-memo")["complete"])
            status["descriptor_memo"]["hits"]=5
            status["pipeline_memo"]={"hits":1,"misses":1}
            (folder/"boot_status.json").write_text(json.dumps(status))
            self.assertFalse(bench.collect(folder,180,"candidate",0,"descriptor-memo")["complete"])

    def test_single_present_requires_isolated_activity(self):
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            self.fixture(folder,"candidate")
            status=json.loads((folder/"boot_status.json").read_text())
            status.update(diagnostics_mode="rsx-single-present-test",
                single_present={"observed":True,"pending":128,"counter":0,"skipped":0,"ambiguous":0})
            (folder/"boot_status.json").write_text(json.dumps(status))
            self.assertTrue(bench.collect(folder,180,"candidate",0,"single-present")["complete"])
            status["single_present"]["pending"]=0
            (folder/"boot_status.json").write_text(json.dumps(status))
            self.assertFalse(bench.collect(folder,180,"candidate",0,"single-present")["complete"])
            status["single_present"]["counter"]=128
            status["descriptor_memo"]={"hits":1,"misses":1}
            (folder/"boot_status.json").write_text(json.dumps(status))
            self.assertFalse(bench.collect(folder,180,"candidate",0,"single-present")["complete"])

    def test_single_pipeline_isolated_baseline(self):
        self.assertEqual(bench.arm_flags("single-pipeline","control"),["--rsx-single-present-test"])
        self.assertEqual(bench.arm_flags("single-pipeline","candidate"),
                         ["--rsx-single-present-test","--rsx-pipeline-memo-test"])
        self.assertEqual(bench.arm_flags("aa","candidate"),[bench.MODES["candidate"]])
        self.assertEqual(bench.PRIMARY_METRIC,"guest_post_fmv_mean_fps")
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            for arm in ("control","candidate"):
                self.fixture(folder,arm)
                status=json.loads((folder/"boot_status.json").read_text())
                status.update(diagnostics_mode=bench.expected_mode("single-pipeline",arm),
                    single_present={"observed":True,"pending":128,"counter":0,"skipped":0,"ambiguous":0})
                if arm=="candidate":
                    status["pipeline_memo"]={"hits":128,"misses":16}
                (folder/"boot_status.json").write_text(json.dumps(status))
                self.assertTrue(bench.collect(folder,180,arm,0,"single-pipeline")["complete"])
                status["single_present"]["observed"]=False
                (folder/"boot_status.json").write_text(json.dumps(status))
                self.assertFalse(bench.collect(folder,180,arm,0,"single-pipeline")["complete"])
                status["single_present"]["observed"]=True
                status["pipeline_memo"]={"hits":0,"misses":16} if arm=="candidate" else {"hits":1,"misses":1}
                (folder/"boot_status.json").write_text(json.dumps(status))
                self.assertFalse(bench.collect(folder,180,arm,0,"single-pipeline")["complete"])

    def test_single_batch_isolated_and_observed_limit(self):
        import rsx_batch_test as batch_test
        env={}
        kwargs=dict(enabled=True,max_draws=1024,flush_profile=True,color_init=True,color_retire=True)
        with self.assertRaises(ValueError):
            batch_test.configure(env,**kwargs)
        batch_test.configure(env,single_present_batch=True,**kwargs)
        self.assertEqual(env["VK_DRAW_BATCH_MAX"],"1024")
        self.assertEqual(env["SKY_VK_RETIRE_COLOR"],"1")
        with self.assertRaises(ValueError):
            batch_test.configure(env,single_present_batch=True,**dict(kwargs,max_draws=2048))
        with self.assertRaises(ValueError):
            batch_test.configure(env,single_present_batch=True,**dict(kwargs,direct=True))
        self.assertEqual(bench.arm_flags("single-batch","control"),["--rsx-single-present-test"])
        self.assertEqual(bench.arm_flags("single-batch","candidate"),
                         ["--rsx-single-present-test","--rsx-batch-1024-test"])
        with tempfile.TemporaryDirectory() as d:
            folder=Path(d)
            for arm,limit in (("control",512),("candidate",1024)):
                self.fixture(folder,arm)
                status=json.loads((folder/"boot_status.json").read_text())
                peak={k:v//2 for k,v in bench.BATCH_CAPACITY.items()}
                status.update(diagnostics_mode=bench.expected_mode("single-batch",arm),
                    single_present={"observed":True,"pending":128,"counter":0,"skipped":0,"ambiguous":0},
                    rsx_batch={"activation":"confirmed","max_draws_requested":limit,
                        "max_draws_observed":limit,"direct_submit_errors":0,"swapchain_errors":0,
                        "color_retire":{"requested":True,"activation":"confirmed","failed":0},
                        "flush_profile":{"observed_limit":limit,"errors":0,"flushes":3,
                            "reasons":[dict(peak,reason="op_limit",max_operations=limit,count=3,submit_us=100)]}})
                (folder/"boot_status.json").write_text(json.dumps(status))
                row=bench.collect(folder,180,arm,0,"single-batch")
                self.assertTrue(row["complete"])
                self.assertEqual(row["batch_diagnostics"]["utilization_percent"]["vb_high_water"],50)
                status["rsx_batch"]["max_draws_observed"]=256
                (folder/"boot_status.json").write_text(json.dumps(status))
                self.assertFalse(bench.collect(folder,180,arm,0,"single-batch")["complete"])
                status["rsx_batch"]["max_draws_observed"]=limit
                status["rsx_batch"]["flush_profile"]["reasons"][0]["ib_high_water"]=17<<20
                (folder/"boot_status.json").write_text(json.dumps(status))
                self.assertFalse(bench.collect(folder,180,arm,0,"single-batch")["complete"])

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
