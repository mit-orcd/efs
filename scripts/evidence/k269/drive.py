#!/usr/bin/env python3
"""K269: per-GETATTR cost on three private loopback members (TCP), two mounts. usage: drive.py TREE WORK [PHASE...]

TREE is built (`make -j16 all efsd`), patched by probe.py or stock. WORK must be on a disk, not tmpfs, with 20 GiB free
per 10 GiB of BIG_GIB (default 10). Files are written on mount a; every measured read is an O_DIRECT read() of up to
1 MiB on mount b, so each one reaches efs-fuse and sends a GETATTR. PHASE names (default: all): f1 f8 f64 m64 g1 big
p4k append changed compact (changed needs f64: one read() after each rewrite). Output: one line per phase (read() and probe medians) and WORK/phases.json. EFS_EVIDENCE_PORTS
keeps the ports in a range. K269_STORES (a new directory)
puts the member stores somewhere else than WORK, for a host that refuses FUSE mounts on its data disk. A stock TREE gives the untraced read() time and the EFS_READ_PROF averages only."""
import collections, json, mmap, os, re, subprocess, sys, threading, time
from pathlib import Path

KB, MB, CS = 1024, 1 << 20, 128 * 1024
BIG = int(os.environ.get('BIG_GIB', '10')) * 1024 * MB
SIZES = {'f1': CS, 'f8': MB, 'f64': 8 * MB, 'm64': 64 * MB, 'g1': 1024 * MB, 'big': BIG}
P4K_SECONDS, P4K_MAX, SAMPLES = int(os.environ.get('P4K_SECONDS', '150')), 32768, 2000
ALL = list(SIZES) + ['p4k', 'append', 'changed', 'compact']


def pct(v, p):
    v = sorted(v)
    return v[min(len(v) - 1, len(v) * p // 100)] if v else 0


def write(path, size):
    block = os.urandom(MB)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    t0 = time.time()
    for at in range(0, size, MB):
        os.pwrite(fd, block[:min(MB, size - at)], at)
    os.fsync(fd)
    os.close(fd)
    return time.time() - t0


def write_p4k(path):
    """4 KiB appends, fsync after each: as many as fit in P4K_SECONDS."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    block, n, t0 = os.urandom(4 * KB), 0, time.time()
    while n < P4K_MAX and time.time() - t0 < P4K_SECONDS:
        os.pwrite(fd, block, n * 4 * KB)
        os.fsync(fd)
        n += 1
    os.close(fd)
    return n, time.time() - t0


def read(path, reads):
    """`reads` O_DIRECT read()s, sequential, wrapping at EOF."""
    fd = os.open(path, os.O_RDONLY | os.O_DIRECT)
    size = os.fstat(fd).st_size
    step = min(MB, size)
    buf, at, lat = mmap.mmap(-1, step), 0, []
    for _ in range(reads):
        t0 = time.perf_counter()
        got = os.preadv(fd, [buf], at)
        lat.append((time.perf_counter() - t0) * 1e6)
        assert got > 0, (path, at, got)
        at += step
        if at >= size:
            at = 0
    os.close(fd)
    return lat


class Rows:
    def __init__(self, work):
        self.work, self.seen = work, {}

    def new(self):
        out = []
        for p in sorted(self.work.glob('probe.[0-9]*')):
            text = p.read_text()
            lines = text[:text.rfind('\n') + 1].splitlines()
            head = lines[0].split(',')
            for line in lines[self.seen.get(p, 1):]:
                out.append(dict(zip(head, map(int, line.split(',')))))
            self.seen[p] = len(lines)
        return out


def report(name, ino, lat, rows, extra, out):
    mine = [r for r in rows if r['ino'] == ino]
    rec = {'phase': name, 'reads': len(lat), 'read_p50_us': round(pct(lat, 50)), 'read_p95_us': round(pct(lat, 95)),
           'rows': len(mine), 'rows_other_ino': len(rows) - len(mine), 'load': os.getloadavg()[0], **extra}
    if mine:
        rec['node_lead'] = dict(collections.Counter('%d:%02d' % (r['node'], r['lead']) for r in mine))
        rec['rc'] = dict(collections.Counter(r['rc'] for r in mine))
        for k in mine[0]:
            if k in ('ino', 'node', 'lead', 'rc'):
                continue
            v = [r[k] for r in mine]
            scale = 1000 if k.endswith('_ns') else 1
            key = k[:-3] + '_us' if scale == 1000 else k
            rec[key] = [round(pct(v, 50) / scale, 1), round(sum(v) / len(v) / scale, 1), round(pct(v, 95) / scale, 1)]
    out.append(rec)
    print(json.dumps(rec), flush=True)


def main(tree, work, phases):
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons
    from k33_daemons import Cluster, Mount
    k33_daemons.EFSD = tree / 'efsd'
    work.mkdir(parents=True)
    stores = Path(os.environ['K269_STORES']) if 'K269_STORES' in os.environ else None
    if stores:
        stores.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_READ_PROF='1', K269_OUT=str(work / 'probe'))
    c = Cluster(work, 'c', [1, 2, 3], env)
    rows, out = Rows(work), []
    try:
        for i in (1, 2, 3):
            c.start(i, join=1 if i > 1 else None, store=stores and str(stores / f'n{i}'), quota='60G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        a, b = Mount(c, 1, 'a'), Mount(c, 2, 'b')
        print('leaders', c.leader_placement(1), flush=True)
        subprocess.run(['uptime'])

        def measure(name, file, reads=None, **extra):
            ino = os.stat(b.path / file).st_ino
            rows.new()
            lat = read(b.path / file, reads or max(SAMPLES, os.stat(b.path / file).st_size // MB))
            report(name, ino, lat, rows.new(), extra, out)

        for name, size in SIZES.items():
            if name in phases:
                secs = write(a.path / name, size)
                time.sleep(2)  # let the publication's resolves settle: this phase measures an unchanged inode
                measure(name, name, bytes=size, write_s=round(secs, 1))
        if 'p4k' in phases:
            n, secs = write_p4k(a.path / 'p4k')
            time.sleep(2)
            measure('p4k', 'p4k', fsyncs=n, write_s=round(secs, 1))
        if 'append' in phases:
            for file in ('f64', 'big'):
                if file not in phases:
                    continue
                stop, count = threading.Event(), [0]

                def appender(path=a.path / file):
                    fd = os.open(path, os.O_WRONLY | os.O_APPEND)
                    block = os.urandom(CS)
                    while not stop.is_set():
                        os.write(fd, block)
                        os.fsync(fd)
                        count[0] += 1
                    os.close(fd)

                t = threading.Thread(target=appender)
                t.start()
                try:
                    measure('append-' + file, file, reads=4096)
                finally:
                    stop.set()
                    t.join()
                print(json.dumps({'appends_during_' + file: count[0]}), flush=True)
        if 'changed' in phases:
            # one GETATTR per published rewrite from the other mount, the worst case for reuse: both fds stay open, so
            # each measured O_DIRECT read() sends one GETATTR and none finds an unchanged file
            fd = os.open(a.path / 'f64', os.O_WRONLY)
            rd = os.open(b.path / 'f64', os.O_RDONLY | os.O_DIRECT)
            ino = os.fstat(rd).st_ino
            block, buf, lat = os.urandom(4 * KB), mmap.mmap(-1, MB), []
            rows.new()
            for i in range(int(os.environ.get('CHANGED_N', '600'))):
                os.pwrite(fd, block, (i % 64) * CS)
                os.fsync(fd)
                t0 = time.perf_counter()
                assert os.preadv(rd, [buf], 0) == MB
                lat.append((time.perf_counter() - t0) * 1e6)
            os.close(fd)
            os.close(rd)
            report('changed', ino, lat, rows.new(), {}, out)
        if 'compact' in phases:
            (work / 'probe.compact').touch()
            for file in [f for f in ('f1', 'f64', 'big', 'p4k') if f in phases]:
                measure('compacted-' + file, file)
        subprocess.run(['uptime'])
        for i in (1, 2, 3):
            log = c.log(i)
            for line in re.findall(r'.*k269-compact.*', log):
                print(i, line)
            prof = re.findall(r'.* ga=\d+/\d+/\d+.*', log)
            if prof:
                print(i, 'READ_PROF', prof[-1])
        print(subprocess.run('du -sh ' + str(stores or work / 'c') + '/n*', shell=True, capture_output=True, text=True).stdout)
    finally:
        (work / 'phases.json').write_text(json.dumps(out, indent=1))
        c.stop_all()


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), sys.argv[3:] or ALL)
