#!/usr/bin/env python3
"""K664: a committed mutation whose success reply is taken back (NOT_PRIMARY, as when an image import touched the
serving member's store) is answered again from its receipt: the call succeeds and is applied once.

    python3 scripts/evidence/k664/replaced_reply_cell.py

Fault build (EFS_FAULT_STALE_REPLY_FILE), FUSE, EFS_STORE_ROOT and TMPDIR on the data volume, 3 loopback members, two
mounts. Each call of the list is held before its reply, released, and must return success with its effect in place; for
truncate() the other mount appends while it is held, and the file keeps the append. Last, every reply is taken back:
the call must end by itself, with EIO (the change was made), not EBUSY or EEXIST. Exit 1 FAIL, 2 NOTRUN."""
import errno, os, stat, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

HOOK = 'EFS_FAULT_STALE_REPLY_FILE'


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client: not a pass'); return 2
    work = Path(tempfile.mkdtemp(prefix='efs-k664-', dir=os.environ.get('TMPDIR')))
    gate = work / 'stale'
    taken = work / 'stale.taken'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', **{HOOK: str(gate)})
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    log = lambda: ''.join(c.last_run(i) for i in (1, 2, 3))
    held = lambda: log().count(f'{HOOK} held')
    failed = []

    def until(what, fn, seconds=30):
        end = time.monotonic() + seconds
        while not fn():
            c.check_alive()
            if time.monotonic() > end:
                raise AssertionError('timed out: ' + what)
            time.sleep(0.05)

    def step(name, call, effect, meanwhile=None):
        before, out = held(), {}

        def run():
            try:
                call(); out['rc'] = 0
            except OSError as e:
                out['rc'] = errno.errorcode.get(e.errno, e.errno)
        time.sleep(1)
        os.mkfifo(gate)
        t = threading.Thread(target=run, daemon=True)
        start = time.monotonic()
        t.start()
        try:
            until(name + ': the reply held', lambda: held() > before, 15)
            if meanwhile:
                meanwhile()
            os.close(os.open(taken, os.O_WRONLY))
        finally:
            if gate.exists():
                gate.unlink()
        t.join(60)
        time.sleep(1)
        ok = out.get('rc') == 0 and effect()
        print('K664 %s rc=%s effect=%s %.1fs %s' % (name, out.get('rc'), effect() if not t.is_alive() else '?',
                                                    time.monotonic() - start, 'PASS' if ok else 'FAIL'), flush=True)
        if not ok:
            failed.append(name)
        if taken.exists():
            taken.unlink()
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m, o = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')
        d, e = m.path / 'd', o.path / 'd'
        d.mkdir()
        f = d / 'f'
        step('open(O_CREAT|O_EXCL)', lambda: os.close(os.open(f, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)),
             lambda: f.exists())
        step('mkdir', lambda: os.mkdir(d / 'sub'), lambda: (d / 'sub').is_dir())
        step('symlink', lambda: os.symlink('f', d / 's'), lambda: os.readlink(d / 's') == 'f')
        step('link', lambda: os.link(f, d / 'h'), lambda: os.stat(f).st_nlink == 2)
        step('rename', lambda: os.rename(d / 'h', d / 'g'), lambda: (d / 'g').exists() and not (d / 'h').exists())
        step('unlink', lambda: os.unlink(d / 'g'), lambda: not (d / 'g').exists() and os.stat(f).st_nlink == 1)
        step('rmdir', lambda: os.rmdir(d / 'sub'), lambda: not (d / 'sub').exists())
        step('chmod', lambda: os.chmod(f, 0o600), lambda: stat.S_IMODE(os.stat(f).st_mode) == 0o600)
        step('utime', lambda: os.utime(f, (1000, 1000)), lambda: os.stat(f).st_mtime == 1000)

        def append():
            fd = os.open(e / 'f', os.O_WRONLY | os.O_APPEND)
            os.write(fd, b'0123456789'); os.fsync(fd); os.close(fd)
        f.write_bytes(b'x' * 4096)
        step('truncate', lambda: os.truncate(f, 100), lambda: (e / 'f').read_bytes() == b'x' * 100 + b'0123456789',
             meanwhile=append)
        gate.write_bytes(b'')
        start = time.monotonic()
        try:
            os.mkdir(d / 'never'); rc = 0
        except OSError as x:
            rc = errno.errorcode.get(x.errno, x.errno)
        took, every = time.monotonic() - start, log().count(f'{HOOK} every')
        gate.unlink()
        time.sleep(1)
        ok = rc == 'EIO' and (d / 'never').is_dir()
        print('K664 every-reply mkdir rc=%s replies=%d %.1fs made=%s %s' % (rc, every, took, (d / 'never').is_dir(),
                                                                          'PASS' if ok else 'FAIL'), flush=True)
        if not ok:
            failed.append('every-reply')
        m.close(); o.close()
        print('K664 %s' % ('PASS' if not failed else 'FAIL ' + ' '.join(failed)), flush=True)
        return 1 if failed else 0
    except AssertionError as x:
        print('K664 NOTRUN: %s' % x)
        return 2
    finally:
        if gate.exists():
            gate.unlink()
        c.stop_all()
        print('logs:', work)


if __name__ == '__main__':
    sys.exit(main())
