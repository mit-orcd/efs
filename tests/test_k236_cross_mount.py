#!/usr/bin/env python3
"""D74 syscall ordering on mounts of one cluster, with descriptors held open."""
import argparse
import ctypes
import mmap
import platform
from concurrent.futures import ThreadPoolExecutor, wait as futures_wait
from contextlib import ExitStack
from itertools import groupby
import errno
import multiprocessing
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path
import shutil
import tempfile
import threading

import k33_daemons as k

CHUNK = 128 * 1024
PART = 4096


def opened(stack, path, flags):
    fd = os.open(path, flags, 0o600)
    stack.callback(os.close, fd)
    return fd


def overwrite(fd, contents, payload, offset):
    count = os.pwrite(fd, payload, offset)
    assert count == len(payload), f'short pwrite at {offset}: {count}'
    contents[offset:offset + count] = payload


def warm(fd):
    """A mount asks for a file's cache rights with its third data operation, not with open(): two reads here, so
    the caller's next read or write is the one that asks."""
    for _ in range(2):
        os.pread(fd, 1, 0)


def verify(fd, contents):
    actual = os.pread(fd, len(contents) + 1, 0)
    if actual != contents:
        pos = next((i for i, (x, y) in enumerate(zip(actual, contents)) if x != y),
                   min(len(actual), len(contents)))
        raise AssertionError(f'first difference at {pos}, sizes {len(actual)}/{len(contents)}, '
                             f'actual={actual[pos:pos+8]!r}, expected={contents[pos:pos+8]!r}')


def ordered(a, b, name, first, second, disjoint=False, recall=False):
    with ExitStack() as stack:
        owner = opened(stack, a / name, os.O_CREAT | os.O_EXCL | os.O_RDWR)
        contents = bytearray(b'0' * (2 * CHUNK))
        overwrite(owner, contents, bytes(contents), 0)
        os.fsync(owner)
        if not recall:
            peer = opened(stack, b / name, os.O_RDWR)
        overwrite(owner, contents, b'A' * first, 0 if first == CHUNK else 2048)
        if recall:
            peer = opened(stack, b / name, os.O_RDWR)
            verify(peer, contents)
        offset = 0 if second == CHUNK else 4096
        if disjoint:
            offset = CHUNK
        overwrite(peer, contents, b'B' * second, offset)
        os.fsync(peer)
        os.fsync(owner)
        verify(peer, contents)
        verify(owner, contents)


def existing_readers(a, b, c, name):
    path = a / name
    path.write_bytes(b'0' * PART)
    with ExitStack() as stack:
        readers = [opened(stack, root / name, os.O_RDONLY) for root in (a, b)]
        for reader in readers:
            verify(reader, b'0' * PART)
        writer = opened(stack, c / name, os.O_RDWR)
        contents = bytearray(b'0' * PART)
        overwrite(writer, contents, b'X' * (2 * PART), 0)
        for reader in readers:
            verify(reader, contents)
            assert os.fstat(reader).st_size == len(contents)


def before_open(a, b, name):
    with ExitStack() as stack:
        owner = opened(stack, a / name, os.O_CREAT | os.O_EXCL | os.O_RDWR)
        contents = bytearray()
        overwrite(owner, contents, b'V' * PART, 0)
        peer = opened(stack, b / name, os.O_RDWR)
        # D83: the creating mount holds the file's cache rights from open(O_CREAT); its pwrite() above was not stored yet
        assert os.stat(b / name).st_size == PART and os.fstat(peer).st_size == PART
        verify(peer, contents)
        overwrite(peer, contents, b'W' * PART, 0)
        verify(owner, contents)


def peer_first(a, b, name):
    """D83: another mount opens a new file and completes a write before the creating mount's first pwrite(): that
    pwrite() is then stored inside the call (no fsync()), and the other mount's stat() and pread() return it."""
    with ExitStack() as stack:
        owner = opened(stack, a / name, os.O_CREAT | os.O_EXCL | os.O_RDWR)
        peer = opened(stack, b / name, os.O_RDWR)
        contents = bytearray()
        overwrite(peer, contents, b'P' * PART, 0)
        os.fsync(peer)
        overwrite(owner, contents, b'O' * PART, PART)
        assert os.stat(b / name).st_size == 2 * PART
        verify(peer, contents)
        verify(owner, contents)


def append_order(a, b, name):
    with ExitStack() as stack:
        owner = opened(stack, a / name, os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_APPEND)
        peer = opened(stack, b / name, os.O_RDWR)
        assert os.write(owner, b'A' * CHUNK) == CHUNK
        assert os.write(owner, b'B' * PART) == PART
        contents = bytearray(b'A' * CHUNK + b'B' * PART)
        overwrite(peer, contents, b'E' * PART, CHUNK)
        os.fsync(peer)
        os.fsync(owner)
        verify(owner, contents)
        verify(peer, contents)


def sparse(a, b, name):
    with ExitStack() as stack:
        owner = opened(stack, a / name, os.O_CREAT | os.O_EXCL | os.O_RDWR)
        os.ftruncate(owner, 3 * CHUNK)
        os.fsync(owner)
        peer = opened(stack, b / name, os.O_RDONLY)
        assert os.lseek(peer, 0, os.SEEK_HOLE) == 0
        assert os.pwrite(owner, b'X' * CHUNK, CHUNK) == CHUNK
        assert os.lseek(peer, 0, os.SEEK_DATA) == CHUNK
        assert os.lseek(peer, CHUNK, os.SEEK_HOLE) == 2 * CHUNK
        os.ftruncate(owner, CHUNK)
        assert os.pread(peer, PART, CHUNK) == b''
        try:
            os.lseek(peer, 0, os.SEEK_DATA)
        except OSError as exc:
            assert exc.errno == errno.ENXIO, exc
        else:
            raise AssertionError('truncated extent remained visible via SEEK_DATA')


def metadata(a, b, name, truncate):
    with ExitStack() as stack:
        owner = opened(stack, a / name, os.O_CREAT | os.O_EXCL | os.O_RDWR)
        assert os.pwrite(owner, b'T' * PART, CHUNK) == PART
        if not truncate:
            assert os.stat(b / name).st_size == CHUNK + PART
            return
        os.truncate(b / name, 0)
        os.fsync(owner)
        assert os.fstat(owner).st_size == 0
        verify(owner, b'')


def metadata_mutations(a, b, name):
    with ExitStack() as stack:
        owner = opened(stack, a / name, os.O_CREAT | os.O_EXCL | os.O_RDWR)
        assert os.pwrite(owner, b'A' * PART, 0) == PART
        target = b / name
        os.chmod(target, 0o640)
        assert os.fstat(owner).st_mode & 0o777 == 0o640
        before = os.fstat(owner)
        os.chown(target, before.st_uid, before.st_gid)
        stamp = 1_600_000_000_123_456_789
        os.utime(target, ns=(stamp, stamp))
        os.fsync(owner)
        current = os.stat(target)
        assert (current.st_size, current.st_mtime_ns) == (PART, stamp)
        peer = opened(stack, target, os.O_RDWR)
        os.posix_fallocate(peer, 0, 2 * CHUNK)
        assert os.fstat(owner).st_size == 2 * CHUNK
        assert os.pwrite(owner, b'Z' * PART, 3 * CHUNK) == PART
        os.posix_fallocate(peer, 0, CHUNK)
        assert os.fstat(peer).st_size == 3 * CHUNK + PART
        assert os.pread(peer, PART, 3 * CHUNK) == b'Z' * PART
        assert os.pread(peer, PART, 0) == b'A' * PART


def idle_requests(cluster):
    """W2: a mount that holds a file open, with cache rights, and has nothing to do sends a few requests per
    second. It asked both metadata groups for recalls every 50 ms before (40 requests per second). The mount is one
    over TCP, whatever the others use: the count is of its socket sends."""
    if not shutil.which('strace'):
        print('NOTRUN idle_requests: strace is not installed', flush=True)
        return
    one = mount(cluster, 1, 'tcp', env=dict(cluster.env, EFS_TRANSPORT='tcp'))
    pid = one.p.pid
    with ExitStack() as stack:
        fd = opened(stack, one.path / 'idle', os.O_RDWR | os.O_CREAT)
        for _ in range(4):
            os.pwrite(fd, b'i' * PART, 0)
        os.fsync(fd)
        seconds = 3
        for window in (2, seconds):   # the first window is not judged: the mount still settles its own writes
            trace = subprocess.run(['timeout', '-s', 'INT', str(window), 'strace', '-f', '-c', '-e',
                                    'trace=sendto,sendmsg,sendmmsg,writev', '-p', str(pid)],
                                   capture_output=True, text=True)
        if 'total' not in trace.stderr:
            print(f'NOTRUN idle_requests: strace could not count: {trace.stderr[-200:]!r}', flush=True)
            return
        sends = sum(int(m[1]) for m in re.finditer(
            r'^\s*[\d.]+\s+[\d.]+\s+\d+\s+(\d+)\s+(?:\d+\s+)?(?:sendto|sendmsg|sendmmsg|writev)\s*$', trace.stderr, re.M))
        assert sends <= 20 * seconds, f'an idle mount sent {sends} requests in {seconds} s'  # 3 per second; 40 before
        print(f'idle: {sends} requests in {seconds} s', flush=True)


def exercise(a, b, c):
    cases = []
    for direction, (first, second) in enumerate(((a, b), (b, a))):
        for left, right in ((PART, PART), (PART, CHUNK), (CHUNK, PART), (CHUNK, CHUNK)):
            name = f'order-{direction}-{left}-{right}'
            cases.append((name, ordered, (first, second, name, left, right)))
            name = f'recall-{direction}-{left}-{right}'
            cases.append((name, ordered, (first, second, name, left, right, False, True)))
        name = f'disjoint-{direction}'
        cases.append((name, ordered, (first, second, name, PART, PART, True)))
        name = f'before-open-{direction}'
        cases.append((name, before_open, (first, second, name)))
        name = f'peer-first-{direction}'
        cases.append((name, peer_first, (first, second, name)))
    cases.extend([('readers', existing_readers, (a, b, c, 'readers')),
                  ('append', append_order, (a, b, 'append')),
                  ('upgrade', existing_readers, (a, b, a, 'upgrade')),
                  ('stat', metadata, (a, b, 'stat', False)),
                  ('truncate', metadata, (a, b, 'truncate', True)),
                  ('metadata-mutations', metadata_mutations, (a, b, 'metadata-mutations')),
                  ('sparse', sparse, (a, b, 'sparse'))])
    failures = []
    for name, fn, args in cases:
        try:
            fn(*args)
        except (AssertionError, OSError) as error:
            failures.append(name)
            print(f'FAIL {name} {error!r}', flush=True)
        else:
            print(f'PASS {name}', flush=True)
    if failures:
        raise AssertionError(', '.join(failures))


def recovery(cluster, a, b):
    """Production no-progress waits. SIGSTOP is reversible; SIGKILL plus wait proves death.
    Three holders of cache rights, each on its own file, and one bound for all three: a foreign open() of each file
    fails with EIO after the no-progress bound while its holder is stopped or killed and not fenced. The open of the
    file whose killed holder was fenced is admitted (D92: the fence alone releases its rights)."""
    stable = b'S' * PART
    constants = (k.root / 'include/efs/common.h').read_text()
    budget = int(re.search(r'#define EFS_IO_TIMEOUT_MS\s+(\d+)', constants)[1]) / 1000
    unfenced, fenced = mount(cluster, 1, 'killed-unfenced'), mount(cluster, 1, 'killed-fenced')
    with ExitStack() as stack, ThreadPoolExecutor(3) as pool:
        def owner_fd(mount, path):
            fd = os.open(mount.path / path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
            def close():
                try:
                    os.close(fd)
                except OSError as exc:
                    if mount.p.returncode != -signal.SIGKILL or exc.errno != errno.ENOTCONN:
                        raise
            stack.callback(close)
            warm(fd)
            assert os.write(fd, stable) == PART
            os.fsync(fd)
            return fd

        def session(mount):
            match = re.search(r'session uuid=([0-9a-f]{32}) epoch=([0-9]+)', mount.text())
            assert match, 'missing mount session identity'
            return match[1], match[2]

        def refused(label, path):
            start = time.monotonic()
            try:
                fd = os.open(b.path / path, os.O_RDWR)
            except OSError as exc:
                assert exc.errno == errno.EIO, (label, exc)
            else:
                os.close(fd)
                raise AssertionError(f'{label}: foreign open admitted without surrender or recovery')
            elapsed = time.monotonic() - start
            print(f'{label} refused in {elapsed:.3f}s', flush=True)
            assert budget * 0.9 <= elapsed < budget * 2, (label, elapsed)

        a_fd = owner_fd(a, 'paused')
        assert os.pwrite(a_fd, b'P' * PART, 0) == PART
        owner_fd(unfenced, 'unfenced')
        owner_fd(fenced, 'fenced')
        uuid = session(fenced)[0]
        for dead in (unfenced, fenced):
            dead.closing = True
            dead.p.kill()
            assert dead.p.wait() == -signal.SIGKILL
        subprocess.run([str(k.MGMT), 'raft-session', cluster.ep(1), 'fence', uuid],
                       env=cluster.env, check=True, timeout=120)
        a.p.send_signal(signal.SIGSTOP)
        try:
            pid, status = os.waitpid(a.p.pid, os.WUNTRACED)
            assert pid == a.p.pid and os.WIFSTOPPED(status)
            waits = [pool.submit(refused, 'paused', 'paused'),
                     pool.submit(refused, 'terminated before fence', 'unfenced')]
            start = time.monotonic()
            peer = opened(stack, b.path / 'fenced', os.O_RDWR)
            verify(peer, stable)
            assert os.pwrite(peer, b'B' * PART, 0) == PART
            os.fsync(peer)
            verify(peer, b'B' * PART)
            assert time.monotonic() - start < 10, 'the fence alone did not release the rights'
            for wait in waits:
                wait.result(timeout=budget * 3)
        finally:
            a.p.send_signal(signal.SIGCONT)
        verify(a_fd, b'P' * PART)


def silent_holder(cluster, a, b):
    """K329 (D151): a holder that makes no progress keeps today's EIO, and the figures are recorded. Mount a holds
    cache rights to five files (three writes each, none stored) and is stopped, not killed and not fenced. Mount b
    then calls stat(), open(O_RDONLY) with a read, open(O_WRONLY), open(O_WRONLY|O_APPEND) with a write and
    open(O_WRONLY|O_TRUNC), each on its own file, all at once. Every call must end with EIO inside two no-progress
    budgets (none returns a size, a byte or an admission, none hangs); the K329-SILENT lines carry the result and
    seconds of each, for the release note. This arm passes before and after the K329 fix: it is the limit."""
    constants = (k.root / 'include/efs/common.h').read_text()
    budget = int(re.search(r'#define EFS_IO_TIMEOUT_MS\s+(\d+)', constants)[1]) / 1000
    flags = {'stat': None, 'open_read': os.O_RDONLY, 'open_write': os.O_WRONLY,
             'open_append': os.O_WRONLY | os.O_APPEND, 'open_trunc': os.O_WRONLY | os.O_TRUNC}
    with ExitStack() as stack, ThreadPoolExecutor(len(flags)) as pool:
        for name in flags:
            fd = os.open(a.path / name, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
            stack.callback(os.close, fd)
            warm(fd)
            for i in range(3):
                assert os.pwrite(fd, b'd' * PART, i * PART) == PART

        def call(name):
            start, got = time.monotonic(), None
            try:
                if flags[name] is None:
                    got = os.stat(b.path / name).st_size
                else:
                    fd = os.open(b.path / name, flags[name])
                    try:
                        got = len(os.pread(fd, PART, 0)) if name == 'open_read' else \
                            os.write(fd, b'x' * PART) if name == 'open_append' else 'opened'
                    finally:
                        os.close(fd)
            except OSError as exc:
                got = errno.errorcode.get(exc.errno, exc.errno)
            took = time.monotonic() - start
            print(f'K329-SILENT call={name} result={got} seconds={took:.1f}', flush=True)
            return name, got, took

        stop(a)
        try:
            results = [pool.submit(call, name) for name in flags]
            done = [r.result(timeout=budget * 4) for r in results]
        finally:
            a.p.send_signal(signal.SIGCONT)
    for name, got, took in done:
        assert got == 'EIO' and took < budget * 2, f'{name}: {got} after {took:.1f} s, not EIO inside {budget * 2:.0f} s'


def fails_eio(call, *args):
    try:
        got = call(*args)
    except OSError as exc:
        assert exc.errno == errno.EIO, exc
        return
    raise AssertionError(f'{call.__name__} on a fenced mount returned {got!r:.60}')


def stop(mounted):
    mounted.p.send_signal(signal.SIGSTOP)
    pid, status = os.waitpid(mounted.p.pid, os.WUNTRACED)
    assert pid == mounted.p.pid and os.WIFSTOPPED(status)


def fence_ready(cluster, mounted):
    """efs-mgmt's fence of a mount, waiting in a shell started now. Forked while this process holds a descriptor on
    a stopped mount, the child's exec would close it and wait for a FLUSH that mount never answers."""
    uuid = re.search(r'session uuid=([0-9a-f]{32}) epoch=', mounted.text())[1]
    shell = subprocess.Popen(['sh', '-c', 'read go && exec "$0" "$@"', str(k.MGMT), 'raft-session', cluster.ep(1),
                              'fence', uuid], env=cluster.env, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)

    def fence():
        shell.communicate(b'go\n', timeout=120)
        assert shell.returncode == 0, f'fence exited {shell.returncode}'
    return fence


def fenced_resume(cluster, late=False):
    """D92: A holds a file's cache rights and is stopped; the operator fences it; B opens and writes without a second
    command. A resumes. late=False (within the 30 s bound): A, doing nothing, learns of the fence from the recall poll;
    from then on its read() and fstat() fail EIO. late=True: A stays stopped past the bound, and its first read() fails
    EIO. In both, no byte A writes after the fence is stored."""
    budget = int(re.search(r'#define EFS_IO_TIMEOUT_MS\s+(\d+)', (k.root / 'include/efs/common.h').read_text())[1]) / 1000
    a, b = mount(cluster, 1, 'cut-off'), mount(cluster, 1, 'survivor')
    with ExitStack() as stack:
        fence = fence_ready(cluster, a)
        fd = os.open(a.path / 'f', os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        warm(fd)
        assert os.write(fd, b'S' * PART) == PART
        os.fsync(fd)
        verify(fd, b'S' * PART)
        # a file A reads without cache rights: only the mount's own knowledge of the fence refuses its read()
        (b.path / 'plain').write_bytes(b'p' * PART)
        plain = opened(stack, a.path / 'plain', os.O_RDONLY)
        assert os.pread(plain, PART, 0) == b'p' * PART
        stop(a)
        try:
            stopped = time.monotonic()
            fence()
            peer = opened(stack, b.path / 'f', os.O_RDWR)
            assert os.pwrite(peer, b'B' * PART, 0) == PART
            os.fsync(peer)
            if late:
                time.sleep(max(0, stopped + budget + 2 - time.monotonic()))
        finally:
            a.p.send_signal(signal.SIGCONT)
        if not late:
            a.wait_log(r'session [0-9a-f]{32} epoch \d+ fenced', timeout=10)
        fails_eio(os.pread, fd, PART, 0)
        fails_eio(os.fstat, fd)
        fails_eio(os.pread, plain, PART, 0)
        try:
            os.pwrite(fd, b'Z' * PART, 0)
            os.fsync(fd)
        except OSError as exc:
            assert exc.errno == errno.EIO, exc
        else:
            raise AssertionError('write() and fsync() on a fenced mount both succeeded')
        try:
            os.close(fd)
        except OSError as exc:
            assert exc.errno == errno.EIO, exc
        verify(peer, b'B' * PART)
        verify(opened(stack, mount(cluster, 1, 'fresh').path / 'f', os.O_RDONLY), b'B' * PART)


def fenced_barrier(cluster, work):
    """D92: the fence also ends the fenced session's metadata barrier. A's truncate() is held with the barrier taken
    and the change not sent; A is fenced. B opens and reads the file without a second command, A's call then fails
    EIO, and the truncation is not visible. (unlink() takes no barrier of its own.)"""
    body = b'k' * PART
    control, fifo = work / 'barrier-control', work / 'barrier-fifo'
    os.mkfifo(fifo)
    b = mount(cluster, 1, 'other')
    normal = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        a = mount(cluster, 1, 'barrier', env=dict(cluster.env, EFS_FAULT_U1_HOLD=str(control)))
    finally:
        k.FUSE = normal
    (b.path / 'cut').write_bytes(body)
    ino = os.stat(a.path / 'cut').st_ino
    with ExitStack() as stack, ThreadPoolExecutor(1) as pool:
        gate = opened(stack, fifo, os.O_RDWR | os.O_NONBLOCK)
        fence = fence_ready(cluster, a)
        control.write_text(f'metadata-change 0 {fifo} {ino}\n')
        pending = pool.submit(os.truncate, a.path / 'cut', 0)
        a.wait_log(rf'u1-held phase=metadata-change ino={ino} ')
        try:
            fence()
            verify(opened(stack, b.path / 'cut', os.O_RDWR), body)
        finally:
            os.write(gate, b'L')
        fails_eio(pending.result, 40)
        verify(opened(stack, b.path / 'cut', os.O_RDONLY), body)
    print('PASS fenced_barrier: the fenced truncate() fails EIO and its barrier does not hide the file from another mount', flush=True)


def contended_recall(cluster, a, b, c):
    """Hold the owner at a real stop, restart the leader, then release all callers."""
    with ExitStack() as fds:
        fd = opened(fds, a.path / 'concurrent', os.O_RDWR | os.O_CREAT | os.O_EXCL)
        first = b'A' * PART
        warm(fd)
        assert os.pwrite(fd, first, 0) == PART
        ino = os.fstat(fd).st_ino
        k.place_leaders(cluster, 2)
        a.p.send_signal(signal.SIGSTOP)
        pid, status = os.waitpid(a.p.pid, os.WUNTRACED)
        assert pid == a.p.pid and os.WIFSTOPPED(status)
        with ThreadPoolExecutor(3) as pool:
            try:
                peer = pool.submit(os.open, b.path / 'concurrent', os.O_RDWR)
                # Path lookup cannot pass PAUSING until the old mount answers.
                b.wait_log(rf'delegation metadata ino={ino} .*phase=4 barrier=1')
                third = pool.submit(os.open, c.path / 'concurrent', os.O_RDONLY)
                c.wait_log(rf'delegation metadata ino={ino} .*phase=4 barrier=0')
                entered = threading.Event()
                def writer():
                    entered.set()
                    return os.pwrite(fd, b'C' * PART, PART)
                concurrent = pool.submit(writer)
                assert entered.wait(5) and not concurrent.done()
                cluster.stop(2, signal.SIGKILL)
                # Complete the recall against surviving voters. Restarting the
                # killed member here would let it win its old leadership back.
                assert not peer.done() and not third.done()
            finally:
                a.p.send_signal(signal.SIGCONT)
            assert concurrent.result(timeout=30) == PART
            pfd = peer.result(timeout=30)
            fds.callback(os.close, pfd)
            tfd = third.result(timeout=30)
            fds.callback(os.close, tfd)
        cluster.restart(2)
        cluster.wait_log(2, r'node \d+ listening on ')
        k.place_leaders(cluster, 3)
        want = first + b'C' * PART
        for held in (fd, pfd, tfd):
            verify(held, want)
        assert os.pwrite(pfd, b'B' * PART, 0) == PART
        os.fsync(fd)
        for held in (fd, pfd, tfd):
            verify(held, b'B' * PART + b'C' * PART)


def cancel_regrant(cluster, a, b, c):
    """Cancel an unacknowledged sole-owner offer across an inode leader change."""
    k.place_leaders(cluster, 2)
    with ExitStack() as fds:
        fa = opened(fds, a.path / 'cancel-offer', os.O_CREAT | os.O_EXCL | os.O_RDWR)
        fb = os.open(b.path / 'cancel-offer', os.O_RDWR)
        ino = os.fstat(fa).st_ino
        assert os.pwrite(fa, b'A' * PART, 0) == PART
        verify(fb, b'A' * PART)
        a.p.send_signal(signal.SIGSTOP)
        try:
            pid, status = os.waitpid(a.p.pid, os.WUNTRACED)
            assert pid == a.p.pid and os.WIFSTOPPED(status)
            os.close(fb)
            b.wait_log(rf'release ino={ino} rc=0')
            # The replicated last-peer close offers A a grant. Its process
            # cannot acknowledge while stopped. Elect a new leader before
            # C observes that same offer and opens a writable description.
            cluster.stop(2, signal.SIGKILL)
            fc = opened(fds, c.path / 'cancel-offer', os.O_RDWR)
            c.wait_log(rf'delegation metadata ino={ino} rev=\d+ phase=1 barrier=0')
            assert os.pwrite(fc, b'C' * PART, 0) == PART
        finally:
            a.p.send_signal(signal.SIGCONT)
        verify(fa, b'C' * PART)
        assert os.pwrite(fa, b'D' * PART, PART) == PART
        verify(fc, b'C' * PART + b'D' * PART)
        cluster.restart(2)
        cluster.wait_log(2, r'node \d+ listening on ')
        os.fsync(fa)
        verify(fc, b'C' * PART + b'D' * PART)
    print('PASS cancelled offer across inode leader loss and owner resume', flush=True)


def worker_pressure(cluster, separate_parents=False):
    """Two files on a paused owner must leave an unrelated syscall runnable."""
    owner = mount(cluster, 1, 'owner')
    options = ('-omax_threads=2,max_idle_threads=2',)
    if separate_parents:
        options += ('-d',)  # libfuse prints the kernel and reply INIT flags.
    peer = mount(cluster, 3, 'peer', env=dict(cluster.env, EFS_DCACHE_TRACE='1'), extra_args=options)
    peer.wait_log('workers max=2 idle=2')
    if separate_parents:
        mappings = Path(f'/proc/{peer.p.pid}/maps').read_text().splitlines()
        libraries = sorted({line.split()[-1] for line in mappings if '/libfuse3.so' in line})
        assert libraries, 'missing runtime libfuse mapping'
        print(f'pressure peer libfuse {libraries}', flush=True)
    with ExitStack() as files, ThreadPoolExecutor(3) as pool:
        healthy = opened(files, peer.path/'healthy', os.O_RDWR | os.O_CREAT | os.O_EXCL)
        assert os.pwrite(healthy, b'H', 0) == 1
        items = []
        for name in ('one', 'two'):
            if separate_parents:
                (owner.path/name).mkdir()
                name = f'{name}/file'
            fd = opened(files, owner.path/name, os.O_RDWR | os.O_CREAT | os.O_EXCL)
            warm(fd)
            assert os.pwrite(fd, b'P', 0) == 1
            items.append((name, os.fstat(fd).st_ino))
        owner.p.send_signal(signal.SIGSTOP)
        try:
            pid, status = os.waitpid(owner.p.pid, os.WUNTRACED)
            assert pid == owner.p.pid and os.WIFSTOPPED(status)
            def waiting_stat(name):
                print(f'pressure stat start name={name} tid={threading.get_native_id()} ns={time.time_ns()}', flush=True)
                try:
                    return os.stat(peer.path/name)
                finally:
                    print(f'pressure stat finish name={name} ns={time.time_ns()}', flush=True)

            waits = []
            for name, ino in items:
                waits.append(pool.submit(waiting_stat, name))
                peer.wait_log(rf'delegation metadata ino={ino} rev=\d+ phase=4 barrier=1')
                print(f'pressure pause observed name={name} ino={ino} ns={time.time_ns()}', flush=True)
            # Both exact-file PAUSING messages have appeared. A first waiter
            # that already exhausted its budget would leave a worker free.
            assert all(w.running() for w in waits), "both stat syscalls must still be pending"
            healthy_read = pool.submit(os.pread, healthy, 1, 0)
            result = healthy_read.result(timeout=8)
            assert result == b'H' and all(not w.done() for w in waits)
        finally:
            owner.p.send_signal(signal.SIGCONT)
        assert all(w.result(timeout=30).st_size == 1 for w in waits)
    print('PASS two durable pause requests leave healthy descriptor readable', flush=True)


def own_barrier(cluster):
    """A mount's own metadata change ends its cache rights and is not a loss: its next data operation asks again. A
    peer's stat() or open() is one: the mount waits twice as long, also across an own change made meanwhile."""
    env = dict(cluster.env, EFS_DCACHE_TRACE='1')
    a, b = mount(cluster, 1, 'a', env=env), mount(cluster, 2, 'b', env=env)
    with ExitStack() as files:
        fd = opened(files, a.path / 'own', os.O_RDWR | os.O_CREAT | os.O_EXCL)
        assert os.pwrite(fd, b'o' * PART, 0) == PART
        ino = os.fstat(fd).st_ino
        view = rf'delegation observe ino={ino} rev=\d+ phase='

        def asks(limit):
            """The number of the pread() with which the mount takes the rights, or None."""
            for number in range(1, limit + 1):
                mark = len(a.text())
                os.pread(fd, 1, 0)
                if re.search(view + '2 owner=1', a.text()[mark:]):
                    return number
            return None

        for name, change in (('ftruncate()', lambda: os.ftruncate(fd, 2 * PART)),
                             ('open(O_TRUNC)', lambda: os.close(os.open(a.path / 'own', os.O_WRONLY | os.O_TRUNC))),
                             ('posix_fallocate()', lambda: os.posix_fallocate(fd, 0, 3 * PART)),
                             ('fchmod()', lambda: os.fchmod(fd, 0o600)),
                             ('futimens()', lambda: os.utime(fd, ns=(1, 1)))):
            change()
            got = asks(8)
            assert got == 1, f'after its own {name} the mount asked with pread() {got}, want the next one'

        def peer(need):
            mark = len(a.text())
            need()
            # the mount's side of the recall: it drains (3, 4, 5) or already reads the shared state (0)
            a.wait_log(rf'(?s)\A.{{{mark}}}.*{view}[0345] owner=', timeout=8)

        peer(lambda: os.stat(b.path / 'own'))
        got = asks(16)
        # 7th when the mount learns of the loss inside its first read, which then does not count
        assert got in (6, 7), f'after a peer\'s stat() the mount asked with pread() {got}, want the 6th or 7th'
        peer(lambda: os.stat(b.path / 'own'))
        os.ftruncate(fd, PART)  # its own change, before the mount has read the end of the peer's recall
        got = asks(24)
        assert got in (12, 13), f'after a peer\'s stat() and an own ftruncate() the mount asked with pread() {got}, want the 12th or 13th'
        theirs = os.open(b.path / 'own', os.O_RDONLY)
        os.ftruncate(fd, 2 * PART)  # its own change while the peer has the file open
        got = asks(3)
        os.close(theirs)
        assert got is None, f'a peer has the file open and the mount took the rights with pread() {got}'
    print('PASS own changes ask again at once; a peer\'s need still doubles the wait', flush=True)


def reopen(cluster, work):
    """close() then open() on the same mount. The close's RELEASE keeps no hold on the new descriptor: not handled
    before the open(), it leaves the mount its cache rights and drains nothing; with the rights already given back,
    the first chunk-size write() takes them again. In both, write() returns its count and a read() answers while the
    members cannot complete the file's appends."""
    control = work / 'reopen-control'
    held = work / 'append-hold'   # named in the cluster's EFS_FAULT_APPEND_HOLD_FILE
    normal = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        a = mount(cluster, 1, 'a', env=dict(cluster.env, EFS_FAULT_U1_HOLD=str(control), EFS_DCACHE_TRACE='1'))
    finally:
        k.FUSE = normal
    chunk = b'r' * (128 * 1024)
    for phase, name in (('release', 'before'), ('surrender-reply', 'after')):
        fifo = work / f'reopen-{name}'
        os.mkfifo(fifo)
        with ExitStack() as files, ThreadPoolExecutor(1) as pool:
            gate = opened(files, fifo, os.O_RDWR | os.O_NONBLOCK)
            first = os.open(a.path / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            ino = os.fstat(first).st_ino
            control.write_text(f'{phase} 0 {fifo} {ino}\n')
            os.close(first)
            a.wait_log(rf'u1-held phase={phase} ino={ino} ')
            pending = pool.submit(os.open, a.path / name, os.O_RDWR | os.O_APPEND)
            try:
                if phase == 'release':
                    fd = pending.result(timeout=5)
                    held.write_text(str(ino))
                    assert os.write(fd, chunk) == len(chunk), 'short write()'
                else:
                    time.sleep(0.5)   # the open() reaches the mount while the SURRENDER's reply is held; no line shows it
                    assert not pending.done(), 'SETUP: open() returned while the release held the rights'
            finally:
                os.write(gate, b'L')
            a.wait_log(rf'u1-released phase={phase} ino={ino} ')
            try:
                if phase != 'release':
                    fd = pending.result(timeout=10)
                    held.write_text(str(ino))
                    assert os.write(fd, chunk) == len(chunk), 'short write()'
                if phase == 'release':   # the RELEASE is being handled now; its drain, if any, starts here
                    a.wait_log(rf'delegation observe ino={ino} rev=\d+ phase=\d owner=\d open=0 close=2')
                started = time.monotonic()
                assert os.pread(fd, len(chunk), 0) == chunk
                took = time.monotonic() - started
                assert took < 5, f'{name}: read() on the new descriptor took {took:.1f} s'
            finally:
                held.unlink(missing_ok=True)
            os.close(fd)
        print(f'PASS reopen {name} the rights are given back', flush=True)


def parked_open(cluster, work):
    """An open() that finds the file's rights being looked at by another call of the same mount waits for that call to
    finish, not for a timer. While the other call is held, a caught signal does not end it (K472: no EINTR); SIGKILL
    does."""
    control, fifo = work / 'parked-control', work / 'parked-fifo'
    os.mkfifo(fifo)
    normal = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        a = mount(cluster, 1, 'a', env=dict(cluster.env, EFS_FAULT_U1_HOLD=str(control), EFS_DCACHE_TRACE='1'))
    finally:
        k.FUSE = normal
    b = mount(cluster, 2, 'b')
    (b.path / 'parked').write_bytes(b'p' * PART)
    path = a.path / 'parked'

    def opens(_):
        for _ in range(100):
            os.close(os.open(path, os.O_RDONLY))
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(opens, range(8)))
    ends = re.findall(r'open-parked ino=\d+ parks=(\d+) by-timer=(\d+)', a.text())
    assert ends, 'SETUP: no open() was parked in 800'
    timed = sum(int(t) for _, t in ends)
    assert not timed, f'{timed} of {sum(int(p) for p, _ in ends)} waits of {len(ends)} parked open() calls ended by a timer'

    with ExitStack() as files, ThreadPoolExecutor(2) as pool, ThreadPoolExecutor(8) as beside:
        gate = opened(files, fifo, os.O_RDWR | os.O_NONBLOCK)
        (b.path / 'beside').write_bytes(b'q')
        fd = opened(files, path, os.O_RDONLY)
        ino = os.fstat(fd).st_ino
        warm(fd)   # the third data operation asks for the rights
        # Started before the pread(): a fork() while a direct read() is in flight can lose bytes of its buffer.
        child = subprocess.Popen([sys.executable, '-c', 'import os,signal,sys\n'
                                  'signal.signal(signal.SIGUSR1, lambda *_: sys.exit(3))\n'
                                  'sys.stdin.readline()\n'
                                  'os.open(sys.argv[1], os.O_RDONLY)', str(path)], stdin=subprocess.PIPE)
        control.write_text(f'access-reply 0 {fifo} {ino}\n')
        pending = pool.submit(os.pread, fd, PART, 0)
        try:
            a.wait_log(rf'u1-held phase=access-reply ino={ino} ')
            first = pool.submit(os.open, path, os.O_RDONLY)   # waits behind the held call, at the head of the queue
            time.sleep(0.2)

            def opens_beside(_):
                for _ in range(50):
                    os.close(os.open(a.path / 'beside', os.O_RDONLY))
            # Another file's parked open()s are not held up by the ones still waiting in front of them.
            for done in [beside.submit(opens_beside, n) for n in range(8)]:
                done.result(timeout=4)
            assert not first.done(), 'SETUP: open() returned while the other call was held'
            child.stdin.write(b'\n')
            child.stdin.flush()
            time.sleep(0.5)   # the open() reaches the mount; no line shows it
            assert child.poll() is None, 'SETUP: open() returned while the other call was held'
            child.send_signal(signal.SIGUSR1)
            time.sleep(1)   # status 3: the open() returned EINTR and the handler ran
            assert child.poll() is None, f'open() ended on SIGUSR1 with status {child.returncode}'
            child.kill()
            assert child.wait(timeout=4) == -signal.SIGKILL, f'killed open() ended with {child.returncode}'
            assert f'u1-released phase=access-reply ino={ino} ' not in a.text(), 'SETUP: the hold ended first'
        finally:
            os.write(gate, b'L')
            if child.poll() is None:
                child.kill()
                child.wait()
        os.close(first.result(timeout=5))   # woken by the held call's own release
        assert pending.result(timeout=30) == b'p' * PART
    print(f'PASS {len(ends)} parked open() calls woken, none by a timer; SIGKILL ends one, SIGUSR1 does not', flush=True)


def open_pressure(cluster):
    """Use O_PATH to reach two regular OPEN callbacks without sibling lookup serialization."""
    owner = mount(cluster, 1, 'owner', env=dict(cluster.env, EFS_DCACHE_TRACE='1'))
    peer = mount(cluster, 3, 'peer', env=dict(cluster.env, EFS_DCACHE_TRACE='1'),
                   extra_args=('-omax_threads=2,max_idle_threads=2',))
    peer.wait_log('workers max=2 idle=2')
    with ExitStack() as files, ThreadPoolExecutor(3) as pool:
        healthy = opened(files, peer.path/'healthy', os.O_RDWR | os.O_CREAT | os.O_EXCL)
        assert os.pwrite(healthy, b'H', 0) == 1
        targets = []
        for name in ('first', 'second'):
            writer = opened(files, owner.path/name, os.O_RDWR | os.O_CREAT | os.O_EXCL)
            path_fd = opened(files, peer.path/name, os.O_PATH)
            ino = os.fstat(writer).st_ino
            # D83: the create gave the owner the rights and the peer's lookup just took them back (a barrier);
            # the owner asks again with its data operations until it holds them, so the peer's open() recalls.
            held = rf'delegation observe ino={ino} rev=\d+ phase=2 owner=1'
            had = len(re.findall(held, owner.text()))
            for _ in range(64):
                if len(re.findall(held, owner.text())) > had:
                    break
                os.pread(writer, 1, 0)
            else:
                raise AssertionError(f'owner did not regain the rights of {name}')
            assert os.pwrite(writer, b'P', 0) == 1
            targets.append((path_fd, ino))
        owner.p.send_signal(signal.SIGSTOP)
        try:
            pid, status = os.waitpid(owner.p.pid, os.WUNTRACED)
            assert pid == owner.p.pid and os.WIFSTOPPED(status)
            waits = []
            for path_fd, ino in targets:
                waits.append(pool.submit(os.open, f'/proc/self/fd/{path_fd}', os.O_RDONLY))
                peer.wait_log(rf'delegation observe ino={ino} .*phase=3 owner=0 open=1')
            assert all(w.running() for w in waits)
            assert pool.submit(os.pread, healthy, 1, 0).result(timeout=8) == b'H'
            assert all(w.running() for w in waits)
        finally:
            owner.p.send_signal(signal.SIGCONT)
        for w in waits:
            fd = w.result(timeout=30)
            files.callback(os.close, fd)
            assert os.pread(fd, 2, 0) == b'P'
    print('PASS two recalled opens leave an unrelated read runnable', flush=True)


def held_cancel_writer(path, data, control):
    # No regular FUSE descriptor may be inherited by a management or observer
    # process while the mount that would service its close is stopped.
    with ExitStack() as files, control:
        fd = opened(files, path, os.O_CREAT | os.O_EXCL | os.O_RDWR)
        warm(fd)
        assert os.write(fd, data) == PART
        control.send(os.fstat(fd).st_ino)
        if control.recv() == 'read':
            control.send(os.pread(fd, PART, 0))


def cancel_stat(cluster):
    """Interrupt a parked lookup. Its durable cancellation leaves A's bytes protected."""
    owner = mount(cluster, 1, 'owner', env=dict(cluster.env, EFS_DCACHE_TRACE='1'))
    peer = mount(cluster, 2, 'peer', env=dict(cluster.env, EFS_DCACHE_TRACE='1'))
    path = peer.path / 'cancel-stat'
    data = b'Q' * PART
    ctx = multiprocessing.get_context('spawn')
    control, child_control = ctx.Pipe()
    writer = ctx.Process(target=held_cancel_writer, args=(owner.path / path.name, data, child_control))
    writer.start()
    child_control.close()
    try:
        assert control.poll(8), 'owner write did not complete'
        ino = control.recv()
        def committed_size():
            for member in sorted(cluster.procs):
                rc, reply = k.mgmt(cluster.env, 'raft-getattr', cluster.ep(member), str(ino))
                value = re.search(r'\bsize=(\d+)\b', reply)
                if not rc and 'status=0 ' in reply and value:
                    return int(value.group(1))
            raise AssertionError(f'no authoritative inode reply for {ino}')

        owner.p.send_signal(signal.SIGSTOP)
        child = None
        try:
            pid, status = os.waitpid(owner.p.pid, os.WUNTRACED)
            assert pid == owner.p.pid and os.WIFSTOPPED(status)
            assert committed_size() == 0, 'setup: dirty bytes already published'
            child = subprocess.Popen([sys.executable, '-c', 'import os,sys;os.stat(sys.argv[1])', str(path)],
                                     close_fds=True)
            peer.wait_log(rf'delegation metadata ino={ino} rev=\d+ phase=4 barrier=1')
            assert child.poll() is None
            child.kill()
            assert child.wait(timeout=8) == -signal.SIGKILL
            peer.wait_log(rf'delegation cancel complete ino={ino} gen=\d+ seq=\d+')
            # Neither the kill nor the cancellation can relinquish A's grant.
            assert committed_size() == 0
        finally:
            owner.p.send_signal(signal.SIGCONT)
            if child is not None and child.poll() is None:
                child.kill()
                child.wait(timeout=8)
        # No new peer OPEN or second metadata barrier may trigger this offer.
        # Require the owner to observe RECALL, then fresh OFFER and EXCLUSIVE.
        prefix = rf'delegation observe ino={ino} rev=\d+ phase='
        owner.wait_log(rf'(?s){prefix}3 owner=1.*{prefix}1 owner=1.*{prefix}2 owner=1', timeout=8)
        assert path.read_bytes() == data
        control.send('read')
        assert control.poll(8) and control.recv() == data
        writer.join(8)
        assert writer.exitcode == 0
    finally:
        control.close()
        if writer.is_alive():
            writer.terminate()
            writer.join(8)
        if writer.is_alive():
            writer.kill()
            writer.join()
    print('PASS interrupted stat retired its barrier before the owner resumed', flush=True)


def lost_access_reply(cluster, work):
    """A fresh view resolves an ambiguous ACCESS after a leader handoff."""
    first = mount(cluster, 1, 'first')
    second = mount(cluster, 2, 'second')
    control, fifo = work / 'hold', work / 'release'
    os.mkfifo(fifo)
    normal = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        third = mount(cluster, 3, 'third', env=dict(cluster.env, EFS_FAULT_U1_HOLD=str(control), EFS_DCACHE_TRACE='1'))
    finally:
        k.FUSE = normal
    with ExitStack() as fds, ThreadPoolExecutor(1) as pool:
        a = opened(fds, first.path/'access', os.O_CREAT | os.O_EXCL | os.O_RDWR)
        assert os.write(a, b'A' * PART) == PART
        b = opened(fds, second.path/'access', os.O_RDWR)
        verify(b, b'A' * PART)
        ino = os.fstat(a).st_ino
        k.place_leaders(cluster, 2)
        release = opened(fds, fifo, os.O_RDWR | os.O_NONBLOCK)
        # The third mount's third data operation asks (ACCESS); its reply is the one dropped.
        fd = opened(fds, third.path/'access', os.O_RDWR)
        warm(fd)
        control.write_text(f'access-reply 0 {fifo}\n')
        pending = pool.submit(os.pread, fd, PART, 0)
        try:
            third.wait_log(rf'u1-held phase=access-reply ino={ino} ci=0')
            looks = third.text().count(f'delegation observe ino={ino} ')
            k.place_leaders(cluster, 3)
            assert os.pwrite(b, b'B' * PART, 0) == PART and not pending.done()
            assert f'u1-released phase=access-reply ino={ino} ' not in third.text()
        finally:
            os.write(release, b'L')
        assert pending.result(timeout=30) == b'B' * PART, 'the read held across the handoff returned bytes older than a completed write'
        third.wait_log(rf'u1-released phase=access-reply ino={ino} ci=0 rc=-1\n')
        # The lost reply is not the end: the mount reads the file's cache state again.
        deadline = time.monotonic() + 8
        while third.text().count(f'delegation observe ino={ino} ') == looks:
            assert time.monotonic() < deadline, 'no fresh view after the lost ACCESS reply'
            time.sleep(0.02)
        verify(fd, b'B' * PART)
        assert os.pwrite(fd, b'C' * PART, 0) == PART
        verify(a, b'C' * PART)
        verify(b, b'C' * PART)
    print('PASS lost shared ACCESS reply across leader handoff', flush=True)


def created_lost_reply(cluster, work):
    """D83: the members gave a create's open step the file's cache rights and the reply never reached the mount.
    open(O_CREAT) on that mount returns -1 or a descriptor; either way another mount's open(), pwrite(), fsync()
    and stat() of the file complete, and the first mount never has the file open in between."""
    marker = work / 'create-adopt-reply'
    normal = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/symlink-replay-client'
        creator = mount(cluster, 1, 'creator', env=dict(cluster.env, EFS_FAULT_CREATE_ADOPT_REPLY_FILE=str(marker), EFS_DCACHE_TRACE='1'))
    finally:
        k.FUSE = normal
    other = mount(cluster, 2, 'other')
    marker.write_text('')
    try:
        os.close(os.open(creator.path/'lost', os.O_CREAT | os.O_EXCL | os.O_RDWR))
        outcome = 'a descriptor'
    except OSError as e:
        outcome = errno.errorcode[e.errno]
    assert 'test-create-adopt-reply-loss' in creator.text(), 'the reply was not dropped'
    print(f'open(O_CREAT) with its reply dropped returned {outcome}', flush=True)
    started = time.monotonic()
    with ExitStack() as fds:
        try:
            b = opened(fds, other.path/'lost', os.O_RDWR)
        except FileNotFoundError:
            assert outcome != 'a descriptor', 'a create that returned a descriptor left no file'
            b = opened(fds, other.path/'lost', os.O_CREAT | os.O_EXCL | os.O_RDWR)
        assert os.pwrite(b, b'B' * PART, 0) == PART
        os.fsync(b)
        assert os.stat(other.path/'lost').st_size == PART
        verify(b, b'B' * PART)
        took = time.monotonic() - started
        assert took < 5, f'the other mount waited {took:.1f} s on rights no descriptor holds'
        a = opened(fds, creator.path/'lost', os.O_RDWR)
        verify(a, b'B' * PART)
    print('PASS a create whose open step reply was lost leaves no rights behind', flush=True)


def settled_commits(cluster):
    """The members' commit sum over both groups, read when two reads 0.1 s apart are equal."""
    def commits():
        status, out = k.mgmt(cluster.env, 'raft-status', cluster.ep(1))
        return sum(int(c) for c in re.findall(r'group \d+ hosted=\d+ .*?commit=(\d+)', out))
    seen, end = commits(), time.monotonic() + 10
    while time.monotonic() < end:
        time.sleep(0.1)
        now = commits()
        if now == seen:
            return now
        seen = now
    raise AssertionError('the members\' commit sum did not stop moving in 10 s')


def stat_beside_creates(cluster):
    """K236: another mount's stat() of a mount's files beside that mount's own create load. Four mounts create and
    close unwritten files from 8 threads each (one mount alone does not show the defect). After 1 s of that, another mount's stat() of a file the loaded mount holds
    open with 12 KiB unstored returns 12288, and of a file it has just closed returns 0, each inside 5 s; then the
    loaded mount unmounts inside 5 s. With the give-back in the close commit (c0cbf1505) the mount listed one look
    per closed file without bound: the stat() waited 30 s and returned -1 EIO, and unmount waited on the list."""
    creator, other = mount(cluster, 1, 'creator'), mount(cluster, 2, 'other')
    loaded = [creator] + [mount(cluster, node, f'loaded{node}') for node in (2, 3, 1)]
    new = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    os.mkdir(creator.path / 'held')
    dirs = [m.path / f'load{n}-{i}' for n, m in enumerate(loaded) for i in range(8)]
    for d in dirs:
        os.mkdir(d)
    stop, made, failed = threading.Event(), [0] * len(dirs), [None] * len(dirs)

    def load(i):
        while not stop.is_set():
            try:
                os.close(os.open(dirs[i] / f'f{made[i]}', new, 0o644))
            except OSError as e:
                failed[i] = errno.errorcode.get(e.errno, e.errno)   # judged after the join: without the load the case shows nothing
                break
            made[i] += 1
    threads = [threading.Thread(target=load, args=(i,)) for i in range(len(dirs))]
    for t in threads:
        t.start()
    try:
        time.sleep(1)   # the load itself: the defect needed the mount to be closing files faster than it looked
        for name, size in (('open', 12288), ('closed', 0)):
            fd = os.open(creator.path / 'held' / name, new, 0o644)
            for i in range(size // 4096):
                assert os.pwrite(fd, b'd' * 4096, i * 4096) == 4096
            if not size:
                os.close(fd)
            started = time.monotonic()
            try:
                seen = os.stat(other.path / 'held' / name).st_size
            except OSError as e:
                seen = errno.errorcode[e.errno]
            took = time.monotonic() - started
            if size:
                os.close(fd)
            assert seen == size and took < 5, f'another mount\'s stat() of the {name} file beside the load: {seen} after {took:.1f} s, not {size} inside 5 s'
    finally:
        stop.set()
        for t in threads:
            t.join()
    assert not any(failed) and all(made), f'the create load did not run on every thread: errors {failed}, files {made}'
    started = time.monotonic()
    creator.close()
    took = time.monotonic() - started
    assert took < 5, f'unmount after {sum(made)} files created and closed took {took:.1f} s'
    print(f'PASS another mount\'s stat() beside a mount\'s create load, and the unmount after {sum(made)} files ({took:.1f} s)', flush=True)


def created_commits(cluster, work):
    """D83: a new file written once and closed at once. The flush then meets the telling of the other metadata group
    that the create's worker has begun. The members tell once: the file costs 11 commits (create, open step, close;
    telling 2; publication 3; the give-back at the last close() 1 and telling it 2), not 13 with the telling done
    twice. The sum also counts a periodic commit (one per group and second), so it is 11 per file and fewer than
    one more."""
    creator = mount(cluster, 1, 'creator')
    directory = creator.path / 'd'   # not the root: a desktop's trash daemon looks new files up there
    os.mkdir(directory)

    settled = lambda: settled_commits(cluster)
    before, files = settled(), 12
    for i in range(files):
        fd = os.open(directory / f'f{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        os.pwrite(fd, b'd' * 4096, 0)
        os.close(fd)
    spent = settled() - before
    print(f'created_commits: {spent} commits for {files} written files', flush=True)
    assert 11 * files <= spent < 12 * files, f'{spent / files} commits per new written file, not 11 to under 12'
    before += spent
    for i in range(files):
        os.close(os.open(directory / f'u{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
    spent = settled() - before
    print(f'created_commits: {spent} commits for {files} unwritten files', flush=True)
    # create, open step, close, the give-back, telling 2 + 2
    assert 8 * files <= spent < 9 * files, f'{spent / files} commits per new unwritten file, not 8 to under 9'


def created_window_peer(cluster, work):
    """List 3(a) 1(b). Mount A has created a file and its pwrite() has returned (cached, under the rights the create
    gave it); A's worker is held, so the other metadata group has not been told of those rights. Inside that window
    mount B does open(), pread(), pwrite(), fsync(); then A reads, writes and fsync()s. No acknowledged pwrite() is
    lost, B's pread() returns A's bytes (not what B fetched before its lease edge, not a short read), both mounts
    read the same bytes after both fsync() calls returned 0, and B's open() returns inside OPEN_S of A's worker
    being let go (it cannot return while A holds the rights, and the hook holds the thread that gives them back)."""
    OPEN_S = 3
    control, held = work / 'hold-window', work / 'worker-window'
    os.mkfifo(held)
    normal = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        creator = mount(cluster, 1, 'creator-window', env=dict(cluster.env, EFS_FAULT_U1_HOLD=str(control)))
    finally:
        k.FUSE = normal
    other = mount(cluster, 2, 'other-window', env=dict(cluster.env, EFS_DCACHE_TRACE='1'))
    with ExitStack() as fds, ThreadPoolExecutor(1) as pool:
        worker = opened(fds, held, os.O_RDWR | os.O_NONBLOCK)
        control.write_text(f'created-view 0 {held}\n')
        a = opened(fds, creator.path/'window', os.O_CREAT | os.O_EXCL | os.O_RDWR)
        try:
            creator.wait_log(r'u1-held phase=created-view ')
            contents = bytearray(b'A' * (2 * PART))
            overwrite(a, contents, bytes(contents), 0)
            ino = os.fstat(a).st_ino
            pending = pool.submit(os.open, other.path/'window', os.O_RDWR)
            # A member has answered B's rights request with a recall of A's rights: B's request came inside the
            # window. A's worker, the hook's captive, is what gives the rights back, so B's open() is timed from
            # the moment the worker is let go (held, it would return when the hook's own 8 s run out).
            other.wait_log(rf'delegation metadata ino={ino} rev=\d+ phase=\d+ barrier=1 ')
            # Longer than the 0.9 s a member holds a waiting rights request before it answers "ask again": an
            # open() that took such an answer for the rights would have returned by now.
            done, _ = futures_wait([pending], timeout=1.5)
            assert not done, 'another mount\'s open() returned while the creator still held the rights'
            started = time.monotonic()
            os.write(worker, b'G')
            b = pending.result(timeout=30)
            fds.callback(os.close, b)
            took = time.monotonic() - started
            assert took < OPEN_S, f'another mount\'s open() inside the window returned {took:.1f} s after the creator\'s worker was let go'
            try:
                verify(b, contents)
            except AssertionError as e:
                raise AssertionError(f'another mount\'s pread() inside the window returned old bytes or a short read: {e}')
            overwrite(b, contents, b'B' * PART, PART // 2)
            os.fsync(b)
            verify(a, contents)
            overwrite(a, contents, b'C' * 1024, PART)
            os.fsync(a)
        finally:
            os.write(worker, b'G')
        verify(b, contents)
        verify(a, contents)
    print(f'PASS another mount opens, reads and writes a new file before the other group knows its rights (open() {took:.2f} s)', flush=True)


def created_first_flush(cluster, work):
    """D83: the creating mount's first flush of a new file asks the members whether both metadata groups know the
    create's grant. Here the mount's own worker has not asked yet and the flush's first question fails (as in an
    election or with a lost request): fsync() returns 0 without waiting for the worker, and another mount's stat() and
    pread() return the bytes."""
    control, held, fail = work / 'hold', work / 'worker', work / 'ask'
    os.mkfifo(held)
    os.mkfifo(fail)
    normal = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        creator = mount(cluster, 1, 'creator', env=dict(cluster.env, EFS_FAULT_U1_HOLD=str(control), EFS_DCACHE_TRACE='1'))
    finally:
        k.FUSE = normal
    other = mount(cluster, 2, 'other')
    with ExitStack() as fds, ThreadPoolExecutor(1) as pool:
        worker = opened(fds, held, os.O_RDWR | os.O_NONBLOCK)
        ask = opened(fds, fail, os.O_RDWR | os.O_NONBLOCK)
        control.write_text(f'created-view 0 {held}\n')
        a = opened(fds, creator.path/'first', os.O_CREAT | os.O_EXCL | os.O_RDWR)
        try:
            creator.wait_log(r'u1-held phase=created-view ')
            control.write_text(f'grant-view 0 {fail}\n')
            assert os.pwrite(a, b'A' * PART, 0) == PART
            started = time.monotonic()
            pending = pool.submit(os.fsync, a)
            try:
                creator.wait_log(r'u1-held phase=grant-view ')
            finally:
                os.write(ask, b'L')
            pending.result(timeout=30)
            took = time.monotonic() - started
            # The worker is still held: the flush asked again by itself. Left to the worker, fsync() returns only
            # when the worker gets through (here when its hold runs out, about 7 s).
            assert took < 3, f'fsync() of a new file waited {took:.1f} s for the mount\'s worker'
        finally:
            os.write(worker, b'G')
        assert os.stat(other.path/'first').st_size == PART
        verify(opened(fds, other.path/'first', os.O_RDWR), b'A' * PART)
    print('PASS a failed rights query in a new file\'s first flush is asked again', flush=True)


def lost_owner_replies(cluster, work):
    """Drop confirmed grant and surrender replies while leadership changes."""
    control = work / 'hold'
    regular = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        owner = mount(cluster, 1, 'owner', env=dict(cluster.env, EFS_FAULT_U1_HOLD=str(control), EFS_DCACHE_TRACE='1'))
    finally:
        k.FUSE = regular
    peer = mount(cluster, 2, 'peer')
    with ExitStack() as fds, ThreadPoolExecutor(1) as pool:
        def drop(phase, leader, call, *args):
            fifo = work / phase
            os.mkfifo(fifo)
            release = opened(fds, fifo, os.O_RDWR | os.O_NONBLOCK)
            control.write_text(f'{phase} 0 {fifo}\n')
            pending = pool.submit(call, *args)
            try:
                owner.wait_log(rf'u1-held phase={phase} ino=\d+ ci=0')
                before = cluster.leader_placement(2)
                after = k.place_leaders(cluster, leader)
                for group in (0, 2):
                    assert before[group] != after[group] == cluster.node_id(leader), (phase, before, after)
                print(f'{phase} held throughout handoff: {before} -> {after}', flush=True)
                assert f'u1-released phase={phase} ' not in owner.text()
            finally:
                os.write(release, b'L')
            lost = time.monotonic()
            result = pending.result(timeout=30)
            print(f'{phase}: the call returned {time.monotonic() - lost:.2f} s after its reply was lost', flush=True)
            owner.wait_log(rf'u1-released phase={phase} ino={ino} ci=0 rc=-1\n')
            return result

        # Group 2 retires logical member 1 when member 4 joins. Use
        # the third voter of each group, leaving 2 and 3 for the two
        # handoffs below. A refused management operation fails setup.
        initial = {0: 1, 2: 4 if 4 in cluster.ports else 1}
        for group, member in initial.items():
            placed = k.place_leaders(cluster, member, groups=(group,))
            assert placed[group] == cluster.node_id(member), (group, placed)
        # The owner's third data operation asks for the grant, its reply is dropped; the peer's open() recalls it.
        a = opened(fds, owner.path/'lost-owner', os.O_CREAT | os.O_EXCL | os.O_RDWR)
        ino = os.fstat(a).st_ino
        warm(a)
        assert drop('grant-reply', 2, os.pwrite, a, b'A' * PART, 0) == PART
        # The grant was applied although its reply was lost: the owner finds that out from the stored state.
        owner.wait_log(rf'delegation observe ino={ino} rev=\d+ phase=2 owner=1', timeout=8)
        b = drop('surrender-reply', 3, os.open, peer.path/'lost-owner', os.O_RDWR)
        fds.callback(os.close, b)
        verify(b, b'A' * PART)
        assert os.pwrite(b, b'B' * PART, 0) == PART
        verify(a, b'B' * PART)
        os.fsync(a)
        verify(b, b'B' * PART)
    print('PASS dropped owner grant and surrender replies across leader handoffs', flush=True)


def failed_shared_write(cluster, work):
    """D53 and D74: a pwrite() that returned -1 on a file two mounts hold open is never stored later."""
    peer = mount(cluster, 2, 'peer')
    control = work / 'hold'
    normal = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        owner = mount(cluster, 1, 'owner', env=dict(cluster.env, EFS_FAULT_U1_HOLD=str(control)))
    finally:
        k.FUSE = normal
    settle = 1.0  # ten times the 100 ms background round that re-sent the bytes
    with ExitStack() as fds:
        a = opened(fds, owner.path / 'failed', os.O_CREAT | os.O_EXCL | os.O_RDWR)
        contents = bytearray(b'0' * (3 * PART))
        overwrite(a, contents, bytes(contents), 0)
        os.fsync(a)
        b = opened(fds, peer.path / 'failed', os.O_RDWR)
        verify(b, contents)
        ino = os.fstat(a).st_ino
        rounds = iter(range(100))

        def refused(payload, offset, phase='report-send', ci=0, fd=None, discards=1, on=None):
            """One write on the owner that fails inside the call: its metadata commit (or its upload) is refused."""
            fifo = work / f'refuse-{next(rounds)}'
            os.mkfifo(fifo)
            release = opened(fds, fifo, os.O_RDWR | os.O_NONBLOCK)
            os.write(release, b'L')
            line = f'u1-released phase={phase} ino={ino} ci={ci} rc=-1\n'
            held = owner.text().count(line)
            taken = owner.text().count(f'shared-take-back ino={ino} ')
            control.write_text(f'{phase} {ci} {fifo} {ino}\n')
            try:
                count = os.write(fd, payload) if fd is not None else os.pwrite(a if on is None else on, payload, offset)
            except OSError as exc:
                assert exc.errno == errno.EIO, exc
            else:
                raise AssertionError(f'write returned {count}: the mount did not commit inside the call (not shared?)')
            # The failure was inside the call (the mount was in shared mode), and the call discarded its bytes.
            assert owner.text().count(line) == held + 1
            if discards is not None:
                assert owner.text().count(f'shared-take-back ino={ino} ') == taken + discards
            assert not control.exists()

        # D53 alone: no other call follows the failed one.
        refused(b'X' * PART, PART)
        time.sleep(settle)
        verify(b, contents)
        verify(a, contents)
        # D74: the other mount's later completed pwrite() stays.
        refused(b'X' * PART, PART)
        overwrite(b, contents, b'Y' * PART, PART)
        time.sleep(settle)
        verify(b, contents)
        verify(a, contents)
        # A failed extension leaves the size alone on both mounts.
        refused(b'X' * PART, len(contents))
        time.sleep(settle)
        assert os.fstat(a).st_size == os.fstat(b).st_size == len(contents)
        verify(b, contents)
        verify(a, contents)
        # No wait: the owner's own fsync() and close() succeed and send nothing of the failed call.
        refused(b'X' * PART, PART)
        os.fsync(a)
        os.close(os.dup(a))
        verify(b, contents)
        verify(a, contents)
        # C10: the failed pwrite() is the last call on its open description; close() returns 0 and a mount that
        # starts afterwards reads none of it.
        last = os.open(owner.path / 'failed', os.O_RDWR)
        try:
            refused(b'X' * PART, PART, on=last)
        finally:
            os.close(last)  # raises if close() fails
        fresh = mount(cluster, 3, 'fresh')
        assert (fresh.path / 'failed').read_bytes() == bytes(contents), 'a mount started after close() reads the failed write'
        verify(b, contents)
        # The upload fails instead of the commit.
        refused(b'X' * PART, PART, phase='put')
        os.fsync(a)
        verify(b, contents)
        verify(a, contents)
        # One write over two chunks whose second chunk is refused: neither chunk is stored, the size stays.
        refused(b'X' * (2 * PART), CHUNK - PART, ci=1)
        os.fsync(a)
        assert os.fstat(a).st_size == os.fstat(b).st_size == len(contents)
        verify(b, contents)
        verify(a, contents)
        # O_APPEND (commit refused, EIO): the failed call gives its reservation back, so nothing of it is stored,
        # the size stays, and the other mount's next append returns in normal time and lands at that size.
        ap = opened(fds, owner.path / 'failed', os.O_WRONLY | os.O_APPEND)
        refused(b'A' * PART, 0, fd=ap)
        os.fsync(ap)
        assert os.fstat(a).st_size == os.fstat(b).st_size == len(contents)
        bp = opened(fds, peer.path / 'failed', os.O_WRONLY | os.O_APPEND)
        start = time.monotonic()
        assert os.write(bp, b'P' * PART) == PART
        assert time.monotonic() - start < 5, 'the other mount\'s append waited for the failed one'
        contents.extend(b'P' * PART)
        assert os.fstat(a).st_size == os.fstat(b).st_size == len(contents)
        verify(b, contents)
        verify(a, contents)
        # The owner's retry appends one copy.
        assert os.write(ap, b'A' * PART) == PART
        contents.extend(b'A' * PART)
        verify(b, contents)
        verify(a, contents)
        assert (fresh.path / 'failed').read_bytes() == bytes(contents)
        # The cause is gone: the same calls succeed, and nothing fails late.
        overwrite(a, contents, b'Z' * PART, PART)
        contents.extend(b'E' * PART)
        assert os.pwrite(a, b'E' * PART, len(contents) - PART) == PART
        os.fsync(a)
        verify(b, contents)
        verify(a, contents)
    print('PASS failed shared pwrite: not stored later (commit or upload refused, one or two chunks), not over a later '
          'write, size kept, fsync and close send nothing (also the last close, read by a fresh mount), retry works',
          flush=True)


class Aio:
    """Linux native AIO by system call (x86-64). The mount does not ask for FUSE_ASYNC_DIO (K388), so
    io_submit() hands over one write at a time and returns when the last one is answered."""
    SETUP, DESTROY, GETEVENTS, SUBMIT, PWRITE = 206, 207, 208, 209, 1

    class Iocb(ctypes.Structure):
        _fields_ = [('data', ctypes.c_uint64), ('key', ctypes.c_uint32), ('rw_flags', ctypes.c_uint32),
                    ('opcode', ctypes.c_uint16), ('reqprio', ctypes.c_int16), ('fd', ctypes.c_uint32),
                    ('buf', ctypes.c_uint64), ('nbytes', ctypes.c_uint64), ('offset', ctypes.c_int64),
                    ('reserved2', ctypes.c_uint64), ('flags', ctypes.c_uint32), ('resfd', ctypes.c_uint32)]

    class Event(ctypes.Structure):
        _fields_ = [('data', ctypes.c_uint64), ('obj', ctypes.c_uint64), ('res', ctypes.c_int64), ('res2', ctypes.c_int64)]

    def __init__(self):
        assert platform.machine() in ('x86_64', 'aarch64'), 'system call numbers of these two only'
        self.libc = ctypes.CDLL(None, use_errno=True)
        self.libc.syscall.restype = ctypes.c_long
        if platform.machine() == 'aarch64':
            self.SETUP, self.DESTROY, self.GETEVENTS, self.SUBMIT = 0, 1, 4, 2
        self.context = ctypes.c_ulong(0)
        assert self.libc.syscall(self.SETUP, 8, ctypes.byref(self.context)) == 0, os.strerror(ctypes.get_errno())
        self.kept = []

    def submit(self, fd, writes):
        """writes: (payload, offset). One io_submit() for all of them."""
        blocks = (self.Iocb * len(writes))()
        for i, (payload, offset) in enumerate(writes):
            page = mmap.mmap(-1, len(payload))
            page.write(payload)
            self.kept.append(page)
            blocks[i] = self.Iocb(data=i, opcode=self.PWRITE, fd=fd, nbytes=len(payload), offset=offset,
                                  buf=ctypes.addressof(ctypes.c_char.from_buffer(page)))
        pointers = (ctypes.POINTER(self.Iocb) * len(writes))(*[ctypes.pointer(b) for b in blocks])
        self.kept.append((blocks, pointers))
        assert self.libc.syscall(self.SUBMIT, self.context, len(writes), pointers) == len(writes), \
            os.strerror(ctypes.get_errno())

    def results(self, count):
        """The return value of each write, by its index: bytes written, or -errno."""
        events = (self.Event * count)()
        got = self.libc.syscall(self.GETEVENTS, self.context, count, count, events, None)
        assert got == count, (got, os.strerror(ctypes.get_errno()))
        return {e.data: e.res for e in events}


SYSCALL = ({'pread': 67, 'pwrite': 68, 'close': 57, 'fsync': 82, 'ftruncate': 46, 'fallocate': 47}
           if platform.machine() == 'aarch64' else
           {'pread': 17, 'pwrite': 18, 'close': 3, 'fsync': 74, 'ftruncate': 77, 'fallocate': 285})   # x86-64
SECOND_PROCESS = ('import os,sys\nfd=os.open(sys.argv[1],os.O_WRONLY)\nprint(flush=True)\nsys.stdin.readline()\n'
                  'os.pwrite(fd,b"P"*4096,int(sys.argv[2]))')


def child_syscall_readable():
    """inside() reads /proc/PID/syscall of a child; ptrace_scope 2 refuses that."""
    child = subprocess.Popen(['sleep', '10'])
    try:
        Path(f'/proc/{child.pid}/syscall').read_text()
        return True
    except PermissionError:
        return False
    finally:
        child.kill()
        child.wait()


def inside(task, call, returned=lambda: False):
    """The task is blocked in that system call, or the call has returned."""
    deadline = time.monotonic() + 5
    while not returned() and Path(f'/proc/{task}/syscall').read_text().split()[0] != str(SYSCALL[call]):
        assert time.monotonic() < deadline, f'{task} never entered {call}'
        time.sleep(0.01)


def concurrent_shared_writes(cluster, work):
    """Calls of one file made while an io_submit() write of it is unanswered, the write then failing: the failed
    bytes are never stored and no acknowledged write is lost (D53). Without FUSE_ASYNC_DIO (K388, D129) the kernel
    holds most of those calls until the write is answered, and each such route asserts that from libfuse's own
    request log; a read() reaches the mount, and close() does on some kernels (6.12, not el9's 5.14)."""
    peer = mount(cluster, 2, 'peer')
    control = work / 'hold'
    normal = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        owner = mount(cluster, 1, 'owner', env=dict(cluster.env, EFS_FAULT_U1_HOLD=str(control)), extra_args=('-d',))
    finally:
        k.FUSE = normal
    failures = []

    def round_done(name, note, wrong=''):
        print(f'ROUND {name}: {"FAIL " + wrong if wrong else "PASS"}; {note}', flush=True)
        if wrong:
            failures.append(f'{name}: {wrong}')

    with ExitStack() as fds, ThreadPoolExecutor(2) as pool:
        a = opened(fds, owner.path / 'pair', os.O_CREAT | os.O_EXCL | os.O_RDWR)
        contents = bytearray(b'0' * (2 * PART))
        overwrite(a, contents, bytes(contents), 0)
        os.fsync(a)
        b = opened(fds, peer.path / 'pair', os.O_RDWR)
        verify(b, contents)
        direct = opened(fds, owner.path / 'pair', os.O_RDWR | os.O_DIRECT)
        ino = os.fstat(a).st_ino
        aio = Aio()

        def stored():
            verify(b, contents)
            os.fsync(a)
            verify(b, contents)
            verify(a, contents)

        def held_write(name, writes):
            """io_submit() of writes from a thread, the first held in its commit, which the release then refuses."""
            fifo = work / name
            os.mkfifo(fifo)
            release = opened(fds, fifo, os.O_RDWR | os.O_NONBLOCK)
            held = owner.text().count(f'u1-held phase=report-send ino={ino} ci=0\n')
            control.write_text(f'report-send 0 {fifo} {ino}\n')
            first = pool.submit(aio.submit, direct, writes)
            deadline = time.monotonic() + 5
            while owner.text().count(f'u1-held phase=report-send ino={ino} ci=0\n') == held:
                assert time.monotonic() < deadline, f'{name}: the write did not reach its commit'
                time.sleep(0.01)
            return first, release, len(owner.text())   # requests from here on are not the held one's

        def arrived(mark, opcode):
            return len(re.findall(rf'unique: \d+, opcode: {opcode} ', owner.text()[mark:]))

        def both(round_):
            return bytes([65 + round_ % 26]) * PART, bytes([97 + round_ % 26]) * PART

        def settle(results, payloads):
            assert not control.exists(), 'no commit of the pair met the refusal'
            assert sorted(results.values()) == [-errno.EIO, PART], results
            for index, payload in enumerate(payloads):
                if results[index] == PART:
                    contents[index * PART:(index + 1) * PART] = payload
            # The acknowledged write is stored, the failed one is not, on both mounts and after a flush.
            stored()

        payloads = both(0)
        mark = len(owner.text())
        first, release, _ = held_write('pair-0', [(payloads[0], 0), (payloads[1], PART)])
        time.sleep(0.5)
        writes = arrived(mark, 'WRITE')
        os.write(release, b'L')
        first.result(timeout=30)
        settle(aio.results(2), payloads)
        round_done('pair-0', f'{writes} of the two writes of one io_submit() in the mount',
                   '' if writes == 1 else 'the second write arrived before the first was answered')
        for round_ in range(1, 25):
            payloads = both(round_)
            fifo = work / f'pair-{round_}'
            os.mkfifo(fifo)
            release = opened(fds, fifo, os.O_RDWR | os.O_NONBLOCK)
            os.write(release, b'L')
            control.write_text(f'report-send 0 {fifo} {ino}\n')
            aio.submit(direct, [(payloads[0], 0), (payloads[1], PART)])
            settle(aio.results(2), payloads)
        round_done('pair-1..24', 'one write of each pair refused, the other stored')

        def beside(name, call, other, opcode, held, stores=b''):
            """other() while the write is unanswered. held: the kernel must not send its request until then."""
            def second():
                task.append(f'self/task/{threading.get_native_id()}')
                return other()
            task = []
            first, release, mark = held_write(f'beside-{name}', [(b'X' * PART, 0)])
            running = pool.submit(second)
            while not task:
                time.sleep(0.001)
            inside(task[0], call, running.done)
            time.sleep(0.5)
            seen = arrived(mark, opcode)
            os.write(release, b'L')
            first.result(timeout=30)
            results = aio.results(1)
            value = running.result(timeout=30)
            assert results[0] == -errno.EIO, results
            assert arrived(mark, opcode), f'{name}: the request log never showed {opcode}'   # an empty log holds nothing
            contents[PART:PART + len(stores)] = stores   # what other() wrote
            stored()
            note = (f'round run: {opcode} reached the mount beside the unanswered write' if seen else
                    f'hold asserted: {opcode} reached the mount only after the write was answered')
            round_done(name, note, 'the second request arrived before the write was answered' if held and seen else '')
            return value

        def pwrite_from(fd, payload):
            assert os.pwrite(fd, payload, PART) == len(payload)

        beside('pwrite-thread', 'pwrite', lambda: pwrite_from(a, b'T' * 4096), 'WRITE', True, b'T' * 4096)
        page = mmap.mmap(-1, 4096)
        page.write(b'D' * 4096)
        other_direct = opened(fds, owner.path / 'pair', os.O_RDWR | os.O_DIRECT)
        beside('pwrite-o-direct', 'pwrite', lambda: pwrite_from(other_direct, page), 'WRITE', True, b'D' * 4096)

        child = subprocess.Popen([sys.executable, '-c', SECOND_PROCESS, str(owner.path / 'pair'), str(PART)],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        child.stdout.readline()
        first, release, mark = held_write('beside-pwrite-process', [(b'X' * PART, 0)])
        child.stdin.write('\n')
        child.stdin.flush()
        inside(child.pid, 'pwrite')
        time.sleep(0.5)
        seen = arrived(mark, 'WRITE')
        os.write(release, b'L')
        first.result(timeout=30)
        assert aio.results(1)[0] == -errno.EIO
        assert child.wait(timeout=30) == 0
        assert arrived(mark, 'WRITE'), 'pwrite-process: the request log never showed WRITE'
        contents[PART:PART + 4096] = b'P' * 4096
        stored()
        round_done('pwrite-process', 'round run: WRITE reached the mount' if seen else 'hold asserted: WRITE held by the kernel',
                   'the second request arrived before the write was answered' if seen else '')

        beside('ftruncate', 'ftruncate', lambda: os.ftruncate(a, 2 * PART), 'SETATTR', True)
        beside('fallocate', 'fallocate', lambda: os.posix_fallocate(a, 0, 2 * PART), 'FALLOCATE', True)
        beside('fsync', 'fsync', lambda: os.fsync(a), 'FSYNC', True)
        # 6.12 sends FLUSH beside an unanswered write and el9's 5.14 does not: the request log says which this run was,
        # and either way nothing of the failed write is stored.
        extra = os.open(owner.path / 'pair', os.O_RDWR)
        beside('close', 'close', lambda: os.close(extra), 'FLUSH', False)
        # K388: a publication has failed and its bytes are not discarded yet. A close() sent now (6.12 and later) must
        # leave them alone; the shared-call list is what stops its REPORT sending them.
        extra = os.open(owner.path / 'pair', os.O_RDWR)
        fifo = work / 'take-back'
        os.mkfifo(fifo)
        discard = opened(fds, fifo, os.O_RDWR | os.O_NONBLOCK)
        first, release, mark = held_write('beside-close-window', [(b'Y' * PART, 0)])
        held = owner.text().count(f'u1-held phase=take-back ino={ino} ci=0\n')
        control.write_text(f'take-back 0 {fifo} {ino}\n')
        os.write(release, b'L')
        deadline = time.monotonic() + 5
        while owner.text().count(f'u1-held phase=take-back ino={ino} ci=0\n') == held:
            assert time.monotonic() < deadline, 'the failed write did not reach its discard'
            time.sleep(0.01)
        closing = pool.submit(os.close, extra)
        futures_wait([closing], timeout=1)
        seen, returned = arrived(mark, 'FLUSH'), closing.done()
        os.write(discard, b'G')
        first.result(timeout=30)
        closing.result(timeout=30)
        assert aio.results(1)[0] == -errno.EIO
        assert arrived(mark, 'FLUSH'), 'close-window: the request log never showed FLUSH'
        stored()
        round_done('close-window', f'round run: close() returned={returned} before the discard' if seen else
                   'hold asserted: FLUSH reached the mount only after the write was answered')
        before = bytes(contents[:PART])
        read = beside('read', 'pread', lambda: os.pread(a, PART, 0), 'READ', False)
        assert read == before, 'a read() beside a failing write returned bytes of the failed write'
    assert not failures, failures
    print('PASS calls beside an unanswered io_submit() write that fails: nothing of it stored, nothing acknowledged'
          ' lost; 25 pairs, 9 routes and close() before the discard', flush=True)


def metadata_revision(cluster, work):
    """A stat() on the mount that was just offered a file's cache rights reads the file's cache state before and
    after its attribute request (since 1725b065a every other stat() is one request). Another mount's truncate()
    that completes between the two ends the offer: the stat() must notice and read again, not return the size it
    read under the offer. The leaders are replaced between the two reads as well, so the second one is answered
    from the stored state of another member."""
    owner = mount(cluster, 1, 'owner')
    control = work / 'hold'
    plain = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        observer = mount(cluster, 3, 'observer', env=dict(cluster.env,
                           EFS_FAULT_U1_HOLD=str(control), EFS_DCACHE_TRACE='1'))
    finally:
        k.FUSE = plain
    path = owner.path / 'revision'
    path.write_bytes(b'A' * PART)
    k.place_leaders(cluster, 2)
    ino = path.stat().st_ino
    asked, looked = work / 'asked.fifo', work / 'looked.fifo'
    os.mkfifo(asked)
    os.mkfifo(looked)
    with ExitStack() as fds, ThreadPoolExecutor(2) as pool:
        ask_release = opened(fds, asked, os.O_RDWR | os.O_NONBLOCK)
        look_release = opened(fds, looked, os.O_RDWR | os.O_NONBLOCK)
        fd = opened(fds, observer.path / 'revision', os.O_RDWR)
        warm(fd)
        # The third data operation asks; the reply (the offer) is held, so the offer stays unacknowledged.
        control.write_text(f'access-reply 0 {asked}\n')
        ask = pool.submit(os.pread, fd, PART, 0)
        try:
            observer.wait_log(rf'u1-held phase=access-reply ino={ino} ci=0')
            control.write_text(f'metadata-read 0 {looked}\n')
            stat = pool.submit(os.fstat, fd)  # one request; a stat() by name is a lookup and may ask twice
            try:
                # Held after the attribute request and before the second read of the cache state.
                observer.wait_log(rf'u1-held phase=metadata-read ino={ino} ci=0')
                before = cluster.leader_placement(2)
                after = k.place_leaders(cluster, 3)  # the second read is answered by another leader than the first
                assert all(before[group] != after[group] for group in (0, 2)), (before, after)
                os.truncate(path, 3 * PART)
                assert not stat.done()
            finally:
                os.write(look_release, b'R')
            assert stat.result(timeout=30).st_size == 3 * PART, 'stat() returned the size read under an offer that had ended'
            observer.wait_log(rf'u1-released phase=metadata-read ino={ino} ci=0 rc=0')
        finally:
            os.write(ask_release, b'R')
        assert ask.result(timeout=30) == b'A' * PART
        verify(fd, b'A' * PART + bytes(2 * PART))
    print('PASS stat() on an offered mount across another mount\'s truncate()', flush=True)


def quota_observation(cluster):
    """Beside an owner whose flush is refused for room: a read works on every mount (the owner reads its own bytes,
    another mount the stored ones, with the stored size), and what would store data says ENOSPC at once (D98: K285,
    K286, K287, K288). Every expectation is tried before the first failure is raised."""
    quota = 4 << 20
    env = dict(cluster.env, EFS_FAULT_FULL_WAIT_MS='1000')
    original = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        owner = mount(cluster, 1, 'owner', env=env)
        peer = mount(cluster, 2, 'peer', env=env)
    finally:
        k.FUSE = original
    failed = []

    def expect(what, check):
        try:
            check()
        except (AssertionError, OSError) as err:
            failed.append(what)
            print(f'FAIL {what}: {err!r}', flush=True)

    def refused(call, within=8):
        # within: K288's old wait path ends in EIO after 8 s (truncate) and 30 s (chmod); a call that took it fails on
        # the errno, and one that came back ENOSPC but not before that deadline fails here.
        began = time.monotonic()
        try:
            got = call()
        except OSError as err:
            took = time.monotonic() - began
            assert err.errno == errno.ENOSPC and took < within, f'{errno.errorcode[err.errno]} after {took:.1f} s'
        else:
            if isinstance(got, int) and got > 2:
                os.close(got)
            raise AssertionError('succeeded')

    def read_only(path):
        fd = os.open(path, os.O_RDONLY)
        try:
            return os.pread(fd, 2 << 20, 0)
        finally:
            os.close(fd)  # it wrote nothing: close() returns 0, also on the owner beside its refused flush

    def same(got, want):
        assert got == want, f'{len(got)} bytes, wanted {len(want)}' if isinstance(got, bytes) else (got, want)

    def used():
        rc, reply = k.mgmt(env, 'gc-status', cluster.ep(3))
        match = re.search(r'\bdata_usage_bytes=(\d+)', reply)
        assert not rc and match, reply
        return int(match[1])

    def owned(name, contents):  # a stored file that the owner keeps open with its cache rights
        fd = os.open(owner.path / name, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        assert os.pwrite(fd, contents, 0) == len(contents)
        os.fsync(fd)
        for _ in range(3):  # the third data call of a mount asks for the cache rights
            assert os.pwrite(fd, contents[:PART], 0) == PART
            os.fsync(fd)
        return fd

    stored = k.payload('k284-stored', CHUNK)
    keep = owned('k284', stored)
    grown = owned('k286', stored)
    prior = used()
    charge = 0
    for i in range(16):
        if charge and quota - prior < charge:
            break
        with (owner.path / f'fill-{i}').open('xb') as f:
            assert f.write(k.payload(f'fill-{i}', 1 << 20)) == 1 << 20
            f.flush()
            os.fsync(f.fileno())
        current = used()
        charge, prior = max(charge, current - prior), current
    assert charge and quota - prior < charge
    body = k.payload('retained-extent', 1 << 20)

    def never_stored(name):
        fd = os.open(owner.path / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        assert os.pwrite(fd, body, 0) == len(body)
        try:
            os.close(fd)
        except OSError as err:
            assert err.errno == errno.ENOSPC, err
        else:
            raise AssertionError('full-member close succeeded')

    never_stored('held')
    local, remote = owner.path / 'held', peer.path / 'held'
    first = remote.stat()
    # K286: nothing of this file is stored, so the peer's size is 0 and matches what it reads (K284).
    expect('K286 new file: peer size', lambda: same(first.st_size, 0))
    expect('K284 new file: peer reads the stored bytes', lambda: same(read_only(remote), b''))
    # K285: an open that would store data is refused for room, not with EIO.
    for label, flags in (('O_RDWR', os.O_RDWR), ('O_WRONLY', os.O_WRONLY), ('O_APPEND', os.O_WRONLY | os.O_APPEND),
                         ('O_TRUNC', os.O_RDWR | os.O_TRUNC), ('O_CREAT', os.O_RDWR | os.O_CREAT)):
        expect(f'K285 peer open {label}', lambda: refused(lambda: os.open(remote, flags, 0o600)))
    # K288: so is a metadata change, at once.
    expect('K288 peer chmod', lambda: refused(lambda: os.chmod(remote, 0o640)))
    expect('K288 peer truncate', lambda: refused(lambda: os.truncate(remote, 0)))
    observed = remote.stat()
    assert (observed.st_size, observed.st_mode, observed.st_mtime_ns) == (
        first.st_size, first.st_mode, first.st_mtime_ns)
    # K285: the owner keeps its size and can read its bytes; it cannot open for writing.
    expect('owner size of its new file', lambda: same(local.stat().st_size, len(body)))
    expect('K285 owner read-only reopen', lambda: same(read_only(local), body))
    expect('K285 owner writer reopen', lambda: refused(lambda: os.open(local, os.O_RDWR)))
    never_stored('alone')  # no other mount touches it: the owner's own stat() starts the recall
    expect('owner size, no peer', lambda: same((owner.path / 'alone').stat().st_size, len(body)))
    expect('K285 owner read-only reopen, no peer', lambda: same(read_only(owner.path / 'alone'), body))
    # K284: the owner's pwrite() of a stored file returns, its fsync() is refused for room. A mount that never
    # wrote the file reads the stored bytes, on every open and on each of several reads (the third asks for rights).
    fresh = k.payload('k284-fresh', PART)
    assert os.pwrite(keep, fresh, PART) == PART
    mine = stored[:PART] + fresh + stored[2 * PART:]
    try:
        os.fsync(keep)
    except OSError as err:
        assert err.errno in (errno.ENOSPC, errno.EDQUOT), err
    else:
        raise AssertionError('fsync() on a full member returned 0')
    for _ in range(3):
        with (peer.path / 'k284').open('rb') as f:
            for off in (0, CHUNK // 2, 0, PART):
                assert os.pread(f.fileno(), PART, off) == stored[off:off + PART], 'the peer did not read the stored bytes'
    # K287: that the peer read the file takes nothing from the owner's reads. A write is still refused.
    expect('K287 owner pread after a peer read', lambda: same(os.pread(keep, CHUNK, 0), mine))
    expect('owner pwrite after a peer read', lambda: refused(lambda: os.pwrite(keep, fresh, 0)))
    # A descriptor open for writing reports the refused flush on every fsync() and close() while it is refused,
    # whether or not an earlier call already said so.
    expect('writer fsync again', lambda: refused(lambda: os.fsync(keep)))
    expect('writer close() after its fsync() ENOSPC', lambda: refused(lambda: os.close(os.dup(keep))))

    def read_cost():
        began = time.monotonic()
        for _ in range(100):
            same(os.pread(keep, PART, PART), fresh)
        print(f'owner pread beside its refused flush: {(time.monotonic() - began) * 10:.2f} ms each', flush=True)

    expect('K287 hundred owner reads', read_cost)
    # K286: a stored file the owner extends: the peer's size stays the stored one.
    assert os.pwrite(grown, stored, CHUNK) == CHUNK
    try:
        os.fsync(grown)
    except OSError as err:
        assert err.errno == errno.ENOSPC, err
    else:
        raise AssertionError('fsync() on a full member returned 0')
    expect('K286 extended file: peer size', lambda: same((peer.path / 'k286').stat().st_size, CHUNK))
    expect('K286 extended file: peer bytes', lambda: same(read_only(peer.path / 'k286'), stored))
    expect('owner size of its extended file', lambda: same(os.fstat(grown).st_size, 2 * CHUNK))
    never_stored('doomed')
    (peer.path / 'doomed').stat()
    expect('peer unlink of a refused file', lambda: os.unlink(peer.path / 'doomed'))
    # A reader that never pauses must not hold off the retry that stores the bytes once room is back.
    done, reads, errors = threading.Event(), [0], []

    def reader():
        while not done.is_set():
            try:
                same(os.pread(keep, PART, PART), fresh)
                reads[0] += 1
            except (AssertionError, OSError) as err:
                errors.append(repr(err))
                done.wait(0.1)

    thread = threading.Thread(target=reader)
    thread.start()
    try:
        cluster.stop(3)
        cluster.start(3, quota='1G')
        cluster.wait_members([1, 2, 3], 3)
        expect('peer reads the owner bytes under a steady reader', lambda: same((peer.path / 'k284').read_bytes(), mine))
    finally:
        done.set()
        thread.join()
    expect('K287 steady reader saw no error', lambda: same(errors[:3], []))
    expect('K287 steady reader completed at least one read', lambda: same(reads[0] >= 1, True))   # zero reads proved nothing (Codex 556)
    print(f'steady reader: {reads[0]} reads, {len(errors)} errors', flush=True)
    # The same owner can now drain its original dirty data. Reopening the
    # peer must return all those bytes, not a zero-filled durable prefix.
    with local.open('rb') as f:
        os.fsync(f.fileno())
    assert remote.read_bytes() == body
    os.close(os.open(remote, os.O_RDWR))
    os.fsync(keep)  # room is back: the retained write is stored
    assert (peer.path / 'k284').read_bytes() == mine
    os.fsync(grown)
    assert (peer.path / 'k286').read_bytes() == stored + stored
    os.close(keep)
    os.close(grown)
    for row in ('K287', 'K288'):  # acceptance cells (Codex 526, 527): one labelled verdict each
        bad = [name for name in failed if row in name]
        print(f'CELL {row} {"FAIL " + str(bad) if bad else "PASS"}', flush=True)
    assert not failed, f'{len(failed)} expectations failed: {failed}'
    print('PASS retained-quota-observation: reads work on every mount, stores say ENOSPC, exact recovery', flush=True)


def failed_shared_append(cluster):
    """D53 for O_APPEND: a write() of a file two mounts have open that returned -1 for lack of space is not stored
    when space comes back."""
    quota = 4 << 20
    env = dict(cluster.env, EFS_FAULT_FULL_WAIT_MS='1000')
    original = k.FUSE
    try:
        k.FUSE = k.root / 'tests/faults/fullwait-client'
        owner = mount(cluster, 1, 'owner', env=env)
        peer = mount(cluster, 2, 'peer', env=env)
    finally:
        k.FUSE = original

    def used():
        rc, reply = k.mgmt(env, 'gc-status', cluster.ep(3))
        match = re.search(r'\bdata_usage_bytes=(\d+)', reply)
        assert not rc and match, reply
        return int(match[1])

    stable = b'S' * PART
    with ExitStack() as fds:
        a = opened(fds, owner.path / 'log', os.O_CREAT | os.O_EXCL | os.O_RDWR | os.O_APPEND)
        assert os.write(a, stable) == PART
        os.fsync(a)
        b = opened(fds, peer.path / 'log', os.O_RDWR | os.O_APPEND)
        verify(b, stable)
        prior = used()
        charge = 0
        for i in range(16):
            if charge and quota - prior < charge:
                break
            with (owner.path / f'fill-{i}').open('xb') as f:
                assert f.write(k.payload(f'fill-{i}', 1 << 20)) == 1 << 20
                f.flush()
                os.fsync(f.fileno())
            current = used()
            charge, prior = max(charge, current - prior), current
        assert charge and quota - prior < charge
        try:
            count = os.write(a, k.payload('refused-append', 1 << 20))
        except OSError as err:
            print(f'append on the full member: errno={errno.errorcode[err.errno]}', flush=True)
            assert err.errno in (errno.ENOSPC, errno.EDQUOT), err
        else:
            raise AssertionError(f'append on a full member returned {count}')
        assert os.fstat(b).st_size == os.fstat(a).st_size == PART
        cluster.stop(3)
        cluster.start(3, quota='1G')
        cluster.wait_members([1, 2, 3], 3)
        os.fsync(a)  # returns 0 and stores nothing of the failed call
        assert os.fstat(b).st_size == os.fstat(a).st_size == PART
        verify(b, stable)
        fresh = mount(cluster, 3, 'fresh')
        assert (fresh.path / 'log').read_bytes() == stable, 'a fresh mount reads the failed append'
        # The other mount's next append returns in normal time and lands exactly at that size: no hole.
        start = time.monotonic()
        assert os.write(b, b'B' * PART) == PART
        assert time.monotonic() - start < 5, 'the other mount\'s append waited for the failed one'
        verify(b, stable + b'B' * PART)
        verify(a, stable + b'B' * PART)
        # The owner's own retry appends one copy.
        again = k.payload('refused-append', 1 << 20)
        assert os.write(a, again) == len(again)
        verify(b, stable + b'B' * PART + again)
        assert (fresh.path / 'log').read_bytes() == stable + b'B' * PART + again
    print('PASS a shared O_APPEND write() refused for lack of space is not stored when space returns', flush=True)


def unknown_outcome(cluster, work):
    """D53 and D74 when the outcome of the failed call is unknown: A's commit request reaches the member and is held
    there before it is proposed (EFS_FAULT_REPORT_PAUSE_FILE); A's call returns -1 after its bound. Then B completes
    a call on the same range and the member lets A's request go on: it must not take effect after B's call.
    Three files at once, so the three bounds run side by side:
    write     A's pwrite(); B's pwrite() of the same range and fsync().
    truncate  A's pwrite(); B's ftruncate() to a size inside that range, later an extension (a hole).
    append    A's O_APPEND write(); B's O_APPEND write(), which lands at the old size, in normal time.
    write-close, append-close  as write and append, and a close() of a duplicate of A's descriptor that starts halfway
              through the hold (what a child process started meanwhile does to the descriptors it inherits): it
              waits for the file behind A's call and must not store what that call leaves when it fails."""
    owner = mount(cluster, 1, 'owner')
    peer = mount(cluster, 2, 'peer')
    cases = ('write', 'truncate', 'append', 'write-close', 'append-close')
    beside = [case for case in cases if case.endswith('-close')]
    files = {}

    def failed(case):
        a = files[case][0]
        start = time.monotonic()
        try:
            count = os.write(a, b'X' * PART) if case.startswith('append') else os.pwrite(a, b'X' * PART, PART)
        except OSError as exc:
            return exc.errno, time.monotonic() - start
        raise AssertionError(f'setup: {case}: the call returned {count}: its commit was not held (not shared, or re-sent)')

    def logs():
        return ''.join(cluster.log(i) for i in (1, 2, 3))

    def close_beside(fd, ino):
        end = time.monotonic() + 20
        while f'host-fault: report held ino={ino}\n' not in logs():
            assert time.monotonic() < end, 'setup: no member held the commit request'
            time.sleep(0.05)
        time.sleep(15)   # half of A's bound: this close() is still inside its own bound when A's call fails
        try:
            os.close(os.dup(fd))
        except OSError as exc:
            return errno.errorcode[exc.errno]
        return 0

    with ExitStack() as fds, ThreadPoolExecutor(len(cases) + len(beside)) as pool:
        for case in cases:
            flags = os.O_APPEND if case.startswith('append') else 0
            a = opened(fds, owner.path / case, os.O_CREAT | os.O_EXCL | os.O_RDWR | flags)
            contents = bytearray(b'0' * (3 * PART))
            assert os.write(a, bytes(contents)) == len(contents)
            os.fsync(a)
            b = opened(fds, peer.path / case, os.O_RDWR | flags)
            verify(b, contents)
            files[case] = (a, b, contents, os.fstat(a).st_ino)
        for a, b, contents, ino in files.values():
            (work / f'pause.{ino}.held').write_text('')
            (work / f'pause.{ino}').write_text('')
        calls = {case: pool.submit(failed, case) for case in cases}
        closed = {case: pool.submit(close_beside, files[case][0], files[case][3]) for case in beside}
        for case in cases:
            err, took = calls[case].result(timeout=120)
            print(f'{case}: A\'s call with its commit held on the member: errno={errno.errorcode[err]} after {took:.1f} s',
                  flush=True)
            assert err == errno.EIO, case
        seen = logs()
        for case, (a, b, contents, ino) in files.items():
            assert f'host-fault: report held ino={ino}\n' in seen, f'setup: {case}: no member held the commit request'
            assert f'host-fault: report released ino={ino}\n' not in seen, f'setup: {case}: let go before B\'s call'
        for case in beside:
            print(f'{case}: close() of the duplicate beside A\'s call returned {closed[case].result(timeout=60)}', flush=True)
        for case in ('write', 'write-close'):
            a, b, contents, ino = files[case]
            overwrite(b, contents, b'Y' * PART, PART)
            os.fsync(b)
        a, b, contents, ino = files['truncate']
        os.ftruncate(b, PART + PART // 2)
        del contents[PART + PART // 2:]
        for case in ('append', 'append-close'):
            a, b, contents, ino = files[case]
            start = time.monotonic()
            assert os.write(b, b'Y' * PART) == PART
            assert time.monotonic() - start < 5, f'{case}: B\'s append waited for the failed one'
            contents += b'Y' * PART
        for a, b, contents, ino in files.values():
            (work / f'pause.{ino}.held').unlink()
        # The member answers the held request (its verdict line), then the files are read.
        stored = {}
        for case, (a, b, contents, ino) in files.items():
            member = next(i for i in (1, 2, 3) if f'host-fault: report held ino={ino}\n' in cluster.log(i))
            cluster.wait_log(member, rf'host-fault: report released ino={ino}\n(?s:.*?)report-receipt \S+ ino={ino} [^\n]*\n')
            verdict = re.search(rf'host-fault: report released ino={ino}\n(?s:.*?)report-receipt \S+ ino={ino} [^\n]* (rc=-?\d+)',
                                cluster.log(member))
            print(f'{case}: the member answered the held request {verdict[1]}', flush=True)
            stored[case] = verdict[1] == 'rc=0'
        fresh = mount(cluster, 3, 'fresh')

        def same(case):
            a, b, contents, ino = files[case]
            sizes = os.fstat(a).st_size, os.fstat(b).st_size, (fresh.path / case).stat().st_size
            holds = ' '.join(f'{chr(byte)}x{len(list(run))}' for byte, run in groupby((fresh.path / case).read_bytes()))
            assert sizes == (len(contents),) * 3, (f'st_size on A, B and a fresh mount: {sizes}, expected {len(contents)}; '
                                                   f'a fresh mount reads {holds}')
            verify(b, contents)
            verify(a, contents)
            assert (fresh.path / case).read_bytes() == bytes(contents), 'a fresh mount reads the failed call'

        wrong = []
        for case in cases:
            if stored[case]:
                wrong.append(f'{case}: the member stored the held request after B\'s call')
            try:
                same(case)
            except AssertionError as exc:
                wrong.append(f'{case}: {exc}')
        assert not wrong, '; '.join(wrong)
        # Bytes past the new size read as a hole after a later extension: nothing of A's record reappears.
        a, b, contents, ino = files['truncate']
        os.ftruncate(b, 3 * PART)
        contents += bytes(3 * PART - len(contents))
        same('truncate')
        # A's own retry appends one copy.
        for case in ('append', 'append-close'):
            a, b, contents, ino = files[case]
            assert os.write(a, b'X' * PART) == PART
            contents += b'X' * PART
            same(case)
    print('PASS a call with unknown outcome does not take effect after the other mount\'s pwrite(), ftruncate() or append', flush=True)


def independent_recall(cluster, work):
    """A stopped chunk flush on one file must leave another callback runnable."""
    control, fifo = work / 'hold', work / 'release'
    os.mkfifo(fifo)
    with ExitStack() as fds, ThreadPoolExecutor(2) as pool:
        release = opened(fds, fifo, os.O_RDWR | os.O_NONBLOCK)
        plain = k.FUSE
        try:
            k.FUSE = k.root / 'tests/faults/fullwait-client'
            a = mount(cluster, 1, 'owner', env=dict(cluster.env, EFS_DCACHE_TRACE='1',
                        EFS_FAULT_U1_HOLD=str(control), EFS_FAULT_BG_REPORT_HOLD='1'))
        finally:
            k.FUSE = plain
        b = mount(cluster, 2, 'waiter')
        c = mount(cluster, 3, 'unrelated')
        slow = opened(fds, a.path / 'slow', os.O_CREAT | os.O_RDWR)
        fast = opened(fds, a.path / 'fast', os.O_CREAT | os.O_RDWR)
        warm(slow)
        warm(fast)
        assert os.pwrite(fast, b'F' * PART, 0) == PART
        os.fsync(fast)
        ino = os.fstat(slow).st_ino
        control.write_text(f'detached 1 {fifo}\n')
        assert os.pwrite(slow, b'S' * PART, CHUNK) == PART
        wait = pool.submit(os.stat, b.path / 'slow')
        try:
            a.wait_log(rf'delegation observe ino={ino} .*phase=4 owner=1')
            a.wait_log(rf'u1-held phase=detached ino={ino} ci=1')
            other = pool.submit(os.stat, c.path / 'fast')
            assert other.result(timeout=8).st_size == PART
            assert not wait.done()
            assert f'u1-released phase=detached ino={ino} ' not in a.text()
        finally:
            os.write(release, b'R')
        assert wait.result(timeout=30).st_size == CHUNK + PART


def fence_receipt(cluster, mount, other, restart=False):
    path = mount.path / 'receipt'
    with path.open('wb') as handle:
        handle.write(b'durable')
        handle.flush()
        os.fsync(handle.fileno())
    match = re.search(r'session uuid=([0-9a-f]{32}) epoch=([0-9]+)', mount.text())
    assert match, 'missing mount identity'
    uuid, old = match.groups()

    def check(node, op, epoch, expected):
        args = [epoch] if epoch else []
        status, output = k.mgmt(cluster.env, 'raft-session', cluster.ep(node), op, uuid, *args)
        print(f'node={node} {output.strip()}', flush=True)
        assert status == (0 if expected == 0 else 1), (op, status, output)
        assert f'rc={expected} ' in output, (op, output)
        if epoch:
            assert f'uuid={uuid} old_epoch={epoch} ' in output, output

    def replace_leader(old_leader, next_leader):
        # Nodes 2 and 3 host both inode groups even in the six-member topology.
        cluster.stop(old_leader, signal.SIGKILL)
        cluster.restart(old_leader)
        cluster.wait_log(old_leader, r'node \d+ listening on ')
        placement = k.place_leaders(cluster, next_leader)
        print(f'killed and restarted member {old_leader}, new leaders {placement}', flush=True)

    if restart:
        k.place_leaders(cluster, 2)
    check(other, 'termination-status', old, -3)
    mount.closing = True
    mount.p.kill()
    assert mount.p.wait() == -signal.SIGKILL
    check(1, 'fence', None, 0)
    if restart:
        replace_leader(2, 3)
    check(other, 'termination-status', old, 0)
    check(1, 'termination-status', str(int(old) + 1), -3)   # epoch N's receipt does not answer for N+1
    if restart:
        replace_leader(3, 2)
        # the stored answer, read on a member that was killed and restarted after it was written
        check(other, 'termination-status', old, 0)


# Modes that make test-long does not run, each with its reason (tests/test_make_test_recipe.py checks that every mode
# is either in the Makefile or here).
NOT_WIRED_MODES = {
    '--silent-holder': 'K329 red arm (D151): a holder that makes no progress keeps EIO; the times are recorded, not judged, and '
                       'the mode is run by hand in the cells-k329 train: python3 tests/test_k236_cross_mount.py --silent-holder (EFS_STORE_ROOT and TMPDIR set)',
    '--fenced-resume-late': 'waits out the 30 s bound; the test-long total is 1679 of 1750 s at 8 jobs on devel, 71 s of room (measured Dec 18 by test_make_test_recipe). Run with the k05-partition '
                            'qualification',
    '--cancel-regrant': 'passes with the cancel removed (three mutants, Dec 5, amd): the offer then ends at the '
                        'acknowledgement or by the recall, with the same bytes; the lead unwired it until a mutant '
                        'turns it red',
    '--lost-owner-replies': 'passes with b3e5aac65 undone in two ways (Dec 5, amd): both calls return within 0.02 s of '
                            'the lost reply with the same bytes, so the mode shows nothing an application sees; see '
                            'docs/testing/k236-finish-20261204.md',
    '--directory-pressure': '47 of 48 at eight copies on amd (Dec 5, two series): in one copy of the first series '
                            'member 3 exited 1 at start with an empty log; not seen again, cause not found',
    '--quota-observation': '24 of 24 at eight copies on amd (Dec 5) in 34.9 to 37.4 s; with the K284 case (a reader on '
                           'the second mount reads the stored bytes beside an owner whose flush was refused) one copy '
                           'ran 41.9 s on amd (Dec 9; red on devel `0e4f0958b`: the peer open fails EIO). A 60 s row at '
                           'two slots does not fit the budgeted gate (1679 of 1750 s measured Dec 18: 71 s of room, the cost of that row not measured); candidate live group, the lead rules. The K285 to K288 '
                           'cases (Dec 9) are in this mode too, red on devel `08c36f6aa`',
}


# Modes that may share one run (one cluster start). IN_SERIES: client-side holds on files of their own, no member is
# stopped. SIDE_BY_SIDE: each waits for the 30 s no-progress bound on mounts and files of its own.
class Within:
    """A mount as one mode of a shared run sees it: `path` is the mode's own directory in the filesystem."""

    def __init__(self, mount, mode):
        vars(self).update(mount=mount, path=mount.path / mode)
        self.path.mkdir(exist_ok=True)

    def __getattr__(self, name):
        return getattr(self.mount, name)

    def __setattr__(self, name, value):   # `closing` is read by the harness on the mount itself
        setattr(self.mount, name, value)


MODE = threading.local()


def mount(cluster, node, name, *rest, **kw):
    """k.Mount; as one mode of a shared run, under a name and in a directory of the mode's own."""
    mode = getattr(MODE, 'name', None)
    if mode is None:
        return k.Mount(cluster, node, name, *rest, **kw)
    return Within(k.Mount(cluster, node, f'{mode}-{name}', *rest, **kw), mode)


CREATED = ('created_lost_reply', 'created_first_flush', 'created_commits', 'created_window_peer')   # D83, one after the other on one cluster
IN_SERIES = ('cancel_stat', 'worker_pressure', 'open_pressure', 'independent_recall', 'lost_access_reply',
             'metadata_revision')
SIDE_BY_SIDE = ('recovery', 'unknown_outcome', 'idle_requests', 'fenced_resume', 'fenced_barrier')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--members', type=int, choices=(3, 6), default=3)
    parser.add_argument('--split-leaders', action='store_true',
                        help='place the inode and foreign lane leaders on distinct members')
    mode = parser.add_argument_group('modes', 'one mode; or several of IN_SERIES (one after the other on one cluster) '
                                     'or of SIDE_BY_SIDE (at once, so their no-progress bounds overlap)')
    mode.add_argument('--fence-receipt-restart', action='store_true', help='kill and restart the receipt leader at FINISH')
    mode.add_argument('--fence-receipt', action='store_true', help='check the completed fence\'s receipt of a killed mount')
    mode.add_argument('--fenced-resume', action='store_true', help='D92: a stopped holder is fenced, another mount writes, the holder resumes')
    mode.add_argument('--fenced-resume-late', action='store_true', help='D92: the same, resumed after the 30 s bound')
    mode.add_argument('--fenced-barrier', action='store_true', help='D92: truncate() holding its barrier when its mount is fenced')
    mode.add_argument('--cancel-stat', action='store_true', help='interrupt a parked attribute request before its owner resumes')
    mode.add_argument('--worker-pressure', action='store_true', help='keep an unrelated direct read runnable during two recalls')
    mode.add_argument('--open-pressure', action='store_true', help='admit two regular opens on separately recalled FileIDs')
    mode.add_argument('--directory-pressure', action='store_true', help='supplement the sibling-name test with lookups under distinct parents')
    mode.add_argument('--created-lost-reply', action='store_true', help='D83: the reply of a create\'s open step is lost; another mount uses the file')
    mode.add_argument('--created-commits', action='store_true', help='D83: commits per new file written once and closed at once')
    mode.add_argument('--stat-beside-creates', action='store_true', help='K236: another mount\'s stat() of a mount\'s files beside that mount\'s create load')
    mode.add_argument('--created-window-peer', action='store_true', help='K236: another mount opens, reads and writes a new file while the other metadata group has not been told its rights')
    mode.add_argument('--created-first-flush', action='store_true', help='D83: a new file\'s first flush meets a failed rights query')
    mode.add_argument('--lost-owner-replies', action='store_true', help='discard grant and surrender replies across leader handoffs')
    mode.add_argument('--failed-shared-write', action='store_true', help='a pwrite() that failed in shared mode is never stored later')
    mode.add_argument('--unknown-outcome', action='store_true', help='a call whose commit a member held past the bound does not take effect after another mount\'s later call')
    mode.add_argument('--failed-shared-append', action='store_true', help='an O_APPEND write() refused for lack of space is never stored later')
    mode.add_argument('--concurrent-shared-writes', action='store_true', help='calls of a file beside an io_submit() write of it that fails')
    mode.add_argument('--lost-access-reply', action='store_true', help='discard a shared ACCESS reply across a leader handoff')
    mode.add_argument('--metadata-revision', action='store_true', help='replace leader between metadata read views')
    mode.add_argument('--quota-observation', action='store_true', help='observe failed owner attributes then restore space')
    mode.add_argument('--independent-recall', action='store_true', help='hold one callback while another file needs a recall')
    mode.add_argument('--contended-recall', action='store_true', help='overlap three opens and an owner write across a leader restart')
    mode.add_argument('--cancel-regrant', action='store_true', help='cancel a paused receiver’s offer after leader loss')
    mode.add_argument('--reopen', action='store_true', help='close() then open(): the earlier RELEASE costs the new descriptor nothing')
    mode.add_argument('--parked-open', action='store_true', help='an open() parked behind another call of its mount is woken, and can be interrupted')
    mode.add_argument('--own-barrier', action='store_true', help='a mount\'s own metadata change is not a lost cache right; a peer\'s need is')
    mode.add_argument('--idle-requests', action='store_true', help='count the requests of a mount that has nothing to do')
    mode.add_argument('--silent-holder', action='store_true', help='K329 (D151): stat(), open(), read() and append of another mount beside a stopped holder of cache rights: EIO, with times')
    mode.add_argument('--recovery', action='store_true', help='exercise real no-progress waits and operator recovery')
    args = parser.parse_args()
    chosen = [action.dest for action in mode._group_actions if getattr(args, action.dest)]
    if len(chosen) > 1 and not (set(chosen) <= set(IN_SERIES) or set(chosen) <= set(SIDE_BY_SIDE) or set(chosen) <= set(CREATED)):
        parser.error(f'these modes do not share a run: {chosen}')
    count = args.members
    if not k.fuse_ok():
        print('NOTRUN: needs /dev/fuse, fusermount3 and efs-fuse')
        return 77
    # fenced_barrier and reopen switch the mount to the fault-build client; without it the mount cannot start.
    # Refused here, before any cluster starts, as NOTRUN: never a pass. test-bins builds the client in the gate.
    if set(chosen) & {'fenced_barrier', 'reopen'} and not (k.root / 'tests/faults/fullwait-client').exists():
        print('NOTRUN: needs tests/faults/fullwait-client (make tests/faults/fullwait-client); not a pass', flush=True)
        return 77
    if 'concurrent_shared_writes' in chosen and not child_syscall_readable():
        print('NOTRUN: cannot read /proc/PID/syscall of a child (ptrace_scope); not a pass', flush=True)
        return 77
    work = Path(tempfile.mkdtemp(prefix='efs-k236-delegation-20261202-'))
    nodes = list(range(1, count + 1))
    env = {key: val for key, val in os.environ.items() if not key.startswith('EFS_FAULT_')}
    if args.quota_observation or args.failed_shared_append:
        if count != 3:
            parser.error('quota-observation requires three members')
        env['EFS_FAULT_PACK_MIN_AGE_MS'] = '600000'
    if args.reopen:
        env['EFS_FAULT_APPEND_HOLD_FILE'] = str(work / 'append-hold')
    if args.unknown_outcome:
        env['EFS_FAULT_REPORT_PAUSE_FILE'] = str((work / 'unknown_outcome' if len(chosen) > 1 else work) / 'pause')
    if args.contended_recall or args.cancel_regrant:
        env['EFS_DCACHE_TRACE'] = '1'
    cluster = k.Cluster(work, 'cluster', nodes, env)
    try:
        for node in nodes[:3]:
            cluster.start(node, join=None if node == 1 else 1,
                          quota='4M' if (args.quota_observation or args.failed_shared_append) and node == 3 else '1G')
        cluster.wait_members(nodes[:3], 3)
        for node in nodes[3:]:
            cluster.start(node, join=1)
            cluster.wait_members(nodes[:node], node)
        if count == 6:
            cluster.wait_voters([1, 2, 3], lambda i, v: v[0] == (1, 7))
            cluster.wait_voters([2, 3, 4], lambda i, v: v[2] == (1, 14))
        if args.split_leaders:
            k.place_leaders(cluster, 1, groups=(0,))
            k.place_leaders(cluster, 2, groups=(2,))
        def run(name, work):
            if name == 'cancel_stat':
                cancel_stat(cluster)
            elif name == 'open_pressure':
                open_pressure(cluster)
            elif name in ('worker_pressure', 'directory_pressure'):
                worker_pressure(cluster, separate_parents=name == 'directory_pressure')
            elif name == 'created_lost_reply':
                created_lost_reply(cluster, work)
            elif name == 'created_first_flush':
                created_first_flush(cluster, work)
            elif name == 'created_window_peer':
                created_window_peer(cluster, work)
            elif name == 'created_commits':
                created_commits(cluster, work)
            elif name == 'stat_beside_creates':
                stat_beside_creates(cluster)
            elif name == 'lost_owner_replies':
                lost_owner_replies(cluster, work)
            elif name == 'lost_access_reply':
                lost_access_reply(cluster, work)
            elif name == 'failed_shared_write':
                failed_shared_write(cluster, work)
            elif name == 'concurrent_shared_writes':
                concurrent_shared_writes(cluster, work)
            elif name == 'unknown_outcome':
                unknown_outcome(cluster, work)
            elif name == 'metadata_revision':
                metadata_revision(cluster, work)
            elif name == 'quota_observation':
                quota_observation(cluster)
            elif name == 'failed_shared_append':
                failed_shared_append(cluster)
            elif name == 'independent_recall':
                independent_recall(cluster, work)
            elif name == 'own_barrier':
                own_barrier(cluster)
            elif name == 'reopen':
                reopen(cluster, work)
            elif name == 'parked_open':
                parked_open(cluster, work)
            elif name == 'idle_requests':
                idle_requests(cluster)
            elif name in ('fence_receipt', 'fence_receipt_restart'):
                fence_receipt(cluster, mount(cluster, 1, 'owner'), count, name == 'fence_receipt_restart')
            elif name in ('fenced_resume', 'fenced_resume_late'):
                fenced_resume(cluster, name == 'fenced_resume_late')
            elif name == 'fenced_barrier':
                fenced_barrier(cluster, work)
            else:
                mounts = [mount(cluster, node, f'mount{node}') for node in (1, 2, count)]
                if name == 'contended_recall':
                    contended_recall(cluster, *mounts)
                elif name == 'cancel_regrant':
                    cancel_regrant(cluster, *mounts)
                elif name == 'recovery':
                    recovery(cluster, mounts[0], mounts[1])
                elif name == 'silent_holder':
                    silent_holder(cluster, mounts[0], mounts[1])
                else:
                    exercise(*(mount.path for mount in mounts))

        def apart(name):
            """One mode of several in a run: its own directory for fault files and its own mount names."""
            place = work / name
            place.mkdir()
            MODE.name = name
            run(name, place)
            print(f'PASS {name} (one of {len(chosen)} in this run)', flush=True)

        if len(chosen) < 2:
            run(chosen[0] if chosen else None, work)
        elif set(chosen) <= set(IN_SERIES) or set(chosen) <= set(CREATED):
            for name in chosen:
                apart(name)
        else:
            # A process each, forked before any file is open: a child process that one mode starts (a mount, the
            # operator's tool) would otherwise close the other mode's held descriptors and wait for them.
            def alone(name):
                # The members are the parent's children and it watches them (poll() here reports them ended). The
                # mounts are this process's: its own watcher fails the mode when one dies unexpectedly.
                cluster.procs, cluster._wd_stop = {}, threading.Event()
                threading.Thread(target=cluster._watch, daemon=True).start()
                try:
                    apart(name)
                finally:
                    cluster._cleanup_mounts()
                    cluster._wd_stop.set()
                    cluster._report()

            modes = [multiprocessing.get_context('fork').Process(target=alone, args=(name,), name=name) for name in chosen]
            for one in modes:
                one.start()
            for one in modes:
                one.join()
            # for stop_all's transport lines: the mounts the mode processes made
            cluster.mount_logs += [log for log in sorted(cluster.dir.glob('*.log')) if not re.fullmatch(r'n\d+\.log', log.name)]
            failed = [one.name for one in modes if one.exitcode]
            assert not failed, f'failed in this run: {failed}'
    finally:
        cluster.stop_all()
        print(f'run directory {work}', flush=True)
    shutil.rmtree(work)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
