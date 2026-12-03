# 0.0.82 — Single Present batch limit A/B

No C/C++ runtime changes. The optimized 0.0.80 runtime already supports
VK_DRAW_BATCH_MAX=1024. The launcher explicitly permits this cap with
Single Present and synchronous color retirement only in the isolated
full-boot test. A uses 512; B uses 1024. Both retain identical color
initialization, retirement, profiling and ordinary presentation settings.
Pipeline Memo, Descriptor Memo, Vertex Worker and Frames in Flight are off.

AutoBench requires the requested limit to match both renderer activation
and flush telemetry. It rejects reported submit/swapchain/retirement
errors and out-of-capacity high water values. Last observed cumulative
counters may precede shutdown; they are not necessarily final.
The report includes the maximum observed usage of the four existing
upload rings and descriptor pool, per-reason flush counts and time,
and whole-boot totals. Guest cadence in the common post-FMV window
remains primary. Timing and visual scene matching limitations remain.

Pinned SDK capacities: vertex 64 MiB, index 16 MiB, uniform 32 MiB,
staging 64 MiB and 1024 descriptor sets. The operation limit is clamped
to VK_EB_MAX_SETS (1024). An actual 2048 experiment requires a runtime
change, a larger descriptor pool, review of buffer allocation retry,
resource retirement and reset paths, and new validation. Do not assume
doubling operation limit doubles performance or requires doubling every
buffer. First measure whether 1024 hits buffer or descriptor limits.

Install the launcher update, keep X11 / 300 s / Fresh boot and the
existing input sequence. Run batch 512 vs 1024 A/B (2 boots).
No rebuild is required after a successful 0.0.80 optimized runtime build.
Single Present remains experimental in normal gameplay; manually inspect
both runs for visual defects. Share aggregate and per-boot diagnostic ZIPs.
