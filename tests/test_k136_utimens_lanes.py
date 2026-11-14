#!/usr/bin/env python3
"""K136 site 1: utimens on a hashed directory must leave every member of both groups with identical rows.

A directory in the HASHED layout keeps dentries and per-lane rows in shards of both Raft groups. A set-mtime on it is
two entries (the other group's lanes first, then the directory's own group); on devel the apply of the second entry
also rewrote the other group's lane rows, racing that group's creates and unlinks, which stamp the same rows. Three
members, one mount: member 3 stalls its apply of one group, then the other (test hook EFS_FAULT_GROUP_APPLY_FILE), so
the two groups sit at different log positions on it while two threads create and unlink names spread over the lanes of the directory, two set its times.
After SECS the writers stop and `assert_replicas_identical` must hold for both groups.
Usage: test_k136_utimens_lanes.py [SECS [churn|touch|both]] (the one-sided modes tell the two writers of the lane rows apart). Skipped (NOTRUN) without FUSE."""
import os, shutil, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

if not k.fuse_ok():
    print('K136 utimens lanes: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
secs = float(sys.argv[1]) if len(sys.argv) > 1 else 90.0
mode = sys.argv[2] if len(sys.argv) > 2 else 'both'
work = Path(tempfile.mkdtemp(prefix='efs-k136u-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
env['EFS_FAULT_DIR_SPREAD_MIN'] = '4'
hold = work / 'hold'
c = k.Cluster(work, 'c', (1, 2, 3), env)
passed = False
try:
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1, quota='8G',
                extra_env={'EFS_FAULT_GROUP_APPLY_FILE': str(hold)} if n == 3 else None)
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'ma')
    d = m.path / 'd'
    d.mkdir()
    for i in range(16):
        (d / f'seed{i}').write_text('x')
    # the spread drain moves the names to the hashed shards: per-directory-lane rows (DSEQ) appear in both groups
    end = time.monotonic() + 60 * k.SLOW
    while not all((x := k.kv_digest(c, 1, g)) and x['kinds'].get(12, (0, 0))[0] for g in (0, 2)):
        assert time.monotonic() < end, 'the directory never reached the hashed layout in both groups'
    stop = time.monotonic() + secs
    n_ut, n_cr = [0, 0], [0, 0]

    def churn(w):
        i = 0
        while time.monotonic() < stop:
            p = d / f'w{w}-{i % 64}'
            try:
                p.write_text('y')
                os.unlink(p)
                n_cr[w] += 1
            except OSError:
                pass
            i += 1

    def touch(w):
        t = 1_700_000_000 + w
        while time.monotonic() < stop:
            t += 2
            try:
                os.utime(d, (t, t))
                n_ut[w] += 1
            except OSError:
                pass
    th = [threading.Thread(target=churn, args=(w,), daemon=True) for w in range(2) if mode != 'touch'] + \
         [threading.Thread(target=touch, args=(w,), daemon=True) for w in range(2) if mode != 'churn']
    [t.start() for t in th]
    sched = threading.Event()   # never set: timed waits are the schedule of the stalls
    for g in (0, 2) * 100:
        if time.monotonic() >= stop:
            break
        hold.write_text(str(g))
        sched.wait(min(8, max(0, stop - time.monotonic())))
        hold.unlink()
        sched.wait(min(3, max(0, stop - time.monotonic())))
    [t.join() for t in th]
    print(f'K136 utimens: {sum(n_cr)} create/unlink pairs, {sum(n_ut)} utimens', flush=True)
    assert (sum(n_ut) or mode == 'churn') and (sum(n_cr) or mode == 'touch'), (n_ut, n_cr)
    m.close()
    k.assert_replicas_identical(c)
    passed = True
    print('K136 utimens lanes: PASS')
finally:
    c.stop_all()
    if passed:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print('kept', work)
