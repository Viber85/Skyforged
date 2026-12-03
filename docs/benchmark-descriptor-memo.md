# 0.0.79 — descriptor memo and present origin diagnostics

The upstream draw engine already documents a possible duplicate presentation:
sink_flip presents at the FIFO flip and the host frame clock may present the
same engine flip again. Its opt-in PS3RECOMP_RSX_SINGLE_PRESENT switch is not
enabled in this version. We first measure both paths without changing policy.

The benchmark records the monotonic timestamp, engine flip serial, origin
(FIFO, host or explicit buffer), target handle and draws since the last
engine present. Reports classify host calls with the same nonzero serial and
surface as the preceding call, and no new counted draws, as repeat candidates.
This is not pixel equality: clears, uploads or other writes may change a
surface without a counted draw. Engine serials are also not a guaranteed
one-to-one mapping to guest flip requests. Keep guest flip, engine origin
and successful Vulkan queue-present cadence distinct. Timing streams remain
bounded and are evaluated only in the common post-FMV window.

The descriptor experiment is inspired by the separation and memoization in
Soulbrandt's pinned ps3recomp fork, libs/video/gpu/gpu_vk_desc.c
(c604dc8640a4482c15baf7c72c4dcc6699aff374). This is not a port of its dynamic
buffer or bindless table architecture. Four entries memoize immutable
descriptor sets inside the current synchronous batch. Reuse requires the
same descriptor pool, layout, uniform buffer, uniform sizes, exact CPU
uniform bytes, all resolved image views and all samplers. Oversized constants
bypass memoization. Cache entries are invalidated at flush, object release
and teardown. No cached set survives a descriptor pool reset or resource
bank switch. Frames in Flight is incompatible and disabled in the benchmark.
The existing upload ring allocation is unchanged; savings are descriptor
allocation/update and uniform copy on a hit. Misses may cost more than the
baseline; no gain is assumed. The cache's CPU constant storage is 128 KiB.

Update and run Build optimized runtime (O1) incrementally. The pre-descriptor
runtime is backed up when migrating from 0.0.78. Use X11, 300 s and the same
fresh or pinned save mode. First Run A/A (2 boots), then Run descriptor memo
A/B (2 boots). Pipeline memo remains independently selectable, not combined
with descriptor memo. Reuse existing input recording. Share the report ZIP
and both individual boot diagnostic ZIPs.

Foundation CI validates the composed renderer sources and regression tests;
it does not establish correct game visuals or faster execution on the Claw.
