#!/usr/bin/env python3
"""K121 guard, open assumption (b): an entry delivered twice changes nothing the second time.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one efs-fuse mount on node 1, leaders on node 3.
Node 3 runs with EFS_FAULT_DUP_ENTRY_FILE: while that file exists, the first guarded entry that commits (the truncate
entry, the guarded unlink entry, or the guarded DECIDE of an unlink transaction) is proposed once more, byte for byte,
as a leader change that re-delivers an entry would (the file is removed first, so it happens once). This is the same
bytes in the log twice, not a real leader change.
  1. truncate: an 8 MiB file (its lanes lie in both groups, so the entry carries a transaction and pins) is truncated to
     1000000 bytes with the duplicate armed. The caller gets OK, the file is 1000000 bytes of 'A', the entry was applied
     twice (`applied truncate-lazy ... rc=0` twice for the inode: the second answers from the receipt, no second effect),
     and nothing stays pinned (the whole file is overwritten and fsynced at once).
  2. unlink: 8 one-megabyte files (8 lanes each, one link) are unlinked one by one with the duplicate armed each time.
     The caller gets OK, the name is gone, the duplicate answered OK (`fault duplicate entry ... rc=0`). The even files
     take the single guarded entry (`applied unlink-guard` twice: the second answers from the receipt), the odd ones are
     sent down the transaction path by EFS_FAULT_UNLINK_TXN_FILE (a file whose dentry lies in the other group takes it
     by itself) and take the guarded DECIDE (`applied decide-guard` twice, both rc=0: the second finds COMMIT).
  3. a new file is written, fsynced and unlinked afterwards: no pin or decision is left standing."""
import os, re, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

DUP_NODE, MOUNT_NODE = 3, 1
SIZE = 8 << 20


def count(c, pat):
    return len(re.findall(pat, c.last_run(DUP_NODE)))


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k121-dup-', dir=os.environ.get('TMPDIR')))
    gate = work / 'dup'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env['EFS_RAFT_DBG'] = '1'
    force = work / 'force_txn'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1,
                    extra_env={'EFS_FAULT_DUP_ENTRY_FILE': str(gate),
                               'EFS_FAULT_UNLINK_TXN_FILE': str(force)} if i == DUP_NODE else None)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, DUP_NODE, groups=(0, 2), timeout=15)
        m = k.Mount(c, MOUNT_NODE, 'mnt')
        f = m.path / 'f'
        f.write_bytes(b'A' * SIZE)
        gate.write_text('1')
        os.truncate(f, 1000000)
        c.wait_log(DUP_NODE, r'fault duplicate entry truncate rc=0', timeout=30)
        assert f.stat().st_size == 1000000 and f.read_bytes() == b'A' * 1000000
        ino = os.stat(f).st_ino
        n = count(c, rf'applied truncate-lazy index=\d+ ino={ino} .* rc=0')
        assert n == 2, f'truncate entry applied {n} times, want 2'
        print('step 1: truncate entry delivered twice, applied twice (second from the receipt), size 1000000', flush=True)
        with open(f, 'r+b') as h:
            h.write(b'B' * SIZE)
            h.flush()
            os.fsync(h.fileno())
        assert f.read_bytes() == b'B' * SIZE
        print('step 1: nothing pinned: the whole file overwritten and fsynced', flush=True)

        single = txn = 0
        for i in range(8):
            g = m.path / f'u{i}'
            g.write_bytes(b'U' * (1 << 20))
            before_s = count(c, r'applied unlink-guard index=\d+ parent=\d+ name=u%d\b' % i)
            before_d = count(c, r'applied decide-guard ino=\d+ rc=0')
            if i % 2:
                force.write_text('1')   # the fault hook sends this one down the transaction path
            else:
                force.unlink(missing_ok=True)
            gate.write_text('1')
            os.unlink(g)
            c.wait_log(DUP_NODE, r'fault duplicate entry (unlink-guard|decide-guard) rc=0', timeout=30)
            assert not g.exists()
            s2 = count(c, r'applied unlink-guard index=\d+ parent=\d+ name=u%d\b' % i) - before_s
            d2 = count(c, r'applied decide-guard ino=\d+ rc=0') - before_d
            if s2:
                assert s2 == 2, f'u{i}: guarded unlink entry applied {s2} times'
                single += 1
            else:
                assert d2 == 2, f'u{i}: guarded DECIDE applied {d2} times (want 2)'
                txn += 1
            gate.unlink(missing_ok=True)
        print(f'step 2: 8 unlinks with a duplicate each: {single} on the single guarded entry, {txn} on the guarded DECIDE', flush=True)
        assert single == 4 and txn == 4, (single, txn)
        h2 = m.path / 'after'
        h2.write_bytes(b'C' * SIZE)
        with open(h2, 'rb') as r:
            os.fsync(r.fileno())
        os.unlink(h2)
        assert not h2.exists()
        print('step 3: a new file written, fsynced and unlinked: nothing left pinned', flush=True)
        k.assert_replicas_identical(c)   # K136: the guarded applies read pins and decision rows of their own group only
        print('RESULT B: a duplicate of each guarded entry changed nothing', flush=True)
        return 0
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
