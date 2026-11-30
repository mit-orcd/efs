#!/usr/bin/env python3
"""python3 six_write.py <built tree> <leader of group 0> <leader of group 2> <stop member> [seconds 40]

stopped_forward.py with six members (group 0 votes on 1,2,3 and group 2 on 2,3,4); the mount goes through member 1,
which must not be the stopped one.

K205 path a. Three private members on one host, one mount through member 1, group leaders placed by operator
transfer and read again just before the stop. Two writers do 1 MiB pwrite()s forward in files f and g (both inodes
fall in group 0; their chunk lanes alternate between groups 0 and 2, so a REPORT commits in both); 3 s in, one member gets SIGSTOP for the given time, then SIGCONT, and writing goes on for
15 s. Reports every write() that returned an errno or fewer bytes than asked (start, duration), the longest write(),
fsync() and close() of both files, a sampled read-back on a fresh mount, and from each member's log the forward,
REPORT-failure and election lines. FAIL = any errno, short count or wrong byte.
EFS_K205_PORTS=lo-hi bounds the listeners. EFS_TRANSPORT and EFS_RDMA_DEV pass through. Linux, FUSE.
Build first: make all tests/faults/efsd (after scripts/evidence/k205/trace_forward.py for the forward lines).
"""
import errno, json, os, re, signal, socket, sys, tempfile, threading, time
from datetime import datetime, timezone
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
LEAD0, LEAD2 = int(sys.argv[2]), int(sys.argv[3])
STOP = int(sys.argv[4]) if len(sys.argv) > 4 else 3
SECONDS = float(sys.argv[5]) if len(sys.argv) > 5 else 40
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, payload, place_leaders, voters_ok  # noqa: E402
IDS = (1, 2, 3, 4, 5, 6)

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


def utc():
    return datetime.now(timezone.utc).strftime('%H:%M:%S.%f')[:-3]


KEEP = re.compile(r'forward-slow|forward-cut |forward-refused |forward-mark-end |truncate-end |report-receipt .*rc=-|report-split .*rc=-(?!5 )|report-phases .*units_us=\d{7,}|'
                  r'became leader|leader steps down|marked down|inode-rpc-error')
assert fuse_ok(), 'FUSE unavailable'
MB, LEAD = 1 << 20, 3.0
work = Path(tempfile.mkdtemp(prefix='efs-k205s-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
assert STOP != 1
c = Cluster(work, 's', IDS, env)
body = {n: payload(n, MB) for n in 'fg'}
out = {'work': str(work), 'want_leaders': [LEAD0, LEAD2], 'stop': STOP, 'stall_s': SECONDS}
bad = []
try:
    for i in IDS:
        c.start(i, join=None if i == 1 else 1, quota='32G')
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
    fds = {n: os.open(m.path / n, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644) for n in 'fg'}
    out['ino'] = {n: os.fstat(fds[n]).st_ino for n in 'fg'}
    placed = c.leader_placement(1)
    out['leaders_before'] = placed
    assert placed == {0: LEAD0, 2: LEAD2}, placed
    calls = {n: [] for n in 'fg'}  # (began, utc, duration, asked, got, errno)
    done = threading.Event()
    t0 = time.monotonic()

    def writer(n):
        off = 0
        while not done.is_set() and off < 14 << 30:
            want = body[n][off % MB:]
            at, wall = time.monotonic(), utc()
            try:
                got, e = os.pwrite(fds[n], want, off), None
            except OSError as x:
                got, e = -1, errno.errorcode.get(x.errno, x.errno)
            calls[n].append((round(at - t0, 2), wall, round(time.monotonic() - at, 2), len(want), got, e))
            off += max(got, 0)
            if e:
                done.wait(0.1)  # this application's retry pacing; nothing is ordered by it

    ts = [threading.Thread(target=writer, args=(n,)) for n in 'fg']
    for t in ts:
        t.start()
    done.wait(LEAD)
    out['stop_at'] = [utc(), round(time.monotonic() - t0, 2)]
    c.procs[STOP].send_signal(signal.SIGSTOP)
    try:
        done.wait(SECONDS)  # the length of the stall under test
    finally:
        c.procs[STOP].send_signal(signal.SIGCONT)
    out['cont_at'] = [utc(), round(time.monotonic() - t0, 2)]
    done.wait(15)  # what follows the stall
    done.set()
    for t in ts:
        t.join()
    for n in 'fg':
        v = calls[n]
        odd = [x for x in v if x[5] or x[4] != x[3]]
        out[n] = {'bytes': sum(max(x[4], 0) for x in v), 'calls': len(v), 'longest_s': max(x[2] for x in v),
                  'not_full': len(odd), 'first_not_full': odd[:8]}
        if odd:
            bad.append(f'{n}: write() ' + ', '.join(sorted({x[5] or "short" for x in odd})))
    for n in 'fg':
        for what, fn in (('fsync', os.fsync), ('close', os.close)):
            t = time.monotonic()
            try:
                fn(fds[n])
                rc = 'OK'
            except OSError as x:
                rc = errno.errorcode.get(x.errno, x.errno)
                bad.append(f'{n}: {what}() {rc}')
            out[n][what] = [rc, round(time.monotonic() - t, 2)]
    v = Mount(c, 1, 'fresh')
    for n in 'fg':
        fd = os.open(v.path / n, os.O_RDONLY)
        size, want = os.fstat(fd).st_size, out[n]['bytes']
        some = [at for at in range(0, want, MB) if at < 64 * MB or not at % (16 * MB)]
        wrong = sum(os.pread(fd, min(MB, want - at), at) != body[n][:min(MB, want - at)] for at in some)
        os.close(fd)
        out[n]['readback'] = {'size': size, 'accepted': want, 'MiB_checked': len(some), 'MiB_wrong': wrong}
        if wrong or size != want:
            bad.append(f'{n}: read-back size {size} of {want}, {wrong} MiB wrong')
    v.close()
    m.close()
    out['mount_lines'] = [l[:220] for l in m.text().splitlines() if re.search(
        r'inode-rpc: retry|report-resolve|report-sync-fail|write-admission-fail|write-pressure|node-waiter-cut|'
        r'put-ticket: lost', l)][:60]
finally:
    out['member_lines'] = {}
    for i in IDS:
        try:
            lines = (c.dir / f'n{i}.log').read_text(errors='replace').splitlines()
        except OSError:
            continue
        out['member_lines'][i] = [l[:260] for l in lines if KEEP.search(l)][:200]
    out['verdict'] = 'FAIL' if bad else 'PASS' if 'mount_lines' in out else 'BROKEN'
    out['bad'] = bad
    print('K205 stopped_forward', json.dumps(out), flush=True)
    c.stop_all()
