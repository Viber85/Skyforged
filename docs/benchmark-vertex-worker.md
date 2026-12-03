# 0.0.77 – fixed-window A/A and experimental vertex worker A/B

Reference: Soulbrandt's ps3recomp fork, libs/video/rsxcore/rsxc_vertex.inc (VP_FETCH_THREADS; c604dc8640a4482c15baf7c72c4dcc6699aff374). This is an independent, more conservative Linux experiment, not the original cross-draw asynchronous queue.

One persistent pthread processes the second half of a sufficiently large prepared draw while the FIFO thread processes the first. Both complete before the draw can reach the GPU. Only stable, ordinary per-vertex spans are eligible; inline, unsupported frequency or unstable spans and small draws retain the original fetch. No new persistent guest cache, Vulkan work or cross-draw reads. A worker job count is required for a valid candidate; overhead may exceed the benefit. The FIFO profiler does not count the worker's CPU time.

Build optimized runtime (O1) incrementally once. A pre-worker runtime archive is preserved when migrating from 0.0.72. Ordinary launches keep the worker and fixed window disabled. AutoBench locks the SDL window to 1280x720, then checks every observed swapchain size; window manager overrides invalidate the pair.

Use X11, 300 s, Fresh boot (ignore checkpoint) to reuse the existing schema-3 recording. First Run A/A (2 boots); if both look correct and the pair is accepted, Run vertex worker A/B (2 boots). B alone enables the worker; both use synchronous color retirement and neither enables Frames in Flight or Vertex Fast. Send autobench_report.zip and the per-boot diagnostic ZIPs.

FMV observer links Bink file opens to the two named guest Bink threads and observes both exit messages. Coarse level WAD families are resource hints (including preloads), not proof of actual position. Comparisons require matching FMV/resource marker sequences, fixed output sizes, complete known FMVs and a common 20s window at least 15s after the last known FMV and coarse marker, no earlier than 100s. No automatic skipping, in-engine cutscene detection or visual gameplay verification. Whole-boot profiler and frame timeline remain separate diagnostic comparisons, and FPS samples are not per-frame measurements. Logs use host receipt timestamps, not guest presentation timestamps.

No measured performance gain or visual correctness is asserted until target testing. CI checks the composed C sources against the pinned upstream and Python regression tests.
