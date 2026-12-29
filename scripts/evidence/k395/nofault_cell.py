#!/usr/bin/env python3
"""K395 restart cell with equal loads: all 12 mounts first, 96 writers in waves every 15 s (fixed rate), the group 0 leader restarted at t0+40.5 s, from the K387 cap cell, BY HAND (not a gate; copy of the Dec 19 driver with member/mount log counters added). ARM names the build (cap128 = EFS_SERVER_MAX_CONNS 128 in server_internal.h, stock = 4096); the load is identical.
K387 cap-128 cell (wave 1114 shape; rewritten Dec 19, the original driver was not found).
3 members on one host, cap 128 (compile constant, set in the scratch tree). 5 writer mounts x 4 writers, each
writer: open, 1 MiB write at 0, fsync, close, all at once. Then a fresh reader mount reads every file back and
compares bytes. Run from the tree root: python3 cap_cell.py ARM ROUND OUTDIR   (env: EFS_STORE_ROOT, TMPDIR set by caller)."""
import errno, json, multiprocessing, os, re, sys, threading, time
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
    # fixed rate: all 96 writers start one iteration at the same instant every 15 s; a writer still busy skips that wave
    t0, end = float(os.environ['K395_T0']), float(os.environ['K395_END'])
    k = 0
    while t0 + 15 * k < end:
        if time.time() > t0 + 15 * k + 1:
            k += 1
            continue
        time.sleep(max(0, t0 + 15 * k - time.time()))
        one(i, w, path)
        k += 1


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
    mounts, procs = [], []
    led = c.leader_placement(2)
    restarted = next(i for i in (1, 2, 3) if c.node_id(i) == led[0])
    try:
        for i in range(MOUNTS):   # every mount before any load, so all 96 writers exist
            mounts.append(Mount(c, NODES[i], f'w{i}-{ARM}-{ROUND}', env=env))
        t0 = time.time()
        os.environ['K395_T0'], os.environ['K395_END'] = str(t0 + 10), str(t0 + 190)   # waves at +10, 25, 40 ... 115
        for i, m in enumerate(mounts):
            p = FORK.Process(target=writer_proc, args=(i, m.path), daemon=True)
            procs.append(p)
            p.start()
        alive = sum(p.is_alive() for p in procs)   # no fault at all
        stop_at = up_at = 0
        for p in procs:
            p.join(600)
        unfinished = sum(p.is_alive() for p in procs)
        done = [dict(o, mount=o['mount']) for f in OUT.glob('ops-*.json') for o in json.loads(f.read_text())]
        for m in mounts:
            m.close()
        mounts_done = True
        time.sleep(10)
        late = Mount(c, 3, f'late-{ARM}-{ROUND}', env=env)
        bad = []
        for i in range(MOUNTS):
            for w in range(WRITERS):
                try:
                    got = (late.path / f'm{i}w{w}.dat').read_bytes()
                    if got != expect(i, w):
                        bad.append((f'm{i}w{w}', f'{len(got)}B'))
                except OSError as e:
                    bad.append((f'm{i}w{w}', errno.errorcode.get(e.errno, str(e.errno))))
        late.close()
        (OUT / 'ops.json').write_text(json.dumps(done))
        txt = [(c.dir / f'n{n}.log').read_text(errors='replace') for n in (1, 2, 3)]
        print('NF COUNT', ARM, {k: sum(t.count(k) for t in txt) for k in ('leadership handed to member', 'accept-starved', 'became leader')},
              'failed calls', sum(o['rc'] != 'OK' for o in done), flush=True)
        print('RS CELL', json.dumps({'arm': ARM, 'round': ROUND, 't0': t0, 'stop_at': stop_at, 'up_at': up_at, 'restarted': restarted,
              'writer_procs_alive_at_restart': alive, 'unfinished': unfinished, 'calls': len(done), 'late_bad': bad}), flush=True)
    finally:
        for p in procs:
            if p.is_alive():
                p.kill()
        for m in ([] if locals().get('mounts_done') else mounts):
            try:
                m.close()
            except Exception as e:
                print('close failed', e)
        c.stop_all()


if __name__ == '__main__':
    main()
