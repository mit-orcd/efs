#!/usr/bin/env python3
"""fork_probe.py [--file PATH]: is a wrong read() of an open EFS file the kernel's fork() limit (P2, K010) or EFS's own?

One thread reads the file again and again; the main thread starts children. 0xAA in a wrong read = nobody wrote it;
zeros = the file system did. Buffers:  map: preadv() into an own anonymous mapping filled with 0xAA, off page
alignment, one byte of whose page the main thread stores after every child;  heap: os.pread() in a fresh thread that
has just filled and freed blocks of 0xAA.  Children:  fork (os.fork, _exit) inheriting the file's descriptor;
fork-nofd (the reader has its own descriptor table, so no child inherits it: no flush at its exit);  spawn
(os.posix_spawn);  none.  Then W121's gate, tests/live/orcd_raft_kv/fork_repro.py, as the positive control.
--file PATH runs the same on a plain local file. PROBE_READS (100000 map, a tenth of it heap). Exit 10 on a wrong read."""
import ctypes, json, mmap, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))

OLD = b'old cluster\n'
N = int(os.environ.get('PROBE_READS', '100000'))
OFF, CLONE_FILES = 100, 0x400


def phase(path, buf, child):
    reads = N if buf == 'map' else N // 10
    wrong, current, done, ready = [], [None], threading.Event(), threading.Event()

    def one(fd):
        if buf == 'map':
            m = mmap.mmap(-1, 8192, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS)
            m[:] = b'\xaa' * 8192
            view = memoryview(m)[OFF:OFF + 4096]
            current[0] = m
            n = os.preadv(fd, [view], 0)
            got = bytes(view[:len(OLD)])
            view.release()
        else:
            def fresh():
                junk = [b'\xaa' * s for s in (4096, 4129, 5000, 6000, 8192) for _ in range(4)]
                del junk
                out.append(os.pread(fd, 4096, 0))
            out = []
            t = threading.Thread(target=fresh)
            t.start()
            t.join()
            got = out[0]
            n = len(got)
        if n != len(OLD) or got != OLD:
            wrong.append((n, got[:len(OLD)]))

    def reader():
        try:
            if child == 'fork-nofd':
                assert ctypes.CDLL(None, use_errno=True).unshare(CLONE_FILES) == 0, ctypes.get_errno()
            fd = os.open(path, os.O_RDONLY)
            ready.set()
            for _ in range(reads):
                one(fd)
            os.close(fd)
        finally:
            ready.set()
            done.set()

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    ready.wait()
    children = 0
    while child != 'none' and not done.is_set():
        if child == 'spawn':
            pid = os.posix_spawn('/bin/true', ['/bin/true'], os.environ)
        else:
            pid = os.fork()
            if not pid:
                os._exit(0)
        m = current[0]
        if m is not None:
            try:
                m[0] = 0x55
            except ValueError:
                pass
        os.waitpid(pid, 0)
        children += 1
    th.join()
    kinds = ['aa' if not g.strip(b'\xaa') else 'zero' if not g.strip(b'\0') else 'other' for _, g in wrong]
    print('PHASE %s %s reads=%d children=%d wrong=%d aa=%d zero=%d other=%d first=%r' % (
        buf, child, reads, children, len(wrong), kinds.count('aa'), kinds.count('zero'), kinds.count('other'),
        wrong[:2]), flush=True)
    return len(wrong)


def phases(path):
    print('kernel %s' % os.uname().release, flush=True)
    return sum(phase(path, buf, child) for buf in ('map', 'heap') for child in ('fork', 'fork-nofd', 'spawn', 'none'))


if '--file' in sys.argv:
    p = Path(sys.argv[sys.argv.index('--file') + 1])
    p.write_bytes(OLD)
    sys.exit(10 if phases(p) else 0)

import k33_daemons as k
env = {a: b for a, b in os.environ.items() if not a.startswith('EFS_FAULT_')}
work = Path(tempfile.mkdtemp(prefix='efs-k398p-'))
cluster = k.Cluster(work, 'cluster', [1, 2, 3], env)
mount, bad = None, 0
try:
    for node in (1, 2, 3):
        cluster.start(node, join=None if node == 1 else 1, quota='1G')
    cluster.wait_members([1, 2, 3], 3)
    mount = k.Mount(cluster, 1, 'a')
    with open(mount.path / 'f', 'wb') as f:
        f.write(OLD)
        f.flush()
        os.fsync(f.fileno())
    bad = phases(mount.path / 'f')
    repro = Path(__file__).resolve().parents[3] / 'tests/live/orcd_raft_kv/fork_repro.py'
    for mode in ('fork', 'spawn', 'none'):
        r = subprocess.run([sys.executable, str(repro), str(mount.path / ('r-' + mode)), mode], stdout=subprocess.PIPE, text=True)
        d = json.loads(r.stdout)
        print('PHASE repro-%s reads=%d wrong=%d first=%s' % (mode, d['reads'], d['failures'],
              sorted({w['first']['prefix'] for w in d['workers'] if w.get('first')})[:4]), flush=True)
        bad += d['failures']
finally:
    if mount:
        mount.close()
    cluster.stop_all()
print('work %s' % work)
sys.exit(10 if bad else 0)
