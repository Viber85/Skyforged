# Skyforged development launcher (0.0.73)

Start with `bash start-launcher.sh` or the portable desktop AppImage. The launcher binds to a local authenticated loopback API. Game files, builds, recordings and reports stay in the local workspace.

## Desktop workflow

- Game files: select and verify the decrypted 1.10 EBOOT.elf and prepare the local asset copy.
- Build: toolchain setup, fixed PPU generation, validation, SPU and policy generation, and Build optimized runtime (O1). Choose the completed lift in Runtime and compiler jobs in Build. Existing lifts and compiled objects can be reused.
- Runtime: select the completed lift, installed runtime, driver, duration and current diagnostics profile. Current optimized is always offered; old builds appear only if the matching linked status and executable exist. Previous build (pre-inflight) is supported when the 0.0.72 backup exists.
- AutoBench: Record full session (300 s) and A/B testing; existing recordings remain untouched.
- Controllers: input detection, rumble and virtual controls.
- Diagnostics: current graphics experiments, timeline, exports.
- Advanced: original PPU generation, scaffold, individual compilation checks, O0 builds, empty boot, SPU discovery, historical input recovery and archived renderer experiments. Their implementations remain available.
- Settings: updates.

## Build monitor

Starting an optimized build switches to Build once. The monitor is inside its scrollable page, not a sibling competing with the main stack. Navigation stays visible; ongoing compilation still blocks new conflicting tasks. Cancel is in the persistent footer. Show log toggles a bounded log area. After completion, failure or cancellation, the final result stays on Build and all normal controls become available without restarting. Back to Overview is a navigation-only action and does not stop the build.

Browser launcher retains its single-page layout; runtime choices are filtered, older diagnostics grouped, and the monitor has bounded scrolling while active.

## Update

0.0.73 changes the launcher and runtime selection paths only; no new renderer, SPU/PPU or generated code modifications. No rebuild is needed if the 0.0.72 optimized runtime is already built. If upgrading from an earlier runtime, 0.0.72's experiment still requires its incremental optimized build. No local archives or recordings are deleted.

The Qt regression fixture exercises a small window, build navigation, cancellation and terminal states. Actual handheld layout and compilation remain subject to device testing.
