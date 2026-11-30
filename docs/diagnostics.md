# Skyforged 0.0.5 — Linux instruction diagnostics

Upgrade by exiting the launcher, extracting the new source ZIP separately and copying its contents over the existing Skyforged source directory. Preserve local/ completely. Restart with bash start-launcher.sh.

Select the previous completed lift. Run Validate PPU again: schema 2 adds mnemonic counts, SPR tokens, source line references and best-effort enclosing function labels. These are diagnostic markers, not exact guest instruction addresses or proof of execution. No generated instructions are modified. Export diagnostics writes skyforged_diagnostics.json in the selected lift directory; review before sharing. It excludes raw logs, compiler error messages and source files.

The Test progress panel displays each operation. Validation and object compilation count finished chunks. PPU pipeline counts completed stages (not a time estimate). SPU generation is a single completion unit. Setup, analyzer and scaffold build use indeterminate progress until completion. Elapsed time and last action state are persisted in local/launcher-history.json; previous selected lift reports are used as evidence for completed tasks. No estimated duration is fabricated.

No need to regenerate or compile the existing 18 PPU objects or 3 SPU images. Native linking, runtime execution, roaming SPU, automatic updater and exact guest-PC mapping remain pending. New code has not been run on the target device.
