"""Local benchmark checkpoints. Never swap, delete or overwrite a player's save."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import time

REL = Path("dev_hdd0/home/00000001/savedata")
TITLE = "BCES00078"
MAX_BYTES = 256 * 1024 * 1024
MAX_FILES = 4096

def manifest(root):
    if not root.is_dir() or root.is_symlink():
        raise ValueError("Save directory missing or unsafe")
    entries = []
    total = 0
    for p in sorted(root.rglob("*")):
        st = p.lstat()
        if stat.S_ISDIR(st.st_mode):
            continue
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("Save contains a symlink or special file")
        total += st.st_size
        if total > MAX_BYTES or len(entries) >= MAX_FILES:
            raise ValueError("Save exceeds checkpoint safety limits")
        entries.append([p.relative_to(root).as_posix(), st.st_size, hashlib.sha256(p.read_bytes()).hexdigest()])
    if not entries or not any(e[0].startswith(TITLE) and e[0].endswith("/PARAM.SFO") for e in entries):
        raise ValueError("No complete Heavenly Sword save (PARAM.SFO) found")
    return hashlib.sha256(json.dumps(entries,separators=(",",":")).encode()).hexdigest()

def source_for(run, boot_id):
    if not isinstance(boot_id,str) or not boot_id.startswith("boot-") or Path(boot_id).name != boot_id:
        raise ValueError("Invalid source boot")
    boot=run/boot_id
    if boot.is_symlink() or not boot.is_dir():
        raise ValueError("Invalid source boot directory")
    status=json.loads((boot/"session_status.json").read_text())
    if status.get("boot_id")!=boot_id or status.get("state")!="exited" or status.get("forced_kill"):
        raise ValueError("Choose a finished, non-forced boot")
    root=boot/"gamedata"
    for part in REL.parts:
        if root.is_symlink():
            raise ValueError("Unsafe save path")
        root=root/part
    return root

def candidates(run):
    result=[]
    for boot in sorted(run.glob("boot-*"),reverse=True):
        try:
            root=source_for(run,boot.name)
            if root.is_dir() and not root.is_symlink() and any(p.is_file() for p in root.glob(TITLE+"*/PARAM.SFO")):
                result.append(boot.name)
        except (OSError,ValueError,TypeError):
            continue
        if len(result)>=30:
            break
    return result

def current(run):
    root=run/"benchmark_checkpoint"
    pointer=root/"current.json"
    if not pointer.is_file():
        return None
    meta=json.loads(pointer.read_text())
    key=meta.get("id","")
    if not isinstance(key,str) or len(key)!=64 or any(c not in "0123456789abcdef" for c in key):
        raise ValueError("Invalid checkpoint identifier")
    if root.is_symlink() or (root/key).is_symlink():
        raise ValueError("Unsafe checkpoint directory")
    return meta

def pin(run,boot_id):
    src=source_for(run,boot_id)
    key=manifest(src)
    root=run/"benchmark_checkpoint"
    root.mkdir(mode=0o700,exist_ok=True)
    if root.is_symlink():
        raise ValueError("Unsafe checkpoint directory")
    dest=root/key
    if dest.exists():
        if dest.is_symlink() or manifest(dest/"savedata")!=key:
            raise ValueError("Existing checkpoint is corrupt")
    else:
        with tempfile.TemporaryDirectory(dir=root,prefix=".capture-") as tmp:
            stage=Path(tmp)/"checkpoint"
            stage.mkdir(mode=0o700)
            shutil.copytree(src,stage/"savedata",symlinks=True)
            if manifest(stage/"savedata")!=key or manifest(src)!=key:
                raise ValueError("Save changed during capture")
            stage.rename(dest)
    meta={"id":key,"source_boot":boot_id,"created":time.strftime("%Y-%m-%d %H:%M:%S"),"scene_verified":False}
    with tempfile.NamedTemporaryFile(mode="w",dir=root,prefix=".current-",delete=False) as f:
        tmp=Path(f.name)
        json.dump(meta,f)
    try:
        tmp.replace(root/"current.json")
    finally:
        tmp.unlink(missing_ok=True)
    return meta

def prepare(run,out,key):
    meta=current(run)
    if not meta or meta["id"]!=key:
        raise ValueError("Pinned checkpoint changed; restart benchmark")
    src=run/"benchmark_checkpoint"/key/"savedata"
    if manifest(src)!=key:
        raise ValueError("Pinned checkpoint failed integrity check")
    dest=out/"gamedata"/REL
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copytree(src,dest,symlinks=True)
    if manifest(dest)!=key or manifest(src)!=key:
        raise ValueError("Checkpoint copy failed integrity check")
    return {"id":key,"source_boot":meta["source_boot"],"isolated":True,"initial_hash_verified":True}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    p.add_argument("boot")
    a=p.parse_args()
    try:
        meta=pin(a.run.resolve(strict=True),a.boot)
        print("Benchmark checkpoint pinned: "+meta["id"][:12]+" from "+meta["source_boot"],flush=True)
    except (OSError,ValueError,TypeError) as e:
        p.exit(1,str(e)+"\n")

if __name__=="__main__":
    main()
