#!/usr/bin/env python3
"""K154: a retried remove whose first copy committed in another group must not remove a re-created name.

Three private TCP members, two FUSE mounts (the caller's carries a client fault hook, so build with
`make tests/faults/symlink-replay-client tests/faults/efsd`). In a LOCAL directory the caller removes a
file; the server commits it and records the op-id receipt on the parent's shard. The client parks the
committed reply on a FIFO. Meanwhile the other mount splits the directory (the name's dentry shard moves to
the other group when the name's lane is odd, to the parent's group when even: the control) and re-creates
the name with new content. The reply is then lost and the client resends the same identity.
Correct: the retry finds the first copy's receipt, answers OK and leaves the new file. Bug (K154): the gate
skips the foreign group, finds the new dentry and removes it.

usage: test_k154_foreign_retry.py [cross|same] [unlink|rmdir] [txn]   (default: cross unlink)
`txn` sends the first copy down the transaction path (EFS_FAULT_UNLINK_TXN_FILE; unlink only): its receipt is folded on the
parent's shard at COMMIT, not by a single log entry.
Exit 0: the re-created name survived. Exit 1: DATA LOSS (K154, fixed by the gate's probe of the parent's shard).
In `make test-long` (cross unlink, cross rmdir, cross unlink txn); `make` builds the fault client as a test-special binary.
"""
import errno
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import k33_daemons as k

HOOK = 'EFS_FAULT_UNLINK_REPLY_LOST_FILE'
FORCE_TXN = 'EFS_FAULT_UNLINK_TXN_FILE'


def lane(name):
    h = 2166136261
    for b in name.encode():
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h % 64


def wait(c, what, fn, seconds=30):
    end = time.monotonic() + seconds
    while not fn():
        c.check_alive()
        assert time.monotonic() < end, 'timed out: ' + what
        time.sleep(0.05)  # the poll cadence of k33_daemons.wait_log


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: K154 needs FUSE and tests/faults/symlink-replay-client')
        return 0
    args = sys.argv[1:]
    cross = 'same' not in args
    kind = 'rmdir' if 'rmdir' in args else 'unlink'
    txn = 'txn' in args
    assert not (txn and kind == 'rmdir'), 'txn mode is for unlink'
    work = Path(tempfile.mkdtemp(prefix='efs-k154-', dir=os.environ.get('TMPDIR')))
    gate = work / 'reply.fifo'
    force = work / 'force-txn'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='4')
    if txn:
        env[FORCE_TXN] = str(force)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    verdict = 'FAIL'
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'caller', env=dict(c.env, **{HOOK: str(gate)}))
        other = k.Mount(c, 2, 'splitter')
        def rows():
            return [((k.kv_digest(c, 1, g) or {'kinds': {}})['kinds'].get(12, (0, 0))[0]) for g in (0, 2)]
        d = m.path / 'd'
        d.mkdir()
        want = 1 if cross else 0
        name = next(f'v{j}' for j in range(64) if lane(f'v{j}') and lane(f'v{j}') % 2 == want)
        p, sd = d / name, other.path / 'd'
        p.mkdir() if kind == 'rmdir' else p.write_bytes(b'first')
        os.mkfifo(gate)
        if txn:
            force.touch()
        result = []
        def remove():
            try:
                (os.rmdir if kind == 'rmdir' else os.unlink)(p)
                result.append(0)
            except OSError as e:
                result.append(e.errno)
        t = threading.Thread(target=remove, daemon=True)
        t.start()
        m.wait_log('test-unlink-reply-parked')
        force.unlink(missing_ok=True)
        assert not txn or 'unlink forced to the transaction path' in ''.join(c.log(i) for i in (1, 2, 3)), 'the first copy did not take the transaction path'
        before = rows()
        for j in range(16):
            (sd / f'seed{j}').write_bytes(b'y')
        wait(c, 'real split creates DSEQ rows in both groups', lambda: all(a > b for a, b in zip(rows(), before)))
        assert not (sd / name).exists(), 'the first copy did not commit'
        (sd / name).mkdir() if kind == 'rmdir' else (sd / name).write_bytes(b'second')
        new_ino = (sd / name).stat().st_ino
        fd = os.open(gate, os.O_WRONLY)
        os.write(fd, b'1')
        os.close(fd)
        t.join(timeout=30)
        assert not t.is_alive(), 'remove did not finish'
        assert result == [0], f'{kind} returned {[errno.errorcode.get(x, x) for x in result]}'
        assert 'test-unlink-reply-lost' in m.text(), 'the reply was not lost: the hook did not fire'
        try:
            now = (sd / name).stat()
            survived = now.st_ino == new_ino and (kind == 'rmdir' or (sd / name).read_bytes() == b'second')
        except FileNotFoundError:
            survived = False
        print(f'K154 {kind}{" txn" if txn else ""} {"cross" if cross else "same"}-group: re-created name {"SURVIVED" if survived else "REMOVED (data loss)"}',
              flush=True)
        m.close()
        other.close()
        k.assert_replicas_identical(c)
        verdict = 'PASS' if survived else 'FAIL'
        return 0 if survived else 1
    finally:
        if gate.exists():
            gate.unlink()
        c.stop_all()
        if verdict == 'PASS':
            shutil.rmtree(work, ignore_errors=True)
        else:
            print('K154 kept the work directory', work, flush=True)
        print('K154', verdict, flush=True)


if __name__ == '__main__':
    raise SystemExit(main())
