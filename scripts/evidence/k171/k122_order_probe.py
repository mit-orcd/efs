#!/usr/bin/env python3
"""What an application sees when the metadata leader accepts REPORTs and answers none, and the file's background
REPORT took the publication slot before close() asked for it. The setup of tests/test_k122_late_report.py (3 members,
EFS_FAULTS efsd, node 3 leads both groups and holds every REPORT); the order is forced by a pause between pwrite and
close, longer than the 10 ms after which the end of a write kicks the background REPORT. Evidence only, not a test.

usage, from the root of a built tree: python3 k122_order_probe.py [--gap 0.3] [--probe]
  without --probe: print the result of the first close and, while REPORT copies are still held, the client threads
  inside a REPORT (gdb). With --probe: then time a second write, fsync and close of the same file and a write and close
  of another file. Ends within about 200 s."""
import argparse, os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
root = Path.cwd()
ap = argparse.ArgumentParser()
ap.add_argument('--gap', type=float, default=0.3)
ap.add_argument('--probe', action='store_true')
a = ap.parse_args()
del sys.argv[1:]  # the test module reads its mode from there
sys.path.insert(0, str(root / 'tests'))
import k33_daemons as k  # noqa: E402
import test_k122_late_report as t122  # noqa: E402
work = Path(tempfile.mkdtemp(prefix='efs-k122p-', dir=os.environ.get('TMPDIR')))
L = t122.layout(work)
hold, fifo = work / 'hold', work / 'release'
os.mkfifo(fifo)
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
held_line = 'EFS_FAULT_HOLD_REQUEST_FILE holds type=%d' % L['report']
over = threading.Event()
t0 = [0.0]


def say(text):
    print(f'+{time.monotonic() - t0[0]:7.2f}s {text}', flush=True)


def arm():
    hold.write_text(f"{L['report']} -1 0 {fifo}\n")


def rearm():  # every REPORT stays held: arm again each time one more is held
    n = 0
    while not over.is_set():
        now = c.last_run(3).count(held_line)
        if now > n:
            n = now
            arm()
            say(f'node 3 holds REPORT copy {n}')
        over.wait(0.05)


def timed(what, fn):
    s = time.monotonic()
    try:
        fn()
        res = 'ok'
    except OSError as e:
        res = f'errno {e.errno} ({os.strerror(e.errno)})'
    say(f'{what}: {res} after {time.monotonic() - s:.2f} s')


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1,
                extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(hold)} if i == 3 else None)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=15)
    m = k.Mount(c, 1, 'mnt')
    f = m.path / 'f'
    t0[0] = time.monotonic()
    arm()
    threading.Thread(target=rearm, daemon=True).start()
    fd = os.open(f, os.O_WRONLY | os.O_CREAT, 0o644)
    os.pwrite(fd, b'A' * t122.CS, 0)
    time.sleep(a.gap)  # forces the order; the product code is unchanged
    if held_line not in c.last_run(3):
        # The chunk's PUT had not landed 10 ms after the write, so the background pass had nothing to send.
        say('order not forced: no REPORT before close(); run again')
        os.close(fd)
        sys.exit(3)
    timed('first close()', lambda: os.close(fd))
    if not a.probe:
        bt = subprocess.run(['gdb', '-p', str(m.p.pid), '-batch', '-ex', 'thread apply all bt'],
                            capture_output=True, text=True, timeout=60).stdout
        for th in re.split(r'\n(?=Thread )', bt):
            if 'report_dirty_ino' in th:
                print(th.strip(), flush=True)
        say('backtraces taken')
    else:
        box = {}
        timed('same file: open', lambda: box.update(fd=os.open(f, os.O_WRONLY)))
        timed('same file: second pwrite', lambda: os.pwrite(box['fd'], b'B' * t122.CS, 0))
        timed('same file: fsync', lambda: os.fsync(box['fd']))
        timed('same file: close', lambda: os.close(box['fd']))
        timed('other file: open', lambda: box.update(g=os.open(m.path / 'g', os.O_WRONLY | os.O_CREAT, 0o644)))
        timed('other file: pwrite', lambda: os.pwrite(box['g'], b'C' * t122.CS, 0))
        timed('other file: close', lambda: os.close(box['g']))
    print('--- client log', flush=True)
    for line in m.text().splitlines():
        if re.search('report-|flush-meta|inode-rpc: (retry|slow)|write', line):
            print(line, flush=True)
finally:
    over.set()
    if hold.exists():
        hold.unlink()
    try:
        os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))  # held copies read EOF and run
    except OSError:
        pass
    c.stop_all()
    print(f'kept {work}', flush=True)
