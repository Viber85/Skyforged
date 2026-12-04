"""Opt-in Linux affinity of the host RSX frame-clock thread only."""
import os
import re
from pathlib import Path
from spu_event_patch import once, write_if_changed

PROFILE = "rsx-frame-clock-affinity-v1"
ENV = "SKY_RSX_AFFINITY_CPU"
MARK = "// SKYFORGED_RSX_AFFINITY_V1"
HELPER = r'''
// SKYFORGED_RSX_AFFINITY_V1
#if defined(__linux__)
#include <sched.h>
#include <errno.h>
static void sky_rsx_affinity()
{
    const char* opt = getenv("SKY_RSX_AFFINITY_CPU");
    if (!opt || !*opt) return;
    char* end = nullptr;
    long cpu = strtol(opt, &end, 10);
    if (*end || cpu < 0 || cpu >= CPU_SETSIZE) {
        fprintf(stderr, "[sky-affinity] invalid CPU\n");
        return;
    }
    cpu_set_t before, target, after;
    CPU_ZERO(&before); CPU_ZERO(&target); CPU_ZERO(&after);
    int rc = sched_getaffinity(0, sizeof(before), &before);
    int err = rc ? errno : 0;
    int count = rc ? 0 : CPU_COUNT(&before);
    if (!rc && !CPU_ISSET(cpu, &before)) { rc = -1; err = EINVAL; }
    if (!rc) {
        CPU_SET(cpu, &target);
        rc = sched_setaffinity(0, sizeof(target), &target);
        if (rc) err = errno;
    }
    if (!rc) { rc = sched_getaffinity(0, sizeof(after), &after); if (rc) err = errno; }
    int verified = !rc && CPU_COUNT(&after)==1 && CPU_ISSET(cpu, &after);
    fprintf(stderr, "[sky-affinity] cpu=%ld before=%d verified=%d errno=%d\n",
            cpu, count, verified, err);
}
#else
static void sky_rsx_affinity() {}
#endif
'''

def transform(src):
    if MARK in src:
        if src.count("if (rsx_ok) sky_rsx_affinity();") != 1:
            raise ValueError("Incomplete RSX affinity overlay")
        return src
    src = once(src, "static DWORD WINAPI frame_clock(LPVOID)\n{",
               HELPER + "\nstatic DWORD WINAPI frame_clock(LPVOID)\n{")
    return once(src, '    unsigned  last_flip = 0;',
                '    if (rsx_ok) sky_rsx_affinity();\n    unsigned  last_flip = 0;')


def prepare(port):
    main = port / "main.cpp"
    write_if_changed(main, transform(main.read_text()))


def choose_cpu(allowed=None, sysfs=Path("/sys/devices/system/cpu")):
    """Prefer highest advertised max frequency, then lowest allowed CPU ID."""
    cpus = sorted(os.sched_getaffinity(0) if allowed is None else allowed)
    cpus = [c for c in cpus if 0 <= c < 1024]
    if len(cpus) < 2:
        raise ValueError("RSX affinity requires at least two allowed CPUs")
    def frequency(cpu):
        try:
            return int((sysfs / f"cpu{cpu}/cpufreq/cpuinfo_max_freq").read_text())
        except (OSError, ValueError):
            return 0
    return max(cpus, key=lambda cpu: (frequency(cpu), -cpu))


def summarize(lines):
    for line in lines:
        match = re.search(r"\[sky-affinity\] cpu=(\d+) before=(\d+) verified=(\d+) errno=(\d+)", line)
        if match:
            cpu, before, verified, err = map(int, match.groups())
            return dict(cpu=cpu, before=before, verified=bool(verified), errno=err)
    return {}
