# 0.0.80 — Host Single Present

0.0.79 classified repeat candidates at the engine presentation entry.
The pinned runner (templates/project/main.cpp) has two host triggers:
pending flip consumption before FIFO drain, and a count-change fallback
after drain. The fallback can account for a pending generation without
consuming that pending request. This is separate from the SDK's FIFO/host
PS3RECOMP_RSX_SINGLE_PRESENT switch, which remains disabled in AutoBench.

The candidate introduces an opt-in atomic 64-bit mirror of the request
generation and pending generation at the three GCM publication sites.
The original counters and completion/status/interrupt/FIFO logic remain.
The candidate host clock consumes the pending generation before the
counter fallback after drain; if the same nonzero generation was already
accounted for, the pending trigger is not presented again. A new request
during a present is not marked handled by reading the newer count after
the call. Prepare-only flips and ambiguous pending/count IDs keep a
conservative presentation path. Before the first flip the boot display
continues to present normally.

This experiment changes host scheduling, not Vulkan draw batching or
guest flip completion. It does not prove pixel identity, successful
display of every guest frame or lossless scheduling under every race.
The mirror coalesces pending requests like the original flag; it is not
a FIFO queue. The counters are periodic, not guaranteed final totals.
The existing boot-relative cadence and engine-present origin streams
are the primary comparison. A lower host present FPS is expected if
duplicates disappear; judge guest flip FPS, guest 1% lows, unique engine
serial cadence, repeat candidates, fence waits and actual visual output.
Do not declare a speedup solely from fewer present calls.

Use the same recorded inputs, X11, 300 s, Fresh boot. Incrementally Build
optimized runtime (O1), then Run single present A/B (2 boots).
Only B enables SKY_HOST_SINGLE_PRESENT. Pipeline memo and descriptor
memo are separate experiments. Frames in Flight and Vertex Worker stay
disabled. A pre-single-present binary is archived when migrating from
0.0.79. No re-lift or new recording required.

Native helper tests cover pending/count coalescing, a request arriving
during presentation, already-accounted pending generation and ambiguous
prepare-only flips. CI syntax-checks the composed GCM source against the
pinned SDK; the actual linked game and display remain target tests.
