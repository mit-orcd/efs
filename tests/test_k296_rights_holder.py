#!/usr/bin/env python3
"""K296: an operator names the session that holds a dead mount's cache rights from the cluster alone.

Mount A is killed with a file open, so stat() from mount B waits on A (limit P25). The uuid to fence comes
from `efs-mgmt raft-rights-holder`, not from A's log, and fencing it lets B's stat() answer."""
import errno, os, re, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, cached, fuse_ok, mgmt  # noqa: E402


def uuid_of(mount):
    return re.search(r'session uuid=([0-9a-f]{32})', mount.text())[1]


def main():
    if not fuse_ok():
        print('k296 rights holder: SKIP (no /dev/fuse, fusermount3 or efs-fuse)')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k296-', dir=os.environ.get('TMPDIR')))
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, 'c', [1, 2, 3], env)
    fd = None
    try:
        c.start(1); c.start(2, join=1); c.start(3, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        c.wait_members([1, 2, 3], 3)
        a, b = Mount(c, 1, 'A'), Mount(c, 1, 'B')
        fd = cached(os.open(a.path / 'f', os.O_WRONLY | os.O_CREAT, 0o644))
        os.write(fd, b'k' * 4096)

        ino = str(os.fstat(fd).st_ino)

        def holder(node):
            rc, text = mgmt(env, 'raft-rights-holder', c.ep(node), ino)
            assert rc == 0, text
            return text

        # Every member in turn: at least two are followers, so the leader redirect runs.
        for node in (1, 2, 3):
            text = holder(node)
            assert 'phase=exclusive' in text and f'owner uuid={uuid_of(a)} ' in text, text
            assert 'fenced=0' in text and 'barrier none' in text, text
        a.closing = True
        a.p.kill(); a.p.wait()

        # The runbook's way to the inode number: asked of the cluster, since a listing on a mount can wait on A too.
        # It does not follow the leader: a follower answers status=7, so ask each member until one says status=0.
        found = [mgmt(env, 'raft-lookup-path', c.ep(node), '/f')[1] for node in (1, 2, 3)]
        assert any('status=0 ' in t and f' ino={ino} ' in t for t in found), found
        got = []

        def stat():
            try:
                got.append(os.stat(b.path / 'f').st_size)
            except OSError as e:
                got.append(e.errno)

        waiter = threading.Thread(target=stat)
        waiter.start()
        end = time.monotonic() + 20          # inside the 30 s the stat() waits
        while 'barrier uuid=' not in (text := holder(1)):
            assert time.monotonic() < end and waiter.is_alive(), (text, got)
            time.sleep(0.1)
        print(text.strip(), flush=True)
        assert f'owner uuid={uuid_of(a)} ' in text and f'barrier uuid={uuid_of(b)} ' in text, text
        rc, appends = mgmt(env, 'raft-append-holders', c.ep(1), ino)
        assert ' holders=0 ' in appends, appends   # the older query does not name it

        waiter.join()                               # an operator looks after the EIO
        assert got == [errno.EIO], got
        text = holder(1)
        print('after the EIO:', text.strip(), flush=True)
        dead = re.search(r'owner uuid=([0-9a-f]{32})', text)[1]
        assert dead == uuid_of(a), text
        rc, out = mgmt(env, 'raft-session', c.ep(1), 'fence', dead)
        assert rc == 0, out
        size = os.stat(b.path / 'f').st_size
        after = holder(1)
        print(f'after the fence: stat() {size}; {after.strip()}', flush=True)
        assert f'owner uuid={dead} ' not in after or 'fenced=1' in after, after
    finally:
        if fd is not None:   # an open file keeps A's dead mount busy, and stop_all() unmounts it
            try:
                os.close(fd)
            except OSError:
                pass   # A is dead: close() answers ENOTCONN and the file is closed
        c.stop_all()
    print('K296 rights holder: the query names the dead owner, fencing it frees stat(): PASS')
    return 0


sys.exit(main())
