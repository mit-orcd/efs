#!/usr/bin/env python3
"""K424 cell: a read() on a mount that read a file under its exclusive right returns what another mount then stored.

Two mounts of one cluster, three loopback members (TCP). Per file:
  warm    mount A creates the file, writes it, fsync()s it and reads it. A's trace must show it holds the exclusive
          right (`phase=2 ... owner=1`, EFS_DCACHE_TRACE), so these reads are the ones a mount may answer from what it
          remembers, and the bytes are in A's cache.
  change  mount B changes the file and does NOT fsync(): a whole 128 KiB part, a small unaligned range, a write at the end,
          an O_APPEND write(), ftruncate() shorter or longer, truncate(path) shorter.
  read    phase "open": B still holds its descriptor, so A reads in shared mode.
          phase "regained": B has closed; A reads until it holds the right again, checking every read.
Every read() on A that starts after B's call returned must give the new bytes and the new end of file.
Rule (docs/using/alpha-1.0-posix.md P21, D74, K236): a mount caches writes only while no other mount uses the file, so
B's write() and ftruncate() are stored when they return, without fsync().

The cell proves a condition of the reuse only if scripts/evidence/k424/reuse_wrong.patch with that condition's
EFS_K424_WRONG bit fails it.
Both phases run per file; a failed file is counted and the run goes on, so one run shows every case and phase.
usage: test_k424_stale_read.py [FILES_PER_CASE]   (default 5). K424_CASES limits the cases. Needs FUSE.
"""
import os, re, shutil, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, fuse_ok

PART, SIZE = 128 * 1024, 512 * 1024
ALL = ('part', 'small', 'append', 'oappend', 'shrink', 'grow', 'shrink-path')
CASES = tuple(os.environ.get('K424_CASES', ','.join(ALL)).split(','))
ROUNDS = int(sys.argv[1]) if len(sys.argv) > 1 else 5


def held(text, ino):
    lines = re.findall(rf'delegation \w+ ino={ino} rev=\d+ phase=\d+ [^\n]*', text)
    return bool(lines) and ' phase=2 ' in lines[-1] and 'owner=1' in lines[-1]


def payload(n, length):
    return (b'R%07d.' % n * (length // 9 + 1))[:length]


def change(case, path, n, expect):
    """B's change. Returns (B's descriptor or None, the new file contents, the changed offset)."""
    new = bytearray(expect)
    if case == 'shrink-path':
        os.truncate(path, PART + 100)
        return None, new[:PART + 100], PART + 100
    fd = os.open(path, os.O_RDWR | (os.O_APPEND if case == 'oappend' else 0))
    if case == 'oappend':
        at, data = SIZE, payload(1000 + n, 5000)
        assert os.write(fd, data) == len(data)
        new += data
    elif case in ('part', 'small', 'append'):
        at, ln = {'part': (PART, PART), 'small': (PART + 1000 + n, 3000), 'append': (SIZE, 5000)}[case]
        data = payload(1000 + n, ln)
        assert os.pwrite(fd, data, at) == ln
        new[at:at + ln] = data
    else:
        at = PART + 100 if case == 'shrink' else SIZE
        end = PART + 100 if case == 'shrink' else SIZE + PART
        os.ftruncate(fd, end)
        new = new[:end] + bytes(max(0, end - len(new)))
    return fd, new, at


def wrong(fd, expect, at):
    """Makes all its reads, each a use that brings the next ask nearer. None, or how the first wrong read differs: the changed range, across the end, a whole part, the whole file."""
    size, first = len(expect), None
    for off, ln in ((max(0, at - 100), 4096), (max(0, size - 100), 4096), (PART, PART), (0, size + 4096)):
        want = bytes(expect[off:off + ln])
        try:
            got = os.pread(fd, ln, off)
        except OSError as e:
            first = first or f'pread({ln}, {off}) errno {e.errno}'
            continue
        if got != want:
            bad = next((i for i, (x, y) in enumerate(zip(got, want)) if x != y), min(len(got), len(want)))
            first = first or f'pread({ln}, {off}): {len(got)} bytes for {len(want)}, first difference at {off + bad}'
    return first


def main():
    if not fuse_ok():
        print('NOTRUN: K424 stale-read cell needs FUSE')
        return 0
    work = Path(tempfile.mkdtemp(prefix='efs-k424-', dir=os.environ.get('TMPDIR')))
    stores = Path(tempfile.mkdtemp(prefix='efs-k424-n-', dir=os.environ.get('EFS_STORE_ROOT') or work))
    env = dict(os.environ, EFS_TRANSPORT=os.environ.get('EFS_TRANSPORT') or 'tcp', EFS_DCACHE_TRACE='1')
    c = Cluster(work, 'c', [1, 2, 3], env)
    red = {}
    try:
        for i in (1, 2, 3):
            c.start(i, join=1 if i > 1 else None, store=str(stores / f'n{i}'))
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        a, b = Mount(c, 1, 'a', env=env), Mount(c, 2, 'b', env=env)

        def await_held(ino, fd, expect, at):
            """Read until A holds the right, then once more under it. The first wrong read, or None; one made under
            the right is named so, since a wrong read before the right is back proves nothing about that phase."""
            end = time.time() + 10
            first = None
            while not held(a.text(), ino):
                first = first or wrong(fd, expect, at)
                assert time.time() < end, f'mount A did not get the exclusive right to ino {ino} in 10 s ({first})'
                time.sleep(0.01)
            bad = wrong(fd, expect, at)
            return f'under the right: {bad}' if bad else first

        for case in CASES:
            for n in range(ROUNDS):
                name = f'{case}-{n}'
                expect = bytearray(payload(n, SIZE))
                fa = os.open(a.path / name, os.O_RDWR | os.O_CREAT, 0o644)
                fb = None
                try:
                    assert os.pwrite(fa, expect, 0) == SIZE
                    os.fsync(fa)
                    ino = os.fstat(fa).st_ino
                    bad = await_held(ino, fa, expect, PART)
                    bad = bad or wrong(fa, expect, PART) or wrong(fa, expect, PART)
                    assert not bad, f'{name}: wrong before any change: {bad}'
                    assert held(a.text(), ino), f'{name}: mount A lost the right before B changed anything'
                    fb, expect, at = change(case, b.path / name, n, expect)
                    for phase in ('open', 'regained'):
                        if phase == 'regained':
                            if fb is not None:
                                os.close(fb)
                                fb = None
                            bad = await_held(ino, fa, expect, at)
                        else:
                            bad = wrong(fa, expect, at)
                        if bad:
                            red.setdefault((case, phase), []).append(f'{name}: {bad}')
                finally:
                    for fd in (fa, fb):
                        if fd is not None:
                            os.close(fd)
    finally:
        c.stop_all()
    for case in CASES:
        for phase in ('open', 'regained'):
            got = red.get((case, phase), [])
            print(f'{"FAIL" if got else "PASS"}: {case} {phase} {len(got)}/{ROUNDS} files wrong'
                  + (f' ({got[0]})' if got else ''), flush=True)
    if red:
        return 1
    shutil.rmtree(stores)
    print(f'PASS: {ROUNDS} files per case: no read() on mount A returned what mount B had replaced', flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
