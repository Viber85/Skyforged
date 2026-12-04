# 0.0.88 — CPU vertex stage profiler

After the 0.0.85/86 render-pass black-screen regressions, keep the 0.0.87
Vulkan backend and all rendering commands unchanged. This diagnostic adds
only guarded hooks to the CPU draw engine's dc_fetch path. No new GPU queries,
threads, caching, geometry changes, SIMD or buffer allocation changes.

Both A and B use Single Present, synchronous color retirement and batch 512.
Only B samples vertex preparation (one phase-varied sample per 256 calls).
The separate GPU timestamp profiler is off in both arms. Vertex Fast,
Vertex Worker, descriptor and pipeline memo, and Frames in Flight are off.
The diagnostic A/B measures instrumentation overhead, not optimization gains.

For each successful sampled ordinary fetch, time seven sequential phases:
array references, index references (including restart handling), remapping,
fetch-plan initialization including inline setup, contiguous-span preparation,
output allocation/reservation, and attribute conversion. Immediate-mode copies
are counted/timed separately. Existing output vertices and references are
observed, never changed. Capture declared formats and component counts,
weighted by output vertices, plus stable ordinary span candidates. These are
declared attribute values, not proof of actual successful element loads.
A stable span is not sufficient to guarantee safe SIMD reads; future kernels
must preserve bounds, fallback/default semantics, exact float bit patterns,
frequency/divider handling and half-float subnormal behavior. No guest-memory
contents, addresses or geometry are exported.

Bounded 640-byte binary records contain completion timestamps, counts and
sampled CPU/wall times. The maximum is 32000 records (20,480,000 bytes).
The final buffered tail may be missing on timed shutdown. Only successful
fetches are sampled in the report. The phase timings include clock overhead;
very short phases are particularly susceptible. Window attribution uses host
completion time. The shared post-FMV interval is not verified gameplay.

Install 0.0.88, incrementally Build optimized runtime (O1), verify the image
with Real SPURS / Boot test with assets. If correct, run vertex stage profiling
(2 boots) with the existing X11 / 300 s / Fresh boot recording. Upload the
aggregate and both boot ZIPs. The candidate ZIP includes vertex_stage_trace.bin
and vertex_stage_report.json. The pre-vertex-stage executable is preserved
when migrating from 0.0.87; existing pre-render-pass backup is retained.
CI checks the composed C engine and parser. Actual target rendering and timing
must still be checked on the Claw.
