#!/usr/bin/env python3
"""K171 live: an owed append abandon reaches the new leader while the old one is halted with its connections open.

Three loopback daemons, both Raft groups led by node 1 (the lowest voter id), one mount that entered by node 3.
1. An O_APPEND write() succeeds and fsyncs. The next write passes metadata preflight with quorum and its raw
   reservation is held at the server. Members 2/3 are stopped, the hold released, and that sent identity fails/owes abandon.
   Its original 35 s bound includes this delivery handshake; no early preflight failure satisfies the setup.
2. Member 1, the leader, is stopped; members 2 and 3 are resumed. From then on two threads loop open(O_RDONLY) of
   another file and mkdir() until the abandon is answered, and for TAIL_S after it.
PASS: that write() returns within 35 s (its 30 s) and none of its abandon calls ends without a send; the abandon is
answered within BOUND_S of the resume; every probe succeeds, none longer than BOUND_S.
Times are printed. Member 1 is resumed at the end and the descriptor is closed; a second mount then reads exactly the
bytes the write() calls reported (the first append): the abandoned reservation leaves no length and no NUL byte.

Needs `make tests/faults/efsd efs-fuse efs-mgmt`, /dev/fuse and fusermount3: NOTRUN (exit 0) without them. About 60 s.
EFS_TEST_TRANSPORT picks the transport of members and mounts (default tcp). The client's reply-wait cut that ends a
send to a halted member works on TCP connections only, so a TCP PASS says nothing about RDMA.
Two measurements, neither run by the gate: K171H_CONTROL=1 makes the same stops with no second write(), so nothing is
owed, and prints what the probes meet from the halted leader alone; K171H_QUIET=1 starts the probes only when the
abandon is answered, so no other call of the mount learns the new leader for it.
"""
import errno, os, re, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402
from append_reserve_pause import AppendReservePause, AppendWriter, stop_members  # noqa: E402
from k33_daemons import Cluster, Mount, EFSD, MGMT, SLOW, fuse_ok, place_leaders  # noqa: E402

for binary in (EFSD, MGMT):
    if not binary.exists():
        sys.exit(f'{binary} missing: build it with make')
if not fuse_ok():
    print('K171 halted leader abandon: NOTRUN (needs /dev/fuse, fusermount3 and efs-fuse)')
    sys.exit(0)

# At worst the send running to the halted member uses up its own 10 s without a verdict, and the next one dials that
# member again and gives it up after the 5 s declaration bound (EFS_NODE_ADMISSION_MS) for the next voter; an election
# takes about a second. Far below the 30 s of a call.
BOUND_S, TAIL_S = 20.0 * SLOW, 3.0
HEAD, BODY = 128 * 1024, 64 * 1024
work = Path(tempfile.mkdtemp(prefix='efs-k171h-', dir=os.environ.get('TMPDIR')))
env = {key: v for key, v in os.environ.items() if not key.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT=os.environ.get('EFS_TEST_TRANSPORT', 'tcp'),
           EFS_FAULT_APPEND_RESERVE_HOLD_FILE=str(work / 'reserve.fifo'))
CONTROL, QUIET = os.environ.get('K171H_CONTROL') == '1', os.environ.get('K171H_QUIET') == '1'


def name_of(e):
    return errno.errorcode.get(e.errno, str(e.errno))


def failed_append(c, A, fd, ino):
    """Make a sent reservation owe abandon, with preflight still authorized."""
    session = re.search(r'session uuid=([0-9a-f]{32}) epoch=(\d+)', A.text())
    assert session, 'SETUP: mount session identity missing'
    uuid, epoch = session.group(1), int(session.group(2))
    pause = AppendReservePause(work / 'reserve.fifo')
    pause.arm(ino, BODY, uuid, epoch)
    writer = AppendWriter(lambda: os.write(fd, b'b' * BODY), time.monotonic)
    c.k171_writer = writer
    marker = rf'host-fault: append-reserve selected ino={ino} len={BODY} uuid={uuid} epoch={epoch} seq=(\d+)'
    normal = False

    def resume():
        for proc in c.procs.values():
            if proc.poll() is None:
                try:
                    proc.send_signal(signal.SIGCONT)
                except ProcessLookupError:
                    pass

    def abort(elapsed):
        # This is failure cancellation, never an ordinary completed write.
        proc = A.p
        start = Path(f'/proc/{proc.pid}/stat')
        try:
            identity = start.read_text(errors='replace')
        except OSError:
            identity = 'unavailable'
        print(f'FAIL: append writer exceeded original bound; abort owned client '
              f'pid={proc.pid} exe={proc.args[0]} elapsed={elapsed:.3f}s '
              f'start_identity={identity}', file=sys.stderr, flush=True)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)

    try:
        writer.start()
        # The marker must be reached while quorum is still present; a failed
        # metadata preflight cannot stand in for a sent append identity.
        marker_end = min(writer.began + 10 * SLOW, writer.began + 35 * SLOW)
        found = None
        while time.monotonic() < marker_end:
            found = re.search(marker, c.last_run(1))
            if found:
                break
            assert writer.thread.is_alive(), 'SETUP: append ended before delivery marker'
            time.sleep(0.01)
        assert found, 'SETUP: selected APPEND delivery marker missing'
        seq = int(found.group(1))
        assert writer.thread.is_alive(), 'SETUP: selected append already ended'
        stop_members(c.procs, (2, 3), min(time.monotonic() + 5 * SLOW, writer.began + 35 * SLOW),
                     time.monotonic, time.sleep)
        pause.release()  # disarm before release; retries cannot re-hold
        assert writer.join_before(writer.began + 35 * SLOW), 'FAIL: append writer exceeded original 35s bound'
        took = writer.finished - writer.began
        if writer.error is not None:
            if not isinstance(writer.error, OSError):
                raise writer.error
            got = name_of(writer.error)
        else:
            got = writer.result
        print(f'without quorum write() answered {got} after {took:.1f} s '
              f'(including delivery handshake); identity {uuid}/{epoch}/{seq}', flush=True)
        assert took <= 35 * SLOW, 'FAIL: append completion exceeded original 35s bound'
        assert got != BODY, 'SETUP: selected write succeeded without quorum'
        identity = rf'ino={ino} seq={seq} len={BODY}'
        A.wait_log(rf'append-abandon {identity} rc=-?[1-9]\d* ', timeout=15)
        assert not re.search(rf'append-abandon-answered {identity} ', A.text()), \
            'SETUP: selected abandon answered without quorum'
        normal = True
        return got, took, identity
    finally:
        pause.release()
        if not normal:
            assert writer.cleanup(pause, resume, abort, 35 * SLOW), \
                'FAIL: append needed owned-client cancellation'


def run(c):
    def signal_members(sig, *ids):
        for i in ids:
            c.procs[i].send_signal(sig)

    place_leaders(c, 1)
    A = Mount(c, 3, 'a', env=env)
    x, other = A.path / 'x', A.path / 'other'
    other.write_bytes(b'o' * 100)
    (A.path / 'dirs').mkdir()
    head = b'h' * HEAD
    a = os.open(x, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        assert os.write(a, head) == HEAD, 'SETUP: short first append'
        os.fsync(a)

        got = 0  # the second write()'s count, or its errno's name
        identity = None
        if CONTROL:
            signal_members(signal.SIGSTOP, 2, 3)
            time.sleep(30 * SLOW)
        else:
            got, took, identity = failed_append(c, A, a, os.fstat(a).st_ino)

        signal_members(signal.SIGSTOP, 1)
        print('halted: member 1, the leader of both groups and the lowest of voter ids 1 2 3', flush=True)
        mark = len(A.text())
        signal_members(signal.SIGCONT, 2, 3)
        resumed = time.monotonic()
        ops, lock, stop = [], threading.Lock(), threading.Event()

        def probe(kind):
            n = 0
            while not stop.is_set():
                n += 1
                t0 = time.monotonic()
                err = 0
                try:
                    if kind == 'open':
                        os.close(os.open(other, os.O_RDONLY))
                    else:
                        os.mkdir(A.path / 'dirs' / f'd{n}')
                except OSError as e:
                    err = name_of(e)
                with lock:
                    ops.append((kind, t0 - resumed, time.monotonic() - t0, err))
                stop.wait(0.2)

        probes = [threading.Thread(target=probe, args=(kind,), daemon=True) for kind in ('open', 'mkdir')]
        if not QUIET:
            for t in probes:
                t.start()
        answered = 0.0 if CONTROL else None
        while time.monotonic() - resumed < 45 * SLOW and answered is None:
            if re.search(rf'append-abandon-answered {identity} ', A.text()):
                answered = time.monotonic() - resumed
            else:
                time.sleep(0.05)
        if QUIET:
            for t in probes:
                t.start()
        time.sleep(35 * SLOW if CONTROL else TAIL_S)
        stop.set()
        for t in probes:
            t.join(60 * SLOW)
        bad = []
        line = re.findall(rf'append-abandon-answered {identity} [^\n]*', A.text()) if identity else []
        print(f'leader halted, quorum back: abandon answered after '
              f'{"never (45 s)" if answered is None else f"{answered:.1f} s"}; {line[-1:]}', flush=True)
        if answered is None or answered > BOUND_S:
            bad.append(f'abandon answered after {answered} s, bound {BOUND_S} s')
        if not CONTROL:
            # Past the write()'s 30 s its own abandon sends nothing: it must hand over at once, not spin out its 10 s.
            idle = len(re.findall(r'retry-stop type=71 attempts=0 ', A.text()))
            if took > 35 * SLOW or idle:
                bad.append(f'write() took {took:.1f} s with {idle} abandon calls that sent nothing')
        for kind in ('open', 'mkdir'):
            mine = [o for o in ops if o[0] == kind]
            failed = [o for o in mine if o[3]]
            worst = max(mine, key=lambda o: o[2]) if mine else None
            print(f'{kind}: {len(mine)} calls, {len(failed)} failed, longest {worst[2]:.1f} s' if worst else
                  f'{kind}: no call returned', flush=True)
            for o in failed[:5]:
                print(f'  {kind} at +{o[1]:.1f} s took {o[2]:.1f} s: {o[3]}', flush=True)
            if not mine or failed or worst[2] > BOUND_S or any(t.is_alive() for t in probes):
                bad.append(f'{kind}: {len(mine)} calls, {len(failed)} failed, longest '
                           f'{worst[2] if worst else None} s')
        after = A.text()[mark:]
        said = [l for l in after.splitlines() if re.search(r'inode-rpc: retry|append-abandon|node-waiter-cut|node-dial-silent|node-down|protocol \d+ declaration', l)]
        print(f'client lines after the resume ({len(said)}, first 40):', *said[:40], sep='\n  ', flush=True)

        signal_members(signal.SIGCONT, 1)
        closing, a = a, None
        try:
            os.close(closing)
        except OSError as e:
            bad.append(f'close(): {name_of(e)}')
        B = Mount(c, 2, 'b', env=env)
        data = (B.path / 'x').read_bytes()
        zeros = [(m.start(), len(m.group())) for m in re.finditer(rb'\x00+', data)]
        print(f'another mount reads {len(data)} bytes, NUL runs (offset, length) {zeros}', flush=True)
        want = head + b'b' * (got if isinstance(got, int) else 0)
        if data != want:
            bad.append(f'another mount does not read the {len(want)} bytes the write() calls reported: '
                       f'{len(data)} bytes, NUL runs {zeros[:5]}')
        B.close()
        A.close()
        return bad
    finally:
        writer = getattr(c, 'k171_writer', None)
        if a is not None and not (writer and writer.thread.is_alive()):
            os.close(a)



c = Cluster(work, 'k171h', [1, 2, 3], env)
ok = False
try:
    try:
        c.start(1)
        for i in (2, 3):
            c.start(i, join=1)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
    except Exception as e:
        raise AssertionError(f'SETUP: cluster: {e!r}') from e
    bad = run(c)
    ok = not bad
finally:
    for p in c.procs.values():
        if p.poll() is None:
            p.send_signal(signal.SIGCONT)
    writer = getattr(c, 'k171_writer', None)
    if writer and writer.thread.is_alive():
        print('FAIL: retaining live writer, fd, mount and member ownership for cleanup', file=sys.stderr)
    else:
        c.stop_all()
    if ok:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print(f'kept {work}', file=sys.stderr)
assert not bad, 'K171 halted leader abandon FAIL:\n' + '\n'.join(bad)
print('K171 halted leader abandon: PASS')
