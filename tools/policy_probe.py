"""Local-only experimental lift of the observed Heavenly Sword SPURS policy module."""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from boot_probe import verified_elf, extract_workload, FP, SIZE, ADDR
from validate_build import completed_run, check_upstream, write_report
from progress import progress

BASE = 0xA00
IMAGE_ID = 4
PREFIX = "hs_policy_"
REGISTRATION = """#include "spu_workload.h"
extern void spu_begin_image(int image_id);
extern void hs_policy_spu_recomp_register(void);
extern void hs_policy_spu_func_00000A00(spu_context*);
__attribute__((constructor)) static void hs_register_policy(void)
{
    spu_begin_image(4);
    hs_policy_spu_recomp_register();
    spu_workload_register_img(0x6B514E2ED3D9A6C6ULL,
        hs_policy_spu_func_00000A00, 4, "hs_observed_policy");
    spu_begin_image(0);
}
"""


def generate(run, upstream, elf):
    check_upstream(upstream)
    report = dict(result="started", address=hex(ADDR), fingerprint=hex(FP), size=SIZE,
                  load_base=hex(BASE), entry_candidate=hex(BASE), image_id=IMAGE_ID,
                  extracted=False, lifted=False, registered_source=False, execution_verified=False)
    try:
        _, data = verified_elf(elf)
        raw, offset = extract_workload(data)
        report.update(extracted=True, file_offset=hex(offset), raw_sha256=hashlib.sha256(raw).hexdigest())
        original = run / "spu_lifted"
        if not (original / "spu_workloads.c").is_file() or len(list(original.glob("*/spu_recomp.c"))) != 3:
            raise ValueError("Generate the original three embedded SPU images first.")
        if (original / "jobmods_register.c").exists() or re.search(r"spu_begin_image\s*\(\s*4\s*\)", (original / "spu_workloads.c").read_text()):
            raise ValueError("Unexpected existing image ID 4 or job registry; refusing to overwrite.")
        target = run / "spu_policy_candidate"
        if target.exists():
            raise ValueError("Candidate already exists. Reuse it or rename it before generating again.")
        progress(1, 4, "Verified raw policy bytes against known fingerprint")
        sys.path.insert(0, str(upstream / "tools"))
        from find_spu_functions import detect_functions
        from build_spu_workloads import debase_includes
        bounds, (_, base, length) = detect_functions(raw, base_override=BASE, raw=True)
        if base != BASE or length != SIZE or not any(a == BASE for a,b in bounds):
            raise ValueError("Policy entry not discovered at expected base.")
        report.update(function_candidates=len(bounds), covered_bytes=sum(b-a for a,b in bounds))
        progress(2, 4, "Discovered candidate local-store function boundaries")
        with tempfile.TemporaryDirectory(prefix="policy-", dir=run) as temp:
            temp = Path(temp)
            (temp / "policy.bin").write_bytes(raw)
            (temp / "functions.json").write_text(json.dumps([{"start":a,"end":b} for a,b in bounds]))
            staged = temp / "candidate"
            shutil.copytree(original, staged)
            dest = staged / "hs_policy"
            dest.mkdir()
            subprocess.run([sys.executable, str(upstream/"tools/spu_lifter.py"), str(temp/"policy.bin"),
                            "--base", hex(BASE), "--functions", str(temp/"functions.json"),
                            "--symbol-prefix", PREFIX, "--return-entries", "--merge-chunks",
                            "--report", str(dest/"lift_report.json"), "-o", str(dest)], check=True)
            for name in ("spu_recomp.c","spu_recomp.h"):
                if not (dest/name).is_file():
                    raise RuntimeError("Missing lifted source: "+name)
                debase_includes(str(dest/name))
            header = (dest/"spu_recomp.h").read_text()
            if "hs_policy_spu_func_00000A00" not in header or "hs_policy_spu_recomp_register" not in header:
                raise RuntimeError("Expected candidate entry or registry symbol not generated.")
            report["lifted"] = True
            progress(3, 4, "Lifted policy candidate and verified entry symbol")
            (staged/"jobmods_register.c").write_text(REGISTRATION)
            staged.rename(target)
        report.update(registered_source=True, result="completed")
        progress(4,4,"Experimental registry source generated; build and execution not verified")
    except Exception as e:
        report.update(result="failed", error=str(e))
        raise
    finally:
        write_report(run,"policy_status.json",report)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    p.add_argument("--upstream",type=Path,required=True)
    p.add_argument("--elf",required=True)
    a=p.parse_args()
    progress(0,4,"Verify input and pinned upstream")
    generate(completed_run(a.run),a.upstream.resolve(),a.elf)


if __name__=="__main__":
    main()
