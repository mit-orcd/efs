#!/usr/bin/env python3
"""K259: eight files published at once beside a cached reader, on one mount. usage: drive.py TREE WORK SHAPE [SECONDS]

TREE is built (`make all efsd`), best patched by probe.py first. WORK must be on a disk, not tmpfs. SHAPE: `small`
(one 128 KiB pwrite + fsync per file) or `large` (32 MiB in 1 MiB pwrites + fsync). Three private loopback members on
TCP, one mount on member 1. Every call is timed by `strace -T`; the reader uses O_DIRECT so each read() reaches efs-fuse.
Every writer reads its file back at the end. EFS_EVIDENCE_PORTS keeps the ports in a range."""
import mmap, os, random, re, subprocess, sys, time
from pathlib import Path

CS, MB = 128 * 1024, 1 << 20
SHAPES = {'small': (CS, CS), 'large': (32 * MB, MB)}  # bytes per fsync, bytes per pwrite
WRITERS, SLOTS = 8, 4


def block(seed, n):
    return random.Random(seed).getrandbits(8 * n).to_bytes(n, 'little')


def writer(path, shape, end, k):
    per, step = SHAPES[shape]
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    pool = [block(1000 * k + i, step) for i in range(8)]
    held, i = {}, 0
    while time.time() < end:
        slot = i % SLOTS
        for j in range(per // step):
            at, b = slot * per + j * step, (i + j) % 8
            assert os.pwrite(fd, pool[b], at) == step
            held[at] = b
        os.fsync(fd)
        i += 1
    os.close(fd)
    fd = os.open(path, os.O_RDONLY)
    for at, b in held.items():
        assert os.pread(fd, step, at) == pool[b], ('readback', path, at)
    print('writer', k, 'fsyncs', i, 'readback ok', len(held))


def reader(path, end):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECT)
    buf, rnd = mmap.mmap(-1, CS), random.Random(7)
    n = os.fstat(fd).st_size // CS
    while time.time() < end:
        assert os.preadv(fd, [buf], rnd.randrange(n) * CS) == CS


def pct(v):
    v = sorted(v)
    if not v:
        return 'n=0'
    return 'n=%d p50=%.3f p95=%.3f p99=%.3f max=%.3f' % (
        len(v), v[len(v) // 2], v[len(v) * 95 // 100], v[len(v) * 99 // 100], v[-1])


def main(tree, work, shape, seconds):
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons
    from k33_daemons import Cluster, Mount
    k33_daemons.EFSD = tree / 'efsd'
    work.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'c', [1, 2, 3], env)
    try:
        c.start(1, quota='40G'); c.start(2, join=1, quota='40G'); c.start(3, join=1, quota='40G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        m = Mount(c, 1, 'a')
        mnt = m.path
        print('leaders', c.leader_placement(1), 'mount on node', c.node_id(1))
        hot = mnt / 'hot'
        hot.write_bytes(block(1, 16 * MB))
        for _ in range(3):
            hot.read_bytes()
        mark = len(m.logp.read_text(errors='replace'))
        end = time.time() + seconds
        me, kids, traces = Path(__file__).resolve(), [], []
        for k in range(WRITERS + 1):
            out = work / ('strace.%d' % k)
            args = ['reader', str(hot), str(end)] if k == WRITERS else [
                'writer', str(mnt / ('f%d' % k)), shape, str(end), str(k)]
            kids.append(subprocess.Popen(['strace', '-T', '-qq', '-e', 'trace=preadv,preadv2,pwrite64,fsync', '-o', str(out),
                                          sys.executable, str(me), *args]))
            traces.append(out)
        for p in kids:
            assert p.wait(timeout=seconds + 120) == 0
        text = m.logp.read_text(errors='replace')[mark:]
        calls = {}
        for k, out in enumerate(traces):
            for name, took in re.findall(r'^(\w+)\(.*<([\d.]+)>$', out.read_text(errors='replace'), re.M):
                if k < WRITERS and name.startswith('preadv'):
                    continue
                calls.setdefault('reader read()' if k == WRITERS else 'writer %s()' % name, []).append(float(took) * 1000)
        for name in sorted(calls):
            print('%-22s ms %s' % (name, pct(calls[name])))
        rows = [dict((a, int(b)) for a, b in re.findall(r'(\w+)=(\d+)', line))
                for line in re.findall(r'k259 set=.*$', text, re.M)]
        for s in (0, 1):
            r = [x for x in rows if x['set'] == s]
            if not r:
                continue
            print('set=%d pairs=%d held_total=%.1f ms of %d s (%.3f%%) chunks %s' % (
                s, len(r), sum(x['hold_ns'] for x in r) / 1e6, seconds,
                sum(x['hold_ns'] for x in r) / 1e7 / seconds, pct([x['chunks'] for x in r if x['save']])))
            print('  wait us', pct([x['wait_ns'] / 1e3 for x in r]))
            print('  hold us', pct([x['hold_ns'] / 1e3 for x in r]), ' retry/other pairs', sum(1 for x in r if not x['save']))
            full = [x for x in r if x['build']]
            if full:
                total, names = sum(x['hold_ns'] for x in full), ('save', 'alloc', 'loop', 'shape', 'build')
                parts = ['%s %.1f%%' % (n, 100.0 * sum(x[n] - (x[names[i - 1]] if i else 0) for x in full) / total)
                         for i, n in enumerate(names)]
                print('  parts of %d initial holds:' % len(full), ', '.join(parts))
        print('report-stale lines', len(re.findall(r'report-(?:stale|no-progress|stuck)', text)))
    finally:
        c.stop_all()


if __name__ == '__main__':
    if sys.argv[1] == 'writer':
        writer(sys.argv[2], sys.argv[3], float(sys.argv[4]), int(sys.argv[5]))
    elif sys.argv[1] == 'reader':
        reader(sys.argv[2], float(sys.argv[3]))
    else:
        main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3],
             int(sys.argv[4]) if len(sys.argv) > 4 else 30)
