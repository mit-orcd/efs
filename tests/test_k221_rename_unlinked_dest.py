#!/usr/bin/env python3
"""K221: rename("a","b") on one mount while another mount removes "b" during the call returns 0.

Three TCP loopback members (tests/k33_daemons.py, the EFS_FAULTS efsd), both metadata groups led by node 3, mount A on
node 1, mount B on node 2. The leader holds the rename at one of two test holds, mount B removes the destination, the
hold is released:
  * EFS_FAULT_RENAME_HOLD_VICTIM_FILE: after the destination's inode row was read, before its content capture;
  * EFS_FAULT_RENAME_HOLD_PRECHECK_FILE: after the capture, before the victim check's reads.
Both reads used to answer EFS_ERR_NOT_FOUND to the caller (ENOENT from rename(), source left in place). POSIX: the source
exists, so rename() returns 0, `a` is gone and `b` names the old `a`. Destination kinds: a one-link file, an empty
directory, a symbolic link, a file with two links (the other link keeps the data, st_nlink 1). Afterwards both mounts
must agree. A non-empty destination directory still gives ENOTEMPTY or EEXIST. NOTRUN without FUSE."""
import errno, os, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
import test_k121_late_entry as le  # noqa: E402

HOOKS = ('EFS_FAULT_RENAME_HOLD_VICTIM_FILE', 'EFS_FAULT_RENAME_HOLD_PRECHECK_FILE')
KINDS = ('file', 'dir', 'symlink', 'twolink')


class Call(threading.Thread):
    def __init__(self, fn, *a):
        super().__init__(daemon=True)
        self.fn, self.a, self.err = fn, a, None
        self.start()

    def run(self):
        try:
            self.fn(*self.a)
        except OSError as e:
            self.err = e.errno


def write(path, data):
    with open(path, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def scenario(c, ma, mb, gates, hook, kind, n):
    d = f'h{HOOKS.index(hook)}-{kind}-{n}'
    (ma.path / d).mkdir()
    a, b, b2 = ma.path / d / 'a', ma.path / d / 'b', ma.path / d / 'b2'
    if kind == 'dir':
        a.mkdir()
        b.mkdir()
        remove = os.rmdir
    else:
        write(a, b'NEW')
        if kind == 'symlink':
            os.symlink('nowhere', b)
        else:
            write(b, b'OLD')
        if kind == 'twolink':
            os.link(b, b2)
        remove = os.unlink
    src_ino = a.stat().st_ino
    gate = gates[hook]
    held0 = le.count(c, hook + ' held')
    os.mkfifo(gate)
    rename = Call(os.rename, a, b)
    end = time.monotonic() + le.DEADLINE
    while rename.is_alive() and le.count(c, hook + ' held') == held0 and time.monotonic() < end:
        time.sleep(0.02)
    assert le.count(c, hook + ' held') > held0, f'{hook}/{kind}: the rename never reached the hold'
    gone = Call(remove, mb.path / d / 'b')
    gone.join(10)
    assert not gone.is_alive(), f'{hook}/{kind}: the removal of the destination waited for the held rename'
    le.release(c, gate)
    rename.join(60)
    assert not rename.is_alive(), f'{hook}/{kind}: rename never returned'
    assert gone.err is None, f'{hook}/{kind}: removing the destination failed: {errno.errorcode.get(gone.err)}'
    assert rename.err is None, \
        f'{hook}/{kind}: rename() failed with {errno.errorcode.get(rename.err)}; POSIX: 0 (the source exists)'
    for m in (ma, mb):
        p = m.path / d
        assert not os.path.lexists(p / 'a'), f'{hook}/{kind}: a still named on {m.path.name}'
        assert (p / 'b').stat().st_ino == src_ino, f'{hook}/{kind}: b is not the old a on {m.path.name}'
        if kind != 'dir':
            assert (p / 'b').read_bytes() == b'NEW'
        if kind == 'twolink':
            assert (p / 'b2').read_bytes() == b'OLD' and (p / 'b2').stat().st_nlink == 1
    print(f'{hook} {kind}: rename 0, a gone, b = old a on both mounts', flush=True)


def main():
    if not k.fuse_ok():
        print('K221 rename onto an unlinked name: NOTRUN (FUSE unavailable)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k221-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env['EFS_TRANSPORT'] = 'tcp'
    gates = {h: work / h.lower() for h in HOOKS}
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    ok = False
    try:
        for n in (1, 2, 3):
            c.start(n, join=None if n == 1 else 1,
                    extra_env={h: str(g) for h, g in gates.items()} if n == 3 else None)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        ma, mb = k.Mount(c, 1, 'mnta'), k.Mount(c, 2, 'mntb')
        failed = []
        for hook in HOOKS:
            for kind in KINDS:
                try:
                    scenario(c, ma, mb, gates, hook, kind, 0)
                except AssertionError as e:   # every case is reported; the hold was released before the checks
                    print('FAIL', e, flush=True)
                    failed.append(str(e))
        assert not failed, '%d of %d cases failed' % (len(failed), len(HOOKS) * len(KINDS))
        # A destination directory with an entry is still refused, with no effect.
        (ma.path / 'ne').mkdir()
        (ma.path / 'ne' / 'a').mkdir()
        (ma.path / 'ne' / 'b').mkdir()
        write(ma.path / 'ne' / 'b' / 'x', b'X')
        try:
            os.rename(ma.path / 'ne' / 'a', ma.path / 'ne' / 'b')
            raise AssertionError('rename over a non-empty directory returned 0')
        except OSError as e:
            assert e.errno in (errno.ENOTEMPTY, errno.EEXIST), errno.errorcode.get(e.errno)
        assert (mb.path / 'ne' / 'a').is_dir() and (mb.path / 'ne' / 'b' / 'x').read_bytes() == b'X'
        c.check_alive()
        ma.close()
        mb.close()
        k.assert_replicas_identical(c)
        ok = True
        print('K221 rename onto an unlinked name: PASS')
        return 0
    finally:
        c.stop_all()
        if ok:
            import subprocess
            subprocess.run(['rm', '-rf', str(work)])
        else:
            print('kept', work, flush=True)


if __name__ == '__main__':
    sys.exit(main())
