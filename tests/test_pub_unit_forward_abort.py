#!/usr/bin/env python3
"""A W77 publication unit whose forwarded PREPARE batch is refused after it
applied is aborted at once, not left to the recovery scan (F1 follow-up,
found by tests/test_d4_plateau.py over 30 minutes: three rewrites EIO).

Background: a multi-chunk write publishes as one cross-group transaction.
The node running the REPORT proposes the PREPAREs of the group it leads
locally (their verdicts come back through counted refs) and forwards the
other group's TXN_BATCH to that group's leader, whose answer is the
batch's verdict. A TXN_BATCH applies each PREPARE on its own, so a refused
batch can still have installed intents. When the forwarded batch was the
first one submitted, the refusal left no ref, the unit skipped its ABORT,
and the intents stayed undecided until the 5 s recovery scan
(`txn-recover ... -> ABORT`); the client's next publication of the inode
(a new id after STALE) was BUSY for that long and its 8 s budget ran out.

Three efsd of the EFS_FAULTS build and one efs-fuse on loopback (free
ports, stores under TMPDIR). EFS_FAULT_FWD_TXN_STALE=<dir> makes a leader
answer the next forwarded TXN_BATCH STALE after it applied, once per flag
file <dir>/stale-<node id>. Members 2 and 3 lead the two groups, so the REPORT, which
runs on member 1, forwards both batches. The client sends a REPORT to the member
that last answered it (K395), so each round creates and writes its file while member 1 leads both groups and moves
both away before the fsync(); a round whose REPORT did not run on member 1 makes the run NOTRUN. For each of ROUNDS fresh 1 MiB files (8 chunks, a TXN_BATCH on both
groups) the leader of the file's chunk-0 group, whose batch is the first one submitted, is armed (one member
per fsync: two refusals in one fsync are K152, tests/test_k152_double_stale.py). The file is written and
fsynced, and the test checks per round: the hook fired once, the refused unit was followed by its DECIDE ABORT
(without the abort of d7a6eed7e it waits for the 5 s recovery scan), write+fsync took under BOUND_S, the file
reads back exact; at the end no intent or staged publication is left on any member. On the
unfixed server a round whose first batch is the forwarded one leaves the
intents and fails EIO or over the bound (5 of 5 runs fail with the fix of
`d7a6eed7e` reverted; 6 of 6 pass with it).
Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import (Cluster, EFSD, MGMT, SLOW, Mount, assert_replicas_identical, fuse_ok,  # noqa: E402
                         kv_digest, payload, place_leaders)
from pub_unit_setup import batch_groups, forwardable  # noqa: E402

for b in (EFSD, MGMT):
    if not b.exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('publication unit forward abort: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
ROUNDS = 12
BOUND_S = 3.0 * SLOW
SIZE = 1024 * 1024
# Writes stdin's bytes, says so, then fsyncs on the next line and answers with the errno.
WRITER = '''import os, sys
data = sys.stdin.buffer.read(int(sys.argv[2]))
f = open(sys.argv[1], 'r+b')
f.write(data)
f.flush()
print('written', flush=True)
sys.stdin.buffer.readline()
try:
    os.fsync(f.fileno())
    print(0, flush=True)
except OSError as e:
    print(e.errno, flush=True)
f.close()
'''
work = Path(tempfile.mkdtemp(prefix='efs-pufa-', dir=os.environ.get('TMPDIR')))
flags = work / 'flags'
flags.mkdir()
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_FAULT_FWD_TXN_STALE'] = str(flags)
env['EFS_RAFT_DBG'] = '1'   # every applied DECIDE is logged
t0 = time.time()

c = Cluster(work, 'c', [1, 2, 3], env)
mounts = []
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    ids = [c.node_id(i) for i in (1, 2, 3)]
    # A REPORT runs on member 1 (the lowest id): it must lead neither group, so that it forwards both batches.
    # place_leaders waits through documented transfer refusals before the measured workload; the 12 rounds and
    # 3-second bound stay unchanged.
    place_leaders(c, 1)
    m = Mount(c, 1, 'mnt')
    mounts.append(m)
    took = []
    aborts = lambda: len(re.findall(r'applied txn-decide coord=\d+ dec=2', c.log(1)))   # noqa: E731
    reports = lambda: [c.log(i).count('raft-host: report count=8') for i in (1, 2, 3)]   # noqa: E731
    for r in range(ROUNDS):
        place_leaders(c, 1)   # member 1 answers the create
        d = m.path / f'd{r}'
        d.mkdir()
        # The create is not part of the measured unit. The file's chunk-0 group is the first batch the unit
        # submits; its leader is the one armed, so the refusal leaves no ref and only the F1 abort
        # (`k == 0 && batch.submitted`) decides the intents. Both groups carry a TXN_BATCH (else the fault is silent).
        name = next(n for n in (forwardable(d / f'f{k}') for k in range(256)) if n)
        chunk0 = batch_groups(name.stat().st_ino)[0]
        before = aborts()
        ran = reports()
        data = payload(name.name, SIZE)
        # a separate process holds the file: a close of an inherited copy of the descriptor (efs-mgmt children) REPORTs
        writer = subprocess.Popen([sys.executable, '-c', WRITER, str(name), str(SIZE)], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE)
        start = time.time()
        writer.stdin.write(data)
        writer.stdin.flush()
        assert writer.stdout.readline() == b'written\n'
        wrote = time.time() - start
        place_leaders(c, 2, groups=(0,))
        place = place_leaders(c, 3, groups=(2,))
        assert place == {0: ids[1], 2: ids[2]}, f'leaders are not on members 2 and 3: {place}'
        (flags / f'stale-{place[chunk0]}').write_text('1\n')
        start = time.time()
        writer.stdin.write(b'\n')
        writer.stdin.flush()
        assert writer.stdout.readline() == b'0\n', f'round {r}: fsync failed'
        took.append(round(wrote + time.time() - start, 2))
        writer.stdin.close()
        assert writer.wait() == 0, f'writer exited {writer.returncode}'
        ran = [b - a for a, b in zip(ran, reports())]
        if not ran[0] or any(ran[1:]):
            print(f'publication unit forward abort: NOTRUN (round {r}: the REPORT did not stay on member 1: '
                  f'REPORTs per member {ran})')
            sys.exit(0)
        for nid in ids:
            (flags / f'stale-{nid}').unlink(missing_ok=True)
        fired = sum(c.log(i).count('fault: EFS_FAULT_FWD_TXN_STALE') for i in (1, 2, 3))
        assert fired == r + 1, f'round {r}: the hook fired {fired - r} times, want once'
        # The unit's refusal was followed at once by its ABORT (not left to the 5 s recovery scan).
        assert aborts() > before, f'round {r}: the refused unit was not aborted by its REPORT'
        assert name.read_bytes() == data, f'{name} differs'
    slow = [(r, s) for r, s in enumerate(took) if s > BOUND_S]
    assert not slow, f'write+fsync over {BOUND_S} s after a refused forwarded PREPARE batch: {slow} ' \
                     f'(all: {took})'
    assert_replicas_identical(c)
    for i in (1, 2, 3):
        for g in (0, 2):
            k = kv_digest(c, i, g)['kinds']
            assert not k.get(8, (0,))[0] and not k.get(52, (0,))[0], f'intents or stages left on member {i} group {g}: {k}'
    print(f'{ROUNDS} rounds, each with the first forwarded PREPARE batch refused after it applied and aborted at once; '
          f'write+fsync max {max(took)} s <= {BOUND_S}, no intent or stage left, files exact PASS')
finally:
    for mt in mounts:
        mt.close()
    c.stop_all()
    if os.environ.get('EFS_PUFA_KEEP') or sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        shutil.rmtree(work, ignore_errors=True)
print(f'publication unit forward abort: PASS ({time.time() - t0:.1f} s)')
