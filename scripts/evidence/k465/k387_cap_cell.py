#!/usr/bin/env python3
"""K387 cap cell, BY HAND (not a gate; from claude/hunt-k075-k048-7b1a9b; added: the connections each mount holds per member). ARM names the build (cap128 = EFS_SERVER_MAX_CONNS 128 in server_internal.h, stock = 4096); the load is identical.
K387 cap-128 cell (wave 1114 shape; rewritten Dec 19, the original driver was not found).
3 members on one host, cap 128 (compile constant, set in the scratch tree). 5 writer mounts x 4 writers, each
writer: open, 1 MiB write at 0, fsync, close, all at once. Then a fresh reader mount reads every file back and
compares bytes. Run from the tree root: python3 cap_cell.py ARM ROUND OUTDIR   (env: EFS_STORE_ROOT, TMPDIR set by caller)."""
import errno, json, os, re, subprocess, sys, threading, time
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
ops, lock = [], threading.Lock()


def sample_conns(c, mounts, samples, stop):
    """Every 0.5 s: established connections of each mount process to each member (ss)."""
    port = {str(p): n for n, p in c.ports.items()}
    while not stop.wait(0.5):
        out = subprocess.run(['ss', '-tnpH', 'state', 'established'], capture_output=True, text=True).stdout
        held = {}
        for line in out.splitlines():
            f = line.split()
            pid = re.search(r'pid=(\d+)', line)
            node = port.get(f[3].rsplit(':', 1)[1]) if len(f) > 4 else None
            if pid and node:
                held[int(pid[1]), node] = held.get((int(pid[1]), node), 0) + 1
        samples.append({(i, n): held.get((m.p.pid, n), 0) for i, m in enumerate(list(mounts)) for n in c.ports})


def expect(i, w):
    return bytes([65 + (i * WRITERS + w) % 26]) * SIZE


def writer(i, w, path):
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
    timed('fsync', lambda: os.fsync(fd[0]))
    timed('close', lambda: os.close(fd[0]))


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
    STAGGER = float(os.environ.get('CAP_STAGGER_S', '6'))
    mounts, threads, refused = [], [], []
    reader = None
    samples, stop = [], threading.Event()
    threading.Thread(target=sample_conns, args=(c, mounts, samples, stop), daemon=True).start()
    try:
        t0 = time.monotonic()
        for i in range(MOUNTS):
            try:
                m = Mount(c, NODES[i], f'w{i}-{ARM}-{ROUND}', env=env)   # up in about 0.1 s; trace spacing 6 s
            except AssertionError as e:  # at the cap a new mount cannot discover the cluster: record, keep the working mounts running
                refused.append(i)
                continue
            mounts.append(m)
            for w in range(WRITERS):
                t = threading.Thread(target=writer, args=(i, w, m.path / f'm{i}w{w}.dat'), daemon=True)
                threads.append(t)
                t.start()
            if i < MOUNTS - 1:
                time.sleep(STAGGER)
        for t in threads:
            t.join(300)
        wall = time.monotonic() - t0
        stop.set()
        keys = sorted({k for s in samples for k in s})
        most = {k: max(s.get(k, 0) for s in samples) for k in keys}
        last = samples[-1] if samples else {}
        reader_tries = 0
        while reader is None:  # the cap clears when the writers' idle connections drop
            try:
                reader = Mount(c, 3, f'rd-{ARM}-{ROUND}-{reader_tries}', env=env)
            except AssertionError:
                reader_tries += 1
                if reader_tries > 30:
                    raise
                time.sleep(2)
        bad = []
        exact = 0
        for i in [k for k in range(MOUNTS) if k not in refused]:
            for w in range(WRITERS):
                try:
                    got = (reader.path / f'm{i}w{w}.dat').read_bytes()
                except OSError as e:
                    got = errno.errorcode.get(e.errno, str(e.errno)).encode()
                if got == expect(i, w):
                    exact += 1
                else:
                    bad.append(f'm{i}w{w}:{len(got)}B')
        kinds = {}
        for m in mounts:
            for k in re.findall(r'I/O error \(efs_rc=(-?\d+)\)', m.text()):
                kinds['efs_rc=' + k] = kinds.get('efs_rc=' + k, 0) + 1
        errs = {}
        for o in ops:
            if o['rc'] != 'OK':
                key = f"{o['op']} {o['rc']}"
                errs[key] = errs.get(key, 0) + 1
        res = {'arm': ARM, 'round': ROUND, 'wall_s': round(wall, 2),
               'open_eio': errs.get('open EIO', 0), 'write_eio': errs.get('write EIO', 0),
               'fsync_eio': errs.get('fsync EIO', 0), 'close_eio': errs.get('close EIO', 0),
               'errors': errs, 'slowest_s': round(max(o['secs'] for o in ops), 3),
               'slowest_by_op': {op: round(max(o['secs'] for o in ops if o['op'] == op), 3)
                                 for op in ('open', 'write', 'fsync', 'close')},
               'readback_exact': exact, 'readback_total': (MOUNTS - len(refused)) * WRITERS, 'mounts_refused': len(refused), 'reader_refused': reader_tries, 'readback_bad': bad,
               'log_error_kinds': kinds,
               # per (mount, member): the most held during the load, and at the last writer's end
               'conns_max': {f'w{i}-n{n}': most[i, n] for i, n in keys},
               'conns_end': {f'w{i}-n{n}': last.get((i, n), 0) for i, n in keys},
               'conns_lost_to_none': sum(1 for k in keys if most[k] and not last.get(k, 0)),
               'failed_secs': sorted(round(o['secs'], 1) for o in ops if o['rc'] != 'OK'),
               # per call name: count, slowest, 99th percentile (nearest rank), calls over 1 s
               'by_call': {op: {'n': len(t), 'max': round(t[-1], 3), 'p99': round(t[(99 * len(t) + 99) // 100 - 1], 3),
                                'over1': sum(x > 1 for x in t)}
                           for op in ('open', 'write', 'fsync', 'close')
                           for t in [sorted(o['secs'] for o in ops if o['op'] == op)] if t},
               'ops': [(o['mount'], o['writer'], o['op'], o['rc'], round(o['wall'], 3), round(o['secs'], 3)) for o in ops],
               'slow': [(round(o['wall'], 3), o['op'], round(o['secs'], 3), o['mount'], o['writer']) for o in ops if o['secs'] > 1]}
        def cnt(files, pat):
            return sum(len(re.findall(pat, Path(f).read_text(errors='replace'))) for f in files)
        mlogs = [c.dir / f'n{n}.log' for n in (1, 2, 3)]
        res['member_accept_starved'] = cnt(mlogs, r'accept-starved')
        res['member_live_conns_max'] = max([int(x) for f in mlogs for x in re.findall(r'live_conns=(\d+)', Path(f).read_text(errors='replace'))] or [0])
        mt = [m.logp for m in mounts]
        res['mount_degraded_acks'] = cnt(mt, r'degraded acknowledgement')
        res['mount_marked_down'] = cnt(mt, r'marked down')
        res['mount_no_quorum'] = cnt(mt, r'NO_QUORUM|no quorum')
        res['mount_peers_live'] = cnt(mt, r'only \d+/3 peers live')
        # second read-back after every writer mount is gone (cap clear): tells a transient read() EIO from bytes that are not there
        for m in mounts + [reader]:
            m.close()
        mounts_done, reader = True, None
        time.sleep(10)
        late = Mount(c, 3, f'late-{ARM}-{ROUND}', env=env)
        failed_fsync = {(o['mount'], o['writer']) for o in ops if o['op'] == 'fsync' and o['rc'] != 'OK'}
        late_bad = []
        for i in [k for k in range(MOUNTS) if k not in refused]:
            for w in range(WRITERS):
                try:
                    got = (late.path / f'm{i}w{w}.dat').read_bytes()
                    why = None if got == expect(i, w) else f'{len(got)}B'
                except OSError as e:
                    why = errno.errorcode.get(e.errno, str(e.errno))
                if why:
                    late_bad.append((f'm{i}w{w}', why, 'fsync-failed' if (i, w) in failed_fsync else 'fsync-ok'))
        late.close()
        res['late_bad'] = late_bad
        res['late_bad_fsync_ok'] = [b for b in late_bad if b[2] == 'fsync-ok']
        res['failed_calls_wall'] = [(o['wall'], o['op'], o['rc'], o['mount'], o['writer']) for o in ops if o['rc'] != 'OK']
        (OUT / 'result.json').write_text(json.dumps(res, indent=1))
        print('CAP CELL', json.dumps({k: v for k, v in res.items() if k != 'ops'}))
        print('LATE', len(res['late_bad']), 'of which fsync-ok', len(res['late_bad_fsync_ok']), res['late_bad'][:6])
    finally:
        for m in ([] if locals().get('mounts_done') else mounts) + ([reader] if reader else []):
            try:
                m.close()
            except Exception as e:
                print('close failed', e)
        c.stop_all()


if __name__ == '__main__':
    main()
