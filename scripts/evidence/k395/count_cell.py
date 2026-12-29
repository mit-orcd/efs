#!/usr/bin/env python3
"""K395 count cell: mounts of 8 writers added one at a time until one is refused; connections held. From the reader cell (fresh readers one after another while the writers keep the cap), from the K387 cap cell, BY HAND (not a gate; copy of the Dec 19 driver with member/mount log counters added). ARM names the build (cap128 = EFS_SERVER_MAX_CONNS 128 in server_internal.h, stock = 4096); the load is identical.
K387 cap-128 cell (wave 1114 shape; rewritten Dec 19, the original driver was not found).
3 members on one host, cap 128 (compile constant, set in the scratch tree). 5 writer mounts x 4 writers, each
writer: open, 1 MiB write at 0, fsync, close, all at once. Then a fresh reader mount reads every file back and
compares bytes. Run from the tree root: python3 cap_cell.py ARM ROUND OUTDIR   (env: EFS_STORE_ROOT, TMPDIR set by caller)."""
import errno, json, multiprocessing, os, re, subprocess, sys, threading, time
from pathlib import Path
sys.path.insert(0, 'tests')
from k33_daemons import Cluster, Mount, fuse_ok

if not fuse_ok():
    print('CAP CELL: NOTRUN (FUSE unavailable)')
    raise SystemExit(2)
ARM, ROUND, OUT = sys.argv[1], int(sys.argv[2]), Path(sys.argv[3])
OUT.mkdir(parents=True, exist_ok=True)
MOUNTS, WRITERS, SIZE = int(os.environ.get('K387_MOUNTS', '5')), int(os.environ.get('K387_WRITERS', '4')), 1 << 20
NODES = [(1, 2, 3, 1, 2)[i] if i < 5 else 1 + i % 3 for i in range(MOUNTS)]
base = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
FORK = multiprocessing.get_context('fork')
ops, lock, stop = [], threading.Lock(), FORK.Event()


def expect(i, w):
    return bytes([65 + (i * WRITERS + w) % 26]) * SIZE


def writer(i, w, path):
    while True:
        one(i, w, path)
        if stop.is_set():
            return
        time.sleep(0.2)


def one(i, w, path):
    fd = [None]

    def timed(op, fn):
        t0, w0 = time.monotonic(), time.time()
        try:
            fn()
            rc = 'OK'
        except OSError as e:
            rc = errno.errorcode.get(e.errno, str(e.errno))
        with lock:
            ops.append({'mount': i, 'writer': w, 'op': op, 'secs': time.monotonic() - t0, 'rc': rc, 'wall': w0})
        return rc

    def do_open():
        fd[0] = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o644)
    if timed('open', do_open) != 'OK':
        return

    def do_write():
        if os.pwrite(fd[0], expect(i, w), 0) != SIZE:
            raise OSError(errno.EIO, 'short write')
    timed('write', do_write)
    timed('stat', lambda: os.stat(path))
    timed('fsync', lambda: os.fsync(fd[0]))
    timed('close', lambda: os.close(fd[0]))


def writer_proc(i, path):
    # its own process: the parent must hold no fd on a mount, or every Popen of its (a new mount) waits in FUSE FLUSH
    t = [threading.Thread(target=writer, args=(i, w, path / f'm{i}w{w}.dat')) for w in range(WRITERS)]
    for x in t:
        x.start()
    for x in t:
        x.join()
    (OUT / f'ops-{i}.json').write_text(json.dumps(ops))


def held(c):
    """established TCP connections now: per mount (pid) and peer port, and per server port all peers."""
    mine = {}
    for d in Path('/proc').iterdir():
        if not d.name.isdigit():
            continue
        try:
            a = (d / 'cmdline').read_bytes().split(b'\0')
        except OSError:
            continue
        if a and a[0].endswith(b'efs-fuse') and re.search(rb'/w\d+-%s-%d\x00' % (ARM.encode(), ROUND), b'\x00'.join(a)):
            mine[int(d.name)] = d.name
    per, srv = {}, {}
    pids = {}
    for n in (1, 2, 3):
        pass
    for line in subprocess.run(['ss', '-tnpH', 'state', 'established'], capture_output=True, text=True).stdout.splitlines():
        f = line.split()
        lport, pport = f[2].rsplit(':', 1)[1], f[3].rsplit(':', 1)[1]
        m = re.search(r'pid=(\d+)', line)
        if m and int(m.group(1)) in mine:
            per.setdefault(int(m.group(1)), {}).setdefault(pport, 0)
            per[int(m.group(1))][pport] += 1
        pids.setdefault(lport, 0)
        pids[lport] += 1
    ports = sorted({p for v in per.values() for p in v})
    return per, {p: pids.get(p, 0) for p in ports}


def main():
    env = dict(base)
    (OUT / 'c').mkdir(parents=True, exist_ok=True)
    c = Cluster(OUT / 'c', f'k387cap-{ARM}-{ROUND}', [1, 2, 3], env)
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for n in (1, 2, 3):
        c.wait_log(n, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    mounts, procs, rows = [], [], []
    try:
        for i in range(40):
            try:
                m = Mount(c, 1 + i % 3, f'w{i}-{ARM}-{ROUND}', env=env)   # one attempt
            except AssertionError:
                rows.append({'refused_mount_number': i + 1})
                break
            mounts.append(m)
            p = FORK.Process(target=writer_proc, args=(i, m.path), daemon=True)
            procs.append(p)
            p.start()
            time.sleep(8)
            per, srv = held(c)
            v = sorted(n for d in per.values() for n in d.values())
            rows.append({'mounts': i + 1, 'mounts_seen': len(per), 'per_mount_member_min_med_max': [v[0], v[len(v) // 2], v[-1]] if v else None,
                         'server_port_established': srv})
            print('CNT ROW', json.dumps(rows[-1]), flush=True)
        print('CNT CELL', json.dumps({'arm': ARM, 'round': ROUND, 'mounts_in': len(mounts), 'rows': rows}), flush=True)
    finally:
        stop.set()
        for t in procs:
            t.join(300)
        for m in mounts:
            try:
                m.close()
            except Exception as e:
                print('close failed', e)
        c.stop_all()


if __name__ == '__main__':
    main()
