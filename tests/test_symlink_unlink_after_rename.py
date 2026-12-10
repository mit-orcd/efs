#!/usr/bin/env python3
"""unlink() of a name another mount's rename() has just made visible must return 0, symlink or regular file.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), two mounts. Mount A renames d/old-i to d/new-i;
mount B waits until lstat(new-i) succeeds and unlinks it. (One mount cannot do it: the kernel holds the directory
lock until rename() returns.) EFS_FAULT_RENAME_HOLD_DECIDED_FILE holds each rename between its DECIDE and its
RESOLVEs. `--natural N` runs N rounds a kind with no hold, group leaders on different members.
PASS: no unlink() fails. Needs make EFS_FAULTS=1 all tests/faults/efsd and FUSE."""
import errno, os, shutil, stat, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

natural = int(sys.argv[sys.argv.index('--natural') + 1]) if '--natural' in sys.argv else 0
ROUNDS = natural or 20


def code(fn, *a):
    try:
        fn(*a)
        return 'ok'
    except OSError as e:
        return errno.errorcode.get(e.errno, str(e.errno))


def seen(path, deadline):
    while time.monotonic() < deadline:
        try:
            return os.lstat(path)
        except FileNotFoundError:
            pass
    return None


def one_round(c, a, b, gate, kind, i):
    old, new = f'{kind}-old-{i}', f'{kind}-new-{i}'
    if kind == 'symlink':
        os.symlink('target', a.path / 'd' / old)
    else:
        (a.path / 'd' / old).write_bytes(b'x')
    os.lstat(b.path / 'd' / old)
    held0 = sum(c.last_run(n).count('RENAME_HOLD_DECIDED_FILE held') for n in (1, 2, 3))
    if not natural:
        os.mkfifo(gate)
    out = {}
    ren = threading.Thread(target=lambda: out.update(rename=code(os.rename, a.path / 'd' / old, a.path / 'd' / new)))
    ren.start()
    if not natural:
        end = time.monotonic() + 20
        while sum(c.last_run(n).count('RENAME_HOLD_DECIDED_FILE held') for n in (1, 2, 3)) <= held0:
            assert time.monotonic() < end and ren.is_alive(), ('rename never reached the hold', out)
            time.sleep(.01)
    st = seen(b.path / 'd' / new, time.monotonic() + 10)
    assert st and stat.S_ISLNK(st.st_mode) == (kind == 'symlink'), (kind, i, st, out)
    out['in_flight'] = ren.is_alive()
    un = threading.Thread(target=lambda: out.update(unlink=code(os.unlink, b.path / 'd' / new)))
    un.start()
    if not natural:
        un.join(1)  # a retrying unlink() waits for the RESOLVE, so release while it is still out
        out['held_answer'] = out.get('unlink', 'still waiting')
        os.close(os.open(gate, os.O_WRONLY))
        gate.unlink()
    un.join(60)
    ren.join(60)
    assert not un.is_alive() and not ren.is_alive(), ('hung', kind, i, out)
    # what is stored afterwards, from the listing of the other mount
    out['listed'] = new in os.listdir(b.path / 'd')
    out['lstat'] = code(os.lstat, b.path / 'd' / new)
    return out


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-slunlink-', dir=os.environ.get('TMPDIR')))
    gate = work / 'hold-decided'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    if not natural:
        env['EFS_FAULT_RENAME_HOLD_DECIDED_FILE'] = str(gate)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    bad = 0
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0,))
        k.place_leaders(c, 2 if natural else 1, groups=(2,))
        a, b = k.Mount(c, 1, 'a'), k.Mount(c, 1, 'b')
        os.mkdir(a.path / 'd')
        for kind in ('symlink', 'regular'):
            count = {}
            for i in range(ROUNDS):
                o = one_round(c, a, b, gate, kind, i)
                key = (f"rename={o['rename']} unlink={o['unlink']} listed_after={o['listed']} lstat_after={o['lstat']}"
                       f" in_flight={o['in_flight']}" + ('' if natural else f" while_held={o['held_answer']}"))
                count[key] = count.get(key, 0) + 1
                bad += o['unlink'] != 'ok'
            for key, n in sorted(count.items()):
                print(f'{kind}: {n} of {ROUNDS}: {key}', flush=True)
    finally:
        if gate.exists():
            os.close(os.open(gate, os.O_RDWR))
        c.stop_all()
        shutil.rmtree(c.dir.resolve(), ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    print('FAIL: %d unlink() calls failed' % bad if bad else 'PASS')
    return 1 if bad else 0


sys.exit(main())
