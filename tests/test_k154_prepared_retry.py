#!/usr/bin/env python3
"""K154: a remove's retry that meets a first copy PREPAREd but not yet decided gets BUSY, then the recorded answer.

Three private TCP members, one FUSE mount (a client fault build: `make tests/faults/symlink-replay-client tests/faults/efsd`). The server holds the first copy
of an unlink (forced onto the transaction path) or of an rmdir of a scattered child between PREPARE and COMMIT
(EFS_FAULT_REMOVE_HOLD_PREPARED_FILE). The client's reply wait is cut to 1 s (EFS_FAULT_REMOVE_RECV_MS; the server's
txn recovery aborts an undecided PREPARE after about 6 s, so the natural 30 s resend would find it gone) and it resends the same op-id: the gate
reaches host_remove_replay, which finds the pending receipt and answers BUSY (stderr line
`host-fault: remove replay BUSY`, the barrier). The test then releases the first copy; it commits and the retry
gets the recorded answer (`opid-receipt: replay`): the call returns 0, never ENOENT, and the name is gone.

usage: test_k154_prepared_retry.py [unlink|rmdir]   (default: unlink)
Exit 0: PASS. In `make test-long`.
"""
import errno
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import k33_daemons as k
from test_k154_foreign_retry import lane, wait

HOLD = 'EFS_FAULT_REMOVE_HOLD_PREPARED_FILE'
FORCE_TXN = 'EFS_FAULT_UNLINK_TXN_FILE'
BUSY = 'host-fault: remove replay BUSY'
HELD = f'host-fault: {HOLD} held'


def main():
    k.FUSE = k.root / 'tests/faults/symlink-replay-client'
    if not k.fuse_ok():
        print('NOTRUN: K154 needs FUSE and tests/faults/symlink-replay-client')
        return 0
    kind = 'rmdir' if 'rmdir' in sys.argv[1:] else 'unlink'
    work = Path(tempfile.mkdtemp(prefix='efs-k154p-', dir=os.environ.get('TMPDIR')))
    gate, force = work / 'prepared.fifo', work / 'force-txn'
    env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
    env.update(EFS_TRANSPORT='tcp', EFS_FAULT_DIR_SPREAD_MIN='4', **{HOLD: str(gate), FORCE_TXN: str(force)})
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    verdict = 'FAIL'
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota='8G')
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0, 2), timeout=15)
        m = k.Mount(c, 1, 'caller', env=dict(c.env, EFS_FAULT_REMOVE_RECV_MS='1000'))
        logs = lambda: ''.join(c.log(i) for i in (1, 2, 3))
        d = m.path / 'd'
        d.mkdir()
        os.mkfifo(gate)
        result = []
        def remove(p):
            try:
                (os.rmdir if kind == 'rmdir' else os.unlink)(p)
                result.append(0)
            except OSError as e:
                result.append(e.errno)
        if kind == 'unlink':
            p = d / 'v'
            p.write_bytes(b'x')
            force.touch()
            t = threading.Thread(target=remove, args=(p,), daemon=True)
            t.start()
        else:
            # a directory child takes the transaction path when its dentry lies in the other group: split the
            # directory (a real LOCAL to HASHED split) and take a name whose lane is odd
            rows = lambda: [((k.kv_digest(c, 1, g) or {'kinds': {}})['kinds'].get(12, (0, 0))[0]) for g in (0, 2)]
            before = rows()
            for j in range(16):
                (d / f'seed{j}').write_bytes(b'y')
            wait(c, 'real split creates DSEQ rows in both groups', lambda: all(x > y for x, y in zip(rows(), before)))
            p = d / next(f'v{j}' for j in range(64) if lane(f'v{j}') % 2 == 1)
            p.mkdir()
            t = threading.Thread(target=remove, args=(p,), daemon=True)
            t.start()
        wait(c, 'first copy held between PREPARE and COMMIT', lambda: HELD in logs())
        force.unlink(missing_ok=True)
        wait(c, 'the retry reached the gate and got BUSY', lambda: BUSY in logs(), seconds=15)
        assert t.is_alive() and not result, 'the call returned while the first copy was held'
        fd = os.open(gate, os.O_WRONLY)
        os.write(fd, b'1')
        os.close(fd)
        t.join(timeout=60)
        assert not t.is_alive(), 'remove did not finish'
        assert result == [0], f'{kind} returned {[errno.errorcode.get(x, x) for x in result]}'
        assert not p.exists(), 'the name is still there'
        assert any(0 <= c.log(i).find(BUSY) < c.log(i).rfind('opid-receipt: replay') for i in (1, 2, 3)), \
            'no recorded answer after the BUSY'
        print(f'K154 prepared {kind}: BUSY while PREPAREd, recorded answer after COMMIT', flush=True)
        m.close()
        k.assert_replicas_identical(c)
        verdict = 'PASS'
        return 0
    finally:
        if gate.exists():
            gate.unlink()
        c.stop_all()
        if verdict == 'PASS':
            shutil.rmtree(work, ignore_errors=True)
        else:
            print('K154 kept the work directory', work, flush=True)
        print('K154 prepared', verdict, flush=True)


if __name__ == '__main__':
    raise SystemExit(main())
