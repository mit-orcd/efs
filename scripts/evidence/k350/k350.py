#!/usr/bin/env python3
"""K350: age one XFS directory and probe the first O_DIRECT write of new 68 KiB files.

  k350.py fill DIR COUNT          fallocate new 68 KiB files until DIR holds COUNT of them
  k350.py small DIR COUNT         fallocate new 4-28 KiB files until DIR holds COUNT of them
  k350.py delete DIR FRACTION SEED  unlink that random fraction of the aging files
  k350.py probe DIR COUNT         create + writev(64 KiB + 4 KiB) COUNT new files, print, unlink
  k350.py punch FILE FIRST LAST LEN  free LEN blocks at block 32*i+1 of FILE, i in [FIRST, LAST)
  k350.py empty DIR COUNT         create empty files whose inodes sit where the fill starts
  k350.py probeold DIR COUNT      as probe, first write of those files; truncates them again
  k350.py freesp                  summarize `xfs_db -c 'freesp -d -a N'` from stdin
"""
import ctypes, mmap, os, random, resource, subprocess, sys, time

KIB = 1024


def aging(d, prefix):
    return sorted(n for n in os.listdir(d) if n.startswith(prefix))


def make(d, prefix, count, size):
    have = aging(d, prefix)
    n = max((int(x.split('.')[1]) for x in have), default=-1) + 1
    rng = random.Random(n)
    for i in range(n, n + max(0, count - len(have))):
        fd = os.open(f'{d}/{prefix}.{i}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        os.posix_fallocate(fd, 0, size(rng))
        os.close(fd)


def delete(d, fraction, seed):
    names = aging(d, 'f') + aging(d, 's')
    for n in random.Random(seed).sample(names, int(len(names) * fraction)):
        os.unlink(f'{d}/{n}')


def punch(path, first, last, length):
    """Holes of `length` 4 KiB blocks, 32 blocks apart, each starting one block past an 8-block boundary."""
    fallocate = ctypes.CDLL(None, use_errno=True).fallocate
    fallocate.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_long, ctypes.c_long]
    base = int(subprocess.check_output(['xfs_bmap', '-v', path], text=True).split('\n')[2].split()[2].split('.')[0]) // 8
    fd = os.open(path, os.O_WRONLY)
    for i in range(first, last):
        # FALLOC_FL_PUNCH_HOLE | FALLOC_FL_KEEP_SIZE
        if fallocate(fd, 0x02 | 0x01, (32 * i + 1 - base % 8) * 4 * KIB, length * 4 * KIB):
            raise OSError(ctypes.get_errno(), 'punch')
    os.close(fd)


def probe(d, count, old=False):
    """new: create each file first. old: first write of an existing empty file e.N."""
    flags = os.O_WRONLY | os.O_DIRECT | (0 if old else os.O_CREAT | os.O_EXCL)
    name = 'e' if old else 'p'
    frag, page = mmap.mmap(-1, 64 * KIB), mmap.mmap(-1, 4 * KIB)
    wall, sys_us = [], []
    for i in range(count):
        fd = os.open(f'{d}/{name}.{i}', flags, 0o644)
        c0 = resource.getrusage(resource.RUSAGE_THREAD).ru_stime
        t0 = time.perf_counter_ns()
        n = os.writev(fd, [frag, page])
        t1 = time.perf_counter_ns()
        sys_us.append((resource.getrusage(resource.RUSAGE_THREAD).ru_stime - c0) * 1e6)
        os.close(fd)
        assert n == 68 * KIB, n
        wall.append((t1 - t0) / 1e3)
    ags = {}
    for i in range(0, count, max(1, count // 8)):
        out = subprocess.run(['xfs_bmap', '-v', f'{d}/{name}.{i}'], capture_output=True, text=True).stdout
        ag = out.split('\n')[2].split()[3]
        ags[ag] = ags.get(ag, 0) + 1
    for i in range(count):
        if old:
            os.truncate(f'{d}/e.{i}', 0)
        else:
            os.unlink(f'{d}/p.{i}')
    wall.sort()
    print(f'probe n={count} p50_us={wall[count // 2]:.0f} p95_us={wall[count * 95 // 100]:.0f} '
          f'max_us={wall[-1]:.0f} over_1ms={sum(w > 1000 for w in wall)} '
          f'mean_us={sum(wall) / count:.0f} mean_sys_us={sum(sys_us) / count:.0f} ags={ags}')


def freesp(lines, align=8, need=17):
    """Fine bins, plus extents long enough for the file (need) that cannot hold it aligned."""
    bins = [(1, 3), (4, 6), (7, 7), (8, 16), (17, 23), (24, 31), (32, 63), (64, 511), (512, 1 << 32)]
    count, total, unfit = [0] * len(bins), 0, 0
    for line in lines:
        f = line.split()
        if len(f) != 3 or not f[0].isdigit():
            continue
        start, length = int(f[1]), int(f[2])
        total += 1
        count[next(i for i, (lo, hi) in enumerate(bins) if lo <= length <= hi)] += 1
        if length >= need and (start + align - 1) // align * align + need > start + length:
            unfit += 1
    hist = ' '.join(f'{lo}-{hi if hi < 1 << 32 else ""}:{c}' for (lo, hi), c in zip(bins, count))
    print(f'freesp extents={total} unfit_ge17={unfit} {hist}')


if __name__ == '__main__':
    cmd, *a = sys.argv[1:]
    if cmd == 'fill':
        make(a[0], 'f', int(a[1]), lambda r: 68 * KIB)
    elif cmd == 'small':
        make(a[0], 's', int(a[1]), lambda r: r.randrange(1, 8) * 4 * KIB)
    elif cmd == 'delete':
        delete(a[0], float(a[1]), int(a[2]))
    elif cmd == 'probe':
        probe(a[0], int(a[1]))
    elif cmd == 'punch':
        punch(a[0], int(a[1]), int(a[2]), int(a[3]))
    elif cmd == 'empty':
        for i in range(int(a[1])):
            os.close(os.open(f'{a[0]}/e.{i}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
    elif cmd == 'probeold':
        probe(a[0], int(a[1]), old=True)
    elif cmd == 'freesp':
        freesp(sys.stdin)
