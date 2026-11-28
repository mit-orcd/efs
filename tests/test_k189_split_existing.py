#!/usr/bin/env python3
"""K189 family C: unlink, rename and link of one name while its directory starts to split.

`a` (mount on member 1) calls unlink(d/name) or rename(file, d/name) while d is LOCAL and is held at a server FIFO;
d then starts to split. The name's dir lane is in the other Raft group, so the migration copies it to a second key in
one transaction and removes the old key in a second one. Cells (call by point):
  prepared  `a` held with its PREPAREs applied, the migration released: it must not finish the split past them. The
            proof that it ran is a second splitting directory, which takes turns with d
  held      `a` held before its PREPAREs and released while d is SPLITTING and nothing is moved
  moved     the same, released after the split finished
  between   the same, released between the migration's two transactions: the old key still holds the bytes `a` read,
            so its PREPARE is accepted and only the directory-row check before COMMIT can stop it
link:prepared is the same hold with a name that does not exist yet and every other entry movable: only the pending
PUT stands between the migration and the finish, which must be refused (the `dir step` line with rc=-13).
Asserted on a new mount on member 3: the call succeeded; unlink: the name is gone and the file's other name has
st_nlink 1; rename: the name is the source file, the source name is gone, the replaced file has no link; link: the
name is the source file, st_nlink 2; the directory lists exactly its names, st_nlink 2; the split finished; the three
replicas are identical.

usage: test_k189_split_existing.py [CALL:POINT...]     one new cluster per cell. Needs tests/faults/efsd and efs-fuse.
"""
import errno
import os
from pathlib import Path
import sys
import threading
import k33_daemons as k
from test_k154_foreign_retry import lane, wait
import test_k189_name_matrix as m

CLEANUP = 'EFS_FAULT_DIR_CLEANUP_HOLD_FILE'
CAPTURED = {'unlink': 'EFS_FAULT_UNLINK_HOLD_CAPTURED_FILE', 'rename': 'EFS_FAULT_RENAME_HOLD_CAPTURED_FILE'}
PREPARED = {'unlink': 'EFS_FAULT_REMOVE_HOLD_PREPARED_FILE', 'rename': m.PREPARED, 'link': m.PREPARED}
POINTS = ('prepared', 'held', 'moved', 'between')
DIR_MIGRATE = 2
CELLS = [(c, p) for c in CAPTURED for p in POINTS] + [('link', 'prepared')]


class Gate:
    """one server FIFO: every arrival after release() passes"""

    def __init__(self, cl, env):
        self.cl, self.env, self.path = cl, env, cl.work / f'{env}.fifo'
        self.before = cl.count(f'host-fault: {env} held')
        self.writer = None
        os.mkfifo(self.path)

    def reached(self, thread=None):
        wait(self.cl.c, f'held at {self.env}', lambda: self.cl.count(f'host-fault: {self.env} held') > self.before
             or (thread is not None and not thread.is_alive()))
        assert self.cl.count(f'host-fault: {self.env} held') > self.before, f'not held at {self.env}'
        self.writer = os.open(self.path, os.O_WRONLY)  # the held reader is now in read()
        self.path.unlink()

    def release(self):
        self.path.unlink(missing_ok=True)
        if self.writer is not None:
            os.write(self.writer, b'1')
            os.close(self.writer)
            self.writer = None


def even(prefix):
    """a name whose dir lane stays in the directory's own Raft group: the migration moves it in one log entry"""
    return next(x for x in (f'{prefix}-{j}' for j in range(4096)) if lane(x) % 2 == 0)


def finished(cl, ino):
    return cl.count(f'dir step kind={m.DIR_FINISH} ino={ino} rc=0')


def cell(cl, call, point):
    base = cl.b.path
    for x in ('d', 's', 'canary'):
        (base / x).mkdir()
    d, ino = base / 'd', os.stat(base / 'd').st_ino
    name = next(x for x in (f'n-{j}' for j in range(4096)) if lane(x) % 2 == 1)
    seeds = {even(f'seed{j}') for j in range(4 if call == 'link' else 3)}  # with the split name: five entries
    for x in seeds:
        (d / x).write_bytes(b'')
    if call == 'unlink':
        for j in range(256):  # an inode in the other group: the unlink is a transaction
            other = base / 's' / f'keep{j}'
            other.write_bytes(b'kept')
            if os.stat(other).st_ino % 2 != ino % 2:
                break
        os.link(other, d / name)
    else:
        if call == 'rename':
            (d / name).write_bytes(b'old')
        other = base / 's' / 'new'
        other.write_bytes(b'new')
    source, source_ino = cl.a.path / 's' / other.name, os.stat(other).st_ino
    target = cl.a.path / 'd' / name
    old = os.open(target, os.O_RDONLY) if call == 'rename' else None  # the file the rename replaces
    result, wrong = [], []
    calls = {'unlink': lambda: os.unlink(target), 'rename': lambda: os.rename(source, target),
             'link': lambda: os.link(source, target)}

    def op():
        try:
            calls[call]()
            result.append('ok')
        except OSError as e:
            result.append(errno.errorcode.get(e.errno, str(e.errno)))

    a = threading.Thread(target=op, daemon=True)
    gate = Gate(cl, (PREPARED if point == 'prepared' else CAPTURED)[call])
    cleanup = None
    migration = cl.work / 'hold-migration'
    try:
        a.start()
        gate.reached(a)
        split = even('split')
        (d / split).write_bytes(b'')  # the fifth entry: d starts to split
        if point == 'held':
            gate.release()
        elif point == 'moved':
            migration.unlink()
            wait(cl.c, 'd finished its split', lambda: finished(cl, ino) >= 3)
        elif point == 'between':
            cleanup = Gate(cl, CLEANUP)
            migration.unlink()
            cleanup.reached()
        elif call == 'link':
            migration.unlink()
            refused = f'dir step kind={m.DIR_FINISH} ino={ino} rc=-13'
            wait(cl.c, 'the split finish was refused or done', lambda: cl.count(refused) or finished(cl, ino))
            if finished(cl, ino):
                wrong.append('the split finished past a pending PUT on the old key')
        else:
            canary = os.stat(base / 'canary').st_ino
            for j in range(5):
                (base / 'canary' / even(f'c{j}')).write_bytes(b'')
            migration.unlink()
            # two steps of the second directory (3 replicas, so more than 3 lines): a pass between them took d. The
            # hold must stay under the 5 s after which recovery aborts a prepared transaction
            moved = f'dir step kind={DIR_MIGRATE} ino={canary} rc=0'
            wait(cl.c, 'the second directory moved two names', lambda: cl.count(moved) > 3)
            assert a.is_alive(), f'a returned {result} while held'
            assert finished(cl, ino) == 0, 'the split finished past a pending intent on the old key'
        gate.release()
        a.join(timeout=60)
        assert not a.is_alive(), 'a did not return'
        if cleanup:
            cleanup.release()
        migration.unlink(missing_ok=True)
        wait(cl.c, 'd finished its split', lambda: finished(cl, ino) >= 3)
    finally:
        gate.release()
        if cleanup:
            cleanup.release()
    view = cl.mount(3, 'v')
    try:
        want = seeds | {split} | (set() if call == 'unlink' else {name})
        listing = os.listdir(view.path / 'd')
        if sorted(listing) != sorted(want):
            wrong.append(f'listing missing={sorted(want - set(listing))} extra={sorted(set(listing) - want)}'
                         f' entries={len(listing)}')
        if os.stat(view.path / 'd').st_nlink != 2:
            wrong.append(f'directory st_nlink={os.stat(view.path / "d").st_nlink}')
        try:
            at = os.lstat(view.path / 'd' / name).st_ino
        except FileNotFoundError:
            at = None
        if at != (None if call == 'unlink' else source_ino):
            wrong.append(f'the name is inode {at}')
        left = view.path / 's' / other.name
        if call != 'rename':
            if not left.exists() or left.stat().st_nlink != (1 if call == 'unlink' else 2):
                wrong.append(f'other name: {left.stat().st_nlink if left.exists() else "gone"}')
        else:
            if os.path.lexists(left):
                wrong.append('the source name is still there')
            try:
                links = os.fstat(old).st_nlink
            except OSError as e:
                links = 0 if e.errno in (errno.ENOENT, errno.ESTALE) else errno.errorcode.get(e.errno, e.errno)
            if links != 0:
                wrong.append(f'the replaced file has st_nlink={links}')
        if result != ['ok']:
            wrong.append(f'the call returned {result}')
    finally:
        if old is not None:
            os.close(old)
        view.close()
        cl.mounts.remove(view)
    return wrong


def main():
    if not k.fuse_ok():
        print('NOTRUN: K189 split with an existing name needs FUSE')
        return 0
    os.umask(0)
    cells = [tuple(x.split(':')) for x in sys.argv[1:]] or CELLS
    assert all(x in CELLS for x in cells), cells
    failed = 0
    for call, point in cells:
        cl = m.Cluster('split-during', (*CAPTURED.values(), *PREPARED.values(), CLEANUP))
        try:
            wrong = cell(cl, call, point)
        except Exception as e:
            wrong = [f'{type(e).__name__}: {e}']
        if wrong:
            cl.close(keep=True)
        else:
            wrong = m.finish(cl)
        failed += bool(wrong)
        print(f'K189E cell {call}:{point} {"FAIL " + "; ".join(wrong) if wrong else "PASS"}', flush=True)
    print(f'K189E cells {len(cells)} failed {failed}')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
