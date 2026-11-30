# Roadmap: handheld first

Reference build: BCES00078 APP_VER 01.10, PPU executable hash PPU-4b7d01f72325d0da3b42bec6f2e45f28a3a0dc10.
Use RPCS3 as behavioral reference, not a claim of source compatibility. No upstream code has been incorporated; evaluate its licensing before reuse.

## Milestones
- 0.0.1: local read-only analyzer, synthetic tests and build scaffold.
- Next: evaluate candidate PPU/SPU static recompilers on the actual ELF, verify function descriptors and TOC, establish correctness tests against RPCS3. No assumption that existing recompilers support the game.
- Then: implement guest memory and LV2/HLE calls; boot to first successful initialization, fail explicitly on unsupported functions.
- SPU: support embedded ELF and roaming code, DMA/reservation correctness and SPURS scheduling.
- Rendering: establish RSX compatibility, then profile Vulkan resource management and shaders.
- Benchmark on Claw A8 and Steam Deck: fixed scene, resolution, settings and power budget; collect FPS, frame time percentiles, CPU/GPU timings, memory and power. Compare warm and cold caches.
- Optimize based on profiles, not call counts alone. Preserve timing, floating-point behavior and synchronization.
- Launcher and controller-first UI after a working execution path.

## Constraints
Portable x86-64 baseline; detect AVX2/AVX-512 at runtime before using them. Do not assume handheld performance targets are achieved. No copyrighted game binaries, generated game code, assets, firmware or raw personal logs in the repository. No game execution or renderer implemented in Foundation.
