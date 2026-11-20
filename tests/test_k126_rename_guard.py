#!/usr/bin/env python3
"""K126: a late RENAME must preserve a replacement target overwritten after failure.

Three TCP loopback members, both groups led by node 3, two mounts. Every
copy is FIFO-held after victim validation and before PREPARE. Wait for the
original callers to fail, overwrite and fsync through the other mount, then
release and account for every held attempt. Test own/foreign lane writes,
with and without foreign pins, for same-directory and cross-directory moves.
It runs in test-long. Without the hold hook (devel) it cannot hold a copy: the by-state evidence
is the hook-only baseline run on the cost page. A timeout or missing FUSE is NOT a passing state
comparison or a mutant kill.
"""
import os
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k
import test_k121_late_entry as le

HOOK = 'EFS_FAULT_RENAME_HOLD_CAPTURED_FILE'


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k126-rename-guard-', dir=os.environ.get('TMPDIR')))
    print('WORK:', work, flush=True)
    env = {key: value for key, value in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env.update(EFS_TRANSPORT='tcp', EFS_RAFT_DBG='1')
    gate = work / 'rename-captured'
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    callers = []
    try:
        for node in (1, 2, 3):
            c.start(node, join=None if node == 1 else 1, extra_env={HOOK: str(gate)})
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 3, groups=(0, 2), timeout=15)
        m, chk = k.Mount(c, 1, 'caller'), k.Mount(c, 2, 'writer')
        cases = {}
        for cross in (False, True):
            for size, offset in ((0, 0), (100000, 60000), (260000, 60000), (260000, 140000)):
                tag = f'{int(cross)}-{size}-{offset}'
                srcdir, dstdir = Path(tag + '-src'), Path(tag + '-dst') if cross else Path(tag + '-src')
                (m.path / srcdir).mkdir()
                if cross:
                    (m.path / dstdir).mkdir()
                src, dst = srcdir / 'source', dstdir / 'target'
                (m.path / src).write_bytes(b'S')
                if size:
                    with open(m.path / dst, 'wb') as f:
                        f.write(b'A' * size)
                        f.flush()
                        os.fsync(f.fileno())
                cases[tag] = src, dst, size, offset
        held0 = le.count(c, HOOK + ' held')
        began0 = le.count(c, 'rename guard attempt begin')
        done0 = le.count(c, 'rename guard attempt done')
        os.mkfifo(gate)
        outcomes = {}

        def rename(tag):
            src, dst, _, _ = cases[tag]
            try:
                os.rename(m.path / src, m.path / dst)
                outcomes[tag] = None
            except OSError as exc:
                outcomes[tag] = repr(exc)

        callers = [threading.Thread(target=rename, args=(tag,), daemon=True) for tag in cases]
        for caller in callers:
            caller.start()
        for caller in callers:
            caller.join(timeout=le.DEADLINE)
        assert all(not caller.is_alive() for caller in callers), 'caller deadline did not end'
        assert set(outcomes) == set(cases) and all(outcomes.values()), outcomes
        assert le.count(c, HOOK + ' held') - held0 >= len(cases), 'not every caller reached the hold'
        for src, dst, size, offset in cases.values():
            with open(chk.path / dst, 'r+b' if size else 'wb') as f:
                f.seek(offset)
                f.write(b'B' * 4096)
                f.flush()
                os.fsync(f.fileno())
            assert (chk.path / dst).stat().st_size == (size or 4096)
        print('all callers failed; all later overwrites fsynced', flush=True)
        le.release(c, gate)
        le.wait_until('every held rename released',
                      lambda: le.count(c, HOOK + ' released') >= le.count(c, HOOK + ' held'))
        le.wait_until('every rename attempt finished',
                      lambda: le.count(c, 'rename guard attempt begin') - began0 ==
                      le.count(c, 'rename guard attempt done') - done0 > 0)
        for tag, (src, dst, size, offset) in cases.items():
            want = b'A' * offset + b'B' * 4096 + b'A' * max(0, size - offset - 4096)
            assert (chk.path / src).read_bytes() == b'S', (tag, 'failed rename moved source')
            assert (chk.path / dst).read_bytes() == want, (tag, 'late rename destroyed acknowledged bytes')
            print(tag, 'RESULT B: source and newer target intact', flush=True)
        k.assert_replicas_identical(c)
        return 0
    finally:
        # Cluster owns these exact processes/mounts. Retain the work tree/logs
        # for the invoking evidence runner; checked edelete belongs to that runner.
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
