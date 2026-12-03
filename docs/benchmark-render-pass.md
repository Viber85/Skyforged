# 0.0.85 — Render Pass Profiler

Diagnostic A/B with Single Present, synchronous color retirement and batch
512 in both arms. Both use the existing GPU timestamp profiler. Only B
enables render pass observation. No pass merge, barrier removal, resource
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

On the first draw run of each sampled main submission (the existing
one-in-eight GPU sampling), a separate pair of timestamp queries measures
the first eight uninterrupted same-attachment draws. Short or interrupted
runs produce no group sample. All existing barriers remain. The measured
group spans include the intervening draw barriers and potential pipeline
stalls; they are not exclusive shader time. Results are fetched only after
the original fence succeeds, with no additional GPU fence wait or query
WAIT flag. The existing GPU timestamp measurement is collected first so
the additional group query read does not inflate its fence wait field.

The report contains whole-boot and shared post-FMV window observations.
Window attribution is by host completion clock; a submission may cross the
window start. Per-guest-flip values divide the observed window totals by
the measured guest flip events; these are averages, not per-frame traces.
Counters and group samples may lack the final buffered tail if the runtime
does not reach normal teardown. Bounded traces contain timing and counts,
not guest memory, game assets or pixels. The binary trace is at most 16 MiB.

Install 0.0.85, incrementally Build optimized runtime (O1), keep the same
X11 / 300 s / Fresh boot recording. Run render pass profiling (2 boots).
Upload the aggregate report and both per-boot ZIPs. The candidate ZIP
includes render_pass_trace.bin and render_pass_report.json. Prior runtime
backup is preserved when migrating from 0.0.84. The A/B difference measures
instrumentation overhead, not optimization gains. Visual correctness and
actual GPU query results require validation on the Claw.
