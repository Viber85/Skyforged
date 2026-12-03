# AutoBench 0.0.70 (experimental)

Update the launcher. Select the existing completed lift and decrypted EBOOT.
If the optimized runtime was not already built with 0.0.64's vertex patch,
run Build optimized runtime (O1) once. Do not regenerate the lift or copy assets again.

In Runtime, select 180 or 300 seconds, X11 recommended. In AutoBench, click
Run A/B (2 boots) for a pilot, or Run repeated A/B (6 boots) for three pairs.
The runner uses the same optimized binary, Dispatch, real SPURS and the same
color-retirement/profiling configuration. Control disables the vertex fast path;
candidate enables it. Repeated pairs alternate order. No runtime source changes
are introduced by AutoBench.

Keep power, TDP, resolution and game state constant; do not use the handheld for
other tasks. Both arms share the existing asset workspace and caches. If a
screen needs confirmation, use the physical controller or the launcher's Controllers / virtual Cross button in the same manner for each boot. The launcher now passes PAD_FILE to both arms, clearing any pending press before each boot. Automatic input replay and scene verification are not implemented.
A timed exit is not proof of gameplay or comparable scenes. No automatic rollback.

Each suite saves a separate local autobench-*/autobench_report.json and
autobench_report.zip within the selected lift. Open results to locate the folder.
Each underlying boot still creates its own boot directory. The regular latest
boot ZIP continues to refer only to the last boot. AutoBench ZIP contains only
the aggregate JSON, no game files, raw logs or generated code. Review before sharing.
It never uploads anything. Cancel uses the launcher's existing process-group
termination; an interrupted run may leave a running-state JSON without final ZIP.

Comparison includes host/guest FPS sample medians during boot elapsed seconds
100–120 (not per-frame FPS), traced guest flip and host present median interval
only when the trace has no dropped spans, sampled vertex preparation and fence
timing, and vertex activation counters. Trace timing uses a separate runtime-relative
clock. Missing metrics are null, not zero. Failed/incomplete boots and boots without observed swapchain and positive display FPS samples are not included in comparisons. Those indicators do not prove visible non-black frames. Medians across runs are reported without claiming
a statistically significant speedup. The benchmark does not reset save data,
control GPU temperature, or guarantee equivalent scenes.

Test fixtures are in tests/test_autobench.py. Target execution remains unverified.

0.0.68 uses a separate timer to queue up to five Cross presses between seconds 28 and 55, five seconds apart when the pad file is empty and display readiness has been observed. It stops upon a ready SysCacheMount or successful DataCheckCreate2 callback, headless fallback or deadline. These markers and timing are heuristics, not screen recognition. Manual presses remain possible; avoid mixing them with the automated test. The report lists queued attempts and observed PAD_FILE admissions. No runtime rebuild required.

## Learn menu sequence (0.0.69)

Select the same lift and X11. Click Learn menu sequence (one boot). Startup confirmations behave as in 0.0.68. After the menu phase anchor (cache ready or GameData callback), use only the launcher Controllers virtual buttons to select the desired scene. Do not send further commands once the scene loads; let the 300-second boot finish. Up to 20 admitted virtual presses in the first 150 seconds after the anchor are saved locally to autobench_menu_sequence.json after a successful calibration. Re-learning replaces the profile only on success. Physical input is not recorded. Select 300 seconds before Run A/B; both arms replay the saved sequence relative to their own anchor, aborting comparison if an expected press is not admitted. Timing and admission do not prove the same scene is reached; validate visually. No runtime rebuild or automatic upload. The original boot settings and game workspace are unchanged.

## Recover menu from previous tests (0.0.70)

Select the same completed lift and click Recover menu from previous tests. No game launch or recompilation is required. Searches the lift's previous optimized boot directories newest first, skipping AutoBench runs, headless/forced/truncated runs and runs without a swapchain or at least 120 seconds of elapsed time. Uses timestamped virtual-input events in boot_timeline.json, or matches all FPS log samples against finalized fps_samples.json and brackets physical/virtual input and the startup boundary. Rejects timing uncertainty above four seconds; physical logging is capped and captures neither full holds nor analog motion. Imports the first menu-like cluster of up to six commands after the startup boundary, ending at an unsupported command, 15-second gap or 150-second limit. This is a candidate, not proof of menu state or gameplay. Review the printed sequence and verify the first replay visually. The importer will not overwrite an existing menu sequence; successful Learn menu sequence can replace it. The local autobench_history_import.json records the source, method and rejected candidates. If no suitable history exists, use the learning function. No uploads or game data changes.

## Full-session recording (0.0.71)

Learn menu sequence now records admitted virtual commands throughout the timed 300-second boot, including combat and late Start cutscene skips. Safety bound: 8192 commands; overflow invalidates learning rather than silently truncating. Replay polls every 20 ms, still waits for each admission and preserves order. Start counts are reported. On Run A/B an existing legacy profile of at most 20 presses is matched to its original Learn boot; where complete evidence permits, later virtual presses are restored from recorded admissions and FPS-bracket interpolation. The original profile is backed up as autobench_menu_sequence_legacy.json and recovery provenance is saved to autobench_recovery.json. A capped profile that cannot be repaired requires new learning. Do not mix manual input during replay. No runtime rebuild. Timing reconstruction is approximate and no automatic scene detection or verified gameplay-only metric exists; validate cutscene skipping visually before trusting comparisons. Physical input/analog holds are not fully recorded.
