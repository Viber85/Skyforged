# 0.0.83 — GPU timestamp profiling

A diagnostic A/B on the existing Single Present + synchronous color-retirement
baseline, with batch limit 512. A does not record GPU timestamps. B enables
the new optional profiler. Neither arm enables Frames in Flight, Pipeline
Memo, Descriptor Memo or Vertex Worker. The FPS delta is an estimate of
profiling perturbation, not an optimization result.

The Vulkan 1.0 backend checks the selected graphics queue's timestampValidBits
and the device timestampPeriod. Query functions are loaded only if profiling
is requested. Six timestamp queries (three independent pairs) cover the
existing synchronous command buffer paths:

- Main rendering/transfer batches, labeled with the existing flush reason
  and operation/draw counts; separate one-shot commands by begin reason.
- Present recording, including the copy/readback.
- Swapchain window blit.

One out of eight recordings per path is sampled, with varying sample phase.
The command buffer resets its own query pair and records TOP_OF_PIPE and
BOTTOM_OF_PIPE timestamps. Query results are fetched after the original
successful fence wait, without VK_QUERY_RESULT_WAIT_BIT. No new GPU fence
wait is introduced. Async present or Frames in Flight is incompatible.
Failures disable sampling and are reported; no query pool is freed before
the original device-idle teardown. Timestamp capture is off by default.

The binary trace contains only bounded timing/counter records; no pixels,
guest memory, game assets or saves. The report includes sampled GPU span,
host submit-to-wait elapsed time and host fence wait separately, with mean,
median, p95 and sampled totals. Readback submit-to-wait may include host work
before the split present completes. Samples are attributed by host completion
clock and filtered to the common AutoBench post-FMV window; boundary-crossing
host spans are excluded. Mixed batches cannot yet be subdivided into GPU
shader time versus transfers or clears. GPU spans may include pipeline
dependencies and queue stalls, and they are not exclusive active GPU cycles
or device utilization. The report does not extrapolate sampled totals into
exact whole-boot totals. Timestamp queries can themselves perturb scheduling;
the A/B comparison measures that effect. Missing, invalid, capped or
insufficient trace records invalidate the diagnostic. A missing final report
is explicitly distinguishable from a finalized trace.

Update to 0.0.83, incrementally Build optimized runtime (O1), keep X11,
300 seconds and Fresh boot (or the same checkpoint and recording as before).
Run GPU timestamp profiling (2 boots). Share autobench_report.zip and both
per-boot ZIPs; the candidate ZIP includes gpu_timestamps.bin and
gpu_timestamp_report.json. Pre-profiler runtime is retained when migrating
from the 0.0.80 runtime used in 0.0.81/0.0.82. Normal launch is unchanged.
CI syntax-checks the composed Vulkan source against the pinned SDK and tests
the report parser; the actual linked game, GPU query support, visual
correctness and measurement overhead still require target validation.
