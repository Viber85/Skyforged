# Guest shader diagnostics (0.0.10)

This version enables PS3RECOMP_VK_GUEST_PROGRAMS=1 for all native launches. The pinned upstream Vulkan backend additionally requires compiled glslang support. Dispatch is the recommended first experiment, because its pipeline creation explicitly requires guest shader initialization. X11 is recommended until the Wayland swapchain is repaired.

## First test after updating

In the existing launcher, select Check for updates, install 0.0.10, and wait for the new launcher URL. Preserve local/ and select the existing fixed lift. Select X11, Dispatch, 60 seconds, then Run boot test with assets. Do not rebuild unless the diagnostics indicate missing shader support.

Boot reports include shaders.requested, initialized, setup_failed, translation_errors, vulkan_creation_errors, pipeline creation event counts and distinct pipeline outcomes. The glslang_cmake_found and translation_build_flag fields describe generated CMake metadata, not necessarily the currently linked executable. Null means unknown. A guest shader initialization log is stronger evidence that the linked runtime actually initialized guest shaders. A successful pipeline handle is not proof of a rendered draw or gameplay. Failure events count pipeline creation log entries, not all dropped draws (upstream caches failed pipelines). Actual output remains separately sampled in frame.ppm every 30 eligible presents.

If initialization is not observed and translation support is missing, verify packages inside the same Distrobox:

    rpm -q glslang-devel spirv-tools-devel
    sudo dnf install -y glslang-devel spirv-tools-devel

Then use Build native runtime in the launcher (configuration plus incremental build), not a new PPU lift. New builds export compile_commands.json for verification. If glslang still is not found, inspect CMake output rather than reinstalling blindly.

Export diagnostics and provide boot.log, boot_status.json and frame.ppm if present. The shader error text remains in the raw local boot log, not the allowlisted JSON. Do not interpret host presentation FPS as gameplay performance.

Pending: additional raw SPU workload entry/ABI and registration, Wayland swapchain fix, runtime-level shader source capture if translational errors require it. This version does not modify the upstream runtime sources.
