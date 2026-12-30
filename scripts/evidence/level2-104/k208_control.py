#!/usr/bin/env python3
"""K208 control: tests/test_k208_shrink_beside_fsync.py five times on S and five on 1.0.3, then the rule fixed before it.

On fstor007, source sent first (send-src.sh for both commits), host held at the tracker:
    python3 k208_control.py                 # build both trees, run S, base, S, base, ... (10 runs), print the table
    python3 k208_control.py --table RUNDIR  # print the table of an existing run directory again
    python3 k208_control.py --self-check    # the rule and the line parser, no host needed
Refuses an existing run directory; removes nothing (the test itself deletes its store when it passes, as in p1)."""
import os, re, subprocess, sys, time
from pathlib import Path

SIDES = {'s': '376482a5d5827a232ad4f8bd308603d066ab0ae7', 'base': 'fa53680e6cfe'}
RUN = Path('/data1/efs/runs/104k208b-c60d')
MOUNTS = '/data1/efs/mounts/104k208'
TEST = 'tests/test_k208_shrink_beside_fsync.py'
ERRORS = re.compile(r'^  (pwrite\(|fsync\(\) of|ftruncate\(|close\(\) on|[AB] sees size|B reads other).*|^Traceback.*', re.M)


def parse(text):
    """(stale, repack) or None, the longest fsync() per cell, the error lines."""
    m = re.search(r'^run: (\d+) stale rounds on A, (\d+) report-repack lines', text, re.M)
    cells = re.findall(r'^([a-z ]+): \d+ fsync\(\), longest ([0-9.]+) s;', text, re.M)
    return (int(m[1]), int(m[2])) if m else None, cells, [e.group(0).strip() for e in ERRORS.finditer(text)]


def rule(s, base):
    """s, base: how many of each side's five runs engaged (stale + repack > 0)."""
    if s >= 4:  # decides by itself, whatever the base does
        return "guard's timing: test row, tag not blocked"
    if s <= 1 and base >= 4:
        return "1.0.4 changed the timing between a REPORT's pack and apply: found before the tag"
    return 'the test cannot tell: test row, the reviewer decides the tag on the reading, limit on the release page'


def wait_load(label, limit_s=3600):
    """No run starts while the 1-minute load is above 4; a run already started stands."""
    end = time.time() + limit_s
    while (load := os.getloadavg()[0]) > 4:
        if time.time() > end:
            sys.exit(f'NOTRUN from {label}: load {load:.2f} stayed above 4 for {limit_s} s')
        time.sleep(10)
    print(f'{label} starts at load {load:.2f}', flush=True)


def table(run):
    engaged = dict.fromkeys(SIDES, 0)
    dirty = 0
    for side in SIDES:
        for i in range(1, 6):
            f = run / f'{side}-{i}.log'
            counts, cells, errors = parse(f.read_text(errors='replace') if f.exists() else '')
            engaged[side] += bool(counts and sum(counts))
            dirty += bool(errors) or counts is None
            said = 'no "run:" line' if counts is None else f'run: {counts[0]} stale rounds, {counts[1]} report-repack lines'
            print(f'{side} {i}: {said} | ' + ', '.join(f'{c} {v}' for c, v in cells)
                  + f' | errors: {"; ".join(errors) or "none"}')
    print(f'engaged: S {engaged["s"]} of 5, base {engaged["base"]} of 5')
    print(f'errors or missing runs: {dirty} of 10 (must be 0)')
    print('rule: ' + rule(engaged['s'], engaged['base']))


def self_check():
    good = 'burst: 642 fsync(), longest 0.004 s; 30 shrinks; 0 stale rounds\nrun: 0 stale rounds on A, 5 report-repack lines on the members\n'
    assert parse(good) == ((0, 5), [('burst', '0.004')], [])
    bad = ('K208 shrink beside fsync: FAIL\n  fsync() of 4096 at 0: Input/output error after 30.00 s\n'
           '  no report-repack line on any member: the run tested nothing\n')
    assert parse(bad) == (None, [], ['fsync() of 4096 at 0: Input/output error after 30.00 s'])
    assert all(rule(*p).startswith("guard's") for p in ((5, 5), (4, 4), (5, 3), (4, 0)))
    assert rule(1, 4).startswith('1.0.4') and rule(0, 5).startswith('1.0.4')
    assert all(rule(*p).startswith('the test cannot') for p in ((2, 5), (3, 5), (1, 3), (0, 0)))
    print('self-check OK')


def main():
    RUN.mkdir()  # refuses an existing run
    Path(MOUNTS).mkdir(parents=True, exist_ok=True)
    src = os.path.expanduser('~/orcd/scratch/efs/efs-src.git')
    envs = {}
    for side, sha in SIDES.items():
        c, tree = sha[:12], RUN / side
        for d in (tree, RUN / f'{side}-stores', RUN / f'{side}-tmp'):
            d.mkdir()
        subprocess.run(f'set -o pipefail; git -C {src} archive src/{c}-tree | tar -x -C {tree}', shell=True,
                       executable='/bin/bash', check=True)
        envs[side] = dict(os.environ, EFS_GIT_ID=c, EFS_GIT_DESCRIBE=c, EFS_GIT_BRANCH='gate101', EFS_TRANSPORT='tcp',
                          EFS_STORE_ROOT=str(RUN / f'{side}-stores'), TMPDIR=str(RUN / f'{side}-tmp'),
                          EFS_MOUNT_ROOT=MOUNTS, PYTHONDONTWRITEBYTECODE='1')
        # tests/faults/efsd: the server the test starts
        with open(RUN / f'{side}-build.log', 'wb') as out:
            subprocess.run(['make', '-j16', 'all', 'efsd', 'tests/faults/efsd'], cwd=tree, env=envs[side], stdout=out, stderr=out, check=True)
    for i in range(1, 6):
        for side in SIDES:  # alternated, so a change in the host's load falls on both
            wait_load(f'{side}-{i}')
            start = int(time.time())
            with open(RUN / f'{side}-{i}.log', 'wb') as out:
                try:
                    rc = subprocess.run(['python3', TEST], cwd=RUN / side, env=envs[side], stdout=out, stderr=out,
                                        timeout=600).returncode
                except subprocess.TimeoutExpired:
                    rc = 'timeout'
            print(f'{side}-{i} rc {rc} start {start} end {int(time.time())}', flush=True)
    table(RUN)
    print('CONTROLDONE')


if __name__ == '__main__':
    if sys.argv[1:] == ['--self-check']:
        self_check()
    elif sys.argv[1:2] == ['--table']:
        table(Path(sys.argv[2]))
    elif not sys.argv[1:]:
        main()
    else:
        sys.exit(__doc__)
