#!/usr/bin/env python3
"""Pattern-init gate (K561): run each listed unit plain and with -ftrivial-auto-var-init=pattern.

Fails on a unit that is green plain and red with the pattern (a read of an uninitialised automatic
variable that the plain run hides), and on a unit that logs no compile line in the pattern run (it
did not take the flag, so it cannot count). Units red in both modes are reported, not failed.

The flag reaches every unit through a shim directory placed first on PATH: cc, gcc and clang call the
real compiler with the flag and log each call. A unit that names its compiler by a full path, or never
compiles, is not reached; it shows as NOT-RUN and fails the gate.

usage: python3 tests/pattern_init_gate.py [--list tests/pattern_init_units.txt] [--jobs 8] [--timeout 240] [--out DIR]
"""
import argparse
import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLAG = '-ftrivial-auto-var-init=pattern'


def make_shim(directory):
    """cc, gcc, clang in `directory`: log the call, then run the real compiler with the flag."""
    directory.mkdir(parents=True, exist_ok=True)
    for name in ('cc', 'gcc', 'clang'):
        real = shutil.which(name)  # resolved before the shim is first on PATH
        if real is None:
            continue
        script = directory / name
        script.write_text('#!/bin/sh\necho "%s $*" >> "$EFS_PI_LOG"\nexec "%s" %s "$@"\n' % (FLAG, real, FLAG))
        script.chmod(0o755)
    return directory


def run_unit(test, mode, shim, out, timeout):
    stem = Path(test).stem
    log = out / ('%s.%s.compile.log' % (mode, stem))
    log.write_text('')
    env = dict(os.environ)
    if mode == 'pattern':
        env['PATH'] = str(shim) + os.pathsep + env.get('PATH', '')
        env['CC'] = str(shim / 'cc')
        env['EFS_PI_LOG'] = str(log)
    try:
        r = subprocess.run([sys.executable, str(ROOT / 'tests' / test)], cwd=str(ROOT), env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        rc = r.returncode
        text = r.stdout.decode('utf-8', 'replace')
    except subprocess.TimeoutExpired:
        rc = None
        text = 'TIMEOUT after %d s' % timeout
    compiles = sum(1 for line in log.read_text().splitlines() if line.strip())
    (out / ('%s.%s.out' % (mode, stem))).write_text(text)
    return {'test': test, 'mode': mode, 'rc': rc, 'compiles': compiles}


def read_list(path):
    names = []
    for line in path.read_text().splitlines():
        line = line.split('#', 1)[0].strip()
        if line:
            names.append(line)
    return names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--list', default=str(ROOT / 'tests' / 'pattern_init_units.txt'))
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--timeout', type=int, default=240)
    ap.add_argument('--out', default=None)
    args = ap.parse_args()

    tests = read_list(Path(args.list))
    out = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix='efs-pattern-init-'))
    out.mkdir(parents=True, exist_ok=True)
    shim = make_shim(out / 'shim')

    jobs = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for test in tests:
            for mode in ('plain', 'pattern'):
                jobs.append(pool.submit(run_unit, test, mode, shim, out, args.timeout))
        results = [j.result() for j in jobs]

    by = {}
    for r in results:
        by.setdefault(r['test'], {})[r['mode']] = r

    failures = []
    for test in tests:
        p, q = by[test]['plain'], by[test]['pattern']
        if q['compiles'] == 0:
            verdict = 'NOT-RUN (no compile line with the flag)'
            failures.append((test, verdict))
        elif p['rc'] == 0 and q['rc'] != 0:
            verdict = 'GREEN->RED (candidate: product read, or the test)'
            failures.append((test, verdict))
        elif p['rc'] == 0:
            verdict = 'green both'
        else:
            verdict = 'red in both (plain rc %s, pattern rc %s)' % (p['rc'], q['rc'])
        print('%-44s compiles=%-3d plain=%-5s pattern=%-5s %s' % (test, q['compiles'], p['rc'], q['rc'], verdict))

    print('units %d, failures %d, artifacts %s' % (len(tests), len(failures), out))
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
