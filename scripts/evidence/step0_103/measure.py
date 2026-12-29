#!/usr/bin/env python3
"""1.0.3 step 0: time and requests per call on released 1.0.2. Mounts A (measuring) and B (made the files).

  measure.py prep B_DIR            on B's host: the files A has never looked up
  measure.py hold B_DIR            on B's host: keep B_DIR/shared open read-write (bounded)
  measure.py time A_DIR PROBE      6 rounds per cell, median of the rounds' medians (product build, no switch)
  measure.py count A_DIR LOG PID   requests per call by kind from RPC-PROF (mount started with EFS_RPC_PROF=1),
                                   threads created per call from strace of the client
  measure.py kinds A_DIR LOG PID [OFFSET]   every request kind the client sends per call (frame headers seen by
                                   strace, TCP only), with the name each carries in one example call
  measure.py own A_DIR             make A's files (then remount)
  measure.py k310 A_DIR PROBE      cached pread() throughput at 1, 8 and 32 threads
  measure.py k644 A_DIR LOG        thread create+join time inside fsync(), mount from the build timer.py patched
"""
import os, re, signal, statistics, subprocess, sys, threading, time

N, ROUNDS, CN = 200, 6, 100      # calls per timed round, rounds, calls per counted cell
BIG = 32 << 20
KINDS = ('lookup', 'getattr', 'create', 'setattr', 'readdir', 'unlink', 'append', 'report', 'getchunks', 'lookup_path')


def put(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
    if data:
        os.pwrite(fd, data, 0)
        os.fsync(fd)
    os.close(fd)


def prep(d):
    for sub, n in (('stat', N * ROUNDS), ('open', N * ROUNDS), ('cstat', CN), ('copen', CN), ('trig', 200)):
        os.makedirs(f'{d}/{sub}')
        for i in range(n):
            put(f'{d}/{sub}/{i}', b'')
    for i in range(3):
        put(f'{d}/big-{i}', os.urandom(BIG))
    put(f'{d}/shared', os.urandom(1 << 20))
    print('prep done', flush=True)


def hold(d):
    fd = os.open(f'{d}/shared', os.O_RDWR)
    print('holding', flush=True)
    time.sleep(2400)
    os.close(fd)


def us(fn):
    t = time.perf_counter_ns()
    fn()
    return (time.perf_counter_ns() - t) / 1000


def own(d):
    """A's own files: truncate and fsync targets, and the K310 readers' files."""
    w = f'{d}/a'
    os.makedirs(f'{w}/creat', exist_ok=True)
    for i in range(8):
        put(f'{w}/sync-{i}', os.urandom(1 << 20))
    for i in range(32):
        put(f'{w}/k310-{i}', os.urandom(4096))
    put(f'{w}/trunc', os.urandom(8192))
    return w


def cell_calls(d, w, name, r, n, tag):
    """[us per call] of n calls of one cell, round r. tag '' times over prep's sets, 'c' over the count sets."""
    out = []
    if name == 'stat':
        for i in range(n):
            p = f'{d}/{tag}stat/{r * n + i}'
            out.append(us(lambda: os.stat(p)))
    elif name == 'open':
        for i in range(n):
            p = f'{d}/{tag}open/{r * n + i}'
            os.stat(p)
            got = []
            out.append(us(lambda: got.append(os.open(p, os.O_RDONLY))))
            os.close(got[0])
    elif name == 'open-nolookup':                 # count only: the stat alone, taken from 'open'
        for i in range(n):
            out.append(us(lambda: os.stat(f'{d}/{tag}open/{r * n + i}')))
    elif name == 'creat':
        for i in range(n):
            p, got = f'{w}/creat/{tag}{r}-{i}', []
            out.append(us(lambda: got.append(os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))))
            os.close(got[0])
    elif name in ('ftruncate', 'truncate'):
        fd = os.open(f'{w}/trunc', os.O_WRONLY)
        for i in range(n):
            size = 4096 if i % 2 == 0 else 8192
            if name == 'ftruncate':
                out.append(us(lambda: os.ftruncate(fd, size)))
            else:
                out.append(us(lambda: os.truncate(f'{w}/trunc', size)))
        os.close(fd)
    elif name in ('fsync1', 'fsync8'):
        k = 1 if name == 'fsync1' else 8
        fds = [os.open(f'{w}/sync-{j}', os.O_WRONLY) for j in range(k)]
        block = os.urandom(4096)
        got = [[] for _ in range(k)]

        def one(j):
            for i in range(n):
                def call():
                    os.pwrite(fds[j], block, (i % 256) * 4096)
                    os.fsync(fds[j])
                got[j].append(us(call))
        ts = [threading.Thread(target=one, args=(j,)) for j in range(k)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        out = [x for g in got for x in g]
        for fd in fds:
            os.close(fd)
    elif name == 'cachedread':                    # count only: the probe times it
        fd = os.open(f'{w}/k310-0', os.O_RDONLY)
        os.pread(fd, 4096, 0)
        for i in range(n):
            out.append(us(lambda: os.pread(fd, 4096, 0)))
        os.close(fd)
    elif name == 'sharedread':
        fd = os.open(f'{d}/shared', os.O_RDWR)
        os.pread(fd, 4096, 0)
        for i in range(n):
            out.append(us(lambda: os.pread(fd, 4096, 0)))
        os.close(fd)
    return out


TIMED = ('stat', 'open', 'creat', 'ftruncate', 'truncate', 'fsync1', 'fsync8', 'sharedread')


def timed(d, probe):
    w = own(d)
    time.sleep(3)
    med = {c: [] for c in TIMED}
    for r in range(ROUNDS):
        for c in TIMED:
            med[c].append(statistics.median(cell_calls(d, w, c, r, N, '')))
        print(f'round {r + 1} done', flush=True)
    for c in TIMED:
        print(f'TIME {c} median_us={statistics.median(med[c]):.1f} range={min(med[c]):.1f}..{max(med[c]):.1f} '
              f'rounds={" ".join(f"{x:.1f}" for x in med[c])}', flush=True)
    for threads in (1, 4, 8, 16):
        lines = [subprocess.run([probe, 'read', w, str(threads), '2'], capture_output=True, text=True, timeout=60,
                                check=True).stdout.split() for _ in range(ROUNDS)]
        meds = [float(x[2].split('=')[1]) for x in lines]
        rate = [float(x[1].split('=')[1]) for x in lines]
        print(f'TIME cachedread{threads} median_us={statistics.median(meds):.2f} range={min(meds):.2f}..{max(meds):.2f} '
              f'calls_per_s={statistics.median(rate):.0f}', flush=True)
    print(subprocess.run([probe, 'threads'], capture_output=True, text=True, timeout=120, check=True).stdout, flush=True)


def kinds(d, log, pid, offset='0'):
    """RPC-PROF names only ten kinds and misses senders outside its path; the 5-byte frame header names all."""
    w = own(d)
    k, base = 20, int(offset)
    proto = open(os.environ['EFS_PROTOCOL_H']).read()
    name = {int(v): n for n, v in re.findall(r'EFS_MSG_([A-Z0-9_]+) = (\d+)', proto)}
    sets = {'stat': ('cstat', 'stat'), 'open': ('copen', 'open')}
    for c in ('idle', 'stat', 'open', 'creat', 'ftruncate', 'truncate', 'fsync1', 'sharedread', 'cachedread'):
        out = f'{log}.kinds-{c}'
        s = subprocess.Popen(['timeout', '60', 'strace', '-f', '-qq', '-xx', '-s', '160', '-e',
                              'trace=sendmsg,sendto,writev', '-o', out, '-p', pid])
        time.sleep(1.5)
        if c in sets:                              # unseen names of the timed sets' tail
            for i in range(k):
                p = f'{d}/{sets[c][1]}/{base + i}'
                os.stat(p)
                if c == 'open':
                    os.close(os.open(p, os.O_RDONLY))
        elif c != 'idle':
            cell_calls(d, w, c, 0, k, 'k' + offset)
        else:
            time.sleep(1)
        time.sleep(0.3)
        s.send_signal(signal.SIGINT)
        s.wait(timeout=30)
        got, seq = {}, []
        for line in open(out):
            m = re.search(r'iov_base="((?:\\x..){5})", iov_len=5\}(.*)', line)
            if not m:
                continue
            kind = name.get(int(m[1].split('\\x')[5], 16), '?')
            got[kind] = got.get(kind, 0) + 1
            text = bytes.fromhex(''.join(re.findall(r'\\x(..)', m[2])))
            seq.append(kind + ':' + ','.join(x.decode() for x in re.findall(rb'[a-z0-9_.-]{2,}|(?<=\0)[0-9](?=\0)', text))[:30])
        print(f'KINDS {c} calls={k} ' + ' '.join(f'{n}={v / k:.2f}' for n, v in sorted(got.items())), flush=True)
        mid = len(seq) // 2
        print(f'  example {seq[mid:mid + 12]}', flush=True)


def k310(d, probe):
    """Cached pread() throughput at 1, 8 and 32 reading threads, one file each. The files are made by an earlier mount
    (`own`): a mount that just wrote them serves them from its write side and never reaches the read cache."""
    w = f'{d}/a'
    for threads in (1, 8, 32):
        lines = [subprocess.run([probe, 'read', w, str(threads), '2'], capture_output=True, text=True, timeout=90,
                                check=True).stdout.split() for _ in range(ROUNDS)]
        rate = [float(x[1].split('=')[1]) for x in lines]
        med = [float(x[2].split('=')[1]) for x in lines]
        print(f'K310 threads={threads} calls_per_s={statistics.median(rate):.0f} range={min(rate):.0f}..{max(rate):.0f}'
              f' median_us={statistics.median(med):.1f}', flush=True)


def k644(d, log):
    """Time of thread creation plus join inside one fsync(), from the counting build's K644T lines."""
    w = own(d)
    time.sleep(3)
    for c, k in (('fsync1', 1), ('fsync8', 8)):
        meds, parts, made = [], [], set()
        for r in range(ROUNDS):
            start = os.path.getsize(log)
            cell_calls(d, w, c, r, N, '')
            time.sleep(0.5)
            with open(log, errors='replace') as f:
                f.seek(start)
                got = [tuple(int(x.split('=')[1]) for x in line.split('K644T ')[1].split())
                       for line in f if 'K644T ' in line]
            assert len(got) >= N * k, (c, len(got))
            made |= {n for n, _, _ in got}
            meds.append(statistics.median(a + b for _, a, b in got) / 1000)
            parts.append((statistics.median(a for _, a, _ in got) / 1000, statistics.median(b for _, _, b in got) / 1000))
        print(f'K644 {c} create_plus_join_us={statistics.median(meds):.1f} range={min(meds):.1f}..{max(meds):.1f} '
              f'create_us={statistics.median(p[0] for p in parts):.1f} join_us={statistics.median(p[1] for p in parts):.1f}'
              f' threads_per_call={sorted(made)}', flush=True)


def dump(log):
    """The last RPC-PROF line as {name: (count, us)}."""
    line = [x for x in open(log, errors='replace') if ' RPC-PROF calls=' in x][-1]
    f = dict(x.split('=', 1) for x in line.split('RPC-PROF ')[1].split())
    got = {k: tuple(int(x) for x in f[k].rstrip('us').split('/')) for k in KINDS}
    got['all'] = (int(f['calls']), int(f['recv_us']))
    return got


def count(d, log, pid):
    w = own(d)
    trig = [0]

    def mark():
        time.sleep(2.5)
        trig[0] += 1
        os.stat(f'{d}/trig/{trig[0]}')
        time.sleep(0.3)
        return dump(log)

    def run(label, fn, calls):
        a = mark()
        fn()
        b = mark()
        other = lambda x: (x['all'][0] - sum(x[k][0] for k in KINDS), x['all'][1] - sum(x[k][1] for k in KINDS))
        a['other'], b['other'] = other(a), other(b)
        parts = [f'{k}={(b[k][0] - a[k][0]) / calls:.2f}/{(b[k][1] - a[k][1]) / calls:.1f}us'
                 for k in KINDS + ('other', 'all') if b[k][0] != a[k][0]]
        print(f'COUNT {label} calls={calls} per-call(requests/recv_us) {" ".join(parts)}', flush=True)

    run('idle(trigger only)', lambda: None, CN)
    for c in ('stat', 'open-nolookup', 'open', 'creat', 'ftruncate', 'truncate', 'fsync1', 'fsync8', 'sharedread', 'cachedread'):
        r = 1 if c == 'open' else 0
        if c == 'open':                       # its own unseen half of the count set
            run(c, lambda: cell_calls(d, w, c, r, CN // 2, 'c'), CN // 2)
            continue
        n = CN // 2 if c == 'open-nolookup' else CN
        run(c, lambda: cell_calls(d, w, c, 0, n, 'c'), n * (8 if c == 'fsync8' else 1))

    for label, c, n, calls in (('fsync1', 'fsync1', 50, 50), ('fsync8', 'fsync8', 50, 400), ('bigread', None, 0, 1)):
        fd = os.open(f'{d}/big-0', os.O_RDONLY) if c is None else None
        out = f'{log}.strace-{label}'
        s = subprocess.Popen(['timeout', '120', 'strace', '-f', '-qq', '-e', 'trace=clone,clone3', '-o', out, '-p', pid])
        time.sleep(1.5)
        t = time.perf_counter()
        if c is None:
            got = os.pread(fd, BIG, 0)
            assert len(got) > 0
        else:
            cell_calls(d, w, c, 0, n, 'c')
        t = time.perf_counter() - t
        time.sleep(0.5)
        s.send_signal(signal.SIGINT)
        s.wait(timeout=30)
        made = sum('CLONE_THREAD' in x for x in open(out))
        print(f'THREADS {label} calls={calls} created={made} per-call={made / calls:.2f} traced_s={t:.3f}', flush=True)
        if fd is not None:
            os.close(fd)


if __name__ == '__main__':
    {'prep': prep, 'hold': hold, 'time': timed, 'count': count, 'kinds': kinds, 'own': lambda d: own(d), 'k310': k310, 'k644': k644}[sys.argv[1]](*sys.argv[2:])
