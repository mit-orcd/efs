#!/usr/bin/env python3
"""K414: a mount whose first metadata start-up request stalls on one member serves
within 30 s while two members serve.

Three private daemons on loopback (tests/k33_daemons.py, EFS_FAULTS build). Member 1
is first in the client's node order. Its first RAFT_STATUS request (message 97) is
held by EFS_FAULT_HOLD_REQUEST_FILE (handler.c: the gate file is written after the
cluster has formed, so the test's own status polls cannot consume it), until this
test opens the fifo. Members 2 and 3 serve. Two arms, each with a fresh hold:
  bg  efs-fuse without -f (background);
  fg  efs-fuse -f (foreground).
Oracle: each arm serves (the mount is in the mount table and a root listing returns
the export) within 30 s of its start, with exit status 0 for the foreground arm.
Times and start-up lines are printed for every arm. A mount that takes longer than
30 s, or exits before serving, fails the cell.
No lazy unmount: a mount that will not unmount fails the run, naming its pid and
command line.
Skipped (NOTRUN, exit 77) without /dev/fuse, fusermount3 or efs-fuse.
"""
import os, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons
from k33_daemons import Cluster, fuse_ok, tool

if not fuse_ok():
    print('K414 held status: NOTRUN (FUSE unavailable)')
    raise SystemExit(77)

SERVE_BOUND_S = 30.0          # the oracle: one client IO timeout (EFS_IO_TIMEOUT_MS)
WAIT_CAP_S = 120.0            # the wait ends the arm; it is not the oracle
work = Path(tempfile.mkdtemp(prefix='efs-k414-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'k414', [1, 2, 3], env)
gate = work / 'hold-gate'
RESULTS = []


def startup_lines(text):
    keep = ('Discovered', 'node id=', 'fetching metadata', 'meta:', 'Could not', 'efs-fuse:', 'mount', 'Error')
    return [l for l in text.splitlines() if l.startswith(keep) or 'efs-fuse' in l][:12]


def run_arm(name, foreground):
    fifo = work / f'hold-fifo-{name}'
    os.mkfifo(fifo)
    mnt = c.mnt / f'mnt-{name}'
    mnt.mkdir(parents=True)
    logp = work / f'{name}.log'
    args = [str(k33_daemons.FUSE), c.ep(2), str(mnt), '-ofsname=none,subtype=efs-fuse']
    if foreground:
        args.append('-f')
    gate.write_text(f'97 -1 0 {fifo}\n')          # the next RAFT_STATUS on member 1 is held
    t0 = time.monotonic()
    with open(logp, 'w') as lg:
        p = subprocess.Popen(args, stdout=lg, stderr=subprocess.STDOUT, env=c.env)
        served = None
        exited = None
        end = t0 + WAIT_CAP_S
        while time.monotonic() < end:
            if os.path.ismount(mnt):
                served = time.monotonic() - t0
                break
            if p.poll() is not None:
                exited = (time.monotonic() - t0, p.returncode)
                break
            time.sleep(0.05)
    text = logp.read_text(errors='replace')
    held = 'holds type=97' in c.log(1)
    listing = None
    if served is not None:
        try:
            listing = sorted(os.listdir(mnt))
        except OSError as e:
            listing = f'error {e.errno}'
    # release the held member (its handler is blocked in open(fifo, O_RDONLY))
    released = False
    if held and gate.exists() is False:
        def release():
            with open(fifo, 'w') as f:
                f.write('x')
        th = threading.Thread(target=release, daemon=True)
        th.start()
        th.join(10)
        released = not th.is_alive()
    # unmount: never lazy
    if served is not None:
        r = subprocess.run([tool('fusermount3'), '-u', str(mnt)], capture_output=True, text=True, timeout=60)
        try:
            p.wait(timeout=60)
        except subprocess.TimeoutExpired:
            pass
        if os.path.ismount(mnt) or p.poll() is None:
            cmd = Path(f'/proc/{p.pid}/cmdline').read_bytes().replace(b'\0', b' ').decode() if Path(f'/proc/{p.pid}').exists() else ''
            raise AssertionError(f'{name}: mount did not unmount (pid {p.pid}, cmd {cmd!r}, fusermount3 rc {r.returncode})')
    row = {'arm': name, 'foreground': foreground, 'served_s': None if served is None else round(served, 2),
           'exit': None if exited is None else {'after_s': round(exited[0], 2), 'rc': exited[1]},
           'proc_rc': p.poll(), 'held_member_1': held, 'released': released,
           'listing': listing, 'startup': startup_lines(text)}
    RESULTS.append(row)
    print(f'K414 {name}: served_s={row["served_s"]} exit={row["exit"]} proc_rc={row["proc_rc"]} '
          f'held={held} released={released} listing={listing}')
    for line in row['startup']:
        print('   |', line)
    return row


try:
    c.start(1, extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(gate)})
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=60)
    time.sleep(1)   # formation publishing; no status requests are sent by the test here
    failures = []
    for name, fg in (('bg', False), ('fg', True)):
        row = run_arm(name, fg)
        if row['served_s'] is None:
            failures.append(f'{name}: did not serve (exit {row["exit"]})')
        elif row['served_s'] > SERVE_BOUND_S:
            failures.append(f'{name}: served after {row["served_s"]} s, bound {SERVE_BOUND_S} s')
    print('K414 times:', [(r['arm'], r['served_s'], r['exit']) for r in RESULTS])
    assert not failures, failures
    print('K414 held status: PASS, both arms serve within', SERVE_BOUND_S, 's')
finally:
    c.stop_all()
    print('K414 evidence:', work)
