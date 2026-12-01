#!/usr/bin/env python3
"""Compare run-local generated harness builds, including all build probes.

Run on a Linux test host with direct GCC, GNU ld, and the sanitizer runtime
for the requested mode. Each comparison uses a fresh build directory and
keeps the actual scenario processes independent. Output is one JSON object
per trial. Use --list to check the command set before running a comparison.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import resource
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[3]
FAMILIES = {
    'writer': 'tests/test_put_window_callers.py',
    'waiter': 'tests/test_node_waiter_cut.py',
}
PROBES = ('-M', '-###', '-print-prog-name=ld', 'ld--trace', '-o', 'other')
REPORT_MARKERS = ('WARNING: ThreadSanitizer:', 'ERROR: AddressSanitizer',
                  'ERROR: LeakSanitizer', 'runtime error:')

# Measure compiler calls without overriding CC or wrapping the compiler.
COUNTER_MODULE = """
import json
import os
import shlex
import subprocess

run = subprocess.run
cc = shlex.split(os.environ.get('CC', 'cc'))

def counted(cmd, *args, **kwargs):
    kind = None
    if isinstance(cmd, list) and cmd[:len(cc)] == cc:
        kind = next((arg for arg in ('-M', '-###', '-print-prog-name=ld', '-o')
                     if arg in cmd), 'other')
    elif isinstance(cmd, list) and '--trace' in cmd:
        kind = 'ld--trace'
    if kind:
        with open(os.environ['EFS_HARNESS_MEASURE_LOG'], 'a') as log:
            log.write(json.dumps([kind, os.getpid()]) + '\\n')
    return run(cmd, *args, **kwargs)

subprocess.run = counted
"""


def commands(mode, family):
    if mode == 'native':
        recipe = (ROOT / 'Makefile').read_text().splitlines()
        lines = [line.strip() for line in recipe if line.startswith('\t')]
    else:
        script = (ROOT / 'tests/sanitizer_check.sh').read_text()
        function = re.search(rf'^default_list_{mode}\(\) \{{\n(.*?)^\}}',
                             script, flags=re.M | re.S)
        if function is None:
            raise ValueError(f'cannot find default_list_{mode} in tests/sanitizer_check.sh')
        lines = [line.split('|', 1)[1] for line in function[1].splitlines()
                 if '|' in line and not line.lstrip().startswith('#')]

    selected = []
    for line in lines:
        if not any(path in line for path in FAMILIES.values()):
            continue
        cmd = shlex.split(line)
        if cmd[0] != 'python3':
            cmd.insert(0, 'python3')
        if len(cmd) != 3 or cmd[1] not in FAMILIES.values() or not re.fullmatch(r'\w+', cmd[2]):
            raise ValueError(f'unsupported generated harness command: {line}')
        if not family or cmd[1] == FAMILIES[family]:
            selected.append(cmd)
    if not selected:
        raise ValueError(f'no generated harness commands for {mode}')
    return selected


def cpu_seconds():
    me = resource.getrusage(resource.RUSAGE_SELF)
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return me.ru_utime + me.ru_stime + children.ru_utime + children.ru_stime


def scenario(mode, cmd, cache, env, wrapper):
    prefix = cache / (Path(cmd[1]).stem + '_' + cmd[2])
    local_env = env.copy()
    if mode == 'asan':
        lsan = 'detect_leaks=1' if sys.platform.startswith('linux') else ''
        local_env['ASAN_OPTIONS'] = (
            f'log_path={prefix}.asan {lsan} detect_stack_use_after_return=1 '
            f'verify_asan_link_order=0 exitcode=66 {env.get("ASAN_OPTIONS", "")}')
        local_env['UBSAN_OPTIONS'] = (
            f'log_path={prefix}.ubsan print_stacktrace=1 halt_on_error=1 '
            f'exitcode=67 {env.get("UBSAN_OPTIONS", "")}')
    elif mode == 'tsan':
        local_env['TSAN_OPTIONS'] = (
            f'log_path={prefix}.tsan halt_on_error=0 die_after_fork=0 '
            f'detect_deadlocks=0 exitcode=66 {env.get("TSAN_OPTIONS", "")}')
    result = subprocess.run(wrapper + cmd, cwd=ROOT, capture_output=True,
                            text=True, env=local_env)
    reports = {p.name: p.read_text(errors='replace')
               for p in prefix.parent.glob(prefix.name + '.*')}
    passed = result.returncode == 0 and not any(
        marker in output for output in (result.stdout, result.stderr, *reports.values())
        for marker in REPORT_MARKERS)
    return {'command': cmd, 'code': result.returncode, 'pass': passed,
            'stdout': result.stdout, 'stderr': result.stderr, 'reports': reports}


def compare(args, selected):
    env = os.environ.copy()
    for key in ('EFS_TEST_SANITIZE', 'EFS_SANITIZE', 'EFS_TEST_TSAN', 'EFS_LEAK_WRAP'):
        env.pop(key, None)
    if args.mode == 'asan':
        env.update(EFS_TEST_SANITIZE='1', EFS_SANITIZE='1')
    elif args.mode == 'tsan':
        env.update(EFS_TEST_TSAN='1')
    limit = '900' if args.mode == 'native' else '3600'
    wrapper = ['timeout', '-k', '10', limit] if shutil.which('timeout') else []
    all_pass = True
    with tempfile.TemporaryDirectory(prefix='efs-harness-paired-') as tmp:
        root = Path(tmp)
        (root / 'sitecustomize.py').write_text(COUNTER_MODULE)
        env['PYTHONPATH'] = str(root)
        for repeat in range(args.repeat):
            comparison = (False, True) if repeat % 2 == 0 else (True, False)
            for reuse in comparison:
                start = time.monotonic()
                cpu_start = cpu_seconds()
                cache = Path(tempfile.mkdtemp(dir=root))
                log = cache / 'invocations.jsonl'
                run_env = dict(env, EFS_TEST_HARNESS_CACHE=str(cache) if reuse else '',
                               EFS_HARNESS_MEASURE_LOG=str(log))
                with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                    runs = list(pool.map(
                        lambda cmd: scenario(args.mode, cmd, cache, run_env, wrapper), selected))
                records = log.read_text().splitlines() if log.is_file() else []
                counts = Counter(json.loads(line)[0] for line in records)
                print(json.dumps({
                    'reuse': reuse, 'mode': args.mode, 'repeat': repeat + 1, 'jobs': args.jobs,
                    'seconds': time.monotonic() - start, 'cpu_seconds': cpu_seconds() - cpu_start,
                    'driver_invocations': {kind: counts[kind] for kind in PROBES}, 'commands': runs,
                }), flush=True)
                all_pass &= all(run['pass'] for run in runs)
    return 0 if all_pass else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('native', 'asan', 'tsan'))
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--jobs', type=int, default=1)
    parser.add_argument('--family', choices=FAMILIES)
    parser.add_argument('--list', action='store_true', help='print commands and exit')
    parser.add_argument('--case-order', help='replay a comma-separated order of the selected case names')
    args = parser.parse_args()
    if args.repeat < 1 or args.jobs < 1:
        parser.error('--repeat and --jobs must be positive')
    try:
        selected = commands(args.mode, args.family)
    except ValueError as error:
        parser.error(str(error))
    if args.case_order:
        order = args.case_order.split(',')
        by_name = {cmd[2]: cmd for cmd in selected}
        if len(by_name) != len(selected) or Counter(order) != Counter(by_name.keys()):
            parser.error('--case-order must name each selected case once and only once')
        selected = [by_name[name] for name in order]
    if args.list:
        print('\n'.join(shlex.join(cmd) for cmd in selected))
        return 0
    return compare(args, selected)


if __name__ == '__main__':
    raise SystemExit(main())
