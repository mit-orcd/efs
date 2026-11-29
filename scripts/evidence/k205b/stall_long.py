#!/usr/bin/env python3
"""python3 stall_long.py <built tree> chunk|member|slowput|slowput2 [seconds]: what write() does when a store stalls longer than its
deadline, for the file that holds the stalled chunk and for a second file of the same mount.

Three private members, 32 GiB quota, one mount. Writer F: 1 MiB write()s forward in file f. Writer G: the same in file
g from offset 64 MiB, so that it has no chunk 400 for the chunk fault to hold. Both run 15 s past the stall's end, up to 14 GiB each (`capped` says a writer got there, which voids the run). A failed write() is recorded and the same offset tried again (at most once in
0.1 s). The stall starts 3 s in and lasts `seconds` (40):
  chunk   every flush attempt of f's chunk 400 is held (tree: a copy patched with stick_chunk3.py, its
          tests/faults/fullwait-client built); the hold file is removed and the held attempt released at the end
  member  member 3 is stopped (SIGSTOP) and continued at the end
  slowput member 3 (an EFS_FAULTS efsd, tests/faults/efsd) answers every fragment PUT only `seconds` late while the
          window lasts (EFS_FAULT_DEST_FILE `slow:<ms> put`); it stays up and answers everything else
  slowput2 as slowput with six members, of which 5 and 6 answer late: a chunk with two of its three fragments on them
          cannot reach two acknowledgements, the others can
EFS_TRANSPORT (tcp or rdma, default auto) reaches the members and the mount; `transport` repeats what they logged.
Prints one `K201 stall_long {json}` line: per writer, bytes, every errno with its time and the call's duration, the
longest write() overall and the longest by whether it began before, during or after the stall; the longest gap in
accepted bytes during it; fsync() and close() of each file after the writers stop; whether chunk 400 was stored during
the stall; and a read-back on a fresh mount (the first 64 MiB and every 16th MiB of each file). write()'s own limit
is 30 s from its start (`stats_now_ms() + 30000` in src/client/efs_fuse/write.c). No verdict. Linux, FUSE; K201_PORTS bounds the listeners.

Copy of scripts/evidence/k201/stall_long.py (branch claude/k201-ordered-size, f3737a89b) for K205 path b; added here:
`short` and `first_shorts` per writer, the write() calls that returned fewer bytes than asked.
"""
import errno, json, os, re, signal, socket, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
mode = sys.argv[2]
SECONDS = float(sys.argv[3]) if len(sys.argv) > 3 else 40
assert mode in ('chunk', 'member', 'slowput', 'slowput2'), mode
MEMBERS = list(range(1, 7 if mode == 'slowput2' else 4))
SLOW = {'slowput': [3], 'slowput2': [5, 6]}.get(mode, [])
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, payload  # noqa: E402

if os.environ.get('K201_PORTS'):
    first, last = (int(x) for x in os.environ['K201_PORTS'].split('-'))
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
        raise AssertionError('K201_PORTS exhausted')

    k33_daemons.free_port = free_port

assert fuse_ok(), 'FUSE unavailable'
MB, BLK, CI, LEAD, CAP = 1 << 20, 1 << 17, 400, 3.0, 14 << 30
START = {'f': 0, 'g': 64 * MB}  # the fault holds chunk 400 of any file: g starts above it
work = Path(tempfile.mkdtemp(prefix=f'efs-k201s-{mode}-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 's', MEMBERS, env)
body = {n: payload(n, MB) for n in 'fg'}
out = {'mode': mode, 'stall_s': SECONDS, 'work': str(work)}
try:
    for i in MEMBERS:
        slow = {'EFS_FAULT_DEST_FILE': str(work / 'slow')} if i in SLOW else None
        c.start(i, join=None if i == 1 else 1, quota='32G', extra_env=slow)
    c.wait_members(MEMBERS, len(MEMBERS), timeout=120)
    hold, fifo = work / 'hold', work / 'release'
    os.mkfifo(fifo)
    release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    plain, wenv = k33_daemons.FUSE, dict(c.env, EFS_DCACHE_TRACE='1')
    if mode == 'chunk':
        k33_daemons.FUSE = tree / 'tests/faults/fullwait-client'
        wenv['EFS_FAULT_U1_HOLD'] = str(hold)
    try:
        m = Mount(c, 1, 'mnt', env=wenv)
    finally:
        k33_daemons.FUSE = plain
    fds = {n: os.open(m.path / n, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644) for n in 'fg'}
    ino = os.fstat(fds['f']).st_ino
    calls = {n: [] for n in 'fg'}  # (began, duration, bytes, errno)
    shorts = {n: [] for n in 'fg'}  # (began, duration, returned, asked): a write() that returned fewer bytes
    if mode == 'chunk':
        hold.write_text(f'detached {CI} {fifo}\n')  # armed before chunk 400 exists
    t0 = time.monotonic()
    begin, finish = [None], [None]
    done = threading.Event()

    def writer(n):
        off = START[n]
        while not done.is_set() and off - START[n] < CAP:
            data = body[n][off % MB:]
            at = time.monotonic()
            try:
                got, e = os.pwrite(fds[n], data, off), None
            except OSError as x:
                got, e = 0, errno.errorcode.get(x.errno, x.errno)
            now = time.monotonic()
            calls[n].append((at - t0, now - at, got, e))
            if not e and got < len(data):
                shorts[n].append((round(at - t0, 2), round(now - at, 2), got, len(data)))
            off += got
            if e:
                done.wait(0.1)  # retry pacing of this harness's application; nothing is ordered by it

    ts = [threading.Thread(target=writer, args=(n,)) for n in 'fg']
    for t in ts:
        t.start()
    if mode == 'chunk':  # the stall starts when the first attempt is held
        while not Path(f'{fifo}.ready').exists() and time.monotonic() - t0 < 60:
            time.sleep(0.01)  # observation only
        assert Path(f'{fifo}.ready').exists(), 'chunk 400 was never held'
        begin[0] = time.monotonic() - t0
        done.wait(SECONDS)  # the length of the stall under test
        hold.unlink()
        os.write(release, b'R' * 16)
    elif SLOW:
        done.wait(LEAD)
        begin[0] = time.monotonic() - t0
        (work / 'slow').write_text(f'slow:{int(SECONDS * 1000)} put\n')
        try:
            done.wait(SECONDS)  # the length of the stall under test
        finally:
            (work / 'slow').unlink()
    else:
        done.wait(LEAD)
        begin[0] = time.monotonic() - t0
        c.procs[3].send_signal(signal.SIGSTOP)
        try:
            done.wait(SECONDS)  # the length of the stall under test
        finally:
            c.procs[3].send_signal(signal.SIGCONT)
    finish[0] = time.monotonic() - t0
    at_end = m.text()
    done.wait(SECONDS + 5 if SLOW else 15)  # what follows the stall; a PUT held late answers late
    done.set()
    for t in ts:
        t.join()
    a, b = begin[0], finish[0]
    out['stall'] = [round(a, 2), round(b, 2)]
    for n in 'fg':
        v = calls[n]
        part = lambda lo, hi: round(max((d for at, d, _, _ in v if lo <= at < hi), default=0), 2)
        ends = sorted([a] + [at + d for at, d, got, _ in v if got and a <= at + d <= b] + [b])
        errs = [(round(at, 2), round(d, 2), e) for at, d, _, e in v if e]
        out[n] = {'bytes': sum(x[2] for x in v), 'calls': len(v), 'capped': sum(x[2] for x in v) >= CAP,
                  'bytes_during': sum(g for at, d, g, _ in v if a <= at + d <= b),
                  'longest_gap_during_s': round(max(y - x for x, y in zip(ends, ends[1:])), 2),
                  'longest_s': {'before': part(0, a), 'during': part(a, b), 'after': part(b, 1e9)},
                  'longest_call': max(((round(at, 2), round(d, 2), e or 'OK') for at, d, _, e in v), key=lambda x: x[1]),
                  'errors': len(errs), 'errno': sorted({x[2] for x in errs}), 'first_errors': errs[:6],
                  'short': len(shorts[n]), 'first_shorts': shorts[n][:6]}
    for n in 'fg':
        for what, fn in (('fsync', os.fsync), ('close', os.close)):
            t = time.monotonic()
            try:
                fn(fds[n])
                rc = 'OK'
            except OSError as x:
                rc = errno.errorcode.get(x.errno, x.errno)
            out[n][what] = [rc, round(time.monotonic() - t, 2)]
    log = m.text()
    if mode == 'chunk':
        out['held_attempts'] = len(re.findall(rf'u1-held phase=detached ino={ino} ci={CI}\n', log))
        out['held_other_files'] = len(set(re.findall(r'u1-held phase=detached ino=(\d+) ', log)) - {str(ino)})
        out['ci400_stored_during'] = bool(re.search(rf'dcache ino={ino} ci={CI} put-record', at_end))
    said = m.text() + ''.join(c.log(i) for i in SLOW or [3])
    out['transport'] = sorted(set(re.findall(r'(?:efsd|efs-fuse): transport [^\n]*', said)))
    if SLOW:
        out['puts_delayed_logged'] = said.count('fault: EFS_FAULT_DEST_FILE slow:')  # the hook logs the first 20
        assert out['puts_delayed_logged'], 'setup: member 3 delayed no PUT'
    out['log'] = {k: len(re.findall(k, log)) for k in ('report-pressure', 'report-admission timeout', 'dcache-pressure',
                                                       'report-sync-fail', 'writeback')}
    v = Mount(c, 1, 'fresh', env=c.env)
    for n in 'fg':
        fd = os.open(v.path / n, os.O_RDONLY)
        size = os.fstat(fd).st_size
        want = out[n]['bytes']
        top = START[n] + want
        some = [at for at in range(START[n], top, MB) if at < START[n] + 64 * MB or not at % (16 * MB)]
        bad = sum(os.pread(fd, min(MB, top - at), at) != body[n][:min(MB, top - at)] for at in some)
        os.close(fd)
        out[n]['readback'] = {'size': size, 'accepted_to': top, 'MiB_checked': len(some), 'MiB_wrong': bad}
    v.close()
    m.close()
    os.close(release)
finally:
    print('K201 stall_long', json.dumps(out), flush=True)
    c.stop_all()
