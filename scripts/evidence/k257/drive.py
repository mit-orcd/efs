#!/usr/bin/env python3
"""K257: fsync() latency of one file, base against head. usage: drive.py BASE HEAD WORK SHAPE[,SHAPE...] [CALLS [ROUNDS]]

BASE and HEAD are built trees (`make all efsd`; for slow-* shapes `make EFS_FAULTS=1 all efsd`), best patched by
probe.py first. WORK must be on a disk, not tmpfs. One cluster of three private loopback members on TCP (BASE's efsd: the
change is client-only); for each shape a mount of each tree in turn on member 1, order reversed every other round. Each
call rewrites the shape's whole range and fsync()s; `strace -T` times the fsync. Shapes: `4k` (one 4 KiB pwrite),
`16m`, `64m`, `256m` (1 MiB pwrites), `sparse65`, `sparse256` (4 KiB at the start of each of N 128 KiB chunks),
`two64m` (two files at once), `slow-sparse256` (as sparse256, an upload of middle chunk HOLD_CI held 200 ms: fault builds).
EFS_PUT_TICKET_DBG=1 in the environment counts the tickets admitted by ADMIT_BATCH. EFS_EVIDENCE_PORTS keeps the ports
in a range."""
import os, random, re, subprocess, sys, threading, time
from pathlib import Path

CS, MB = 128 * 1024, 1 << 20
HOLD_CI = 128  # mid-range: chunk 0 is often uploaded by another flusher, not by the timed fsync()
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
    """Hold the next upload of chunk HOLD_CI of the file for 200 ms, call after call."""
    fifo, arm = work / 'fifo', work / 'hold'
    while not stop.is_set():
        if not fifo.exists():
            os.mkfifo(fifo)
        (work / 'hold.tmp').write_text('put %d %s %d\n' % (HOLD_CI, fifo, ino))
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


def run(c, work, env, tree, tag, shape, calls, res):
    import k33_daemons
    k33_daemons.FUSE = tree / 'efs-fuse'
    m = k33_daemons.Mount(c, 1, tag, env=dict(env, EFS_FAULT_U1_HOLD=str(work / 'hold')))
    try:
        files = [m.path / ('%s.%s.%d' % (shape, tag, k)) for k in range(2 if shape == 'two64m' else 1)]
        stop, holder = threading.Event(), None
        if shape.startswith('slow-'):
            files[0].touch()
            holder = threading.Thread(target=hold, args=(work, os.stat(files[0]).st_ino, stop))
            holder.start()
        traces = [work / ('strace.%s.%d' % (tag, k)) for k in range(len(files))]
        kids = [subprocess.Popen(['strace', '-T', '-qq', '-e', 'trace=fsync', '-o', str(t), sys.executable,
                                  str(Path(__file__).resolve()), 'writer', str(f), shape, str(calls)])
                for f, t in zip(files, traces)]
        for p in kids:
            assert p.wait(timeout=600) == 0
        stop.set()
        if holder:
            holder.join()
        for t in traces:
            res['fsync'] += [float(x) * 1000 for x in re.findall(r'^fsync\(.*<([\d.]+)>$', t.read_text(), re.M)][1:]
        text = m.text()
        for a, b, d in re.findall(r'k257 flush chunks=(\d+) ms=(\d+) steal_us=(\d+)', text):
            res['chunks'].append(int(a))
            res['flush'].append(int(b))
            res['steal'].append(int(d) / 1000)
        res['batched'] += sum(int(x) for x in re.findall(r'put-ticket admit batch group=\d+ n=(\d+)', text) if int(x) >= 2)
        res['held'] += len(re.findall(r'u1-held phase=put', text))
        res['errors'] += re.findall(r'dcache-flush-fail.*|report-stuck.*', text)
        for f in files:
            f.unlink()
    finally:
        m.close()


def main(base, head, work, shapes, calls, rounds):
    sys.path.insert(0, str(base / 'tests'))
    import k33_daemons
    from k33_daemons import Cluster
    k33_daemons.EFSD = base / 'efsd'
    work.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'c', [1, 2, 3], env)
    try:
        c.start(1, quota='40G'); c.start(2, join=1, quota='40G'); c.start(3, join=1, quota='40G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        print('leaders', c.leader_placement(1), 'mount on node', c.node_id(1))
        for shape in shapes:
            res = {t: dict(fsync=[], chunks=[], flush=[], steal=[], batched=0, held=0, errors=[]) for t in ('base', 'head')}
            for r in range(rounds):
                for name, tree in (('base', base), ('head', head))[::-1 if r % 2 else 1]:
                    run(c, work, env, tree, '%s-%s-%d' % (name, shape, r), shape, calls, res[name])
            for name in ('base', 'head'):
                x = res[name]
                print('%-14s %s fsync ms %s' % (shape, name, pct(x['fsync'])))
                if x['chunks']:
                    print('%-19s flush ms %s | chunks %s | snapshot ms %s' % ('', pct(x['flush']), pct(x['chunks']),
                                                                             pct(x['steal'])))
                if os.environ.get('EFS_PUT_TICKET_DBG'):
                    print('%-19s admission: %d tickets in ADMIT_BATCH of %d chunks flushed by fsync()' % (
                        '', x['batched'], sum(x['chunks'])))
                if x['held']:
                    print('%-19s held uploads %d' % ('', x['held']))
                if x['errors']:
                    print('ERRORS', len(x['errors']), x['errors'][:3])
        print('leaders at end', c.leader_placement(1))
    finally:
        c.stop_all()


if __name__ == '__main__':
    if sys.argv[1] == 'writer':
        writer(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        a = sys.argv[1:]
        main(Path(a[0]).resolve(), Path(a[1]).resolve(), Path(a[2]).resolve(), a[3].split(','),
             int(a[4]) if len(a) > 4 else 20, int(a[5]) if len(a) > 5 else 2)
