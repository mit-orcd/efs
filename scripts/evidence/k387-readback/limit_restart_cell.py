#!/usr/bin/env python3
"""K395 restart-at-the-limit cell: 12 busy mounts, member 3 restarted; writes on two members and connections per mount. From the reader cell (fresh readers one after another while the writers keep the cap), from the K387 cap cell, BY HAND (not a gate; copy of the Dec 19 driver with member/mount log counters added). ARM names the build (cap128 = EFS_SERVER_MAX_CONNS 128 in server_internal.h, stock = 4096); the load is identical.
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


def expect(i, w, r):   # read-back: each round's bytes differ, so the previous round's content can be told from this one's
    b = f'm{i:02}w{w}r{r:08}.'.encode()
    return (b * (SIZE // len(b) + 1))[:SIZE]


readbacks = []
BREAK = os.environ.get('K387_READBACK_BREAK') == '1'   # proof arm: expectation off by one byte must read OTHER


def read_class(name, i, w, r):
    """the file read whole through another mount: EQUAL (round r), OLD (round r - 1), EMPTY, SHORT-NEW / SHORT-OLD
    (a proper prefix of either), OTHER, or READERR with errno and seconds."""
    t0 = time.monotonic()
    try:
        with open(name, 'rb', buffering=0) as f:
            data = f.readall()
    except OSError as e:
        return {'class': 'READERR', 'errno': errno.errorcode.get(e.errno, str(e.errno)), 'secs': time.monotonic() - t0}
    want = [bytearray(expect(i, w, r)), bytearray(expect(i, w, r - 1)) if r else bytearray()]
    if BREAK:
        for x in want:
            if x:
                x[5000] ^= 1
    if data == want[0]:
        return {'class': 'EQUAL'}
    if r and data == want[1]:
        return {'class': 'OLD'}
    if not data:
        return {'class': 'EMPTY'}
    for x, name_ in zip(want, ('SHORT-NEW', 'SHORT-OLD')):
        if len(data) < len(x) and data == x[:len(data)]:
            return {'class': name_, 'size': len(data)}
    bad = [k for k in range(min(len(data), SIZE)) if data[k] != want[0][k]]
    first = bad[0] if bad else min(len(data), SIZE)
    return {'class': 'OTHER', 'size': len(data), 'first_diff': first, 'differing_bytes': len(bad) + abs(SIZE - len(data)),
            'head': data[first:first + 16].hex()}


def readback(i, w, peer, r, rcs):
    """one round's record. A read errno is retried once after 5 s; another result that is not EQUAL is read once more
    after the writer's 0.2 s gap. The next round's record is the read after the next successful fsync."""
    t0 = time.monotonic()
    got = read_class(peer / f'm{i}w{w}.dat', i, w, r)
    rec = {'mount': i, 'writer': w, 'round': r, 'read_mount': (i + 1) % MOUNTS, 'wall': time.time(), 'rcs': rcs, **got}
    if got['class'] == 'READERR':
        time.sleep(5)
        rec['again'] = read_class(peer / f'm{i}w{w}.dat', i, w, r)
    time.sleep(max(0, 0.2 - (time.monotonic() - t0)))
    if got['class'] not in ('EQUAL', 'READERR'):
        rec['again'] = read_class(peer / f'm{i}w{w}.dat', i, w, r)
    with lock:
        readbacks.append(rec)


def writer(i, w, path, peer):
    r = 0
    while True:
        rcs = one(i, w, path, r)
        if rcs is None:
            time.sleep(0.2)
        else:
            readback(i, w, peer, r, rcs)
            r += 1
        if stop.is_set():
            return


def one(i, w, path, r):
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

    data = expect(i, w, r)

    def do_write():
        if os.pwrite(fd[0], data, 0) != SIZE:
            raise OSError(errno.EIO, 'short write')
    rcs = {'write': timed('write', do_write)}
    timed('stat', lambda: os.stat(path))
    rcs['fsync'] = timed('fsync', lambda: os.fsync(fd[0]))
    rcs['close'] = timed('close', lambda: os.close(fd[0]))
    return rcs


def writer_proc(i, path, peer):
    # its own process: the parent must hold no fd on a mount, or every Popen of its (a new mount) waits in FUSE FLUSH
    t = [threading.Thread(target=writer, args=(i, w, path / f'm{i}w{w}.dat', peer)) for w in range(WRITERS)]
    for x in t:
        x.start()
    for x in t:
        x.join()
    (OUT / f'ops-{i}.json').write_text(json.dumps(ops))
    (OUT / f'rb-{i}.json').write_text(json.dumps(readbacks))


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
    mounts, procs = [], []
    port = str(c.ports[3])
    try:
        for i in range(MOUNTS):   # every mount before any load
            mounts.append(Mount(c, 1 + i % 3, f'w{i}-{ARM}-{ROUND}', env=env))
        for i, m in enumerate(mounts):
            p = FORK.Process(target=writer_proc, args=(i, m.path, mounts[(i + 1) % MOUNTS].path), daemon=True)   # read back on the next mount (another member)
            procs.append(p)
            p.start()
        time.sleep(15)

        def per_mount():   # connections to the restarted member, by mount index
            got = {}
            for pid, d in held(c)[0].items():
                m_ = re.search(rb'/w(\d+)-', (Path('/proc') / str(pid) / 'cmdline').read_bytes())
                if m_:
                    got[int(m_.group(1))] = d.get(port, 0)
            return [got.get(i, 0) for i in range(MOUNTS)]
        before = per_mount()
        stop_at = time.time()
        c.stop(3)
        c.restart(3)
        up_at = time.time()
        samples = []   # (seconds since the member is back, connections to it per mount, by mount index)
        while time.time() < up_at + 90:
            samples.append((round(time.time() - up_at, 2), per_mount()))
            time.sleep(0.5)
        (OUT / 'samples.json').write_text(json.dumps(samples))
        stop.set()
        for p in procs:
            p.join(300)
        cut = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(up_at)) + '.%03dZ' % int(up_at % 1 * 1000)
        deg, total, none_s = [], [], []
        for i in range(MOUNTS):
            t = (c.dir / f'w{i}-{ARM}-{ROUND}.log').read_text(errors='replace')
            d = [x[:24] for x in t.split('\n') if 'degraded acknowledgement, fragment' in x]
            total.append(len(d))
            deg.append(sum(x >= cut for x in d))
            none_s.append(round(sum(1 for _, v in samples if v[i] == 0) * (90 / len(samples)), 1))
        done = [o for f in OUT.glob('ops-*.json') for o in json.loads(f.read_text())]
        print('RL CELL', json.dumps({'arm': ARM, 'round': ROUND, 'member_down_s': round(up_at - stop_at, 1),
              'connections_to_it_before_per_mount': before, 'connections_to_it_at_end_per_mount': samples[-1][1],
              'two_of_three_writes_after_member_back_per_mount': deg, 'all_degraded_lines_per_mount': total,
              'seconds_of_90_without_a_connection_to_it_per_mount': none_s,
              'seconds_from_member_back_to_first_connection_per_mount': [next((t for t, v in samples if v[i] > 0), None) for i in range(MOUNTS)],
              'writer_calls': len(done), 'writer_failed_calls': sum(o['rc'] != 'OK' for o in done)}), flush=True)
        rb = [x for f in OUT.glob('rb-*.json') for x in json.loads(f.read_text())]
        print('RB TOTALS', json.dumps({'files_compared': len(rb), **{k: sum(x['class'] == k for x in rb) for k in ('EQUAL', 'OLD', 'EMPTY', 'SHORT-NEW', 'SHORT-OLD', 'OTHER', 'READERR')},
              'not_equal_after_all_calls_ok': sum(x['class'] != 'EQUAL' and set(x['rcs'].values()) == {'OK'} for x in rb)}), flush=True)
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
