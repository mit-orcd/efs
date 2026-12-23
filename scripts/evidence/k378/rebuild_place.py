#!/usr/bin/env python3
"""K378 parts b and c, by hand: a chunk is short of one copy and the member that owes it is full. Is the copy ever made?

rebuild_place.py ARM [--how down|fill] [--watch 90]      ARM: join | three | raise | free | operator [--remedy raise|free]
Three private members on this host (1 GiB, 1 GiB, --small), one mount; efsd is the plain build. The debt is made by
  down   the small member is filled to 1 MiB below its quota and stopped, 8 MiB are saved on the other two, it comes back and
         its last room fills with the first copies (the order of K378 wave 1798); or
  fill   control: all members up, 1 MiB files, each write() + fsync(), until status shows degraded chunks or a save fails.
         A member that is full and up refuses the save, so no debt is expected: NOTRUN is this mode's normal end.
The mount is unmounted before the watch, so nothing but the rebuild can make a copy. Then
  join   a fourth member with 1 GiB joins.       PASS: every copy is made within the watch. RED on devel of Dec 23.
  three  nothing changes.                        PASS: every member's status shows the debt in every sample.
  raise  the full member restarts with 1 GiB.    PASS: every copy is made within the watch.
  free   half its quota of whole files is deleted.     PASS: every copy is made within the watch.
  operator  release note L103 as an operator meets it, on four members, in one run: fill until a save is refused; stop the full
         member, save 8 files (each call's result is printed), start it again full; a fourth member joins, watch; stop member 1,
         read; start member 1, read the same files; apply the remedy, --remedy raise (restart with 1 GiB) or free (delete files),
         and time the status line.  PASS: the remedy makes every copy and every saved file is whole. The debt that the join
         leaves is printed, not judged: arm join judges it.
At the end every file whose fsync() returned 0 is read on a fresh mount, then again with member 1 stopped.
Needs EFS_STORE_ROOT, TMPDIR (and EFS_MOUNT_ROOT on fcstor) and EFS_EVIDENCE_PORTS. Keeps its stores and logs.
Exit 0 PASS, 1 FAIL (RED), 3 NOTRUN (no debt could be made)."""
import argparse, errno, os, re, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k   # noqa: E402

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('arm', choices=('join', 'three', 'raise', 'free', 'operator'))
ap.add_argument('--remedy', choices=('raise', 'free'), default='raise')
ap.add_argument('--how', choices=('down', 'fill'), default='down')
ap.add_argument('--small', type=int, default=16, help='quota of the member that fills, MiB')
ap.add_argument('--watch', type=int, default=90)
a = ap.parse_args()
k.EFSD = k.root / 'efsd'
MIB, FULL, T0 = 1 << 20, 3, time.time()
env = {n: v for n, v in os.environ.items() if not n.startswith(('EFS_FAULT_', 'EFS_TEST_'))}
work = Path(tempfile.mkdtemp(prefix=f'k378-{a.arm}-', dir=os.environ['TMPDIR']))
c = k.Cluster(work, a.arm, [1, 2, 3, 4], env)
saved = {}   # name -> tag of every file whose fsync() returned 0


def say(*x):
    print(f'{time.time() - T0:7.1f}', *x, flush=True)


def save(d, name):
    """None, or (call, errno) of the first call that failed."""
    call, fd = 'open', -1
    try:
        fd = os.open(d / name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        call = 'write'
        n = os.write(fd, k.payload(name, MIB))
        if n != MIB:
            return f'write={n}', 0
        call = 'fsync'
        os.fsync(fd)
        call, fd2, fd = 'close', fd, -1
        os.close(fd2)
        saved[name] = name
        return None
    except OSError as e:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        return call, errno.errorcode.get(e.errno, e.errno)


def look(i):
    """One member's status: (degraded or None when unknown, Protection line's state, used bytes per member)."""
    out = k.mgmt(env, 'status', c.ep(i))[1]
    m = re.search(r'Degraded chunks: (\d+) ', out)
    p = re.search(r'Protection: (\w+)', out)
    used = {int(n): u for n, u in re.findall(r'^\s+node (\d+): \S+\s+\w+\s+used=(.*?)\s+quota', out, re.M)}
    return (int(m[1]) if m else None), (p[1] if p else '?'), used


def logs(ids):
    """From the members' logs: refused rebuild PUTs by (target, rc), rebuilt by target. A new leader restarts status counters."""
    bad, good = {}, {}
    for i in ids:
        for t, rc in re.findall(r'raft-host: rebuild ino=.* node=(\d+): PUT failed \(rc=(-?\d+)\)', c.log(i)):
            bad[int(t), int(rc)] = bad.get((int(t), int(rc)), 0) + 1
        for t in re.findall(r'raft-host: rebuilt ino=.* on node (\d+) ', c.log(i)):
            good[int(t)] = good.get(int(t), 0) + 1
    return bad, good


def wait_debt(ids, secs):
    """The degraded count once two looks 3 s apart agree on one above 0 and refusals for want of room are logged."""
    end, last = time.time() + secs, None
    while time.time() < end:
        n = look(ids[0])[0]
        if n and n == last and any(rc == -11 for _, rc in logs(ids)[0]):
            return n
        last = n
        time.sleep(3)
    return 0


def make_debt():
    m = k.Mount(c, 1, 'fill')
    d = m.path / 'd'
    d.mkdir()
    if a.how == 'down':
        for n in range(2 * a.small - 2):           # a fragment is half of the file
            r = save(d, f'before-{n}')
            assert r is None, (n, r)
        say('filled: used', look(1)[2])
        c.stop(FULL)
        for n in range(8):                         # 4 MiB owed to a member with 1 MiB of room
            r = save(d, f'away-{n}')
            assert r is None, (n, r)
        c.restart(FULL, quota=f'{a.small}M')
        c.wait_members([1, 2, 3], 3)
    else:
        for n in range(16 * a.small):
            t = time.time()
            r = save(d, f'fill-{n}')
            if r or time.time() - t > 5:
                say(f'fill-{n}: ' + (f'{r[0]}() failed, {r[1]}' if r else 'returned 0') + f' after {time.time() - t:.1f} s')
            if r or look(1)[0]:
                break
    try:
        m.close()
        say(f'unmount: efs-fuse exit {m.p.returncode}')
    except AssertionError as e:
        say('unmount refused:', str(e)[:300])
        raise
    return wait_debt([1, 2, 3], 60)


def lines(i, when):
    """The protection lines of one member's status, as an operator sees them."""
    for x in k.mgmt(env, 'status', c.ep(i))[1].splitlines():
        if re.match(r'\s*(Degraded chunks|Protection):', x):
            say(f'status, {when}: {x.strip()}')


def delete_some(name):
    m = k.Mount(c, 1, name)
    gone = [x for x in sorted(saved) if not x.startswith('away-')][:a.small]   # never the short files themselves
    for x in gone:
        os.unlink(m.path / 'd' / x)
        del saved[x]
    m.close()
    say(f'deleted {len(gone)} files')


def operator():
    m = k.Mount(c, 1, 'fill')
    d = m.path / 'd'
    d.mkdir()
    for n in range(4 * a.small):
        t, r = time.time(), save(d, f'before-{n}')
        if r:
            say(f'step 1: before-{n}: {r[0]}() failed, {r[1]}, after {time.time() - t:.1f} s; {n} files saved; used', look(1)[2])
            break
    else:
        raise AssertionError('no save was refused')
    say('degraded while member 3 is full and up:', look(1)[0])
    c.stop(FULL)
    for n in range(8):
        r = save(d, f'away-{n}')
        say(f'step 2, member 3 stopped: away-{n}: ' + (f'{r[0]}() failed, {r[1]}' if r else 'write=1048576 fsync=0 close=0'))
        assert r is None
    try:
        m.close()
    except AssertionError as e:
        say('unmount:', str(e)[:200])
    say(f'unmount: efs-fuse exit {m.p.returncode}')
    acks = re.findall(r'put_fragments ino=(\d+) chunk=.*: degraded acknowledgement, fragment', m.text())
    first = re.search(r'put_fragments .*degraded acknowledgement.*', m.text())
    say(f'mount log: {len(acks)} degraded acknowledgements by inode', {x: acks.count(x) for x in sorted(set(acks))}, '; first:', first and first[0][:260])
    c.restart(FULL, quota=f'{a.small}M')
    c.wait_members([1, 2, 3], 3)
    debt = wait_debt([1, 2, 3], 60)
    if not debt:
        say('NOTRUN: no debt', look(1), logs([1, 2, 3]))
        raise SystemExit(3)
    lines(1, 'step 3, member 3 back and full')
    ids = [1, 2, 3, 4]
    c.start(4, join=1)
    c.wait_members(ids, 4)
    bad0, good0 = logs(ids)
    time.sleep(a.watch)
    bad, good = logs(ids)
    say(f'step 4: {a.watch} s after member 4 joined: degraded {look(1)[0]}, copies made', {x: n - good0.get(x, 0) for x, n in good.items() if n > good0.get(x, 0)} or 0,
        ', refused PUTs', {x: n - bad0.get(x, 0) for x, n in bad.items() if n > bad0.get(x, 0)}, ', used', look(1)[2])
    c.stop(1)
    m = k.Mount(c, 2, 'one-down')
    eio = read_back(m, 'member 1 stopped')
    m.close()
    c.restart(1)
    c.wait_members(ids, 4)
    m = k.Mount(c, 2, 'one-back')
    whole = read_back(m, f'member 1 up again, copies still missing ({look(2)[0]} chunks)')
    m.close()
    for i in ids:
        lines(i, f'before the remedy, asked at member {i}')
    t = time.time()
    if a.remedy == 'raise':
        c.stop(FULL)
        c.restart(FULL)
        say(f'step 5: member 3 stopped and started in {time.time() - t:.1f} s; its command:', re.findall(r'==== start \S+ (.*)', c.log(FULL))[-1][:400])
    else:
        delete_some('rm')
    while time.time() - t < 120:
        seen = [look(i) for i in ids]
        if all(x[0] == 0 and x[1] == 'full' for x in seen):
            break
        time.sleep(0.5)
    took = time.time() - t
    for i in ids:
        lines(i, f'{took:.1f} s after the remedy began, asked at member {i}')
    ok = all(x[0] == 0 and x[1] == 'full' for x in seen)
    say('copies made by member, whole run:', logs(ids)[1], '; used', look(1)[2])
    m = k.Mount(c, 2, 'after')
    whole += read_back(m, 'after the remedy, all members up')
    m.close()
    c.stop(1)
    m = k.Mount(c, 2, 'after-one-down')
    whole += read_back(m, 'after the remedy, member 1 stopped')
    m.close()
    ok = ok and not whole
    say(f'{"PASS" if ok else "FAIL (RED)"} operator remedy={a.remedy}: debt {debt}; {len(eio)} files unavailable while member 1 was stopped; '
        + (f'all copies made {took:.1f} s after the remedy began' if ok else 'NOT whole or copies NOT made'))
    return 0 if ok else 1


def read_back(m, what):
    def one(name):
        try:
            return None if (m.path / 'd' / name).read_bytes() == k.payload(name, MIB) else 'WRONG BYTES'
        except OSError as e:
            return errno.errorcode.get(e.errno, e.errno)
    with ThreadPoolExecutor(16) as pool:
        got = [x for x in pool.map(one, sorted(saved)) if x]
    say(f'read back, {what}: {len(saved)} files whose fsync() returned 0, {len(got)} not whole', {x: got.count(x) for x in set(got)})
    return got


rc = 1
try:
    c.start(1)
    c.start(2, join=1)
    c.start(FULL, join=1, quota=f'{a.small}M')
    c.wait_members([1, 2, 3], 3)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    if a.arm == 'operator':
        rc = operator()
        raise SystemExit(rc)
    debt = make_debt()
    if not debt:
        say('NOTRUN: no degraded chunk with a refusal for want of room; status', look(1), 'log', logs([1, 2, 3]))
        raise SystemExit(3)
    ids = [1, 2, 3]
    say(f'debt: {debt} chunks on two of three fragments; {len(saved)} files saved; used {look(1)[2]}')
    if a.arm == 'join':
        c.start(4, join=1)
        ids.append(4)
        c.wait_members(ids, 4)
    elif a.arm == 'raise':
        c.stop(FULL)
        c.restart(FULL)
        c.wait_members(ids, 3)
    elif a.arm == 'free':
        delete_some('rm')
    bad0, good0 = logs(ids)
    t1, hidden, done = time.time(), 0, None
    while time.time() - t1 < a.watch:
        seen = {i: look(i) for i in ids}
        hidden += any(not s[0] or s[1] != 'DEGRADED' for s in seen.values())
        bad, good = logs(ids)
        say(f'+{time.time() - t1:4.0f} s degraded', {i: s[0] for i, s in seen.items()}, 'protection', {i: s[1] for i, s in seen.items()},
            f'PUT failures {sum(bad.values()) - sum(bad0.values())} rebuilt {sum(good.values()) - sum(good0.values())}', 'used', seen[ids[0]][2])
        if a.arm != 'three' and all(s[0] == 0 and s[1] == 'full' for s in seen.values()):
            done = time.time() - t1
            break
        time.sleep(5)
    bad, good = logs(ids)
    say('refused rebuild PUTs since the change, by (member, rc; -11 = no room):', {x: n - bad0.get(x, 0) for x, n in bad.items() if n > bad0.get(x, 0)})
    say('copies made since the change, by member:', {x: n - good0.get(x, 0) for x, n in good.items() if n > good0.get(x, 0)} or 'none')
    left = look(1)[0]
    m = k.Mount(c, 2, 'check')
    whole = read_back(m, 'all members up')
    m.close()
    c.stop(1)
    m = k.Mount(c, 2, 'check1')
    read_back(m, 'member 1 stopped')
    m.close()
    ok = not whole and (not hidden if a.arm == 'three' else done is not None)
    rc = 0 if ok else 1
    say(f'{"PASS" if ok else "FAIL (RED)"} {a.arm} how={a.how}: debt {debt}, left {left}, ' +
        (f'samples without the debt in some status: {hidden}' if a.arm == 'three' else f'all copies made after {done:.0f} s' if done is not None
         else f'not made in {a.watch} s'))
finally:
    c.stop_all()
    print('logs', c.dir, flush=True)
sys.exit(rc)
