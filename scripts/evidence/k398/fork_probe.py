#!/usr/bin/env python3
"""fork_probe.py [--file PATH]: is a wrong read() of an open EFS file the kernel's fork() limit (P2, K010) or EFS's own?

One thread reads the file with preadv() into a fresh private anonymous mapping filled with 0xAA, at an offset off page alignment, while the main thread
forks (os.fork, then subprocess.Popen), and then 100 times as many reads with no fork. A wrong read that still holds
0xAA was never written by the file system; one with zeros was. --file PATH runs the same loops on a plain local file
(the control). Three members and one mount otherwise. Exit 10 when any read is wrong."""
import json, mmap, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))

OLD = b'old cluster\n'
OFF = 100
N = int(os.environ.get('PROBE_READS', '2000'))


def phase(name, path, reads, forker):
    fd = os.open(path, os.O_RDONLY)
    forks, wrong, done = [], [], threading.Event()

    def reader():
        for _ in range(reads):
            m = mmap.mmap(-1, 8192, flags=mmap.MAP_PRIVATE | mmap.MAP_ANONYMOUS)
            m[:] = b'\xaa' * 8192
            # off page alignment: P2 touches only a partial page (or one written during the call)
            buf = memoryview(m)[OFF:OFF + 4096]
            t0 = time.time()
            n = os.preadv(fd, [buf], 0)
            t1 = time.time()
            got = bytes(buf[:len(OLD)])
            if n != len(OLD) or got != OLD:
                kind = 'UNTOUCHED' if got == b'\xaa' * len(got) else 'ZERO' if not got.strip(b'\0') else 'OTHER'
                wrong.append((kind, t0, t1, n, got))
            buf.release()
            m.close()
        done.set()

    th = threading.Thread(target=reader, daemon=True)
    th.start()
    while forker and not done.is_set():
        t0 = time.time()
        forker()
        forks.append((t0, time.time()))
    th.join()
    os.close(fd)
    kinds = [w[0] for w in wrong]
    print('PHASE %s reads=%d forks=%d wrong=%d untouched=%d zero=%d other=%d' % (
        name, reads, len(forks), len(wrong), kinds.count('UNTOUCHED'), kinds.count('ZERO'), kinds.count('OTHER')), flush=True)
    for kind, t0, t1, n, got in wrong[:20]:
        during = ['%.6f-%.6f' % f for f in forks if f[0] <= t1 and f[1] >= t0]
        print('WRONG %s %s read %.6f-%.6f n=%d got %r forks %s' % (name, kind, t0, t1, n, got, during[:3]), flush=True)
    return len(wrong)


def fork():
    pid = os.fork()
    if not pid:
        os._exit(0)
    os.waitpid(pid, 0)


def phases(path):
    print('kernel %s' % os.uname().release, flush=True)
    bad = phase('fork', path, N, fork)
    bad += phase('popen', path, N, lambda: subprocess.Popen(['/bin/true']).wait())
    return bad + phase('nofork', path, 100 * N, None)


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
    # the positive control: W121's gate (heap buffers filled with '?', 3f = never written, 00 = zeros)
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
