#!/usr/bin/env python3
"""K133 on real daemons: abandoned-upload bodies are collected while clients stay mounted.

Three members (1 GiB quota each), two mounts, four writers: two on each mount
rewrite the same 128 KiB chunk of one file (pwrite at 0 plus fsync) for 60 s.
Every rewrite that loses the race leaves its three fragments as an abandoned
upload (REJECTED ticket, orphan record). Before K133 their collection waited
for the writer's session to be revoked, so with the mounts up 96 to 99 percent
of the store was orphan bodies (devel eeadf00d3: thousands of fragment files
per member after 60 s for 8 chunks). Now the member seals the stream's
sequence floor and deletes at once.

Checks (counts of fragment files under each member's data/, no timing):
- every pwrite/fsync/close returned 0 (a late PUT refused by a member's floor
  is never seen by a caller) and each writer completed at least one rewrite;
- the per-member fragment file count is sampled every second while the writers
  run, and its peak stays under PEAK_BOUND (the gate: on devel it grows without
  bound, about 3,000 to 4,300 files after 60 s and still rising);
- with the mounts still up the collector drains it: after
  `Abandoned uploads: pending=0` (a live count from the ledger) at most
  IDLE_BOUND files per member remain and the chunk reads back as one of the
  written patterns on the second mount; every replica of both groups holds the
  same KV (K136 detector).
Skipped (NOTRUN) without FUSE.
"""
import os, re, shutil, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, assert_replicas_identical, fuse_ok, mgmt  # noqa: E402

if not fuse_ok():
    print('K133 orphan bodies: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
CS = 128 * 1024
SECS = 60
PEAK_BOUND = 2000  # fragment files per member at any one-second sample while the writers run (devel: 12,005 after 20,444 rewrites and still rising; fix: 720 to 840 in three runs)
IDLE_BOUND = 12    # the live fragment plus a replaced object or two (branch: 1; devel: 5,768 and pending=0)
work = Path(tempfile.mkdtemp(prefix='efs-k133-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env.pop('EFS_GC_DISABLE', None)
c = Cluster(work, 'k133', [1, 2, 3], env)


def files(n):
    return sum(len(fs) for _r, _d, fs in os.walk(c.dir / f'n{n}' / 'data'))


def pending():
    rc, out = mgmt(c.env, 'status', c.ep(1))
    m = re.search(r'Abandoned uploads: pending=(\d+) ', out)
    return int(m.group(1)) if m else None


try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    mounts = [Mount(c, 1, 'ma'), Mount(c, 2, 'mb')]
    fds = [os.open(mounts[w % 2].path / 'f', os.O_WRONLY | os.O_CREAT, 0o644) for w in range(4)]
    stop = time.monotonic() + SECS
    done = [0] * 4
    bad = []

    def loop(w):
        data = bytes([w + 1]) * CS
        while time.monotonic() < stop:
            try:
                assert os.pwrite(fds[w], data, 0) == CS
                os.fsync(fds[w])
                done[w] += 1
            except OSError as e:
                bad.append((w, e.errno))
                return
    th = [threading.Thread(target=loop, args=(w,)) for w in range(4)]
    peak = [0, 0, 0]
    [t.start() for t in th]
    while any(t.is_alive() for t in th):   # sample the stores with the mounts open and the writers running
        peak = [max(p_, files(n)) for p_, n in zip(peak, (1, 2, 3))]
        time.sleep(1)
    [t.join() for t in th]
    for fd in fds:
        try:
            os.close(fd)
        except OSError as e:
            bad.append(('close', e.errno))
    assert not bad, f'a writer saw an error: {bad}'
    assert all(done), f'a writer made no progress: {done}'
    at_end = [files(n) for n in (1, 2, 3)]
    print(f'K133 writers done: rewrites={done}, fragment files per member at the end={at_end}', flush=True)
    print(f'K133 peak fragment files per member while writing: {peak} after {sum(done)} rewrites', flush=True)
    assert max(peak) <= PEAK_BOUND, f'stores grow while the mounts stay open: peak {peak} > {PEAK_BOUND} after {sum(done)} rewrites'
    # The ledger is the authority: the live count reaches zero once collection caught up.
    last = None
    for _ in range(120):
        last = pending()
        if last == 0:
            break
        time.sleep(1)
    assert last == 0, f'Abandoned uploads pending={last} (the live ledger count) after the idle'
    idle = [files(n) for n in (1, 2, 3)]
    print(f'K133 idle: pending=0, fragment files per member={idle}', flush=True)
    assert max(idle) <= IDLE_BOUND, f'orphan bodies remain with the ledger empty: {idle} > {IDLE_BOUND}'
    assert_replicas_identical(c)
    got = (mounts[1].path / 'f').read_bytes()
    assert len(got) == CS and got in {bytes([w + 1]) * CS for w in range(4)}, 'chunk is not one written pattern'
    print(f'K133 orphan bodies collected while mounted: PASS (end {at_end}, idle {idle} <= {IDLE_BOUND})')
finally:
    c.stop_all()
    if sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
