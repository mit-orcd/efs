#!/usr/bin/env python3
"""K150 on real daemons: receipt windows of a mounted, idle session are collected.

Three members, one mount. The mount creates DIRS directories with FILES files each (every create leaves an
op-id receipt in a window of the dentry shard it touched), takes a few flocks (lock windows) and opens and
closes the files (lease edges). Window rows are counted with `efs-mgmt kvdigest` on member 1 for both groups,
kinds OPID (6), WAIT_WINDOW (58), LEASE_EDGE (32) and the per-shard local rows SESS_LOCAL (14).

  python3 tests/test_k150_live_collect.py [collect|none]

collect (default): with the mount idle and still mounted, OPID, WAIT and EDGE rows fall to 0 within IDLE_S
seconds and the local rows stay (one per touched shard); a second mount killed with SIGKILL after the same
workload keeps its windows (nothing collects for a dead client: operator fence, K129 ruling).
none: only print the counts (the build before K150, the baseline of the evidence page).
Skipped (NOTRUN) without FUSE. Output: one `k150-live:` line per sample."""
import os, signal, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, fuse_ok, kv_digest  # noqa: E402

if not fuse_ok():
    print('K150 live collect: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
MODE = sys.argv[1] if len(sys.argv) > 1 else 'collect'
DIRS, FILES, IDLE_S = 40, 3, 60
KINDS = {'OPID': 6, 'WAIT': 58, 'EDGE': 32, 'LOCAL': 14}
work = Path(tempfile.mkdtemp(prefix='efs-k150-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'k150', [1, 2, 3], env)


def counts():
    out = dict.fromkeys(KINDS, 0)
    for g in (0, 2):
        d = kv_digest(c, 1, g)
        if d:
            for name, k in KINDS.items():
                out[name] += d['kinds'].get(k, (0, ''))[0]
    return out


def say(tag, n):
    print('k150-live: %s %s' % (tag, ' '.join('%s=%d' % (k, n[k]) for k in KINDS)), flush=True)


def workload(m, tag):
    import fcntl
    for d in range(DIRS):
        p = m.path / ('%s%03d' % (tag, d))
        p.mkdir()
        for f in range(FILES):
            fd = os.open(p / ('f%d' % f), os.O_CREAT | os.O_WRONLY, 0o644)
            if d % 8 == 0:
                fcntl.flock(fd, fcntl.LOCK_EX)
                fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


rc = 0
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    base = counts(); say('baseline', base)
    live = Mount(c, 1, 'ma')
    workload(live, 'a')
    busy = counts(); say('after-workload', busy)
    t0 = time.time(); idle = busy
    while time.time() - t0 < IDLE_S:
        time.sleep(2)
        idle = counts()
        if MODE == 'collect' and not (idle['OPID'] or idle['WAIT'] or idle['EDGE']):
            break
    say('idle-%ds' % int(time.time() - t0), idle)
    if MODE == 'collect':
        ok = not (idle['OPID'] or idle['WAIT'] or idle['EDGE']) and idle['LOCAL'] > base['LOCAL']
        print('k150-live: live session %s' % ('PASS: windows collected, local rows kept' if ok else 'FAIL'), flush=True)
        rc |= 0 if ok else 1
        dead = Mount(c, 2, 'mb')
        workload(dead, 'b')
        before_kill = counts(); say('dead-before-kill', before_kill)
        dead.p.send_signal(signal.SIGKILL)
        dead.p.wait()
        dead.lazy('killed on purpose')
        time.sleep(10)
        after = counts(); say('dead-10s-after-kill', after)
        ok = after['OPID'] > 0
        print('k150-live: killed session %s' % ('PASS: its windows stay until an operator fence' if ok else 'FAIL'), flush=True)
        rc |= 0 if ok else 1
finally:
    c.stop_all()
sys.exit(rc)
