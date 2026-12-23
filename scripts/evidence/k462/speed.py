#!/usr/bin/env python3
"""K462 speed: devel beside the branch, three members and the mount on one host, 4 and 14 drives per member,
alternating, five pairs. Per cell: create+write 10,000 files of 4 KiB in one directory and read them (16 threads),
write and read one 4 GiB file, 8,000 random 128 KiB reads of it (8 threads); bytes read and written per drive
from /proc/diskstats. Old store: files devel wrote, first read by devel and by the branch after a restart.
Args: BINDIR (base/ head/) RUN IP. Stores are /data1/01..NN/RUN, removed per cell (this script's own only)."""
import json
import os
import random
import shutil
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

BIN, RUN, IP = sys.argv[1:]
MNT, LOG = '/tmp/efs/mounts/' + RUN, '/tmp/efs/logs/' + RUN
SEED = IP + ':31707'
ROUNDS, SMALL, LARGE, RAND = 5, 10000, 4 << 30, 8000
ARMS, DRIVES = ('base', 'head'), (4, 14)
HUNDRED = os.environ.get('K462_ONLY') == 'hundred'      # ten more pairs of the 100-file write alone, 14 drives
if HUNDRED:
    ROUNDS, DRIVES = 10, (14,)
os.makedirs(MNT, exist_ok=True)
os.makedirs(LOG, exist_ok=True)
DEV = {d: os.path.basename(os.path.realpath(subprocess.check_output(
    ['findmnt', '-no', 'SOURCE', '/data1/%02d' % d], text=True).strip())) for d in range(1, max(DRIVES) + 1)}


def stores(tag, n, member):
    return ['/data1/%02d/%s/%s-m%d' % (d, RUN, tag, member) for d in range(1, n + 1)]


def diskstats():
    rows = {l.split()[2]: l.split() for l in open('/proc/diskstats')}
    return {d: (int(rows[n][5]) * 512, int(rows[n][9]) * 512) for d, n in DEV.items()}


class Cluster:
    def __init__(self, arm, tag, n):
        self.arm, self.tag, self.n, self.procs, self.fuse = arm, tag, n, [], None

    def start(self):
        for m in (1, 2, 3):
            dirs = stores(self.tag, self.n, m)
            for d in dirs:
                os.makedirs(d, exist_ok=True)
            where = [SEED] if m == 1 else ['--join', SEED, '--listen', '%s:%d' % (IP, 31706 + m)]
            log = open('%s/%s-%s-m%d.log' % (LOG, self.tag, self.arm, m), 'a')
            self.procs.append(subprocess.Popen(
                [BIN + '/' + self.arm + '/efsd', *where, ','.join(dirs), '--writers', '2',
                 '--discovery-port', '0', '--quota', '200G'], stdout=log, stderr=subprocess.STDOUT))
            time.sleep(4)
        assert all(p.poll() is None for p in self.procs), 'a member ended at start'

    def mount(self):
        end = time.time() + 90
        while True:
            log = open('%s/%s-%s-fuse.log' % (LOG, self.tag, self.arm), 'a')
            self.fuse = subprocess.Popen([BIN + '/' + self.arm + '/efs-fuse', SEED, MNT, '-f',
                                          '-ofsname=none,subtype=efs-fuse'], stdout=log, stderr=subprocess.STDOUT)
            while not os.path.ismount(MNT) and self.fuse.poll() is None and time.time() < end:
                time.sleep(0.2)
            if os.path.ismount(MNT):
                return
            assert time.time() < end, 'mount failed'
            time.sleep(2)

    def unmount(self):
        subprocess.run(['fusermount3', '-u', MNT], check=True)
        self.fuse.wait(timeout=120)

    def stop(self):
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            p.wait(timeout=120)
        self.procs = []

    def remove(self):
        for m in (1, 2, 3):
            for d in stores(self.tag, self.n, m):
                shutil.rmtree(d)


def timed(row, name, work, amount):
    a, t = diskstats(), time.monotonic()
    work()
    seconds = time.monotonic() - t
    time.sleep(1)
    b = diskstats()
    row[name] = amount / seconds
    row[name + ':read'] = [b[d][0] - a[d][0] for d in DEV]
    row[name + ':written'] = [b[d][1] - a[d][1] for d in DEV]


def fragments(tag, n):
    """Fragment files per drive, the three members added up."""
    got = [0] * n
    for m in (1, 2, 3):
        for i, d in enumerate(stores(tag, n, m)):
            got[i] += sum(name.count('.') == 2 and name.replace('.', '').isdigit()
                          for _, _, names in os.walk(d + '/data/exports') for name in names)
    return got


def write_hundred():
    os.mkdir(MNT + '/hundred')
    for i in range(100):      # one worker, as in the first finding (wave 1469)
        with open('%s/hundred/f%03d' % (MNT, i), 'xb') as f:
            f.write(b'x' * 4096)


def parallel(fn, items, threads):
    with ThreadPoolExecutor(threads) as pool:
        list(pool.map(fn, items))


def write_small():
    os.mkdir(MNT + '/small')

    def one(i):
        with open('%s/small/f%05d' % (MNT, i), 'xb') as f:
            f.write(b'%05d' % i + b'x' * 4091)
    parallel(one, range(SMALL), 16)


def read_small():
    def one(i):
        with open('%s/small/f%05d' % (MNT, i), 'rb') as f:
            data = f.read()
        assert len(data) == 4096 and data[:5] == b'%05d' % i, i
    parallel(one, range(SMALL), 16)


def write_large():
    with open(MNT + '/large', 'xb', buffering=0) as f:
        for i in range(LARGE >> 20):
            assert f.write(i.to_bytes(4, 'little') * (1 << 18)) == 1 << 20
        os.fsync(f.fileno())


def read_large():
    with open(MNT + '/large', 'rb', buffering=0) as f:
        total = 0
        while True:
            data = f.read(1 << 20)
            if not data:
                break
            total += len(data)
    assert total == LARGE


def read_random():
    fd = os.open(MNT + '/large', os.O_RDONLY)
    rng = random.Random(462)
    offsets = [rng.randrange(LARGE >> 17) << 17 for _ in range(RAND)]

    def one(off):
        data = os.pread(fd, 1 << 17, off)
        assert len(data) == 1 << 17 and data[:4] == (off >> 20).to_bytes(4, 'little'), off
    parallel(one, offsets, 8)
    os.close(fd)


def cell(arm, n, r):
    c = Cluster(arm, 'n%d-r%d-%s' % (n, r, arm), n)
    row = {'arm': arm, 'drives': n, 'round': r}
    c.start()
    c.mount()
    timed(row, 'hundred-write', write_hundred, 100 * 4096 / (1 << 30))     # GiB/s
    c.unmount()
    c.fuse = None
    got = fragments(c.tag, n)
    row['hundred-drives-used'] = sum(x > 0 for x in got)
    row['hundred:fragments'] = got
    if HUNDRED:
        c.stop()
        c.remove()
        return row
    for name, work, amount, remount in (('small-write', write_small, SMALL, False), ('small-read', read_small, SMALL, True),
                                        ('large-write', write_large, LARGE / 1e6, False),
                                        ('large-read', read_large, LARGE / 1e6, True),
                                        ('random-read', read_random, RAND, True)):
        if remount and c.fuse:
            c.unmount()
            c.fuse = None
        if not c.fuse:
            c.mount()
        timed(row, name, work, amount)
    c.unmount()
    c.stop()
    c.remove()
    return row


def old_store(n, r):
    """devel writes; a restart, devel's first read; a restart, the branch's first read (order alternates)."""
    tag = 'n%d-r%d-old' % (n, r)
    c = Cluster('base', tag, n)
    c.start()
    c.mount()
    write_small()
    write_large()
    c.unmount()
    c.stop()
    out = []
    for arm in ARMS if r % 2 else ARMS[::-1]:
        c.arm = arm
        c.start()
        row = {'arm': arm, 'drives': n, 'round': r}
        for name, work, amount in (('old-small-read', read_small, SMALL), ('old-large-read', read_large, LARGE / 1e6),
                                   ('old-random-read', read_random, RAND)):
            c.mount()
            timed(row, name, work, amount)
            c.unmount()
        c.stop()
        out.append(row)
    c.remove()
    return out


rows = []
with open(LOG + ('/hundred.jsonl' if HUNDRED else '/rows.jsonl'), 'a') as out:
    for n in DRIVES:
        for r in range(1, ROUNDS + 1):
            got = [cell(arm, n, r) for arm in (ARMS if r % 2 else ARMS[::-1])] + ([] if HUNDRED else old_store(n, r))
            for row in got:
                out.write(json.dumps(row) + '\n')
                out.flush()
                print(' '.join('%s=%s' % (k, float('%.3g' % v) if isinstance(v, float) else v)
                               for k, v in row.items() if not k.endswith((':read', ':written'))), flush=True)
                if 'hundred:fragments' in row:
                    print('  hundred fragments per drive:', row['hundred:fragments'], flush=True)
            rows += got
print('UNITS GiB/s for hundred-write, files/s for small-* (one directory of 10,000 files), MB/s for large-*, reads/s for random-read; median (min..max)')
for n in DRIVES:
    for name in [k for k in dict.fromkeys(k for row in rows for k in row) if k not in ('arm', 'drives', 'round') and ':' not in k]:
        line = '%2d drives %-16s' % (n, name)
        for arm in ARMS:
            v = [row[name] for row in rows if row['drives'] == n and row['arm'] == arm and name in row]
            line += '  %s %.3g (%.3g..%.3g)' % (arm, statistics.median(v), min(v), max(v))
            if name == 'hundred-drives-used':
                continue
            way = 'written' if 'write' in name else 'read'
            per = [sum(row[name + ':' + way][d] for row in rows if row['drives'] == n and row['arm'] == arm and name in row) / len(v)
                   for d in range(n)]
            line += ' MB/drive %s' % '/'.join('%.0f' % (x / 1e6) for x in per)
        print(line)
print('DONE')
