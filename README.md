# Skyforged

Experimental Heavenly Sword PS3-to-PC recompilation research, handheld-first. Initial reference: BCES00078 APP_VER 01.10. Linux x86-64 / SteamOS first, Windows supported by CI. This is a research toolkit, not a playable port.

## Foundation 0.0.1

Local analyzer, runtime build smoke test, and cross-platform CI. No game files, firmware, generated game code or raw RPCS3 logs belong in Git. Use your own lawful game files locally.

## Build

Requires CMake 3.20+, a C++20 compiler and Python 3.10+.

```sh
cmake -S . -B build
cmake --build build --config Release
ctest --test-dir build -C Release --output-on-failure
```

## Analyze

```sh
python tools/analyze.py /path/to/EBOOT.elf --output local/report.json
```

The analyzer reports ELF segments, SHA-256, and embedded SPU ELF candidates; it does not execute or recompile game code. See docs/roadmap.md for next steps.

Optional: add `--log /path/to/RPCS3.log` to collect deduplicated import and SPU metadata. The log must be from the matching game build. Never publish raw reports without review.

## 0.0.2 — Recompiler Integration

Pinned ps3recomp local adapter: see [setup and test instructions](docs/recompiler.md). The analyzer and C++ smoke-test target remain available. No game execution is implemented.
