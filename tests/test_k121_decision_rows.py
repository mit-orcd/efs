#!/usr/bin/env python3
"""K121 guard: the handler retires the decision row of every guarded transaction at the INODE's shard.

Three loopback daemons (tests/k33_daemons.py, EFS_RAFT_DBG), one efs-fuse mount on node 1, leaders on node 3. An 8 MiB file
(its lanes lie in both groups, so each truncate carries pins and a decision row) is truncated N times with the sizes
alternating. The resolve list of the handler holds the pins only; the coordinator was derived from that list, so the RETIRE
went to a pin shard (the 4th entry) and the decision row at the inode shard stayed for the sweeper (reviewer: not retired
within 25 s in 3 of 5 runs).
Two more checks (the reviewer's surviving mutants R10 and R8):
  - R10 (pins not resolved after the entry): the truncate returned, and the whole file is overwritten and fsynced at
    once; a standing pin would hold the writer until the recovery pass (about 6 s); it must finish in under 3 s;
  - R8 (no ABORT decided for an entry that was never proposed): with EFS_FAULT_TRUNCATE_BEFORE_FILE set the handler
    refuses before it proposes; every attempt must decide ABORT for its transaction (`applied txn-decide ... dec=2`)
    itself, at once, so that no late copy of an entry could commit it, and the finisher's safety net (`txn-finish ... no
    decision after N ms: abort decided`, which also ends in an ABORT decision, only later) must never be needed; the caller
    gets an error and the file is untouched.
Checks, on the leader of both groups: within 10 s of the last call there are exactly N `applied txn-retire` lines, all
with the same coordinator (the inode's shard), none with a pin shard, and no recovery pass or sweeper line
(`txn-recover`, `decision-sweep`) was needed. Exit 1 on failure."""
import threading, os, re, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

N = 20
SIZE = 8 << 20


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k121-rows-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        refuse = work / 'refuse'
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, extra_env={'EFS_FAULT_TRUNCATE_BEFORE_FILE': str(refuse)})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'mnt')
        f = m.path / 'f'
        f.write_bytes(b'A' * SIZE)
        fd = os.open(f, os.O_RDWR)
        pat = r'applied txn-retire coord=(\d+) rc=-?\d+'
        # the retires of the file's creation and write come before the first truncate's `truncate pinned` line: only what
        # follows that line is counted (the log is the observable, not a time)
        pin = r'raft-host: truncate pinned ino='
        for i in range(N):
            os.ftruncate(fd, SIZE - 1 if i % 2 == 0 else SIZE)
        os.close(fd)
        deadline = time.monotonic() + 10
        while True:
            log = c.last_run(3)
            first = re.search(pin, log)
            assert first, 'no truncate was pinned: the file has no lane in the other group'
            got = re.findall(pat, log[first.start():])
            if len(got) >= N or time.monotonic() > deadline:
                break
            time.sleep(0.25)
        bad = [x for x in ('txn-recover', 'decision-sweep') if re.search(x, log)]
        print(f'{N} multi-lane truncates: {len(got)} RETIRE entries applied, coordinators {sorted(set(got))}; passes needed {bad}', flush=True)
        assert len(got) == N and len(set(got)) == 1 and not bad, (len(got), sorted(set(got)), bad)
        print('RESULT B: every decision row retired at the inode shard by the handler', flush=True)
        t0 = time.monotonic()
        with open(f, 'r+b') as h:
            h.write(b'B' * SIZE)
            h.flush()
            os.fsync(h.fileno())
        took = time.monotonic() - t0
        print(f'R10: whole file overwritten and fsynced {took:.1f} s after the last truncate', flush=True)
        assert took < 3.0, f'a writer waited {took:.1f} s: pins stood until the recovery pass'
        before = len(re.findall(r'applied txn-decide coord=\d+ dec=2 rc=', c.last_run(3)))
        refuse.write_text('1')
        res = []

        def refused():
            try:
                os.truncate(f, 1000)
                res.append('the refused truncate succeeded')
            except OSError:
                res.append(None)
        th = threading.Thread(target=refused)
        th.start()
        # the handler decides each refused attempt at once (the recovery pass, about 6 s, and the caller's error, 8 s, come
        # later): wait for the first decide, with a deadline below the recovery pass
        end = time.monotonic() + 5
        while True:
            aborts = len(re.findall(r'applied txn-decide coord=\d+ dec=2 rc=', c.last_run(3))) - before
            if aborts >= 1 or time.monotonic() > end:
                break
            time.sleep(0.05)
        assert th.is_alive(), 'the caller returned before the decide was seen'
        th.join()   # the caller's own deadline (8 s) is the window in which the finisher's safety net would have fired
        assert res == [None], res
        # the refusal stays in place: the handler retries a refused attempt, and lifting it would let that retry apply
        net = re.findall(r'txn-finish coord=\d+ no decision after \d+ ms: abort decided', c.last_run(3))
        print(f'R8: a truncate refused before its proposal decided ABORT {aborts} times within 5 s; file size {f.stat().st_size}', flush=True)
        assert aborts >= 1 and f.stat().st_size == SIZE and not net, (aborts, net)
        refuse.unlink()
        k.assert_replicas_identical(c)   # K136: pins and decision rows are read by the guarded applies
        return 0
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
