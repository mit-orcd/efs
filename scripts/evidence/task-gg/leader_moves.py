#!/usr/bin/env python3
"""K106 round 2, step 3: throughput and errors of 4 writers (create, 256 KiB write, fsync, close) for 60 s on a healthy
3-member loopback cluster while the leadership of both lane groups moves 10 times (raft-step-down, as place_leaders does).
Prints ops/s, errors, and the client log's put-early-exit, down-mark and degraded counts. K106_PULSE=1 also stops node 3
for 400 ms every 2 s (SIGSTOP/SIGCONT), as healthy_load.py does. Run on a Linux host with FUSE from the repository root:
  TMPDIR=<dir> python3 scripts/evidence/task-gg/leader_moves.py   (about 80 s). Output stays outside Git."""
import os, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

def degraded(log):
    import re
    return (len(re.findall(r'degraded acknowledgement, fragment', log)) +
            sum(int(x) for x in re.findall(r'(\d+) more degraded acknowledgements', log)))


DUR, MOVES, THREADS, SIZE = 60, 10, 4, 256 * 1024
work = Path(tempfile.mkdtemp(prefix='efs-gg-moves-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
ops, errs, lock = [0], [], threading.Lock()
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'mnt')
    root = m.path / 'moves'; root.mkdir()
    end = time.time() + DUR
    data = os.urandom(SIZE)

    def run(t):
        d = root / f't{t}'; d.mkdir(); n = 0
        while time.time() < end:
            n += 1
            try:
                fd = os.open(d / f'f{n}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                os.write(fd, data); os.fsync(fd); os.close(fd)
                with lock: ops[0] += 1
            except OSError as e:
                with lock: errs.append((t, n, e.errno))

    pulses = [0]

    def pulse():
        while time.time() < end - 2:
            time.sleep(1.6)
            os.kill(c.procs[3].pid, signal.SIGSTOP); time.sleep(0.4); os.kill(c.procs[3].pid, signal.SIGCONT)
            pulses[0] += 1
    ts = [threading.Thread(target=run, args=(i,)) for i in range(THREADS)]
    if os.environ.get('K106_PULSE') == '1':
        ts.append(threading.Thread(target=pulse))
    [t.start() for t in ts]
    moved = 0
    for j in range(MOVES):
        time.sleep(DUR / (MOVES + 1))
        try:
            k.place_leaders(c, (j % 3) + 1, groups=(0, 2), timeout=10); moved += 1
        except AssertionError as e:
            print('move', j, 'failed:', str(e)[:100])
    [t.join() for t in ts]
    log = m.text()
    print(f'pulse={os.environ.get("K106_PULSE", "0")} moves={moved} ops={ops[0]} ops/s={ops[0] / DUR:.1f} errors={len(errs)} {errs[:5]} '
          f'early_exits={log.count("put-early-exit")} put-window={log.count("stage=put-window")} '
          f'down-marks={log.count("node-waiter-cut")} dial-silent={log.count("node-dial-silent")} degraded={degraded(log)} '
          f'pulses={pulses[0]}', flush=True)
finally:
    c.stop_all()
    if not os.environ.get('K106_KEEP'):  # set by k205b/live_over.py, which reads the logs and removes the tree
        subprocess.run(['rm', '-rf', str(work)])
