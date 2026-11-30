#!/usr/bin/env python3
"""drop_probe.py: after a record is given up (EFS_FAULT_GIVE_UP, what report-stuck does, forced), does the writer's
mount still read the bytes it dropped out of its read cache?

A file of four chunks is stored and chunk 2 gets one published span. A 4 KiB write() into chunk 2 stays unflushed; in
the "read" round the writer then reads the whole chunk (a chunk with a span is fetched, its own bytes laid over it, the
result cached). fsync() gives the record up and fails. Both rounds then read the chunk on the writer (same descriptor,
and a new one) and on a second mount. Prints what each read holds. Run from the root of a built tree with
tests/faults/efsd and tests/faults/fullwait-client.
"""
import errno, os, re, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, payload  # noqa: E402

plain = k33_daemons.FUSE
assert fuse_ok(), 'NOTRUN: FUSE unavailable'
BLK = 1 << 17
work = Path(tempfile.mkdtemp(prefix='efs-k212d-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'k212d', [1, 2, 3], env)


def outcome(fn, *a):
    try:
        fn(*a)
        return 'OK'
    except OSError as e:
        return errno.errorcode[e.errno]


def holds(got, stored, own):
    if got == stored:
        return 'stored bytes'
    if got == own[:len(got)]:
        return 'DROPPED bytes'
    return f'neither (len {len(got)})'


try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    other = Mount(c, 2, 'other')
    for how in ('noread', 'read'):
        give = work / f'{how}.giveup'
        k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
        try:
            w = Mount(c, 1, f'w-{how}', env=dict(env, EFS_FAULT_GIVE_UP=str(give), EFS_DCACHE_TRACE='1'))
        finally:
            k33_daemons.FUSE = plain
        path = w.path / how
        old, span, x = payload(how + 'old', 4 * BLK), payload(how + 'span', 4096), payload(how + 'x', 4096)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        assert os.pwrite(fd, old, 0) == len(old)
        os.fsync(fd)
        assert os.pwrite(fd, span, 2 * BLK + 8192) == 4096
        os.fsync(fd)
        stored = old[2 * BLK:2 * BLK + 8192] + span + old[2 * BLK + 12288:3 * BLK]
        own = x + stored[4096:]
        give.write_text('2\n')
        assert os.pwrite(fd, x, 2 * BLK) == 4096
        if how == 'read':
            assert os.pread(fd, BLK, 2 * BLK) == own, 'own unflushed bytes not read back'
        ran = outcome(os.fsync, fd)
        log = w.text()
        print(f'K212 drop {how}: fsync() {ran}; given up: {"fault-give-up" in log}; report-drop lines: '
              f'{len(re.findall("report-drop ino=", log))}', flush=True)
        for when in ('at once', 'again'):
            print(f'K212 drop {how}: writer, same descriptor, {when}: chunk '
                  f'{holds(os.pread(fd, BLK, 2 * BLK), stored, own)}; 4 KiB '
                  f'{holds(os.pread(fd, 4096, 2 * BLK), stored[:4096], own[:4096])}', flush=True)
        for who, m in (('writer', w), ('second mount', other)):
            r = os.open(m.path / how, os.O_RDONLY)
            print(f'K212 drop {how}: {who}, new descriptor: size {os.fstat(r).st_size}, chunk '
                  f'{holds(os.pread(r, BLK, 2 * BLK), stored, own)}; 4 KiB '
                  f'{holds(os.pread(r, 4096, 2 * BLK), stored[:4096], own[:4096])}', flush=True)
            print(f'K212 drop {how}: {who}, new descriptor: close() {outcome(os.close, r)}', flush=True)
        print(f'K212 drop {how}: close() of the writing descriptor {outcome(os.close, fd)}', flush=True)
        again = os.open(path, os.O_RDONLY)
        print(f'K212 drop {how}: writer, after both closes: chunk {holds(os.pread(again, BLK, 2 * BLK), stored, own)}; '
              f'close() {outcome(os.close, again)}; report-drop lines {len(re.findall("report-drop ino=", w.text()))}',
              flush=True)
        # another mount then writes 4 KiB elsewhere in the chunk (a second span, same base) and fsync()s it
        peer, at = payload(how + 'peer', 4096), 2 * BLK + 65536
        p = os.open(other.path / how, os.O_RDWR)
        assert os.pwrite(p, peer, at) == 4096
        os.fsync(p)
        os.close(p)
        for who, m in (('writer', w), ('second mount', other)):
            r = os.open(m.path / how, os.O_RDONLY)
            small, whole = os.pread(r, 4096, at), os.pread(r, BLK, 2 * BLK)[65536:69632]
            print(f'K212 drop {how}: {who}, opened after the second mount\'s fsync(): its 4 KiB read as '
                  f'{"THEIRS" if small == peer else "OLD" if small == stored[65536:69632] else "other"} by a 4 KiB '
                  f'read, {"THEIRS" if whole == peer else "OLD" if whole == stored[65536:69632] else "other"} by a '
                  f'chunk read; close() {outcome(os.close, r)}', flush=True)
        # and then over the very range the writer's mount gave up
        over = payload(how + 'over', 4096)
        p = os.open(other.path / how, os.O_RDWR)
        assert os.pwrite(p, over, 2 * BLK) == 4096
        os.fsync(p)
        os.close(p)
        for who, m in (('writer', w), ('second mount', other)):
            for size in (4096, BLK):
                r = os.open(m.path / how, os.O_RDONLY)
                got = os.pread(r, size, 2 * BLK)[:4096]
                print(f'K212 drop {how}: {who}, after the second mount overwrote the dropped range, {size} byte read: '
                      f'{"THEIRS" if got == over else "DROPPED bytes" if got == x else "stored" if got == stored[:4096] else "other"};'
                      f' close() {outcome(os.close, r)}', flush=True)
        # last, the writer's mount writes the chunk again, elsewhere and over a span (which folds the chunk): what is
        # stored in the dropped range afterwards?
        for label, rel in (('elsewhere', 32768), ('over the span', 8192)):
            mine = payload(how + label, 4096)
            g = os.open(path, os.O_RDWR)
            wrote = outcome(os.pwrite, g, mine, 2 * BLK + rel)
            synced, closed = outcome(os.fsync, g), outcome(os.close, g)
            r = os.open(other.path / how, os.O_RDONLY)
            got = os.pread(r, BLK, 2 * BLK)
            os.close(r)
            print(f'K212 drop {how}: writer writes {label}: pwrite {wrote}, fsync {synced}, close {closed}; the second '
                  f'mount then reads the dropped range as '
                  f'{"THEIRS" if got[:4096] == over else "DROPPED bytes" if got[:4096] == x else "other"}, the new '
                  f'4 KiB as {"written" if got[rel:rel + 4096] == mine else "not written"}', flush=True)
        for line in w.text().splitlines():
            if re.search(r'fault-give-up|report-drop|ci=2 |writeback', line):
                print('LOG', line[:260], flush=True)
        w.close()
    print('K212 drop probe done')
finally:
    c.stop_all()
