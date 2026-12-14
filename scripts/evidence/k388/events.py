#!/usr/bin/env python3
# K388: hold the second request of A's 2 MiB aligned pwrite() and force one event; does the first request get published?
import mmap, os, sys, tempfile, shutil, threading, time
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount
k33_daemons.EFSD = k33_daemons.root / 'efsd'
MIB = 1 << 20
work = Path(tempfile.mkdtemp(prefix='k388e-')).resolve()
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
c, mounts = Cluster(work, 'k388e', [1, 2, 3], env), []


def aligned(byte, n):
    m = mmap.mmap(-1, n)
    m[:] = byte * n
    return memoryview(m)


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    for g, to in zip((0, 2), (1, 3)):
        k33_daemons.place_leaders(c, to, groups=(g,))
    hold = str(work / 'hold')
    env_a = dict(env, K388_HOLD=hold, K388_HOLD_OFF=str(5 * MIB))
    if os.environ.get('EV_SMALL'):  # tiny body budget and reclaim target: pressure and background reclaim
        env_a.update(EFS_DCACHE_HARD_BYTES=str(32 * MIB), EFS_DCACHE_BYTES=str(MIB))
    mounts = [Mount(c, 1, 'a-1', env=env_a), Mount(c, 2, 'a-2', env=env), Mount(c, 3, 'a-3', env=env)]
    A, B, C = mounts
    for n, event in enumerate(sys.argv[1:]):
        for s in ('.go', '.held'):
            Path(hold + s).unlink(missing_ok=True)
        name = f'f{n}'
        (A.path / name).write_bytes(b'')
        bfd = os.open(B.path / name, os.O_WRONLY | os.O_APPEND)
        os.write(bfd, b'b' * 4096)
        os.fsync(bfd)
        afd = os.open(A.path / name, os.O_WRONLY)
        wrote = []
        wa = threading.Thread(target=lambda: wrote.append(os.pwrite(afd, aligned(b'a', 2 * MIB), 4 * MIB)), daemon=True)
        wa.start()
        t0 = time.monotonic()
        while not Path(hold + '.held').exists() and time.monotonic() - t0 < 30:
            time.sleep(0.01)
        assert Path(hold + '.held').exists(), 'the second request never came'
        note, side = '', None
        if event == 'idle':
            time.sleep(3)
        elif event == 'pressure':
            (A.path / f'p{n}').write_bytes(b'p' * (64 * MIB))
        elif event == 'otherfsync':
            fd = os.open(A.path / f'o{n}', os.O_WRONLY | os.O_CREAT, 0o644)
            os.write(fd, b'o' * (128 * 1024))
            os.fsync(fd)
            os.close(fd)
        elif event in ('samefsync', 'dupclose'):
            def act():
                if event == 'samefsync':
                    os.fsync(afd)
                else:
                    os.close(os.dup(afd))
            side = threading.Thread(target=act, daemon=True)
            side.start()
            side.join(5)
            note = f'{event} returned while held: {not side.is_alive()}'
        elif event == 'late':  # ten seconds held, then B appends
            time.sleep(10)
        cfd = os.open(C.path / name, os.O_RDONLY)
        size = os.fstat(cfd).st_size
        os.close(cfd)
        if event in ('append', 'late'):
            os.write(bfd, b'c' * 4096)
            os.fsync(bfd)
            cfd = os.open(C.path / name, os.O_RDONLY)
            data = os.read(cfd, 8 * MIB) if False else (C.path / name).read_bytes()
            os.close(cfd)
            note = f"B's record while held is at {data.find(b'c')}"
        Path(hold + '.go').touch()
        wa.join(60)
        if side:
            side.join(60)
        os.close(afd)
        os.close(bfd)
        data = (C.path / name).read_bytes()
        lost_a = 2 * MIB - data[4 * MIB:6 * MIB].count(b'a')
        want_b = 4096 * (2 if event in ('append', 'late') else 1)
        lost_b = want_b - data.count(b'b') - data.count(b'c')
        print(f'EVENT {event}: size seen by C while held {size} ({"PUBLISHED" if size > 4 * MIB else "not published"}); '
              f'{note}; A bytes wrong {lost_a}, B bytes lost {lost_b}', flush=True)
finally:
    Path(str(work / 'hold') + '.go').touch()
    for m in mounts:
        m.closing = True
        m.close()
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
