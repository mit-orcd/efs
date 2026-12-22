#!/usr/bin/env python3
"""K075/K048: a directory migrating to another group keeps exactly its fsynced names.

Mounted cell on an owned 3-member fault cluster, two mounts (node 1, node 2).
Each round: create names one at a time, fsync the file then the directory,
force the DIR sequence (raft-dir begin, one raft-dir migrate per leftover,
finish) and after every step compare readdir() and stat() on BOTH mounts with
exactly the fsynced set: no name missing, none extra, st_ino and d_ino equal to
the inode returned when the name was created. No application retry, no sleep.
Failure keeps the work dir. K75_ROUNDS (default 2) sets the rounds.
"""
import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, EFSD, FUSE, mgmt, run_transport, fuse_ok

if not EFSD.exists() or not fuse_ok():
    print('NOTRUN: needs fault daemon, FUSE binary/device and fusermount3'); sys.exit(0)
ROUNDS = int(os.environ.get('K75_ROUNDS', '2'))
NAMES = 96
work = Path(tempfile.mkdtemp(prefix='efs-k075-', dir=os.environ.get('TMPDIR')))
hold = work / 'hold'; hold.touch()  # DIR sequence runs only on the commands below
env = dict(os.environ, EFS_TRANSPORT=run_transport(os.environ), EFS_FAULT_DIR_SPREAD_MIN='64')
c = Cluster(work, 'k075', [1, 2, 3], env)
mounts, passed, checks = [], False, 0


def stop(m):
    subprocess.run([str(FUSE), '--stop', str(m.path)], capture_output=True, env=env, timeout=60)
    m.close()


def check(want, where):
    """want: {name: ino}. Exact set and inodes on every mount."""
    global checks
    for m in mounts:
        d = m.path / where
        with os.scandir(d) as it:
            seen = {e.name: e.inode() for e in it}
        missing, extra = sorted(set(want) - set(seen)), sorted(set(seen) - set(want))
        assert not missing and not extra, f'{m.path.name} readdir {where}: missing {missing} extra {extra} ({len(seen)}/{len(want)})'
        for n, ino in want.items():
            st = os.stat(d / n)
            assert st.st_ino == ino and seen[n] == ino, f'{m.path.name} {where}/{n}: stat ino {st.st_ino} d_ino {seen[n]} want {ino}'
        checks += 1


def pages(c, node, ino):
    """The member's own paged view (efs-mgmt raft-readdir): (names, [lane-stream cursors visited])."""
    cookie, names, srcs = [], [], []
    for _ in range(64):
        rc, out = mgmt(env, 'raft-readdir', c.ep(node), str(ino), *cookie)
        m = re.search(r'status=(\d+) count=(\d+) src=(\d+) done=(\d+) cookie=(\S*) names=(\S*)', out)
        assert rc == 0 and m and m[1] == '0', out
        names += [x for x in m[6].split(',') if x]
        srcs.append(int(m[3]))
        if m[4] == '1':
            return names, srcs
        cookie = [m[3], m[5]]
    raise AssertionError('raft-readdir never finished')


def lane(name):
    h = 2166136261
    for b in name.encode():
        h = ((h ^ b) * 16777619) & 0xffffffff
    return h % 64


try:
    for i in (1, 2, 3):
        c.start(i, join=1 if i > 1 else None, extra_env={'EFS_FAULT_DIR_SERVE_FILE': str(hold)})
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    mounts = [Mount(c, 1, 'mnt-a'), Mount(c, 2, 'mnt-b')]
    a = mounts[0].path
    for rnd in range(ROUNDS):
        where = f'r{rnd}'
        (a / where).mkdir(); ino = (a / where).stat().st_ino
        group = 0 if ino & 1 else 2
        want = {}
        def create(name):
            fd = os.open(a / where / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            try:
                os.write(fd, name.encode()); os.fsync(fd); want[name] = os.fstat(fd).st_ino
            finally:
                os.close(fd)
            dfd = os.open(a / where, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        def command(kind):
            owner = c.leader_placement(1)[group]
            rc, out = mgmt(env, 'raft-dir', c.ep(owner), str(ino), kind)
            return rc, out
        names = [f'f{k:04d}' for k in range(NAMES)]
        for k, name in enumerate(names[:64]):
            create(name)
        check(want, where)
        owner = c.leader_placement(1)[group]
        n0, s0 = pages(c, owner, ino)
        assert sorted(n0) == sorted(want), 'member view before begin'
        rc, out = command('begin'); assert rc == 0, out
        check(want, where)
        # No fsync: a listing served from before begin would miss it.
        fd = os.open(a / where / 'unsynced', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        want['unsynced'] = os.fstat(fd).st_ino; os.close(fd)
        check(want, where)
        for name in names[64:]:
            create(name); check(want, where)
        moved = 0
        while True:
            rc, out = command('migrate')
            if rc != 0:
                assert 'status=1 ' in out, f'migrate rc: {out}'  # NOT_FOUND: nothing left to move
                break
            moved += 1; assert moved < 4 * NAMES, 'migrate never finished'
            check(want, where)
        assert moved >= 1, 'no migration happened'
        rc, out = command('finish'); assert rc == 0, out
        check(want, where)
        n1, s1 = pages(c, owner, ino)
        assert sorted(n1) == sorted(want), 'member view after finish'
        # Route: names whose hashed dentry shard is in the other group than the directory's.
        gsh = lambda ln: ((ino & 0xFFF) + ln * (2 * (((ino * 2654435761) & 0xFFFFFFFF) & 0x7FF) + 1)) & 0xFFF
        crossing = sorted(n for n in want if (0 if gsh(lane(n)) & 1 else 2) != group)
        assert crossing, 'no name routes to the other group'
        assert s1 != s0, f'lane streams unchanged by migration: {s0} -> {s1}'
        print(f'K075/K048 round {rnd}: ino={ino} group={group} names={len(want)} migrate_steps={moved} cross_group_names={len(crossing)} readdir_next_src {s0} -> {s1}', flush=True)
    passed = True
    print(f'K075/K048 PASS: {ROUNDS} rounds, {checks} exact readdir+stat comparisons on two mounts', flush=True)
finally:
    err = None
    for m in list(mounts):
        try:
            stop(m)
        except Exception as e:
            err = err or e
    c.stop_all()
    print('K075 fixture', work, 'passed', passed, flush=True)
    if passed and not err and not os.environ.get('EFS_K33_KEEP'):
        shutil.rmtree(work)
    if err:
        raise err
