"""Read-only local PS3 ELF and optional RPCS3 log metadata analyzer."""
import argparse
import hashlib
import json
import re
import struct
from pathlib import Path

KNOWN = {
    "fa79594375749fb096b3fe161786fcb1c595878731f496aa12ca6baf6c1200b3": "BCES00078 01.00 (unsupported for lifting)",
    "77f6024f89a7de4ab8e397209309a2f5df575b9b1731dc5f610e5223a3a19f15": "BCES00078 01.10"
}
PPU_HASH = "PPU-4b7d01f72325d0da3b42bec6f2e45f28a3a0dc10"


def parse_elf(data, start=0):
    if start < 0 or start + 16 > len(data):
        raise ValueError("truncated ELF identification")
    ident = data[start:start + 16]
    if ident[:4] != b"\x7fELF" or ident[4] not in (1, 2) or ident[5] not in (1, 2) or ident[6] != 1:
        raise ValueError("invalid ELF identification")
    bits = 64 if ident[4] == 2 else 32
    order = ">" if ident[5] == 2 else "<"
    fmt = order + ("HHIQQQIHHHHHH" if bits == 64 else "HHIIIIIHHHHHH")
    if start + 16 + struct.calcsize(fmt) > len(data):
        raise ValueError("truncated ELF header")
    typ, machine, version, entry, phoff, shoff, flags, ehsize, phentsize, phnum, shentsize, shnum, shstrndx = struct.unpack_from(fmt, data, start + 16)
    pfmt = order + ("IIQQQQQQ" if bits == 64 else "IIIIIIII")
    if version != 1 or ehsize != 16 + struct.calcsize(fmt) or not phnum or phnum == 65535:
        raise ValueError("unsupported ELF header")
    if phoff < ehsize or phentsize < struct.calcsize(pfmt) or start + phoff + phentsize * phnum > len(data):
        raise ValueError("invalid program header table")
    segments = []
    for i in range(phnum):
        vals = struct.unpack_from(pfmt, data, start + phoff + i * phentsize)
        if bits == 64:
            pt, fl, off, va, pa, fs, ms, al = vals
        else:
            pt, off, va, pa, fs, ms, fl, al = vals
        if fs and start + off + fs > len(data):
            raise ValueError("segment outside input")
        if pt == 1 and fs > ms:
            raise ValueError("invalid load segment")
        segments.append(dict(type=pt, flags=fl, offset=off, vaddr=va, filesz=fs, memsz=ms))
    return dict(bits=bits, endian="big" if order == ">" else "little",
                type=typ, machine=machine, entry=entry, section_count=shnum,
                segments=segments)


def analyze(data):
    elf = parse_elf(data)
    if (elf["bits"], elf["endian"], elf["machine"], elf["type"]) != (64, "big", 21, 2):
        raise ValueError("expected big-endian executable PowerPC64 ELF")
    digest = hashlib.sha256(data).hexdigest()
    candidates = []
    for match in re.finditer(rb"\x7fELF", data):
        if not match.start():
            continue
        try:
            item = parse_elf(data, match.start())
        except ValueError:
            continue
        if (item["bits"], item["endian"], item["machine"], item["type"]) == (32, "big", 23, 2):
            if any(s["type"] == 1 and s["flags"] & 1 and s["filesz"] for s in item["segments"]):
                candidates.append(dict(file_offset=match.start(), **item))
    return dict(schema_version=1, size=len(data), sha256=digest,
                known_build=KNOWN.get(digest), elf=elf, embedded_spu_candidates=candidates)


def analyze_log(path):
    imports, ranges, names, hashes = set(), set(), set(), set()
    with Path(path).open(encoding="utf-8", errors="replace") as stream:
        for line in stream:
            m = re.search(r"ppu_loader: \*{4} (\w+) import: \[([^\]]+)\] \((0x[0-9a-f]+)\) -> (0x[0-9a-f]+)", line)
            if m:
                imports.add(m.groups())
            m = re.search(r"Found valid roaming SPU code at (0x[0-9a-f]+)\.\.(0x[0-9a-f]+)", line)
            if m:
                ranges.add(m.groups())
            m = re.search(r"SPUNAME: '([^']+)'", line)
            if m:
                names.add(m.group(1))
            m = re.search(r"PPU executable hash: (PPU-[0-9a-f]+)", line)
            if m:
                hashes.add(m.group(1))
    return dict(ppu_hashes=sorted(hashes), expected_build_hash_seen=PPU_HASH in hashes,
                imports=[dict(zip(("module", "name", "nid", "address"), i)) for i in sorted(imports)],
                roaming_spu_ranges=[dict(start=a, end=b) for a, b in sorted(ranges)],
                spu_names=sorted(names),
                note="Log observations, potentially multiple executables/sessions; not an exhaustive dependency list.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("elf", type=Path)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        report = analyze(args.elf.read_bytes())
        if args.log:
            report["rpcs3_observations"] = analyze_log(args.log)
        result = json.dumps(report, indent=2) + "\n"
        if args.output:
            if args.output.resolve() in {p.resolve() for p in (args.elf, args.log) if p}:
                raise ValueError("output must not overwrite input")
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as out:
                out.write(result)
        else:
            print(result, end="")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Skyforged: {error}\n")


if __name__ == "__main__":
    main()
