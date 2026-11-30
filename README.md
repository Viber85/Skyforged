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

## 0.0.3 — Linux Development Launcher

Run `bash start-launcher.sh` in a writable checkout (Python 3.10+). See [launcher instructions](docs/launcher.md). The UI runs locally in your browser and automates analyzer, pinned toolchain setup, PPU/SPU probe and optional PPU source generation. This is not a playable build.

## 0.0.4 — Code Validation & Native Compilation probe

Reuse completed local lifts. See [upgrade and test instructions](docs/validation.md). Object-only diagnostic compilation, no native executable yet.

## 0.0.5 — Instruction diagnostics & progress

See [upgrade and test instructions](docs/diagnostics.md). Reuse previous results; scan TODO markers by mnemonic and export a single metadata report.

## 0.0.6 — Bounded PPU & Time Base experiment

See [experimental instructions](docs/fixed-lift.md). Adds a separate corrected lift and an optional native runtime configure/link probe.

## 0.0.7 — Native boot diagnostics

See [native boot tests](docs/native-boot.md). Reuse the linked runtime, prepare a local copy of disc/update resources, run bounded boot tests, extract the observed raw SPU workload and export categorized runtime diagnostics.

## 0.0.8 — Graphics output diagnostics

See [graphics tests](docs/graphics-tests.md). Enable the pinned runtime's Linux window explicitly, test SDL and Vulkan presentation independently, and select bounded boot duration. No recompilation of the game is required.

## 0.0.9 — Launcher updates and framebuffer diagnostics

See [launcher updates](docs/updater.md). Authenticate once with the GitHub CLI, then check for updates automatically on startup and install with explicit confirmation. Boot tests can select the RSX engine and capture the latest sampled framebuffer. Existing local builds and assets are preserved.

## 0.0.10 — Guest PS3 shader activation

See [guest shader diagnostics](docs/guest-shaders.md). Existing builds are reused first; incremental rebuild only if glslang translation support is missing.

## 0.0.11 — Controller diagnostics and virtual PS3 input

See [controller tests](docs/controller.md). Existing native builds are reused; the pinned runtime already provides PAD_FILE button injection.

## 0.0.12 experimental diagnostics and SPU policy

Keep the existing fixed lift and asset-test workspace. In the launcher, run **Detect & test controller** while moving the controls: the report now includes Linux evdev candidates, access failures and observed gamepad input. Evdev is diagnostic only; the virtual PS3 controls remain available during gameplay tests.

Use **Runtime: Baseline**, **Dispatch (guest shaders)**, **X11**, **Detailed diagnostics: On**, and a 300-second asset boot. Let the timed test finish rather than cancelling it, so reports are finalized. Reuse the prepared asset workspace. Each completed detailed boot writes `boot_timeline.json`, `thread_samples.json`, `resource_reads.json`, `frame_history.json` and sampled PPM images in `frames/` inside its boot folder. The read log is capped; counters continue. Host thread samples are not proof of guest deadlock. Missing SPU dumps, if produced, are local only and must not be uploaded or committed.

**Generate SPU policy candidate** lifts the verified 11,136-byte observed policy at candidate LS entry 0xA00, registers fingerprint 0x6B514E2ED3D9A6C6 as experimental image 4, and preserves existing embedded SPU sources. **Build experimental policy runtime** creates an independent build directory, may require recompiling native PPU objects, and does not replace the baseline executable. Only select **Experimental SPU policy** after successful link. Run the same boot settings and compare the results. Candidate lift, link and guest execution require local verification; they are not established by this release alone. Return to Baseline if the policy runtime fails. Do not prepare assets again unless intentionally starting over.

## 0.0.13 — Targeted post-language stall diagnostics

No new runtime build is required. Reuse the linked Experimental SPU policy executable and prepared assets. Detailed mode now enables pinned SPURS policy tracing and event-flag statistics. After the successful GameData callback, if both FPS logs and changed sampled frames are absent for at least 15 seconds, it records rolling host CPU deltas (percentage of one logical CPU), guest PPU thread associations, wait channels and recent synchronization/HOTREAD8 messages. Static frames alone do not trigger this detector. The detector is specific to the post-GameData phase and does not prove a deadlock or identify every possible stall.

For a native stack capture, install GDB in the same Distrobox (`sudo dnf install -y gdb`). The launcher starts a one-shot local debugger helper and the native process authorizes only its PID with PR_SET_PTRACER. GDB attaches once when the detector fires, briefly pauses the process, prints thread names and backtraces without function arguments, then detaches. Auto-loading and remote debuginfo fetching are disabled. The debugger attempt has a 15-second timeout; permission errors and missing symbols are possible, and diagnostics remain available without GDB. No global ptrace settings or root privileges are required for the test. This is diagnostic instrumentation and may affect timing.

Run X11 / Dispatch / Experimental SPU policy / Detailed diagnostics On / 120 or 180 seconds, confirm language with the virtual pad, then allow the timed boot to finish. In the boot directory, send `stall_report.json`, `stall_backtrace.txt` if populated, `boot.log`, `boot_status.json` and `skyforged_diagnostics.json` (after Export diagnostics). Review raw logs before sharing; do not share SPU binaries or game data. No controller, shader, or SPU execution fix is claimed in this release.
