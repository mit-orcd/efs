#!/usr/bin/env python3
"""K584: time of one efs_raft_disk_open without and with the write-back, on a generated log.

    start_cost.py --dir DIR --mb 16,1500,5800 [--runs 3] [--base f5568dc35f30] [--head HEAD]

Needs libefs.a (make libefs.a, or EFS_TEST_LIBEFS). DIR is on the drive to measure and needs twice the largest size;
its files are overwritten, never removed. Each log is valid, a quarter of it live (three rounds of entries cut by a
TRUNC record, a fourth kept), in 2 groups, 4 KiB commands, with a 512 KiB zero tail. Builds alternate within a round.
Before each start the copy is synced and, on Linux, dropped from the page cache (posix_fadvise, no root)."""
import argparse, os, struct, subprocess, sys, tempfile, time, zlib
from pathlib import Path

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
from sanitize_env import libefs  # noqa: E402

WRAP = r'''
#include <stddef.h>
#include <sys/types.h>
#include <unistd.h>
ssize_t t_pread(int,void*,size_t,off_t),t_pwrite(int,const void*,size_t,off_t);
int t_fdatasync(int),t_fsync(int),t_ftruncate(int,off_t);
#define pread t_pread
#define pwrite t_pwrite
#define fdatasync t_fdatasync
#define fsync t_fsync
#define ftruncate t_ftruncate
'''
DRIVER = r'''
#include <efs/raft_disk.h>
#include <stdio.h>
#include <time.h>
#include <unistd.h>
static double rd, wr, sy;
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }
#define TIMED(acc, type, call) do { double t0 = now(); type r = call; acc += now() - t0; return r; } while (0)
ssize_t t_pread(int f, void *p, size_t n, off_t o) { TIMED(rd, ssize_t, pread(f, p, n, o)); }
ssize_t t_pwrite(int f, const void *p, size_t n, off_t o) { TIMED(wr, ssize_t, pwrite(f, p, n, o)); }
int t_fdatasync(int f) { TIMED(sy, int, fdatasync(f)); }
int t_fsync(int f) { TIMED(sy, int, fsync(f)); }
int t_ftruncate(int f, off_t n) { TIMED(sy, int, ftruncate(f, n)); }
int main(int argc, char **argv) {
    double t0 = now();
    struct efs_raft_disk *d = argc == 2 ? efs_raft_disk_open(argv[1], EFS_RAFT_DISK_SYNC) : NULL;
    double all = now() - t0;
    if (!d) return 1;
    printf("open_s=%.3f read_s=%.3f write_s=%.3f sync_s=%.3f\n", all, rd, wr, sy);
    fflush(stdout);
    _exit(0);
}
'''


def build(tmp, name, rev):
    src = tmp / name
    src.mkdir()
    tar = subprocess.run(['git', '-C', str(root), 'archive', rev, 'include', 'src/raft', 'src/common'],
                         check=True, stdout=subprocess.PIPE).stdout
    subprocess.run(['tar', '-x', '-C', str(src)], input=tar, check=True)
    flags = ['-std=gnu11', '-D_GNU_SOURCE', '-O2', '-pthread', '-I' + str(src / 'include'),
             '-I' + str(src / 'src/raft'), '-I' + str(src / 'src/common')]
    objs = []
    for c in ('raft_log', 'raft_disk'):
        objs.append(str(src / (c + '.o')))
        subprocess.run(['cc'] + flags + ['-include', str(tmp / 'wrap.h'), '-c', str(src / 'src/raft' / (c + '.c')),
                                         '-o', objs[-1]], check=True)
    exe = str(src / 'open')
    subprocess.run(['cc'] + flags + [str(tmp / 'driver.c')] + objs + [libefs(), '-lm', '-o', exe], check=True)
    return exe


def generate(path, size):
    """Written once and reused: the name carries the size."""
    if path.exists():
        return
    cmd = bytes(range(256)) * 16
    per_group = max(1, size // 4 // (2 * (8 + 25 + len(cmd))))
    with open(path, 'wb', buffering=1 << 20) as f:
        def rec(body):
            f.write(struct.pack('>II', zlib.crc32(body), len(body)) + body)
        f.write(struct.pack('>II', 0x52464c31, 1))
        for round_ in range(4):
            for i in range(1, per_group + 1):
                for group in (0, 2):
                    rec(struct.pack('>BIQQI', 2, group, i, 1, len(cmd)) + cmd)
            if round_ < 3:
                for group in (0, 2):
                    rec(struct.pack('>BIQ', 3, group, 1))
        f.write(bytes(512 * 1024))


def fresh_copy(src, dst):
    with open(src, 'rb') as i, open(dst, 'wb') as o:
        while True:
            b = i.read(1 << 22)
            if not b:
                break
            o.write(b)
        o.flush()
        os.fsync(o.fileno())
        if hasattr(os, 'posix_fadvise'):
            os.posix_fadvise(o.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--dir', required=True)
    a.add_argument('--mb', required=True)
    a.add_argument('--runs', type=int, default=3)
    a.add_argument('--base', default='f5568dc35f30')
    a.add_argument('--head', default='HEAD')
    args = a.parse_args()
    top = Path(args.dir)
    cell = top / 'cell'
    cell.mkdir(parents=True, exist_ok=True)
    cache = 'dropped (fadvise)' if hasattr(os, 'posix_fadvise') else 'warm'
    with tempfile.TemporaryDirectory(dir=str(top)) as td:
        tmp = Path(td)
        (tmp / 'wrap.h').write_text(WRAP)
        (tmp / 'driver.c').write_text(DRIVER)
        builds = [('without', build(tmp, 'without', args.base)), ('with', build(tmp, 'with', args.head))]
        for mb in [int(x) for x in args.mb.split(',')]:
            log = top / ('log-%dmb' % mb)
            generate(log, mb * 1000000)
            for run in range(args.runs):
                for name, exe in builds:
                    fresh_copy(log, cell / 'raft.log')
                    t0 = time.time()
                    out = subprocess.run([exe, str(cell)], check=True, stdout=subprocess.PIPE, text=True).stdout
                    print('mb=%d run=%d build=%s cache=%s %s wall_s=%.3f' %
                          (mb, run, name, cache, out.strip(), time.time() - t0), flush=True)


if __name__ == '__main__':
    main()
