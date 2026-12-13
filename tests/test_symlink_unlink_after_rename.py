#!/usr/bin/env python3
"""K293: unlink() of a name another mount's rename() has just made visible returns 0, whatever kind of file it is.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), two mounts. Mount A renames d/old to d/new;
mount B waits until lstat(new) succeeds and unlinks it. (One mount cannot do it: the kernel holds the directory
lock until rename() returns.) EFS_FAULT_RENAME_HOLD_DECIDED_FILE holds each rename between its DECIDE and its
RESOLVEs. Kinds: symlink (the unguarded single-entry unlink), a regular file (guarded) and one with two links
(the transaction path); EFS makes no FIFO, socket or device node (mknod answers EPERM). `--natural N` runs N
rounds a kind with no hold, group leaders on different members. `--after N` is the control: the unlink() starts only after
rename() returned, N rounds from the renaming mount and N from the other. `--kinds a,b` limits the kinds.
`--kinds dir` removes a just-renamed directory with rmdir() (not in the default kinds). `--cross` renames from a second
directory d2 into d, so the name being unlinked is the target of a cross-directory rename. Aborted renames are not covered.
PASS: every unlink() returns 0 and the name is gone. Needs make EFS_FAULTS=1 all tests/faults/efsd and FUSE."""
import errno, os, shutil, stat, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

def arg(name):
    return int(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else 0


after = arg('--after')
natural = arg('--natural') or after  # no hold
ROUNDS = natural or 2
KINDS = {'symlink': stat.S_IFLNK, 'regular': stat.S_IFREG, 'hardlink': stat.S_IFREG}
SRC = 'd2' if '--cross' in sys.argv else 'd'  # where rename() takes the name from
if '--kinds' in sys.argv and 'dir' in sys.argv[sys.argv.index('--kinds') + 1].split(','):
    KINDS['dir'] = stat.S_IFDIR
if '--kinds' in sys.argv:
    KINDS = {x: KINDS[x] for x in sys.argv[sys.argv.index('--kinds') + 1].split(',')}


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


def one_round(c, a, b, gate, kind, i, who='other'):
    old, new = f'{kind}-{who}-old-{i}', f'{kind}-{who}-new-{i}'
    path = a.path / SRC / old
    if kind == 'symlink':
        os.symlink('target', path)
    elif kind == 'dir':
        os.mkdir(path)
    else:
        path.write_bytes(b'x')
        if kind == 'hardlink':
            os.link(path, a.path / SRC / f'{old}.keep')
    u = a if who == 'same' else b  # the unlinking mount
    os.lstat(u.path / SRC / old)
    held0 = sum(c.last_run(n).count('RENAME_HOLD_DECIDED_FILE held') for n in (1, 2, 3))
    if not natural:
        os.mkfifo(gate)
    out = {}
    ren = threading.Thread(target=lambda: out.update(rename=code(os.rename, a.path / SRC / old, a.path / 'd' / new)))
    ren.start()
    if not natural:
        end = time.monotonic() + 20
        while sum(c.last_run(n).count('RENAME_HOLD_DECIDED_FILE held') for n in (1, 2, 3)) <= held0:
            assert time.monotonic() < end and ren.is_alive(), ('rename never reached the hold', out)
            time.sleep(.01)
    if after:
        ren.join(60)
    st = seen(u.path / 'd' / new, time.monotonic() + 10)
    assert st and stat.S_IFMT(st.st_mode) == KINDS[kind], (kind, i, st, out)
    out['in_flight'] = ren.is_alive()
    remove = os.rmdir if kind == 'dir' else os.unlink
    un = threading.Thread(target=lambda: out.update(unlink=code(remove, u.path / 'd' / new)))
    un.start()
    if not natural:
        un.join(.3)  # a retrying unlink() waits for the RESOLVE, so release while it is still out
        out['held_answer'] = out.get('unlink', 'still waiting')
        os.close(os.open(gate, os.O_WRONLY))
        gate.unlink()
    un.join(60)
    ren.join(60)
    assert not un.is_alive() and not ren.is_alive(), ('hung', kind, i, out)
    # what is stored afterwards, as both mounts list it, and lstat() from the one that did not unlink
    out['listed'] = [new in os.listdir(m.path / 'd') for m in (a, b)]
    out['lstat'] = code(os.lstat, (b if u is a else a).path / 'd' / new)
    if kind == 'hardlink':
        out['links_left'] = os.lstat(a.path / SRC / f'{old}.keep').st_nlink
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
        if SRC != 'd':
            os.mkdir(a.path / SRC)
        for kind, who in [(kd, w) for kd in KINDS for w in (('same', 'other') if after else ('other',))]:
            count = {}
            for i in range(ROUNDS):
                o = one_round(c, a, b, gate, kind, i, who)
                key = (f"rename={o['rename']} unlink={o['unlink']} listed_after(A,B)={o['listed']} lstat_after={o['lstat']}"
                       f" in_flight={o['in_flight']}" + ('' if natural else f" while_held={o['held_answer']}"))
                count[key] = count.get(key, 0) + 1
                bad += o['unlink'] != 'ok' or any(o['listed'])
                if kind == 'hardlink':
                    key += f" links_left={o['links_left']}"
            for key, n in sorted(count.items()):
                print(f'{kind}, unlink on the {who} mount: {n} of {ROUNDS}: {key}', flush=True)
    finally:
        if gate.exists():
            os.close(os.open(gate, os.O_RDWR))
        c.stop_all()
        shutil.rmtree(c.dir.resolve(), ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)
    print('FAIL: %d unlink() calls failed or left the name' % bad if bad else 'PASS')
    return 1 if bad else 0


sys.exit(main())
