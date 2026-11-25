#!/usr/bin/env python3
"""K167: what an open descriptor sees after another mount removes its file, by unlink and by rename-over (deterministic, no race).

Three loopback daemons (tests/k33_daemons.py), leaders on node 3, two mounts. Per round and per removal kind (unlink | rename):
mount B creates `f` (4,096 bytes) and opens it O_WRONLY and O_RDONLY; mount A removes the name (unlink f, or rename tmp over f);
mount B then, in this order, pwrite(16 bytes), ftruncate(2048), fsync, pread(16), close. With WBEFORE=1 the 16 bytes are written
before the removal (unpublished at that point) and the write after it is a second one.
Prints `K167O {json}`: per kind, per step, the errno histogram. POSIX: the old file stays usable through open descriptors
until the last close, so every step must succeed (0).
Run from the tree under test: python3 scripts/evidence/k167/open_removed.py   (ROUNDS=n, default 20; WBEFORE=0|1)
TMPDIR on the test host; never /data1, /data2."""
import errno, json, os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

ROUNDS = int(os.environ.get('ROUNDS', '20'))
WBEFORE = os.environ.get('WBEFORE', '0') == '1'


def name(e):
    return errno.errorcode.get(e.errno, e.errno) if isinstance(e, OSError) else 0


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k167o-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    out = {kind: {s: {} for s in ('open', 'write_before', 'write', 'ftruncate', 'fsync', 'read', 'close')} for kind in ('unlink', 'rename')}
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=30)
        a = k.Mount(c, 1, 'mntA')
        b = k.Mount(c, 2, 'mntB')
        (a.path / 'd').mkdir()
        da, db = a.path / 'd', b.path / 'd'

        def step(kind, s, fn):
            try:
                fn()
                r = 0
            except OSError as e:
                r = name(e)
            out[kind][s][r] = out[kind][s].get(r, 0) + 1

        for kind in ('unlink', 'rename'):
            for i in range(ROUNDS):
                f = f'{kind}{i}'
                (da / f).write_bytes(b'x' * 4096)
                fds = {}
                def opn():
                    fds['w'] = os.open(db / f, os.O_WRONLY)
                    fds['r'] = os.open(db / f, os.O_RDONLY)
                step(kind, 'open', opn)
                if 'r' not in fds:
                    continue
                if WBEFORE:
                    step(kind, 'write_before', lambda: os.pwrite(fds['w'], b'b' * 16, 0))
                if kind == 'unlink':
                    os.unlink(da / f)
                else:
                    (da / 'tmp').write_bytes(b'y' * 4096)
                    os.rename(da / 'tmp', da / f)
                step(kind, 'write', lambda: os.pwrite(fds['w'], b'w' * 16, 16))
                step(kind, 'ftruncate', lambda: os.ftruncate(fds['w'], 2048))
                step(kind, 'fsync', lambda: os.fsync(fds['w']))
                step(kind, 'read', lambda: os.pread(fds['r'], 16, 0))
                step(kind, 'close', lambda: os.close(fds['w']))
                os.close(fds['r'])
        print('K167O ' + json.dumps(dict(rounds=ROUNDS, wbefore=WBEFORE, result=out)), flush=True)
    finally:
        c.stop_all()
    subprocess.run(['rm', '-rf', str(work)])
    return 0


if __name__ == '__main__':
    sys.exit(main())
