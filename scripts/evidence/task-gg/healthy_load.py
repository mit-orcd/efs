#!/usr/bin/env python3
"""K106 rounds 5 and 7: a healthy 3-member loopback cluster, one mount, THREADS writers (create, 256 KiB write, fsync, close) for DUR s
right after mount, all members up. Prints ops/s, errors, the client log's down marks (node-waiter-cut, node-dial-silent) and degraded
stripes. K106_PULSE=1 also stops node 3 for 400 ms every 2 s (SIGSTOP/SIGCONT): a member that is slow but alive (no fault variable
delays a declaration). K106_STOP_S=<s> stops node 3 once, for s seconds, 10 s into the load, and prints how long after the
SIGCONT the last degraded-acknowledgement line appeared, and the longest operation (which shows the stop took effect).
K106_STOP_DIAL=1 also mounts a second client as the stop begins and writes one file through it, so new connections are dialled
to the stopped member while the load runs. Run on a Linux host with FUSE from the repository root:
  TMPDIR=<dir> [K106_THREADS=16] [K106_DUR=60] [K106_PULSE=1] python3 scripts/evidence/task-gg/healthy_load.py   (about 70 s). Output stays outside Git."""
import os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

DUR = int(os.environ.get('K106_DUR', 60)); THREADS = int(os.environ.get('K106_THREADS', 16)); SIZE = 256 * 1024
PULSE = os.environ.get('K106_PULSE') == '1'
STOP_S = float(os.environ.get('K106_STOP_S', 0))
work = Path(tempfile.mkdtemp(prefix='efs-gg-healthy-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
ops, errs, lock = [0], [], threading.Lock()
longest = [0.0]
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'mnt')
    root = m.path / 'load'; root.mkdir()
    end = time.time() + DUR
    data = os.urandom(SIZE)

    def run(t):
        d = root / f't{t}'; d.mkdir(); n = 0
        while time.time() < end:
            n += 1
            began = time.monotonic()
            try:
                fd = os.open(d / f'f{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                os.write(fd, data); os.fsync(fd); os.close(fd)
                with lock: ops[0] += 1
            except OSError as e:
                with lock: errs.append((t, n, e.errno))
            with lock: longest[0] = max(longest[0], time.monotonic() - began)

    pulses, after = [0], {}

    def pulse():
        while time.time() < end - 2:
            time.sleep(1.6)
            os.kill(c.procs[3].pid, signal.SIGSTOP); time.sleep(0.4); os.kill(c.procs[3].pid, signal.SIGCONT)
            pulses[0] += 1

    def stop_once():
        time.sleep(10)
        os.kill(c.procs[3].pid, signal.SIGSTOP)
        second = threading.Thread(target=dial_mount)
        if os.environ.get('K106_STOP_DIAL') == '1':
            second.start()
        time.sleep(STOP_S); os.kill(c.procs[3].pid, signal.SIGCONT)
        t, seen, last = time.time(), len(re.findall('degraded acknowledgement', m.text())), None
        while time.time() < end:
            time.sleep(0.1)
            n = len(re.findall('degraded acknowledgement', m.text()))
            if n > seen:
                seen, last = n, time.time() - t
        after['last-degraded-after-cont'] = 'none' if last is None else f'{last:.1f}s'
        if second.ident:
            second.join()

    def dial_mount():
        began = time.monotonic()
        try:
            n = k.Mount(c, 2, 'late')
            up = time.monotonic() - began
            fd = os.open(n.path / 'late-file', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            os.write(fd, data); os.fsync(fd); os.close(fd)
            done = time.monotonic() - began
            x = n.text()
            after['second-mount'] = (f'up {up:.2f}s write+fsync done {done:.2f}s dial-silent={x.count("node-dial-silent")} '
                                     f'waiter-cut={x.count("node-waiter-cut")} degraded={x.count("degraded acknowledgement")}')
        except (OSError, AssertionError) as e:
            after['second-mount'] = f'failed after {time.monotonic() - began:.2f}s: {str(e)[:160]}'
    ts = [threading.Thread(target=run, args=(i,)) for i in range(THREADS)]
    if PULSE:
        ts.append(threading.Thread(target=pulse))
    if STOP_S:
        ts.append(threading.Thread(target=stop_once))
    [t.start() for t in ts]
    [t.join() for t in ts]
    log = m.text()
    deg = (len(re.findall(r'degraded acknowledgement, fragment', log)) +
           sum(int(x) for x in re.findall(r'(\d+) more degraded acknowledgements', log)))
    print(f'threads={THREADS} pulse={int(PULSE)} ops={ops[0]} ops/s={ops[0] / DUR:.1f} errors={len(errs)} {errs[:5]} '
          f'waiter-cut={log.count("node-waiter-cut")} dial-silent={log.count("node-dial-silent")} degraded={deg} '
          f'pulses={pulses[0]} stop={STOP_S} longest={longest[0]:.2f}s {after}', flush=True)
finally:
    c.stop_all()
    if not os.environ.get('K106_KEEP'):  # set by k205b/live_over.py, which reads the logs and removes the tree
        subprocess.run(['rm', '-rf', str(work)])
