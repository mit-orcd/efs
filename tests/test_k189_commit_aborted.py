#!/usr/bin/env python3
"""K189: a namespace call whose server stalls between PREPARE and COMMIT until recovery aborts it is resent, not EIO.

The call (mount on member 1) is held at a server FIFO with its PREPAREs applied. Recovery aborts a transaction 5 s old
(the `txn-recover ... -> ABORT` line); then the call is released and its COMMIT is refused. Nothing was applied, so the
server answers BUSY and the client resends. Cells: unlink, rmdir, rename, link, mkdir.
Asserted per cell on a new mount on member 3: the call succeeded and the directory holds exactly what it made of it,
with the right st_nlink; at the end the three replicas are identical.

usage: test_k189_commit_aborted.py [CALL...]     Needs tests/faults/efsd and efs-fuse.
`make test-long` runs unlink; no argument runs all five.
"""
import errno
import os
import stat
import sys
import threading
import k33_daemons as k
from test_k154_foreign_retry import wait
import test_k189_name_matrix as m
from test_k189_split_existing import Gate

REMOVE = 'EFS_FAULT_REMOVE_HOLD_PREPARED_FILE'
HOLDS = {'unlink': REMOVE, 'rmdir': REMOVE, 'rename': m.PREPARED, 'link': m.PREPARED, 'mkdir': m.PREPARED}
ABORTED = '-> ABORT'


def far_name(d, prefix):
    """a name whose mkdir under d puts the new directory in the other Raft group: the call is a transaction (below the
    mount root a new directory stays with its parent, so d is the root)"""
    for j in range(256):
        name = f'{prefix}-{j}'
        (d / name).mkdir()
        far = os.stat(d / name).st_ino % 2 != os.stat(d).st_ino % 2
        (d / name).rmdir()
        if far:
            return name
    raise AssertionError('no name in the other group')


def cell(cl, call):
    base = cl.b.path
    scatter = call in ('rmdir', 'mkdir')
    d, s = base if scatter else base / f'd-{call}', base / f's-{call}'
    if not scatter:
        d.mkdir()
    s.mkdir()
    name = far_name(d, call) if scatter else 'name'
    source = s / 'source'
    if call in ('unlink', 'rename', 'link'):
        for j in range(256):  # an inode in the other group: unlink of one of its two names is a transaction
            source = s / f'source{j}'
            source.write_bytes(b'kept')
            if os.stat(source).st_ino % 2 != os.stat(d).st_ino % 2:
                break
    if call == 'unlink':
        os.link(source, d / name)
    elif call == 'rmdir':
        (d / name).mkdir()
    source_ino = os.stat(source).st_ino if source.exists() else None
    rel = d.relative_to(base)
    before, links_before = set(os.listdir(d)), os.stat(d).st_nlink
    target, mine = cl.a.path / rel / name, cl.a.path / s.name / source.name
    calls = {'unlink': lambda: os.unlink(target), 'rmdir': lambda: os.rmdir(target),
             'rename': lambda: os.rename(mine, target), 'link': lambda: os.link(mine, target),
             'mkdir': lambda: os.mkdir(target)}
    result = []

    def op():
        try:
            calls[call]()
            result.append('ok')
        except OSError as e:
            result.append(errno.errorcode.get(e.errno, str(e.errno)))

    a = threading.Thread(target=op, daemon=True)
    gate = Gate(cl, HOLDS[call])
    aborted = cl.count(ABORTED)
    try:
        a.start()
        gate.reached(a)
        wait(cl.c, 'recovery aborted the held transaction', lambda: cl.count(ABORTED) > aborted)
    finally:
        gate.release()
    a.join(timeout=60)
    assert not a.is_alive(), 'the call did not return'
    wrong = [] if result == ['ok'] else [f'the call returned {result}']
    view = cl.mount(3, f'v-{call}')
    try:
        there = call in ('rename', 'link', 'mkdir')
        listing, want = sorted(os.listdir(view.path / rel)), sorted(before | {name} if there else before - {name})
        if listing != want:
            wrong.append(f'the directory lists {listing}, want {want}')
        links = os.stat(view.path / rel).st_nlink
        if links != links_before + {'mkdir': 1, 'rmdir': -1}.get(call, 0):
            wrong.append(f'directory st_nlink={links}, was {links_before}')
        if there and name in listing:
            st = os.lstat(view.path / rel / name)
            if call == 'mkdir' and not stat.S_ISDIR(st.st_mode) or call != 'mkdir' and st.st_ino != source_ino:
                wrong.append(f'the name is inode {st.st_ino} mode {st.st_mode:o}')
        left = view.path / s.name / source.name
        if call == 'rename' and os.path.lexists(left):
            wrong.append('the source name is still there')
        if call in ('unlink', 'link') and left.stat().st_nlink != (1 if call == 'unlink' else 2):
            wrong.append(f'source st_nlink={left.stat().st_nlink}')
    finally:
        view.close()
        cl.mounts.remove(view)
    return wrong


def main():
    if not k.fuse_ok():
        print('NOTRUN: K189 aborted commit needs FUSE')
        return 0
    os.umask(0)
    calls = sys.argv[1:] or list(HOLDS)
    assert all(c in HOLDS for c in calls), calls
    cl = m.Cluster('nested', (REMOVE,))
    failed = 0
    try:
        for call in calls:
            wrong = cell(cl, call)
            failed += bool(wrong)
            print(f'K189C cell {call} {"FAIL " + "; ".join(wrong) if wrong else "PASS"}', flush=True)
    except BaseException:
        cl.close(keep=True)
        raise
    if failed:
        cl.close(keep=True)
    else:
        broken = m.finish(cl)
        failed += bool(broken)
        for line in broken:
            print(f'K189C {line}')
    print(f'K189C cells {len(calls)} failed {failed}')
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
