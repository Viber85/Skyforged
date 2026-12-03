# Frames in flight experiment (0.0.72)

The portable renderer in Soulbrandt's ps3recomp fork uses parity banks for command resources and waits only before reusing a bank. References (MIT; project authors' code only):

- https://github.com/JonathanDC64/ps3recomp/blob/c604dc8640a4482c15baf7c72c4dcc6699aff374/libs/video/rsxcore/rsxc_sync.inc
- https://github.com/JonathanDC64/Soulbrandt/blob/master/docs/120-portable-renderer.md

Skyforged implements its own smaller, conservative experiment against the original pinned Vulkan backend, not a wholesale replacement of Soulbrandt's renderer. No game code or assets are copied. The existing pinned SDK, SPU/PPU and rendering paths remain unchanged when the switch is off.

## Design

- Opt-in `SKY_VK_BATCH_INFLIGHT=1` on ordinary dispatch batching. Vertex Fast is off for both A/B arms.
- Two resource banks, each with a command pool/buffer, fence, descriptor pool and four coherent upload rings. The second bank uses another 176 MiB of upload buffer capacity plus command and descriptor overhead.
- Allow asynchronous submission only for capacity flushes (operation limit, staging full, allocation retry), with no pending retired attachments/textures. Before submitting again, wait for the older bank's fence and reset its descriptor pool. CPU can record the next batch during the older GPU submission.
- Keep existing image barriers, drain at guest-visible synchronization, image/buffer/pipeline/framebuffer destruction, non-batched commands and present. A failed allocation falls back; failed submit/fence/reset aborts rather than risking resource reuse. Direct present and present thread are incompatible.
- Report actual asynchronous submissions, completed waits, wait time, synchronous fallbacks and pending count. A candidate with no asynchronous submissions or incomplete final fences is not a valid A/B result.
- This is not yet a full multi-frame renderer: overlap is limited to eligible internal batches. It does not implement Soulbrandt's write-back scheduling or shared RSX core. No performance gain is asserted.

## Test

Update to 0.0.72 and build optimized runtime (O1) incrementally once. The existing linked executable and status are preserved in MyGameRecomp.pre-inflight and optimized_pre_inflight_status.json when first migrating; failed build restores the backup. The original guest lift and assets remain intact.

Choose 300 s and X11. AutoBench Run A/B (2 boots) now compares synchronous 512-batch + color retirement against the same configuration with two-bank capacity overlap. It reuses the saved input profile, including the 0.0.71 full-session recording. Check cutscene skipping and scene equality visually; the 100–120 s window remains boot-relative, not verified gameplay. The report includes inflight statistics. Send autobench_report.zip and latest boot ZIP. A standalone frames-in-flight diagnostic is also available. Default renderer launches keep the experiment disabled.

CI checks anchors and the patched C translation unit; actual target execution, Vulkan object lifetimes under a real game workload and visual correctness require testing. A successful compile alone is not proof of correct output.
