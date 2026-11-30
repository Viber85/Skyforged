import hashlib
import struct
import unittest
from unittest.mock import patch
from pathlib import Path
import tempfile
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import boot_probe as b


class BootProbeTests(unittest.TestCase):
    def test_extract_workload_matches_fingerprint(self):
        raw = bytes([0x42]) * b.SIZE
        data = bytearray(128) + raw
        struct.pack_into(">Q", data, 32, 64)
        struct.pack_into(">HH", data, 54, 56, 1)
        struct.pack_into(">IIQQQQQQ", data, 64, 1, 4, 128, b.ADDR, b.ADDR, b.SIZE, b.SIZE, 0)
        fp = 1469598103934665603
        for byte in raw:
            fp = ((fp ^ byte) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
        with patch.object(b, "FP", fp):
            self.assertEqual(b.extract_workload(data), (raw, 128))
        with self.assertRaises(ValueError):
            b.extract_workload(data)

    def test_reject_wrong_elf(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "EBOOT.elf"
            p.write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                b.verified_elf(p)

    def test_guest_shader_pipeline_observation(self):
        shaders = dict(initialized=False, setup_failed=False, translation_errors=0,
                       vulkan_creation_errors=0, pipeline_success_events=0, pipeline_failure_events=0)
        pipelines = {}
        for line in (
            "[RSX vulkan] guest programs: on (HLSL -> SPIR-V through glslang)",
            "[rsx engine] pipeline 9895792112812ec2: guest vp 15, fp 3, 0 constants -> FAILED (draw dropped)",
            "[rsx engine] pipeline 12bbd469cff55f06: guest vp 8, fp 3, 0 constants -> ok",
            "[RSX vulkan] engine: fragment translation failed: sample error",
        ):
            b.observe_shader_line(line, shaders, pipelines)
        self.assertTrue(shaders["initialized"])
        self.assertEqual(shaders["pipeline_failure_events"], 1)
        self.assertEqual(shaders["pipeline_success_events"], 1)
        self.assertEqual(shaders["translation_errors"], 1)
        self.assertEqual(pipelines, {"9895792112812ec2": False, "12bbd469cff55f06": True})

    def test_shader_build_metadata(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertIsNone(b.shader_build_status(root)["translation_build_flag"])
            (root / "CMakeCache.txt").write_text("glslang_DIR:PATH=/usr/lib64/cmake/glslang\n")
            (root / "compile_commands.json").write_text(json.dumps([
                {"file": "/src/rsx_shader_spirv.cpp", "command": "clang++ -DPS3RECOMP_HAVE_SPIRV_TRANSLATION=1"}]))
            self.assertEqual(b.shader_build_status(root), {"glslang_cmake_found": True, "translation_build_flag": True})
            (root / "compile_commands.json").write_text(json.dumps([
                {"file": "/src/rsx_shader_spirv.cpp", "command": "clang++"}]))
            self.assertFalse(b.shader_build_status(root)["translation_build_flag"])
