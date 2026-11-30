#!/usr/bin/env python3
"""python3 late_shrink.py <built tree> [runs 24]

K204: what a shrink that runs late can destroy. Three private members on one host (tests/faults/efsd), one mount.
Per run, on a new file: ftruncate(fd, 4096) is held inside one member's handler at a chosen point, that member gets
SIGSTOP, the other two refuse the shrink until the call has returned (EFS_FAULT_TRUNCATE_BEFORE_FILE, so the errno is
certain), then the same descriptor pwrite()s past byte 4096 and fsync()s, then the member gets SIGCONT and its held
handler runs on. A new mount then reads the whole file.
  point  before | captured | propose  (EFS_FAULT_TRUNC_HOLD_*_FILE: nothing read | pins captured, nothing checked |
         checked and pinned, entry not proposed)
  file   big (2 MiB, lanes in both groups) | small (8 KiB, one chunk)
  newer  over (inside the old size, past 4096) | extend (a chunk never written before)
PASS of a run: ftruncate() failed, pwrite() and fsync() returned success, the held request was released after
SIGCONT and ended, and the new mount reads exactly the old bytes with the newer ones on top. LOST: any of those bytes
differ.
EFS_K205_UNSYNCED=1: the member is resumed and the held request has ended before the fsync(), so the late shrink meets
a newer pwrite() that is only in the mount. PASS: pwrite() and the later fsync() succeed and the new mount reads the
newer bytes, on the old file ("uncut") or on the cut one ("cut", a hole between byte 4096 and them). LOST: fsync()
returned 0 and the newer bytes are not read. WRONG: they are, but the file is neither. EFS_K205_PORTS=lo-hi bounds the listeners. Build first: make all tests/faults/efsd (after
scripts/evidence/k205/trace_forward.py for the truncate-end lines). Linux, FUSE.
"""
import errno, json, os, re, signal, socket, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
RUNS = int(sys.argv[2]) if len(sys.argv) > 2 else 24
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, fuse_ok, payload, place_leaders  # noqa: E402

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

CUT = 4096
UNSYNCED = os.environ.get('EFS_K205_UNSYNCED') == '1'
POINTS = ('before', 'captured', 'propose')
HOOK = {p: 'EFS_FAULT_TRUNC_HOLD_%s_FILE' % p.upper() for p in POINTS}
CELLS = [(p, f, n) for p in POINTS for f in ('big', 'small') for n in ('over', 'extend')]
assert fuse_ok(), 'FUSE unavailable'
work = Path(tempfile.mkdtemp(prefix='efs-k204late-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_RAFT_DBG'] = '1'  # the "truncate refused: ..." lines name which check refused the late request
c = Cluster(work, 's', [1, 2, 3], env)


def gate(i, name):
    return work / ('gate-%d-%s' % (i, name))


def lines(i, pattern):
    try:
        return [x for x in (c.dir / ('n%d.log' % i)).read_text(errors='replace').splitlines() if re.search(pattern, x)]
    except OSError:
        return []


def until(what, probe, timeout=60):
    end = time.monotonic() + timeout
    while True:
        got = probe()
        if got:
            return got
        assert time.monotonic() < end, 'timed out: ' + what
        time.sleep(0.01)


def release(path):
    """Hold the fifo open for writing, remove it (a later request is not held), close: the held read gets EOF."""
    def opened():
        try:
            return os.open(path, os.O_WRONLY | os.O_NONBLOCK) + 1  # ENXIO until a reader is there
        except OSError:
            return 0
    w = until('a held request at the fifo', opened) - 1
    os.unlink(path)
    os.close(w)


def timed(fn):
    at = time.monotonic()
    try:
        got, e = fn(), None
    except OSError as x:
        got, e = None, errno.errorcode.get(x.errno, x.errno)
    return {'got': got, 'errno': e, 's': round(time.monotonic() - at, 2)}


results = []
try:
    for i in (1, 2, 3):
        extra = {HOOK[p]: str(gate(i, p)) for p in POINTS}
        extra['EFS_FAULT_TRUNCATE_BEFORE_FILE'] = str(gate(i, 'refuse'))
        c.start(i, join=None if i == 1 else 1, quota='32G', extra_env=extra)
    c.wait_members([1, 2, 3], 3, timeout=120)
    m = Mount(c, 1, 'mnt')
    for run in range(1, RUNS + 1):
        point, shape, newer = CELLS[(run - 1) % len(CELLS)]
        info = {'run': run, 'point': point, 'file': shape, 'newer': newer}
        place_leaders(c, 1, groups=(0,), timeout=60)
        place_leaders(c, 2, groups=(2,), timeout=60)
        size = 2 << 20 if shape == 'big' else 8192
        body = payload('f%d' % run, size)
        name = 'f%d' % run
        fd = os.open(m.path / name, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o644)
        holder = None
        try:
            assert os.pwrite(fd, body, 0) == size
            os.fsync(fd)
            ino = os.fstat(fd).st_ino
            info['ino'] = ino
            held = {i: len(lines(i, HOOK[point] + ' held')) for i in (1, 2, 3)}
            for i in (1, 2, 3):
                os.mkfifo(gate(i, point))
            call = {}
            t = threading.Thread(target=lambda: call.update(timed(lambda: os.ftruncate(fd, CUT))))
            t.start()
            holder = until('a handler at the hold', lambda: next(
                (i for i in (1, 2, 3) if len(lines(i, HOOK[point] + ' held')) > held[i]), 0))
            for i in (1, 2, 3):
                if i != holder:
                    os.unlink(gate(i, point))
                    gate(i, 'refuse').write_text('')
            info['holder'] = holder
            info['holder_led'] = sorted(g for g, who in c.leader_placement(1).items() if who == holder)
            c.procs[holder].send_signal(signal.SIGSTOP)
            t.join(60)
            assert not t.is_alive(), 'ftruncate() did not return within 60 s'
            info['ftruncate'] = {'errno': call['errno'], 's': call['s']}
            for i in (1, 2, 3):
                if i != holder:
                    gate(i, 'refuse').unlink()
            at, n = (CUT, 65536 if shape == 'big' else 4096) if newer == 'over' else (5 << 20, 65536)
            new = payload('new%d' % run, n)
            info['pwrite'] = timed(lambda: os.pwrite(fd, new, at))
            if not UNSYNCED:
                info['fsync'] = timed(lambda: os.fsync(fd))
            want = bytearray(max(size, at + n))
            want[:size] = body
            want[at:at + n] = new
            released = len(lines(holder, HOOK[point] + ' released'))
            ended = len(lines(holder, r'truncate-end ino=%d ' % ino))
            info['resumed_after_fsync'] = not UNSYNCED
            c.procs[holder].send_signal(signal.SIGCONT)
            release(gate(holder, point))
            until('the held request released', lambda: len(lines(holder, HOOK[point] + ' released')) > released)
            end_line = until('the held request ended', lambda: lines(holder, r'truncate-end ino=%d ' % ino)[ended:])
            info['late_end'] = [x.split('truncate-end ')[1] for x in end_line]
            info['why'] = sorted({x.split('raft-host: ')[1][:60] for x in lines(
                holder, r'truncate refused.*ino=%d\b|truncate not applied ino=%d |truncate abandoned.*ino=%d$' % (ino, ino, ino))})
            if UNSYNCED:
                info['fsync'] = timed(lambda: os.fsync(fd))
            view = Mount(c, 1 + run % 3, 'chk%d' % run)
            try:
                got = (view.path / name).read_bytes()
            finally:
                view.close()
            info['read_bytes'] = len(got)
            info['want_bytes'] = len(want)
            wrong = sum(a != b for a, b in zip(got, want)) + abs(len(got) - len(want))
            info['wrong_bytes'] = wrong
            ok = (info['ftruncate']['errno'] is not None and info['pwrite']['errno'] is None
                  and info['pwrite']['got'] == n and info['fsync']['errno'] is None)
            info['verdict'] = 'LOST' if ok and wrong else 'PASS' if ok else 'OTHER'
            if UNSYNCED:
                cut = body[:CUT] + bytes(at - CUT) + new
                info['newer_read'] = got[at:at + n] == new
                info['file_read'] = 'uncut' if got == bytes(want) else 'cut' if got == cut else 'neither'
                info['verdict'] = ('OTHER' if not ok else 'LOST' if not info['newer_read'] else
                                   'WRONG' if info['file_read'] == 'neither' else 'PASS')
        except (AssertionError, OSError) as x:
            info['verdict'] = 'BROKEN'
            info['error'] = str(x)[:300]
        finally:
            if holder:
                c.procs[holder].send_signal(signal.SIGCONT)
            for i in (1, 2, 3):
                for kind in POINTS + ('refuse',):
                    if gate(i, kind).exists():
                        if kind != 'refuse':
                            try:
                                release(gate(i, kind))
                                continue
                            except (AssertionError, OSError):
                                pass
                        gate(i, kind).unlink()
            os.close(fd)
        results.append(info)
        print('K204-LATE run', json.dumps(info), flush=True)
        if info['verdict'] == 'BROKEN':
            break
    m.close()
finally:
    summary = {'runs': len(results), 'asked': RUNS, 'work': str(work),
               'unsynced': UNSYNCED, 'file_read': {v: sum(r.get('file_read') == v for r in results) for v in ('uncut', 'cut', 'neither')},
               'verdicts': {v: sum(r['verdict'] == v for r in results) for v in ('PASS', 'LOST', 'WRONG', 'OTHER', 'BROKEN')},
               'ftruncate_errno': {}, 'fsync_errno': {}}
    for r in results:
        for key, field in (('ftruncate_errno', 'ftruncate'), ('fsync_errno', 'fsync')):
            e = str(r.get(field, {}).get('errno', 'not-run'))
            summary[key][e] = summary[key].get(e, 0) + 1
    print('K204-LATE summary', json.dumps(summary), flush=True)
    c.stop_all()
