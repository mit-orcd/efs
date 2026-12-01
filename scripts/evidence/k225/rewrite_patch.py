#!/usr/bin/env python3
"""Does a refused PUT of a whole-chunk write() that was patched before fsync() store all of it? Three members, loopback,
no fault. Run from a built tree: python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k225/rewrite_patch.py
Each case prints what every call returned and the runs of bytes both mounts read; "ok" is the POSIX image on both."""
import itertools, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
from k33_daemons import Cluster, Mount

CS, SMALL = 128 * 1024, 4096
# name -> steps: (writer 0|1, byte, offset, length, fsync afterwards)
CASES = {
    # the question: a 4 KiB write publishes a span; then a whole chunk and a 4 KiB patch of it, one fsync()
    'span-whole-patch': [(0, 'A', 0, CS, 1), (0, 'B', 0, SMALL, 1), (0, 'C', 0, CS, 0), (0, 'D', 8192, SMALL, 1)],
    'newfile': [(0, 'B', 0, SMALL, 1), (0, 'C', 0, CS, 0), (0, 'D', 8192, SMALL, 1)],
    'peer-span': [(0, 'A', 0, CS, 1), (1, 'B', 0, SMALL, 1), (0, 'C', 0, CS, 0), (0, 'D', 8192, SMALL, 1)],
    # controls
    'span-whole (K130)': [(0, 'A', 0, CS, 1), (0, 'B', 0, SMALL, 1), (0, 'C', 0, CS, 1)],
    'span-whole-sync-patch': [(0, 'A', 0, CS, 1), (0, 'B', 0, SMALL, 1), (0, 'C', 0, CS, 1), (0, 'D', 8192, SMALL, 1)],
    'no-span': [(0, 'A', 0, CS, 1), (0, 'C', 0, CS, 0), (0, 'D', 8192, SMALL, 1)],
}


def runs(v):
    if isinstance(v, str):
        return v
    return ' '.join(f'{chr(c) if c else "NUL"}x{len(list(g))}' for c, g in itertools.groupby(v))


def read(path):
    try:
        return path.read_bytes()
    except OSError as e:
        return f'read() errno {e.errno}'


work = Path(tempfile.mkdtemp(prefix='efs-k225rw-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'rw', [1, 2, 3], env)
bad = 0
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    mounts = [Mount(c, 1, 'mnt'), Mount(c, 2, 'mntb')]
    for rnd in range(int(os.environ.get('ROUNDS', 3))):
        for name, steps in CASES.items():
            f = f'{name.split()[0]}-{rnd}'
            fds, image, calls = {}, bytearray(), []
            for who, byte, off, n, sync in steps:
                if who not in fds:
                    fds[who] = os.open(mounts[who].path / f, os.O_RDWR | os.O_CREAT, 0o644)
                assert os.pwrite(fds[who], byte.encode() * n, off) == n
                image.extend(bytes(max(0, off + n - len(image))))
                image[off:off + n] = byte.encode() * n
                if sync:
                    for call in [os.fsync] + ([os.close] if who else []):
                        try:
                            call(fds[who]); calls.append('0')
                        except OSError as e:
                            calls.append(str(e.errno))
                    if who:
                        del fds[who]
            for fd in fds.values():
                try:
                    os.close(fd); calls.append('0')
                except OSError as e:
                    calls.append(str(e.errno))
            got, own = read(mounts[1].path / f), read(mounts[0].path / f)
            same = got == bytes(image) == own
            bad += not same
            print(f'{name} round {rnd}: fsync/close {"".join(calls) if set(calls) == {"0"} else calls}; second mount '
                  f'{"ok" if same else "WRONG"}: {runs(got)}; writer mount {"same" if own == got else runs(own)}'
                  + ('' if same else f' ; POSIX: {runs(image)}'), flush=True)
    print(f'K225 rewrite-patch: {bad} wrong images')
finally:
    c.stop_all()
    print('work', work)
