# Launcher updater (0.0.9)

## One-time setup

Install 0.0.9 manually over the old source files, preserving local/. In a new Konsole tab:

    distrobox enter skyforged-dev
    sudo dnf install -y gh
    gh auth login --hostname github.com --web --git-protocol https
    gh auth status

Authenticate with the account that can read Viber85/Skyforged. Never paste the device code or a token into Skyforged or a chat. GitHub CLI manages authentication; its credential store depends on the environment. If gh cannot read the private repo, the updater reports an error without blocking other launcher functions.

Restart the launcher normally. It checks version.json at an exact commit on main, not GitHub Releases. The version manifest is the publication marker and must be bumped last when publishing a new version. The updater does not downgrade or reinstall an equal version. After confirmation it downloads the checked commit via authenticated GitHub API, stages and validates the package, checks Python syntax and launcher --help, backs up program files in local/updater/backup-*, replaces allowlisted files, and checks startup imports again. Exceptions during replacement trigger rollback. No local/ game data, builds, generated code, settings, or tools are overwritten; only updater staging and backup files are created there. No obsolete files are deleted. Do not interrupt power or terminate the process during installation. A backup can be restored manually if necessary; crash/power-loss recovery and rollback after a full interactive startup failure are not automated.

The launcher restarts from the same Python environment and prints a new local URL. If the browser does not open, open that URL manually. Update checks happen at startup and on demand; installation always requires confirmation. No automatic unattended installation. The impact field is descriptive; runtime/SPU/PPU rebuilds are not automatically executed.

## Frame diagnostics

Use X11 and Vtable first, then Dispatch (experimental) for comparison. Boot tests save the latest frame sampled every 30 backend presents as frame.ppm in the boot directory (overwritten per sample, not a series). The JSON report records capture success, dimensions and nonblack pixels. Missing capture may mean fewer than 30 eligible presents; it is not proof of no presentation. FPS log samples are retained in the report. Captures contain game imagery and stay local unless shared manually. No runtime rebuild required for 0.0.9. Wayland patch and raw SPU registration remain pending.
