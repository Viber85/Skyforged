import os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools"))
import portable_tools as p

class PortableToolTests(unittest.TestCase):
    def test_prefixed_driver_and_no_host_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            b=Path(d)/"bin"; b.mkdir()
            cxx=b/"x86_64-conda-linux-gnu-clang++"
            cxx.write_text("#!/bin/sh\nexit 0\n"); cxx.chmod(0o755)
            with patch.dict(os.environ,{"SKYFORGED_PAYLOAD":"test","CONDA_PREFIX":d}), patch("shutil.which",return_value="/host/clang"):
                self.assertEqual(p.find_tool("clang++"),str(cxx))
                self.assertIsNone(p.find_tool("clang"))
                with self.assertRaisesRegex(RuntimeError,"cmake, clang"):
                    p.runtime_tools()
    def test_regular_path(self):
        with patch.dict(os.environ,{},clear=True),patch("shutil.which",return_value="/usr/bin/clang++"):
            self.assertEqual(p.find_tool("clang++"),"/usr/bin/clang++")

    def test_game_libraries_only_fallback_if_resolved(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"lib").mkdir()
            env={"PATH":"/usr/bin"}
            missing={"status":"checked","missing":["libSPIRV.so.16"]}
            resolved={"status":"checked","missing":[]}
            with patch.dict(os.environ,{"SKYFORGED_PAYLOAD":"test","CONDA_PREFIX":d}), patch.object(p,"dependency_probe",side_effect=[missing,resolved]):
                selected,info=p.game_library_env(Path("/tmp/MyGameRecomp"),env)
                self.assertEqual(info["mode"],"portable")
                self.assertEqual(selected["LD_LIBRARY_PATH"],str(Path(d)/"lib"))
                self.assertNotIn("LD_LIBRARY_PATH",env)
            with patch.dict(os.environ,{"SKYFORGED_PAYLOAD":"test","CONDA_PREFIX":d}), patch.object(p,"dependency_probe",return_value=resolved) as probe:
                selected,info=p.game_library_env(Path("/tmp/rollback"),env)
                self.assertIs(selected,env)
                self.assertEqual(info["mode"],"native")
                probe.assert_called_once()
            with patch.dict(os.environ,{"SKYFORGED_PAYLOAD":"test","CONDA_PREFIX":d}), patch.object(p,"dependency_probe",side_effect=[missing,missing]):
                selected,info=p.game_library_env(Path("/tmp/MyGameRecomp"),env)
                self.assertIs(selected,env)
                self.assertEqual(info["mode"],"unresolved")

    def test_isolated_shader_libs(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d); lib=base/"lib"; lib.mkdir()
            (lib/"libSPIRV.so.16").touch()
            missing={"status":"checked","missing":["libSPIRV.so.16"]}
            resolved={"status":"checked","missing":[]}
            with patch.dict(os.environ,{"SKYFORGED_PAYLOAD":"test","CONDA_PREFIX":d}), patch.object(p,"dependency_probe",side_effect=[missing,resolved]):
                selected,info=p.game_library_env(base/"game",{},base/"isolated")
                self.assertEqual(info["mode"],"portable-shaders")
                self.assertEqual(selected["LD_LIBRARY_PATH"],str(base/"isolated"))
                self.assertTrue((base/"isolated/libSPIRV.so.16").is_symlink())
                self.assertFalse(p.SHADER_SONAME.fullmatch("libLLVM.so.23"))
    def test_radv_only_on_amd_and_respects_override(self):
        with tempfile.TemporaryDirectory() as d:
            base=Path(d); drm=base/"drm"; node=drm/"renderD128/device"; node.mkdir(parents=True)
            (node/"vendor").write_text("0x1002")
            icd=base/"icd"; icd.mkdir()
            manifest=icd/"radeon_icd.x86_64.json"; manifest.touch()
            with patch.dict(os.environ,{"SKYFORGED_PAYLOAD":"test","CONDA_PREFIX":d}):
                env,info=p.prefer_host_radv({},drm,icd)
                self.assertEqual(info["mode"],"host-radv")
                self.assertEqual(env["VK_DRIVER_FILES"],str(manifest))
                env,info=p.prefer_host_radv({"VK_DRIVER_FILES":"/custom.json"},drm,icd)
                self.assertEqual(info["mode"],"explicit-override")
                (node/"vendor").write_text("0x8086")
                env,info=p.prefer_host_radv({},drm,icd)
                self.assertEqual(info["mode"],"no-amd-render-node")
                self.assertNotIn("VK_DRIVER_FILES",env)
