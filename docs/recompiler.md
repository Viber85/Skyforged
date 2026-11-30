# Skyforged 0.0.2 — Recompiler Integration

Experimental, not playable. Pinned upstream: https://github.com/sp00nznet/ps3recomp/commit/e85647a33ce5f9391788f0e3f52ab395a7fe6a89 (MIT; dependencies may carry separate licenses). No upstream code is vendored. RPCS3 remains a behavioral reference; Soulbrandt is a separate port, not a dependency.

Reference: BCES00078 APP_VER 01.10. SHA-256 77f6024f89a7de4ab8e397209309a2f5df575b9b1731dc5f610e5223a3a19f15. ELF entry descriptor 0xeafb38 -> PPU code 0x12f90, TOC 0xf167e0 (big-endian 32-bit descriptor fields verified from the input).

## Linux setup

From the Skyforged repository root, with git and Python 3.10+ installed:

```sh
mkdir -p local
git clone https://github.com/sp00nznet/ps3recomp.git local/ps3recomp
git -C local/ps3recomp checkout --detach e85647a33ce5f9391788f0e3f52ab395a7fe6a89
python3 -m venv local/venv
local/venv/bin/python -m pip install -r local/ps3recomp/requirements.txt
local/venv/bin/python tools/recompile.py "/path/to/EBOOT.elf" --upstream local/ps3recomp --output local/probe
```

Use the decrypted 1.10 ELF, not the original 1.00 or encrypted BIN. A new output directory is required per run. If analysis succeeds, run again with `--output local/lift --lift --jobs 2` instead of `--output local/probe`.

Check status.json and stage logs. Share status.json and redacted diagnostics only, never generated sources or extracted binaries. The wrapper validates the upstream revision and the reference ELF hash before starting. Python dependencies are not lockfile-pinned yet.

## Scope and exit gates

- PPU loader produces function boundaries, image segments, OPD/TOC and firmware import records. The loader's OPD-derived list is not proof of exhaustive control-flow discovery.
- Embedded SPU extraction does not include raw roaming SPU regions. Those require separate extraction and validation against RPCS3 metadata.
- Optional PPU lifting invokes upstream with import stubs and generates a HLE NID table. Successful generation is not proof of correct translation or linkability.
- No SPU lifting, guest runtime integration, rendering, performance or gameplay is verified yet.
- Next: actual loader/lifter results, then compiler diagnostics, native differential execution tests, memory and HLE integration. Linux/Vulkan compatibility must be established separately.
