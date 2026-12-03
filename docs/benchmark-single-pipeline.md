# 0.0.81 — Single Present confirmation and combined pipeline experiment

No C/C++ runtime source changes. The linked 0.0.80 optimized runtime already
contains both experiments. An update of the launcher alone is sufficient
when that runtime is available.

- Run single present A/B: original presentation vs host generation coalescing.
- Confirm single present A/B: three alternating pairs (A/B, B/A, A/B).
- Run single present + pipeline A/B: A uses Single Present; B uses Single
  Present plus Pipeline Memo. The only difference is the pipeline memo.
- Existing A/A and individual Pipeline Memo remain available. Vertex Worker,
  Descriptor Memo and Frames in Flight are not enabled in these new tests.

The primary report metric is guest flip mean cadence FPS in the validated
shared post-FMV window. Secondary metrics include guest 1% low, median
interval, first engine serial cadence and repeat candidates. Host present
cadence remains a diagnostic. Both arms must have observed the intended
experiment counters, and no unintended experiment may be active.
Three pairs reduce order bias but do not prove identical gameplay or thermal
conditions. Visual confirmation remains manual. Single Present is NOT
enabled by default in normal launch, pending that confirmation.

Texture hash investigation: the pinned upstream already uses a sparse
64-byte sample at 2048-byte intervals, a full check for small textures
(<=16 KiB), periodic full checks every 8 engine frames for larger textures,
and invalidation after observed writes. Its full hash is word-at-a-time
FNV. Soulbrandt's checksum workers prefetch previous-frame texture slots
and synchronize before guest-memory writeback. Directly porting that
scheme requires comparable memory ownership and write synchronization.
This release adds existing texture lookup, full/sparse hash and upload
profiler stage data and per-call costs to the report; no hash algorithm,
frequency or texture coherency change. Single Present itself may change
the frequency of checks per engine frame; measure the new baseline first.

Keep the same 300-second X11 recording and save mode. First confirm Single
Present visually; run repeated A/B if practical, then the combined A/B.
Share the report ZIP and the relevant per-boot diagnostic ZIPs.
