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
