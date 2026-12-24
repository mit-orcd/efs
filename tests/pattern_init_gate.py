#!/usr/bin/env python3
"""Pattern-init gate (K561, 1.0.2).

Builds libefs.a and the unmounted test binaries twice in this tree, once plain and once with
-ftrivial-auto-var-init=pattern, then runs every listed unit and binary against the library of its own
build. Fails on:
  - a unit or binary green in the plain run and red in the pattern run (GREEN->RED, the candidate),
  - a unit that logs no compile line in the pattern run (NOT-RUN: it did not take the flag),
  - a library build that fails in either mode (BUILD).
Units red in both modes are reported, not failed.

The compiler is gcc 14 by path where it exists (GCC14, default /opt/rh/gcc-toolset-14/root/usr/bin),
otherwise whatever cc/gcc/clang PATH finds (clang on macOS). The flag and the build's -Wno-error reach
every compile through a shim directory: make is run with CC pointing at the shim, and each unit's
harness finds cc through a shim first on PATH. No test or Makefile is edited.

Run it from an unpacked archive of the tree, not from a working checkout: it runs make clean between
the two builds.

usage: python3 tests/pattern_init_gate.py [--units tests/pattern_init_units.txt] [--bins tests/pattern_init_bins.txt]
                                          [--jobs 8] [--timeout 240] [--out DIR] [--skip-build]
"""
import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLAG = '-ftrivial-auto-var-init=pattern'
GCC14 = os.environ.get('EFS_PI_GCC14', '/opt/rh/gcc-toolset-14/root/usr/bin')


def toolset_first_on_path():
    """gcc 14 by path where it exists; otherwise the PATH compiler stays (clang on macOS)."""
    if os.path.isdir(GCC14):
        os.environ['PATH'] = GCC14 + os.pathsep + os.environ.get('PATH', '')
        return GCC14
    return None


def make_shim(directory, flags):
    """cc, gcc, clang in `directory`: log each call to $EFS_PI_LOG, then run the real compiler with `flags`."""
    directory.mkdir(parents=True, exist_ok=True)
    for name in ('cc', 'gcc', 'clang'):
        real = shutil.which(name)  # resolved on the PATH in force before the shim is first
        if real is None:
            continue
        script = directory / name
        script.write_text('#!/bin/sh\necho "%s $*" >> "$EFS_PI_LOG"\nexec "%s" %s "$@"\n' % (flags, real, flags))
        script.chmod(0o755)
    return directory


def run_cmd(args, cwd, log, env, timeout=None):
    with open(str(log), 'w') as fh:
        try:
            r = subprocess.run(args, cwd=str(cwd), env=env, stdout=fh, stderr=subprocess.STDOUT, timeout=timeout)
            return r.returncode
        except subprocess.TimeoutExpired:
            return None


def build(mode, out, jobs, env):
    """make clean, then libefs.a and the test binaries with the mode's flags; returns (rc, compile log)."""
    flags = (FLAG + ' ' if mode == 'pattern' else '') + '-Wno-error'
    shim = make_shim(out / ('build-shim-' + mode), flags)
    benv = dict(env, EFS_PI_LOG=str(out / ('build-%s.compiles' % mode)))
    Path(benv['EFS_PI_LOG']).write_text('')
    run_cmd(['make', '-k', 'clean'], ROOT, out / ('clean-%s.log' % mode), env)
    rc = run_cmd(['make', '-k', '-j%d' % jobs, 'libefs.a', 'tests', 'CC=' + str(shim / 'cc')], ROOT,
                 out / ('build-%s.log' % mode), benv)
    return rc, Path(benv['EFS_PI_LOG'])


def run_target(target, mode, shim, out, timeout):
    stem = Path(target).stem
    log = out / ('%s.%s.compile.log' % (mode, stem))
    log.write_text('')
    env = dict(os.environ)
    if mode == 'pattern':
        env['PATH'] = str(shim) + os.pathsep + env.get('PATH', '')
        env['CC'] = str(shim / 'cc')
        env['EFS_PI_LOG'] = str(log)
    if target.endswith('.py'):
        cmd = [sys.executable, str(ROOT / 'tests' / target)]
    else:
        cmd = [str(ROOT / target)]
    try:
        r = subprocess.run(cmd, cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           timeout=timeout)
        rc, text = r.returncode, r.stdout.decode('utf-8', 'replace')
    except subprocess.TimeoutExpired:
        rc, text = None, 'TIMEOUT after %d s' % timeout
    except OSError as e:  # a binary the build did not produce: recorded red, not a crash
        rc, text = 127, 'NOT BUILT: %s' % e
    compiles = sum(1 for line in log.read_text().splitlines() if line.strip())
    (out / ('%s.%s.out' % (mode, stem))).write_text(text)
    return {'target': target, 'mode': mode, 'rc': rc, 'compiles': compiles}


def read_list(path):
    names = []
    for line in path.read_text().splitlines():
        line = line.split('#', 1)[0].strip()
        if line:
            names.append(line)
    return names


def linux_guarded_c_files():
    """The .c files under src with Linux-only branches (__linux__ guards)."""
    found = []
    for p in sorted((ROOT / 'src').rglob('*.c')):
        if '__linux__' in p.read_text(errors='replace'):
            found.append(str(p.relative_to(ROOT)))
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--units', default=str(ROOT / 'tests' / 'pattern_init_units.txt'))
    ap.add_argument('--bins', default=str(ROOT / 'tests' / 'pattern_init_bins.txt'))
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--timeout', type=int, default=240)
    ap.add_argument('--out', default=None)
    ap.add_argument('--skip-build', action='store_true', help='run the units only (units that need no libefs.a)')
    args = ap.parse_args()

    out = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix='efs-pattern-init-'))
    out.mkdir(parents=True, exist_ok=True)
    gcc14 = toolset_first_on_path()
    env = dict(os.environ)
    failures = []
    builds = {}
    units = read_list(Path(args.units))
    bins = read_list(Path(args.bins))
    results = []
    # Each mode builds, then runs its own targets, before the next mode builds over the same tree.
    for mode in ('plain', 'pattern'):
        if not args.skip_build:
            rc, _ = build(mode, out, args.jobs, env)
            builds[mode] = rc
            if rc != 0:
                failures.append(('BUILD', 'libefs.a / tests build rc %s in %s mode (log %s)' % (
                    rc, mode, out / ('build-%s.log' % mode))))
            if mode == 'pattern':
                lines = (out / 'build-pattern.compiles').read_text().splitlines()
                flagged = {f: sum(1 for l in lines if FLAG in l and f in l) for f in linux_guarded_c_files()}
                guarded = sorted(f for f, n in flagged.items() if n > 0)
                print('linux-guarded .c files compiled with the flag: %d of %d (%s)' % (
                    len(guarded), len(flagged), ', '.join(guarded)))
        shim = make_shim(out / ('run-shim-' + mode), FLAG if mode == 'pattern' else '')
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futs = [pool.submit(run_target, t, mode, shim, out, args.timeout) for t in units + bins]
            results += [f.result() for f in futs]

    by = {}
    for r in results:
        by.setdefault(r['target'], {})[r['mode']] = r
    rows = []
    for t in units + bins:
        p, q = by[t]['plain'], by[t]['pattern']
        if q['compiles'] == 0 and t.endswith('.py'):
            verdict = 'NOT-RUN (no compile line with the flag)'
            failures.append((t, verdict))
        elif p['rc'] == 0 and q['rc'] != 0:
            verdict = 'GREEN->RED (candidate: product read, or the test)'
            failures.append((t, verdict))
        elif p['rc'] == 0:
            verdict = 'green both'
        else:
            verdict = 'red in both (plain rc %s, pattern rc %s)' % (p['rc'], q['rc'])
        rows.append((t, q['compiles'], p['rc'], q['rc'], verdict))
        print('%-44s compiles=%-3d plain=%-5s pattern=%-5s %s' % (t, q['compiles'], p['rc'], q['rc'], verdict))
    (out / 'results.json').write_text(json.dumps({'builds': builds, 'failures': failures, 'rows': rows}, indent=1))
    print('compiler %s; targets %d; failures %d; artifacts %s' % (gcc14 or 'PATH cc', len(units) + len(bins), len(failures), out))
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
