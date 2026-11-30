#!/usr/bin/env python3
"""K121 guard, open assumption (a): the coordinator of a guarded truncate dies after pinning and before proposing.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount on node 1, leaders on node 3.
Node 3 runs with EFS_FAULT_MEMBER_EXIT=truncate-pinned: when it has PREPAREd the exact-value pins on the other group's
lanes of the file and is about to propose the TRUNCATE entry, it ends (status 86). Nothing was proposed, so the
pins stand with no decision row.
  1. an 8 MiB file is written (its lanes spread over both groups) and closed;
  2. the truncate to 1000000 bytes runs; node 3 logs `truncate pinned ... pins=N` (N > 0) and exits;
  3. (the survivors run with EFS_FAULT_TRUNC_NO_OWN: the caller's repeat would otherwise end its own marks, K204)
     a surviving member's recovery pass finds the standing pin, DECIDEs ABORT in the coordinator group (no decision
     row existed, so nothing says COMMIT) and RESOLVEs the pin: the log line `txn-recover ... -> ABORT`;
  4. the pin is gone: the whole file is overwritten through the mount (every lane, so every pinned row is written
     by a plain writer) and fsynced within the bound, and the file reads back whole.
A pin that nothing resolved would hold the writer BUSY for good: step 4 fails by its deadline.
The caller's own repeat (same identity, new leader) may apply the truncate in step 2; that is not what is under test,
so the size after step 2 is accepted at either value and step 4 sets it back with an extending write."""
import os, re, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

DIE_NODE, MOUNT_NODE = 3, 1
SIZE = 8 << 20


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k121-pin-', dir=os.environ.get('TMPDIR')))
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1,
                    extra_env={'EFS_FAULT_MEMBER_EXIT': 'truncate-pinned'} if i == DIE_NODE
                    else {'EFS_FAULT_TRUNC_NO_OWN': '1'})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, DIE_NODE, groups=(0, 2), timeout=15)
        m = k.Mount(c, MOUNT_NODE, 'mnt')
        f = m.path / 'f'
        f.write_bytes(b'A' * SIZE)
        r = {}

        def body():
            try:
                os.truncate(f, 1000000)
                r['value'] = 'ok'
            except OSError as e:
                r['error'] = repr(e)
        t = threading.Thread(target=body)
        t.start()
        c.wait_log(DIE_NODE, r'truncate pinned ino=\d+ pins=([1-9]\d*)', timeout=60)
        pins = int(re.search(r'truncate pinned ino=\d+ pins=(\d+)', c.last_run(DIE_NODE)).group(1))
        rc = c.procs[DIE_NODE].wait(timeout=30 * k.SLOW)
        c.procs.pop(DIE_NODE)
        print(f'step 2: node {DIE_NODE} pinned {pins} lane(s) and ended with status {rc}', flush=True)
        assert rc == 86, rc
        end = time.time() + 90 * k.SLOW
        seen = None
        while time.time() < end and not seen:
            for i in (1, 2):
                got = re.findall(r'txn-recover shard=\d+ .*-> ABORT[^\n]*', c.last_run(i))
                if got:
                    seen = (i, got[0])
                    break
            time.sleep(0.5)
        assert seen, 'no recovery pass resolved the standing pin\n' + c.others(DIE_NODE)
        print(f'step 3: node {seen[0]}: {seen[1]}', flush=True)
        t.join(timeout=120 * k.SLOW)
        assert not t.is_alive(), 'the truncate caller never returned'
        print(f'step 3: truncate caller got {r}', flush=True)
        t0 = time.monotonic()
        with open(f, 'r+b') as h:
            h.write(b'B' * SIZE)
            h.flush()
            os.fsync(h.fileno())
        print(f'step 4: whole file overwritten and fsynced in {time.monotonic() - t0:.1f} s', flush=True)
        assert f.read_bytes() == b'B' * SIZE
        chk = k.Mount(c, MOUNT_NODE, 'chk')
        assert (chk.path / 'f').read_bytes() == b'B' * SIZE
        # the member that exited on purpose is left out by name (the detector never drops a silent member itself)
        k.assert_replicas_identical(c, nodes=[i for i in sorted(c.ports) if i != DIE_NODE])   # K136: the guarded applies read pins and decision rows of their own group only
        print('RESULT B: the standing pin was resolved by the recovery pass (ABORT); no lane stayed held', flush=True)
        return 0
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
