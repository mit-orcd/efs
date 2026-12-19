#!/usr/bin/env python3
"""K329: a member whose copy of a metadata group is behind, without a slow disk (hook EFS_FAULT_GROUP_APPLY_FILE: a
member stops applying one group while its file names it). Three members, metadata leaders split.

lag: one member does not apply the group it only follows. A mount's pwrite() and fsync() of files it holds open
return 0 inside 10 s. Which group holds the mount's session is random, so both members are tried in turn.

busy: no member applies one group for 12 s. Another mount's first stat() of a file a mount holds open with 12 KiB
unstored returns that size once the group moves again; it never returns -1 EBUSY. Both groups are tried in turn.

signal: stat() calls waiting like that for their session end when the process gets a signal, with the group still
held. A call still in its name lookup request does not look at signals (not changed here), so not all must end.

silent: the leader of group 0 stops answering the other members' session questions but goes on leading (hook
EFS_FAULT_SESS_ASK_HOLD_FILE, a FIFO) for 12 s. The member asking answers inside 1 s each time (it waits 400 ms),
mounts whose session the other group holds store meanwhile, and every mount's pwrite() and fsync() succeed once
the leader answers again.

Usage: test_k329_stat.py lag|busy|signal|silent. Skipped (NOTRUN) without FUSE."""
import errno, os, re, shutil, signal, subprocess, sys, tempfile, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import k33_daemons as k  # noqa: E402

if not k.fuse_ok():
    print('K329 stat: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
mode = sys.argv[1]
assert mode in ('lag', 'busy', 'signal', 'silent'), mode
work = Path(tempfile.mkdtemp(prefix='efs-k329-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
env['EFS_TRANSPORT'] = 'tcp'
holds = {n: work / f'hold{n}' for n in (1, 2, 3)}
asks = {n: work / f'ask{n}' for n in (1, 2, 3)}
c = k.Cluster(work, 'c', (1, 2, 3), env)
new = os.O_RDWR | os.O_CREAT | os.O_EXCL
passed = False


def call(fn):
    """The result or the errno name, and the seconds it took."""
    started = time.monotonic()
    try:
        got = fn()
    except OSError as e:
        got = errno.errorcode[e.errno]
    return got, time.monotonic() - started


def lag(a):
    bumper = k.Mount(c, 3, 'bumper')
    bad = []
    # member 2 leads group 2 and follows group 0; member 1 the other way round
    for member, group in ((2, 0), (1, 2)):
        fds = []
        for i in range(16):   # a file lives in its directory's group: writes go to both groups' leaders
            os.mkdir(a.path / f'm{member}-d{i}')
            fds.append(os.open(a.path / f'm{member}-d{i}/f', new, 0o644))
        stop, done, result = threading.Event(), [0], []

        def commits():
            """A held follower is only behind once the group has committed something: directories land in both."""
            i = 0
            while not stop.is_set():
                call(lambda: os.mkdir(bumper.path / f'bump{member}-{i}'))
                i += 1

        def store():
            for fd in fds:
                assert os.pwrite(fd, b'd' * 4096, 0) == 4096
                os.fsync(fd)
                done[0] += 1
            return 'stored'
        bump = threading.Thread(target=commits)
        writer = threading.Thread(target=lambda: result.append(call(store)))
        holds[member].write_text(str(group))
        try:
            bump.start()
            time.sleep(1)
            writer.start()
            writer.join(10)
            got, stored = result[0][0] if result else 'still waiting', done[0]
        finally:
            stop.set()
            holds[member].unlink()
        writer.join()
        bump.join()
        print(f'member {member} not applying group {group}: {got}, {stored} of 16 files after 10 s at most', flush=True)
        if got != 'stored':
            bad.append((member, group, got))
        for fd in fds:
            call(lambda: os.close(fd))
    assert not bad, f'pwrite()+fsync() beside a lagging follower (member, group, result): {bad}'


def held_files(a, group):
    """Sixteen files a mount holds open with 12 KiB unstored, and a fresh mount that has not used their shards. A file
    lives in its directory's group, and directories are spread over both: some are in this one (all in the other:
    1 in 65536)."""
    names = [f'g{group}-d{i}/f' for i in range(16)]
    fds = []
    for name in names:
        os.mkdir((a.path / name).parent)
        fds.append(os.open(a.path / name, new, 0o644))
        assert os.pwrite(fds[-1], b'd' * 12288, 0) == 12288
    return names, fds, k.Mount(c, 2, f'b{group}')


def signalled(a):
    for group in (0, 2):
        names, fds, m = held_files(a, group)
        for h in holds.values():
            h.write_text(str(group))
        try:
            stats = [subprocess.Popen(['stat', '-c', '%s', str(m.path / n)], stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL) for n in names]
            time.sleep(3)
            waiting = [p for p in stats if p.poll() is None]
            for p in waiting:
                p.send_signal(signal.SIGINT)
            end = time.monotonic() + 5
            while any(p.poll() is None for p in waiting) and time.monotonic() < end:
                time.sleep(.1)
            left = sum(p.poll() is None for p in waiting)
        finally:
            for h in holds.values():
                h.unlink()
        for p in stats:
            p.wait()
        print(f'group {group} held: {len(waiting)} stat() waiting at 3 s, {left} still waiting 5 s after SIGINT', flush=True)
        assert waiting and left < len(waiting), 'no stat() waited, or a signal ended none of them'
        for fd in fds:
            os.close(fd)
        m.close()


def busy(a):
    bad = []
    for group in (0, 2):
        names, fds, m = held_files(a, group)
        results = {}
        threads = [threading.Thread(target=lambda n=n: results.update({n: call(lambda: os.stat(m.path / n).st_size)}))
                   for n in names]
        for h in holds.values():
            h.write_text(str(group))
        try:
            for t in threads:
                t.start()
            time.sleep(12)   # longer than the 8 unbounded tries (about 6 s), well inside the 30 s no-progress bound
        finally:
            for h in holds.values():
                h.unlink()
        for t in threads:
            t.join()
        got = sorted(str(r[0]) for r in results.values())
        print(f'group {group} held 12 s: stat() ' + ', '.join(f'{got.count(x)} x {x}' for x in sorted(set(got))) +
              f', slowest {max(r[1] for r in results.values()):.1f} s', flush=True)
        bad += [(group, n, r[0], round(r[1], 1)) for n, r in results.items() if r[0] != 12288]
        for fd in fds:
            os.close(fd)
        m.close()
    assert not bad, f'stat() while a group did not apply (group, file, result, seconds): {bad}'


SESSIONS = 12


def silent(a):
    # a session lands in either group at random: twelve of them are all alike 1 time in 2048
    mounts = [a] + [k.Mount(c, 1 + i % 3, f's{i}') for i in range(SESSIONS - 1)]
    files = []
    for i, m in enumerate(mounts):
        files.append([])
        for j in range(8):
            os.mkdir(m.path / f's{i}-d{j}')
            files[i].append(os.open(m.path / f's{i}-d{j}/f', new, 0o644))
    results = {}

    def store(i):
        for fd in files[i]:
            assert os.pwrite(fd, b'd' * 4096, 0) == 4096
            os.fsync(fd)
        return 'stored'
    threads = [threading.Thread(target=lambda i=i: results.update({i: call(lambda: store(i))})) for i in range(SESSIONS)]
    os.mkfifo(asks[1])
    try:
        for t in threads:
            t.start()
        time.sleep(12)
        meanwhile = sorted(results)
    finally:
        released = asks[1].with_suffix('.released')
        asks[1].rename(released)   # later questions pass; opening for write lets the held ones go
        try:
            os.close(os.open(released, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass   # nothing was held
        # Teardown only after every writer has returned, and with no descriptor left on a mount: an open file
        # keeps the FUSE mount busy, so the unmount fails. Joins are not bounded: a writer that never returns is a fail.
        for t in threads:
            t.join()
        for fds in files:
            for fd in fds:
                os.close(fd)
    logs = ''.join((c.dir / f'n{n}.log').read_text(errors='replace') for n in (1, 2, 3))
    # The daemon's line (src/server/raft_host.c, "host-fault: session ask group=%u kind=%s sessions=%u bytes=%u rc=%d ms=%llu").
    took = [int(x) for x in re.findall(r'host-fault: session ask group=0 kind=\w+ sessions=\d+ bytes=\d+ rc=-?\d+ ms=(\d+)', logs)]
    # Zero matches is a failure, never a pass: a changed line format must not turn the silent arm into a non-judgement.
    assert took, 'no answered session ask on group 0 in the member logs: the expected line never appeared (format change?)'
    held = logs.count('host-fault: EFS_FAULT_SESS_ASK_HOLD_FILE held')
    print(f'{held} questions held by the silent leader; {len(took)} asked, longest answered after '
          f'{max(took, default=0)} ms; {len(meanwhile)} of {SESSIONS} mounts stored meanwhile', flush=True)
    got = {i: (r[0], round(r[1], 1)) for i, r in results.items()}
    assert held, 'no session question reached the silent leader'
    assert 0 < len(meanwhile) < SESSIONS, f'expected some mounts to wait on it and some not: {got}'
    assert max(took) < 1000, f'a member waited {max(took)} ms for the silent leader'
    assert all(r[0] == 'stored' for r in results.values()) and len(results) == SESSIONS, f'pwrite()+fsync(): {got}'


try:
    for n in (1, 2, 3):
        c.start(n, join=None if n == 1 else 1, quota='4G', extra_env={'EFS_FAULT_GROUP_APPLY_FILE': str(holds[n]),
                                                                      'EFS_FAULT_SESS_ASK_HOLD_FILE': str(asks[n])})
    c.wait_voters((1, 2, 3), lambda n, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 1, groups=(0,))
    k.place_leaders(c, 2, groups=(2,))
    a = k.Mount(c, 1, 'a')
    {'lag': lag, 'busy': busy, 'signal': signalled, 'silent': silent}[mode](a)
    c.check_alive()
    passed = True
    print(f'PASS K329 {mode}')
finally:
    for h in holds.values():
        h.unlink(missing_ok=True)
    c.stop_all()
    if passed:
        shutil.rmtree(work, ignore_errors=True)
    else:
        print(f'run directory {work}', flush=True)
