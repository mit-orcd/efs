#!/usr/bin/env python3
"""K150 on real daemons: receipt windows of a mounted, idle session are collected.

Three members, one mount. The mount creates DIRS directories with FILES files each (every create leaves an
op-id receipt in a window of the dentry shard it touched), takes a few flocks (lock windows) and opens and
closes the files (lease edges). Window rows are counted with `efs-mgmt kvdigest` on member 1 for both groups,
kinds OPID (6), WAIT_WINDOW (58), LEASE_EDGE (32) and the per-shard local rows SESS_LOCAL (14).

  python3 tests/test_k150_live_collect.py [collect|none|wide|leaderless|leaderless0|leaderless1]

collect (default): with the mount idle and still mounted, OPID, WAIT and EDGE rows fall to 0 within IDLE_S
seconds and the local rows stay (one per touched shard); a second mount killed with SIGKILL after the same
workload keeps its windows (nothing collects for a dead client: operator fence, K129 ruling).
none: only print the counts (the build before K150, the baseline of the evidence page).
wide: one mount makes WIDE_DIRS directories (their dentry shards scatter: a few thousand touched shards), then
idles; the windows must reach 0 and the sweep (touched shards, commands, ms) is printed from the mount's own
EFS_OPEN_RETRY_STATS lines, with the longest pass of the open-retry worker.
leaderless: a small workload, then members 2 and 3 are killed (no quorum, no leader in either group) for
OUT_S seconds while the mount idles, then restarted: the collector's attempts must not slow the open-retry
worker (max_pass_ms is printed and bounded) and the windows must be collected after the groups recover.
leaderless0: the same outage with no workload (nothing to sweep): a control for max_pass_ms.
leaderless1: the workload, wait until the windows are collected, then the same outage: a control for what the
worker's own duties cost in an outage on a mount that did work (no sweep is attempted during it).
Skipped (NOTRUN) without FUSE. Output: one `k150-live:` line per sample."""
import os, signal, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, fuse_ok, kv_digest  # noqa: E402
import re  # noqa: E402

if not fuse_ok():
    print('K150 live collect: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
MODE = sys.argv[1] if len(sys.argv) > 1 else 'collect'
DIRS, FILES, IDLE_S = 40, 3, 60
WIDE_DIRS, OUT_S, PASS_MAX_MS = 6000, 45, 2000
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


def stats_of(m):
    """Sweep lines and the worker's longest pass from the mount's log (EFS_OPEN_RETRY_STATS)."""
    txt = m.text()
    sweeps = re.findall(r'receipt collect rc=(-?\d+) ms=(\d+) ack_op=(\d+) ack_wait=(\d+) touched=(\d+) skipped=(\d+) commands=(\d+)', txt)
    worker = re.findall(r'open-retry worker passes=(\d+) max_pass_ms=(\d+) retry_pass=(\d+) pin_expire=(\d+) publish_idle=(\d+)', txt)
    return sweeps, worker


def report(m):
    sweeps, worker = stats_of(m)
    for s in sweeps:
        print('k150-live: sweep rc=%s ms=%s ack_op=%s ack_wait=%s touched=%s skipped=%s commands=%s' % s, flush=True)
    for w in worker:
        print('k150-live: worker passes=%s max_pass_ms=%s (retry pass %s, pin expiry %s, publish idle %s)' % w, flush=True)
    return sweeps, worker


rc = 0
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    base = counts(); say('baseline', base)
    if MODE in ('wide', 'leaderless', 'leaderless0', 'leaderless1'):
        live = Mount(c, 1, 'ma', env=dict(c.env, EFS_OPEN_RETRY_STATS='1'))
        if MODE == 'wide':
            t0 = time.time()
            for d in range(WIDE_DIRS):
                p = live.path / ('w%05d' % d)
                p.mkdir()
                os.close(os.open(p / 'f', os.O_CREAT | os.O_WRONLY, 0o644))
            print('k150-live: wide workload %d directories with one file each in %.1f s' % (WIDE_DIRS, time.time() - t0), flush=True)
        else:
            if MODE in ('leaderless', 'leaderless1'):
                workload(live, 'a')
            if MODE == 'leaderless1':
                end = time.time() + 60
                while time.time() < end and any(counts()[k] for k in ('OPID', 'WAIT', 'EDGE')):
                    time.sleep(0.5)
                end = time.time() + 15      # the sweep's own stderr line says the collection ran
                while time.time() < end and not re.search(r'receipt collect rc=0 ', live.text()):
                    time.sleep(0.25)
            for i in (2, 3):
                c.expected.add(i)
                c.stop(i, signal.SIGKILL)
            print('k150-live: members 2 and 3 killed; no quorum for %d s' % OUT_S, flush=True)
        busy = counts() if MODE == 'wide' else None
        if busy:
            say('after-workload', busy)
        if MODE != 'wide':
            time.sleep(OUT_S)
            for i in (2, 3):
                c.expected.discard(i)
                c.start(i)
            for i in (2, 3):
                c.wait_log(i, r'raft-host', timeout=60)
            print('k150-live: members 2 and 3 restarted', flush=True)
        t0 = time.time(); idle = busy or counts()
        while time.time() - t0 < (180 if MODE == 'wide' else 120):
            time.sleep(0.5)
            try:
                idle = counts()
            except Exception:
                continue
            if not (idle['OPID'] or idle['WAIT'] or idle['EDGE']):
                break
        say('idle-%ds' % int(time.time() - t0), idle)
        live.close()
        live.log.close()
        sweeps, worker = report(live)
        ok = not (idle['OPID'] or idle['WAIT'] or idle['EDGE']) and bool(worker) and \
            max(int(w[1]) for w in worker) <= PASS_MAX_MS and (MODE in ('leaderless0', 'leaderless1') or any(s[0] == '0' for s in sweeps))
        if MODE == 'wide':
            ok = ok and any(int(s[4]) >= 2000 for s in sweeps)
        print('k150-live: %s %s' % (MODE, 'PASS' if ok else 'FAIL'), flush=True)
        sys.exit(0 if ok else 1)
    live = Mount(c, 1, 'ma')
    workload(live, 'a')
    busy = counts(); say('after-workload', busy)
    t0 = time.time(); idle = busy
    while time.time() - t0 < IDLE_S:
        time.sleep(0.5)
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
