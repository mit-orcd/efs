#!/usr/bin/env python3
"""python3 stall_sync.py <built tree> fsync|close <release seconds>: what fsync() or close() returns when it is called
while one chunk of a file is not stored, for that file and for a second file of the same mount.

Three private members, 32 GiB quota, one mount through the tree's tests/faults/fullwait-client. The tree is a copy
patched with stick_chunk3.py: every flush attempt of f's chunk 400 is held (each up to 8 s, or with `long` up to its
caller's deadline) until the release. f is written with 1 MiB write()s from 0 to 128 MiB, g from 64 MiB to 192 MiB (so
g has no chunk 400); then no more write()s. One second after the first attempt is held, two threads call the operation at
once, one on f and one on g (`close` is close() of a dup()ed descriptor). The hold is removed <release seconds> after
the first held attempt. Then fsync() and close() of both, and a read-back of both files on a fresh mount.
Prints one `K201 stall_sync {json}` line: per call, errno or OK, when it began (seconds after the first held attempt)
and how long it took. No verdict. Linux, FUSE; K201_PORTS bounds the listeners.
"""
import errno, json, os, socket, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
op, release_s = sys.argv[2], float(sys.argv[3])
assert op in ('fsync', 'close'), op
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, payload  # noqa: E402

if os.environ.get('K201_PORTS'):
    first, last = (int(x) for x in os.environ['K201_PORTS'].split('-'))
    pool = iter(range(first, last + 1))

    def free_port(host=k33_daemons.HOST, udp=False):
        for port in pool:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind((host, port))
                except OSError:
                    continue
            return port
        raise AssertionError('K201_PORTS exhausted')

    k33_daemons.free_port = free_port

assert fuse_ok(), 'FUSE unavailable'
MB, CI, N = 1 << 20, 400, 128
START = {'f': 0, 'g': 64 * MB}
work = Path(tempfile.mkdtemp(prefix=f'efs-k201y-{op}-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'y', [1, 2, 3], env)
body = {n: payload(n, MB) for n in 'fg'}
out = {'op': op, 'release_s': release_s, 'work': str(work)}


def timed(fn, fd, since):
    t = time.monotonic()
    try:
        fn(fd)
        rc = 'OK'
    except OSError as x:
        rc = errno.errorcode.get(x.errno, x.errno)
    return [rc, round(t - since, 2), round(time.monotonic() - t, 2)]


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='32G')
    c.wait_members([1, 2, 3], 3, timeout=120)
    hold, fifo = work / 'hold', work / 'release'
    os.mkfifo(fifo)
    release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    plain, wenv = k33_daemons.FUSE, dict(c.env, EFS_DCACHE_TRACE='1', EFS_FAULT_U1_HOLD=str(hold))
    k33_daemons.FUSE = tree / 'tests/faults/fullwait-client'
    try:
        m = Mount(c, 1, 'mnt', env=wenv)
    finally:
        k33_daemons.FUSE = plain
    fds = {n: os.open(m.path / n, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644) for n in 'fg'}
    hold.write_text(f'detached {CI} {fifo}\n')  # armed before chunk 400 exists
    writes = {n: [] for n in 'fg'}

    def writer(n):
        for i in range(N):
            t = time.monotonic()
            try:
                got = os.pwrite(fds[n], body[n], START[n] + i * MB)
            except OSError as x:
                writes[n].append((errno.errorcode.get(x.errno, x.errno), round(time.monotonic() - t, 2), i))
                return
            writes[n].append((got, round(time.monotonic() - t, 2), i))

    ts = [threading.Thread(target=writer, args=(n,)) for n in 'fg']
    for t in ts:
        t.start()
    t0 = time.monotonic()
    while not Path(f'{fifo}.ready').exists() and time.monotonic() - t0 < 60:
        time.sleep(0.01)  # observation only
    assert Path(f'{fifo}.ready').exists(), 'chunk 400 was never held'
    held = time.monotonic()
    for t in ts:
        t.join()
    out['writes_done_s'] = round(time.monotonic() - held, 2)
    for n in 'fg':
        bad = [w for w in writes[n] if w[0] != MB]
        out[f'write_{n}'] = {'calls': len(writes[n]), 'longest_s': max(w[1] for w in writes[n]), 'not_full': bad[:3]}
    threading.Event().wait(max(0.0, held + 1.0 - time.monotonic()))  # the calls begin 1 s into the stall

    def call(n):
        if op == 'fsync':
            out[f'{op}_{n}'] = timed(os.fsync, fds[n], held)
        else:
            out[f'{op}_{n}'] = timed(os.close, os.dup(fds[n]), held)

    ts = [threading.Thread(target=call, args=(n,)) for n in 'gf']
    for t in ts:
        t.start()
    threading.Event().wait(max(0.0, held + release_s - time.monotonic()))  # the length of the stall under test
    hold.unlink()
    os.write(release, b'R' * 64)
    out['released_s'] = round(time.monotonic() - held, 2)
    for t in ts:
        t.join()
    for n in 'fg':
        out[f'after_fsync_{n}'] = timed(os.fsync, fds[n], held)
        out[f'after_close_{n}'] = timed(os.close, fds[n], held)
    log = m.text()
    out['held_attempts'] = sum(x.endswith(f'ci={CI}') for x in log.splitlines() if 'u1-held phase=detached' in x)
    out['lines'] = {k: log.count(k) for k in ('report-sync-fail', 'write-admission-fail', 'flush-meta', 'fsync-meta')}
    out['transport'] = sorted({x[x.index('transport'):].split(' (')[0] for x in (log + c.log(3)).splitlines()
                               if 'efs-fuse: transport ' in x or 'efsd: transport ' in x})
    v = Mount(c, 1, 'fresh', env=c.env)
    for n in 'fg':
        fd = os.open(v.path / n, os.O_RDONLY)
        out[f'readback_{n}'] = {'size_short': START[n] + N * MB - os.fstat(fd).st_size,
                                'MiB_wrong': sum(os.pread(fd, MB, START[n] + i * MB) != body[n] for i in range(N))}
        os.close(fd)
    v.close()
    m.close()
    os.close(release)
finally:
    print('K201 stall_sync', json.dumps(out), flush=True)
    c.stop_all()
