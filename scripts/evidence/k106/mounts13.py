#!/usr/bin/env python3
"""K106 (b): what the repeating probe costs. Three loopback members, K106_MOUNTS (13) efs-fuse mounts, member 3 (leader of
both metadata groups) stopped with SIGSTOP for K106_HOLD (600) s. Every mount runs, once a second: create, 4 KiB write,
fsync, close of a new file, stat of it, then open and read of a file another mount wrote. The sockets towards member 3's
port are sampled every 0.2 s with ss: a local port not seen in the last 2 s is one connection attempt of the process that
owns it, and the listener's accept queue says when its backlog is full. Prints attempts per second before and after full,
calls that took 1.9 s or more (the connect bound is 2 s) and 4.9 s or more (the hello bound is 5 s) in each phase, errors,
and the mounts' node-dial-silent, node-waiter-cut and degraded lines. Linux, FUSE, no root. From the repository root:
  TMPDIR=<dir> [K106_MOUNTS=13] [K106_HOLD=600] python3 scripts/evidence/k106/mounts13.py   (about HOLD + 60 s)"""
import collections, os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

MOUNTS = int(os.environ.get('K106_MOUNTS', 13)); HOLD = int(os.environ.get('K106_HOLD', 600)); WARM, TAIL = 10, 30
work = Path(tempfile.mkdtemp(prefix='efs-k106-m13-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
c = k.Cluster(work, 'c', (1, 2, 3), env)
calls, lock = [], threading.Lock()  # (mount, op, start, seconds, errno)


def listen_drops():
    rows = [x.split() for x in Path('/proc/net/netstat').read_text().splitlines() if x.startswith('TcpExt:')]
    v = dict(zip(rows[0][1:], map(int, rows[1][1:])))
    return v['ListenOverflows'], v['ListenDrops']


def ss(*args):
    return subprocess.run(['ss', '-tnH', *args], capture_output=True, text=True, check=True).stdout.splitlines()


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='4G')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    port = int(c.ep(3).rsplit(':', 1)[1])
    mounts = [k.Mount(c, 1 + i % 2, f'm{i}') for i in range(MOUNTS)]
    for i, m in enumerate(mounts):
        (m.path / f'd{i}').mkdir()
    done = [0] * MOUNTS  # the last file each mount finished
    stopping = threading.Event()

    def timed(i, op, fn):
        t = time.time()
        try:
            r, err = fn(), 0
        except OSError as e:
            r, err = None, e.errno
        with lock:
            calls.append((i, op, t, time.time() - t, err))
        return r

    def run(i):
        d, n = mounts[i].path / f'd{i}', 0
        while not stopping.is_set():
            n += 1
            f = d / f'f{n}'
            fd = timed(i, 'open-create', lambda: os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
            if fd is not None:
                timed(i, 'write', lambda: os.write(fd, b'k' * 4096))
                timed(i, 'fsync', lambda: os.fsync(fd))
                timed(i, 'close', lambda: os.close(fd))
                timed(i, 'stat', lambda: os.stat(f))
                done[i] = n
            j = (i + 1) % MOUNTS
            if done[j]:
                g = mounts[i].path / f'd{j}' / f'f{done[j]}'
                rfd = timed(i, 'open-read', lambda: os.open(g, os.O_RDONLY))
                if rfd is not None:
                    timed(i, 'read', lambda: os.read(rfd, 4096))
                    os.close(rfd)
            stopping.wait(1)

    ts = [threading.Thread(target=run, args=(i,), daemon=True) for i in range(MOUNTS)]
    [t.start() for t in ts]
    time.sleep(WARM)
    before = listen_drops()
    seen = {}  # local port -> last time seen
    for line in ss('-a', f'dport = :{port}'):
        seen[line.split()[3]] = float('inf')  # open before the stop: not an attempt
    attempts = []  # (time, process)
    full, queue = None, [0, 0]
    t_stop = time.time()
    c.procs[3].send_signal(signal.SIGSTOP)
    try:
        while time.time() < t_stop + HOLD:
            now = time.time()
            q = ss('-l', f'sport = :{port}')
            assert len(q) == 1, q
            queue = [int(x) for x in q[0].split()[1:3]]  # connections waiting for accept(), backlog
            if full is None and queue[0] >= queue[1] > 0:
                full = now - t_stop
                print(f'accept queue of member 3 full after {full:.0f} s: {queue}', flush=True)
            for line in ss('-a', '-p', f'dport = :{port}'):
                x = line.split()
                who = re.search(r'\("([^"]+)",pid=', line)
                if not who:
                    continue
                last = seen.get(x[3])
                if last is None or now - last > 2:
                    attempts.append((now - t_stop, who.group(1)))
                if last != float('inf'):
                    seen[x[3]] = now
            time.sleep(0.2)
    finally:
        c.procs[3].send_signal(signal.SIGCONT)
    after = listen_drops()
    time.sleep(TAIL)
    stopping.set()
    deadline = time.time() + 90
    [t.join(timeout=max(0, deadline - time.time())) for t in ts]
    stuck = sum(t.is_alive() for t in ts)

    print(f'mounts={MOUNTS} hold={HOLD}s transport={env["EFS_TRANSPORT"]} full_after={"never" if full is None else f"{full:.0f}s"} last_queue/backlog={queue[0]}/{queue[1]} '
          f'ListenOverflows/Drops +{after[0] - before[0]}/+{after[1] - before[1]} (host-wide) stuck_threads={stuck}')
    cuts = sorted({0, min(60, HOLD), min(full or HOLD, HOLD), HOLD})
    spans = [(f'+{a:.0f}..{b:.0f} s' + (' queue full' if full and a >= full else ''), a, b) for a, b in zip(cuts, cuts[1:])]
    for name, a, b in spans:
        who = collections.Counter(p for t, p in attempts if a <= t < b)
        print(f'attempts [{name}, {b - a:.0f} s]: ' + ' '.join(
            f'{p}={n} ({n / max(b - a, 1):.2f}/s)' for p, n in sorted(who.items())))
    for name, a, b in spans + [('after resume', HOLD, HOLD + TAIL + 120)]:
        rows = [r for r in calls if a <= r[2] - t_stop < b]
        slow = sorted((r for r in rows if r[3] >= 1.9), key=lambda r: -r[3])
        worst = max(rows, key=lambda r: r[3], default=None)
        print(f'calls [{name}]: {len(rows)} errors={sum(1 for r in rows if r[4])} >=1.9s={len(slow)} '
              f'>=4.9s={sum(1 for r in slow if r[3] >= 4.9)} longest=' +
              (f'{worst[1]} {worst[3]:.3f}s' if worst else '-'))
        for r in slow[:6]:
            print(f'    mount {r[0]} {r[1]} at +{r[2] - t_stop:.1f} s took {r[3]:.3f} s errno={r[4]}')
    for r in [r for r in calls if r[4]][:6]:
        print(f'  error: mount {r[0]} {r[1]} at +{r[2] - t_stop:.1f} s errno={r[4]}')
    logs = [m.text() for m in mounts]
    print('per mount node-dial-silent', [x.count('node-dial-silent') for x in logs],
          'node-waiter-cut', [x.count('node-waiter-cut') for x in logs])
    print('degraded lines', sum(len(re.findall(r'degraded acknowledgement, fragment', x)) +
                                sum(map(int, re.findall(r'(\d+) more degraded acknowledgements', x))) for x in logs))
    (work / 'calls.tsv').write_text(''.join(f'{r[0]}\t{r[1]}\t{r[2] - t_stop:.3f}\t{r[3]:.4f}\t{r[4]}\n' for r in calls))
    (work / 'attempts.tsv').write_text(''.join(f'{t:.2f}\t{p}\n' for t, p in attempts))
finally:
    for p in c.procs.values():
        if p.poll() is None:
            p.send_signal(signal.SIGCONT)
    c.stop_all()
    if os.environ.get('K106_KEEP'):
        print(f'kept {work}', file=sys.stderr)
    else:
        subprocess.run(['rm', '-rf', str(work)])
