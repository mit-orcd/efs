#!/usr/bin/env python3
"""K190 on real daemons: after a truncate removed a chunk's row, the writer must not send its old CAS base.

Three private efsd of the EFS_FAULTS build (no fault is armed), mounts A (node 1) and B (node 2). For each of ROUNDS
fresh files:
1. A writes three full chunks and fsyncs; the REPORT notes a base hint (cbase) for each chunk.
2. A truncates to 0. Wait until the truncate sweep removed the rows (`gc-status` trunc_pending seen above 0 and back to
   0 on every node that saw it; a sweep waits 2 s).
3. A rewrites: one request of chunks 0, 1 and all but the last TAIL bytes of chunk 2 (one W77 unit), one request of
   those TAIL bytes (so chunk 2 is merged from two pieces: base 0, read from the server, absent), one request of
   chunks 3 and 4 (a second unit; both commit as one set), then fsync() and close().
B reads the file again and again meanwhile.

Pass: no `pub-stale why=image-base` line for the file, no read by B that has a chunk of zeros, and B's stat() size and
read() right after A's close() are the file A wrote. Before the fix the old hint replaces chunk 2's base 0 at REPORT
time: the unit is refused (`why=image-base ... have=0`), chunks 3 and 4 publish with the full size and B reads zeros.
One summary line per round. Skipped (NOTRUN) without FUSE.
"""
import os, re, sys, tempfile, threading, time
from pathlib import Path
from k33_daemons import SLOW, Cluster, Mount, fuse_ok, mgmt, payload

if not fuse_ok():
    print('K190 swept base: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
CS = 128 * 1024          # EFS_DEFAULT_CHUNK_SIZE
TAIL = 4096
CHUNKS = 5
ROUNDS = int(os.environ.get('K190_SWEPT_ROUNDS', '3'))
work = Path(tempfile.mkdtemp(prefix='efs-k190s-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env.pop('EFS_GC_DISABLE', None)
c = Cluster(work, 'k190s', [1, 2, 3], env)
t0 = time.time()


def trunc_pending():
    out = {}
    for i in (1, 2, 3):
        rc, text = mgmt(env, 'gc-status', c.ep(i))
        m = re.search(r'trunc_pending group0=(\d+) group2=(\d+)', text)
        assert rc == 0 and m, text
        out[i] = int(m[1]) + int(m[2])
    return out


def wait_swept():
    """The sweep removed the truncated chunks' rows: the pending key a GC pass
    saw is gone again on every node that saw it."""
    seen, end = set(), time.time() + 60 * SLOW
    while time.time() < end:
        p = trunc_pending()
        seen |= {i for i, n in p.items() if n}
        if seen and not any(p[i] for i in seen):
            return
        time.sleep(0.1)
    raise AssertionError(f'truncate sweep not observed: seen={sorted(seen)} pending={p}')


def zero_chunks(data):
    return [i // CS for i in range(0, len(data), CS) if not any(data[i:i + CS])]


def watch(path, stop, reads, bad):
    """B's reads while A rewrites: every chunk it gets must hold written bytes."""
    while not stop.is_set():
        data = path.read_bytes()
        reads[0] += 1
        z = zero_chunks(data)
        if z:
            bad.append((len(data), z))


try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    m = Mount(c, 1, 'mnt')
    b = Mount(c, 2, 'mntb')
    fails = []
    for r in range(ROUNDS):
        name = f'f{r}'
        first, second = payload(name, 3 * CS), payload(name + '-new', CHUNKS * CS)
        fd = os.open(m.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        ino = os.fstat(fd).st_ino
        stop, reads, bad, watcher = threading.Event(), [0], [], None
        try:
            assert os.pwrite(fd, first, 0) == 3 * CS
            os.fsync(fd)
            os.ftruncate(fd, 0)
            wait_swept()
            watcher = threading.Thread(target=watch, args=(b.path / name, stop, reads, bad))
            watcher.start()
            for lo, hi in ((0, 3 * CS - TAIL), (3 * CS - TAIL, 3 * CS), (3 * CS, CHUNKS * CS)):
                assert os.pwrite(fd, second[lo:hi], lo) == hi - lo
            t = time.monotonic()
            os.fsync(fd)
            fsync_s = time.monotonic() - t
            os.close(fd)
            fd = None
            size = os.stat(b.path / name).st_size
            data = (b.path / name).read_bytes()
        finally:
            stop.set()
            if watcher:
                watcher.join(30 * SLOW)
            if fd is not None:
                os.close(fd)
        logs = ''.join(c.log(i) for i in (1, 2, 3))
        image_base = len(re.findall(rf'pub-stale why=image-base ino={ino} ', logs))
        exact = size == len(second) and data == second
        print(f'K190 swept base round={r} ino={ino} image_base={image_base} reads={reads[0]} zero_reads={len(bad)} '
              f'fsync_s={fsync_s:.2f} size={size} exact={int(exact)}', flush=True)
        if image_base or bad or not exact or not reads[0]:
            fails.append(f'round {r}: image-base={image_base} zero reads {len(bad)} of {reads[0]} '
                         f'(first: size, zero chunks = {bad[:1]}) final size={size} exact={int(exact)}')
    assert not fails, '\n'.join(fails) + '\n' + m.text()[-3000:]
    print(f'K190 swept base on real daemons: {ROUNDS} rounds, no refused base, no zero read, final size right after '
          f'close: PASS ({time.time() - t0:.1f} s)')
finally:
    c.stop_all()
    if os.environ.get('K190_SWEPT_KEEP') or sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
