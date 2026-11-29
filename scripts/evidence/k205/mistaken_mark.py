#!/usr/bin/env python3
"""python3 mistaken_mark.py <built tree> <leader of group 0> <leader of group 2> <muted member> [seconds 30]

K205: what it costs a caller when a member that is alive is marked down. Six members on one host, one mount through
member 1, which must not be the muted one. One thread does 1 MiB pwrite()s in a file; another loops mkdir(), a
create with 64 KiB written, stat(), rename(), a shrinking ftruncate(), fsync(), close(), unlink() and rmdir(). After
3 s the muted member stops answering heartbeat probes (and nothing else) for the given time, then answers again; the
load runs 10 s more. One JSON line: per operation the calls, errors and longest duration before, during and after the
mute, who marked whom, and the members' cut, refusal and re-asking lines. BROKEN if nobody marked the muted member.

Build: scripts/evidence/k205/mute_heartbeat.py, then trace_forward.py, then make all tests/faults/efsd.
EFS_K205_PORTS=lo-hi bounds the listeners. Linux, FUSE.
"""
import errno, json, os, re, socket, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
LEAD0, LEAD2, MUTED = (int(x) for x in sys.argv[2:5])
SECONDS = float(sys.argv[5]) if len(sys.argv) > 5 else 30
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, payload, place_leaders, voters_ok  # noqa: E402

if os.environ.get('EFS_K205_PORTS'):
    first, last = (int(x) for x in os.environ['EFS_K205_PORTS'].split('-'))
    pool = iter(range(first, last + 1))

    def free_port(host=k33_daemons.HOST, udp=False):
        for port in pool:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM if udp else socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind((host, port))
                except OSError:
                    continue
            return port
        raise AssertionError('EFS_K205_PORTS exhausted')

    k33_daemons.free_port = free_port

IDS = (1, 2, 3, 4, 5, 6)
LINES = re.compile(r'forward-cut |forward-refused |forward-mark-end |forward-slow .*ms=\d{4,}|marked down|became leader')
assert fuse_ok(), 'FUSE unavailable'
assert MUTED != 1
MB, LEAD, AFTER = 1 << 20, 3.0, 10.0
work = Path(tempfile.mkdtemp(prefix='efs-k205m-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
mute = work / 'mute'
c = Cluster(work, 'm', IDS, env)
out = {'work': str(work), 'lead0': LEAD0, 'lead2': LEAD2, 'muted': MUTED, 'mute_s': SECONDS}
calls = []  # (operation, began, duration, errno or None)
verdict = 'BROKEN'
try:
    for i in IDS:
        c.start(i, join=None if i == 1 else 1, quota='32G',
                extra_env={'K205_MUTE': str(mute)} if i == MUTED else None)
        if i == 3:
            c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)}, timeout=120)
        if i > 3:
            c.wait_log(i, r'raft-host: up raft_id=%d n=%d formed' % (i - 1, i), timeout=60)
    c.wait_members(IDS, 6, timeout=120)
    assert all(c.node_id(i) == i for i in IDS)
    c.wait_voters(IDS, lambda i, v: voters_ok(i, v, 6), timeout=90)
    place_leaders(c, LEAD0, groups=(0,))
    place_leaders(c, LEAD2, groups=(2,))
    m = Mount(c, 1, 'mnt')
    assert c.leader_placement(1) == {0: LEAD0, 2: LEAD2}
    done = threading.Event()
    t0 = time.monotonic()

    def timed(op, fn, *a):
        at = time.monotonic()
        try:
            r, e = fn(*a), None
        except OSError as x:
            r, e = None, errno.errorcode.get(x.errno, x.errno)
        if op == 'write' and e is None and r != len(a[1]):
            e = 'short'
        calls.append((op, round(at - t0, 2), round(time.monotonic() - at, 3), e))
        return r

    def writer():
        fd = os.open(m.path / 'w', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        body, off = payload('w', MB), 0
        while not done.is_set():
            got = timed('write', os.pwrite, fd, body, off % (1024 * MB))
            off += got or 0
            if got is None:
                done.wait(0.1)  # this application's retry pacing; nothing is ordered by it
        timed('fsync', os.fsync, fd)
        timed('close', os.close, fd)

    def names():
        body, n = payload('n', 65536), 0
        while not done.is_set():
            d = m.path / ('d%d' % n)
            n += 1
            timed('mkdir', os.mkdir, d)
            fd = timed('create', os.open, d / 'a', os.O_WRONLY | os.O_CREAT, 0o644)
            if fd is not None:
                timed('write64k', os.pwrite, fd, body, 0)
                timed('stat', os.stat, d / 'a')
                timed('rename', os.rename, d / 'a', d / 'b')
                timed('ftruncate', os.ftruncate, fd, 4096)
                timed('fsync', os.fsync, fd)
                timed('close', os.close, fd)
                timed('unlink', os.unlink, d / 'b')
            timed('rmdir', os.rmdir, d)
            done.wait(0.05)  # keeps the loop from drowning the write thread

    ts = [threading.Thread(target=writer), threading.Thread(target=names)]
    for t in ts:
        t.start()
    done.wait(LEAD)
    on = time.monotonic() - t0
    mute.touch()
    try:
        done.wait(SECONDS)
    finally:
        mute.unlink()
    off_at = time.monotonic() - t0
    done.wait(AFTER)
    done.set()
    for t in ts:
        t.join()
    out['mute_from_to'] = [round(on, 2), round(off_at, 2)]
    table = {}
    for op, began, took, e in calls:
        # a call belongs to the mute when it overlaps it
        phase = 'before' if began + took < on else 'after' if began > off_at else 'during'
        row = table.setdefault(op, {}).setdefault(phase, {'calls': 0, 'errors': {}, 'longest_s': 0})
        row['calls'] += 1
        row['longest_s'] = max(row['longest_s'], took)
        if e:
            row['errors'][e] = row['errors'].get(e, 0) + 1
    out['ops'] = table
    m.close()
    verdict = 'RAN'
finally:
    marks, lines = {}, {}
    for i in IDS:
        try:
            text = (c.dir / f'n{i}.log').read_text(errors='replace')
        except OSError:
            continue
        marks[i] = sorted({int(x) for x in re.findall(r'heartbeat: node (\d+) .*marked down', text)})
        lines[i] = [l[:220] for l in text.splitlines() if LINES.search(l)][:80]
    out['marked_by'] = marks
    out['member_lines'] = lines
    if verdict == 'RAN' and not any(MUTED in v for i, v in marks.items() if i != MUTED):
        verdict = 'BROKEN'
    out['verdict'] = verdict
    print('K205 mistaken_mark', json.dumps(out), flush=True)
    c.stop_all()
