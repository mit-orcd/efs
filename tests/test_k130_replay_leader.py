#!/usr/bin/env python3
"""K130 mounted cell (owed line 2): a leader change between the first REPORT's pull and the replay's PUT of a whole-chunk rewrite.

Three members, two mounts (A on member 1, B on member 3), both groups' leaders on member 2. Per round, a fresh file: pwrite() of
the whole chunk + fsync(), pwrite() of 4 KiB + fsync() (a span), then the rewrite: pwrite() of the whole chunk and fsync() in a
thread. The fault-build client (tests/faults/fullwait-client, EFS_FAULT_U1_HOLD) holds twice, in this order:
  1. phase `reply`: the rewrite's first REPORT, after its STALE answer and before the pull (the whole-chunk image does not name the
     span). While it is held the test arms the second hold and releases the first: the pull runs and the replay starts.
  2. phase `put`: the replay's PUT of the chunk, its fragments stored on the members and its apply not yet sent.
While the replay's PUT is held, efs-mgmt raft-step-down moves the leaders of groups 0 and 2 from member 2 to member 1 (both
transfers must end and member 2 must lead nothing, read through members 1 and 3), then the PUT is released: its apply goes to a
leader that is not the one the pull was answered by. fsync() and close() return, the file is read through mount B.
Recorded per round: fsync() and close() return and wall time, the leaders before/after, the report-stale lines, the read-back.
PASS: (fsync() 0 and close() 0 and the read-back is exactly the rewrite) or an EIO from fsync() or close() (told, nothing lost
silently: the bytes are then not claimed). RED: fsync() and close() both 0 and the read-back differs (a silent loss), any other errno,
or the interleaving was not forced (either hold not reached, a step-down not done).
K130_MODE=stop (default stepdown): instead of the step-down, member 2 (the leader of both groups) gets SIGSTOP by its exact pid while the
replay's PUT is held, the PUT is released so its apply meets a stalled leader, and SIGCONT follows once fsync() has its result (atexit
SIGCONT too); the time to fsync()'s answer is the recorded figure.
K130_ROUNDS (default 5) rounds. K130_HOLD_BUDGET_S (default 6) bounds the wait for the leaders inside the PUT hold (the hold's hard limit is 8 s).
The transport is the run's: EFS_TRANSPORT=tcp, or rdma with EFS_RDMA_DEV=<dev> (hardware); unset is auto, which takes RDMA where the host has it
(MEMBER_PROOF=1 prints each daemon's transport line). Skipped (NOTRUN) without FUSE.
By hand: python3 tests/test_k130_replay_leader.py (EFS_STORE_ROOT and TMPDIR under the run directory).
"""
import atexit, errno, json, os, re, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
import k33_daemons
import k130_order
from k33_daemons import Cluster, Mount, fuse_ok, payload, place_leaders, SLOW

if not fuse_ok():
    print('K130 replay leader change: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
CS, SMALL = 128 * 1024, 4096
ROUNDS = int(os.environ.get('K130_ROUNDS', '5'))
BUDGET = float(os.environ.get('K130_HOLD_BUDGET_S', '6'))
MODE = os.environ.get('K130_MODE', 'stepdown')
work = Path(tempfile.mkdtemp(prefix='efs-k130r-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
c = Cluster(work, 'k130r', [1, 2, 3], env)
bad = []


def _cont():
    for p in c.procs.values():
        if p is c.procs.get(2):
            try:
                os.kill(p.pid, signal.SIGCONT)
            except OSError:
                pass


atexit.register(_cont)

# efs-mgmt runs from a helper started before any mount is open (a spawn from this process while its descriptor on the held file
# is open waits for the kernel's FUSE_FLUSH behind the held REPORT: the harness, not the member; see test_k130_leader_change.py).
_HELPER = ('import json,subprocess,sys\n'
           'for l in sys.stdin:\n'
           '    a,e=json.loads(l)\n'
           '    p=subprocess.run(a,capture_output=True,text=True,env=e,timeout=60)\n'
           '    print(json.dumps([p.returncode,p.stdout+p.stderr]),flush=True)\n')
_helper = subprocess.Popen([sys.executable, '-c', _HELPER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, close_fds=True)
atexit.register(_helper.stdin.close)
_helper_mu = threading.Lock()


def mgmt(env, *args):
    with _helper_mu:
        _helper.stdin.write(json.dumps([[str(k33_daemons.MGMT), *args], env]) + '\n')
        _helper.stdin.flush()
        rc, out = json.loads(_helper.stdout.readline())
    return rc, out


def leaders(timeout=30):
    """{group: leader node id} for groups 0 and 2 as member 1 reports it; {} if the status did not parse in time."""
    end = time.monotonic() + timeout * SLOW
    while time.monotonic() < end:
        rc, out = mgmt(c.env, 'status', c.ep(1))
        led = {}
        leaders.terms = terms = {}
        for nid, rest in re.findall(r'^\s+node (\d+): leads (.*)$', out, re.M):
            for g, tm in re.findall(r'group (\d+) \(term (\d+)\)', rest):
                led[int(g)] = int(nid)
                terms[int(g)] = int(tm)
        if 0 in led and 2 in led:
            return led
        time.sleep(0.1)
    return {}


def round_(a, b, k):
    name = f'replay-{k}'
    fd = os.open(a.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        for _ in range(3):  # the mount keeps writes back only once it asked to, at its third use (K236)
            os.pread(fd, 1, 0)
        assert os.pwrite(fd, payload(name + '-0', CS), 0) == CS
        os.fsync(fd)
        assert os.pwrite(fd, payload(name + '-1', SMALL), 0) == SMALL
        os.fsync(fd)  # a span of the chunk is published
        ino = os.fstat(fd).st_ino
        last = payload(name + '-2', CS)
        f1, f2 = work / f'{name}.reply', work / f'{name}.put'
        os.mkfifo(f1)
        os.mkfifo(f2)
        r1, r2 = os.open(f1, os.O_RDWR | os.O_NONBLOCK), os.open(f2, os.O_RDWR | os.O_NONBLOCK)
        (work / 'hold').write_text(f'reply 0 {f1} {ino}\n')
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
            res['end'] = time.time()
        t = threading.Thread(target=sync)
        t.start()
        for ready, what in ((Path(f'{f1}.ready'), 'the rewrite REPORT'),):
            end = time.monotonic() + 5
            while not ready.exists():
                assert time.monotonic() < end, (name, what + ' was not held', a.text()[-3000:])
                time.sleep(0.01)
        (work / 'hold').write_text(f'put 0 {f2} {ino}\n')  # the first hold's file went at its match: arm the replay's PUT
        led0 = leaders()
        term0 = dict(leaders.terms)
        t_rewrite = time.time() - 5
        os.write(r1, b'R')  # the pull runs, the replay starts, its PUT is held
        ready2 = Path(f'{f2}.ready')
        end = time.monotonic() + 5
        while not ready2.exists() and t.is_alive():
            assert time.monotonic() < end, (name, 'the replay PUT was not held', a.text()[mark:][-3000:])
            time.sleep(0.01)
        held = ready2.exists()
        t_hold = time.monotonic()
        steps = {}

        def step(g):
            end_ = time.monotonic() + BUDGET * SLOW
            while True:
                rc, out = mgmt(c.env, 'raft-step-down', c.ep(2), str(g), str(c.node_id(1)))
                if rc == 0 or 'rc=-13' not in out or time.monotonic() > end_:  # BUSY: target not caught up yet
                    steps[g] = (rc, out.strip(), time.monotonic() - t_hold)
                    return
                time.sleep(.1)
        t_change = time.time()
        if held and MODE == 'stop':
            os.kill(c.procs[2].pid, signal.SIGSTOP)
        ts = [threading.Thread(target=step, args=(g,)) for g in (0, 2)] if held and MODE != 'stop' else []
        for x in ts:
            x.start()
        for x in ts:
            x.join()
        t_changed = time.time()  # both step-downs returned (stop: the signal is sent)
        led1 = leaders(8) if held and MODE != 'stop' else led0
        moved = MODE == 'stop' or (bool(led1) and all(led1.get(g) == c.node_id(1) for g in (0, 2)))
        t_rel = time.monotonic()
        os.write(r2, b'R')  # the replay's apply goes to the new leader
        t.join()
        if MODE == 'stop':
            os.kill(c.procs[2].pid, signal.SIGCONT)  # fsync() has its result; the old leader returns as a follower
            for _ in range(100):  # member 2 is back as a follower: the leaders read through member 1 are the new ones
                led1 = leaders()
                if led1 and all(led1[g] != c.node_id(2) for g in (0, 2)):
                    break
                time.sleep(.1)
        t_cl = time.monotonic()
        try:
            os.close(fd)
            got_close = 0
        except OSError as e:
            got_close = e.errno
        fd = -1
        close_s = time.monotonic() - t_cl
        log = a.text()[mark:]
        stale = re.findall(r'report-stale: .*', log)
        rc = res['fsync']
        got = (b.path / name).read_bytes()
        word = 'OK' if rc == 0 else errno.errorcode[rc]
        cw = '0' if got_close == 0 else errno.errorcode[got_close]
        told = rc == errno.EIO or got_close == errno.EIO
        h = k130_order.holds(log, ino)
        rcpt = k130_order.receipts(c, ino, t_change)
        term1 = dict(leaders.terms)
        # the order, asserted: the pull is seen (reply released, the replay's PUT reached) -> the change -> the PUT released ->
        # the apply received after the change, with both groups' terms raised and neither led by member 2 any more
        # the apply's time: its report-receipt line when the member logged one (it does for a retried apply), else fsync()'s return
        apply_t = rcpt[0][0] if rcpt else res['end']
        order = (all(k in h for k in ('released_reply', 'held_put', 'released_put')) and h['released_reply'] <= h['held_put'] + .001 <= t_change + .001
                 and t_changed <= h['released_put'] + .05 and apply_t >= t_changed - .05
                 and all(term1.get(g, 0) > term0.get(g, 0) for g in (0, 2)) and all(led1.get(g) != c.node_id(2) for g in (0, 2)))
        forced = held and moved and order and (MODE == 'stop' or (all(s[0] == 0 for s in steps.values()) and len(steps) == 2))
        exact = got == last
        silent = rc == 0 and got_close == 0 and not exact
        ok = forced and not silent and (told or (rc == 0 and got_close == 0 and exact))
        if h:
            print(f'K130 {name} ORDER [{MODE}]: pull released {h.get("released_reply", 0) - t_change:+.3f} s, replay PUT reached {h.get("held_put", 0) - t_change:+.3f} s, '
                  f'change {0:+.3f} s (sent) .. {t_changed - t_change:+.3f} s (done), PUT released {h.get("released_put", 0) - t_change:+.3f} s, '
                  f'apply {apply_t - t_change:+.3f} s ({rcpt[0][1] + " receipt attempts=" + str(rcpt[0][2]) if rcpt else "no receipt line, fsync() returned"}), terms {term0} -> {term1}, order {"OK" if order else "NOT FORCED"}', flush=True)
        print(f'K130 {name}: replay PUT held {held} ({t_rel - t_hold:.2f} s), step-downs {[(g, s[0], round(s[2], 2)) for g, s in sorted(steps.items())]}, '
              f'leaders {led0} -> {led1}, [{MODE}] fsync {word} after {res["s"]:.2f} s, close {cw} after {close_s * 1000:.1f} ms, read-back through B '
              f'{"exact" if exact else "DIFFERS (%d bytes)" % len(got)}, {len(stale)} report-stale line(s) {stale}'
              + ('' if ok else ('  <-- SILENT LOSS' if silent else '  <-- RED')), flush=True)
        if not ok:
            bad.append(name)
            if rc == 0 and not exact:  # a loss claim: read the inode's metadata first
                for cmd in (('raft-getattr', c.ep(1), str(ino)), ('raft-getchunks', c.ep(1), str(ino))):
                    print(f'K130 {name}: efs-mgmt {" ".join(cmd[:1] + cmd[2:])}:\n{mgmt(c.env, *cmd)[1]}', flush=True)
            print(f'K130 {name}: client log of the rewrite:\n{log[-3000:]}', flush=True)
    finally:
        if fd >= 0:
            os.close(fd)
    place_leaders(c, 2)  # member 2 leads again for the next round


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
    for k in range(ROUNDS):
        round_(a, b, k)
    assert not bad, f'K130 replay leader change: RED in {bad}'
    print(f'K130 replay leader change ({env.get("EFS_TRANSPORT") or "auto"}), {ROUNDS} rounds: PASS ({time.time() - t0:.1f} s)')
finally:
    c.stop_all()
    if sys.exc_info()[0] is not None or os.environ.get('K130_KEEP'):
        print('kept', work)
    else:
        import shutil
        shutil.rmtree(work, ignore_errors=True)
