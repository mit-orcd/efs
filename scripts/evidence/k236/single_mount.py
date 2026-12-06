#!/usr/bin/env python3
"""K236 review W1 to W4: what ONE mount pays, with no second mount, on the tree this file is run in.

Three loopback members (tests/k33_daemons.py, TCP), one efs-fuse mount. Prints one JSON line with medians in
microseconds over N files (default 200), each file touched once per measure by a mount that never saw it (the files
are made, the mount is replaced, then measured), so no number comes from the kernel's or the mount's cache:
  stat        os.stat(path): lookup and attributes of a regular file
  open_close  os.open(path, O_RDONLY) and os.close()
  pread_1 to pread_5    4 KiB os.pread() at 0, the first to fifth data call on one descriptor
  pwrite_1 to pwrite_5  4 KiB os.pwrite() at 0, the same for a write
  open_write_close, open_read_close  open(), one 4 KiB call, close(), as one figure
  create_write_close    the same on a new file (O_CREAT | O_EXCL)
  new_Nx4k, new_1x1m    a NEW file: open(O_CREAT | O_EXCL), N pwrite() of 4 KiB one after another (or one of
              1 MiB), close(), as one figure; NAME_files_per_s is that loop's rate; new_then_stat is stat() after it;
              new_0 has no write; newtrunc_* opens with O_CREAT | O_TRUNC (shell redirect, cp, tar)
  idle_sends_per_s  send-family system calls of the efs-fuse process per second while it holds one file open and
              nothing calls into it (strace -f -c for 10 s): its requests to the members
Run the same file in a build of devel and of the branch, in turn, on one idle host; compare the medians with the
spread between repetitions. Usage: single_mount.py [files]"""
import json, os, re, statistics, subprocess, sys, tempfile, time
from pathlib import Path
root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k

N = int(sys.argv[1]) if len(sys.argv) > 1 else 200
BLOCK = b'd' * 4096


def timed(call, *args):
    start = time.perf_counter_ns()
    result = call(*args)
    return (time.perf_counter_ns() - start) / 1000, result


def main():
    work = Path(tempfile.mkdtemp(prefix='efs-k236-single-'))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    cluster = k.Cluster(work, 'c', (1, 2, 3), env)
    out = {}
    try:
        for node in (1, 2, 3):
            cluster.start(node, join=None if node == 1 else 1)
        cluster.wait_members([1, 2, 3], 3)
        maker = k.Mount(cluster, 1, 'maker')
        os.mkdir(maker.path / 'd')   # not the mount's root: a desktop's trash daemon looks up every new file there
        for i in range(N):
            with open(maker.path / 'd' / f'f{i}', 'wb') as f:
                f.write(BLOCK * 4)
        maker.close()
        mount = k.Mount(cluster, 1, 'one')
        paths = [mount.path / 'd' / f'f{i}' for i in range(N)]
        out['stat'] = statistics.median(timed(os.stat, p)[0] for p in paths)
        fds, took = [], []
        for p in paths:
            t, fd = timed(os.open, p, os.O_RDWR)
            t2, _ = timed(os.close, fd)
            took.append(t + t2)
        out['open_close'] = statistics.median(took)
        q = N // 4
        reads, writes = [[] for _ in range(5)], [[] for _ in range(5)]
        for p in paths[:q]:
            fd = os.open(p, os.O_RDONLY)
            for nth in range(5):
                reads[nth].append(timed(os.pread, fd, 4096, 0)[0])
            os.close(fd)
        for p in paths[q:2 * q]:
            fd = os.open(p, os.O_WRONLY)
            for nth in range(5):
                writes[nth].append(timed(os.pwrite, fd, BLOCK, 0)[0])
            os.close(fd)
        for nth in range(5):
            out[f'pread_{nth + 1}'] = statistics.median(reads[nth])
            out[f'pwrite_{nth + 1}'] = statistics.median(writes[nth])

        def cycle(path, flags, data):
            fd = os.open(path, flags, 0o644)
            os.pwrite(fd, BLOCK, 0) if data else os.pread(fd, 4096, 0)
            os.close(fd)
        out['open_write_close'] = statistics.median(timed(cycle, p, os.O_WRONLY, 1)[0] for p in paths[2 * q:3 * q])
        out['open_read_close'] = statistics.median(timed(cycle, p, os.O_RDONLY, 0)[0] for p in paths[3 * q:])
        out['create_write_close'] = statistics.median(
            timed(cycle, mount.path / 'd' / f'n{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 1)[0] for i in range(q))

        def new_file(path, count, block, how=os.O_EXCL):   # a NEW file: create, count writes one after another, close
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | how, 0o644)
            for nth in range(count):
                os.pwrite(fd, block, nth * len(block))
            os.close(fd)
        for name, count, block, how in (('new_0', 0, BLOCK, os.O_EXCL), ('new_1x4k', 1, BLOCK, os.O_EXCL),
                                        ('new_2x4k', 2, BLOCK, os.O_EXCL), ('new_3x4k', 3, BLOCK, os.O_EXCL),
                                        ('new_8x4k', 8, BLOCK, os.O_EXCL), ('new_1x1m', 1, BLOCK * 256, os.O_EXCL),
                                        ('newtrunc_1x4k', 1, BLOCK, os.O_TRUNC), ('newtrunc_3x4k', 3, BLOCK, os.O_TRUNC)):
            start = time.perf_counter_ns()
            took = [timed(new_file, mount.path / 'd' / f'{name}-{i}', count, block, how)[0] for i in range(q)]
            out[name] = statistics.median(took)
            out[name + '_files_per_s'] = q * 1e9 / (time.perf_counter_ns() - start)
            if count == 1 and block is BLOCK:
                out['new_then_stat'] = statistics.median(timed(os.stat, mount.path / 'd' / f'{name}-{i}')[0] for i in range(q))
        os.sync()
        held = os.open(paths[0], os.O_RDONLY)
        time.sleep(3)   # the mount's own work after the writes above ends first
        trace = subprocess.run(['timeout', '-s', 'INT', '10', 'strace', '-f', '-c', '-e',
                                'trace=sendto,sendmsg,sendmmsg,writev', '-p', str(mount.p.pid)],
                               capture_output=True, text=True)
        sends = sum(int(m[1]) for m in re.finditer(r'^\s*[\d.]+\s+[\d.]+\s+\d+\s+(\d+)\s+(?:\d+\s+)?(?:sendto|sendmsg|sendmmsg|writev)\s*$',
                                                   trace.stderr, re.M))
        out['idle_sends_per_s'] = sends / 10
        os.close(held)
    finally:
        cluster.stop_all()
    subprocess.run(['rm', '-rf', str(work)])
    print(json.dumps({key: round(val, 1) for key, val in out.items()}), flush=True)


main()
