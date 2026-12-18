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
  the abandoned and superseded queues and each reclaim journal drain, at most
  IDLE_BOUND files per member remain and the chunk reads back as one of the
  written patterns on the second mount; every replica of both groups holds the
  same KV (K136 detector).
Skipped (NOTRUN) without FUSE.
"""
import os, re, shutil, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, assert_replicas_identical, fuse_ok, MGMT, NO_COPY  # noqa: E402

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


def collect_status(node, command, deadline):
    left = deadline - time.monotonic()
    assert left > 0, 'original idle deadline expired'
    reply = subprocess.run([str(MGMT), command, c.ep(node)], env=c.env, **NO_COPY,
                           capture_output=True, text=True, timeout=min(60, left))
    assert reply.returncode == 0, (node, command, reply.stdout, reply.stderr)
    return reply.stdout


def pending(deadline):
    total = 0
    placements = []
    for node in (1, 2, 3):
        output = collect_status(node, 'status', deadline)
        counts = re.search(r'Abandoned uploads: pending=(\d+) \(group 0: (\d+), group 2: (\d+)\);', output)
        assert counts, ('missing abandoned-upload counters', node, output)
        current, group0, group2 = map(int, counts.groups())
        assert current == group0 + group2, (node, counts.groups())
        total = max(total, current)
        leaders = {}
        for member, detail in re.findall(r'^  node (\d+): leads (.*)$', output, re.M):
            for group in re.findall(r'group ([02]) \(term \d+\)', detail):
                assert group not in leaders, (node, group, output)
                leaders[group] = int(member)
        placements.append(leaders)
    leaders = placements[0]
    confirmed = set(leaders) == {'0', '2'} and all(view == leaders for view in placements)
    return total, leaders if confirmed else {}


def superseded_drained(deadline, leaders):
    # In this three-member placement every node hosts both groups, but the
    # collection-pass sample flag is set only on their current leaders.
    sampled = set()
    drained = True
    for node in (1, 2, 3):
        output = collect_status(node, 'gc-status', deadline)
        rows = re.findall(r'^group=(\d+) sampled=([01]) pending_estimate=(\d+) reap_seen=\d+ orphan_seen=\d+ capped=([01]) ', output, re.M)
        assert len(rows) == 2 and {row[0] for row in rows} == {'0', '2'}, (node, output)
        sampled.update(g for g, flag, _, _ in rows if flag == '1' and leaders.get(g) == node)
        journal = re.search(r'^reclaim_state=(\S+) reclaim_accepted=(\d+) reclaim_deleted=(\d+) ', output, re.M)
        pending_bytes = re.search(r'\breclaim_pending_bytes=(\d+) ', output)
        assert journal and pending_bytes and journal[1] == 'ok', (node, output)
        errors = {}
        for field in ('delete_errors', 'mismatches', 'sweep_errors', 'reap_errors', 'ack_errors', 'scan_errors', 'missing_exports'):
            value = re.search(rf'\b{field}=(\d+)\b', output)
            assert value, (node, field, output)
            errors[field] = int(value[1])
        assert not any(errors.values()), (node, errors, output)
        if any(int(n) or int(cap) for _, _, n, cap in rows) or int(journal[2]) != int(journal[3]) or int(pending_bytes[1]):
            drained = False
        print('K133 collector', node, rows, 'journal', journal.groups(), pending_bytes[1], errors, flush=True)
    return drained and sampled == {'0', '2'}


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
                n = os.pwrite(fds[w], data, 0)
                if n != CS:   # a short count must fail the cell, not end this writer silently
                    bad.append((w, f'short pwrite {n} != {CS}'))
                    return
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
    # Await both ways that rewriting a chunk retires a stored body.
    last = None
    drained = False
    deadline = time.monotonic() + 120
    for _ in range(120):
        if time.monotonic() >= deadline:
            break
        last, leaders = pending(deadline)
        drained = last == 0 and superseded_drained(deadline, leaders)
        if drained or time.monotonic() >= deadline:
            break
        time.sleep(min(1, max(0, deadline - time.monotonic())))
    assert last == 0, f'Abandoned uploads pending={last} (the live ledger count) after the idle'
    assert drained, 'superseded GC and reclaim did not drain within the original idle window'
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
