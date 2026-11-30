"""Opt-in fixes for the exact Heavenly Sword 1.10 ELF and pinned lifter."""
import hashlib
import struct
import sys
import types
from pathlib import Path

EXPECTED_SHA = "77f6024f89a7de4ab8e397209309a2f5df575b9b1731dc5f610e5223a3a19f15"
EXPECTED_END = 0xE8FBF4
ANCHOR = '            g = _reg_idx(gpr_op)\n            # VRSAVE'
REPLACEMENT = '''            g = _reg_idx(gpr_op)
            if mn == "mfspr" and s in ("TBL", "268", "0X10C"):
                return f"ctx->gpr[{g}] = ppu_timebase_now();"
            if mn == "mfspr" and s in ("TBU", "269", "0X10D"):
                return f"ctx->gpr[{g}] = (ppu_timebase_now() >> 32);"
            # VRSAVE'''


def executable_ranges(data):
    if len(data) < 64 or data[:6] != b"\x7fELF\x02\x02":
        raise ValueError("Expected big-endian ELF64.")
    if struct.unpack_from(">H", data, 18)[0] != 21:
        raise ValueError("Expected PPC64 ELF.")
    shoff = struct.unpack_from(">Q", data, 40)[0]
    entsize, count = struct.unpack_from(">HH", data, 58)
    if entsize < 64 or not count or shoff + entsize * count > len(data):
        raise ValueError("Invalid ELF section table.")
    ranges = []
    for i in range(count):
        _, typ, flags, addr, off, size = struct.unpack_from(">IIQQQQ", data, shoff + i * entsize)
        if typ == 1 and flags & 6 == 6 and size:
            if off + size > len(data):
                raise ValueError("Truncated executable section.")
            ranges.append((addr, addr + size))
    if not ranges:
        raise ValueError("No executable allocated sections.")
    return sorted(ranges)


def code_end(elf):
    data = Path(elf).read_bytes()
    if hashlib.sha256(data).hexdigest() != EXPECTED_SHA:
        raise ValueError("Wrong game revision for this experiment.")
    end = max(b for _, b in executable_ranges(data))
    if end != EXPECTED_END:
        raise ValueError("Unexpected executable section boundary.")
    return end


def patch_source(source):
    if source.count(ANCHOR) != 1:
        raise ValueError("Pinned lifter patch anchor changed.")
    return source.replace(ANCHOR, REPLACEMENT, 1)


def main():
    if len(sys.argv) < 3:
        raise SystemExit("usage: lift_fixes.py upstream/tools/ppu_lifter.py ELF [options]")
    script = Path(sys.argv[1]).resolve(strict=True)
    elf = Path(sys.argv[2]).resolve(strict=True)
    end = code_end(elf)
    print(f"Skyforged experiment: code-end 0x{end:08X}; TBL/TBU reads enabled", flush=True)
    source = patch_source(script.read_text(encoding="utf-8"))
    sys.path.insert(0, str(script.parent))
    sys.argv = [str(script), str(elf), *sys.argv[3:], "--code-end", hex(end)]
    # The in-memory patched module is inherited by forked Linux workers.
    import multiprocessing as mp
    mp.set_start_method("fork", force=True)
    module = types.ModuleType("__main__")
    module.__file__ = str(script)
    sys.modules["__main__"] = module
    exec(compile(source, str(script), "exec"), module.__dict__)


if __name__ == "__main__":
    main()
