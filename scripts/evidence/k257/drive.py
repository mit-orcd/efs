#!/usr/bin/env python3
"""K257: fsync() latency of one file on one mount. usage: drive.py TREE WORK SHAPE[,SHAPE...] [CALLS]

TREE is built (`make all efsd`; for slow-* shapes `make EFS_FAULTS=1 all efsd`), best patched by probe.py first.
WORK must be on a disk, not tmpfs. Three private loopback members on TCP, one mount on member 1. Each call rewrites the
shape's whole range and fsync()s; `strace -T` times the fsync. Shapes: `4k` (one 4 KiB pwrite), `16m`, `64m`, `256m`
(1 MiB pwrites), `sparse65`, `sparse256` (4 KiB at the start of each of N 128 KiB chunks), `two64m` (two files at
once), `slow-sparse256` (as sparse256, the upload of chunk 0 held 200 ms: fault build). EFS_PUT_TICKET_DBG=1 in the
environment counts ADMIT_BATCH and single ADMIT requests. EFS_EVIDENCE_PORTS keeps the ports in a range."""
import os, random, re, subprocess, sys, threading, time
from pathlib import Path

CS, MB = 128 * 1024, 1 << 20
SHAPES = {'4k': (1, 4096, 4096), '16m': (16, MB, MB), '64m': (64, MB, MB), '256m': (256, MB, MB),
          'sparse65': (65, 4096, CS), 'sparse256': (256, 4096, CS)}  # pwrites, bytes each, offset step
SHAPES['two64m'] = SHAPES['64m']
SHAPES['slow-sparse256'] = SHAPES['sparse256']


def writer(path, shape, calls):
    n, size, step = SHAPES[shape]
    rnd = random.Random(path)
    pool = [rnd.getrandbits(8 * size).to_bytes(size, 'little') for _ in range(8)]
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    for c in range(calls + 1):  # call 0 creates the file and is not counted
        for i in range(n):
            assert os.pwrite(fd, pool[(c + i) % 8], i * step) == size
        os.fsync(fd)
    os.close(fd)
    fd = os.open(path, os.O_RDONLY)
    for i in range(n):
        assert os.pread(fd, size, i * step) == pool[(calls + i) % 8], ('readback', path, i)


def hold(work, ino, stop):
    """Hold the next upload of chunk 0 of the file for 200 ms, call after call."""
    fifo, arm = work / 'fifo', work / 'hold'
    while not stop.is_set():
        if not fifo.exists():
            os.mkfifo(fifo)
        (work / 'hold.tmp').write_text('put 0 %s %d\n' % (fifo, ino))
        os.replace(work / 'hold.tmp', arm)
        ready = Path(str(fifo) + '.ready')
        while not ready.exists() and not stop.is_set():
            time.sleep(0.002)
        if ready.exists():
            time.sleep(0.2)  # the injected slow upload
            fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
            os.write(fd, b'R')
            while arm.exists() is False and ready.exists():
                ready.unlink()
            os.close(fd)


def pct(v):
    v = sorted(v)
    if not v:
        return 'n=0'
    return 'n=%d p50=%.1f p95=%.1f max=%.1f' % (len(v), v[len(v) // 2], v[len(v) * 95 // 100], v[-1])


def main(tree, work, shapes, calls):
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons
    from k33_daemons import Cluster, Mount
    k33_daemons.EFSD = tree / 'efsd'
    work.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'c', [1, 2, 3], env)
    me = Path(__file__).resolve()
    try:
        c.start(1, quota='40G'); c.start(2, join=1, quota='40G'); c.start(3, join=1, quota='40G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        menv = dict(env, EFS_FAULT_U1_HOLD=str(work / 'hold'))
        m = Mount(c, 1, 'a', env=menv)
        print('leaders', c.leader_placement(1), 'mount on node', c.node_id(1))
        for shape in shapes:
            files = [m.path / ('%s.%d' % (shape, k)) for k in range(2 if shape == 'two64m' else 1)]
            stop, holder = threading.Event(), None
            if shape.startswith('slow-'):
                files[0].touch()
                holder = threading.Thread(target=hold, args=(work, os.stat(files[0]).st_ino, stop))
                holder.start()
            mark = len(m.text())
            traces = [work / ('strace.%s.%d' % (shape, k)) for k in range(len(files))]
            kids = [subprocess.Popen(['strace', '-T', '-qq', '-e', 'trace=fsync', '-o', str(t), sys.executable, str(me),
                                      'writer', str(f), shape, str(calls)]) for f, t in zip(files, traces)]
            t0 = time.time()
            for p in kids:
                assert p.wait(timeout=600) == 0
            took = time.time() - t0
            stop.set()
            if holder:
                holder.join()
            text = m.text()[mark:]
            ms = []
            for t in traces:
                ms += [float(x) * 1000 for x in re.findall(r'^fsync\(.*<([\d.]+)>$', t.read_text(), re.M)][1:]
            flush = re.findall(r'k257 flush chunks=(\d+) ms=(\d+)', text)
            print('%-15s fsync ms %s | run %.1f s' % (shape, pct(ms), took))
            if flush:
                print('%-15s flush chunks %s | flush ms %s' % ('', pct([int(a) for a, _ in flush]),
                                                              pct([int(b) for _, b in flush])))
            if os.environ.get('EFS_PUT_TICKET_DBG'):
                batches = [int(x) for x in re.findall(r'put-ticket admit batch group=\d+ n=(\d+)', text)]
                print('%-15s admit: %d batch requests (%d tickets), %d single' % (
                    '', sum(1 for x in batches if x >= 2), sum(x for x in batches if x >= 2),
                    len(re.findall(r'put-ticket admit ino=', text))))
            if holder:
                print('%-15s held uploads %d' % ('', len(re.findall(r'u1-held phase=put', text))))
            bad = re.findall(r'dcache-flush-fail.*|report-stuck.*', text)
            if bad:
                print('ERRORS', len(bad), bad[:3])
    finally:
        c.stop_all()


if __name__ == '__main__':
    if sys.argv[1] == 'writer':
        writer(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3].split(','),
             int(sys.argv[4]) if len(sys.argv) > 4 else 20)
