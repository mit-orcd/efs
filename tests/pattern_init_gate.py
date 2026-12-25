#!/usr/bin/env python3
"""Pattern-init gate (K561's class, 1.0.2): the units built with -ftrivial-auto-var-init=pattern.

A stack variable nobody set is 0xFEFE... (gcc; 0xAAAA... clang) instead of a lucky zero, so a pointer in it faults. Builds libefs.a and the
unit binaries with the flag (gcc 14 by path, EFS_PI_GCC14) and runs every test command of `make -n test`.

No daemon and no mount, on any host: efsd, efs-fuse and efs-mgmt are never built. A stand-in takes each one's place and
logs that the command started it, so what a unit needs is observed, not guessed from its text. A fuse mount seen under
this tree fails the gate.

  PASS    exit 0
  FAIL    any other exit of a unit that started no daemon (timeout included), and a build that failed: a unit binary
          that is not there, or a failed last compiler call, whatever the harness then answered
  NOTRUN  named one by one: a toolchain piece the compiler or linker names as missing (MISSING), starts a daemon, or
          says NOTRUN itself (exit 77)
Exit 0 only with no FAIL, the library built, no mount seen and at least one PASS.

Run it from a fresh `git archive` tree with deps/ in place, TMPDIR and EFS_STORE_ROOT on the data volume:
    python3 tests/pattern_init_gate.py [--jobs N] [--timeout S] [--out DIR] [--no-pattern] [-k REGEX]
--no-pattern is the control run, -k selects commands.

What shows that the flag, and not a test, catches K561's class (2026-12-24, devel 053dd76e95bb): in a scratch copy,
put `struct pull_absent ab; ab.bits = absent; ab.base = start_ci; ab.end = end_ci;` back into
efs_client_pull_chunks_range_absent (src/client/ops.c, undoing 9460477bfa) and replace `fill_stack();` in
tests/test_stale_pull_order.py's merge_base() by `(void)fill_stack;` (the reproducer fills the stack itself, so with it
the test is red without the flag too). Then `-k test_stale_pull_order` is FAIL, and with --no-pattern PASS.
Not covered: the test-long and test-slow commands.
"""
import argparse
import concurrent.futures
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLAG = '-ftrivial-auto-var-init=pattern'
GCC14 = os.environ.get('EFS_PI_GCC14', '/opt/rh/gcc-toolset-14/root/usr/bin')
DAEMONS = ('efsd', 'efs-fuse', 'efs-mgmt', 'tests/faults/efsd', 'tests/nodirect_fs')
# Tests of the build itself, which the shim and the flag change; named, never silently left out.
NOT_HERE = {'test_build_libfuse.py': 'checks the build commands, which the shim changes',
            'test_harness_build.py': 'checks the build commands, which the shim changes',
            'test_txn_stack_frames.py': 'a stack frame limit; the flag changes frame sizes'}
# The only build failures that are the host's and not the tree's, by the compiler's or linker's own words.
MISSING = (r'cannot find -l(a|t|l|ub)san\b|cannot find lib(a|t|l)san_preinit\.o'
           r'|fatal error: (valgrind|fuse3?)[A-Za-z0-9_./]*\.h: No such file or directory')
COMMAND = re.compile(r'^(?:\w+=\S* )*(?:timeout \S+ )?(?:(?:python3|bash) (?:-\S+ )*(?:tests|scripts)/|\./tests/)')


def script(path, body):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\n' + body)
    path.chmod(0o755)


def make_shim(directory, flags):
    """cc, gcc, clang: the real compiler with `flags` last, each call's outcome noted in $EFS_PI_LOG."""
    for name in ('cc', 'gcc', 'clang'):
        real = shutil.which(name)
        if real:
            script(directory / name, 'err=$(mktemp) || exit 1\n"%s" "$@" %s 2>"$err"\nrc=$?\ncat "$err" >&2\n'
                   'why=\nif [ $rc != 0 ]; then why=$(grep -m1 -oE \'%s\' "$err"); fi\nrm -f "$err"\n'
                   'echo "CC $rc $why" >> "${EFS_PI_LOG:-/dev/null}"\nexit $rc\n' % (real, flags, MISSING))


def mounted_here():
    try:
        lines = Path('/proc/mounts').read_text().splitlines()
    except OSError:
        return []
    mine = (str(ROOT), os.environ.get('TMPDIR') or str(ROOT), os.environ.get('EFS_STORE_ROOT') or str(ROOT))
    return [l for l in lines if ' fuse' in l and any(m in l for m in mine)]


def run_one(index, command, env, out, timeout):
    why = next((w for t, w in NOT_HERE.items() if t in command), None)
    if why:
        return 'NOTRUN', why
    log = out / ('%d.compile' % index)
    log.write_text('')
    with open(out / ('%d.out' % index), 'w+', errors='replace') as fh:
        p = subprocess.Popen(['bash', '-c', command], cwd=ROOT, env=dict(env, EFS_PI_LOG=str(log)), stdout=fh,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)
        try:
            rc = p.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)  # this command's own process group
            p.wait()
            rc = 'timeout'
        fh.seek(0)
        text = fh.read()
    notes = log.read_text()
    missing = [b for b in re.findall(r'\./(tests/[\w/]+)', command) if not (ROOT / b).exists()]
    if missing:  # built again alone, for the compiler's own words on why
        said = subprocess.run(['make', '-k', *missing], cwd=ROOT, env=env, capture_output=True, text=True,
                              errors='replace').stderr
        piece = re.search(MISSING, said)
        if piece:
            return 'NOTRUN', 'missing toolchain: ' + piece.group(0)
        return 'FAIL', 'cannot build ' + ' '.join(missing)
    if rc == 0 and not re.search(r'^NOTRUN', text, re.M):
        return 'PASS', ''
    started = sorted(set(re.findall(r'^DAEMON (\S+)', notes, re.M)))
    if started:
        return 'NOTRUN', 'starts ' + ' '.join(started)
    said = re.findall(r'^.*NOTRUN.*$', text, re.M)
    if said and rc in (0, 77):
        return 'NOTRUN', 'says ' + said[-1][:160]
    # The last compiler call: a harness may first try a link that is meant to fail.
    final = re.findall(r'^CC (\d+) (.*)$', notes, re.M)[-1:]
    if final and final[0][0] != '0':
        if final[0][1]:
            return 'NOTRUN', 'missing toolchain: ' + final[0][1]
        errors = [l for l in text.splitlines() if re.search(r'error:|undefined reference|cannot find', l)]
        error = next((l for l in errors if 'collect2' not in l), text.strip().rsplit('\n', 1)[-1])
        return 'FAIL', 'cannot build: ' + error[:160]
    last = text.strip().splitlines()[-1][:160] if text.strip() else ''
    if rc in (0, 77):
        return 'NOTRUN', last
    return 'FAIL', 'rc %s: %s' % (rc, last)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--timeout', type=int, default=120)
    ap.add_argument('--out')
    ap.add_argument('--no-pattern', action='store_true')
    ap.add_argument('-k', default='')
    args = ap.parse_args()
    start = time.time()
    built = [d for d in DAEMONS if (ROOT / d).exists()]
    if built:
        print('pattern-init gate: %s exists; run from a fresh archive tree (the gate puts stand-ins there)' % built[0])
        return 2
    out = Path(args.out or tempfile.mkdtemp(prefix='efs-pattern-init-')).resolve()
    out.mkdir(parents=True, exist_ok=True)
    if os.path.isdir(GCC14):
        os.environ['PATH'] = GCC14 + os.pathsep + os.environ['PATH']
    make_shim(out / 'shim', '-Wno-error' + ('' if args.no_pattern else ' ' + FLAG))
    env = dict(os.environ, PATH=str(out / 'shim') + os.pathsep + os.environ['PATH'], CC=str(out / 'shim/cc'))

    def make(*a):
        return subprocess.run(['make', *a], cwd=ROOT, env=env, capture_output=True, text=True, errors='replace')

    for name in ('PKG_CONFIG_PATH', 'LD_LIBRARY_PATH'):  # make's exports: the private libfuse, as under make test
        env[name] = make('-s', '--eval=pi-env: ; @echo "$(%s)"' % name, 'pi-env').stdout.strip()
    dry = make('-n', 'test').stdout
    commands = list(dict.fromkeys(l.strip() for l in dry.splitlines() if COMMAND.match(l.strip())))
    commands = [c for c in commands if re.search(args.k, c)]
    bins = make('-s', '--eval=pi-bins: ; @echo $(TEST_BINS) $(TEST_SPECIAL_BINS)', 'pi-bins').stdout.split()
    bins = [b for b in bins if b not in DAEMONS]
    library = make('-s', '--eval=pi-lib: ; @echo $(LIB)', 'pi-lib').stdout.strip()  # its name is make's (K416)
    if not commands or not bins or not library:
        print('pattern-init gate: make names no test command, no unit binary or no library')
        return 2
    lib = make('-j%d' % args.jobs, 'CC=' + str(out / 'shim/cc'), library)
    (out / 'build.log').write_text(lib.stdout + lib.stderr)
    if lib.returncode:
        print('pattern-init gate: FAIL, %s does not build (%s)' % (library, out / 'build.log'))
        return 1
    bins = sorted(set(bins).union(*(re.findall(r'\./(tests/[\w/]+)', c) for c in commands)))
    units = make('-k', '-j%d' % args.jobs, 'CC=' + str(out / 'shim/cc'), *bins, 'decoder-bins', 'efs-kv-bench')
    (out / 'build.log').write_text(lib.stdout + lib.stderr + units.stdout + units.stderr)
    for d in DAEMONS:
        script(ROOT / d, 'echo "DAEMON %s" >> "${EFS_PI_LOG:-%s}"\nexit 127\n' % (d, out / 'unattributed'))

    seen, done = set(), threading.Event()

    def watch():
        while not done.wait(0.2):
            seen.update(mounted_here())

    threading.Thread(target=watch, daemon=True).start()
    with concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(lambda ic: run_one(ic[0], ic[1], env, out, args.timeout), enumerate(commands, 1)))
    # A test that empties the environment hides which unit started the stand-in: each FAIL runs again alone.
    unattributed = out / 'unattributed'
    for i, (verdict, why) in enumerate(results):
        if verdict != 'FAIL':
            continue
        unattributed.write_text('')
        # The rerun writes the same files: keep the failing attempt's, which is what the FAIL line stands for.
        for kind in ('out', 'compile'):
            os.replace(out / ('%d.%s' % (i + 1, kind)), out / ('%d.first.%s' % (i + 1, kind)))
        results[i] = verdict, '%s [%d.first.out]' % (why, i + 1)
        again = run_one(i + 1, commands[i], env, out, args.timeout)
        started = sorted(set(re.findall(r'^DAEMON (\S+)', unattributed.read_text(), re.M)))
        if started and again[0] != 'PASS':
            results[i] = 'NOTRUN', 'starts ' + ' '.join(started)
    done.set()
    count = {v: 0 for v in ('PASS', 'FAIL', 'NOTRUN')}
    for i, (c, (verdict, why)) in enumerate(zip(commands, results), 1):
        count[verdict] += 1
        if verdict != 'PASS':
            print('%-6s %d %s :: %s' % (verdict, i, c, why))
    for m in sorted(seen):
        print('MOUNTED ' + m)
    bad = count['FAIL'] or seen or not count['PASS']
    print('pattern-init gate%s: %s (%d commands: %d PASS, %d FAIL, %d NOTRUN) in %d s, output in %s' % (
        ' CONTROL (no flag)' if args.no_pattern else '', 'FAIL' if bad else 'PASS', len(commands), count['PASS'],
        count['FAIL'], count['NOTRUN'], time.time() - start, out))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
