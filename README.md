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

## 0.0.14 — Managed SPU receive-event compatibility

The 0.0.13 backtrace located the busy FMOD SPU in the receive-event helper at LS 0x1E038. The original guest instruction at 0x1E03C is stop 0x110; the pinned lifter already emits a resumable stop, but the pinned runtime did not service it for a managed lifted thread, and bind/unbind were stubs. The local overlay implements actual bind/unbind, queue identity and blocking receive with real queued payload (no invented completion), and resumes the guest with the ABI mailbox reply. It does not skip audio, bypass the PPU mutex, or disable DMA repeat protection.

Update the launcher, select the existing fixed lift and click **Build experimental policy runtime** once. It uses the same policy build directory and changes three SDK runtime translation units through a local CMake overlay, without editing the pinned SDK or generated guest code. The baseline runtime remains separate. The previous policy binary is copied to `MyGameRecomp.pre-event-fix` and its report saved as `policy_pre_event_status.json` before the new build. On handled build failures, the old executable/report are restored if available; abrupt interruption may require recovery from the backup. Do not regenerate PPU/SPU or prepare assets again. CMake may rebuild additional dependent objects depending on its cache.

After a successful build, run X11 / Dispatch / Experimental SPU policy / Detailed diagnostics On / 120 or 180 seconds. Confirm language. New log markers: `[sky-spu] bind`, `[sky-spu] receive wait`, `[sky-spu] receive reply`. Success is a real reply with rc=0 and four words, not just queue binding. Detailed tests also enable MUTEX_WATCH=2, LV2_ERRDBG and SPU_DMA_REPEAT_LOG=4; watchdog behavior is unchanged. The separate SPURS policy DMA repetition is not fixed by this overlay. Scope is ordinary managed lifted SPU threads, Linux only, stop 0x110; full group lifecycle and other stop codes are not addressed.

Use the newest boot folder and send its boot.log, boot_status.json (matching boot_id), stall_report.json/backtrace if generated, and event_patch_build_status.json if build fails. The original game data and generated sources stay local. The new implementation has isolated regression tests, but real game behavior requires testing on the target.

## 0.0.15 — Performance comparison and diagnostic bundle

First update the launcher and keep the existing policy executable (0.0.14). Select **Experimental SPU policy (O0)**, X11, Dispatch, **Detailed diagnostics: Off – quiet performance test**, 300 seconds. This explicitly sets PS3_VERBOSE=0, disables detailed trace variables and frame readback, and throttles launcher output. FPS logs and error counters remain. Let the timed test finish. This measures a quieter build, not a pure single-variable benchmark (capture is disabled too). No native build is required for this first test.

Then select 1 Compiler job and **Build optimized runtime (O1)**. The separate runtime_build_optimized directory compiles the existing generated PPU and SPU sources, with O1 debug flags (the upstream per-source O2 SPU override remains). No new lift is needed. It retains the managed-SPU-event-v1 overlay. The original policy and baseline builds remain unchanged. The new build can require substantial disk space and compilation time; the launcher caps optimized parallel jobs at two. Select **Optimized SPU policy (O1)** only after successful link and repeat the quiet test using the same game path and settings. Compare FPS in the same scene, not menu FPS with intro FPS. Actual performance and correctness are unverified until tested.

Export diagnostics now writes skyforged_latest_boot.zip in the selected lift directory, containing allowlisted diagnostics plus available text/JSON reports from the latest boot folder. Incomplete runs are explicitly marked and old boot_status.json is not substituted. Raw logs may contain local paths; review before sharing. Frame images, generated code and SPU dumps are excluded. fps_samples.json records host presentation samples, not verified gameplay FPS. Detailed mode remains available for stall capture. The SPURS DMA repetition and FMOD recursion warning are still unresolved; no watchdogs have been disabled. Physical controller access remains unresolved; use virtual controls for the comparison.

## 0.0.16 — Gameplay transition / managed SPU lifecycle

The O1 test log showed group_terminate(0x1000), group_join returning terminated, then group_destroy returning EBUSY because the original FMOD mixer host thread was still running. The old worker produced malformed DMA requests during audio reinitialization. The new O1 overlay requests cooperative cancellation on explicit termination, exits a managed STOP 0x110 receive after releasing queue locks, waits for actual native worker completion and reaps joinable handles before freeing contexts. A worker that does not stop within the bounded wait returns EBUSY rather than claiming success. It does not force-free live memory. This is scoped to managed lifted SPU threads, not a complete LV2 group scheduler. O0 retains event overlay v1. The separate SPURS policy DMA watchdog remains enabled.

Update launcher and click **Build optimized runtime (O1)** again, using the existing lift and 1 compiler job. CMake reuses unchanged objects; the three runtime overlay sources change. No new PPU/SPU generation or asset preparation is needed. The previous O1 binary and matching status are retained as MyGameRecomp.pre-lifecycle and optimized_pre_lifecycle_status.json; choose **Previous O1 (0.0.15 backup)** to compare or recover. Handled build errors restore that binary when a backup exists. Abrupt interruption may still require manual recovery.

Run X11 / Dispatch / Optimized SPU policy (O1) / 300 seconds / Off (quiet). Look for [sky-spu-life] stop requested, reaped and terminated, followed by successful group_destroy. If the game crashes again, use **Quiet + native crash capture (GDB)**; this attempts a targeted GDB attachment after guest entry, with verbose tracing and framebuffer readback still disabled. It may affect timing and cannot guarantee a stack for SIGKILL, host interruption, or a handled fault. GDB is optional and requires ptrace permission. No global settings are changed. Live session/FPS checkpoints are saved when output is received; exit signal and log tail are saved if the launcher survives. Export diagnostics includes session_status.json and available crash reports. A running checkpoint without an exit report is not proof of a crash. Share skyforged_latest_boot.zip after review.

The PPU function 0x00D311F4 manipulates linked-list state using a null pointer in the latest observed audio initialization. No guest code is patched or null access masked. Whether lifecycle correction also removes the null access is an open test. SPURS DMA/Havok job compatibility and physical controls remain unresolved. Regression tests are provided; full target compile and game correctness are not yet verified.

## 0.0.17 — SPURS task identity and gameplay allocation investigation

The 0.0.16 log confirms cooperative FMOD termination/reap and creation of new 3D pipelines. The CreateTask sequence numbers 0–14 were not actual guest task IDs: the pinned HLE logs a global creation counter, while the guest receives a recycled slot index (0–4 in this run). Those repeats alone are valid. A separate race exists in the handoff via shared taskset/taskid globals: PPU task creation and SPU completion-driven scheduling can interleave before the async dispatcher captures them. The new O1 overlay passes the taskset address and slot directly through both paths into the job record, and logs creation sequence, actual slot, taskset and worker return. Other legacy callers retain the original API. Worker return is not proof that the original physics computation completed correctly.

The repeated DMA halt occurs in image 4 at LS 0x02EA0, EA 0x10339300; the pinned watchdog waits 30 seconds after the repeat threshold by default, not just 256 transfers. The game later submits real work via ReadyCountStore. A new **Quiet + real SPURS admission (experimental)** option sets the upstream SPURS_IDLE_PROBE=0 switch (admit by ready count/signals rather than probing idle work). It changes scheduling and may regress startup, so it remains optional. **Off – quiet** retains legacy admission. Neither mode disables the DMA watchdog or fabricates task results.

Guest disassembly around 0xA3886C–0xA38884 shows that the caller requests allocation through 0xA77B74 with category 16, then stores the returned address as an array pointer. The latest guest stack and null writes are consistent with allocation returning zero, but do not establish which pool failed or why. The overlay logs actual LV2 memory pool exhaustion and commit/address failures; it does not change budgets, bypass NULL writes, or patch the proprietary guest code. The other NULL reads remain under investigation.

Update launcher, select the existing lift and 1 compiler job, then click **Build optimized runtime (O1)** once. It reuses existing generated PPU/SPU and unchanged objects. It adds three patched SDK runtime translation units while retaining the v2 FMOD lifecycle correction; O0 is unchanged. The prior O1 executable/status are saved as MyGameRecomp.pre-gameplay and optimized_pre_gameplay_status.json when an older linked O1 build is present. Select **Previous O1 (pre-gameplay backup)** to recover it. The original 0.0.15 backup is also retained if it exists. Handled build errors restore the pre-gameplay binary if available.

First test X11 / Dispatch / Optimized SPU policy (O1) / 300 seconds / Quiet + real SPURS admission. If startup regresses, switch diagnostics to Off – quiet and keep the new runtime to isolate scheduling. Export the latest ZIP once the timed test actually ends. New markers: [sky-task] dispatch, CreateTask(seq=..., slot=..., taskset=...), [sky-memory]. Report whether the first playable scene becomes visible and responds to input. The source anchors were checked against the exact pinned SDK; regression fixtures are included, but native build and gameplay have not been verified. Full Havok/job-manager correctness, guest allocation cause, DMA polling and physical controller are still open.

## 0.0.18 — Quiet post-intro stall capture

Launcher-only update. No rebuild or regenerated game code. Select the existing optimized O1 runtime, X11, Dispatch, 120 seconds, and **Quiet + auto stall capture (real SPURS)**. This retains real SPURS admission and disables high-volume verbose logs. The monitor independently samples Linux thread CPU ticks and wait channels once per second, even when stdout is silent. It arms only after the observed chapter-one intro file and subsequent task creation/dispatch. After ten seconds without FPS reports it attempts a one-shot GDB all-thread stack capture. If captured and FPS remains silent for two more seconds, the test requests orderly shutdown and escalates after five seconds if needed. If capture is unavailable or FPS resumes, the normal time limit remains. This is a heuristic, not proof of deadlock; rendering silence during legitimate loading may trigger it. GDB may perturb timing.

A sparse framebuffer dump every 300 presents is enabled for local inspection, not continuous capture. It may be stale and can add readback overhead. The automatic ZIP includes the exact boot's finalized metadata, quiet_stall_report.json, thread_samples.json and available GDB text. Frame images and game binaries remain excluded. Let the launcher complete rather than clicking Stop game; manual cancellation may still interrupt finalization. Auto export runs on normal exit, timeout and watchdog shutdown when the launcher survives. Native crashes may not yield a stall stack if the process exits before attachment. The legacy detailed and crash-capture modes remain available.

Observed raw policy words show a conditional branch at LS 0x2B88, not a confirmed missing opcode or a proven incorrect return. No SPU lifter or native runtime changes in this version. We need the live stack before changing that code. Threshold regression fixtures are included; actual end-to-end testing on target hardware is pending.

## 0.0.19 — Memory compatibility: allocator observation

The finalized 0.0.18 boot (ready-count SPURS, O1) captured 441 GDB frames at 97.282 s and stopped normally at 103 s. Main native thread LWP 346049 used 99.9% of one logical CPU; stack #0 func_00A7F3F8, #1 func_00A77B74, #2 func_00A37F88. The null writes originated in 0xA379D4, followed by null reads in 0xA37F88. There were no logged LV2 pool/commit failures. Disassembly of the verified 01.10 ELF shows linked free-block traversal, bin selection and consolidation in 0xA7F3F8. This does not yet distinguish pool exhaustion, corrupt list metadata or incorrect instruction lowering. No memory budget or allocator behaviour is changed.

The optimized build locally overlays only generated C++ units containing the selected functions. Required targets 0xA77B74 and 0xA7F3F8; optional 0xA7EF84 and 0xA37758. Original ELF, lift output and pinned SDK remain untouched. Existing CMake target sources are replaced only for the matching chunks, preserving their compile flags. A bounded scope trace logs zero returns and selected category-16 requests; loop label visits at 4096, 65536, 1048576 and 16777216 capture the guest GPRs/CR and original arguments. It observes registers, not arbitrary guest memory; trampoline exits are not treated as actual allocation returns. These samples can perturb timing; they are not a proven fix. Trace is enabled for boot tests of the instrumented build, disabled for Launch game. No proprietary generated code is committed.

Update launcher and click **Build optimized runtime (O1)** once with 1 compiler job. The generated PPU chunks containing the selected functions must be recompiled, but unaffected objects should be reused. No new lift, SPU generation or asset copy. Previous linked O1 build is preserved as MyGameRecomp.pre-allocator and optimized_pre_allocator_status.json, selectable as **Previous O1 (pre-allocator backup)**. Existing older backups remain. Handled build errors restore that binary if available.

Test X11 / Dispatch / Optimized SPU policy (O1) / Quiet + auto stall capture (real SPURS) / 120 seconds. Let automatic capture and export finish. Share only skyforged_latest_boot.zip after review. Look for [sky-alloc] return and loop markers and compare to null accesses; if there is no matching loop label or required definition, build preparation fails rather than guessing. Regression fixtures added, but full native compilation and in-game operation have not been verified. This is diagnostic work toward a specific allocator correction, not a claim that gameplay is fixed.

## 0.0.20 — Reference LV2 memory accounting

The finalized allocator trace from 0.0.19 confirms that 0xA7F3F8 loops at 0xA7F7A0 for at least 16,777,216 iterations with r29=0, after repeated failures in the game's internal pools. The original verified ELF and the user's earlier RPCS3 log expose a concrete memory compatibility discrepancy. Native loader syscall 352 returned constant 256 MiB total / 192 MiB available regardless of allocations; syscall 341 was incorrectly bound to a mapper allocation rather than memory-container creation (342 similarly mapped to a no-op). The same game's RPCS3 trace reports total/available 0xD100000/0xBD20000 initially, 0xD100000/0xBC20000 after the 1 MiB allocation, then 0xCD00000/0xB820000 after creating a 4 MiB container. Its main pool request is 0xB400000 (180 MiB), versus native 0x8900000 (137 MiB) followed by a separate 0x3100000 (49 MiB) allocation. The game's own initialization calculates these sizes from the memory query, so the discrepancy changes its heap layout substantially.

The optimized overlay now uses a measured title-specific 209 MiB total budget and 19.875 MiB initial accounting reservation (0x13E0000). The reservation models the observed pre-existing footprint in the reference run; it is not a new mapped region, and is a calibration rather than a complete model of firmware/PRX accounting. Subsequent allocations, frees and containers change the live accounting. A created container reduces both the reported default total and available amount. Syscalls 341/342 now create/destroy containers; syscall 352 delegates to the accounting handler instead of the constant loader stub. The default container size query uses the same accounting. This does not increase the guest memory budget beyond the reference, patch the game's own allocator or suppress NULL faults. The observed 137 MiB vs 180 MiB mismatch is confirmed; its causal role in the final corrupted list remains to be tested.

All eleven patch anchors checked uniquely against pinned SDK sources. The isolated C query harness compiled with warnings-as-errors and passed the reference sequence including allocation and container removal; the full native build and gameplay have not yet been tested. O0 unchanged. Retain the previous O1 as MyGameRecomp.pre-memory-accounting with matching status, selectable as Previous O1 (pre-memory accounting backup). Build optimized runtime (O1) incrementally; only changed SDK/loader objects should need recompilation if the existing 0.0.19 build remains intact. No new PPU lift or SPU generation. Test X11 / Dispatch / Optimized SPU policy (O1) / Quiet + auto stall capture (real SPURS) / 120 seconds. Check [sky-memory] query and container create, then actual main allocation and gameplay. Automatic final ZIP includes memory-accounting profile and old allocator diagnostics. If the pool layout changes but the hang persists, investigate the first invalid free-list link; do not treat successful LV2 accounting as proof of correct gameplay.

## 0.0.21 — Adaptive incremental build and SPU policy observation

The finalized 0.0.20 test (boot-20261201-064935-318063) verifies the corrected LV2 query sequence, a real 4 MiB container, and a 180 MiB main allocation. No NULL access was logged, versus 25 markers in 0.0.19. Nine allocator loop samples reached 4096 visits but none reached 65536, and the main thread stack is no longer in the allocator. The screen dump is entirely black. Main PPU is in 0xCCDD80 (original PPC disassembly polls six 16-bit counters); all five SPURS workers are executing the interpreter from hs_policy_spu_func_00000A60. After the last FPS report and before shutdown, 530 additional task creations were logged. These are activity, not proof of correct task completion. The previous 16.7-million-iteration allocator symptom is not reproduced in this test. The next bottleneck is not yet resolved.

The optimized overlay recompiles the interpreter TU at O2, while all existing generated PPU and SPU files and the O1 main build remain unchanged. Bounded thread-local [sky-policy] samples (PC, instruction word, entry, stop, interval steps/time, selected guest registers) run only in image 4 during boot tests. No forced task completions or skipped waits. The watchdog captures the initial stall as before and allows up to 30 additional seconds if runner returns continue, with the original absolute time limit unchanged. An individual runner returning is not evidence that the game advanced. These changes aim to distinguish slow interpreted work from a repeated loop, and may perturb timing.

Build optimized runtime now honors compiler jobs 1/2/4/8. It first builds the SDK target with up to 8 workers and then the main target with at most 4, using estimated 1 GiB and 5 GiB per job respectively after reserving 3 GiB; CPU affinity and accessible cgroup memory limits are considered. Available memory is sampled before each stage, not continuously enforced. These are conservative estimates, not an OOM guarantee. If memory is unknown, cap at 2; 1 always allowed. Existing CMake generator, object paths, and PPU compile flags stay unchanged. LLD is selected only if a small compiler/linker probe works; a failed final build with LLD gets one retry with default linker. A full configure is retained to avoid stale dependencies. Build plan/linker metadata are exported. Existing 0.0.20 executable is backed up as MyGameRecomp.pre-policy-trace, available as Previous O1 (0.0.20 backup). No fresh lift required.

Recommended: update launcher, choose Compiler jobs 8 (adaptive caps apply), Build optimized runtime (O1), X11 / Dispatch / Optimized SPU policy (O1) / Quiet + auto stall capture (real SPURS) / 180 seconds. Let automatic ZIP export finish. The two interpreter patch anchors were uniquely verified against pinned upstream. Regression fixtures added but not executed here; native build, linker speed and gameplay remain to be verified on target hardware. No speedup is guaranteed. If memory pressure or build failure occurs, select 2 or 1 jobs. The earlier calibrated memory-accounting overlay is unchanged.

## 0.0.22 — Verified roaming SPU candidates

The finalized 0.0.21 test (boot-20261201-070719-8ce67e) reached the full 180-second time limit. There were 455 GDB stack frames, 32 successful pipelines, no logged NULL accesses, and a black final framebuffer. Main PPU was again in func_00CCDD80; five SPURS workers were in the policy interpreter. The 45 sampled PC/instruction pairs were checked against the exact decrypted 01.10 ELF: 39 match the RPCS3 roaming-code range at source EA 0x100F7000..0x100F8A00, loaded at LS 0x4000; five match 0x10066D00..0x10076480 at the same LS address. One sample is outside these two code spans. This establishes code identity, not correctness or the cause of the stall. The first large region's DMA transfers are observed in the native log. The second region's load address is inferred from exact PC/word matches and the RPCS3 reference. The log also shows one image-2 branch into unlifted LS 0x1B438 and two image-1 GETLLAR spin reports; these remain unresolved.

The optimized build now generates two candidate SPU code images (IDs 5 and 6) locally from the selected, hash-verified game ELF. It verifies both region SHA-256 digests, uses pinned upstream function discovery and lifter, and registers the generated functions with the upstream verified-overlay API. Dispatch into either region requires a matching load address and matching resident bytes. Mismatching regions remain interpreted; observed interpreter entry discovery is reported and may be incomplete. No arbitrary game bytes or lifted code are checked into Git. The local generated files are cached by digest. Both added image translation units compile at O2, while PPU compilation flags and existing generated code remain unchanged. A bounded diagnostic logs overlay registration, byte verification, and resolver hits; resolution is not proof of completed work. The upstream resident-byte verification is once per DMA load rather than an instruction-by-instruction check, so self-modifying code is still a limitation. No job completion or counter writes are fabricated.

The real 0.0.21 build report confirms adaptive build and LLD worked: requested 8 jobs, effective 5 SDK jobs and 1 final-target job with about 9 GiB available. No before/after timing measurement is available. These resource limits remain unchanged. Update launcher, keep the same decrypted 1.10 ELF selected, and click Build optimized runtime (O1); the new SPU images and changed SDK source compile incrementally. Existing 0.0.21 binary and status are preserved as Previous O1 (0.0.21 backup) if present. Test with X11 / Dispatch / Optimized SPU policy (O1) / Quiet + auto stall capture (real SPURS) / 180 seconds. Wait for finalized ZIP. Both resolver anchors were uniquely checked against pinned upstream; new regression fixtures have not been executed. Actual generated-source compilation and gameplay verification remain pending.

## 0.0.23 — Missing embedded SPU entry and roaming code coverage

The finalized 0.0.22 boot (boot-20261201-165456-6720a9) confirms both new images registered, 32 logged native resolutions, 30 positive verification logs for image 5, two positive and eight negative logs for image 6 (bounded logging, not total dispatch counts). Last sampled framebuffer is 1280x720 with 921600 nonblack pixels; its contents and gameplay are not verified. Last FPS report arrived at 102.16 s; the process exited at 183.08 s after the 180 s limit, with no forced kill or NULL access logged. The main PPU remains in 0xCCDD80 at the captured stall; 29 of 30 interpreter samples exactly match the verified image 6 ELF region. This is a persistent bottleneck despite successful native resolutions earlier in the run.

The native log additionally records image 2 ending a job after branching to unlifted LS 0x1B438. Its eight logged instruction words match the verified original embedded SPU ELF (offset 0xFEE400, 147528 bytes, SHA-256 e0182ccc0361a9427a69c126d02e6db68b69141683d19515fe8be0f0ff4e8efe, FNV fingerprint 0x8A01B7767C3C759E). The same address is explicitly compiled in the user's RPCS3 reference log. The build re-lifts just image 2 locally with the observed additional entry, preserving its original registration identity and source tree. No task completion is fabricated.

For image 6, the lift explicitly seeds observed interpreter entry 0x5444. Byte verification covers every function range in the final lifter report; adjacent/overlapping ranges merge, with shortest gaps filled to meet the upstream eight-segment limit. Uncompiled gaps can be excluded, but every reported compiled instruction remains verified. Image 5 retains whole-span checks. Mismatch logs include the first differing address, actual/expected byte, and count across checked segments. We do not yet know whether the earlier rejects were caused by changed data, incomplete DMA or modified instructions. A failed check still falls back to the interpreter. The prior 0.0.22 executable and status are preserved as Previous O1 (0.0.22 backup). No PPU lift required. Use the same ELF, Compiler jobs 8, Build optimized runtime (O1), X11, Dispatch, Quiet + auto stall capture (real SPURS), 180 seconds. Regression fixtures added but not executed here; the actual build, new dispatch path and gameplay require target testing. The sampled frame is not proof of gameplay. Three image-1 GETLLAR spin reports and unsupported RSX vertex textures remain to investigate. Detailed per-file build progress is not changed in this version.

## 0.0.24 — Adaptive Build & Monitoring / SPU code-data boundary

The finalized 0.0.23 boot (boot-20261201-182814-d72972) stopped after 143.39 seconds with successful 456-frame GDB capture, 32 successful shader pipelines, no logged NULL accesses or missing SPU entry errors, and 400 logged task runner returns. Main PPU remained in func_00CCDD80; five policy workers were CPU-bound. Nine image-6 verification failures reported 4–8 changed bytes starting at LS 0x59B0 or 0x59F0. The verified game ELF has zeros at those addresses. The matching RPCS3 disassembly of code at 0x57E0 writes to 0x5990/0x59A0 and uses 0x59B0/0x59F0 as data addresses; the specific image-6 byte sequence after 0x5920 consists of constants and workspace. The new candidate limits image-6 lifting and registered executable residency to [0x4000, 0x5920), verifying every emitted instruction as before. Full raw region digest remains checked; image 5 and embedded image 2 behavior remain unchanged. No verification bypass or synthesized completion. This is a conservative code/data boundary correction, not yet proven to resolve gameplay.

The optimized build now permits 1/2/4/8/12 queued compiler workers, limited by CPU affinity. A Linux compiler launcher identifies large translation units (PPU chunks or >=12 MiB) and admits each process under a serialized memory gate. Large jobs are capped at four, with estimated 5 GiB growth budget; small jobs at 768 MiB; 3 GiB system headroom plus estimated remaining memory requirements of active compilers (RSS sampled from child process trees). Queued workers recheck available memory every 0.5 seconds; an isolated job may start even under pressure to avoid a permanent queue deadlock. This does not suspend running compilers or guarantee no OOM. Optional ccache is used if installed; no packages are installed automatically. LLD and the existing CMake generator/PPU flags remain unchanged. CMake configuration is still performed. Adding a compiler launcher can cause some generators to recompile unchanged objects on the first transition. Legacy full lift remains capped at eight jobs.

The Live build monitor in section 04 reports system CPU load, available memory, active compile commands, source names, individual command time, waiting workers, successful compile count, failures, ccache status, elapsed phase times and a separate linker indicator. It samples once per second and marks 100% only when the build succeeds; pending total and reused-object count are not invented. The original task bar remains a phase indicator. The monitor may miss short commands in its live list but their completion records are counted. The monitor's CMake integration was tested locally using the exact committed build_monitor.py (blob 505cda99f6bd5bafaeb243f3eeb0d4fc105248b2), a small C/C++ project with Unix Makefiles, paths containing spaces, and a simulated 16 GiB availability: first build tracked four compile commands and one link, second unchanged build tracked zero commands; both executables ran successfully. Admission-limit checks passed in that fixture. Full game build, ccache hits, actual hardware memory behavior, UI rendering and gameplay remain to be verified. No actual build-time speedup has been measured yet. Cancellation can interrupt telemetry finalization.

Update launcher, select the existing 01.10 ELF, Compiler jobs 12, Build optimized runtime (O1); use the new monitor during build. The previous binary is preserved as Previous O1 (0.0.23 backup). Test X11 / Dispatch / Optimized SPU policy (O1) / Quiet + auto stall capture (real SPURS) / 180 seconds. Wait for finalized ZIP. Build telemetry is included in diagnostic metadata; no generated source or game binaries are committed. No new PPU lift required.

## 0.0.30 — Experimental portable desktop

See [portable Dev AppImage](docs/portable-dev.md). Existing browser launcher remains supported.
