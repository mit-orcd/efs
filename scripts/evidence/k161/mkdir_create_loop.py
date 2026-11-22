#!/usr/bin/env python3
"""K161: does open(d/t, 'wb') ever return ENOENT right after a successful os.mkdir(d) on the same mount?

Same cluster shape as scripts/evidence/k158/link_symlink_loop.py (EFS_FAULT_DIR_SPREAD_MIN=64, 3 loopback
members, one mount). K161_WORKERS processes run K161_ROUNDS rounds each: mkdir d, open d/t. On a failure the
script records errno, whether stat(d) succeeds at once and whether a second open succeeds. K161_SUITE=1 runs
the POSIX core suite beside the workers; K161_TRACE=1 sets EFS_OPID_TRACE_VERBOSE for the mount.
Prints `MKDIR-CREATE {json}` with the loadavg; exit 1 on any failure. The work tree (mount and daemon logs)
is kept when K161_KEEP=1 and its path printed. TMPDIR on the test host."""
import json, os, subprocess, sys, tempfile, time
from multiprocessing import get_context
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

WORKERS = int(os.environ.get('K161_WORKERS', '8'))
ROUNDS = int(os.environ.get('K161_ROUNDS', '300'))


def worker(args):
    base, w = args
    bad = []
    for i in range(ROUNDS):
        d = os.path.join(base, 'w%d-%d' % (w, i))
        t = os.path.join(d, 't')
        try:
            os.mkdir(d)
        except OSError as e:
            bad.append(dict(w=w, i=i, why='mkdir errno %d' % e.errno)); continue
        try:
            os.close(os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644))
        except OSError as e:
            row = dict(w=w, i=i, why='create errno %d' % e.errno, at=round(time.time(), 3))
            try:
                os.stat(d); row['stat_d'] = 'ok'
            except OSError as e2:
                row['stat_d'] = 'errno %d' % e2.errno
            try:
                os.close(os.open(t, os.O_WRONLY | os.O_CREAT, 0o644)); row['second_open'] = 'ok'
            except OSError as e3:
                row['second_open'] = 'errno %d' % e3.errno
            bad.append(row)
    return bad


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k161-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='64')
    menv = dict(env)
    if os.environ.get('K161_TRACE'):
        menv['EFS_OPID_TRACE_VERBOSE'] = '1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    bad = []
    suite = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=30)
        m = k.Mount(c, 1, 'mnt', env=menv)
        base = m.path / 'k161'
        base.mkdir()
        t0 = time.monotonic()
        load0 = os.getloadavg()[0]
        sp = None
        if os.environ.get('K161_SUITE'):
            sp = subprocess.Popen([sys.executable, str(Path(__file__).resolve().parents[3] / 'tests/posix/posix_suite.py'),
                                   str(m.path), '--suite', 'core', '--keep', '--tag', 'k161'],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        with get_context('fork').Pool(WORKERS) as pool:
            for r in pool.map(worker, [(str(base), w) for w in range(WORKERS)]):
                bad += r
        if sp:
            out = sp.communicate(timeout=900)[0]
            suite = [l for l in out.splitlines() if l.startswith('FAIL') or 'summary' in l][-8:]
        r = dict(workers=WORKERS, rounds=ROUNDS, runs=WORKERS * ROUNDS, seconds=round(time.monotonic() - t0, 1),
                 load_start=load0, load_end=os.getloadavg()[0], failures=len(bad), first=bad[:5], suite=suite,
                 work=str(work) if os.environ.get('K161_KEEP') else None)
        print('MKDIR-CREATE ' + json.dumps(r), flush=True)
    finally:
        c.stop_all()
    if not os.environ.get('K161_KEEP'):
        subprocess.run(['rm', '-rf', str(work)])
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
