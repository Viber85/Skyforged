# Skyforged 0.0.4 — Linux validation

## Upgrade without losing results
Exit the existing launcher. Download and extract the new source ZIP separately. Copy its contents (including hidden files) into the existing Skyforged folder and overwrite matching source files. Do NOT delete or move the existing local/ folder. The source ZIP contains no local/ folder. Restart with bash start-launcher.sh in the existing folder. Keep a backup of locally edited source files. Automatic updates are not implemented.

## Test order
1. Select the previous completed lift in Validate & compile.
2. Validate PPU: scans generated code for explicit TODO instructions, unhandled operands and unsupported SPR markers, and collects warnings. This is not semantic verification. ppu_validation.json is written beside the existing status.json.
3. Recompile embedded SPU: calls pinned upstream build_spu_workloads.py and generates its registration source for the three extracted ELFs. Does not cover roaming SPU code. Review warnings, including missing entry symbols. spu_validation.json reports output presence only.
4. Compile first PPU chunk: uses clang++ or g++ already on PATH, compiles just the first generated C++ chunk with -O0, no linking. If compiler is missing, report that rather than modifying the immutable host OS. Use a suitable development container if needed.
5. Compile all PPU chunks only after the first succeeds. The compiler runs sequentially to limit RAM. Source/header/compiler fingerprint cache skips unchanged objects; objects are not runnable game code. The function table, HLE sources and runtime will be integrated separately.
6. Share ppu_validation.json, compile_status.json and redacted errors, not generated sources/objects.

System memory display measures total available system RAM, not per-process memory. Existing lift selection restores available runs, but automatic application updates and a sanitized export bundle are not implemented. No real device validation of these new actions has been performed yet.
