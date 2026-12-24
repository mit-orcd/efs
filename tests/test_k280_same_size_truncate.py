#!/usr/bin/env python3
"""K280: ftruncate() to the size a file already has returns 0 at once, however slow the members' commits are.

Three loopback daemons (tests/k33_daemons.py, the EFS_FAULTS efsd), one writer mount on member 1. The mount writes and
fsyncs a file four times, which gives it cache rights (K236: the third data operation asks). While
EFS_FAULT_RETIRE_DROP_FILE exists a publication keeps its pin after its RESOLVEs, and EFS_FAULT_RESOLVE_DELAY_MS=150
holds each Raft entry of RESOLVEs that a drive inside a client call (the member's pin finish when the mount surrenders its
rights) proposes for 150 ms, as a loaded member's commit does: a serial drive of 64 participants takes 9.6 s, a batched one a few commits. Then `ftruncate(fd, size)` with the file's own size.
PASS: ftruncate() returns 0 in under 2 s. Before the change it takes the change barrier, which recalls the mount's own
rights; the member refuses the SURRENDER behind the pin and drives it, one entry at a time; the call fails EIO at 8 s.
`--probe` runs a same-size truncate, a growing truncate, chmod and utimens each on its own file and prints the time and
errno of each (K280 page, step 3); it asserts nothing; `--only=OP` runs one of them on a fresh cluster (a later op meets the earlier ones' held commits),
and without `--probe` requires it to return 0. K283 (candidate live group K283): grow, chmod and utimens so, at 128 MiB and 150 ms,
with K280_MAX_ENTRIES=64 (`--relay` moves the inode group's leader to member 3 just before the call): the member finishes every pin of the file with one entry per group (38 for 19 pins), where
one entry per participant took 283 or more and the call failed EIO.
Two events on the same publication (K283 group): `--step-down-mid` moves the inode group's leader to member 3 while the
call waits behind the first held entry; `--restart-before-retire` stops and starts member 1 (both groups' leader here)
after the RESOLVEs, before any RETIRE, and prints how many `txn-sweep`/`txn-recover` re-drives the members then logged.
PASS is the same: every call returns 0.
`--times` (K412 case, RED until K412 is fixed; not run by the K280 group): a same-size ftruncate(fd) advances st_mtime and
st_ctime and a same-size truncate(path) does not, as on xfs (see same_size_times).
"""
import os, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

SIZE = int(os.environ.get('K280_SIZE_MIB', '16')) << 20  # the participants of the publication grow with the size
BOUND_S = 2.0


def ops(fd, path):
    return {
        'same': lambda: os.ftruncate(fd, SIZE),
        'grow': lambda: os.ftruncate(fd, SIZE + 4096),
        'chmod': lambda: os.chmod(path, 0o600),
        'utimens': lambda: os.utime(path, (1_000_000_000, 1_000_000_000)),
    }


def same_size_times(mount):
    """Times of a same-size truncate. Observed on xfs (intel/efs2, scripts/evidence/k280/times_probe.py, Dec 18):
    ftruncate(fd, same) advances st_mtime and st_ctime; truncate(path, same) advances neither. Linux wins over POSIX here."""
    path = mount.path / 'f-times'
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        assert os.pwrite(fd, k.payload('k280 times', 1 << 20), 0) == 1 << 20
        os.fsync(fd)
        for name, call, moves in (('ftruncate(fd, same size)', lambda: os.ftruncate(fd, 1 << 20), True),
                                  ('truncate(path, same size)', lambda: os.truncate(path, 1 << 20), False)):
            a = os.fstat(fd)
            time.sleep(1.1)
            call()
            b = os.fstat(fd)
            if moves:
                ok = b.st_mtime_ns > a.st_mtime_ns and b.st_ctime_ns > a.st_ctime_ns
            else:   # strictly no change: a time that moves BACKWARD is as wrong as one that advances (Codex 559)
                ok = b.st_mtime_ns == a.st_mtime_ns and b.st_ctime_ns == a.st_ctime_ns
            assert ok, '%s: st_mtime %d -> %d, st_ctime %d -> %d, expected %s' % (
                name, a.st_mtime_ns, b.st_mtime_ns, a.st_ctime_ns, b.st_ctime_ns,
                'both advance' if moves else 'both exactly unchanged')
    finally:
        os.close(fd)


def redrives(c):
    return sum(c.log(i).count('raft-host: txn-sweep ') + c.log(i).count('raft-host: txn-recover ') for i in (1, 2, 3))


# The leader move of --step-down-mid, retried on BUSY like k.place_leaders, held back until a line arrives on stdin.
MOVE = ('read go && while :; do o=$("$0" "$@" 2>&1); r=$?; case $o in *rc=-13*) sleep .1;; *) break;; esac; done; '
        'echo "$o"; exit $r')


def one(c, mount, drop, name, op):
    path = mount.path / name
    mover = None
    if '--step-down-mid' in sys.argv:
        # K395: a fork from this process flushes fd and waits there until the call on it ends, so the mover is started
        # now, before fd is opened, and only told to go during the call (main() left group 0's leader on member 1)
        mover = subprocess.Popen(['/bin/sh', '-c', MOVE, str(k.MGMT), 'raft-step-down', c.ep(1), '0', str(c.node_id(3))],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=c.env, **k.NO_COPY)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        for r in range(4):  # cache rights: the third data operation asks
            assert os.pwrite(fd, k.payload('k280 %d' % r, 1 << 20), 0) == 1 << 20
            os.fsync(fd)
        seen = sum(c.last_run(i).count('TXN_RETIRE not proposed') for i in (1, 2, 3))
        drop.write_text('')
        assert os.pwrite(fd, k.payload('k280 new', SIZE), 0) == SIZE
        os.fsync(fd)
        end = time.monotonic() + 30
        while sum(c.last_run(i).count('TXN_RETIRE not proposed') for i in (1, 2, 3)) <= seen:
            assert time.monotonic() < end, 'no publication tried to retire'
            time.sleep(0.02)
        if '--relay' in sys.argv:  # a leader move before the call; the mount finds member 3 itself (nothing is relayed)
            k.place_leaders(c, 3, groups=(0,), timeout=15)
        if '--restart-before-retire' in sys.argv:
            swept = redrives(c)
            c.stop(1)
            c.restart(1)
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
            time.sleep(8)  # past HOST_REC_AGE_NS (5 s): the sweeper may re-drive the unretired decisions
        before = [c.last_run(i).count('RESOLVE entry held') for i in (1, 2, 3)]
        held0 = sum(before)
        at = time.monotonic()
        err = None
        out = {}

        def call():
            try:
                ops(fd, path)[op]()
            except OSError as e:
                out['err'] = e.strerror
            out['took'] = time.monotonic() - at
        t = threading.Thread(target=call)
        t.start()
        if '--step-down-mid' in sys.argv:
            end = time.monotonic() + 20
            while sum(c.last_run(i).count('RESOLVE entry held') for i in (1, 2, 3)) <= held0:
                assert time.monotonic() < end and t.is_alive(), ('no entry held while the call waited', out)
                time.sleep(.005)
            said = mover.communicate('go\n', timeout=15)[0]
            assert mover.returncode == 0, ('the leader did not move', said)
            assert t.is_alive(), 'the call ended before the leader moved: the change did not happen during the batch'
            print('%s: group 0 leader moved to member 3 %.2f s into the call' % (op, time.monotonic() - at), flush=True)
        t.join()
        err, took = out.get('err'), out['took']
        if mover:
            assert c.leader_placement(3)[0] == c.node_id(3), 'group 0 did not move to member 3'
        held, prev = 0, None
        end = time.monotonic() + 40
        counting = os.environ.get('K280_MAX_ENTRIES') or '--probe' in sys.argv
        while counting and held != prev and time.monotonic() < end:  # the drive goes on after the call returned or failed
            prev = held
            time.sleep(2)
            held = sum(c.last_run(i).count('RESOLVE entry held') for i in (1, 2, 3)) - held0
        if '--restart-before-retire' in sys.argv:
            print('%s: re-drives logged since the restart: %d' % (op, redrives(c) - swept), flush=True)
        if os.environ.get('K280_MAX_ENTRIES'):
            assert held <= int(os.environ['K280_MAX_ENTRIES']), 'the drive proposed %d RESOLVE entries' % held
        if '--relay' in sys.argv:
            print('%s: entries held by member 1, 2, 3: %s' % (op, [c.last_run(i).count('RESOLVE entry held') - before[i - 1]
                                                               for i in (1, 2, 3)]), flush=True)
        if counting:
            print('%s: the pin finish proposed %d RESOLVE entries (each held by the fault)' % (op, held), flush=True)
        return took, err
    finally:
        if mover and mover.poll() is None:
            mover.kill()
        os.close(fd)


def main():
    if not k.fuse_ok():
        print('NOTRUN: needs FUSE (fusermount3 and /dev/fuse)')
        return 77 if '--times' in sys.argv else 0   # --times: NOTRUN is exit 77, never a pass
    probe = '--probe' in sys.argv
    work = Path(tempfile.mkdtemp(prefix='efs-k280-', dir=os.environ.get('TMPDIR')))
    drop = work / 'drop-retire'
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env.setdefault('EFS_TRANSPORT', 'tcp')
    env['EFS_FAULT_RETIRE_DROP_FILE'] = str(drop)
    env['EFS_FAULT_RESOLVE_DELAY_MS'] = os.environ.get('K280_DELAY_MS', '600')
    c = k.Cluster(work, 'c', (1, 2, 3), env)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1)
        c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
        k.place_leaders(c, 1, groups=(0,), timeout=15)
        k.place_leaders(c, 2, groups=(2,), timeout=15)
        w = k.Mount(c, 1, 'writer')
        only = [x[7:] for x in sys.argv if x.startswith('--only=')]
        if '--times' in sys.argv:  # K280 times: red until the same-size ftruncate(fd) stamps (a member clock, K376)
            same_size_times(w)
            print('K280 times PASS')
            return 0
        names = tuple(only) or (('same', 'grow', 'chmod', 'utimens') if probe else ('same',))
        for op in names:
            took, err = one(c, w, drop, 'f-' + op, op)
            print('%s: %s after %.2f s' % (op, err or '0', took), flush=True)
            drop.unlink(missing_ok=True)
            if not probe:
                assert err is None, '%s: %s after %.2f s' % (op, err, took)
                assert op != 'same' or took < BOUND_S, 'same-size ftruncate(): 0 after %.2f s' % took
        print('K280 probe done' if probe else 'K280 %s PASS' % ' '.join(names))
        return 0
    finally:
        c.stop_all()


if __name__ == '__main__':
    sys.exit(main())
