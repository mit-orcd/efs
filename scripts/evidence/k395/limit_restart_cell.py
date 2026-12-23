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


def expect(i, w):
    return bytes([65 + (i * WRITERS + w) % 26]) * SIZE


PERIOD = float(os.environ.get('K395_PERIOD_S', '0'))   # 0: free-running; else one call set per writer every PERIOD s


def writer(i, w, path):
    due = time.monotonic()
    while True:
        one(i, w, path)
        if stop.is_set():
            return
        if PERIOD:
            due = max(due + PERIOD, time.monotonic())   # a late set is not made up in a burst
            stop.wait(due - time.monotonic())
        else:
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
    mounts, procs = [], []
    port = str(c.ports[3])
    try:
        for i in range(MOUNTS):   # every mount before any load
            mounts.append(Mount(c, 1 + i % 3, f'w{i}-{ARM}-{ROUND}', env=env))
        for i, m in enumerate(mounts):
            p = FORK.Process(target=writer_proc, args=(i, m.path), daemon=True)
            procs.append(p)
            p.start()
        time.sleep(15)
        stop_at = time.time()
        c.stop(3)
        c.restart(3)
        up_at = time.time()
        samples = []   # (seconds since the member is back, connections to it per mount, by mount index)
        while time.time() < up_at + 90:
            per, _ = held(c)
            by_mount = {}
            for pid, d in per.items():
                cmd = (Path('/proc') / str(pid) / 'cmdline').read_bytes()
                m_ = re.search(rb'/w(\d+)-', cmd)
                if m_:
                    by_mount[int(m_.group(1))] = d.get(port, 0)
            samples.append((round(time.time() - up_at, 2), [by_mount.get(i, 0) for i in range(MOUNTS)]))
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
              'two_of_three_writes_after_member_back_per_mount': deg, 'all_degraded_lines_per_mount': total,
              'seconds_of_90_without_a_connection_to_it_per_mount': none_s,
              'seconds_from_member_back_to_first_connection_per_mount': [next((t for t, v in samples if v[i] > 0), None) for i in range(MOUNTS)],
              'connections_to_it_median_and_max_per_mount': [[sorted(v[i] for _, v in samples)[len(samples) // 2], max(v[i] for _, v in samples)] for i in range(MOUNTS)],
              'connections_to_it_at_end_per_mount': samples[-1][1],
              'period_s': PERIOD, 'call_sets_started_in_90s_after_member_back': sum(o['op'] == 'open' and up_at <= o['wall'] < up_at + 90 for o in done),
              'writer_calls': len(done), 'writer_failed_calls': sum(o['rc'] != 'OK' for o in done),
              'writer_eio_calls': sum(o['rc'] == 'EIO' for o in done),
              'log_capped_degraded_lines_suppressed': sum(int(n) for i in range(MOUNTS) for n in re.findall(r'(\d+) more degraded acknowledgements', (c.dir / f'w{i}-{ARM}-{ROUND}.log').read_text(errors='replace')))}), flush=True)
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
