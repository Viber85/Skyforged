"""Install only application sources; reuse old workspace in place."""
import os,sys,json,shutil,tempfile,subprocess
from pathlib import Path
from PySide6.QtWidgets import QApplication,QFileDialog,QMessageBox
def main():
    source=Path(sys.argv[1]).resolve()
    app=QApplication([])
    base=Path(os.environ.get("XDG_DATA_HOME",Path.home()/".local/share"))/"skyforged-dev"
    cfg=base/"workspace.json"
    previous=None
    try:previous=Path(json.loads(cfg.read_text())["workspace"])
    except (OSError,ValueError,KeyError):pass
    if previous and previous.is_dir():root=previous
    else:
        suggested=Path.home()/"Documents"/"Skyforged dev"
        if not suggested.is_dir():suggested=Path.home()
        choice=QFileDialog.getExistingDirectory(None,"Select existing Skyforged folder (preserves local builds) or an empty folder",str(suggested))
        if not choice:return
        root=Path(choice).resolve()
    if root==source or root in source.parents or source in root.parents:
        QMessageBox.critical(None,"Skyforged","Choose a separate writable workspace.");return
    if not (root/"version.json").exists() and any(root.iterdir()):
        QMessageBox.critical(None,"Skyforged","Choose an existing Skyforged folder or an empty folder.");return
    # Reuse the updater's atomic replacement and symlink protection.
    sys.path.insert(0,str(source/"tools"))
    import updater
    current=updater.installed(root) if (root/"version.json").is_file() else None
    latest=updater.installed(source)
    if current is None or updater.version_tuple(current["version"])<updater.version_tuple(latest["version"]):
        files=[p.relative_to(source).as_posix() for p in source.rglob("*") if p.is_file() and updater.allowed(p.relative_to(source).as_posix())]
        targets={r:updater.safe_target(root,r) for r in files}
        work=root/"local"/"updater"
        if work.is_symlink() or work.parent.is_symlink():raise ValueError("Unsafe workspace")
        work.mkdir(parents=True,exist_ok=True)
        backup=Path(tempfile.mkdtemp(prefix="portable-backup-",dir=work))
        existing=set()
        for r,t in targets.items():
            if t.is_file():
                dest=backup/r;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(t,dest);existing.add(r)
        changed=[]
        try:
            for r in sorted(files,key=lambda r:(r=="version.json",r)):
                changed.append(r);updater.replace(source/r,targets[r])
        except BaseException:
            for r in reversed(changed):
                if r in existing:updater.replace(backup/r,targets[r])
                else:targets[r].unlink(missing_ok=True)
            raise
    cfg.write_text(json.dumps({"workspace":str(root)}))
    # A distrobox venv may contain absolute interpreter paths that do not exist on host.
    # Preserve it; create a portable one only when the old executable cannot start.
    venv=root/"local"/"venv"
    py=venv/"bin"/"python"
    if venv.exists():
        try: ok=subprocess.run([str(py),"-c","import sys"],capture_output=True,timeout=10).returncode==0
        except (OSError,subprocess.TimeoutExpired):ok=False
        if not ok:
            name=venv.with_name("venv.pre-portable")
            if name.exists():raise ValueError("Existing venv backup; resolve manually")
            venv.rename(name)
    os.chdir(root)
    os.execv(sys.executable,[sys.executable,str(root/"tools"/"launcher.py"),"--desktop"])
if __name__=="__main__":
    try:main()
    except Exception as e:
        app=QApplication.instance() or QApplication([])
        QMessageBox.critical(None,"Skyforged Dev",str(e))
        sys.exit(1)
