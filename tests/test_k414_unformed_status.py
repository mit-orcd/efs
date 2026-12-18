#!/usr/bin/env python3
"""K414 arm (b): a mount started before the export exists serves within a few seconds of the export's creation.

Three private daemons on loopback (tests/k33_daemons.py, EFS_FAULTS build). Members 2 and 3 join and wait
for formation; the export is not ready (kv_has_root=0) until `efs-mgmt raft-mkfs` runs. Member 1 holds its first
RAFT_STATUS (EFS_FAULT_HOLD_REQUEST_FILE, message 97) and is first in the client's node order, so a mount started
before mkfs asks it first and never gets an answer. The mount is started in the foreground (-f); 10 s after it starts,
the test runs raft-mkfs on member 1 (a scenario step, not a product timer). Oracle: the mount serves within 5 s of
raft-mkfs returning. Devel waits out the held member's 30 s receive bound per attempt, so it serves about 20 s after
mkfs; the fix re-asks the other members every 100 ms and serves at once.
Times are printed. The held member is released through its fifo; no lazy unmount (a mount that will not unmount
fails the run, naming its pid and command line).
Skipped (NOTRUN, exit 77) without /dev/fuse, fusermount3 or efs-fuse.
"""
import os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons
from k33_daemons import Cluster, fuse_ok, mgmt, tool

if not fuse_ok():
    print('K414 unformed status: NOTRUN (FUSE unavailable)')
    raise SystemExit(77)

MKFS_TO_SERVE_BOUND_S = 5.0    # the oracle: a few seconds after the export exists
MKFS_AFTER_MOUNT_S = 10.0      # the scenario: mkfs runs this long after the mount starts
WAIT_CAP_S = 120.0
work = Path(tempfile.mkdtemp(prefix='efs-k414b-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'k414b', [1, 2, 3], env)
gate = work / 'hold-gate'
fifo = work / 'hold-fifo'

try:
    c.start(1, extra_env={'EFS_FAULT_HOLD_REQUEST_FILE': str(gate)})
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (2, 3):
        c.wait_log(1, r'membership: joining store .* at %s waits for formation' % re.escape(c.ep(i)))
    os.mkfifo(fifo)
    gate.write_text(f'97 -1 0 {fifo}\n')
    mnt = c.mnt / 'mnt-b'
    mnt.mkdir(parents=True)
    logp = work / 'b.log'
    t_mount = time.monotonic()
    with open(logp, 'w') as lg:
        p = subprocess.Popen([str(k33_daemons.FUSE), c.ep(2), str(mnt), '-f', '-ofsname=none,subtype=efs-fuse'],
                             stdout=lg, stderr=subprocess.STDOUT, env=c.env)
        while time.monotonic() - t_mount < MKFS_AFTER_MOUNT_S:
            if p.poll() is not None:
                break
            time.sleep(0.05)
        t_mkfs = time.monotonic()
        rc, text = mgmt(c.env, 'raft-mkfs', c.ep(1))
        mkfs_ok = rc == 0 and 'rc=0' in text
        served = None
        end = time.monotonic() + WAIT_CAP_S
        while time.monotonic() < end:
            if os.path.ismount(mnt):
                served = time.monotonic() - t_mkfs
                break
            if p.poll() is not None:
                break
            time.sleep(0.05)
    held = 'holds type=97' in c.log(1)
    released = False
    if held and not gate.exists():
        def release():
            with open(fifo, 'w') as f:
                f.write('x')
        th = threading.Thread(target=release, daemon=True)
        th.start()
        th.join(10)
        released = not th.is_alive()
    startup = [l for l in logp.read_text(errors='replace').splitlines()
               if l.startswith(('Discovered', 'fetching', 'meta:', 'ERROR', 'Could not'))][:8]
    print(f'K414 unformed: mkfs ok={mkfs_ok} ({text.strip()[:80]!r}); held={held} released={released}')
    print(f'K414 unformed: serve after mkfs = {None if served is None else round(served, 2)} s; '
          f'mount exit = {p.poll()}')
    for line in startup:
        print('   |', line)
    if served is not None:
        r = subprocess.run([tool('fusermount3'), '-u', str(mnt)], capture_output=True, text=True, timeout=60)
        try:
            p.wait(timeout=60)
        except subprocess.TimeoutExpired:
            pass
        if os.path.ismount(mnt) or p.poll() is None:
            cmd = Path(f'/proc/{p.pid}/cmdline').read_bytes().replace(b'\0', b' ').decode() \
                if Path(f'/proc/{p.pid}').exists() else ''
            raise AssertionError(f'mount did not unmount (pid {p.pid}, cmd {cmd!r}, fusermount3 rc {r.returncode})')
    assert mkfs_ok, ('raft-mkfs failed', rc, text)
    assert served is not None and served <= MKFS_TO_SERVE_BOUND_S, \
        f'mount served {served} s after raft-mkfs (bound {MKFS_TO_SERVE_BOUND_S} s); exit {p.poll()}'
    print('K414 unformed: PASS, serves within', MKFS_TO_SERVE_BOUND_S, 's of raft-mkfs')
finally:
    c.stop_all()
    print('K414 unformed evidence:', work)
    if c.notes:
        print('K414 unformed: unmount notes', c.notes)
        raise SystemExit(1)
