#!/usr/bin/env python3
"""K217 shapes: after a given-up write() the writer's mount reads what the file holds, for every shape of write.

Three members on loopback (tests/k33_daemons.py). The writing mount is tests/faults/fullwait-client with
EFS_FAULT_GIVE_UP: the record of one chunk is given up as report-stuck gives one up, so fsync() fails. The shapes of
the failed write() (file of 4 chunks, 128 KiB each, stored whole and fsync()ed by the writer first):
  whole   a whole-chunk pwrite() over chunk 2 (a first whole image is an unconditional record)
  append  an O_APPEND write() of 4 KiB at the end (chunk 4: the file would grow)
  span2   a pwrite() of 8 KiB across the boundary of chunks 2 and 3; the record of chunk 2 is given up, chunk 3's is sent
  beyond  a pwrite() of 4 KiB at 6 chunks and 10 bytes, past the end (chunk 6; a hole between)
After the fsync() returned -1 EIO, the bytes read() returns on the writing descriptor, on a descriptor opened afterwards,
and the size fstat() returns must equal what a second mount returns for the same file (the file as stored). The
invariant: a mount never returns from read() bytes that are not in the file once the write that carried them failed.
Output: one line per shape and round, `K217S <shape> <round> OK` or the differences; exit 1 when any differs. The
number of rounds is the first argument (default 1), shapes after it (default all). Skipped (NOTRUN, exit 0) without FUSE.
"""
import errno, os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons  # noqa: E402
plain = k33_daemons.FUSE
from k33_daemons import Cluster, Mount, fuse_ok, payload  # noqa: E402

if not fuse_ok():
    print('K217 shapes: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
FAULT = k33_daemons.root / 'tests/faults/fullwait-client'
if not FAULT.exists():
    sys.exit(f'{FAULT} missing: build it with make')
BLK, PAGE = 1 << 17, 4096
rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 1
shapes = sys.argv[2:] or ['whole', 'append', 'span2', 'beyond']
work = Path(tempfile.mkdtemp(prefix='efs-k217s-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'k217s', [1, 2, 3], env)


def result(call, *args):
    try:
        call(*args)
        return 'OK'
    except OSError as e:
        return errno.errorcode[e.errno]


def view(fd):
    size = os.fstat(fd).st_size
    return size, os.pread(fd, 8 * BLK, 0)


def run(how, i, other):
    give = work / f'{how}{i}.giveup'
    k33_daemons.FUSE = FAULT
    try:
        w = Mount(c, 1, f'w-{how}{i}', env=dict(env, EFS_FAULT_GIVE_UP=str(give)))
    finally:
        k33_daemons.FUSE = plain
    name = f'{how}{i}'
    try:
        fd = os.open(w.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL | (os.O_APPEND if how == 'append' else 0), 0o644)
        os.write(fd, payload(name + 'old', 4 * BLK)) if how == 'append' else os.pwrite(fd, payload(name + 'old', 4 * BLK), 0)
        os.fsync(fd)
        x = payload(name + 'x', BLK if how == 'whole' else PAGE * (2 if how == 'span2' else 1))
        at = {'whole': 2 * BLK, 'span2': 3 * BLK - PAGE, 'beyond': 6 * BLK + 10}.get(how)
        give.write_text({'whole': '2', 'append': '4', 'span2': '2', 'beyond': '6'}[how] + '\n')
        n = os.write(fd, x) if how == 'append' else os.pwrite(fd, x, at)
        assert n == len(x), f'write returned {n}'
        ran = result(os.fsync, fd)
        if ran != 'EIO' or 'fault-give-up' not in w.text():
            return f'SETUP: fsync() {ran}, record given up: {"fault-give-up" in w.text()}'
        late = os.open(w.path / name, os.O_RDONLY)
        peer = os.open(other.path / name, os.O_RDONLY)
        truth = view(peer)
        bad = []
        for label, d in (('writing descriptor', fd), ('descriptor opened afterwards', late)):
            got = view(d)
            if got[0] != truth[0]:
                bad.append(f'{label}: size {got[0]} but the file has {truth[0]}')
            if got[1] != truth[1]:
                first = next((k for k in range(min(len(got[1]), len(truth[1]))) if got[1][k] != truth[1][k]), min(len(got[1]), len(truth[1])))
                bad.append(f'{label}: read() differs from the stored file at byte {first} (returned {len(got[1])} bytes, stored {len(truth[1])})')
        for d in (late, peer):
            result(os.close, d)
        result(os.close, fd)
        return '; '.join(bad) or 'OK'
    finally:
        w.close()


failed = 0
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    other = Mount(c, 2, 'other')
    for i in range(rounds):
        for how in shapes:
            r = run(how, i, other)
            failed += r != 'OK'
            print(f'K217S {how} {i} {r}', flush=True)
    print(f'K217 shapes: {"FAIL" if failed else "PASS"} ({failed} of {rounds * len(shapes)} differ)')
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
sys.exit(1 if failed else 0)
