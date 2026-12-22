#!/usr/bin/env python3
"""K217 owed cells: a given-up multi-chunk set, and a give-up after another mount revoked this mount's cached write.

Three members on loopback (tests/k33_daemons.py); the writing mount is tests/faults/fullwait-client with
EFS_FAULT_GIVE_UP (the record of one chunk is given up as report-stuck gives one up); a second plain mount is the peer.
The hook names ONE chunk, so a set is given up at its first, middle or last chunk; the real stuck path (two STALE rounds
on a base that is not committed) is not provoked here.
Cases (file of 6 chunks, 128 KiB each, stored whole and fsync()ed first):
  set-first / set-mid / set-last  pwrite() of 3 whole chunks (2,3,4) is acknowledged; the record of chunk 2 / 3 / 4 is given up
  revoked   the writer pwrite()s 4 KiB into chunk 2 and does not sync; the peer reads chunk 2, pwrite()s the whole chunk and
            fsync()s it (that revokes the writer's cached write rights, K236); the record of chunk 2 is given up when the
            writer syncs
  rewrite   as set-mid, then at once: pwrite() of a whole chunk into the given-up chunk 3 and into the neighbour chunk 4,
            fsync(), close(); a second mount must read exactly the new bytes (every call 0 after the one EIO)
Expected (K217 row, ruling of Dec 17, Linux column), after the give-up on the writing mount:
  BYTES   read() on the writing descriptor and on one opened afterwards returns exactly what the peer reads (the stored
          file), st_size equals the peer's; every chunk the peer holds is wholly old or wholly new; in 'revoked' the peer's
          chunk 2 is the peer's bytes (its write is the later one), never the writer's
  ERRNO   fsync() -1 EIO once; then fsync() 0, write() 0, fsync() 0, close() 0 on that descriptor; a descriptor opened
          afterwards: write(), fsync(), close() 0; another file on the mount: 0
Output: one line per case and round, `K217C <case> <round> OK` or the differences tagged BYTES/ERRNO, with the observed
errnos. Exit 1 when any differs. Arguments: rounds (default 1), then cases. NOTRUN (exit 0) without FUSE.
"""
import errno, os, shutil, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons  # noqa: E402
plain = k33_daemons.FUSE
from k33_daemons import Cluster, Mount, fuse_ok, payload  # noqa: E402

if not fuse_ok():
    print('K217 set cells: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
FAULT = k33_daemons.root / 'tests/faults/fullwait-client'
if not FAULT.exists():
    sys.exit(f'{FAULT} missing: build it with make')
BLK, PAGE, NCH = 1 << 17, 4096, 6
rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 1
cases = sys.argv[2:] or ['set-first', 'set-mid', 'set-last', 'revoked', 'rewrite']
work = Path(tempfile.mkdtemp(prefix='efs-k217c-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'k217c', [1, 2, 3], env)


def res(call, *args):
    try:
        r = call(*args)
        return 'OK' if r is None or r == 0 or isinstance(r, (bytes, int)) else 'OK'
    except OSError as e:
        return errno.errorcode[e.errno]


def view(fd):
    return os.fstat(fd).st_size, os.pread(fd, (NCH + 1) * BLK, 0)


def chunk_state(data, old, new, ci):
    s = data[ci * BLK:(ci + 1) * BLK]
    return 'old' if s == old[ci * BLK:(ci + 1) * BLK] else 'new' if s == new[ci * BLK:(ci + 1) * BLK] else 'mixed'


def run(how, i, other):
    fds = []

    def opn(*a):
        fds.append(os.open(*a))
        return fds[-1]

    give = work / f'{how}{i}.giveup'
    k33_daemons.FUSE = FAULT
    try:
        w = Mount(c, 1, f'w-{how}{i}', env=dict(env, EFS_FAULT_GIVE_UP=str(give)))
    finally:
        k33_daemons.FUSE = plain
    name = f'{how}{i}'
    bad, seen = [], {}
    try:
        old = payload(name + 'old', NCH * BLK)
        fd = opn(w.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        assert os.pwrite(fd, old, 0) == len(old)
        os.fsync(fd)
        new = bytearray(old)
        if how.startswith('set-') or how == 'rewrite':
            ci = {'set-first': 2, 'set-mid': 3, 'set-last': 4, 'rewrite': 3}[how]
            x = payload(name + 'x', 3 * BLK)
            new[2 * BLK:5 * BLK] = x
            give.write_text(f'{ci}\n')
            assert os.pwrite(fd, x, 2 * BLK) == len(x)
        else:
            ci = 2
            peer = opn(other.path / name, os.O_RDWR)
            small = payload(name + 'a', PAGE)
            theirs = payload(name + 'b', BLK)
            give.write_text('2\n')
            assert os.pwrite(fd, small, 2 * BLK) == PAGE      # the writer's, not synced
            got = os.pread(peer, BLK, 2 * BLK)  # K236: an unsynced write() may or may not be seen yet; record which
            seen['peer reads chunk 2 before its write'] = ('writer-bytes' if got[:PAGE] == small else 'old' if got == old[2 * BLK:3 * BLK]
                                                           else f'other({len(got)} bytes)')
            assert os.pwrite(peer, theirs, 2 * BLK) == BLK    # the later write on the peer
            seen['peer fsync'] = res(os.fsync, peer)
            new[2 * BLK:3 * BLK] = theirs
            os.close(peer)
        first = res(os.fsync, fd)
        seen['fsync#1'] = first
        if 'fault-give-up' not in w.text():
            return f'SETUP: no record given up (fsync #1 {first}); hook file left: {give.exists()}; mount log tail: {w.text()[-400:]!r}'
        if how == 'rewrite':
            # write after the give-up and its one EIO: the same (given-up) chunk and a neighbour of the set, at once
            y3, y4 = payload(name + 'y3', BLK), payload(name + 'y4', BLK)
            seen['write chunk 3'] = res(os.pwrite, fd, y3, 3 * BLK)
            seen['write chunk 4'] = res(os.pwrite, fd, y4, 4 * BLK)
            seen['fsync#2'] = res(os.fsync, fd)
            seen['close'] = res(os.close, fd)
            peer = opn(other.path / name, os.O_RDONLY)
            got = os.pread(peer, 3 * BLK, 2 * BLK)
            os.close(peer)
            for k, v in seen.items():
                if v != 'EIO' if k == 'fsync#1' else v != 'OK':
                    bad.append(f'ERRNO {k}: {v} (expected {"EIO" if k == "fsync#1" else "OK"})')
            for label, ci2, want in (('chunk 3', 3, y3), ('chunk 4', 4, y4)):
                if got[(ci2 - 2) * BLK:(ci2 - 1) * BLK] != want:
                    bad.append(f'BYTES the peer does not read the new bytes of {label}')
            print(f'K217C {how} {i} calls={seen}', flush=True)
            return '; '.join(bad) or 'OK'
        seen['fsync#2'] = res(os.fsync, fd)
        after = payload(name + 'w', PAGE)
        new[5 * BLK:5 * BLK + PAGE] = after  # a later write() to an untouched chunk, stored by the fsync() after it
        old_is = bytes(old)
        seen['write'] = res(os.pwrite, fd, after, 5 * BLK)
        seen['fsync#3'] = res(os.fsync, fd)
        late = opn(w.path / name, os.O_RDWR)
        seen['late write'] = res(os.pwrite, late, after, 5 * BLK)
        seen['late fsync'] = res(os.fsync, late)
        seen['late close'] = res(os.close, late)
        seen['close'] = res(os.close, fd)
        side = opn(w.path / (name + '-side'), os.O_WRONLY | os.O_CREAT, 0o644)
        seen['other file'] = res(os.pwrite, side, b'x' * PAGE, 0)
        seen['other fsync'] = res(os.fsync, side)
        os.close(side)
        want = {'fsync#1': 'EIO'}
        for k, v in seen.items():
            if not k.startswith('peer') and v != want.get(k, 'OK'):
                bad.append(f'ERRNO {k}: {v} (expected {want.get(k, "OK")})')
        # bytes: the writer's mount against the peer's, whole file, after the later writes of the writer's own call (page 0)
        peer = opn(other.path / name, os.O_RDONLY)
        pv = view(peer)
        os.close(peer)
        w2 = opn(w.path / name, os.O_RDONLY)
        wv = view(w2)
        seen['reader close'] = res(os.close, w2)
        if seen['reader close'] != 'OK':
            bad.append(f'ERRNO close() of a read-only descriptor opened after the give-up: {seen["reader close"]} (expected OK)')
        if wv[0] != pv[0] or wv[1] != pv[1]:
            first_diff = next((k for k in range(min(len(wv[1]), len(pv[1]))) if wv[1][k] != pv[1][k]), min(len(wv[1]), len(pv[1])))
            bad.append(f'BYTES writer mount reads size {wv[0]} / differs at byte {first_diff} from the peer (size {pv[0]})')
        states = [chunk_state(pv[1], bytes(old), bytes(new), k) for k in range(NCH)]
        if any(s == 'mixed' for k, s in enumerate(states) if k != 5):
            bad.append(f'BYTES peer chunk states {states}: a chunk is neither wholly old nor wholly new')
        if states[5] == 'mixed':
            states[5] = 'later-write'
        if how == 'revoked' and states[2] != 'new':
            bad.append(f'BYTES peer chunk 2 is {states[2]}: the peer\'s later write did not win')
        print(f'K217C {how} {i} chunks={states} calls={seen}', flush=True)
        return '; '.join(bad) or 'OK'
    finally:
        for f in fds:  # a leaked descriptor makes the unmount fail EBUSY
            try:
                os.close(f)
            except OSError:
                pass
        w.close()


failed = 0
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_members([1, 2, 3], 3)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    other = Mount(c, 2, 'other')
    for i in range(rounds):
        for how in cases:
            r = run(how, i, other)
            failed += r != 'OK'
            print(f'K217C {how} {i} {r}', flush=True)
    print(f'K217 set cells: {"FAIL" if failed else "PASS"} ({failed} of {rounds * len(cases)} differ)')
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
sys.exit(1 if failed else 0)
