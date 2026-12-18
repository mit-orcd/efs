#!/usr/bin/env python3
"""K161 guard (BUSY, not NOT_FOUND, after mkdir): does open(d/t, 'wb') ever return ENOENT right after a successful os.mkdir(d) on the same mount?

Same cluster shape as scripts/evidence/k158/link_symlink_loop.py (EFS_FAULT_DIR_SPREAD_MIN=64, 3 loopback
members, one mount). K161_WORKERS processes run K161_ROUNDS rounds each: mkdir d, then one operation that uses d at once. K161_OPS is
a comma list of create (default), mkdir, rename, link, symlink, readdir, rmdir, chmod, utimens, setxattr, listxattr; every operation gets its own fresh
directory each round. On a failure the script records the errno and whether stat(d) succeeds at once. K161_SUITE=1 runs
the POSIX core suite beside the workers; K161_TRACE=1 sets EFS_OPID_TRACE_VERBOSE for the mount.
Prints `MKDIR-CREATE {json}` (failures per operation) with the loadavg; exit 1 on any failure. The work tree (mount and daemon logs)
is kept when K161_KEEP=1 and its path printed. TMPDIR on the test host."""
import json, os, subprocess, sys, tempfile, time
from multiprocessing import get_context
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

WORKERS = int(os.environ.get('K161_WORKERS', '8'))
ROUNDS = int(os.environ.get('K161_ROUNDS', '300'))


OPS = os.environ.get('K161_OPS', 'create').split(',')


def one(op, base, w, i):
    """mkdir d, then one operation that uses d (or d's row) at once; returns None or the failing errno row."""
    d = os.path.join(base, '%s-w%d-%d' % (op, w, i))
    src = os.path.join(base, 's-%s-w%d-%d' % (op, w, i))
    if op in ('rename', 'link'):
        os.close(os.open(src, os.O_WRONLY | os.O_CREAT, 0o644))
    try:
        os.mkdir(d)
    except OSError as e:
        return dict(op=op, w=w, i=i, why='mkdir errno %d' % e.errno)
    try:
        if op == 'create':
            os.close(os.open(os.path.join(d, 't'), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644))
        elif op == 'mkdir':
            os.mkdir(os.path.join(d, 'e'))
        elif op == 'rename':
            os.rename(src, os.path.join(d, 'g'))
        elif op == 'link':
            os.link(src, os.path.join(d, 'l'))
        elif op == 'symlink':
            os.symlink('x', os.path.join(d, 's'))
        elif op == 'readdir':
            os.listdir(d)
        elif op == 'rmdir':
            os.rmdir(d)
        elif op == 'chmod':
            os.chmod(d, 0o700)
        elif op == 'utimens':
            os.utime(d, ns=(1_000_000_000, 2_000_000_000))
        elif op == 'setxattr':
            os.setxattr(d, 'user.k161', b'v')
        elif op == 'listxattr':
            os.listxattr(d)
        else:
            raise SystemExit('unknown K161_OPS entry ' + op)
    except OSError as e:
        row = dict(op=op, w=w, i=i, why='%s errno %d' % (op, e.errno), at=round(time.time(), 3))
        try:
            os.stat(d); row['stat_d'] = 'ok'
        except OSError as e2:
            row['stat_d'] = 'errno %d' % e2.errno
        return row
    return None


def worker(args):
    base, w = args
    bad = []
    for i in range(ROUNDS):
        for op in OPS:
            r = one(op, base, w, i)
            if r:
                bad.append(r)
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
        by_op = {op: sum(1 for b in bad if b['op'] == op) for op in OPS}
        r = dict(workers=WORKERS, rounds=ROUNDS, ops=OPS, runs=WORKERS * ROUNDS * len(OPS), failures_by_op=by_op, seconds=round(time.monotonic() - t0, 1),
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
