# 0.0.86 — Render Pass Counters

Diagnostic A/B with Single Present, synchronous color retirement and batch
512 in both arms. Only B enables render pass observation. Both arms keep
GPU timestamp queries off. The separate 0.0.84 GPU timestamp profiler remains available. No pass merge, barrier removal, resource
lifetime change or normal launch default change.

The candidate records one bounded 256-byte record per successfully waited
main command-buffer submission. It counts engine draws, Vulkan render pass
begins/ends, main-buffer pipeline barrier calls (including ALL_COMMANDS to
ALL_COMMANDS), and transfer/clear commands. Eight dimension bins per
submission record width, height, color attachment count and draw count;
unrepresented draws are explicitly counted as overflow.

A same-attachment candidate requires the same framebuffer, render pass,
depth view, color target IDs, dimensions, and consecutive batched operation
positions with no intervening counted transfer/clear commands. This is
only an estimate of potential pass merging, not a proof of legal Vulkan
synchronization. Existing per-draw barriers may still protect texture
reads, attachment accesses and other dependencies. Target changes refer to
adjacent engine draws inside a single submitted command buffer; changes
across command buffers are not counted.

0.0.85 caused a black screen on the target, while the pre-render-pass
runtime still displayed the game. The precise root cause is not confirmed.
0.0.86 removes the additional query pair, all draw-group timestamp commands,
and the Vulkan call macros. It inserts guarded CPU-only counter hooks before
existing standalone Vulkan calls. The original calls and arguments remain
unchanged. No added GPU commands or waits. The separate GPU timestamp path
is unchanged; group timing is disabled in this diagnostic.

The report contains whole-boot and shared post-FMV window observations.
Window attribution is by host completion clock; a submission may cross the
window start. Per-guest-flip values divide the observed window totals by
the measured guest flip events; these are averages, not per-frame traces.
Counters may lack the final buffered tail if the runtime
does not reach normal teardown. Bounded traces contain timing and counts,
not guest memory, game assets or pixels. The binary trace is at most 16 MiB.

Install 0.0.86, incrementally Build optimized runtime (O1), keep the same
X11 / 300 s / Fresh boot recording. First verify optimized runtime with Real
SPURS / Boot test with assets. If the picture is correct, run Render pass
counters (2 boots).
Upload the aggregate report and both per-boot ZIPs. The candidate ZIP
includes render_pass_trace.bin and render_pass_report.json. Prior runtime
backup is preserved when migrating from 0.0.84. The A/B difference measures
instrumentation overhead, not optimization gains. Visual correctness and
the black-screen regression require validation on the Claw.
