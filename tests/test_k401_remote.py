#!/usr/bin/env python3
"""K401: a mount's read-ahead beside another mount's change. Two mounts on one host, three loopback members, TCP.

usage: test_k401_remote.py [TREE]   (TREE: built with make all efs-mgmt tests/faults/efsd; K401T_ROUNDS=5)

Mount A reads a new file in order, or 128 KiB every 12th chunk ("stride"), until it has fetched chunks it was not
asked for. Mount B then changes a range ahead of A, fsync()s and closes. Cases:
  overwrite  A has closed the file; B rewrites the range; A opens again: every byte is B's.
  truncate   the same, B truncates into a fetched chunk and extends back: zeros from there on, never the old bytes.
  held       A keeps its descriptor open; B rewrites the range. A read() that starts after B's fsync() returned gives
             B's bytes (POSIX; docs/using/alpha-1.0-posix.md P21, K236 D74: a mount caches writes only while no other
             mount has the file open; that page says its verification is owed).
  held-truncate        A keeps its descriptor open; B truncates shorter. A read() beyond the new end returns nothing.
  inflight-*           the reply to a read-ahead GET of A is held (the member's fault build,
                       src/server/handler.c) from before B's change until
                       after B's fsync() and close; A then opens again and reads (overwrite, truncate).
  inflight-first-*     the same, but A opens and begins a read of the changed chunk while the reply is still held (it
                       waits for that fetch), and reads again after it has come in.
A round of an inflight case counts only if such a GET was sent before B's open() and its reply read after B's close.
Any other round counts only if A had sent a fragment GET for a chunk of the changed range it never read, before B's open().
A case with any round that did not is NOTRUN, not a pass."""
# What the inflight cells guard: a late image is kept out by the key check (read.c) and by the drop at open (ops.c
# invalidate_file_layout). inflight-* stay green when only one of the two is lost; inflight-first-* catch a lost key
# check, and inflight-* catch it only with the drop gone too; no cell catches a lost drop alone.
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import k33_daemons as k

here = Path(__file__).resolve().parent
tree = Path(sys.argv[1] if len(sys.argv) > 1 else here.parent).resolve()
k.EFSD, k.FUSE, k.MGMT = tree / 'tests/faults/efsd', tree / 'efs-fuse', tree / 'efs-mgmt'
if not k.EFSD.exists() or not k.fuse_ok():
    print('NOTRUN: K401 remote needs FUSE and make all efsd efs-mgmt')
    raise SystemExit(0)

CS, CHUNKS, STEP = 128 * 1024, 384, 12
SIZE = CS * CHUNKS
ROUNDS = int(os.environ.get('K401T_ROUNDS', '5'))
work = Path(tempfile.mkdtemp(prefix='efs-k401r-', dir=os.environ.get('TMPDIR')))
getlog, hold = work / 'gets', work / 'hold'
holdlog = Path(str(getlog) + '.hold')
env = dict(os.environ, EFS_TRANSPORT=os.environ.get('EFS_TRANSPORT') or 'tcp')
fault = {'EFS_FAULT_GET_LOG': str(getlog), 'EFS_FAULT_GET_HOLD_FILE': str(hold)}
c = k.Cluster(work, 'c', [1, 2, 3], env)

# shape: chunks A reads, then the changed range [lo, hi) in chunks, ahead of every one of them
SHAPES = {'seq': (list(range(16)), 20, 64),
          'stride': ([i * STEP for i in range(8)], 90, 300)}


since = 0
ports = set()


def a_ports():
    """Every TCP port mount A has had open so far (over RDMA the setup socket stays): how a member's line names A."""
    out = subprocess.run(['ss', '-tnpH'], capture_output=True, text=True, check=True).stdout
    ports.update(f[3].rsplit(':', 1)[1] for f in (x.split() for x in out.splitlines())
                 if 'pid=%d,' % a.p.pid in f[-1])
    return ports


def fetched(ino):
    """Chunks of INO that A has sent a fragment GET for since the round began (an earlier round's inode number may
    come back, so older lines do not count)."""
    text = getlog.read_text()[since:] if getlog.exists() else ''
    mine = a_ports()
    return {int(ci) for p, i, ci in (line.split() for line in text.splitlines()) if p in mine and int(i) == ino}


def settle(ino):
    """A's fetches so far, once none has been sent for 300 ms."""
    last = fetched(ino)
    end = time.monotonic() + 20
    while True:
        time.sleep(0.3)
        now = fetched(ino)
        if now == last or time.monotonic() > end:
            return now
        last = now


def check(fd, want, chunks, what):
    for ci in chunks:
        got = os.pread(fd, CS, ci * CS)
        exp = want[ci * CS:(ci + 1) * CS]
        if got != exp:
            bad = next((j for j, (x, y) in enumerate(zip(got, exp)) if x != y), min(len(got), len(exp)))
            raise AssertionError('%s: STALE chunk %d at byte %d: got %s want %s (read %d of %d bytes)' %
                                 (what, ci, bad, got[bad:bad + 16].hex(), exp[bad:bad + 16].hex(), len(got), len(exp)))


def holds():
    """[(held|back, chunk, seconds, bytes)] of this round."""
    text = holdlog.read_text() if holdlog.exists() else ''
    return [(w, int(ci), float(t), int(n)) for w, ci, t, n in (line.split() for line in text.splitlines())]


def one_round(case, shape, i, a, b):
    name = '%s-%s-%d' % (case, shape, i)
    reads, lo, hi = SHAPES[shape]
    old = k.payload(name + '-old', SIZE)
    fd = os.open(b.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    for off in range(0, SIZE, 1 << 20):
        assert os.pwrite(fd, old[off:off + (1 << 20)], off) == len(old[off:off + (1 << 20)])
    os.fsync(fd)
    os.close(fd)

    global since
    since = len(getlog.read_text()) if getlog.exists() else 0
    fd = os.open(a.path / name, os.O_RDONLY)
    ino = os.fstat(fd).st_ino
    check(fd, old, reads[:-1], name + ' before the change')
    settle(ino)
    inflight = case.startswith('inflight')
    if inflight:  # hold whatever the last read's read-ahead asks for: chunks A has not asked for yet
        holdlog.unlink(missing_ok=True)
        hold.write_text(' %s \n %s \n' % (' '.join(sorted(a_ports())), ' '.join(map(str, range(lo, CHUNKS)))))
    check(fd, old, reads[-1:], name + ' before the change')  # a last read just before B: A's mappings are young
    ahead = {ci for ci in settle(ino) if lo <= ci < CHUNKS} - set(reads)
    if not case.startswith('held'):
        os.close(fd)
    held = sorted({ci for w, ci, t, n in holds() if w == 'held'}) if inflight else []

    want = bytearray(old)
    b_open = time.monotonic()
    wfd = os.open(b.path / name, os.O_WRONLY)
    if case.endswith('truncate'):
        cut = (min(held or ahead or [lo])) * CS + 50000
        os.ftruncate(wfd, cut)
        if case == 'held-truncate':
            del want[cut:]
        else:
            os.ftruncate(wfd, SIZE)
            want[cut:] = bytes(SIZE - cut)
    else:
        # beside a held reply B writes only that chunk: it must be done well inside the client's 5 s for the pair
        first, last = (held[0], held[0] + 1) if held else (lo, hi)
        new = k.payload(name + '-new', (last - first) * CS)
        assert os.pwrite(wfd, new, first * CS) == len(new)
        want[first * CS:last * CS] = new
    os.fsync(wfd)
    os.close(wfd)
    b_done = time.monotonic()

    note = ''
    if inflight:
        if case.startswith('inflight-first') and held:
            early = os.open(a.path / name, os.O_RDONLY)
            errors = []

            def read_early():
                try:
                    check(early, want, held[:1], name + ', read begun while the old reply was held')
                except (AssertionError, OSError) as e:
                    errors.append(e)

            t = threading.Thread(target=read_early)
            t.start()
            t.join(0.7)
            note = 'A read B\'s bytes while held' if not t.is_alive() else 'A\'s early read waited for the release'
            hold.unlink()
            t.join()
            os.close(early)
            if errors:
                raise errors[0]
        else:
            hold.unlink()
        end = time.monotonic() + 10
        while time.monotonic() < end and len({ci for w, ci, t, n in holds() if w == 'back'}) < len(held):
            time.sleep(0.01)
        settle(ino)
        time.sleep(0.2)  # the other fragment and the decode: the bytes are installed before A looks
        sent = [t for w, ci, t, n in holds() if w == 'held']
        back = [(t, n) for w, ci, t, n in holds() if w == 'back']
        flew = bool(held) and max(sent) < b_open and bool(back) and all(t > b_done and n > 0 for t, n in back)
        if flew:
            print('  %s: GET of chunk %s in flight: sent %.0f ms before B\'s open, reply read %.0f ms after B\'s '
                  'close%s' % (name, held, (b_open - max(sent)) * 1000, (min(back)[0] - b_done) * 1000,
                              '; ' + note if note else ''), flush=True)
        else:
            print('  %s: NOTRUN, no GET in flight across B\'s fsync (held %s, replies %s)' % (name, held, back),
                  flush=True)

    if not case.startswith('held'):
        fd = os.open(a.path / name, os.O_RDONLY)
    try:
        assert os.fstat(fd).st_size == len(want), '%s: size %d want %d' % (name, os.fstat(fd).st_size, len(want))
        # the fetched chunks first, while they are most likely still cached, then every byte
        check(fd, want, held + sorted(ahead), name)
        check(fd, want, range(CHUNKS), name)
    finally:
        os.close(fd)
    os.unlink(b.path / name)
    if inflight:
        return len(held) if flew else 0
    return len(ahead)


try:
    c.start(1, quota='4G', extra_env=fault)
    c.start(2, join=1, quota='4G', extra_env=fault)
    c.start(3, join=1, quota='4G', extra_env=fault)
    for n in (1, 2, 3):
        c.wait_log(n, r'raft-host: formed: 3 members')
    a = k.Mount(c, 1, 'a', env=env)
    b = k.Mount(c, 1, 'b', env=env)
    missed = []
    for case in os.environ.get('K401T_CASES', 'overwrite truncate held held-truncate inflight-overwrite inflight-truncate '
                                             'inflight-first-overwrite inflight-first-truncate').split():
        for shape in os.environ.get('K401T_SHAPES', 'seq stride').split():
            hits = [one_round(case, shape, i, a, b) for i in range(ROUNDS)]
            ran = sum(1 for n in hits if n)
            if ran < ROUNDS:
                missed.append('%s/%s %d of %d' % (case, shape, ROUNDS - ran, ROUNDS))
            print('K401 remote %-24s %-6s %d rounds, %d %s (chunks per round %d to %d), every byte as expected' %
                  (case, shape, ROUNDS, ran, 'with a GET in flight across B\'s fsync' if case.startswith('inflight')
                   else 'with read-ahead inside the changed range', min(hits), max(hits)), flush=True)
    if missed:
        print('NOTRUN: K401 remote: rounds without read-ahead in the changed range: ' + ', '.join(missed))
    else:
        print('K401 remote PASS')
finally:
    c.stop_all()
