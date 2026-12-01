#!/usr/bin/env python3
"""K106: is a stripe left degraded by a short member stall rebuilt with no client call, and how soon? Three loopback
members, one mount with K106_THREADS (16) writers (create, 256 KiB write, fsync, close); 10 s in, member 3 (leader of
both metadata groups) gets SIGSTOP for K106_STOP_S (5.5) s while a second mount is started, then SIGCONT. The writers
stop at the SIGCONT; once their last call and the second mount's write have returned both mounts are unmounted. From the
SIGCONT on, `efs-mgmt status` at member 1 is polled until it counts 0 degraded chunks. One line per run: the
mounts' degraded reports (degraded.py) and node-dial-silent / node-waiter-cut lines, the count as seen, seconds from the
SIGCONT to the first 0 after the writers ended, and the deltas of the leaders' rebuilt / retired / failures counters.
REBUILT needs a report, final count 0, rebuilt = the members' `rebuilt ino=` lines (at least as many as reported), no
retired mark and no stripe a mount named that no member rebuilt; NOHIT is a run with no degraded stripe at all. Linux, FUSE, no root. From the repository root:
  TMPDIR=<dir> [K106_STOP_S=5.5] python3 scripts/evidence/k106/rebuild_after_stall.py   (about 30 s; at most 150 s)"""
import os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'task-gg'))
import degraded  # noqa: E402

THREADS = int(os.environ.get('K106_THREADS', 16)); STOP_S = float(os.environ.get('K106_STOP_S', 5.5))
SIZE = 256 * 1024; DRAIN_MAX = 120
work = Path(tempfile.mkdtemp(prefix='efs-k106-rebuild-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
GEN = r'gen=([0-9a-f]+) [^\n]*(?:' + degraded.LINE + ')'
REBUILT = r'raft-host: rebuilt ino=\d+ ci=\d+ gen=([0-9a-f]+)'


def status():
    return degraded.status(k, env, c)


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'mnt')
    root = m.path / 'load'; root.mkdir()
    data = os.urandom(SIZE)
    stopping, errs, ops, late = threading.Event(), [], [0], []

    def write(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        os.write(fd, data); os.fsync(fd); os.close(fd)

    def run(t):
        d = root / f't{t}'; d.mkdir(); n = 0
        while not stopping.is_set():
            n += 1
            try:
                write(d / f'f{n}'); ops[0] += 1
            except OSError as e:
                errs.append((t, n, e.errno))

    def second_mount():
        try:
            x = k.Mount(c, 2, 'late'); late.append(x)
            write(x.path / 'late-file')
        except (OSError, AssertionError) as e:
            errs.append(('late', str(e)[:160]))

    ts = [threading.Thread(target=run, args=(i,)) for i in range(THREADS)]
    [t.start() for t in ts]
    time.sleep(10)
    before = status()
    assert before[0] == 0, before
    os.kill(c.procs[3].pid, signal.SIGSTOP)
    stopped = time.monotonic()
    second = threading.Thread(target=second_mount); second.start()
    first_ack = None
    while time.monotonic() - stopped < STOP_S:
        if first_ack is None and degraded.client(m.text()):
            first_ack = time.monotonic() - stopped
        time.sleep(0.05)
    os.kill(c.procs[3].pid, signal.SIGCONT)
    cont = time.monotonic()
    stopping.set()
    seen, zero, unmounted, last = [], None, None, before
    while time.monotonic() - cont < DRAIN_MAX:
        idle = not second.is_alive() and not any(t.is_alive() for t in ts)  # sampled before the poll
        if idle and unmounted is None:
            for x in [m] + late:
                x.close()
            unmounted = time.monotonic() - cont
        if first_ack is None and degraded.client(m.text()):
            first_ack = time.monotonic() - stopped
        last = status()
        at = time.monotonic() - cont
        if not seen or seen[-1][1:3] != (last[0], last[1]):
            seen.append((round(at, 2), last[0], last[1]))
        # 0 counts only once no writer can publish another mark
        if unmounted is not None and last[0] == 0:
            zero = at
            break
        time.sleep(0.2)
    logs = [x.text() for x in [m] + late]
    n_ack = sum(map(degraded.client, logs))
    named = {g for x in logs for g in re.findall(GEN, x)}  # a summarized line names no stripe
    # the count may reach 0 before the unmount ends: take the first 0 of the unbroken run of zeros at the end
    first_zero = None
    for at, n, r in reversed(seen):
        if n != 0 or r != last[1]:
            break
        first_zero = at
    c.stop_all()
    rebuilt = [g for i in (1, 2, 3) for g in re.findall(REBUILT, (c.dir / f'n{i}.log').read_text(errors='replace'))]
    lines, left = len(rebuilt), len(named - set(rebuilt))
    d = [None if last[i] is None else last[i] - before[i] for i in (1, 2, 3)]
    dial = sum(x.count('node-dial-silent') for x in logs)
    cut = sum(x.count('node-waiter-cut') for x in logs)
    verdict = ('NOHIT' if zero is not None and not n_ack and d[0] == d[1] == lines == 0 else
               'REBUILT' if zero is not None and d[0] == lines >= n_ack > 0 and d[1] == 0 and not left else 'FAIL')
    print(f'REBUILD {verdict} stop={STOP_S}s client-reported={n_ack} reported-not-rebuilt={left} dial-silent={dial} waiter-cut={cut} ops={ops[0]} '
          f'errors={len(errs)} {errs[:3]} first-ack=+{"-" if first_ack is None else f"{first_ack:.2f}"}s after SIGSTOP; '
          f'zero=+{"never" if zero is None else f"{first_zero:.2f}"}s after SIGCONT; unmounted=+'
          f'{"-" if unmounted is None else f"{unmounted:.2f}"}s max-count={max((n or 0 for _, n, _ in seen), default=0)} '
          f'rebuilt=+{d[0]} retired=+{d[1]} failures=+{d[2]} rebuilt-log-lines={lines}')
    print('  count over time (s after SIGCONT, degraded, rebuilt):', seen[:6], '...' if len(seen) > 12 else '', seen[6:][-6:])
    print('  last status (pending, rebuilt, retired, failures):', last)
    assert verdict != 'FAIL', 'a degraded stripe was not accounted for by a rebuild'
finally:
    for p in c.procs.values():
        if p.poll() is None:
            p.send_signal(signal.SIGCONT)
    c.stop_all()
    if not os.environ.get('K106_KEEP'):  # set by k205b/live_over.py, which reads the logs and removes the tree
        subprocess.run(['rm', '-rf', str(work)])
