#!/usr/bin/env python3
"""K182: efs-mgmt status before and after, and the directory renames whose guard arrays moved to the heap, 3 members.

usage: status_and_rename.py TREE MGMT_BEFORE
TREE is a built tree (tests/faults/efsd, efs-mgmt, efs-fuse). MGMT_BEFORE is efs-mgmt built from the same tree with
the parent commit's src/mgmt/efs_mgmt.c, so both binaries speak the cluster's protocol. Both ask the same members and
must print the same text, with every member up and with member 3 stopped. Renames: a directory to another parent, over
an empty directory, over a non-empty and then an empty HASHED directory (the second guard array). Exit 0: all pass.
"""
import difflib
import errno
import os
import subprocess
import sys
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
before = str(Path(sys.argv[2]).resolve())
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons as k  # noqa: E402
import test_k189_name_matrix as m  # noqa: E402
from test_k154_foreign_retry import wait  # noqa: E402


def status(binary, c, i):
    p = subprocess.run([binary, 'status', c.ep(i)], capture_output=True, text=True, env=c.env, timeout=60)
    return f'exit {p.returncode}\n{p.stdout}{p.stderr}'


def same_status(c, i, label):
    for attempt in range(1, 11):  # a value that moves between two calls is asked again
        old, new, old2 = status(before, c, i), status(str(k.MGMT), c, i), status(before, c, i)
        if new in (old, old2):
            print(f'status {label} member {i}: identical (attempt {attempt}, {len(new)} bytes)', flush=True)
            return new
    print(''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), 'before', 'after')))
    raise AssertionError(f'status {label} member {i} differs')


def renames(cl):
    p = cl.a.path
    for d in ('x', 'y', 'x/plain', 'x/second', 'x/third', 'y/empty', 'y/h'):
        os.mkdir(p / d)
    for d, data in (('plain', b'1'), ('second', b'2'), ('third', b'3')):
        (p / 'x' / d / 'f').write_bytes(data)
    os.rename(p / 'x/plain', p / 'y/moved')
    print('rename(dir, new name under another parent): ok', flush=True)
    os.rename(p / 'x/second', p / 'y/empty')
    print('rename(dir, over an empty directory): ok', flush=True)
    ino = os.stat(p / 'y/h').st_ino
    for j in range(8):
        (p / 'y/h' / f's{j}').write_bytes(b'')
    done = f'dir step kind={m.DIR_FINISH} ino={ino} rc=0'
    wait(cl.c, 'split of y/h finished', lambda: cl.count(done) >= 3)
    for j in range(1, 8):
        os.unlink(p / 'y/h' / f's{j}')
    try:
        os.rename(p / 'x/third', p / 'y/h')
        raise AssertionError('rename over a non-empty HASHED directory succeeded')
    except OSError as e:
        assert e.errno == errno.ENOTEMPTY, e
    print('rename(dir, over a non-empty HASHED directory): ENOTEMPTY', flush=True)
    os.unlink(p / 'y/h/s0')
    os.rename(p / 'x/third', p / 'y/h')
    print('rename(dir, over an empty HASHED directory): ok', flush=True)
    view = cl.mount(3, 'view')
    got = {str(f.relative_to(view.path)): f.read_bytes() for f in view.path.rglob('*') if f.is_file()}
    assert got == {'y/moved/f': b'1', 'y/empty/f': b'2', 'y/h/f': b'3'}, got
    assert sorted(os.listdir(view.path / 'x')) == [], os.listdir(view.path / 'x')
    view.close()
    cl.mounts.remove(view)
    k.assert_replicas_identical(cl.c)
    print('contents on a new mount on member 3 as expected; replicas identical', flush=True)


def main():
    assert k.fuse_ok(), 'needs FUSE'
    os.umask(0)
    ok, cl = False, m.Cluster('hashed')
    try:
        renames(cl)
        k.place_leaders(cl.c, 1, groups=(0, 2), timeout=15)
        for i in (1, 2, 3):
            text = same_status(cl.c, i, 'all up')
        print(text)
        for mount in list(cl.mounts):
            mount.close()
            cl.mounts.remove(mount)
        cl.c.stop(3)
        wait(cl.c, 'member 3 reported down', lambda: all(cl.c.members(i)[3][1] == 'down' for i in (1, 2)), 60)
        for i in (1, 2):
            text = same_status(cl.c, i, 'member 3 down')
        print(text)
        ok = True
    finally:
        cl.close(keep=not ok)
    print('K182 status and directory renames PASS')


if __name__ == '__main__':
    main()
