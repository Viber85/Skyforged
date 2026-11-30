# Skyforged 0.0.3 — Linux Development Launcher

Extract the repository ZIP into a writable directory. From Dolphin, open a terminal in that directory and run:

```sh
bash start-launcher.sh
```

The launcher requires Python 3.10+ and a browser. Setup tools additionally requires Git, Python venv/pip, and an internet connection to GitHub and the Python package index. No sudo, system package installation, firmware download, or game upload is performed. KDialog is optional for file browsing; paste the full ELF path if unavailable. CMake and a C++ compiler are optional for the scaffold build.

1. Browse to your decrypted **1.10** EBOOT.elf (the updated executable, not the original 1.00).
2. Verify & analyze.
3. Setup / repair tools. The launcher installs the pinned ps3recomp into local/ps3recomp and dependencies into local/venv.
4. Run PPU & SPU analysis. Inspect the results before proceeding.
5. Generate PPU code once the probe succeeds. Keep compiler jobs at 2 initially; this is a build-time setting, not a game performance profile.
6. Open results to view the generated local reports and logs. Share status.json and redacted stage diagnostics only.

Build & test scaffold builds the existing C++ placeholder, not the game. It does not compile generated PPU code. The launcher does not yet lift SPU code, run the game, implement the renderer, or install an AppImage. The interface uses the local browser and binds to a randomly allocated loopback port with a session token. Exit launcher shuts down its server after tasks finish; closing the browser alone does not stop it. Cancel sends SIGTERM to the active subprocess group.

If setup was interrupted during clone/checkout, or an existing upstream checkout is at another revision, move local/ps3recomp aside and try setup again; it is never overwritten automatically. Existing venv dependency installation can be retried. All output is in ignored local/; keep it private.

Local smoke test: verified the launcher's HTTP endpoint, authorization, command orchestration with a test fixture, expected input hash, preflight gate and shutdown. Real upstream setup and lifting require on-device verification.
