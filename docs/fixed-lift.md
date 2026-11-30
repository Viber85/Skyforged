# Skyforged 0.0.6 — fixed lift experiment (Linux)

Exit the launcher. Download and extract the new source archive separately. Copy its contents over the existing Skyforged source directory. Preserve local/ completely. Restart with bash start-launcher.sh.

Select the same verified 1.10 ELF. Use Generate fixed PPU (experimental), which creates a separate lift-fixed-* directory. Select it in Previous lift, Validate PPU, Export diagnostics. Do not delete the original run. Compare reports before proceeding.

The fixed lift applies the pinned lifter's --code-end 0xe8fbf4, the exclusive end of allocated executable sections in this exact ELF, and patches mfspr TBL/TBU emission in memory to call the existing global timebase. Reference semantics: RPCS3 PPUInterpreter.cpp MFSPR cases 0x10c and 0x10d. It does not patch the upstream checkout or game ELF. The section bound is an experiment, not full control-flow validation. Remaining .word markers are not automatically removed.

Optional later: recompile embedded SPU for the selected fixed lift, then Configure native runtime. This uses the SDK port template, Vulkan, Clang, CMake, SDL2/Vulkan headers. No system package install. Build & link native runtime attempts a sequential debug/O0 build including lifted PPU, SPU, HLE and SDK code; recompiles objects separately from the prior GCC diagnostic build. No game execution. Missing libraries or unresolved symbols must be investigated. Automatic updater, guest memory verification, roaming SPU, runtime boot and per-unit compiler build progress are pending. Runtime build progress reports completed configure/build phases, not estimated time. Report export includes runtime status without raw compiler logs.
