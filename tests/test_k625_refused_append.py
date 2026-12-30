#!/usr/bin/env python3
"""K625 red cell: an O_APPEND write() on a full store returns, its flush is refused ENOSPC, and another mount must not
see a size that covers bytes no mount has stored. Three members (member 3 at 4 MiB), mounts "owner" and "peer".

held:   the owner keeps its descriptor after fsync() said ENOSPC: the control, the peer's size stays.
closed: the owner's close() said ENOSPC: the peer's st_size, then its pread() past the old end.
Then the held descriptor is closed too (the size moves at the last close), and member 3 is restarted with room.

Exit 0 pass, 1 red, 77 not engaged (write() itself refused, or the flush not refused). By hand on a mount host:
  make -j16 all efsd tests/faults/efsd tests/faults/fullwait-client
  EFS_STORE_ROOT=<run dir> TMPDIR=<run dir> python3 tests/test_k625_refused_append.py
"""
import errno
import fcntl
import os
import re
import tempfile
import time
from pathlib import Path

import k33_daemons as k

CHUNK, PART = 128 * 1024, 4096
QUOTA = 4 << 20
WATCH_S = 5  # five passes of the server's 1 s GC loop


def outcome(call, *args):
    try:
        return call(*args), 0
    except OSError as err:
        return None, err.errno


def name_of(err):
    return errno.errorcode.get(err, str(err)) if err else 'ok'


def look(path):
    """st_size and the bytes past the old end, as another mount gets them."""
    size = path.stat().st_size
    fd = os.open(path, os.O_RDONLY)
    try:
        return size, os.pread(fd, PART, CHUNK)
    finally:
        os.close(fd)


def watch(path):
    """Seconds until st_size moves from CHUNK, or None if it stays for WATCH_S."""
    began = time.monotonic()
    while time.monotonic() - began < WATCH_S:
        if path.stat().st_size != CHUNK:
            return time.monotonic() - began
        time.sleep(0.1)
    return None


def cell(cluster, owner, peer, fds):
    env = cluster.env

    def used():
        rc, reply = k.mgmt(env, 'gc-status', cluster.ep(3))
        match = re.search(r'\bdata_usage_bytes=(\d+)', reply)
        assert not rc and match, reply
        return int(match[1])

    stored = k.payload('k625-stored', CHUNK)
    for name in ('held', 'closed'):
        fds[name] = fd = os.open(owner.path / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        assert os.pwrite(fd, stored, 0) == CHUNK
        os.fsync(fd)
        for _ in range(3):  # the third data call of a mount asks for the cache rights; without them write() stores at once
            assert os.pwrite(fd, stored[:PART], 0) == PART
            os.fsync(fd)
    # Fill member 3 from the peer, so the owner has no refusal to remember and its write() is not refused up front
    # (K176). Large files first, then small ones, each until one is refused.
    for size in (1 << 20, CHUNK, PART):
        for i in range(64):
            fd = os.open(peer.path / f'fill-{size}-{i}', os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            _, err = outcome(os.write, fd, k.payload(f'fill-{size}-{i}', size))
            if not err:
                _, err = outcome(os.fsync, fd)
            outcome(os.close, fd)
            if err:
                assert err in (errno.ENOSPC, errno.EDQUOT), name_of(err)
                break
        else:
            raise AssertionError(f'64 files of {size} bytes did not fill a member of {QUOTA} bytes')
    print(f'member 3 full: data_usage_bytes={used()} of {QUOTA}', flush=True)

    tails = {name: k.payload(f'k625-{name}', PART) for name in ('held', 'closed')}
    for name in ('held', 'closed'):  # both written before either flush: a refused flush is remembered too
        fcntl.fcntl(fds[name], fcntl.F_SETFL, os.O_APPEND)  # the same descriptor, so the mount keeps its rights
        wrote, err = outcome(os.write, fds[name], tails[name])
        print(f'{name}: write()={wrote} {name_of(err)}', flush=True)
        if err or wrote != PART:
            print('NOTRUN: write() itself was refused, the flush was not reached', flush=True)
            return 77
    for name, call, flush in (('held', os.fsync, 'fsync'), ('closed', os.close, 'close')):
        _, err = outcome(call, fds[name] if name == 'held' else fds.pop(name))
        print(f'{name}: {flush}()={name_of(err)}', flush=True)
        if err != errno.ENOSPC:
            print('NOTRUN: the flush was not refused ENOSPC', flush=True)
            return 77
        moved = watch(peer.path / name)
        size, tail = look(peer.path / name)
        print(f'{name}: peer st_size={size} (stored {CHUNK}), moved after '
              f'{"never" if moved is None else f"{moved:.2f} s"}, read past {CHUNK}: {len(tail)} bytes, '
              f'{"the owner bytes" if tail == tails[name] else "all zero" if tail and not any(tail) else "other"}',
              flush=True)
        if name == 'held':
            control = (size, tail) == (CHUNK, b'')
        else:
            closed = (size, tail) in ((CHUNK, b''), (CHUNK + PART, tails[name]))

    _, err = outcome(os.close, fds.pop('held'))
    moved = watch(peer.path / 'held')
    size, tail = look(peer.path / 'held')
    print(f'held, after its last close()={name_of(err)}: peer st_size={size}, moved after '
          f'{"never" if moved is None else f"{moved:.2f} s"}, zeros={bool(tail) and not any(tail)}', flush=True)
    released = (size, tail) in ((CHUNK, b''), (CHUNK + PART, tails['held']))

    cluster.stop(3)
    cluster.start(3, quota='1G')
    cluster.wait_members([1, 2, 3], 3)
    began = time.monotonic()
    while time.monotonic() - began < 30:
        later = {name: look(peer.path / name)[1] == tails[name] for name in tails}
        if all(later.values()):
            break
        time.sleep(1)
    print(f'member 3 restarted with 1G, no further call on the owner: peer reads the owner bytes {later} '
          f'after {time.monotonic() - began:.1f} s', flush=True)

    print(f'control (descriptor open: size stays) {"PASS" if control else "FAIL"}; '
          f'closed {"PASS" if closed else "FAIL"}; held after last close {"PASS" if released else "FAIL"}', flush=True)
    return 0 if control and closed and released else 1


def main():
    if not k.fuse_ok() or not all((k.root / f'tests/faults/{f}').exists() for f in ('fullwait-client', 'efsd')):
        print('NOTRUN: needs /dev/fuse, fusermount3, efs-fuse, tests/faults/fullwait-client and tests/faults/efsd; not a pass')
        return 77
    work = Path(tempfile.mkdtemp(prefix='k625-'))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    env['EFS_FAULT_PACK_MIN_AGE_MS'] = '600000'
    cluster = k.Cluster(work, 'cluster', [1, 2, 3], env)
    try:
        for node in (1, 2, 3):
            cluster.start(node, join=None if node == 1 else 1, quota='4M' if node == 3 else '1G')
        cluster.wait_members([1, 2, 3], 3)
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        mount_env = dict(cluster.env, EFS_FAULT_FULL_WAIT_MS='1000')
        owner = k.Mount(cluster, 1, 'owner', env=mount_env)
        peer = k.Mount(cluster, 2, 'peer', env=mount_env)
        fds = {}
        try:
            return cell(cluster, owner, peer, fds)
        finally:
            for fd in fds.values():  # a descriptor left open keeps the mount busy
                outcome(os.close, fd)
    finally:
        cluster.stop_all()
        print(f'run directory {work} (kept)', flush=True)


if __name__ == '__main__':
    raise SystemExit(main())
