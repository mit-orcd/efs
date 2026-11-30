#!/usr/bin/env python3
"""readdir_after.py [ROUNDS]: does readdir() on the mount that called rename()/link() list a stale name?
Run from a built tree's root, through scripts/evidence/k185/gate_ports.py or in a private network namespace.
3 members, mounts a, b. Judges only names, d_ino and sizes. Prints one line per case and the total of findings."""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons as k  # noqa: E402

ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 20
# name: (dir of f, dir of g, call, state of g before)
CASES = {
    'rename-root': ('', '', os.rename, None), 'rename-root-over': ('', '', os.rename, 'live'),
    'rename-dir-dir': ('s', 't', os.rename, None), 'rename-dir-dir-over': ('s', 't', os.rename, 'live'),
    'rename-root-dir': ('', 't', os.rename, None), 'rename-dir-root': ('s', '', os.rename, None),
    'rename-same-dir': ('s', 's', os.rename, None), 'rename-stale-dir': ('s', 's', os.rename, 'stale-dir'),
    'link-root-stale': ('', '', os.link, 'stale'), 'link-dir-stale': ('s', 's', os.link, 'stale'),
}


def entries(d):
    with os.scandir(d) as it:
        return sorted((e.name, e.inode()) for e in it)


def one(a, b, name, i, bad):
    df, dg, call, state = CASES[name]
    base = '%s.%d' % (name, i)
    dirs = {}
    for x, d in (('f', df), ('g', dg)):
        dirs[x] = a / (base + '.' + d) if d else a
        if d:
            dirs[x].mkdir(exist_ok=True)
    f, g = dirs['f'] / (base + '.f'), dirs['g'] / (base + '.g')
    other = b / g.relative_to(a)
    fd = os.open(f, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    os.pwrite(fd, b'x' * 5000, 0)
    ino = os.fstat(fd).st_ino
    if state == 'live':
        os.close(os.open(g, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
    elif state:
        os.mkdir(g) if state == 'stale-dir' else os.close(os.open(g, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        os.stat(g)
        os.rmdir(other) if state == 'stale-dir' else os.unlink(other)
        end = time.monotonic() + 20
        while os.path.lexists(g):  # until a's kernel asks again
            assert time.monotonic() < end, base + ': a still sees the removed name'
            time.sleep(0.05)
    for d in set(dirs.values()):
        entries(d)  # the mount has listed both directories before the call
    call(f, g)

    def check(step, want):
        """want: {path: inode} expected present among this case's names, nothing else of this case"""
        for who, root in (('a', a), ('b', b)):
            for d in set(dirs.values()):
                here = root / d.relative_to(a)
                got = [(n, x) for n, x in entries(here) if n.startswith(base + '.') and n.endswith(('.f', '.g'))
                       and not (here / n).is_dir()]
                exp = sorted((p.name, x) for p, x in want.items() if p.parent == d)
                if got != exp:
                    bad.append('%s %s %s on %s: %s lists %r, expected %r' % (name, i, step, who, d.name, got, exp))

    kept = {g: ino} if call is os.rename else {f: ino, g: ino}
    check('at once', kept)
    os.fsync(fd)
    os.close(fd)
    check('after fsync', kept)
    if call is os.rename:
        try:
            os.stat(f)
            bad.append('%s %s: stat() of the old name succeeds on a' % (name, i))
        except FileNotFoundError:
            pass
        # the old name is free again
        nfd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        os.write(nfd, b'y' * 100)
        os.fsync(nfd)
        nino = os.fstat(nfd).st_ino
        os.close(nfd)
        check('old name recreated', {g: ino, f: nino})
        for who, root in (('a', a), ('b', b)):
            sizes = (os.stat(root / g.relative_to(a)).st_size, os.stat(root / f.relative_to(a)).st_size)
            if sizes != (5000, 100):
                bad.append('%s %s: sizes new/recreated on %s %r' % (name, i, who, sizes))
        os.unlink(f)
        os.unlink(g)
    else:
        os.unlink(f)
        check('first name unlinked', {g: ino})
        os.unlink(g)
    check('all unlinked', {})
    for d in set(dirs.values()) - {a}:
        os.rmdir(d)  # an emptied directory can be removed


def main():
    assert k.fuse_ok(), 'NOTRUN: FUSE unavailable'
    work = Path(tempfile.mkdtemp(prefix='efs-k206-rd-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    total = []
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        a, b = k.Mount(c, 1, 'mnta'), k.Mount(c, 2, 'mntb')
        for name in CASES:
            bad, errors = [], 0
            for i in range(ROUNDS):
                try:
                    one(a.path, b.path, name, i, bad)
                except (OSError, AssertionError) as e:
                    errors += 1
                    bad.append('%s %d: %r' % (name, i, e))
            print('%-22s rounds %d findings %d errors %d' % (name, ROUNDS, len(bad), errors), flush=True)
            print(''.join('  %s\n' % x[:260] for x in bad[:6]), end='', flush=True)
            total += bad
    finally:
        c.stop_all()
    print('READDIR findings %d (work %s)' % (len(total), work))


main()
