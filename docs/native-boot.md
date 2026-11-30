# Skyforged 0.0.7 — native boot diagnostics

Upgrade: exit the existing launcher, extract the new archive and copy its contents over the existing Skyforged directory. Preserve local/ completely. Start from the same Distrobox development environment as 0.0.6. No recompilation is required.

1. Select the same verified 1.10 decrypted EBOOT.elf and the existing linked lift-fixed run.
2. Select the extracted disc root containing PS3_GAME/USRDIR/HS, and optionally the installed BCES00078 update directory containing USRDIR. Do not select dev_hdd0 itself.
3. Prepare asset test copy. This creates local/<lift>/asset-test, with separate disc, hdd0 and cache roots. Reflink copies are attempted where supported, otherwise full copies are used. Allow enough disk space. If interrupted, rename the incomplete asset-test in Dolphin before retrying. Reuse an existing prepared copy. This is path isolation, not a security sandbox.
4. Run boot test with assets. The test stops after 30 seconds; initialization checkpoints are not a gameplay-completion percentage. A timeout is a completed diagnostic run, not a successful game boot.
5. Extract observed SPU workload (optional). The exact 11136 bytes at 0x100b2480 are checked using the pinned SDK's fingerprint implementation; they remain local. The raw bytes are not an ELF and no entry point, lifting or registration is claimed.
6. Export diagnostics. Send skyforged_diagnostics.json and the newest boot-*/boot.log if needed. Logs are local, capped at 16 MiB; review before sharing. The latest finished run has boot_status.json; if stopped manually before report completion, the partial boot.log remains available, but a new report may not exist.

Run empty boot test uses empty roots for comparison. Launch game is experimental, without timeout; Stop game sends cancellation. Neither action modifies the original RPCS3 installation intentionally. The runtime has not been sandboxed and its filesystem implementation is experimental. No firmware is copied. Do not use valuable save data in the test directories. Unknown RSX methods, missing SPU fingerprints and repeated polling are grouped rather than automatically suppressed in the runtime. No automatic Distrobox setup or launcher updater yet. Existing build remains unmodified.
