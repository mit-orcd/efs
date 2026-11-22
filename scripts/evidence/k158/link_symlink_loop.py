#!/usr/bin/env python3
"""K158: does link() of a symlink ever give a name that is not the symlink (POSIX core `link_of_symlink`)?

Same cluster shape as scripts/evidence/ao/qualify_ao_readdir.py (EFS_FAULT_DIR_SPREAD_MIN=64, 3 loopback members,
one mount). WORKERS processes each run ROUNDS times, in a fresh directory: create t, symlink l -> t, os.link(l, h,
follow_symlinks=False), then the exact checks of link_of_symlink, plus on a failure the raw facts (lstat and stat of
l, h, t; readlink). K158_SUITE=1 also runs the unchanged POSIX core suite beside the workers (the ao shape).
Prints `LINK-SYMLINK {json}`; exit 1 on any failure. TMPDIR on the test host."""
import json, os, subprocess, sys, tempfile, time
from multiprocessing import get_context
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

WORKERS = int(os.environ.get('K158_WORKERS', '8'))
ROUNDS = int(os.environ.get('K158_ROUNDS', '300'))


def facts(p):
    out = {}
    for name, fn in (('lstat', os.lstat), ('stat', os.stat)):
        try:
            s = fn(p)
            out[name] = dict(ino=s.st_ino, mode=oct(s.st_mode), nlink=s.st_nlink, size=s.st_size)
        except OSError as e:
            out[name] = 'errno %d' % e.errno
    return out


def worker(args):
    base, w = args
    bad = []
    for i in range(ROUNDS):
        d = os.path.join(base, 'w%d-%d' % (w, i))
        t, l, h = (os.path.join(d, n) for n in ('t', 'l', 'h'))
        try:
            os.mkdir(d)
            with open(t, 'wb') as f:
                f.write(b'data')
            os.symlink('t', l)
            os.link(l, h, follow_symlinks=False)
            why = None
            if not os.path.islink(h):
                why = 'h is not a symlink (followed the target?)'
            elif os.lstat(l).st_ino != os.lstat(h).st_ino:
                why = 'different inode'
            elif os.lstat(l).st_nlink != 2:
                why = 'nlink %d' % os.lstat(l).st_nlink
            elif os.readlink(h) != 't':
                why = 'readlink %r' % os.readlink(h)
            if why:
                bad.append(dict(w=w, i=i, why=why, t=facts(t), l=facts(l), h=facts(h)))
        except OSError as e:
            bad.append(dict(w=w, i=i, why='oserror %d %s' % (e.errno, e)))
    return bad


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE'); return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k158-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='64')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    bad = []
    suite = None
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=30)
        m = k.Mount(c, 1, 'mnt')
        base = m.path / 'k158'
        base.mkdir()
        t0 = time.monotonic()
        sp = None
        if os.environ.get('K158_SUITE'):
            sp = subprocess.Popen([sys.executable, str(Path(__file__).resolve().parents[3] / 'tests/posix/posix_suite.py'),
                                   str(m.path), '--suite', 'core', '--keep', '--tag', 'k158'],
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
        with get_context('fork').Pool(WORKERS) as pool:
            for r in pool.map(worker, [(str(base), w) for w in range(WORKERS)]):
                bad += r
        if sp:
            out = sp.communicate(timeout=900)[0]
            suite = [l for l in out.splitlines() if l.startswith('FAIL') or 'summary' in l][-8:]
        r = dict(workers=WORKERS, rounds=ROUNDS, runs=WORKERS * ROUNDS, seconds=round(time.monotonic() - t0, 1),
                 failures=len(bad), first=bad[:3], suite=suite)
        print('LINK-SYMLINK ' + json.dumps(r), flush=True)
    finally:
        c.stop_all()
    subprocess.run(['rm', '-rf', str(work)])
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
