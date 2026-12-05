#!/usr/bin/env python3
"""Skyforged Linux development launcher. Local browser, no cloud services."""
import argparse
import hmac
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import threading
import tempfile
import virtual_pad
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from progress import parse_progress, progress
from export_diagnostics import export
import updater
import benchmark_checkpoint
from runtime_registry import RUNTIMES, available_runtimes

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / 'local'
UPSTREAM = LOCAL / 'ps3recomp'
PYTHON = LOCAL / 'venv/bin/python'
PIN = 'e85647a33ce5f9391788f0e3f52ab395a7fe6a89'
TOKEN = secrets.token_urlsafe(32)
LOCK = threading.Lock()
STATE = dict(busy=False, action='', result='Idle', log='', run='', progress=None, started=0, elapsed=0)
HISTORY = {}
PREFERENCES = {}
UPDATE = dict(status='Checking', available=False, installed=updater.installed()['version'])
RESTART = False


def check_update():
    with LOCK:
        UPDATE.update(status='Checking', available=False)
    try:
        info = updater.check()
        with LOCK:
            UPDATE.update(info, status='Update available' if info['available'] else 'Up to date')
    except Exception as error:
        with LOCK:
            UPDATE.update(status=str(error), available=False)


def install_update(commit):
    try:
        command([sys.executable, ROOT / 'tools/updater.py', 'install', '--commit', commit])
        with LOCK:
            UPDATE.update(status='Installed. Restarting launcher…', available=False, restart=True)
            STATE['result'] = 'Completed'
    except Exception as error:
        append(str(error) + '\n')
        with LOCK:
            UPDATE.update(status='Update failed. See process log.', available=False)
            STATE['result'] = 'Failed'
    finally:
        with LOCK:
            STATE['busy'] = False
            STATE['elapsed'] = round(time.monotonic() - STATE['started'])
# pairs, learn menu, experiment (None preserves CLI default)
AUTOBENCH_SPECS = {
    'autobench-learn': (1, True, None),
    'autobench': (1, False, None),
    'autobench-repeat': (3, False, None),
    'autobench-vertex-worker': (1, False, "vertex-worker"),
    'autobench-pipeline-memo': (1, False, "pipeline-memo"),
    'autobench-descriptor-memo': (1, False, "descriptor-memo"),
    'autobench-single-present': (1, False, "single-present"),
    'autobench-single-repeat': (3, False, "single-present"),
    'autobench-single-pipeline': (1, False, "single-pipeline"),
    'autobench-single-batch': (1, False, "single-batch"),
    'autobench-gpu-timestamp': (1, False, "gpu-timestamp"),
    'autobench-vertex-stage': (1, False, "vertex-stage"),
    'autobench-snorm-simd': (1, False, "snorm-simd"),
    'autobench-packed-simd': (1, False, "packed-simd"),
    'autobench-remap-fast': (1, False, "remap-fast"),
    'autobench-affinity': (1, False, "affinity"),
    'autobench-vertex-reuse': (1, False, "vertex-reuse"),
}
AUTOBENCH_ACTIONS = tuple(AUTOBENCH_SPECS)


def autobench_options(action, checkpoint_mode):
    pairs, learn, experiment = AUTOBENCH_SPECS[action]
    args = ['--pairs', pairs]
    if learn:
        args.append('--learn-menu')
    if checkpoint_mode == 'fresh':
        args.append('--no-checkpoint')
    if experiment is not None:
        args.extend(['--experiment', experiment])
    return args

ACTIONS = ('checkpoint-pin','autobench-history') + AUTOBENCH_ACTIONS + ('analyze','setup','probe','lift','lift-fixed','build','validate','spu','compile-first','compile-all','runtime-configure','runtime-build','policy-generate','policy-build','optimized-build','next-build','next-boot','next-launch','prepare-assets','boot-empty','boot-assets','launch-game','extract-workload','graphics-sdl','graphics-vulkan','controller-test','controller-rumble','export')
RUN_ACTIONS = ('checkpoint-pin','autobench-history') + AUTOBENCH_ACTIONS + ('validate','spu','compile-first','compile-all','runtime-configure','runtime-build','policy-generate','policy-build','optimized-build','next-build','next-boot','next-launch','prepare-assets','boot-empty','boot-assets','launch-game','extract-workload','graphics-sdl','graphics-vulkan','controller-test','controller-rumble','export')
BOOT_ACTIONS = ('prepare-assets','boot-empty','boot-assets','launch-game','extract-workload')
PROC = None
PAD_PATH = None
CANCEL = threading.Event()


def append(line):
    with LOCK:
        p = parse_progress(line)
        if p:
            STATE['progress'] = p
        else:
            STATE['log'] = (STATE['log'] + line)[-32000:]


def command(args):
    global PROC
    if CANCEL.is_set():
        raise RuntimeError('Cancelled')
    append('$ ' + ' '.join(map(str, args)) + '\n')
    with LOCK:
        if CANCEL.is_set():
            raise RuntimeError('Cancelled')
        PROC = subprocess.Popen(list(map(str, args)), cwd=ROOT, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors='replace',
                                bufsize=1, start_new_session=True)
        proc = PROC
    try:
        for line in proc.stdout:
            append(line)
        code = proc.wait()
        if code:
            raise RuntimeError(f'Command failed (exit {code})')
        if CANCEL.is_set():
            raise RuntimeError('Cancelled')
    finally:
        with LOCK:
            PROC = None


def setup():
    if not shutil.which('git'):
        raise RuntimeError('Git is not installed or not on PATH.')
    if not UPSTREAM.exists():
        command(['git', 'clone', '--no-checkout', 'https://github.com/sp00nznet/ps3recomp.git', UPSTREAM])
        command(['git', '-C', UPSTREAM, 'checkout', '--detach', PIN])
    else:
        revision = subprocess.check_output(['git', '-C', str(UPSTREAM), 'rev-parse', 'HEAD'], text=True).strip()
        if revision != PIN:
            raise RuntimeError('Existing local/ps3recomp is not at the pinned revision. Move it aside and retry.')
    dirty = subprocess.check_output(['git', '-C', str(UPSTREAM), 'status', '--porcelain', '--untracked-files=no'], text=True).strip()
    if dirty:
        raise RuntimeError('Upstream has modified tracked files. Use a clean checkout.')
    if not PYTHON.is_file():
        command([sys.executable, '-m', 'venv', LOCAL / 'venv'])
    command([PYTHON, '-m', 'pip', 'install', '-r', UPSTREAM / 'requirements.txt'])
    (LOCAL / 'toolchain-ready').write_text(PIN, encoding='utf-8')


def ready():
    marker = LOCAL / 'toolchain-ready'
    return PYTHON.is_file() and (UPSTREAM / 'tools/ppu_loader.py').is_file() and marker.is_file() and marker.read_text(encoding='utf-8') == PIN


def worker(action, path, jobs, selected_run='', disc='', update='', seconds=30, driver='auto', engine='vtable', variant='baseline', detailed='on', checkpoint_boot='', checkpoint_mode='pinned'):
    global PAD_PATH
    try:
        LOCAL.mkdir(exist_ok=True)
        if action == 'setup':
            setup()
        elif action in RUN_ACTIONS:
            run = Path(selected_run).resolve(strict=True)
            if not run.is_relative_to(LOCAL.resolve()):
                raise ValueError('Select a local lift result.')
            with LOCK:
                STATE['run'] = str(run)
            if action == 'export':
                export(run)
                append('Exported skyforged_diagnostics.json and latest boot diagnostics ZIP (if a boot exists)\n')
            elif action in ('graphics-sdl','graphics-vulkan'):
                command([sys.executable, ROOT / 'tools/graphics_probe.py', run, action.split('-')[1], '--driver', driver])
            elif action in ('controller-test','controller-rumble'):
                args = [sys.executable, ROOT / 'tools/controller_probe.py', run]
                if action == 'controller-rumble':
                    args.append('--rumble')
                command(args)
            elif action == 'policy-generate':
                if not ready():
                    raise RuntimeError('Run Setup tools first.')
                command([PYTHON, ROOT / 'tools/policy_probe.py', run, '--upstream', UPSTREAM, '--elf', path])
            elif action == 'checkpoint-pin':
                command([sys.executable, ROOT / 'tools/benchmark_checkpoint.py', run, checkpoint_boot])
            elif action == 'autobench-history':
                command([sys.executable, ROOT / 'tools/autobench_history.py', run])
            elif action in AUTOBENCH_ACTIONS:
                if action != 'autobench-learn' and seconds not in (180,300):
                    raise ValueError('AutoBench needs a 180 or 300 second boot duration.')
                with tempfile.TemporaryDirectory(prefix='pad-', dir=LOCAL) as directory:
                    pad = Path(directory) / 'pad.txt'
                    pad.touch(mode=0o600)
                    with LOCK:
                        PAD_PATH = pad
                    try:
                        command([sys.executable, ROOT / 'tools/autobench.py', run, '--elf', path,
                                 '--seconds', seconds, '--driver', driver, '--pad-file', pad,
                                 ] + autobench_options(action, checkpoint_mode))
                    finally:
                        with LOCK:
                            PAD_PATH = None
            elif action in BOOT_ACTIONS:
                args = [sys.executable, ROOT / 'tools/boot_probe.py', action, run, '--elf', path, '--disc', disc, '--update', update, '--seconds', seconds, '--driver', driver, '--engine', engine, '--variant', variant]
                if detailed == 'on':
                    args.append('--detailed')
                elif detailed == 'crash':
                    args.append('--crash-debug')
                elif detailed == 'crash-spurs':
                    args.extend(['--crash-debug','--real-admission'])
                elif detailed == 'spurs':
                    args.append('--real-admission')
                elif detailed == 'rsx-inflight-test':
                    args.extend(['--real-admission','--rsx-inflight-test'])
                elif detailed == 'rsx-vertex-test':
                    args.extend(['--real-admission','--rsx-vertex-test'])
                elif detailed == 'rsx-color-retire-test':
                    args.extend(['--real-admission','--rsx-color-retire-test'])
                elif detailed == 'rsx-profiler':
                    args.extend(['--real-admission','--rsx-profiler'])
                elif detailed == 'fast-spu-discovery':
                    args.extend(['--real-admission','--fast-spu-discovery'])
                elif detailed == 'rsx-texture-retire-test':
                    args.extend(['--real-admission','--rsx-texture-retire-test'])
                elif detailed == 'rsx-color-init-test':
                    args.extend(['--real-admission','--rsx-color-init-test'])
                elif detailed == 'rsx-snapshot-batch-test':
                    args.extend(['--real-admission','--rsx-snapshot-batch-test'])
                elif detailed == 'rsx-batch-1024-test':
                    args.extend(['--real-admission','--rsx-batch-1024-test'])
                elif detailed == 'rsx-present-thread-test':
                    args.extend(['--real-admission','--rsx-present-thread-test'])
                elif detailed == 'rsx-direct-test':
                    args.extend(['--real-admission','--rsx-direct-test'])
                elif detailed == 'rsx-batch-test':
                    args.extend(['--real-admission','--rsx-batch-test'])
                elif detailed == 'timeline-test':
                    args.extend(['--real-admission','--timeline-test'])
                elif detailed == 'low-latency-test':
                    args.extend(['--real-admission','--low-latency-test'])
                elif detailed == 'performance-test':
                    args.extend(['--real-admission','--performance-test'])
                elif detailed == 'dma-source':
                    args.extend(['--real-admission','--dma-source'])
                elif detailed == 'quiet-stall':
                    args.extend(['--real-admission','--quiet-stall'])
                if action in ('boot-empty','boot-assets','launch-game'):
                    with tempfile.TemporaryDirectory(prefix='pad-', dir=LOCAL) as directory:
                        pad = Path(directory) / 'pad.txt'
                        pad.touch(mode=0o600)
                        with LOCK:
                            PAD_PATH = pad
                        try:
                            command(args + ['--pad-file', pad])
                        finally:
                            with LOCK:
                                PAD_PATH = None
                else:
                    command(args)
            elif action in ('next-boot','next-launch'):
                command([sys.executable, ROOT / 'tools/next_boot.py', run, '--elf', path, '--seconds', str(seconds if action=='next-boot' else 0), '--driver', driver])
            elif action == 'next-build':
                command([sys.executable, ROOT / 'tools/next_runtime.py', run, '--jobs', str(jobs)])
            elif action in ('runtime-configure', 'runtime-build', 'policy-build', 'optimized-build'):
                args = [sys.executable, ROOT / 'tools/runtime_probe.py', run, '--upstream', UPSTREAM]
                if action in ('runtime-build', 'policy-build', 'optimized-build'):
                    args.append('--build')
                if action in ('policy-build','optimized-build'):
                    args.append('--policy')
                if action == 'optimized-build':
                    if not ready():
                        raise RuntimeError('Run Setup tools first.')
                    args[0] = PYTHON
                    args.extend(['--optimized','--jobs',str(jobs),'--elf',path])
                command(args)
            else:
                py = PYTHON if action == 'spu' else sys.executable
                if action == 'spu' and not ready():
                    raise RuntimeError('Run Setup tools first.')
                command([py, ROOT / 'tools/validate_build.py', action, run, '--upstream', UPSTREAM])
        elif action == 'build':
            if not shutil.which('cmake'):
                raise RuntimeError('CMake is missing. This optional scaffold build requires CMake and a C++ compiler.')
            command(['cmake', '-S', ROOT, '-B', LOCAL / 'build', '-DCMAKE_BUILD_TYPE=Release'])
            command(['cmake', '--build', LOCAL / 'build', '--parallel', jobs])
            command(['ctest', '--test-dir', LOCAL / 'build', '--output-on-failure'])
        else:
            elf = Path(path).expanduser().resolve(strict=True)
            if not elf.is_file():
                raise ValueError('Select the decrypted EBOOT.elf file.')
            out = LOCAL / (action + '-' + time.strftime('%Y%m%d-%H%M%S') + '-' + secrets.token_hex(3))
            with LOCK:
                STATE['run'] = str(out)
            if action == 'analyze':
                command([sys.executable, ROOT / 'tools/analyze.py', elf, '--output', out / 'report.json'])
                report = json.loads((out / 'report.json').read_text())
                append('Detected build: ' + str(report.get('known_build') or 'Unknown') + '\n')
                if report.get('known_build') != 'BCES00078 01.10':
                    append('This build is not supported for recompilation. Select update 1.10.\n')
                append('SHA-256: ' + report['sha256'] + '\n')
                append('Embedded SPU candidates: ' + str(len(report['embedded_spu_candidates'])) + '\n')
            else:
                if not ready():
                    raise RuntimeError('Run Setup tools first.')
                args = [PYTHON, ROOT / 'tools/recompile.py', elf, '--upstream', UPSTREAM, '--output', out, '--jobs', min(8,jobs)]
                if action in ('lift', 'lift-fixed'):
                    args.append('--lift')
                if action == 'lift-fixed':
                    args.append('--fixed')
                command(args)
        with LOCK:
            STATE['result'] = 'Completed' if not CANCEL.is_set() else 'Cancelled'
    except Exception as error:
        append(str(error) + '\n')
        with LOCK:
            STATE['result'] = 'Cancelled' if CANCEL.is_set() else 'Failed'
    finally:
        with LOCK:
            STATE['elapsed'] = round(time.monotonic() - STATE['started'])
            key = selected_run if action in RUN_ACTIONS else ''
            HISTORY.setdefault(key, {})[action] = dict(result=STATE['result'], progress=STATE['progress'], elapsed=STATE['elapsed'])
            try:
                target = LOCAL / 'launcher-history.json'
                tmp = target.with_suffix('.tmp')
                tmp.write_text(json.dumps(HISTORY), encoding='utf-8')
                tmp.replace(target)
            except OSError:
                pass
            STATE['busy'] = False


def snapshot():
    with LOCK:
        data = dict(STATE)
        data['history'] = json.loads(json.dumps(HISTORY))
        data['preferences'] = dict(PREFERENCES)
        data['update_info'] = dict(UPDATE)
        data['pad_ready'] = bool(PAD_PATH and PROC and PROC.poll() is None and not CANCEL.is_set())
        data['pad_pending'] = bool(data['pad_ready'] and PAD_PATH.is_file() and PAD_PATH.stat().st_size)
        if data['busy']:
            data['elapsed'] = round(time.monotonic() - data['started'])
    data['ready'] = ready()
    data['runs'] = []
    data['runtime_choices'] = {}
    data['checkpoint_choices'] = {}
    data['prior'] = {}
    for status_file in sorted(LOCAL.glob('lift-*/status.json'), reverse=True):
        try:
            s = json.loads(status_file.read_text())
            if s.get('result') == 'completed_requested_stages' and s.get('ppu_lift_completed') and s.get('stage') == 'hle_table':
                folder = status_file.parent
                data['runs'].append(str(folder))
                data['runtime_choices'][str(folder)] = available_runtimes(folder)
                try:
                    meta=benchmark_checkpoint.current(folder)
                    data['checkpoint_choices'][str(folder)]={'current':meta,'boots':benchmark_checkpoint.candidates(folder),'recorded':bool(meta and (folder/'benchmark_checkpoint'/meta['id']/'full_boot_sequence.json').is_file())}
                except (OSError,ValueError,TypeError) as error:
                    data['checkpoint_choices'][str(folder)]={'error':str(error),'boots':[]}
                previous = {'lift-fixed' if s.get('lift_profile') == 'bounded-timebase-v1' else 'lift': 'Completed'}
                for name, action, field, expected in (
                    ('ppu_validation.json','validate','schema',2),
                    ('spu_validation.json','spu','registry_generated',True),
                    ('compile_status.json','compile-all','result','object_compile_completed')):
                    try:
                        report = json.loads((folder / name).read_text())
                        if report.get(field) == expected:
                            if action == 'compile-all':
                                if report.get('completed'):
                                    previous['compile-first'] = 'Completed'
                                if len(report.get('completed', [])) == report.get('total_chunks') and report.get('total_chunks', 0) > 0:
                                    previous[action] = 'Completed'
                            else:
                                previous[action] = 'Completed'
                    except (OSError, ValueError):
                        pass
                try:
                    runtime = json.loads((folder / 'runtime_build_status.json').read_text())
                    if runtime.get('configured'):
                        previous['runtime-configure'] = 'Completed'
                    if runtime.get('linked'):
                        previous['runtime-build'] = 'Completed'
                except (OSError, ValueError):
                    pass
                if (folder / 'asset-test/ready.json').is_file():
                    previous['prepare-assets'] = 'Completed'
                if (folder / 'spu_observed.json').is_file():
                    previous['extract-workload'] = 'Completed'
                try:
                    if json.loads((folder/'policy_status.json').read_text()).get('registered_source'):
                        previous['policy-generate'] = 'Completed'
                    if json.loads((folder/'policy_runtime_status.json').read_text()).get('linked'):
                        previous['policy-build'] = 'Completed'
                    if (folder/'optimized_runtime_status.json').is_file() and json.loads((folder/'optimized_runtime_status.json').read_text()).get('linked'):
                        previous['optimized-build'] = 'Completed'
                except (OSError, ValueError):
                    pass
                data['prior'][str(folder)] = previous
        except (OSError, ValueError):
            pass
    try:
        mem = dict((line.split(':',1)[0], int(line.split()[1])) for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith(('MemTotal:', 'MemAvailable:')))
        data['memory'] = {'total_mib': mem['MemTotal']//1024, 'available_mib': mem['MemAvailable']//1024}
    except (OSError, ValueError, KeyError):
        pass
    folder = Path(data['run']) if data['run'] else None
    if folder and folder.is_dir():
        if data["action"]=="optimized-build":
            try:
                live=json.loads((folder/"build_live.json").read_text())
                if live.get("started_monotonic",0)>=data["started"]:
                    data["build_live"]=live
            except (OSError,ValueError): pass
        if data['action'] in ('controller-test','controller-rumble'):
            try:
                data['controller_live'] = json.loads((folder / 'controller_live.json').read_text())
            except (OSError, ValueError):
                pass
        logs = sorted(folder.glob('*.log'), key=lambda p: p.stat().st_mtime)
        if logs:
            try:
                with logs[-1].open('rb') as f:
                    f.seek(max(0, logs[-1].stat().st_size - 12000))
                    data['stage_log'] = logs[-1].name + '\n' + f.read().decode('utf-8', 'replace')
            except OSError:
                pass
        status = folder / 'status.json'
        if status.is_file():
            try:
                data['status'] = json.loads(status.read_text())
            except (OSError, ValueError):
                pass
    selected=data.get("run") or data["preferences"].get("run")
    if selected not in data["runs"]:
        selected=data["runs"][0] if data["runs"] else None
    if selected:
        try:
            catalog=json.loads((Path(selected)/"spu_discovery_db.json").read_text())
            data["spu_discovery"]={**catalog,"entries":catalog.get("entries",[])[:120]}
            current=json.loads((Path(selected)/"optimized_runtime_status.json").read_text())
            data["spu_discovery_lift"]=current.get("runtime_patch",{}).get("roaming_spu",{}).get("verification",[])
            data["spu_discovery_batch"]=current.get("runtime_patch",{}).get("spu_batch",{}).get("modules",[])
        except (OSError,ValueError): pass
    return data


PAGE = r'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Skyforged</title><style>
*{box-sizing:border-box}body{margin:0;background:#111419;color:#e5e8ed;font:15px system-ui,sans-serif}main{max-width:1000px;margin:auto;padding:28px}header{display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #343943;padding-bottom:18px}h1{font-size:24px;letter-spacing:3px;color:#ddc39e;margin:0}small,.muted{color:#a7aebc}h2{font-size:18px;margin:0 0 12px}.panel{background:#1b2028;border:1px solid #343943;border-radius:12px;padding:20px;margin-top:16px}.row{display:flex;flex-wrap:wrap;gap:10px;align-items:center}input,select,button{font:inherit;border:1px solid #49515e;border-radius:7px;background:#262d37;color:#eef0f4;padding:12px}input{flex:1;min-width:200px}button{cursor:pointer}button.primary{background:#ddc39e;color:#17191e;font-weight:650}button:disabled{opacity:.42;cursor:default}button:focus-visible,input:focus-visible,select:focus-visible{outline:2px solid #ddc39e;outline-offset:3px}pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:300px;overflow:auto;background:#111419;padding:14px;border-radius:8px;font-size:12px}label{color:#bfc6d1}p{line-height:1.55}.status{color:#ddc39e;font-weight:650}a{color:#ddc39e}@media(max-width:700px){main{padding:14px}.panel{padding:14px}}
progress{width:100%;height:9px;accent-color:#ddc39e} .taskrow{margin:12px 0}.taskhead{display:flex;justify-content:space-between;gap:12px;font-size:13px}.taskmeta{color:#a7aebc;font-size:12px} .taskrow[data-state=Completed] progress{accent-color:#78bb98}.taskrow[data-state=Failed] progress{accent-color:#e48a80}.build-monitor{margin-top:16px;border:1px solid #444d5b;border-radius:12px;padding:16px;background:#151a22}.bm-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin:12px 0}.bm-grid>div{background:#242b36;padding:12px;border-radius:8px;display:grid;gap:6px}.bm-grid strong{font-size:20px}.bm-file{display:flex;justify-content:space-between;gap:12px;border-top:1px solid #343943;padding:8px 0;overflow-wrap:anywhere}.bm-phase{display:flex;justify-content:space-between;gap:12px;color:#a7aebc;padding-top:5px}.build-monitor progress{width:100%;height:8px}.build-monitor{max-height:55vh;overflow:auto;min-width:0}.build-monitor[hidden]{display:none}</style><main><header><div><h1>SKYFORGED</h1><small>HEAVENLY SWORD / DEVELOPMENT LAUNCHER</small></div><small>__VERSION__ · LINUX</small></header><section class="panel"><h2>AutoBench / A/A and experimental A/B</h2><p class="muted">Identical color-retirement profiles; Frames in Flight disabled. Manually record from startup using virtual Controller buttons, including initial Cross and cutscene skips. A/A checks repeatability; Vertex stage profiling samples CPU geometry preparation and declared attribute formats. Both arms use Single Present and batch 512. GPU timestamp profiling remains separately available. Guest flip cadence is primary; inspect visuals. Both require the new O1 runtime and a fixed 1280×720 output.</p><div class="row"><button data-action="autobench-history" onclick="start('autobench-history')">Recover menu from previous tests</button><button data-action="autobench-learn" onclick="start('autobench-learn')">Record full session (300 s)</button><button data-action="autobench" onclick="start('autobench')">Run A/A (2 boots)</button><button data-action="autobench-repeat" onclick="start('autobench-repeat')">Run repeated A/A (6 boots)</button><button data-action="autobench-single-present" onclick="start('autobench-single-present')">Run single present A/B (2 boots)</button><button data-action="autobench-single-repeat" onclick="start('autobench-single-repeat')">Confirm single present A/B (6 boots)</button><button data-action="autobench-affinity" onclick="start('autobench-affinity')">Run RSX Core Affinity A/B (2 boots)</button><button data-action="autobench-vertex-reuse" onclick="start('autobench-vertex-reuse')">Run Vertex Reuse A/B (2 boots)</button><button data-action="autobench-remap-fast" onclick="start('autobench-remap-fast')">Run Remap Fast A/B (2 boots)</button><button data-action="autobench-packed-simd" onclick="start('autobench-packed-simd')">Run Packed SIMD A/B (2 boots)</button><button data-action="autobench-snorm-simd" onclick="start('autobench-snorm-simd')">Run SNORM SIMD A/B (2 boots)</button><button data-action="autobench-vertex-stage" onclick="start('autobench-vertex-stage')">Run vertex stage profiling (2 boots)</button><button data-action="autobench-gpu-timestamp" onclick="start('autobench-gpu-timestamp')">Run GPU timestamp profiling (2 boots)</button><button data-action="autobench-single-batch" onclick="start('autobench-single-batch')">Run batch 512 vs 1024 A/B (2 boots)</button><button data-action="autobench-single-pipeline" onclick="start('autobench-single-pipeline')">Run single present + pipeline A/B (2 boots)</button><button data-action="autobench-pipeline-memo" onclick="start('autobench-pipeline-memo')">Run pipeline memo A/B (2 boots)</button></div><label for="checkpointMode">Benchmark save mode</label><select id="checkpointMode"><option value="pinned">Use pinned checkpoint if available</option><option value="fresh">Fresh boot (ignore checkpoint)</option></select><label for="checkpointBoot">Checkpoint source (finished boot)</label><select id="checkpointBoot"></select><button data-action="checkpoint-pin" onclick="start('checkpoint-pin')">Create benchmark checkpoint</button><p id="checkpointStatus" class="muted"></p><p class="muted">Local autobench_report.zip is saved inside the selected lift. Cancel stops the test group.</p></section><section class="panel"><h2>Launcher update</h2><p id="updateStatus" role="status" class="muted">Checking GitHub…</p><p id="updateNotes" style="white-space:pre-wrap"></p><div class="row"><button id="checkUpdate" onclick="post('update-check').then(refresh)">Check for updates</button><button id="installUpdate" class="primary" onclick="installUpdate()">Download, install &amp; restart</button></div><progress id="updateProgress" max="100" value="0" aria-label="Update progress" hidden></progress><p id="updateStep" class="muted"></p><p class="muted">Updates use the authenticated GitHub CLI. Local game files and builds are preserved.</p></section><section class="panel"><h2>01 / Game files</h2><p class="muted">Select your decrypted BCES00078 1.10 EBOOT.elf. Original files stay local.</p><div class="row"><input id="elf" placeholder="/home/claw/.../EBOOT.elf" aria-label="ELF path"><button id="browse" onclick="browse()">Browse</button><button data-action="analyze" onclick="start('analyze')">Verify & analyze</button></div></section><section class="panel"><h2>02 / Toolchain</h2><p id="tools" class="muted">Checking tools...</p><div class="row"><button data-action="setup" onclick="start('setup')">Setup / repair tools</button><label for="jobs">Compiler jobs</label><select id="jobs"><option>1</option><option selected>2</option><option>4</option><option>8</option><option>12</option></select></div></section><section class="panel"><h2>03 / Recompile</h2><div class="row"><button data-action="probe" onclick="start('probe')">Run PPU & SPU analysis</button><button data-action="lift" class="primary" onclick="start('lift')">Generate PPU code</button><button data-action="lift-fixed" onclick="start('lift-fixed')">Generate fixed PPU (experimental)</button><button data-action="build" onclick="start('build')">Build & test scaffold</button></div><p class="muted">Experimental: generated PPU and embedded SPU code can be linked with the native runtime. Gameplay is not verified.</p></section><section class="panel"><h2>04 / Validate & compile</h2><p class="muted">Reuse a completed lift. Object checks are separate from the native runtime build.</p><div class="row"><label for="liftRun">Previous lift</label><select id="liftRun" style="max-width:100%"></select></div><div class="row" style="margin-top:12px"><button data-action="validate" onclick="start('validate')">Validate PPU</button><button data-action="spu" onclick="start('spu')">Recompile embedded SPU</button><button data-action="compile-first" onclick="start('compile-first')">Compile first PPU chunk</button><button data-action="compile-all" onclick="start('compile-all')">Compile all PPU chunks</button></div><div class="row"><button data-action="runtime-configure" onclick="start('runtime-configure')">Configure native runtime</button><button data-action="runtime-build" onclick="start('runtime-build')">Build &amp; link native runtime</button></div><div class="row"><button data-action="policy-generate" onclick="start('policy-generate')">Generate SPU policy candidate</button><button data-action="policy-build" onclick="start('policy-build')">Build experimental policy runtime</button><button data-action="optimized-build" onclick="start('optimized-build')">Build optimized runtime (O1)</button><button data-action="next-build" onclick="start('next-build')">Build Next Runtime (experimental)</button></div><p class="muted">The O1 build uses a separate directory and recompiles existing generated code (no new lift). The working O0 policy build remains intact. Compiler jobs sets the maximum queued workers. Actual compilation is admitted according to source size, CPU affinity and available RAM.</p><p class="muted">Requires Clang, CMake, SDL2 and Vulkan development headers. Does not launch the game.</p><div class="row"><button data-action="export" onclick="start('export')">Export diagnostics</button></div><p id="memory" class="muted"></p><div id="buildMonitor" class="build-monitor" hidden><div class="row"><strong>Live build monitor</strong><span id="bmTime" class="muted"></span></div><p id="bmStage"></p><progress id="bmProgress" max="100"></progress><p id="bmCount" class="muted"></p><div class="bm-grid"><div><small>CPU load (system)</small><strong id="bmCpu">—</strong><progress id="bmCpuBar" max="100"></progress></div><div><small>Available RAM / system total</small><strong id="bmRam">—</strong><progress id="bmRamBar" max="100"></progress></div><div><small>Active compiler jobs</small><strong id="bmJobs">—</strong></div><div><small>Compiler cache</small><strong id="bmCache">—</strong></div></div><p id="bmQueue" class="muted"></p><div id="bmFiles"></div><div id="bmPhases"></div></div><p class="muted">Sequential object compilation, O0, incremental cache. Additional SPU workloads and game compatibility remain incomplete.</p></section><section class="panel"><h2>05 / Native boot & game assets</h2><p class="muted">Choose your extracted disc root (contains PS3_GAME) and optional installed BCES00078 update. Prepare makes a separate local copy; it may need substantial disk space. Original disc and RPCS3 saves are not mapped. Boot tests stop at the chosen time limit; launch is experimental, not playable.</p><div class="row"><input id="disc" placeholder="Disc directory" aria-label="Disc directory"><button id="discBrowse" onclick="browseDir('disc')">Browse disc</button></div><div class="row" style="margin-top:8px"><input id="update" placeholder="Optional update directory: BCES00078" aria-label="Update directory"><button id="updateBrowse" onclick="browseDir('update')">Browse update</button></div><div class="row" style="margin-top:12px"><label for="seconds">Boot test duration</label><select id="seconds"><option>30</option><option>60</option><option>120</option><option>180</option><option>300</option></select><label for="driver">SDL video driver</label><select id="driver"><option value="auto">Auto</option><option value="x11" selected>X11</option><option value="wayland">Wayland</option></select><label for="engine">RSX engine</label><select id="engine"><option value="vtable">Vtable</option><option value="dispatch">Dispatch (guest shaders)</option></select><label for="variant">Runtime</label><select id="variant"><option value="optimized">Optimized O1</option></select><label for="detailed">Detailed diagnostics</label><select id="detailed"><option value="on">On (boot tests)</option><option value="off">Off – quiet performance test</option><option value="crash">Quiet + native crash capture (GDB)</option><option value="spurs">Quiet + real SPURS admission (experimental)</option><option value="quiet-stall">Quiet + auto stall capture (real SPURS)</option><option value="crash-spurs">Quiet + crash capture (real SPURS)</option><option value="rsx-inflight-test">Frames in flight (experimental)</option><option value="rsx-profiler">RSX performance profiler</option><option value="timeline-test">Frame timeline (100–120 s)</option><optgroup label="Archived experiments"><option value="rsx-present-thread-test">RSX present thread test (experimental)</option><option value="rsx-direct-test">RSX direct present test (experimental)</option><option value="rsx-vertex-test">Vertex preparation fast path (experimental)</option><option value="rsx-color-retire-test">Color attachment retirement (experimental)</option><option value="fast-spu-discovery">Fast SPU discovery (batched renderer)</option><option value="rsx-texture-retire-test">RSX deferred texture release (experimental)</option><option value="rsx-color-init-test">RSX color target init batching (experimental)</option><option value="rsx-snapshot-batch-test">RSX color snapshot batching (experimental)</option><option value="rsx-batch-1024-test">RSX batch 1024 + flush profiling</option><option value="rsx-batch-test">RSX draw batching test</option><option value="low-latency-test">Low latency test (real SPURS)</option><option value="performance-test">Performance test (real SPURS)</option><option value="dma-source">DMA source capture + real SPURS</option></optgroup></select></div><div class="row" style="margin-top:12px"><button data-action="prepare-assets" onclick="start('prepare-assets')">Prepare asset test copy</button><button data-action="boot-empty" onclick="start('boot-empty')">Run empty boot test</button><button class="primary" data-action="boot-assets" onclick="start('boot-assets')">Run boot test with assets</button><button data-action="launch-game" onclick="start('launch-game')">Launch game (experimental)</button><button id="stopGame" onclick="post('cancel')">Stop game</button><button data-action="extract-workload" onclick="start('extract-workload')">Extract observed SPU workload</button></div><p class="muted">Guest PS3 shaders are requested for both engines. Check shader initialization and pipeline results in the report. Boot tests capture the latest sampled framebuffer (frame.ppm, every 30 presents); progress counts observed checkpoints, not gameplay completion. Use Open results for per-run boot folders; Detailed mode keeps up to 24 different frame samples and host thread / I/O reports. After GameData, 15 seconds without FPS logs or changed frame samples triggers stall diagnostics and a one-shot GDB stack capture if GDB is installed (briefly pauses the game). No automatic termination. Export diagnostics includes latest completed boot summary.</p></section><section class="panel"><h2>06 / Graphics output tests</h2><p class="muted">Standalone tests, no game code. Each should open a 640 × 360 window cycling red, green and blue twice. Select Auto, X11 or Wayland above. API success is not proof of actual visibility; tell us what you see.</p><div class="row"><button data-action="graphics-sdl" onclick="start('graphics-sdl')">Test SDL window</button><button data-action="graphics-vulkan" class="primary" onclick="start('graphics-vulkan')">Test Vulkan output</button></div><p class="muted">Builds only a small test program. Requires SDL2/Vulkan headers and pkg-config inside Distrobox.</p></section><section class="panel"><h2>07 / Controller configuration</h2><p class="muted">Physical SDL2 controllers (Claw, Steam Input, DS4 / DualSense if recognized) are mapped by position to PS3 port 0. No system-wide DS4 driver is installed.</p><div class="row"><button data-action="controller-test" class="primary" onclick="start('controller-test')">Detect &amp; test controller</button><button data-action="controller-rumble" onclick="start('controller-rumble')">Test vibration &amp; input</button></div><p class="muted">Move both sticks and press each button during the 15-second test. A raw joystick without SDL mapping is reported separately.</p><pre id="controllerLive">No controller test yet.</pre><h3>Virtual PS3 controller</h3><p id="padStatus" class="muted">Available during a native boot or game session. Use these buttons without focusing the game window.</p><div class="row" id="padButtons"><button data-pad="cross">Cross (X)</button><button data-pad="circle">Circle</button><button data-pad="square">Square</button><button data-pad="triangle">Triangle</button><button data-pad="start">Start</button><button data-pad="select">Select</button><button data-pad="up">Up</button><button data-pad="down">Down</button><button data-pad="left">Left</button><button data-pad="right">Right</button><button data-pad="l1">L1</button><button data-pad="r1">R1</button><button data-pad="l2">L2</button><button data-pad="r2">R2</button><button data-pad="l3">L3</button><button data-pad="r3">R3</button></div><p class="muted">Each click queues one bounded PS3 button press through the runtime PAD_FILE interface. No analog or motion injection yet.</p></section><section class="panel"><h2>08 / Test progress</h2><div id="progressRows"></div></section><section class="panel"><div class="row"><h2>09 / Diagnostics</h2><span id="status" class="status" role="status">Idle</span><button id="cancel" onclick="post('cancel')">Cancel</button><button id="open" onclick="post('open')">Open results</button><button id="exit" onclick="post('exit').then(()=>document.getElementById('status').textContent='Launcher stopped')">Exit launcher</button></div><small id="run"></small><pre id="log" aria-label="Process log">Ready.</pre><pre id="stage" hidden></pre><pre id="report" hidden></pre></section></main><script>
const token='__TOKEN__', $=id=>document.getElementById(id);let busy=false;
const tasks={'checkpoint-pin':'Pin benchmark checkpoint','autobench-history':'Recover previous menu sequence','autobench-learn':'Learn menu sequence',autobench:'AutoBench A/A (2 boots)','autobench-repeat':'AutoBench A/A (6 boots)','autobench-vertex-worker':'Vertex worker A/B (2 boots)','autobench-pipeline-memo':'Pipeline memo A/B (2 boots)','autobench-descriptor-memo':'Descriptor memo A/B (2 boots)','autobench-single-present':'Single Present A/B (2 boots)','autobench-single-repeat':'Confirm Single Present A/B (6 boots)','autobench-single-pipeline':'Single Present + Pipeline A/B (2 boots)','autobench-single-batch':'Batch 512 vs 1024 A/B (2 boots)','autobench-gpu-timestamp':'GPU timestamp profiling (2 boots)','autobench-vertex-stage':'Vertex stage profiling (2 boots)','autobench-snorm-simd':'SNORM SIMD A/B (2 boots)','autobench-packed-simd':'Packed SIMD A/B (2 boots)','autobench-remap-fast':'Remap Fast A/B (2 boots)','autobench-affinity':'RSX Core Affinity A/B (2 boots)','autobench-vertex-reuse':'Vertex Reuse A/B (2 boots)',analyze:'Verify game',setup:'Toolchain setup',probe:'PPU & SPU analysis',lift:'Generate PPU code','lift-fixed':'Generate fixed PPU',build:'Scaffold build & tests',validate:'Validate PPU instructions',spu:'Embedded SPU generation','compile-first':'Compile first PPU chunk','compile-all':'Compile all PPU chunks','runtime-configure':'Configure native runtime','runtime-build':'Build & link native runtime','policy-generate':'Generate SPU policy candidate','policy-build':'Build experimental SPU runtime','optimized-build':'Build optimized runtime (O1)','next-build':'Build Next Runtime (experimental)','next-boot':'Next timed boot','next-launch':'Launch Next Runtime','prepare-assets':'Prepare asset copy','boot-empty':'Empty boot test','boot-assets':'Boot test with assets','launch-game':'Launch game','extract-workload':'Extract observed SPU workload','graphics-sdl':'SDL window test','graphics-vulkan':'Vulkan output test','controller-test':'Controller input test','controller-rumble':'Controller vibration & input test',export:'Export diagnostics'};
const runActions=['checkpoint-pin','autobench-history','autobench-learn','autobench','autobench-repeat','autobench-vertex-worker','autobench-pipeline-memo','autobench-descriptor-memo','autobench-single-present','autobench-single-repeat','autobench-single-pipeline','autobench-single-batch','autobench-gpu-timestamp','autobench-vertex-stage','autobench-snorm-simd','autobench-packed-simd','autobench-remap-fast','autobench-vertex-reuse','autobench-affinity','validate','spu','compile-first','compile-all','runtime-configure','runtime-build','policy-generate','policy-build','optimized-build','next-build','next-boot','next-launch','prepare-assets','boot-empty','boot-assets','launch-game','extract-workload','graphics-sdl','graphics-vulkan','controller-test','controller-rumble','export'];
let restored=false, restarting=false;
for(const b of document.querySelectorAll('[data-pad]')){b.disabled=true;b.onclick=()=>post('pad-press',{button:b.dataset.pad}).then(refresh)}
async function installUpdate(){if(confirm('Install the checked Skyforged update and restart? Local builds and assets are preserved.'))await post('update-install').then(refresh)}
const bootActions=['autobench-learn','autobench','autobench-repeat','autobench-vertex-worker','autobench-pipeline-memo','autobench-descriptor-memo','autobench-single-present','autobench-single-repeat','autobench-single-pipeline','autobench-single-batch','autobench-gpu-timestamp','autobench-vertex-stage','autobench-snorm-simd','autobench-packed-simd','autobench-remap-fast','autobench-vertex-reuse','autobench-affinity','boot-empty','boot-assets','launch-game'];
const taskRows={};
for(const [key,name] of Object.entries(tasks)){
 const row=document.createElement('div');row.className='taskrow';
 const head=document.createElement('div');head.className='taskhead';
 const title=document.createElement('span');title.textContent=name;
 const status=document.createElement('span');head.append(title,status);
 const bar=document.createElement('progress');bar.max=100;bar.value=0;bar.setAttribute('aria-label',name);
 const meta=document.createElement('div');meta.className='taskmeta';
 row.append(head,bar,meta);$('progressRows').append(row);taskRows[key]={row,status,bar,meta};
}
function elapsed(s){return String(Math.floor(s/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0')}
function renderProgress(d){
 const run=$('liftRun').value, hist=d.history||{}, prior=(d.prior||{})[run]||{};
 for(const [key,ui] of Object.entries(taskRows)){
  let h=(hist[runActions.includes(key)?run:'']||{})[key];
  let active=d.busy&&d.action===key;
  let state=active?'Running':h?h.result:prior[key]||(key==='setup'&&d.ready?'Completed':'Pending');
  let p=active?d.progress:h?.progress;
  let t=active?d.elapsed:h?.elapsed;
  ui.row.dataset.state=state;
  if(state==='Completed'&&bootActions.includes(key)){ui.bar.value=p?100*p.done/p.total:0;ui.status.textContent='Test ended'+(p?' · '+p.done+'/'+p.total+' checkpoints':'')}
  else if(state==='Completed'){ui.bar.value=100;ui.status.textContent='Completed · 100%'}
  else if(active&&p){ui.bar.value=100*p.done/p.total;ui.status.textContent=Math.floor(ui.bar.value)+'% · '+p.done+'/'+p.total}
  else if(active){ui.bar.removeAttribute('value');ui.status.textContent='Running'}
  else {ui.bar.value=p?100*p.done/p.total:0;ui.status.textContent=state}
  ui.meta.textContent=(p?p.label:'')+(Number.isInteger(t)?' · '+elapsed(t):'');
 }
}
async function post(action,extra={}){try{let r=await fetch('/action',{method:'POST',headers:{'Content-Type':'application/json','X-Skyforged-Token':token},body:JSON.stringify({action,...extra})});let d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d}catch(e){alert(e.message);throw e}}async function browse(){let d=await post('browse');if(d.path)$('elf').value=d.path}async function browseDir(id){let d=await post('browse-dir');if(d.path)$(id).value=d.path}function start(action){if(busy)return; if(['autobench-learn','autobench','autobench-repeat','autobench-vertex-worker','autobench-pipeline-memo','autobench-descriptor-memo','autobench-single-present','autobench-single-repeat','autobench-single-pipeline','autobench-single-batch','autobench-gpu-timestamp','autobench-vertex-stage','autobench-snorm-simd','autobench-packed-simd','autobench-remap-fast','autobench-vertex-reuse','autobench-affinity','analyze','probe','lift','lift-fixed','boot-empty','boot-assets','launch-game','extract-workload','policy-generate','optimized-build'].includes(action)&&!$('elf').value.trim()){alert('Select EBOOT.elf first.');return}if(action==='checkpoint-pin'&&(!$('checkpointBoot').value||!confirm('Pin this save for future benchmarks? Original save stays unchanged.')))return;if(action==='setup'&&!confirm('Download pinned ps3recomp and Python dependencies into local/?'))return;if(action==='prepare-assets'&&(!$('disc').value.trim()||!confirm('Copy selected game data into local/ for testing? This may require substantial disk space.')))return;if(action==='optimized-build'&&!confirm('Build or update O1 runtime? Existing compiled objects are reused when unchanged. The previous O1 executable is preserved.'))return;if(action==='policy-build'&&!confirm('Build separate experimental runtime? This may require significant storage and PPU recompilation.'))return;if(action==='launch-game'&&!confirm('Start experimental runtime without a time limit? Stop game to end.'))return;post(action,{checkpoint_mode:$('checkpointMode').value,checkpoint_boot:$('checkpointBoot').value,elf:$('elf').value,jobs:Number($('jobs').value),run:$('liftRun').value,disc:$('disc').value,update:$('update').value,seconds:Number($('seconds').value),driver:$('driver').value,engine:$('engine').value,variant:$('variant').value,detailed:$('detailed').value}).then(refresh)}function renderBuildMonitor(d){const m=d.build_live;$("buildMonitor").hidden=!(d.action==="optimized-build"&&d.busy);if(!m||!d.busy)return;const fmt=x=>Math.floor(x/60)+":"+String(Math.floor(x%60)).padStart(2,"0");$("bmTime").textContent=fmt(m.elapsed);$("bmStage").textContent=(m.linking?"Linking executable":m.stage)+" · "+fmt(m.stage_seconds);const bar=$("bmProgress");if(m.result==="completed"){bar.value=100}else if(m.result==="running"&&d.busy){bar.removeAttribute("value")}else{bar.value=0;if(!d.busy&&m.result==="running")$("bmStage").textContent=d.result+" · build stopped before final telemetry"}$("bmCount").textContent=m.completed+" successful compile commands · "+m.failed+" failed · total pending unknown";const cpu=m.cpu_percent;$("bmCpu").textContent=cpu==null?"—":cpu+"%";$("bmCpuBar").value=cpu||0;$("bmRam").textContent=m.available_mib==null?"—":(m.available_mib/1024).toFixed(1)+" / "+(m.total_mib? (m.total_mib/1024).toFixed(1):"—")+" GiB";$("bmRamBar").value=m.total_mib&&m.available_mib!=null?100*m.available_mib/m.total_mib:0;$("bmJobs").textContent=m.active.filter(x=>x.mode==="compile").length+" / "+m.requested_jobs;$("bmCache").textContent=m.ccache?"ccache enabled":"Not installed";$("bmQueue").textContent=m.queued+" waiting for memory / worker admission";function line(cls,a,b){let el=document.createElement("div");el.className=cls;let l=document.createElement("span"),r=document.createElement("span");l.textContent=a;r.textContent=b;el.append(l,r);return el}$("bmFiles").replaceChildren(...m.active.map(x=>line("bm-file",x.mode==="link"?"Linking executable":x.source.split("/").slice(-2).join("/"),fmt(x.seconds)+(x.heavy?" · large TU":""))));$("bmPhases").replaceChildren(...m.phases.map(x=>line("bm-phase",x.name,fmt(x.seconds))))}
async function refresh(){try{let r=await fetch('/state',{headers:{'X-Skyforged-Token':token},cache:'no-store'});if(!r.ok)return;let d=await r.json();busy=d.busy;for(const b of document.querySelectorAll('[data-pad]'))b.disabled=!d.pad_ready||d.pad_pending;$('padStatus').textContent=d.pad_pending?'Press queued; waiting for game to poll input.':d.pad_ready?'Virtual PS3 controller ready – select a button.':'Start a native boot or game session.';if(d.controller_live){let p=d.controller_live;$('controllerLive').textContent=(p.result||'')+' · '+(p.device_count??0)+' SDL devices\n'+(p.devices||[]).map(c=>c.name+' · '+(c.mapped?'Mapped gamepad':'Raw joystick')+' · '+(c.opened?'Open':'Unavailable')+'\nCurrent: '+(c.active_buttons||[]).join(', ')+'\nSeen: '+(c.buttons_seen||[]).join(', ')+'\nAxes: '+Object.entries(c.axes||{}).map(([k,v])=>k+': '+v).join(' | ')+'\nRumble: '+(c.rumble_supported?'supported':'not reported')+(c.rumble_accepted===undefined?'':c.rumble_accepted?' · command accepted':' · failed')).join('\n\n')+(p.error?'\n'+p.error:'')+'\n\nLinux evdev candidates: '+(p.evdev_devices||[]).length+'\n'+(p.evdev_devices||[]).map(c=>c.name+' · '+c.node+' · '+(c.opened?'Open':'Unavailable (errno '+(c.open_errno??'?')+')')+'\nButtons: '+c.buttons_seen.join(', ')+' · Axes: '+c.axes_seen.join(', ')).join('\n')}let u=d.update_info||{}; $('updateStatus').textContent=(u.installed?'Installed '+u.installed+' · ':'')+(u.latest?'Latest '+u.latest+' · ':'')+(u.status||'');$('updateNotes').textContent=u.available?(u.notes||'')+'\nUpdate type: '+u.impact:'';$('checkUpdate').disabled=busy||u.status==='Checking'||!!u.restart;$('installUpdate').disabled=busy||!u.available||!!u.restart;let updating=d.action==='update-install';$('updateProgress').hidden=!updating;$('updateProgress').value=updating&&d.progress?100*d.progress.done/d.progress.total:0;$('updateStep').textContent=updating&&d.progress?d.progress.label:'';if(u.restart&&!restarting){restarting=true;await post('update-restart');$('status').textContent='Launcher restarting; open the new browser tab.';return}let sel=$('liftRun'),previous=sel.value,rs=d.runs||[];if(JSON.stringify(Array.from(sel.options).map(o=>o.value))!==JSON.stringify(rs)){sel.replaceChildren(...rs.map(p=>new Option(p.split('/').pop(),p)));if(rs.includes(previous))sel.value=previous;else if(!restored&&rs.includes((d.preferences||{}).run))sel.value=d.preferences.run}let p=d.preferences||{};let variants=(d.runtime_choices||{})[sel.value]||[{key:'optimized',label:'Optimized O1'}];let variant=$('variant'),wanted=!restored&&!variant.dataset.edited?p.variant:variant.value;if(JSON.stringify(Array.from(variant.options).map(o=>o.value))!==JSON.stringify(variants.map(v=>v.key))){variant.replaceChildren(...variants.map(v=>new Option(v.label,v.key)));variant.value=variants.some(v=>v.key===wanted)?wanted:'optimized'}if(!restored){for(const k of ['elf','disc','update','driver','seconds','jobs','engine','variant','detailed'])if(p[k]!==undefined&&!$(k).dataset.edited)$(k).value=p[k];if(rs.includes(p.run))sel.value=p.run;if(!variant.value)variant.value='optimized';restored=true}let cp=(d.checkpoint_choices||{})[sel.value]||{},cb=$('checkpointBoot'),oldBoot=cb.value,boots=cp.boots||[];if(JSON.stringify(Array.from(cb.options).map(o=>o.value))!==JSON.stringify(boots)){cb.replaceChildren(...boots.map(b=>new Option(b,b)));if(boots.includes(oldBoot))cb.value=oldBoot} $('checkpointStatus').textContent=cp.error|| (cp.current?'Pinned '+cp.current.id.slice(0,12)+' · '+(cp.recorded?'Recording ready':'Record full session first'):'No checkpoint pinned (legacy timed test)');if(d.memory)$('memory').textContent='System RAM available: '+d.memory.available_mib+' / '+d.memory.total_mib+' MiB';renderProgress(d);renderBuildMonitor(d);$('status').textContent=d.busy?'Running: '+d.action:d.result;$('tools').textContent=d.ready?'Toolchain prepared':'Toolchain not prepared';$('run').textContent=d.run;$('log').textContent=d.log||'Ready.';$('log').scrollTop=$('log').scrollHeight;$('stage').hidden=!d.stage_log;$('stage').textContent=d.stage_log||'';$('report').hidden=!d.status;$('report').textContent=d.status?JSON.stringify(d.status,null,2):'';document.querySelectorAll('[data-action]').forEach(b=>b.disabled=busy||(['probe','lift','lift-fixed','spu','policy-generate'].includes(b.dataset.action)&&!d.ready)||(runActions.includes(b.dataset.action)&&!$('liftRun').value));$('stopGame').disabled=!busy||!bootActions.includes(d.action);$('discBrowse').disabled=busy;$('updateBrowse').disabled=busy;$('cancel').disabled=!busy||d.action==='update-install';$('exit').disabled=busy;$('browse').disabled=busy;$('open').disabled=!d.run}catch(e){$('status').textContent='Launcher disconnected'}}for(const k of ['elf','disc','update','driver','seconds','jobs','engine','variant','detailed'])$(k).addEventListener('input',()=>$(k).dataset.edited='1');refresh();setInterval(refresh,1000);
</script></html>'''


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, data, kind='application/json'):
        body = (json.dumps(data) if kind == 'application/json' else data).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

    def authorized(self):
        return self.allowed() and hmac.compare_digest(self.headers.get('X-Skyforged-Token', ''), TOKEN)

    def do_GET(self):
        if not self.allowed():
            return self.reply(403, {'error': 'Invalid host'})
        if self.path == '/':
            return self.reply(200, PAGE.replace('__TOKEN__', TOKEN).replace('__VERSION__', UPDATE['installed']), 'text/html')
        if self.path == '/state' and self.authorized():
            return self.reply(200, snapshot())
        self.reply(404, {'error': 'Not found'})

    def do_POST(self):
        global RESTART
        if self.path != '/action' or not self.authorized() or self.headers.get('Origin') not in (None, f'http://127.0.0.1:{self.server.server_port}'):
            return self.reply(403, {'error': 'Unauthorized'})
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 16384:
                raise ValueError('Invalid request length')
            data = json.loads(self.rfile.read(length))
            action = data['action']
            if action == 'pad-press':
                with LOCK:
                    if not STATE['busy'] or not PAD_PATH or not PROC or PROC.poll() is not None or CANCEL.is_set():
                        raise ValueError('Start a native game or boot test first.')
                    virtual_pad.send(PAD_PATH, data.get('button'))
                return self.reply(200, {})
            if action == 'update-check':
                with LOCK:
                    if STATE['busy'] or UPDATE.get('restart') or UPDATE['status'] == 'Checking':
                        raise ValueError('Finish the current task first.')
                    UPDATE.update(status='Checking', available=False)
                threading.Thread(target=check_update, daemon=True).start()
                return self.reply(200, {})
            if action == 'update-install':
                with LOCK:
                    if STATE['busy'] or not UPDATE.get('available') or UPDATE.get('restart'):
                        raise ValueError('No checked update available or another task is running.')
                    commit = UPDATE['commit']
                    CANCEL.clear()
                    STATE.update(busy=True, action='update-install', result='Running', log='', run='', progress=None, started=time.monotonic(), elapsed=0)
                threading.Thread(target=install_update, args=(commit,), daemon=False).start()
                return self.reply(200, {})
            if action == 'update-restart':
                with LOCK:
                    if STATE['busy'] or not UPDATE.get('restart'):
                        raise ValueError('No installed update awaiting restart.')
                    RESTART = True
                self.reply(200, {})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if action == 'cancel':
                with LOCK:
                    if STATE['busy'] and STATE['action'] == 'update-install':
                        raise ValueError('Installation cannot be cancelled while files are being replaced.')
                    if STATE['busy']:
                        CANCEL.set()
                        if PROC is not None:
                            try:
                                os.killpg(PROC.pid, signal.SIGTERM)
                            except ProcessLookupError:
                                pass
                return self.reply(200, {})
            if action == 'exit':
                with LOCK:
                    if STATE['busy']:
                        raise ValueError('Cancel or finish the running task first.')
                self.reply(200, {})
                threading.Thread(target=self.server.shutdown, daemon=True).start()
                return
            if action == 'browse-dir':
                if not shutil.which('kdialog'):
                    raise ValueError('KDialog unavailable. Paste directory path from Dolphin.')
                proc = subprocess.run(['kdialog', '--getexistingdirectory', str(Path.home())], capture_output=True, text=True)
                return self.reply(200, {'path': proc.stdout.strip() if proc.returncode == 0 else ''})
            if action == 'browse':
                if not shutil.which('kdialog'):
                    raise ValueError('KDialog unavailable. Paste the full ELF path from your file manager.')
                proc = subprocess.run(['kdialog', '--getopenfilename', str(Path.home()), '*.elf *.ELF'], capture_output=True, text=True)
                return self.reply(200, {'path': proc.stdout.strip() if proc.returncode == 0 else ''})
            if action == 'open':
                with LOCK:
                    folder = STATE['run']
                if not folder or not Path(folder).is_dir():
                    raise ValueError('No result directory available yet.')
                subprocess.Popen(['xdg-open', folder], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return self.reply(200, {})
            if action not in ACTIONS:
                raise ValueError('Unknown action')
            path, jobs = data.get('elf', ''), data.get('jobs', 2)
            if not isinstance(path, str) or type(jobs) is not int or jobs not in (1, 2, 4, 8, 12):
                raise ValueError('Invalid input')
            if action in ('autobench-learn', 'autobench', 'autobench-repeat', 'autobench-vertex-worker', 'autobench-pipeline-memo', 'autobench-descriptor-memo', 'autobench-single-present', 'autobench-single-repeat', 'autobench-single-pipeline', 'autobench-single-batch', 'autobench-gpu-timestamp', 'autobench-vertex-stage', 'autobench-snorm-simd', 'autobench-packed-simd', 'autobench-remap-fast', 'autobench-vertex-reuse', 'autobench-affinity', 'analyze', 'probe', 'lift', 'lift-fixed', 'boot-empty', 'boot-assets', 'launch-game', 'extract-workload', 'optimized-build', 'next-boot', 'next-launch') and not path.strip():
                raise ValueError('Select an ELF file.')
            disc, update = data.get('disc', ''), data.get('update', '')
            if not isinstance(disc, str) or not isinstance(update, str):
                raise ValueError('Invalid asset paths.')
            if action == 'prepare-assets' and not disc.strip():
                raise ValueError('Select disc directory.')
            seconds, driver = data.get('seconds', 30), data.get('driver', 'x11')
            variant, detailed = data.get('variant', 'baseline'), data.get('detailed', 'on')
            if variant not in RUNTIMES or detailed not in ('on','off','crash','spurs','quiet-stall','crash-spurs','dma-source','performance-test','low-latency-test','timeline-test','rsx-batch-test','rsx-direct-test','rsx-present-thread-test','rsx-batch-1024-test','rsx-snapshot-batch-test','rsx-color-init-test','rsx-texture-retire-test','fast-spu-discovery','rsx-profiler','rsx-color-retire-test','rsx-inflight-test','rsx-vertex-test'):
                raise ValueError('Invalid runtime or diagnostics selection.')
            engine = data.get('engine', 'vtable')
            if engine not in ('vtable','dispatch'):
                raise ValueError('Invalid RSX engine.')
            if type(seconds) is not int or seconds not in (30,60,120,180,300) or driver not in ('auto','x11','wayland'):
                raise ValueError('Invalid duration or video driver.')
            checkpoint_mode=data.get('checkpoint_mode','pinned')
            if checkpoint_mode not in ('pinned','fresh'):
                raise ValueError('Invalid checkpoint mode')
            checkpoint_boot=data.get('checkpoint_boot','')
            if action=='checkpoint-pin' and (not isinstance(checkpoint_boot,str) or not checkpoint_boot):
                raise ValueError('Choose a completed save source boot.')
            selected_run = data.get('run', '')
            if action in RUN_ACTIONS and (not isinstance(selected_run, str) or not selected_run):
                raise ValueError('Choose a completed lift result.')
            with LOCK:
                if STATE['busy'] or UPDATE.get('restart'):
                    raise ValueError('A task is already running or an update requires restart.')
                CANCEL.clear()
                LOCAL.mkdir(exist_ok=True)
                PREFERENCES.update(elf=path, disc=disc, update=update, run=selected_run, seconds=seconds, driver=driver, jobs=jobs, engine=engine, variant=variant, detailed=detailed)
                pref = LOCAL / 'launcher-preferences.json'
                tmp = pref.with_suffix('.tmp')
                tmp.write_text(json.dumps(PREFERENCES), encoding='utf-8')
                tmp.replace(pref)
                STATE.update(busy=True, action=action, result='Running', log='', run='', progress=None, started=time.monotonic(), elapsed=0)
            threading.Thread(target=worker, args=(action, path, jobs, selected_run, disc, update, seconds, driver, engine, variant, detailed, checkpoint_boot, checkpoint_mode), daemon=True).start()
            self.reply(200, {})
        except (ValueError, KeyError, TypeError, OSError) as exc:
            self.reply(400, {'error': str(exc)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--desktop', action='store_true', help='Native Qt desktop window')
    args = parser.parse_args()
    if not sys.platform.startswith('linux'):
        parser.error('This launcher currently supports Linux only.')
    try:
        stored = json.loads((LOCAL / 'launcher-history.json').read_text())
        if isinstance(stored, dict):
            HISTORY.update(stored)
    except (OSError, ValueError):
        pass
    try:
        stored = json.loads((LOCAL / 'launcher-preferences.json').read_text())
        if isinstance(stored, dict):
            PREFERENCES.update(stored)
    except (OSError, ValueError):
        pass
    with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
        url = f'http://127.0.0.1:{server.server_port}/'
        print('Skyforged: ' + url, flush=True)
        threading.Thread(target=check_update, daemon=True).start()
        if args.desktop:
            try:
                from desktop import run_desktop
                run_desktop(server, url, TOKEN)
            except Exception:
                import traceback
                LOCAL.mkdir(exist_ok=True)
                with (LOCAL / 'desktop-startup-error.log').open('w', encoding='utf-8') as log:
                    traceback.print_exc(file=log)
                traceback.print_exc()
                raise
        elif not args.no_browser:
            webbrowser.open(url)
        try:
            if not args.desktop:
                server.serve_forever()
        except KeyboardInterrupt:
            with LOCK:
                CANCEL.set()
                if PROC is not None:
                    try:
                        os.killpg(PROC.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass

    if RESTART:
        os.execv(sys.executable, [sys.executable, str(ROOT / 'tools/launcher.py'), *sys.argv[1:]])


if __name__ == '__main__':
    main()
