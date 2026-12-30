#!/usr/bin/env python3
"""rename() of a directory over an empty directory, with a create() in the target between the handler's emptiness check
and the versions its PREPAREs guard (the order K164 changed in rmdir() only).

    python3 scripts/evidence/rename-over-dir/window.py even|odd [create|link|mkdir|rename]
                                                        (RENAME_LAYOUT=hashed|local, default hashed)

The first argument is the parity of the target directory's inode; the second is the call that puts dst/<name> there
while the rename is parked (link() and rename() of an existing file). Fault build (tests/faults/efsd and
symlink-replay-client), FUSE, EFS_STORE_ROOT and TMPDIR on the data volume, 3 loopback members, two mounts.
  1. rename(src, dst) on mount 2 is parked right after its emptiness check (EFS_FAULT_RENAME_HOLD_EMPTY_FILE);
  2. that call (default open(dst/<name>, O_CREAT|O_EXCL)) on mount 1 while it is parked;
  3. the hold is released.
POSIX: the calls serialise. Either the create is first and rename() answers ENOTEMPTY or EEXIST with the file openable
at dst/<name> on both mounts, or rename() is first and the create fails. Exit 0 for those; 1 DEFECT; 2 no order."""
import errno, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

RH = 'EFS_FAULT_RENAME_HOLD_EMPTY_FILE'
LAYOUT = os.environ.get('RENAME_LAYOUT', 'hashed')
PARITY = sys.argv[1]
assert PARITY in ('even', 'odd')
HOW = sys.argv[2] if len(sys.argv) > 2 else 'create'
assert HOW in ('create', 'link', 'mkdir', 'rename')


def lane(name):
    h = 2166136261
    for b in name.encode():
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h % 64


def release(gate):
    if gate.exists():  # a non-blocking read-write open frees the parked holder, then the unlink ends the gate
        fd = os.open(gate, os.O_RDWR | os.O_NONBLOCK); gate.unlink(); os.close(fd)


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE and tests/faults/symlink-replay-client: not a pass'); return 2
    work = Path(tempfile.mkdtemp(prefix='efs-renwin-', dir=os.environ.get('TMPDIR')))
    rg = work / 'empty.fifo'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', **{RH: str(rg)})
    if LAYOUT == 'hashed':
        env['EFS_FAULT_DIR_SPREAD_MIN'] = '4'
    out, rc = {'layout': LAYOUT, 'call': HOW}, 2
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    logs = lambda: ''.join(c.last_run(i) for i in (1, 2, 3))
    def until(what, fn, seconds=30):
        end = time.monotonic() + seconds
        while not fn():
            c.check_alive()
            if time.monotonic() > end:
                raise AssertionError('timed out: ' + what)
            time.sleep(0.05)  # the poll cadence of k33_daemons.wait_log
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m, rm = k.Mount(c, 1, 'create'), k.Mount(c, 2, 'rename')
        def made(base):
            for i in range(64):
                d = m.path / f'{base}{i}'; d.mkdir()
                if (d.stat().st_ino & 1) == (PARITY == 'odd'):
                    return d
                d.rmdir()
            raise AssertionError('no directory inode of parity ' + PARITY)
        src = m.path / 'src'; src.mkdir()
        (m.path / 'other').write_bytes(b'x')  # what link() and rename() bring
        d = made('dst')
        name = 'new'
        if LAYOUT == 'hashed':
            for i in range(16):
                (d / f'seed{i}').write_bytes(b'x')
            want = None
            for i in range(64):
                cand = d / f'lane{i}'; cand.write_bytes(b'x')
                foreign = (cand.stat().st_ino & 1) != (d.stat().st_ino & 1)
                cand.unlink()
                if foreign:
                    want = lane(cand.name); break
            assert want is not None, 'no established foreign HASHED lane reached'
            name = next(n for n in (f'again{j}' for j in range(1 << 14)) if lane(n) == want)
            for ch in d.iterdir():
                ch.unlink()
        out.update(name=name, parity=PARITY, dst_ino=d.stat().st_ino)
        os.mkfifo(rg)
        def ren():
            try: os.rename(rm.path / 'src', rm.path / d.name); out['rename'] = 0
            except OSError as e: out['rename'] = errno.errorcode.get(e.errno, e.errno)
        tr = threading.Thread(target=ren, daemon=True); tr.start()
        until('the rename parked after its emptiness check', lambda: f'host-fault: {RH} held' in logs())
        out['hold_reached'] = True
        res = {}
        def create():
            try:
                if HOW == 'create':
                    res['fd'] = os.open(d / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                else:
                    {'link': lambda: os.link(m.path / 'other', d / name),
                     'mkdir': lambda: os.mkdir(d / name),
                     'rename': lambda: os.rename(m.path / 'other', d / name)}[HOW]()
                    res['ok'] = True
            except OSError as e: res['err'] = errno.errorcode.get(e.errno, e.errno)
        tc = threading.Thread(target=create, daemon=True); tc.start(); tc.join(timeout=4)
        out['create_returned_while_parked'] = not tc.is_alive()
        release(rg)
        tr.join(30); tc.join(30)
        out['create'] = 'ok' if 'fd' in res or 'ok' in res else res.get('err', 'blocked')
        out['threads_done'] = not tr.is_alive() and not tc.is_alive()
        if 'fd' in res:
            os.close(res['fd'])
        time.sleep(2)  # past the mounts' name caches
        def opened(p):
            try: os.close(os.open(p, os.O_RDONLY)); return 'ok'
            except OSError as e: return errno.errorcode.get(e.errno, e.errno)
        for label, mount in (('create_mount', m), ('rename_mount', rm)):
            out[label] = {'open': opened(mount.path / d.name / name), 'dst': sorted(os.listdir(mount.path / d.name)),
                          'src_there': (mount.path / 'src').exists()}
        both = out['create_mount']['open'] == 'ok' and out['rename_mount']['open'] == 'ok'
        create_first = out['create'] == 'ok' and out.get('rename') in ('ENOTEMPTY', 'EEXIST') and both
        rename_first = out['create'] != 'ok' and out.get('rename') == 0
        out['serialised'] = 'create-first' if create_first else 'rename-first' if rename_first else 'NEITHER'
        print('RENWIN ' + json.dumps(out), flush=True)
        defect = out['threads_done'] and not (create_first or rename_first)
        print('RENWIN ' + ('DEFECT' if defect else 'no defect in this run'), flush=True)
        rc = 1 if defect else (0 if out['create_returned_while_parked'] and out['threads_done'] else 2)
        m.close(); rm.close()
    except AssertionError as e:
        print('RENWIN SETUP: %s; out=%s' % (e, out))
    finally:
        release(rg)
        c.stop_all()
        print('logs:', work)
    return rc


if __name__ == '__main__':
    sys.exit(main())
