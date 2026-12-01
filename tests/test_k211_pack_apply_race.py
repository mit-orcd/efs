#!/usr/bin/env python3
"""K211: fsync() returns 0 when a publication's RESOLVE applies while its resend is being packed.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd) and two mounts; metadata leaders split. Each round
mount A writes 1 MiB to a new file and calls fsync() while the EFS_FAULT_PUB_APPLY_RACE_FILE file exists: the member
commits the publication unit, proposes no RESOLVE and answers BUSY. The mount sends the REPORT again; its pack finds
the first record's ticket ADMITTED, the member then lets the RESOLVEs apply, and pack reads the mapping.
PASS, every round: both fault lines once, fsync() returns 0, no "admitted-held" refusal, mount B reads the bytes
written. Without the change pack answers PROTO and fsync() fails EIO.
Usage: test_k211_pack_apply_race.py [ROUNDS, 20] (needs FUSE)."""
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

SIZE = 1 << 20
HELD = 'raft-host: K211 fault: unit committed, RESOLVE held'
MET = 'raft-host: K211 fault: pack met the apply '


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 0
    rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    work = Path(tempfile.mkdtemp(prefix='efs-k211-race-', dir=os.environ.get('TMPDIR')))
    gate = work / 'hold-resolve'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    env['EFS_FAULT_PUB_APPLY_RACE_FILE'] = str(gate)
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    mounts = []

    def seen(text):
        return [x for i in (1, 2, 3) for x in c.last_run(i).splitlines() if text in x]

    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0,), timeout=15)
        k.place_leaders(c, 2, groups=(2,), timeout=15)
        mounts = [k.Mount(c, 1, 'writer'), k.Mount(c, 3, 'reader')]
        a, b = mounts
        bad = []
        for r in range(rounds):
            name, body = 'f%d' % r, k.payload('k211-%d' % r, SIZE)
            fd = os.open(a.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            err = None
            try:
                gate.write_text('')
                assert os.pwrite(fd, body, 0) == SIZE
                at = time.monotonic()
                try:
                    os.fsync(fd)
                except OSError as e:  # the errno is the result
                    err = e.strerror
                took = time.monotonic() - at
            finally:
                try:
                    os.close(fd)
                except OSError as e:
                    err = err or e.strerror
            held, met = len(seen(HELD)), seen(MET)
            assert held == r + 1 and len(met) == r + 1, 'round %d: the race was not forced: held %d met %s' % (r, held, met[-2:])
            if err:
                bad.append('round %d: fsync(): %s after %.2f s' % (r, err, took))
            elif (b.path / name).read_bytes() != body:
                bad.append('round %d: the second mount read other bytes' % r)
            print('round %d: fsync() %s in %.3f s' % (r, err or '0', took), flush=True)
        met = seen(MET)
        assert all(x.rstrip().endswith('state=2') for x in met), 'a pack met no apply: %s' % met
        refused = seen('pub-reject reason=admitted-held')
        print('rounds %d, failed %d, admitted-held lines %d' % (rounds, len(bad), len(refused)), flush=True)
        assert not bad and not refused, (bad, refused[:3])
        print('K211 pack/apply race: fsync() 0 and a second mount reads the bytes, %d of %d PASS' % (rounds, rounds))
        return 0
    finally:
        for m in mounts:
            m.close()
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
