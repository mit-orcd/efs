#!/usr/bin/env python3
"""A11-G census and device-write baseline. usage: drive.py TREE WORK SHAPE SIZE_MIB SECONDS TRIALS

TREE is built (`make all efsd`) after probe.py. WORK must be on a real block device (not tmpfs, not NFS); every trial
formats a fresh 3-member loopback cluster (TCP) under WORK, fills one SIZE_MIB file with random bytes, remounts, and
then runs SHAPE with fsync after every write: rand4k, rand16k, unal16k, dbmix, seq1m. One JSON line per trial.
Device bytes: sectors written of WORK's block device from before the workload until DRAIN seconds after the unmount
plus syncfs. `idle` is the same device over an equally long quiet window just before, with the cluster up.
EFS_EVIDENCE_PORTS keeps the ports in a range."""
import ctypes, json, os, random, subprocess, sys, threading, time
from pathlib import Path

K, MB, CS, DRAIN = 1024, 1 << 20, 128 * 1024, 30
TAIL = 4096
WHY = ['span', 'uncond', 'multi-range', 'whole-range', 'chain-full', 'packed', 'overlap', 'whole-overwrite',
       'replay-span', 'replay-full', 'chain-race']


def a11g_bytes(length):
    """Stored bytes of one eligible span under A11-G: three fragments of round_up(ceil(L/2), 4 KiB) plus a tail."""
    return 3 * (-(-((length + 1) // 2) // 4096) * 4096 + TAIL)


assert (a11g_bytes(16 * K), a11g_bytes(23 * K), a11g_bytes(113 * K), a11g_bytes(1)) == (36 * K, 48 * K, 192 * K, 24 * K)
FULL = 3 * (CS // 2 + TAIL)
assert FULL == 204 * K


def sectors(dev):
    for line in open('/proc/diskstats'):
        f = line.split()
        if (int(f[0]), int(f[1])) == dev:
            return int(f[9]) * 512
    sys.exit('no diskstats row for %r' % (dev,))


def syncfs(path):
    fd = os.open(path, os.O_RDONLY)
    assert ctypes.CDLL(None, use_errno=True).syncfs(fd) == 0
    os.close(fd)


def quiet(work, dev, seconds):
    """Device bytes over `seconds` and over their last 10 s, ending in a syncfs."""
    start = sectors(dev)
    time.sleep(seconds - 10)
    syncfs(work)
    mid = sectors(dev)
    time.sleep(10)
    syncfs(work)
    return sectors(dev) - start, sectors(dev) - mid


def foreign(own):
    """Builds, tests and load tools of others on this host: they write to the same device."""
    found = subprocess.run(['pgrep', '-x', 'efsd|make|cc1|gcc|ld|fio|ior|mdtest'], capture_output=True, text=True).stdout
    out = []
    for pid in found.split():
        try:
            line = open('/proc/%s/cmdline' % pid, 'rb').read() + os.readlink('/proc/%s/cwd' % pid).encode()
        except OSError:  # gone, or another user's cwd
            line = b''
        if own.encode() not in line:
            out.append(pid)
    return out


class Watch:
    """Counts the seconds in which a foreign writer was seen."""
    def __init__(self, own):
        self.own, self.seen, self.stop = own, 0, threading.Event()
        self.t = threading.Thread(target=self.run, daemon=True)
        self.t.start()

    def run(self):
        while not self.stop.wait(1):
            self.seen += bool(foreign(self.own))

    def end(self):
        self.stop.set()
        self.t.join()
        return self.seen


def du(paths):
    return sum(os.lstat(os.path.join(d, n)).st_blocks * 512 for p in paths for d, _, names in os.walk(p) for n in names)


def proc_writes(procs):
    """Bytes the daemons themselves sent to storage (/proc/PID/io write_bytes): no filesystem journal or inodes."""
    return sum(int(open('/proc/%d/io' % p.pid).read().split('\nwrite_bytes: ')[1].split()[0]) for p in procs)


def workload(path, shape, size, seconds, seed):
    """Returns (writes, logical bytes), all acknowledged by fsync."""
    rnd = random.Random(seed)
    fd = os.open(path, os.O_RDWR)
    log = os.open(path + '.log', os.O_WRONLY | os.O_CREAT, 0o644) if shape == 'dbmix' else -1
    pool = [os.urandom(MB) for _ in range(8)]
    pages = list(range(size // (16 * K)))
    rnd.shuffle(pages)
    hot, cold = pages[:len(pages) // 5], pages[len(pages) // 5:]
    n = total = at_log = seq = 0
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        f, length = fd, {'rand4k': 4 * K, 'rand16k': 16 * K, 'unal16k': 16 * K, 'dbmix': 16 * K, 'seq1m': MB}[shape]
        if shape == 'rand4k' or shape == 'rand16k':
            at = rnd.randrange(size // length) * length
        elif shape == 'unal16k':
            at = rnd.randrange(size - length)
        elif shape == 'seq1m':
            at, seq = seq, (seq + MB) % size
        elif n % 5 == 4:  # dbmix: one 64 KiB log append after four page writes
            f, length, at = log, 64 * K, at_log
            at_log += length
        else:
            at = rnd.choice(hot if rnd.random() < 0.8 else cold) * length
        start = rnd.randrange(MB - length + 1)
        assert os.pwrite(f, pool[n % 8][start:start + length], at) == length
        os.fsync(f)
        n += 1
        total += length
    os.close(fd)
    if log >= 0:
        os.close(log)
    return n, total


def census(out):
    rows = [tuple(map(int, line.split())) for line in out.read_text().split('\n') if line]
    why, hist, new, depth = {}, {}, 0, {}
    spans = stored = projected = fold = 0
    chunks = {}
    for w, length, is_new, nd, ino, ci in rows:
        why[WHY[w]] = why.get(WHY[w], 0) + 1
        new += is_new
        depth[nd] = depth.get(nd, 0) + 1
        chunks[ino, ci] = chunks.get((ino, ci), 0) + 1
        stored += FULL
        if w == 0:
            spans += 1
            hist[length] = hist.get(length, 0) + 1
            projected += a11g_bytes(length)
        else:
            projected += FULL
            fold += nd > 0  # a full image written over a chunk that had spans
    lengths = sorted(x for l, c in hist.items() for x in [l] * c)
    buckets = {}
    for l, c in hist.items():
        top = next((t for t in (4, 8, 16, 32, 64, 127) if l <= t * K), 128)
        buckets['<=%dK' % top] = buckets.get('<=%dK' % top, 0) + c
    return {'puts': len(rows), 'spans': spans, 'why': why, 'fold_full': fold, 'new_chunk_puts': new,
            'span_bytes': sum(lengths), 'L_p50': lengths[len(lengths) // 2] if lengths else 0, 'L_hist': buckets,
            'depth': depth, 'chunks_touched': len(chunks), 'stored': stored, 'projected': projected}


def trial(tree, work, shape, size, seconds, number, tag):
    from k33_daemons import Cluster, Mount
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, tag, [1, 2, 3], env)
    out = Path('/dev/shm') / ('a11g-%s-%d' % (tag, os.getpid()))
    try:
        for i in (1, 2, 3):
            c.start(i, quota='40G', **({'join': 1} if i > 1 else {}))
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        m = Mount(c, 1, 'fill')
        with open(m.path / 'f', 'wb') as f:
            for _ in range(size // MB):
                f.write(os.urandom(MB))
            f.flush()
            os.fsync(f.fileno())
        m.close()
        cost = Path(str(out) + '.cost')
        m = Mount(c, 1, 'run', env=dict(env, A11G_OUT=str(out), A11G_COST=str(cost)))
        dev = os.stat(work).st_dev
        dev = (os.major(dev), os.minor(dev))
        syncfs(work)
        quiet(work, dev, DRAIN)  # let the fill's reclaim finish
        watch = Watch(str(work.parent))
        idle_bytes, idle_tail = quiet(work, dev, DRAIN)
        stores = [c.dir / ('n%d' % i) for i in (1, 2, 3)]
        du0, logs0 = du(stores), sum((c.dir / ('n%d.log' % i)).stat().st_size for i in (1, 2, 3))
        w0 = proc_writes(c.procs.values())
        d0, t0 = sectors(dev), time.monotonic()
        writes, logical = workload(str(m.path / 'f'), shape, size, seconds, 100 + number)
        took = time.monotonic() - t0
        d1 = sectors(dev)
        m.close()
        _, tail = quiet(work, dev, DRAIN)
        d2, window = sectors(dev), time.monotonic() - t0
        r = {'shape': shape, 'size_mib': size // MB, 'trial': number, 'seconds': round(took, 1),
             'window_s': round(window, 1), 'writes': writes, 'logical': logical,
             'efsd_write_bytes': proc_writes(c.procs.values()) - w0, 'device': d2 - d0, 'device_foreground': d1 - d0, 'idle_per_s': round(idle_bytes / DRAIN),
             'idle_last10': idle_tail, 'drain_last10': tail, 'store_growth': du(stores) - du0,
             'daemon_log_bytes': sum((c.dir / ('n%d.log' % i)).stat().st_size for i in (1, 2, 3)) - logs0}
        r['foreign_s'] = watch.end()
        r.update(census(out))
        if cost.exists():  # only a cost.py tree writes it
            f = [tuple(map(int, line.split())) for line in cost.read_text().split('\n') if line]
            ns = sorted(x for x, _ in f)
            r.update(fetches=len(f), fetch_ms_mean=round(sum(ns) / len(ns) / 1e6, 3),
                     fetch_ms_p50=round(ns[len(ns) // 2] / 1e6, 3), fetch_spans_mean=round(sum(n for _, n in f) / len(f), 2),
                     fetch_s_total=round(sum(ns) / 1e9, 2))
            cost.unlink()
        print(json.dumps(r), flush=True)
        return r['foreign_s']
    finally:
        c.stop_all()
        if out.exists():
            subprocess.run(['mv', str(out), str(c.dir / 'puts.txt')], check=True)
        for i in (1, 2, 3):  # the stores are bulk; logs and puts.txt stay
            subprocess.run(['rm', '-rf', str(c.dir / ('n%d' % i))], check=True)


def main(tree, work, shape, size_mib, seconds, trials):
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons
    k33_daemons.EFSD, k33_daemons.FUSE = tree / 'efsd', tree / 'efs-fuse'
    work.mkdir(parents=True, exist_ok=True)
    for number in range(1, trials + 1):
        for attempt in 'abc':  # a disturbed trial is redone; every attempt's line is kept
            calm = 0
            while calm < 10:
                calm = 0 if foreign(str(work.parent)) else calm + 1
                time.sleep(1)
            tag = '%s-%d-%d%s' % (shape, size_mib, number, attempt)
            if not trial(tree, work, shape, size_mib * MB, seconds, number, tag):
                break


if __name__ == '__main__':
    a = sys.argv[1:]
    main(Path(a[0]).resolve(), Path(a[1]).resolve(), a[2], int(a[3]), int(a[4]), int(a[5]))
