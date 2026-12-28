#!/usr/bin/env python3
"""K395+K387 cell: rate-controlled writers (waves every 15 s) over the cap, 30 fresh readers one after another, from the K387 cap cell, BY HAND (not a gate; copy of the Dec 19 driver with member/mount log counters added). ARM names the build (cap128 = EFS_SERVER_MAX_CONNS 128 in server_internal.h, stock = 4096); the load is identical.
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
    # rate-controlled: all 96 writers start one call set at the same instant every 15 s; a writer still busy skips that wave
    t0, k = float(os.environ['K395_T0']), 0
    while not stop.is_set():
        if time.time() > t0 + 15 * k + 1:
            k += 1
            continue
        if stop.wait(max(0, t0 + 15 * k - time.time())):
            return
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
    mlogs = [c.dir / f'n{n}.log' for n in (1, 2, 3)]
    def count(pat):
        return sum(len(re.findall(pat, f.read_text(errors='replace'))) for f in mlogs)
    mounts, threads, refused = [], [], []
    try:
        # the fixed file set, written and checked before any load
        seed = Mount(c, 1, f'seed-{ARM}-{ROUND}', env=env)
        for f in range(8):
            with open(seed.path / f'r{f}.dat', 'wb') as h:
                h.write(expect(f, 0)); h.flush(); os.fsync(h.fileno())
            assert (seed.path / f'r{f}.dat').read_bytes() == expect(f, 0)
        seed.close()
        for i in range(MOUNTS):   # every writer mount before any load, so each round has all 96 writers
            mounts.append(Mount(c, NODES[i], f'w{i}-{ARM}-{ROUND}', env=env))
        os.environ['K395_T0'] = str(time.time() + 1)
        for i, m in enumerate(mounts):
            p = FORK.Process(target=writer_proc, args=(i, m.path), daemon=True)
            threads.append(p)
            p.start()
        time.sleep(10)
        t_load = time.time()
        closes0, starved0, t0 = count(r'K395CLOSE'), count(r'accept-starved'), time.monotonic()
        readers = []
        for k in range(30):
            name, t1 = f'rd-{ARM}-{ROUND}-{k}', time.monotonic()
            r = {'k': k, 'node': 1 + k % 3, 'class': 'all', 'errs': [], 'first_good_s': None}
            try:
                m = Mount(c, 1 + k % 3, name, env=env)   # one attempt
            except AssertionError:
                r['class'] = 'refused'
            else:
                for f in range(8):
                    try:
                        got = (m.path / f'r{f}.dat').read_bytes()
                    except OSError as e:
                        r['errs'].append(errno.errorcode.get(e.errno, str(e.errno)))
                        continue
                    if got != expect(f, 0):
                        r['errs'].append(f'bytes{len(got)}')
                    elif r['first_good_s'] is None:
                        r['first_good_s'] = round(time.monotonic() - t1, 3)
                if r['errs']:
                    r['class'] = 'eio'
                m.close()
            t = (c.dir / f'{name}.log').read_text(errors='replace')
            r['dials'] = t.count('K395DIAL')
            r['reset'] = len(re.findall(r'K395DECL step=reply errno=104', t))
            r['declfail_other'] = len(re.findall(r'K395DECL', t)) - r['reset']
            r['marked'] = sorted(set(re.findall(r'K395MARK idx=(\d+)', t)))
            # seconds from a member's first failed dial in a row to its fourth (the mark), per member
            first, span = {}, {}
            for h, mi, sec, idx, streak in re.findall(r'T(\d\d):(\d\d):([\d.]+)Z K395FAIL idx=(\d+) streak=(\d+)', t):
                at = int(h) * 3600 + int(mi) * 60 + float(sec)
                if streak == '1':
                    first[idx] = at
                elif streak == '4' and idx in first and idx not in span:
                    span[idx] = round(at - first[idx], 3)
            r['first_to_4th_s'] = span
            readers.append(r)
        res = {'arm': ARM, 'round': ROUND, 'writer_mounts': len(mounts), 'writer_refused': len(refused), 'writer_procs_alive_at_end': sum(x.is_alive() for x in threads),
               'reader_phase_s': round(time.monotonic() - t0, 1), 'server_closes': count(r'K395CLOSE') - closes0, 'accept_starved': count(r'accept-starved') - starved0, 'readers': readers}
        time.sleep(max(0, t_load + 150 - time.time()))   # at least ten waves, however fast the readers were
        stop.set()
        for t in threads:
            t.join(600)
        done = [o for f in OUT.glob('ops-*.json') for o in json.loads(f.read_text())]
        res['writer_calls'] = len(done)
        res['writer_failed_calls'] = sum(o['rc'] != 'OK' for o in done)
        res['writer_procs_unfinished'] = sum(t.is_alive() for t in threads)
        failed, again = {}, []
        for o in done:
            if o['rc'] != 'OK':
                key = o['op'] + ' ' + o['rc']
                failed[key] = failed.get(key, 0) + 1
                if o['op'] in ('fsync', 'close'):   # time until the same mount completes such a call again
                    at = o['wall'] + o['secs']
                    later = [x['wall'] + x['secs'] - at for x in done if x['mount'] == o['mount'] and x['op'] in ('fsync', 'close') and x['rc'] == 'OK' and x['wall'] + x['secs'] > at]
                    again.append(round(min(later), 2) if later else None)
        res['failed_by_call'], res['works_again_s'] = failed, again
        for m in mounts:
            m.close()
        mounts.clear()
        time.sleep(10)
        late = Mount(c, 3, f'late-{ARM}-{ROUND}', env=env)
        bad = []
        for i in range(MOUNTS):
            for w in range(WRITERS):
                try:
                    if (late.path / f'm{i}w{w}.dat').read_bytes() != expect(i, w):
                        bad.append(f'm{i}w{w} bytes')
                except OSError as e:
                    bad.append(f'm{i}w{w} {errno.errorcode.get(e.errno, e.errno)}')
        late.close()
        res['late_bad'] = bad
        print('RD CELL', json.dumps(res), flush=True)
    finally:
        stop.set()
        for m in mounts:
            try:
                m.close()
            except Exception as e:
                print('close failed', e)
        c.stop_all()


if __name__ == '__main__':
    main()
