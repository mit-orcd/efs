#!/usr/bin/env python3
"""K130 mounted cell: a leader change during the first REPORT pull of a whole-chunk rewrite.

Three members, loopback, two mounts (A on member 1, B on member 3). Both groups' leaders are placed on member 2, so
neither mount sits on the leader. Per round, a fresh file: pwrite() of the whole chunk + fsync(), pwrite() of 4 KiB +
fsync() (a span), then the rewrite: pwrite() of the whole chunk and fsync() in a thread. The fault-build client holds the
rewrite's first REPORT after its answer (STALE: the whole-chunk image does not name the span) and before the pull
(tests/faults/fullwait-client, EFS_FAULT_U1_HOLD phase `reply`, the rewrite's inode only). While it is held the leaders of
both groups change:
  stepdown  efs-mgmt raft-step-down of groups 0 and 2 from member 2 to member 1 (group 0's transfer waits for the held
            request, so on devel it ends right after the release: the pull itself runs before the leader moves)
  stop      SIGSTOP of member 2's own pid (SIGCONT after fsync() returned); the pull meets a halted leader and an election
the hold is released at once after the change starts. fsync()'s result is recorded (0 or errno); the file is then
read through mount B and compared with what was written.
POSIX: fsync() returning 0 means the new bytes are durable and visible; an errno on a healthy majority (two of three
members up) breaks the invariant of K130 (a write must not get EIO on a healthy cluster) and fails the cell too.
On a mismatch with fsync() 0 the inode's metadata (raft-getattr, raft-getchunks) is printed before any loss claim.
K130_ROUNDS (default 1) rounds per mode (reading the leaders with member 2 halted costs about 32 s: status probes the halted member). Skipped (NOTRUN) without FUSE.
"""
import errno, os, re, signal, sys, tempfile, threading, time
from pathlib import Path
import k33_daemons
from k33_daemons import Cluster, Mount, fuse_ok, mgmt, payload, place_leaders, SLOW

if not fuse_ok():
    print('K130 leader change during the REPORT pull: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
CS, SMALL = 128 * 1024, 4096
ROUNDS = int(os.environ.get('K130_ROUNDS', '1'))
work = Path(tempfile.mkdtemp(prefix='efs-k130l-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'k130l', [1, 2, 3], env)
bad = []


def leaders_off(old, timeout=30):
    """Both groups led by a member other than `old`, as member 1 and 3 report it (member `old` may be halted)."""
    end = time.monotonic() + timeout * SLOW
    while time.monotonic() < end:
        rc, out = mgmt(c.env, 'status', c.ep(1))
        led = {}
        for nid, rest in re.findall(r'^\s+node (\d+): leads (.*)$', out, re.M):
            for g in re.findall(r'group (\d+) \(term \d+\)', rest):
                led[int(g)] = int(nid)
        if all(g in led and led[g] != c.node_id(old) for g in (0, 2)):
            return led
        time.sleep(0.1)
    raise AssertionError('leaders did not leave member %d:\n%s' % (old, out))


def change_leaders(mode):
    """stop: member 2 is halted. stepdown: the transfers start in threads and the caller joins them (group 0's transfer
    waits for the held REPORT's in-flight request, up to the hold's 8 s). Either way the caller releases the held answer
    at once, so the pull goes out while the leaders move."""
    if mode == 'stop':
        os.kill(c.procs[2].pid, signal.SIGSTOP)  # an election takes longer than the hold's 8 s: release at once
        return None, []

    def step(g):
        end = time.monotonic() + 30 * SLOW
        while True:
            rc, out = mgmt(c.env, 'raft-step-down', c.ep(2), str(g), str(c.node_id(1)))
            if rc == 0 or 'rc=-13' not in out or time.monotonic() > end:  # BUSY: target not caught up yet, as in place_leaders
                break
            time.sleep(.1)
        assert rc == 0, out
    ts = [threading.Thread(target=step, args=(g,)) for g in (0, 2)]
    for t in ts:
        t.start()
    return None, ts


def round_(a, b, mode, k):
    name = f'{mode}-{k}'
    fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    stopped = False
    try:
        for _ in range(3):  # the mount keeps writes back only once it asked to, at its third use (K236)
            os.pread(fd, 1, 0)
        assert os.pwrite(fd, payload(name + '-0', CS), 0) == CS
        os.fsync(fd)
        assert os.pwrite(fd, payload(name + '-1', SMALL), 0) == SMALL
        os.fsync(fd)  # a span of the chunk is published
        ino = os.fstat(fd).st_ino
        last = payload(name + '-2', CS)
        fifo = work / f'{name}.release'
        os.mkfifo(fifo)
        rel = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
        (work / 'hold').write_text(f'reply 0 {fifo} {ino}\n')
        mark = len(a.text())
        assert os.pwrite(fd, last, 0) == CS
        res = {}

        def sync():
            t = time.monotonic()
            try:
                os.fsync(fd)
                res['fsync'] = 0
            except OSError as e:
                res['fsync'] = e.errno
            res['s'] = time.monotonic() - t
        t = threading.Thread(target=sync)
        t.start()
        ready = Path(f'{fifo}.ready')
        end = time.monotonic() + 5
        while not ready.exists():
            assert time.monotonic() < end, (name, 'the rewrite REPORT was not held', a.text()[-3000:])
            time.sleep(0.01)
        stopped = mode == 'stop'
        led, moving = change_leaders(mode)
        os.write(rel, b'R')  # the pull goes out while the leaders move
        t.join()
        if stopped:
            t_lo = time.monotonic()
            led = leaders_off(2)  # member 2 is still halted: neither group may be led by it (asserted inside)
            print(f'K130 {name}: new leaders read in {time.monotonic() - t_lo:.2f} s with member 2 halted', flush=True)
            os.kill(c.procs[2].pid, signal.SIGCONT)  # fsync() has its result; the old leader returns as a follower
            stopped = False
        for m in moving:
            m.join()
        led = led or leaders_off(2)
        got_close = None
        try:
            os.close(fd)
            got_close = 0
        except OSError as e:
            got_close = e.errno
        fd = -1
        log = a.text()[mark:]
        assert re.search(rf'u1-released phase=reply ino={ino} ci=0 rc=0\n', log), (name, 'hold not released by the test')
        stale = re.findall(r'report-stale: .*', log)
        rc = res['fsync']
        got = (b.path / name).read_bytes()
        word = 'OK' if rc == 0 else errno.errorcode[rc]
        once = len(stale) == 1 and 'replayed=1 ' in stale[0]  # the row's point: the first REPORT of the rewrite is refused and replayed
        ok = rc == 0 and got_close == 0 and got == last and once
        flag = '' if once else ' NOT exactly one with replayed=1'
        note = '' if mode == 'stop' else ' (step-down completes after the hold; no leader change during the pull)'
        print(f'K130 {name}: leaders after {led}, fsync {word} after {res["s"]:.2f} s, close {got_close}, read-back through B '
              f'{"exact" if got == last else "DIFFERS (%d bytes)" % len(got)}, {len(stale)} report-stale line(s){flag}{note}', flush=True)
        if not ok:
            bad.append(name)
            if rc == 0 and got != last:  # data-loss claim: read the inode's metadata first
                for cmd in (('raft-getattr', c.ep(1), str(ino)), ('raft-getchunks', c.ep(1), str(ino))):
                    print(f'K130 {name}: efs-mgmt {" ".join(cmd[:1] + cmd[2:])}:\n{mgmt(c.env, *cmd)[1]}', flush=True)
    finally:
        if stopped:
            os.kill(c.procs[2].pid, signal.SIGCONT)
        if fd >= 0:
            os.close(fd)
    place_leaders(c, 2)  # member 2 is the leader again for the next round


t0 = time.time()
try:
    c.start(1); c.start(2, join=1); c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    c.wait_members([1, 2, 3], 3)
    place_leaders(c, 2)
    normal = k33_daemons.FUSE
    k33_daemons.FUSE = k33_daemons.root / 'tests/faults/fullwait-client'
    try:
        a = Mount(c, 1, 'mnta', env=dict(env, EFS_FAULT_U1_HOLD=str(work / 'hold')))
    finally:
        k33_daemons.FUSE = normal
    b = Mount(c, 3, 'mntb')
    for mode in ('stepdown', 'stop'):
        for k in range(ROUNDS):
            round_(a, b, mode, k)
    assert not bad, f'K130 leader change: RED in {bad}'
    print(f'K130 leader change during the REPORT pull, {ROUNDS} stop rounds (leader halted during the pull) and {ROUNDS} stepdown rounds '
          f'(step-down completes after the hold; no leader change during the pull): PASS ({time.time() - t0:.1f} s)')
finally:
    if 2 in c.procs:
        try:
            os.kill(c.procs[2].pid, signal.SIGCONT)
        except OSError:
            pass
    c.stop_all()
    if sys.exc_info()[0] is not None:
        print('kept', work)
    else:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
