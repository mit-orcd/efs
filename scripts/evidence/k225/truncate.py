#!/usr/bin/env python3
"""K225 follow-up: another mount's ftruncate() between a whole-chunk write() and its refused PUT. Is a patched whole
image treated as an unpatched one is? Three members, loopback; mount A is tests/faults/fullwait-client with its PUT held.
Steps: A stores 128 KiB 'A'; A pwrite()s 128 KiB 'C' (PUT held), patched: then 4 KiB 'D' at 8192; B ftruncate(N),
fsync(); the PUT is released; A fsync(), close(). 'stored': patched, and 'C' is stored (B reads it) while the image
with the patch is held; then B's ftruncate(). Prints every result and what both mounts then read.
Run from a built tree: python3 scripts/evidence/k185/gate_ports.py scripts/evidence/k225/truncate.py"""
import errno, itertools, os, re, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount

CS, SMALL = 128 * 1024, 4096
work = Path(tempfile.mkdtemp(prefix='efs-k225tr-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'tr', [1, 2, 3], env)


def runs(v):
    return ' '.join(f'{chr(b) if b else "NUL"}x{len(list(g))}' for b, g in itertools.groupby(v)) or '(empty)'


def call(fn, *args):
    try:
        fn(*args)
        return '0'
    except OSError as e:
        return errno.errorcode[e.errno]


try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    b = Mount(c, 2, 'mntb')
    hold = work / 'hold'
    k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
    a = Mount(c, 1, 'mnta', env=dict(env, EFS_DCACHE_TRACE='1', EFS_FAULT_U1_HOLD=str(hold)))
    for rnd in range(int(os.environ.get('ROUNDS', 2))):
        for size in (0, SMALL, 2 * CS):
            for mode in ('unpatched', 'patched', 'stored'):
                name = f'{mode}-{size}-{rnd}'
                fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
                assert os.pwrite(fd, b'A' * CS, 0) == CS
                os.fsync(fd)
                mark = len(a.text())
                fifo = work / f'{name}.release'
                os.mkfifo(fifo)
                release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
                hold.write_text(f'detached 0 {fifo}\n')
                assert os.pwrite(fd, b'C' * CS, 0) == CS
                end = time.monotonic() + 5
                while not Path(f'{fifo}.ready').exists():
                    assert time.monotonic() < end, (name, 'no PUT reached the hold')
                    time.sleep(0.01)
                if mode != 'unpatched':
                    assert os.pwrite(fd, b'D' * SMALL, 8192) == SMALL
                if mode == 'stored':
                    first = release
                    fifo = work / f'{name}.release2'
                    os.mkfifo(fifo)
                    release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
                    hold.write_text(f'detached 0 {fifo}\n')
                    os.write(first, b'R')
                    end = time.monotonic() + 5
                    while (b.path / name).read_bytes() != b'C' * CS:
                        assert time.monotonic() < end, (name, 'the whole write was not stored while its patch waited')
                        for _ in range(512):  # every 4096th close() REPORTs every file, waiting for no PUT
                            os.close(os.open(a.path / f'unpatched-0-{rnd}', os.O_RDONLY))
                    os.close(first)  # the patched image's PUT waits for the byte written below
                other = os.open(b.path / name, os.O_RDWR)
                cut = [call(os.ftruncate, other, size), call(os.fsync, other), call(os.close, other)]
                os.write(release, b'R')
                got = [call(os.fsync, fd), call(os.close, fd)]
                os.close(release)
                seen = [(m.path / name).read_bytes() for m in (b, a)]
                replayed = len(re.findall(r'report-stale: .* replayed=[1-9]', a.text()[mark:]))
                print(f'{name}: B ftruncate/fsync/close {cut}; A fsync/close {got}; replayed rounds {replayed}; second '
                      f'mount {len(seen[0])} bytes: {runs(seen[0])}'
                      + ('' if seen[0] == seen[1] else f'; writer mount {len(seen[1])}: {runs(seen[1])}'), flush=True)
    print('K225 truncate: DONE')
finally:
    c.stop_all()
    print('work', work)
