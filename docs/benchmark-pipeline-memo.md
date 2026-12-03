# 0.0.78 — shader-analysis memo and aligned frame cadence

The existing engine already hashes and caches Vulkan pipelines. This experiment
does not cache pipeline handles or replace that table. It memoizes the
fragment shader's sampled texture units and gamma/sign-expansion eligibility
in 16 bounded slots (about 1 MiB of byte copies). A hit requires the same
address, length and exact bytes; current texture masks are applied on every
draw. Inline constants and the existing structural pipeline key are still
computed by the original paths. A constant change may conservatively cause
a miss. No new texture or descriptor cache is enabled.

A/A remains available; Pipeline memo A/B uses the memo only in B. Vertex
Worker remains an archived experiment and Frames in Flight is not enabled.
The candidate must show cache hits. This is an independent conservative
optimization of the existing renderer, not a port of Soulbrandt's renderer.

Both benchmark boots record bounded binary timestamps for guest flip requests
and successful/suboptimal Vulkan queue-present returns using CLOCK_MONOTONIC.
The launcher's clock origin places these events in the same time domain as
the selected shared post-FMV sample window. The report computes mean cadence
FPS, median interval and slowest-1%-mean reciprocal FPS separately for guest
requests and host queue presents. These are not verified unique displayed
frames, GPU execution durations or proof of gameplay. Missing, unordered,
capped or insufficient streams invalidate the comparison. The legacy 100–120 s
full profiler trace remains a separate diagnostic.

Update and run Build optimized runtime (O1) once. A pre-memo runtime backup
is retained. Select X11, 300 s and the same fresh or pinned save mode used
for the existing recording. Run A/A first, then Run pipeline memo A/B (2 boots).
Do not re-record a valid existing sequence. Share autobench_report.zip and
the two per-boot diagnostic ZIPs. No runtime improvement is assumed until
measured on the device.
