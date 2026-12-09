#!/usr/bin/env python3
"""K274 on real daemons: the flush that skips the old-data read, beside a second mount. Every round's bytes are compared
on a further mount made for that round.

usage: test_k274_two_mounts.py [TREE]   (TREE: built with make EFS_FAULTS=1 all tests/faults/efsd; K274_ROUNDS=200)

Every chunk starts with a live span (4 KiB write + fsync()), and A covers it with two 64 KiB pwrite()s. Cases:
  recall    A holds both halves; B's open() recalls A's rights, so A's flush skips the read; B then writes 4 KiB.
  held      the same with A's flush held after the row pull: B's open() and write are issued then, and the open() must
            not return before the release, nor before A's REPORT of the chunk is logged.
  between   B writes and fsync()s the chunk between A's halves. B's open() makes A flush the first half, which is
            partial and is read for, so no flush here can skip; the bytes are still checked.
  shared    B holds the file open across A's halves, so A has no cache rights and uploads each write() at once. No skip.
  cold      control: a mount that never saw the file rewrites one half. Must read (no skip), or the other half is lost.
  packed    a 1000-byte (packed) file, then two halves over it: skip.
Skipped (NOTRUN) without FUSE or a fault build.
"""
import os
import re
import sys
import tempfile
import threading
from pathlib import Path

import k33_daemons as k

tree = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]).resolve()
k.EFSD, k.FUSE, k.MGMT = tree / 'tests/faults/efsd', tree / 'efs-fuse', tree / 'efs-mgmt'
if not k.EFSD.exists() or not k.fuse_ok():
    print('NOTRUN: K274 two mounts needs FUSE and make EFS_FAULTS=1 all tests/faults/efsd')
    raise SystemExit(0)
CS, H, SPAN = 128 * 1024, 64 * 1024, 4096
ROUNDS = int(os.environ.get('K274_ROUNDS', '200'))
CASES = os.environ.get('K274_CASES', 'recall held between shared cold packed').split()
work = Path(tempfile.mkdtemp(prefix='efs-k274-', dir=os.environ.get('TMPDIR')))
env = {n: v for n, v in os.environ.items() if not n.startswith('EFS_FAULT_')}
env.setdefault('EFS_TRANSPORT', 'tcp')
hold, fifo = work / 'hold', work / 'release'
os.mkfifo(fifo)
gate = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
c = k.Cluster(work, 'c', [1, 2, 3], env)


def pay(case, i, tag, n):
    return k.payload('%s-%d-%s' % (case, i, tag), n)


def skips(m, ino, mark):
    return len(re.findall(r'ino=%d ci=0 base-skip' % ino, m.text()[mark:]))


def create(m, name, case, i, size=CS):
    fd = os.open(m.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)
    old = pay(case, i, 'old', size)
    assert os.pwrite(fd, old, 0) == size
    os.fsync(fd)
    image = bytearray(old)
    if size == CS:
        span = pay(case, i, 'span', SPAN)
        assert os.pwrite(fd, span, SPAN) == SPAN
        os.fsync(fd)
        image[SPAN:2 * SPAN] = span
    for j in range(3):  # a mount asks for cache rights at its third use of a file (K236)
        put(fd, image, 5 * CS + j, b'w')
    return fd, image


def put(fd, image, off, data):
    assert os.pwrite(fd, data, off) == len(data)
    image.extend(bytes(max(0, off + len(data) - len(image))))
    image[off:off + len(data)] = data


def peer(path, image, off, data):
    fd = os.open(path, os.O_RDWR)
    try:
        put(fd, image, off, data)
        os.fsync(fd)
    finally:
        os.close(fd)


def one_round(case, i, a, b, d):
    name = '%s-%d' % (case, i)
    fd, image = create(a, name, case, i, 1000 if case == 'packed' else CS)
    ino = os.fstat(fd).st_ino
    writer = a
    if case == 'cold':
        os.close(fd)
        writer, fd = d, os.open(d.path / name, os.O_RDWR)
    other = os.open(b.path / name, os.O_RDWR) if case == 'shared' else -1
    mark = len(writer.text())
    put(fd, image, 0, pay(case, i, 'one', H))
    if case != 'cold':
        if case == 'between':
            peer(b.path / name, image, H - SPAN, pay(case, i, 'peer', 2 * SPAN))
        put(fd, image, H, pay(case, i, 'two', H))
    if case == 'shared':
        put(other, image, 3 * SPAN, pay(case, i, 'peer', SPAN))
        os.fsync(other)
        os.close(other)
    if case == 'recall':
        peer(b.path / name, image, 3 * SPAN, pay(case, i, 'peer', SPAN))
    if case == 'held':
        hold.write_text('detached 0 %s %d\n' % (fifo, ino))
        errors, opened = [], threading.Event()

        def sync():
            try:
                os.fsync(fd)
            except OSError as e:
                errors.append(e)

        def late():
            try:
                fb = os.open(b.path / name, os.O_RDWR)
                text = a.text()  # what A had logged when B's open() returned: its release, then its REPORT
                released = text.find('u1-released phase=detached ino=%d ci=0' % ino)
                assert released >= 0 and re.search(r' report ino=%d ci=0 .*rc=0\n' % ino, text[released:]), \
                    'B opened before the REPORT of A'
                opened.set()
                try:
                    put(fb, image, 3 * SPAN, pay(case, i, 'peer', SPAN))
                    os.fsync(fb)
                finally:
                    os.close(fb)
            except (OSError, AssertionError) as e:
                errors.append(e)
                opened.set()

        first = threading.Thread(target=sync)
        first.start()
        a.wait_log(r'u1-held phase=detached ino=%d ci=0' % ino, 10)
        second = threading.Thread(target=late)
        second.start()
        assert not opened.wait(0.2), 'B opened while the flush of A was held after the row pull'
        os.write(gate, b'R')
        first.join()
        second.join()
        assert not errors, errors
        assert re.search(r'u1-released phase=detached ino=%d ci=0 rc=0' % ino, a.text()), 'hold ran out'
        Path(str(fifo) + '.ready').unlink()  # the hook refuses to hold while it exists
    os.fsync(fd)
    os.close(fd)
    return name, bytes(image), skips(writer, ino, mark)


try:
    c.start(1, quota='4G')
    c.start(2, join=1, quota='4G')
    c.start(3, join=1, quota='4G')
    for n in (1, 2, 3):
        c.wait_log(n, r'raft-host: formed: 3 members')
    menv = dict(env, EFS_DCACHE_TRACE='1', EFS_FAULT_U1_HOLD=str(hold))
    a, b, d = (k.Mount(c, 1, m, env=menv) for m in ('a', 'b', 'd'))
    for case in CASES:
        total = 0
        for i in range(ROUNDS):
            name, want, n = one_round(case, i, a, b, d)
            fresh = k.Mount(c, 1, 'new-%s-%d' % (case, i), env=env)
            got = (fresh.path / name).read_bytes()
            fresh.close()
            fresh.log.close()
            if got != want:
                bad = next((j for j, (x, y) in enumerate(zip(got, want)) if x != y), min(len(got), len(want)))
                raise AssertionError('%s round %d: WRONG BYTES: size %d want %d, first difference at %d' %
                                     (case, i, len(got), len(want), bad))
            total += n
            if case in ('recall', 'held', 'packed'):
                assert n >= 1, '%s round %d: the flush did not skip, the round proves nothing' % (case, i)
        if case in ('cold', 'shared'):
            assert total == 0, 'a half-chunk flush skipped its read'
        print('K274 %-7s %d rounds, %d flushes without a data read, every byte equal on a new mount' %
              (case, ROUNDS, total), flush=True)
    print('K274 two mounts PASS')
finally:
    os.write(gate, b'R' * 4)
    c.stop_all()
    os.close(gate)
