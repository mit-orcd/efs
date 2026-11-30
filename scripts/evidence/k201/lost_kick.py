#!/usr/bin/env python3
"""python3 lost_kick.py <built tree> [files] [writers] [aligned|unaligned]: which chunks of plain sequential writes are
not stored until a later call. Nothing is faulted.

unaligned: the buffer is an ordinary Python bytes object, which does not start on a page, so Linux FUSE sends each 1 MiB
write() as two requests and the eighth chunk of each arrives in two pieces. aligned: a page-aligned buffer, one request
per write(), every chunk arrives whole; what stays unstored then is a lost flush request.

Three private members, one mount with EFS_DCACHE_TRACE=1. Each writer thread, per file: eight 1 MiB write()s from 0
(64 chunks of 128 KiB), then no further call until every chunk has logged its `put-record` line, or until the whole
mount has logged no new one for 2 s: the chunks still without one are counted as lost requests (nothing but a later
write(), fsync() or close() would store them). Then close() and a check that all 64 are stored. A lost request that a
later write()'s request makes up for moves to the last chunks, so the count at the end is the number lost.
Prints one `K201 lost_kick {json}` line. Linux, FUSE; the tree built with `make all tests/faults/efsd`;
K201_PORTS=<first>-<last> bounds the listeners; logs stay under TMPDIR.
"""
import json, mmap, os, re, socket, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
files = int(sys.argv[2]) if len(sys.argv) > 2 else 200
writers = int(sys.argv[3]) if len(sys.argv) > 3 else 1
kind = sys.argv[4] if len(sys.argv) > 4 else 'unaligned'
assert kind in ('aligned', 'unaligned'), kind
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
MB, CHUNKS = 1 << 20, 64
work = Path(tempfile.mkdtemp(prefix='efs-k201k-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'lk', [1, 2, 3], env)
mu, stored, newest = threading.Lock(), {}, [0.0]
results, errors = [], []
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    c.wait_members([1, 2, 3], 3, timeout=120)
    m = Mount(c, 1, 'mnt', env=dict(c.env, EFS_DCACHE_TRACE='1'))
    stop = threading.Event()

    def follow():  # the mount's log, read once
        with open(m.logp, errors='replace') as log:
            tail = ''
            while True:
                part = log.read()
                if not part:
                    if stop.is_set():
                        return
                    time.sleep(0.005)  # observation only: nothing is ordered by it
                    continue
                lines = (tail + part).split('\n')
                tail = lines.pop()
                found = [x for x in (re.search(r'dcache ino=(\d+) ci=(\d+) put-record', y) for y in lines) if x]
                if found:
                    with mu:
                        for x in found:
                            stored.setdefault(int(x[1]), set()).add(int(x[2]))
                        newest[0] = time.monotonic()

    def writer(w):
        body = payload(f'w{w}', MB)
        if kind == 'aligned':
            page = mmap.mmap(-1, MB)
            page.write(body)
            body = page
        try:
            for n in range(files):
                fd = os.open(m.path / f'w{w}-{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                ino = os.fstat(fd).st_ino
                for i in range(CHUNKS // 8):
                    assert os.pwrite(fd, body, i * MB) == MB
                done = time.monotonic()
                while True:
                    with mu:
                        have, last = len(stored.get(ino, ())), newest[0]
                    if have == CHUNKS or time.monotonic() - max(last, done) >= 2:
                        break
                    time.sleep(0.005)  # observation only
                with mu:
                    missing = sorted(set(range(CHUNKS)) - stored.get(ino, set()))
                os.close(fd)
                end = time.monotonic() + 10
                while True:
                    with mu:
                        after = CHUNKS - len(stored.get(ino, ()))
                    if not after or time.monotonic() >= end:
                        break
                    time.sleep(0.005)  # observation only: the log follower may be behind
                results.append((len(missing), missing[:8], after, [i % 8 for i in missing]))
        except BaseException as e:
            errors.append(repr(e)[:300])

    reader = threading.Thread(target=follow)
    reader.start()
    t0 = time.monotonic()
    ts = [threading.Thread(target=writer, args=(w,)) for w in range(writers)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    stop.set()
    reader.join()
    hit = [r for r in results if r[0]]
    print('K201 lost_kick', json.dumps({
        'writers': writers, 'buffer': kind, 'files': len(results),
        'lost_by_chunk_of_write': [sum(r[3].count(i) for r in results) for i in range(8)], 'full_chunks': len(results) * CHUNKS,
        'lost_chunks': sum(r[0] for r in results), 'files_with_a_loss': len(hit),
        'losses_per_file': sorted((r[0] for r in hit), reverse=True)[:20], 'examples': [r[1] for r in hit][:5],
        'not_logged_after_close': sum(r[2] for r in results), 'errors': errors[:5],
        'seconds': round(time.monotonic() - t0, 1), 'work': str(work)}), flush=True)
    m.close()
finally:
    c.stop_all()
