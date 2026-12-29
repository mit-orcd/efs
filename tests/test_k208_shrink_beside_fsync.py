#!/usr/bin/env python3
"""K208 live: mount A write()s and fsync()s while mount B shrinks the file, cutting none of A's bytes.

Three members on loopback. The file is 1 GiB; B's ftruncate() takes 4 KiB off its far end. Every shrink raises the
file's truncate epoch, so a publication of A that captured an older one is refused and A pulls and sends again. Before
the fix A first waited for a writer view that stays BUSY until the metadata lane is swept (2.4 to 3.2 s), and with a
shrink every 0.2 s an overwrite lost every round: fsync() returned EIO after 30 s. Without that wait the rounds follow
each other at once, and eight refused ones on a chunk with no row counted as "nothing moved": fsync() EIO after 0.5 s.
Cells (every write() is followed by fsync()):
  single       five times: B shrinks once, A overwrites one published chunk; B shrinks once, A overwrites 1 MiB
               (8 published chunks).
  large        B shrinks once, A overwrites 8 MiB (64 published chunks).
  storm first  B shrinks back to back for 2 s; A writes 1 MiB never written before.
  storm over   the same over 1 MiB published chunks.
  storm mixed  the same over 1 MiB of which the first chunk is published.
  burst        B shrinks 30 times, 0.2 s apart; A writes 1 MiB blocks round the first 8 MiB until B is done and each
               block was written twice.
  chunk        the same with one-chunk writes round four chunks.
Criteria: every pwrite() returns its count and every fsync(), close() and ftruncate() succeeds; at the end B reads A's
last bytes everywhere and both mounts see the last size. K121: a report refused only because the shrink raised the epoch
is packed again by the server, so A logs no stale round at all, and some member logs `report-repack`: a run with neither
tested nothing. No stale round may have spent PULL_BOUND_MS or more. The longest fsync() of each cell is printed, not
judged. Skipped
(NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse.
"""
import hashlib, os, re, shutil, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import Cluster, Mount, EFSD, MGMT, FUSE, fuse_ok  # noqa: E402

for binary in (EFSD, MGMT, FUSE):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K208 shrink beside fsync: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)

CHUNK, MIB, TOP, CUT = 128 * 1024, 1 << 20, 1 << 30, 4096
# The two knobs are for measuring: the gap between shrinks in burst and chunk, and how long a storm lasts.
GAP_S = float(os.environ.get('K208_GAP_S', 0.2))
STORM_S = float(os.environ.get('K208_STORM_S', 2.0))
SHRINKS, PULL_BOUND_MS = 30, 2000


def content(n, size):
    return hashlib.shake_256(b'k208-%d' % n).digest(size)


def main(c):
    env = dict(c.env, EFS_REPORT_DBG='1')
    A, B = Mount(c, 1, 'a', env=env), Mount(c, 2, 'b')
    path = A.path / 'f'
    path.touch()
    fd = os.open(path, os.O_WRONLY)
    cut = os.open(B.path / 'f', os.O_WRONLY)
    size, serial, want, bad = TOP, 0, {}, []
    os.ftruncate(fd, size)
    fsync_s = []

    def put(off, n):
        nonlocal serial
        serial += 1
        data = content(serial, n)
        call, t = 'pwrite', time.monotonic()
        try:
            got = os.pwrite(fd, data, off)
            if got != n:
                bad.append(f'pwrite({n} at {off}) returned {got}')
            call, t = 'fsync', time.monotonic()
            try:
                os.fsync(fd)
            finally:
                fsync_s.append(time.monotonic() - t)
        except OSError as e:
            bad.append(f'{call}() of {n} at {off}: {e.strerror} after {time.monotonic() - t:.2f} s')
            return
        for k in range(0, n, CHUNK):
            want[off + k] = data[k:k + CHUNK]

    def shrink():
        nonlocal size
        size -= CUT
        try:
            os.ftruncate(cut, size)
        except OSError as e:
            bad.append(f'ftruncate({size}): {e.strerror}')

    stale = []

    def cell(name, body):
        mark, n0, t0 = len(A.text()), len(fsync_s), time.monotonic()
        shrinks = body()
        text = A.text()[mark:]
        pulls = [int(x) for x in re.findall(r'report-stale: [^\n]*?pull_ms=(\d+)', text)]
        mine = fsync_s[n0:]
        redone = sum(int(x) for x in re.findall(r'report-stale: [^\n]*?replayed=(\d+)', text))
        print(f'{name}: {len(mine)} fsync(), longest {max(mine, default=0):.3f} s; {shrinks} shrinks; {len(pulls)} '
              f'stale rounds, longest pull {max(pulls, default=0)} ms, {redone} chunks replayed; '
              f'{time.monotonic() - t0:.1f} s', flush=True)
        stale.extend(pulls)
        if any(p >= PULL_BOUND_MS for p in pulls):
            bad.append(f'{name}: {sum(p >= PULL_BOUND_MS for p in pulls)} stale rounds spent {PULL_BOUND_MS} ms or '
                       f'more before their replay, longest {max(pulls)} ms')

    def single():
        for _ in range(5):
            shrink()
            put(0, CHUNK)
            shrink()
            put(8 * MIB, MIB)
        return 10

    def large():
        shrink()
        put(16 * MIB, 8 * MIB)
        return 1

    def storm(off):
        def body():
            made = [0]

            def shrinker():
                end = time.monotonic() + STORM_S
                while time.monotonic() < end:
                    shrink()
                    made[0] += 1
            th = threading.Thread(target=shrinker)
            th.start()
            try:
                put(off, MIB)
            finally:
                th.join()
            return made[0]
        return body

    def burst(n, spots):
        def body():
            stop, made, errors = threading.Event(), [0], len(bad)

            def shrinker():
                while made[0] < SHRINKS and not stop.wait(GAP_S):
                    shrink()
                    made[0] += 1
            th = threading.Thread(target=shrinker)
            th.start()
            k = 0
            try:
                while (th.is_alive() or k < 2 * spots) and len(bad) == errors:
                    put(k % spots * n, n)
                    k += 1
            finally:
                stop.set()
                th.join()
            return made[0]
        return body

    # What the single cell overwrites is published first: only a metadata lane published to can be behind the file.
    for off, n in ((0, CHUNK), (8 * MIB, MIB), (16 * MIB, 8 * MIB), (40 * MIB, CHUNK)):
        put(off, n)
    cell('single', single)
    cell('large', large)
    cell('storm first', storm(32 * MIB))
    cell('storm over', storm(8 * MIB))
    cell('storm mixed', storm(40 * MIB))  # one published chunk and seven never written, in one unit
    cell('burst', burst(MIB, 8))
    cell('chunk', burst(CHUNK, 4))
    repacks = sum(c.last_run(i).count('raft-host: report-repack ') for i in (1, 2, 3))
    print(f'run: {len(stale)} stale rounds on A, {repacks} report-repack lines on the members', flush=True)
    if stale:
        bad.append(f'A logged {len(stale)} stale rounds: the server packs such a report again itself')
    if not repacks and not stale:
        bad.append('no report-repack line on any member: the run tested nothing')
    for f, who in ((fd, 'A'), (cut, 'B')):
        try:
            os.close(f)
        except OSError as e:
            bad.append(f'close() on {who}: {e.strerror}')
    for who, m in (('A', A), ('B', B)):
        if (got := os.stat(m.path / 'f').st_size) != size:
            bad.append(f'{who} sees size {got}, want {size}')
    r = os.open(B.path / 'f', os.O_RDONLY)
    wrong = [off for off, data in sorted(want.items()) if os.pread(r, CHUNK, off) != data]
    os.close(r)
    if wrong:
        bad.append(f'B reads other bytes than A wrote at {wrong[:6]} ({len(wrong)} of {len(want)} chunks)')
    return bad


work = Path(tempfile.mkdtemp(prefix='efs-k208-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = Cluster(work, 'k208', [1, 2, 3], env)
failed = True
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    problems = main(c)
    if not problems:
        failed = False
finally:
    c.stop_all()
    if failed:
        print(f'logs kept in {work}', flush=True)
    else:
        shutil.rmtree(work, ignore_errors=True)
if failed:
    sys.exit('K208 shrink beside fsync: FAIL\n  ' + '\n  '.join(problems[:12]))
print('K208 shrink beside fsync: PASS', flush=True)
