"""Authenticated, commit-pinned launcher updater. Never installs into local/."""
import argparse
import ast
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from progress import progress

REPO = "Viber85/Skyforged"
VERSION_FILE = "version.json"
ROOT = Path(__file__).resolve().parents[1]
ROOT_FILES = {"README.md", "CMakeLists.txt", "start-launcher.sh", ".gitignore", VERSION_FILE}
DIRS = {"tools", "src", "tests", "docs", ".github"}
REQUIRED = {"tools/launcher.py", "tools/updater.py", "tools/progress.py",
            "tools/boot_probe.py", "start-launcher.sh", VERSION_FILE}
MAX_SIZE = 32 * 1024 * 1024


def version_tuple(v):
    if not isinstance(v, str) or not re.fullmatch(r"\d{1,5}\.\d{1,5}\.\d{1,5}", v):
        raise ValueError("Invalid launcher version")
    return tuple(map(int, v.split(".")))


def metadata(raw):
    obj = json.loads(raw)
    version_tuple(obj["version"])
    if obj.get("impact") not in ("launcher", "runtime", "spu", "ppu"):
        raise ValueError("Invalid update impact")
    return {"version": obj["version"], "impact": obj["impact"],
            "notes": str(obj.get("notes", ""))[:2000]}


def installed(root=ROOT):
    return metadata((root / VERSION_FILE).read_text())


def gh(args, output=None):
    if not shutil.which("gh"):
        raise RuntimeError("GitHub CLI is missing. Install GitHub CLI or use the Skyforged Dev portable toolchain, then run gh auth login.")
    env = os.environ.copy()
    env["GH_PROMPT_DISABLED"] = "1"
    env["GH_HOST"] = "github.com"
    result = subprocess.run(["gh", "api", "--hostname", "github.com", *args],
                            stdout=output if output is not None else subprocess.PIPE,
                            stderr=subprocess.DEVNULL, env=env, timeout=90)
    if result.returncode:
        raise RuntimeError("GitHub request failed. Check connection and gh auth status in the launcher environment.")
    return result.stdout


def check(root=ROOT):
    current = installed(root)
    head = json.loads(gh([f"repos/{REPO}/commits/main", "--jq", "{sha: .sha}"]))["sha"]
    if not re.fullmatch(r"[a-f0-9]{40}", head):
        raise ValueError("Invalid GitHub commit")
    raw = gh([f"repos/{REPO}/contents/{VERSION_FILE}?ref={head}",
              "-H", "Accept: application/vnd.github.raw+json"])
    latest = metadata(raw)
    return dict(installed=current["version"], latest=latest["version"],
                available=version_tuple(latest["version"]) > version_tuple(current["version"]),
                commit=head, impact=latest["impact"], notes=latest["notes"])


def allowed(path):
    p = PurePosixPath(path)
    if p.is_absolute() or any(x in (".", "..") for x in p.parts):
        return False
    if len(p.parts) == 1:
        return p.name in ROOT_FILES
    if p.parts[0] not in DIRS:
        return False
    if p.parts[0] == ".github":
        return len(p.parts) == 3 and p.parts[1] == "workflows" and p.suffix in (".yml", ".yaml")
    return p.suffix in (".py", ".cpp", ".c", ".h", ".hpp", ".md", ".txt", ".json", ".sh")


def extract(archive, stage):
    found = set()
    prefixes = set()
    total = 0
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            p = PurePosixPath(info.filename)
            if p.is_absolute() or ".." in p.parts or "\\" in info.filename or not p.parts:
                raise ValueError("Unsafe update archive path")
            prefixes.add(p.parts[0])
            if info.is_dir():
                continue
            if len(p.parts) < 2:
                raise ValueError("Unexpected archive layout")
            rel = "/".join(p.parts[1:])
            if not allowed(rel) or rel in found:
                raise ValueError("Unexpected or duplicate archive file: " + rel)
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_IFMT(mode) not in (0, stat.S_IFREG):
                raise ValueError("Non-regular update file")
            total += info.file_size
            if total > MAX_SIZE:
                raise ValueError("Update archive exceeds size limit")
            dest = stage / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(z.read(info))
            dest.chmod(0o755 if mode & 0o111 or rel == "start-launcher.sh" else 0o644)
            found.add(rel)
    if len(prefixes) != 1 or not REQUIRED <= found:
        raise ValueError("Incomplete update package")
    return found


def safe_target(root, rel):
    target = root / rel
    for p in (target, *target.parents):
        if p == root:
            break
        if p.is_symlink():
            raise ValueError("Symlink in update destination: " + rel)
    if target.exists() and not target.is_file():
        raise ValueError("Non-file update destination: " + rel)
    return target


def replace(src, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".skyforged-", dir=dest.parent)
    os.close(fd)
    tmp = Path(name)
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def install(root=ROOT, expected=None):
    root = root.resolve()
    progress(0, 5, "Check authenticated update")
    info = check(root)
    if not info["available"]:
        raise RuntimeError("No newer published version")
    if expected and info["commit"] != expected:
        raise RuntimeError("Update changed; check again before installing")
    work = root / "local" / "updater"
    if work.is_symlink() or work.parent.is_symlink():
        raise ValueError("Unsafe updater workspace")
    work.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="stage-", dir=work) as d:
        base = Path(d)
        archive = base / "update.zip"
        stage = base / "package"
        stage.mkdir()
        progress(1, 5, "Download exact GitHub commit")
        with archive.open("wb") as f:
            gh([f"repos/{REPO}/zipball/{info['commit']}"], output=f)
        if archive.stat().st_size > MAX_SIZE:
            raise ValueError("Update download exceeds size limit")
        files = extract(archive, stage)
        if installed(stage)["version"] != info["latest"]:
            raise ValueError("Downloaded version does not match checked version")
        progress(2, 5, "Validate package and launcher")
        for p in stage.rglob("*.py"):
            ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        subprocess.run([sys.executable, "-B", str(stage / "tools/launcher.py"), "--help"],
                       cwd=stage, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=20)
        targets = {rel: safe_target(root, rel) for rel in files}
        backup = Path(tempfile.mkdtemp(prefix="backup-" + info["installed"] + "-", dir=work))
        existing = set()
        for rel, target in targets.items():
            if target.is_file():
                dest = backup / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, dest)
                existing.add(rel)
        (backup / "restore.json").write_text(json.dumps({"files": sorted(files), "existing": sorted(existing)}))
        progress(3, 5, "Backup complete; install program files")
        changed = []
        try:
            for rel in sorted(files, key=lambda x: (x == VERSION_FILE, x)):
                changed.append(rel)
                replace(stage / rel, targets[rel])
            progress(4, 5, "Verify installed launcher")
            subprocess.run([sys.executable, "-B", str(root / "tools/launcher.py"), "--help"],
                           cwd=root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           check=True, timeout=20)
        except BaseException:
            for rel in reversed(changed):
                if rel in existing:
                    replace(backup / rel, targets[rel])
                else:
                    targets[rel].unlink(missing_ok=True)
            raise
        progress(5, 5, "Update installed; restart launcher")
        print("Backup: " + str(backup), flush=True)
        print("Installed " + info["latest"] + "; impact: " + info["impact"], flush=True)
        return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["check", "install"])
    parser.add_argument("--commit")
    a = parser.parse_args()
    try:
        if a.action == "check":
            print(json.dumps(check()))
        else:
            install(expected=a.commit)
    except (OSError, ValueError, RuntimeError, KeyError, subprocess.SubprocessError) as e:
        parser.exit(1, "Updater: " + str(e) + "\n")


if __name__ == "__main__":
    main()
