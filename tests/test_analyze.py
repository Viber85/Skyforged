import struct
import tempfile
import unittest
from pathlib import Path

from tools.analyze import analyze, analyze_log, parse_elf


def elf(bits=64, machine=21):
    ident = b"\x7fELF" + bytes([2 if bits == 64 else 1, 2, 1]) + bytes(9)
    if bits == 64:
        header = struct.pack(">HHIQQQIHHHHHH", 2, machine, 1, 0x10000, 64, 0, 0, 64, 56, 1, 0, 0, 0)
        ph = struct.pack(">IIQQQQQQ", 1, 5, 120, 0x10000, 0, 4, 4, 4)
    else:
        header = struct.pack(">HHIIIIIHHHHHH", 2, machine, 1, 0x3000, 52, 0, 0, 52, 32, 1, 0, 0, 0)
        ph = struct.pack(">IIIIIIII", 1, 84, 0x3000, 0, 4, 4, 5, 4)
    return ident + header + ph + bytes(4)


class AnalyzerTests(unittest.TestCase):
    def test_ppu(self):
        report = analyze(elf())
        self.assertEqual(report["elf"]["entry"], 0x10000)
        self.assertIsNone(report["known_build"])

    def test_embedded_spu(self):
        ppu = elf()
        report = analyze(ppu + elf(32, 23))
        self.assertEqual(len(report["embedded_spu_candidates"]), 1)
        self.assertEqual(report["embedded_spu_candidates"][0]["file_offset"], len(ppu))

    def test_truncated(self):
        with self.assertRaises(ValueError):
            parse_elf(elf()[:-1])

    def test_wrong_machine(self):
        with self.assertRaises(ValueError):
            analyze(elf(machine=62))

    def test_log(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "test.log"
            line = "ppu_loader: **** cellSpurs import: [cellSpursInitialize] (0xacfc8dbc) -> 0xe8e974\n"
            p.write_text(line * 2 + "Found valid roaming SPU code at 0x1000..0x2000\n", encoding="utf-8")
            report = analyze_log(p)
            self.assertEqual(len(report["imports"]), 1)
            self.assertEqual(len(report["roaming_spu_ranges"]), 1)


if __name__ == "__main__":
    unittest.main()
