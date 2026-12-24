#!/usr/bin/env python3
"""K527 under a crowded upload stream, two mounts. usage: k527_cell.py TREE SECONDS
Each cycle, a new SIZE (1 MiB) file that mount A holds alone: A pwrite()s X_k over [4096, 8192) once, then rewrites
[8192, SIZE) in a loop (never [4096, 8192) again). After WARM s mount B opens it, pwrite()s Z_k over [4096, 8192),
fsync()s and close()s, while A still rewrites and reads.
HOLD=1: the member holds the REPORT of X until B has had 2 s (K501's alone arm, EFS_FAULT_REPORT_PAUSE_FILE). A stops, fsync()s, close()s. A fresh mount must read Z_k: X_k is A's
older byte over B's later one. One round is one set of mounts."""
import os, sys, time, threading, re, tempfile, shutil, json
tree, seconds = sys.argv[1], float(sys.argv[2])
sys.path.insert(0, tree + '/tests')
import k33_daemons as k

CHUNK, AT, N = 128 * 1024, 4096, 4096
SIZE = int(os.environ.get('SIZE', 1024 * 1024))
WARM = float(os.environ.get('WARM', '180'))
PROBES, GAP = int(os.environ.get('PROBES', 8)), float(os.environ.get('GAP', 6))


def call(out, name, fn):
    t = time.monotonic()
    try:
        r = fn()
    except OSError as e:
        out.append((name, e.errno, round(time.monotonic() - t, 1)))
        return None
    if time.monotonic() - t > 5:
        out.append((name, 'slow', round(time.monotonic() - t, 1)))
    return r


def main():
    work = k.Path(tempfile.mkdtemp(prefix='k527.'))
    hold = os.environ.get('HOLD') == '1'
    env = dict(os.environ, EFS_FAULT_REPORT_PAUSE_FILE=str(work / 'pause'))
    ip = os.environ.get('IP')   # members on this address: RDMA with EFS_TRANSPORT=rdma, as the K531 run
    cluster = k.Cluster(work, 'c', [1, 2, 3], env, hosts={n: ip for n in (1, 2, 3)} if ip else None)
    s = dict(cycles=0, checked=0, over_half=0, wrong=0, wrong_over_half=0, writes=0, errs=[], wrong_detail=[], per_cycle=[])
    mounts, a_log = [], None
    ok = False
    try:
        for n in (1, 2, 3):
            cluster.start(n, join=None if n == 1 else 1)
        cluster.wait_members([1, 2, 3], 3)
        for n, name in ((1, 'a'), (2, 'b'), (3, 'fresh')):
            mounts.append(k.Mount(cluster, n, name))
        a, b, fresh = mounts
        a_log = a.logp
        end, i = time.monotonic() + seconds, 0
        while i == 0 or time.monotonic() < end:
            i += 1
            cycle(i, a, b, fresh, cluster, work, hold, s)
    except (OSError, AssertionError) as e:
        s['errs'].append(('round ended', str(e)[:300], 0))
    finally:
        for m in list(mounts):
            try:
                m.close()
            except AssertionError as e:
                s['errs'].append(('unmount', str(e)[:200], 0))
        t = a_log.read_text(errors='replace') if a_log else ''
        s['peak_any'] = max((int(v) for v in re.findall(r'k531-peak live=(\d+)', t)), default=0)
        s['stream_full_line'] = 'k473-stream shard=' in t
        s['crowded_calls'] = (re.findall(r'k531-crowded calls=(\d+ yes=\d+)', t) or [''])[-1]
        s['loss_lines'] = len(re.findall(r'UNMOUNT DATA LOSS', t))
        s['a_rc'] = mounts[0].p.returncode if mounts else None
        ok = not s['wrong'] and not s['errs']
        cluster.stop_all()
        n = len(s['errs'])
        s['errs'] = s['errs'][:6] + ([('more', n - 6, 0)] if n > 6 else [])
        print('ROUND ' + json.dumps(s), flush=True)
        if ok:
            shutil.rmtree(work, ignore_errors=True)
        else:
            print(f'kept: {work}', flush=True)


def cycle(i, a, b, fresh, cluster, work, hold, s):
    errs = s['errs']
    fa = os.open(a.path / f'f{i}', os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
    assert os.pwrite(fa, b'0' * SIZE, 0) == SIZE
    os.fsync(fa)
    ino = os.fstat(fa).st_ino
    mine = {((ino & 0xfff) + l * (2 * ((ino * 2654435761 & 0xffffffff) & 0x7ff) + 1)) & 0xfff for l in range(SIZE // CHUNK)}
    start_at = a.logp.stat().st_size

    def peak():
        with open(a.logp, 'rb') as f:
            f.seek(start_at)
            return max((int(v) for v, sh in re.findall(rb'k531-s live=(\d+) shard=(\d+)', f.read()) if int(sh) in mine), default=0)

    x = (b'X%07d' % i) * (N // 8)
    z = (b'Z%07d' % i) * (N // 8)
    held = work / f'pause.{ino}.held'
    if hold:
        held.write_text('')
        (work / f'pause.{ino}').write_text('')
    call(errs, 'A pwrite X', lambda: os.pwrite(fa, x, AT))
    if hold:
        line, end = f'host-fault: report held ino={ino}\n', time.monotonic() + 20
        while not any(line in cluster.log(n) for n in (1, 2, 3)):
            assert time.monotonic() < end, 'setup: no background REPORT of X was held'
            time.sleep(0.01)
    stop = threading.Event()
    count = [0]

    def peak_last():   # this file's stream at the last sample
        with open(a.logp, 'rb') as f:
            f.seek(start_at)
            v = [int(n) for n, sh in re.findall(rb'k531-s live=(\d+) shard=(\d+)', f.read()) if int(sh) in mine]
        return v[-1] if v else 0

    def storm():
        r = 0
        while not stop.is_set():
            r += 1
            buf = (b'%08d' % r) * ((SIZE - 2 * N) // 8)
            if os.environ.get('WHOLE') == '1':   # calibration only: the K473 load's write, which the check cannot judge
                buf, off = (b'%08d' % r) * (SIZE // 8), 0
            else:
                off = 2 * N
            if call(errs, 'A pwrite', lambda: os.pwrite(fa, buf, off)) is None:
                time.sleep(0.01)
            else:
                count[0] += 1

    def reader():
        fd = os.open(a.path / f'f{i}', os.O_RDONLY)
        while not stop.is_set():
            if call(errs, 'A pread', lambda: os.pread(fd, SIZE, 0)) is None:
                time.sleep(0.01)
        os.close(fd)

    ts = [threading.Thread(target=storm) for _ in range(int(os.environ.get('WRITERS', 4)))] + [threading.Thread(target=reader)]
    for t in ts:
        t.start()
    time.sleep(WARM)
    before = peak()
    pf = []   # probes: B writes Z_i_k, a fresh mount must read it 1 s later, while A still rewrites
    for k_ in range(PROBES):
        z = (b'Z%03d%04d' % (i, k_)) * (N // 8)
        before = peak()
        acked = []

        def other():
            fb = call(errs, 'B open', lambda: os.open(b.path / f'f{i}', os.O_RDWR))
            if fb is not None:
                if call(errs, 'B pwrite', lambda: os.pwrite(fb, z, AT)) == N:
                    if call(errs, 'B fsync', lambda: (os.fsync(fb), True)[1]) is True:
                        acked.append(1)
                call(errs, 'B close', lambda: os.close(fb))

        tb = threading.Thread(target=other)
        tb.start()
        tb.join(2)
        if hold and held.exists():
            held.unlink()
        tb.join()
        got = None
        if acked:
            time.sleep(1)
            got = read_fresh(errs, fresh, i)
        over = max(before, peak_last()) > 2048
        pf.append(dict(k=k_, live=before, got=got[:8].decode(errors='replace') if got else None))
        if got is not None:
            s['checked'] += 1
            s['over_half'] += over
            if got != z:
                s['wrong'] += 1
                s['wrong_over_half'] += over
                s['wrong_detail'].append((i, k_, got[:8].decode(errors='replace'), before))
        time.sleep(GAP)
    stop.set()
    for t in ts:
        t.join()
    call(errs, 'A fsync', lambda: os.fsync(fa))
    call(errs, 'A close', lambda: os.close(fa))
    end_got = read_fresh(errs, fresh, i)   # after A's close: still the last probe's bytes
    s['cycles'] += 1
    s['writes'] += count[0]
    s['per_cycle'].append(dict(writes=count[0], peak=peak(), probes=pf,
                               after_close=end_got[:8].decode(errors='replace') if end_got else None))


def read_fresh(errs, fresh, i):
    f = call(errs, 'C open', lambda: os.open(fresh.path / f'f{i}', os.O_RDONLY))
    if f is None:
        return None
    got = call(errs, 'C pread', lambda: os.pread(f, N, AT))
    os.close(f)
    return got


main()
