# Skyforged 0.0.8 — graphics output diagnostics (Linux)

Exit the launcher. Download and unpack this version separately and copy its contents over your existing Skyforged project, preserving local/. Start inside the same Distrobox development environment as before. No PPU/SPU regeneration, asset recopy or runtime rebuild is needed.

## First test
1. Select the existing linked lift-fixed run. Select Auto under SDL video driver.
2. Run Test SDL window. A 640x360 window should cycle red, green and blue twice.
3. Run Test Vulkan output. A separate 640x360 window should cycle the same colors twice, through a real Vulkan swapchain.
4. Tell us whether either window was visible. Successful API calls do not prove the compositor actually displayed the window.
5. Export diagnostics. The report now includes sdl_graphics_status.json and vulkan_graphics_status.json data if generated. Individual logs are in graphics-test/ under the selected lift.
6. If needed, repeat using X11 and Wayland separately. Auto lets SDL select a driver. Driver availability depends on the desktop session and container setup. The latest result of each test overwrites its previous result.

The tests compile a small independent C++17 program using pkg-config, SDL2 and Vulkan. They do not execute guest code or modify the existing runtime binary. Compilation requires the existing C++ toolchain and SDL2/Vulkan development packages; pkg-config must be on PATH.

## Boot with assets
Use the existing prepared asset-test workspace. Select the original verified 1.10 ELF, keep the same lift selected and choose 30/60/120/180/300 seconds. Run boot test with assets. The launcher explicitly sets PS3RECOMP_VK_WINDOW=1 because the pinned Vulkan implementation defaults to headless unless requested. It also disables fullscreen for these diagnostics. SDL driver and actual swapchain initialization are recorded from the runtime log. A software/headless fallback is not a successful window test.

The timeout is now tracked independently of the subprocess return code: the runner requests termination at the chosen deadline and escalates after five seconds if needed. A completed timed diagnostic is not a successful game boot. Manual cancellation may leave a partial log without a final report. Boot progress counts observed checkpoints, not gameplay percentage. Selected paths and settings are saved locally when starting an action; exported diagnostics do not include the preferences file.

## Remaining work
The missing raw SPU workload still needs entry/ABI and execution verification before registration. Unknown RSX methods and actual game frame presentation require additional runtime work. No guessed SPU entry, no RSX stub patches, and no automatic updater or Distrobox installer in this release. The independent graphics test is compile-checked by CI when dependencies are available; target device display verification must be performed by the user.
