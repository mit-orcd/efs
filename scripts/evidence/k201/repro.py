"""K201: what stat() and read() return after a forced unmount that lost accepted writes.

Usage, on a built tree (make; make tests/faults/efsd): TMPDIR=<dir> python3 scripts/evidence/k201/repro.py <tree> [case ...]
Private members on loopback, one writing mount, one observing mount, one file under test.
  full3 full4 full6  N members at 24 MiB each; sequential write() until refused
  seqfar             as full3, then one pwrite() far past the end
  farfirst           a far block stored and fsynced first, then sequential write() below it until refused
  overwrite          6 MiB stored, the store filled, the 6 MiB overwritten
  slow down          1 GiB quota; every PUT answered after 1 s / one member killed mid-stream
  multi<N>-w<K>[-nocap][-q<MiB>]  K writing mounts at once, one file each, sequential until refused, on N members of
                     <MiB> (24) each, without the writers' cache cap if -nocap; then each is closed and force-unmounted
                     in turn. One variable at a time against full<N>, which is multi<N>-w1.
  late late-timeout  1 GiB quota; the writer runs tests/faults/fullwait-client, which holds chunk 0's flush
                     (EFS_FAULT_U1_HOLD, at most 8 s). Chunks 1-7 are written, then the writer makes no further call.
                     late: the hold is released once a second mount sees the higher chunks' size (or after 6 s).
                     late-timeout: never released, the flush ends BUSY after 8 s. Recorded: what the second mount sees
                     (st_size, whether chunk 0 reads back) while held and for 40 s after; then, still before close(), whether the writer
                     logged an applied report of chunk 0 and how many records it reported after the release. No process
                     is started meanwhile (its exec would flush the writer's descriptor). Without the rule this is only
                     the baseline.
  seq strand stall header twoends backwards  4 GiB quota, nothing fails; what holding records costs a live writer. A second thread
                     calls fsync() every 0.5 s (`fsync`: calls by result, the longest).
                     seq: the control, 1 MiB write()s from 0 for 1 GiB or 90 s. No fsync() thread.
                     strand: as seq for 2 GiB or 120 s, past the 8192 records a mount may owe a REPORT at once.
                     stall: as strand, from tests/faults/fullwait-client with chunk 3's flush held and never
                     released (the fault ends it after 8 s): later chunks land while one stays unstored.
                     header: 100 bytes at offset 0 (a partial block, which stays in the cache), then 1 MiB write()s from
                     1 MiB for up to 1 GiB or 90 s, then a create() of another file. No fsync() thread.
                     twoends: two threads, 1 MiB write()s forward from 0 and from 2 GiB, 1.5 GiB each or 30 s
                     (twoends64: the same with 64 KiB write()s; twoends64-close: with close() of a dup()ed
                     descriptor instead of fsync(), which Linux FUSE does not keep write()s of the file out of).
                     backwards: 128 KiB write()s downwards from 3 GiB for 20 s.
                     Recorded: bytes accepted, write() errors, the longest write(), the writer's report-pressure,
                     report-admission timeout and report-sync-fail lines, st_size on the second mount before close().
One `K201 <case> {json}` line per case: the accepted end; st_size seen by the observer before close(), after close()
and after the unmount; per 128 KiB block below the final size what read() gave on a fresh mount (stored = the bytes
write() accepted; zeros; old = the bytes before the overwrite; hole = never written, zeros). `reached` is false when
the writer unmounted cleanly (nothing was lost) or, for seqfar, when the far write was refused: the case then does not
show its shape. No verdict: it records what the build does.
`held_if_a2` counts the 128 KiB blocks stored above the first accepted block that reads zeros: what rule a2 would have
held back. The writer's last ticket and session lines are recorded too.
K201_RECLAIM=<s> (single-writer cases; `overwrite` also stores a filler file, which is not subtracted): count the
fragment files on all stores just before the unmount, then for <s> seconds from its return, with the members up and
before any further mount. published_files is 3 per published 128 KiB block. Export EFS_GC_DBG=1 to have the members
log what their collector deletes.
K201_PORTS=<first>-<last> keeps every listener in that range (shared test hosts).
The work directories (member and mount logs) stay under TMPDIR.
"""
import errno, json, os, re, signal, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(tree / 'tests'))
import k33_daemons
from k33_daemons import Cluster, Mount, fuse_ok, mgmt, payload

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
MB, BLK = 1 << 20, 1 << 17
FAR = 128 * MB
base = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
base['EFS_FAULT_PACK_MIN_AGE_MS'] = '600000'  # the packer must not free room under the run


def blob(name, off, n):
    """The bytes of file `name` at [off, off+n): one 1 MiB pattern per name and MiB."""
    out = b''
    while n:
        i, at = divmod(off, MB)
        part = payload(f'{name}-{i}', MB)[at:at + n]
        out, off, n = out + part, off + len(part), n - len(part)
    return out


def write_until_refused(fd, name, start, end):
    """Sequential blocking writes; the accepted end and the first errno."""
    off = start
    while off < end:
        try:
            off += os.pwrite(fd, blob(name, off, MB - off % MB), off)
        except OSError as e:
            return off, errno.errorcode.get(e.errno, e.errno)
    return off, 'OK'


def result(fn, *a):
    try:
        fn(*a)
    except OSError as e:
        return errno.errorcode.get(e.errno, e.errno)
    return 'OK'


def unmount(m, ino):
    """The operator's forced unmount: the client drains, gives up what it cannot store, exits."""
    m.closing = True
    t = time.monotonic()
    r = subprocess.run(['fusermount3', '-u', str(m.path)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    rc = m.p.wait(timeout=600)  # only ends a hung run; the product's drain bound is 60 s
    m.log.close()
    m.c.mounts.remove(m)
    text = m.text()
    lost = [int(x) for x in re.findall(rf'force-discard ino={ino} ci=(\d+) ', text)]
    return {'exit': rc, 's': round(time.monotonic() - t, 1), 'lost_ci': sorted(set(lost)),
            'cleaned': re.findall(r'session revoked at unmount: .*?(cleanup_ms=\d+ cleaned=\d+)', text)[-1:],
            'said': sorted(set(re.findall(r'(UNMOUNT DATA LOSS|unmount: ENOSPC|session fenced)', text))),
            'tickets': re.findall(r'put tickets outstanding at unmount: (.*)', text)[-1:],
            'revoke': re.findall(r'session revoked at unmount: (epoch=\d+ touched=\d+ rc=-?\d+)', text)[-1:]}


def size_at(o, name):
    try:
        return os.stat(o.path / name).st_size
    except OSError as e:
        return errno.errorcode.get(e.errno, e.errno)


def look(c, name, written, old=None):
    """Read `name` on a fresh mount. written: [(start, end)] the write() calls accepted."""
    v = Mount(c, 1, f'mnt-v-{name}', env=c.env)
    try:
        st = os.stat(v.path / name)
        got = {'st_size': st.st_size, 'st_blocks': st.st_blocks, 'stored': 0, 'zeros': 0, 'old': 0, 'hole': 0,
               'other': 0, 'short': 0, 'errno': {}, 'first_zeros': None, 'held_if_a2': 0}
        fd = os.open(v.path / name, os.O_RDONLY)
        for off in range(0, st.st_size, BLK):
            n = min(BLK, st.st_size - off)
            try:
                b = os.pread(fd, n, off)
            except OSError as e:
                k = errno.errorcode.get(e.errno, str(e.errno))
                got['errno'][k] = got['errno'].get(k, 0) + 1
                continue
            mine = any(a <= off and off + n <= z for a, z in written)
            if len(b) != n:
                got['short'] += 1
            elif mine and b == blob(name, off, n):
                got['stored'] += 1
                got['held_if_a2'] += got['first_zeros'] is not None
            elif old and b == blob(old, off, n):
                got['old'] += 1
            elif not any(b):
                got['zeros' if mine else 'hole'] += 1
                if mine and got['first_zeros'] is None:
                    got['first_zeros'] = off
            else:
                got['other'] += 1
        os.close(fd)
        return got
    finally:
        v.close()


def cluster(work, case, nodes, env, quota):
    ids = list(range(1, nodes + 1))
    c = Cluster(work, case, ids, env)

    # tests/test_b_geometry.py's idiom: form three, then add one at a time.
    def formed(i, n):
        c.wait_log(i, rf'raft-host: (formed: {n} members|up raft_id=\d+ n={n} formed|'
                      rf'membership revision \d+: {n} members)', timeout=90, run=False)

    try:
        for i in ids:
            c.start(i, join=None if i == 1 else 1, quota=quota)
            if i >= 3:
                for k in range(1, i + 1):
                    formed(k, i)
        c.wait_members(ids, nodes, timeout=120)
        end = time.monotonic() + 60
        while mgmt(c.env, 'raft-getattr', c.ep(1), '1')[0] != 0:  # members agree before metadata serves
            assert time.monotonic() < end, 'node 1 serves no metadata'
            time.sleep(0.3)
    except BaseException:
        c.stop_all()
        raise
    return c


def capped(env):
    return dict(env, EFS_DCACHE_HARD_BYTES=str(32 * MB), EFS_DCACHE_DRAIN_BYTES=str(32 * MB),
                EFS_DCACHE_BYTES=str(4 * MB))


def multi(case):
    m = re.fullmatch(r'multi(\d)-w(\d)(-nocap)?(?:-q(\d+))?', case)
    nodes, writers, nocap, q = int(m[1]), int(m[2]), bool(m[3]), int(m[4] or 24)
    work = Path(tempfile.mkdtemp(prefix=f'efs-k201-{case}-', dir=os.environ.get('TMPDIR')))
    out = {'quota': f'{q}M', 'members': nodes, 'writers': writers, 'cache_cap': not nocap, 'work': str(work), 'files': {}}
    c = None
    try:
        c = cluster(work, case, nodes, dict(base), f'{q}M')
        mounts = [Mount(c, 1, f'mnt-w{i}', env=c.env if nocap else capped(c.env)) for i in range(writers)]
        o = Mount(c, 1, 'mnt-o', env=c.env)
        fds, inos, ends = [], [], [None] * writers
        for i, w in enumerate(mounts):
            fds.append(os.open(w.path / f'f{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
            inos.append(os.fstat(fds[i]).st_ino)

        def stream(i):
            ends[i] = write_until_refused(fds[i], f'f{i}', 0, 32 * q * MB)

        ts = [threading.Thread(target=stream, args=(i,)) for i in range(writers)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        for i, w in enumerate(mounts):
            f = out['files'][f'f{i}'] = {'accepted_end': ends[i][0], 'write': ends[i][1],
                                         'size_before_close': size_at(o, f'f{i}')}
            f['close'] = result(os.close, fds[i])
            f['size_after_close'] = size_at(o, f'f{i}')
        for i, w in enumerate(mounts):
            out['files'][f'f{i}']['unmount'] = unmount(w, inos[i])
        o.close()
        for i in range(writers):
            f = out['files'][f'f{i}']
            f['after'] = look(c, f'f{i}', [(0, ends[i][0])])
            lost = f['unmount']['lost_ci']
            f['unmount']['lost_ci'] = {'n': len(lost), 'first': lost[:1], 'last': lost[-1:],
                                       'below_size': sum(1 for ci in lost if ci * BLK < f['after']['st_size'])}
    finally:
        print('K201', case, json.dumps(out), flush=True)
        if c:
            c.stop_all()


def fragment_files(c, ids):
    return sum(k33_daemons.fragments(str(c.dir / f'n{i}')) for i in ids)


def reclaim(c, ids):
    """Fragment files on all stores, each change for K201_RECLAIM seconds from the unmount's return."""
    series, t0 = [], time.monotonic()
    while True:
        n, t = fragment_files(c, ids), round(time.monotonic() - t0, 1)
        if not series or series[-1][1] != n:
            series.append([t, n])
        if t >= float(os.environ['K201_RECLAIM']):
            return {'files_by_s': series, 'watched_s': t}
        time.sleep(1)  # observation period only: nothing is ordered by it


def late(case):
    work = Path(tempfile.mkdtemp(prefix=f'efs-k201-{case}-', dir=os.environ.get('TMPDIR')))
    hold, fifo = work / 'hold', work / 'release'
    os.mkfifo(fifo)
    release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
    out = {'work': str(work)}
    c = None
    try:
        c = cluster(work, case, 3, dict(base), '1G')
        plain, k33_daemons.FUSE = k33_daemons.FUSE, tree / 'tests/faults/fullwait-client'
        try:
            w = Mount(c, 1, 'mnt-w', env=dict(c.env, EFS_FAULT_U1_HOLD=str(hold), EFS_DCACHE_TRACE='1'))
        finally:
            k33_daemons.FUSE = plain
        o = Mount(c, 1, 'mnt-o', env=c.env)
        fd = os.open(w.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        ino = os.fstat(fd).st_ino
        hold.write_text(f'detached 0 {fifo}\n')
        assert os.pwrite(fd, blob('f', 0, BLK), 0) == BLK
        t0 = time.monotonic()
        while not Path(f'{fifo}.ready').exists():
            assert time.monotonic() < t0 + 8, 'chunk 0 was never held'
            time.sleep(0.05)
        t0 = time.monotonic()
        for ci in range(1, 8):
            assert os.pwrite(fd, blob('f', ci * BLK, BLK), ci * BLK) == BLK

        def seen():
            size = size_at(o, 'f')
            got = None
            if isinstance(size, int) and size:
                r = os.open(o.path / 'f', os.O_RDONLY)
                try:
                    b = os.pread(r, BLK, 0)
                finally:
                    os.close(r)
                got = 'stored' if b == blob('f', 0, BLK) else 'zeros' if not any(b) else f'other({len(b)})'
            return size, got

        timeline = []

        def watch(until, stop):
            while True:
                now = seen()
                if not timeline or timeline[-1][1:] != list(now):
                    timeline.append([round(time.monotonic() - t0, 2), *now])
                if stop(now) or time.monotonic() >= until:
                    return
                time.sleep(0.2)  # observation period only: nothing is ordered by it

        if case == 'late':
            watch(t0 + 6, lambda n: n[0] == 8 * BLK)
            out['released_at'] = round(time.monotonic() - t0, 2)
            os.write(release, b'R')
        watch(t0 + 48, lambda n: n == (8 * BLK, 'stored'))
        out['timeline'] = timeline
        log = w.text()
        out['held'] = re.findall(r'u1-(held|released) phase=detached[^\n]*', log)
        out['reports_ci0'] = re.findall(rf'report ino={ino} ci=0 [^\n]*', log)[:5]
        out['reports_higher'] = len(re.findall(rf'report ino={ino} ci=[1-7] [^\n]*rc=0', log))
        out['ci0_applied_before_close'] = bool(re.search(rf'report ino={ino} ci=0 [^\n]*rc=0', log))
        # No process is started while fd is open: a child's exec closes its copy, which flushes fd (a REPORT).
        out['reports_after_release'] = len(re.findall(rf'report ino={ino} ci=\d [^\n]*rc=0',
                                                      log.partition('u1-released phase=detached')[2]))
        out['close'] = result(os.close, fd)
        out['after_close'] = seen()
        o.close()
        w.close()
    finally:
        os.close(release)
        print('K201', case, json.dumps(out), flush=True)
        if c:
            c.stop_all()


def pattern(case):
    work = Path(tempfile.mkdtemp(prefix=f'efs-k201-{case}-', dir=os.environ.get('TMPDIR')))
    out = {'work': str(work)}
    c = None
    try:
        c = cluster(work, case, 3, dict(base), '4G')
        writer_env, plain = c.env, k33_daemons.FUSE
        if case == 'stall':  # chunk 3's flush is held and never released: the fault ends it after 8 s
            hold, fifo = work / 'hold', work / 'release'
            os.mkfifo(fifo)
            release = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)  # keeps the fifo open; nothing is written
            hold.write_text(f'detached 3 {fifo}\n')
            k33_daemons.FUSE, writer_env = tree / 'tests/faults/fullwait-client', dict(c.env, EFS_FAULT_U1_HOLD=str(hold))
        try:
            w = Mount(c, 1, 'mnt-w', env=writer_env)
        finally:
            k33_daemons.FUSE = plain
        o = Mount(c, 1, 'mnt-o', env=c.env)
        fd = os.open(w.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        stats, done, syncs, landed = [], threading.Event(), [], []

        def writes(offsets, n, seconds):
            got = {'bytes': 0, 'error': None, 'longest_s': 0.0}
            body, end = payload('p', n), time.monotonic() + seconds
            for off in offsets:
                t = time.monotonic()
                if t >= end:
                    break
                try:
                    took = os.pwrite(fd, body, off)
                except OSError as e:
                    got['error'] = errno.errorcode.get(e.errno, e.errno)
                    took = 0
                got['longest_s'] = max(got['longest_s'], round(time.monotonic() - t, 2))
                got['bytes'] += took
                landed.append(time.monotonic())
                if got['error']:
                    break
            got['seconds'] = round(time.monotonic() - end + seconds, 2)
            stats.append(got)

        def syncing():
            flush = (lambda: os.close(os.dup(fd))) if case == 'twoends64-close' else lambda: os.fsync(fd)
            while not done.wait(0.5):  # the application's own fsync() or close() cadence; nothing is ordered by it
                t = time.monotonic()
                rc = result(flush)
                syncs.append((rc, time.monotonic() - t, t))

        if case == 'seq':
            ts = [threading.Thread(target=writes, args=(range(0, 1024 * MB, MB), MB, 90))]
        elif case in ('strand', 'stall'):  # past the 8192 records a mount may owe a REPORT at once
            ts = [threading.Thread(target=writes, args=(range(0, 2048 * MB, MB), MB, 120))]
        elif case == 'header':
            assert os.pwrite(fd, payload('h', 100), 0) == 100
            ts = [threading.Thread(target=writes, args=(range(MB, 1025 * MB, MB), MB, 90))]
        elif case.startswith('twoends'):  # 64 KiB: single-chunk write()s, which no unit gate holds up
            n = MB if case == 'twoends' else BLK // 2
            ts = [threading.Thread(target=writes, args=(range(a, a + 1536 * MB, n), n, 30)) for a in (0, 2048 * MB)]
        else:
            assert case == 'backwards', case
            ts = [threading.Thread(target=writes, args=(range(3072 * MB - BLK, -1, -BLK), BLK, 20))]
        s = None if case in ('seq', 'strand', 'stall', 'header') else threading.Thread(target=syncing)
        for t in ts + ([s] if s else []):
            t.start()
        for t in ts:
            t.join()
        done.set()
        if s:
            s.join()
        out['writes'] = stats
        if case == 'header':
            t = time.monotonic()
            out['create'] = [result(lambda: os.close(os.open(w.path / 'g', os.O_WRONLY | os.O_CREAT, 0o644))),
                             round(time.monotonic() - t, 2)]
        out['fsync'] = {'n': len(syncs), 'by_result': {r: sum(1 for x, _, _ in syncs if x == r) for r, _, _ in syncs},
                        'longest_s': round(max((d for _, d, _ in syncs), default=0), 2),
                        # write()s that returned while one of these calls was out: 0 means the kernel held them back
                        'writes_returned_inside': sum(1 for _, d, t in syncs for w in landed if t + 0.01 < w < t + d - 0.01),
                        'seconds_inside': round(sum(d for _, d, _ in syncs), 2)}
        out['size_before_close'] = size_at(o, 'f')
        t = time.monotonic()
        out['close'] = [result(os.close, fd), round(time.monotonic() - t, 2)]
        out['size_after_close'] = size_at(o, 'f')
        log = w.text()
        peaks = [int(x) for x in re.findall(r'report-pressure records=(\d+)', log)]
        out['log'] = {'report_pressure_lines': len(peaks), 'peak_records': max(peaks, default=0),
                      'admission_timeouts': len(re.findall(r'report-admission timeout', log)),
                      'held': re.findall(r'(u1-(?:held|released))[^\n]*? ci=3\b', log),
                      'sync_fail': sorted(set(re.findall(r'report-sync-fail .*?(stage=\S+) .*?(rc=-?\d+)', log)))}
    finally:
        print('K201', case, json.dumps(out), flush=True)
        if c:
            c.stop_all()


def run(case):
    work = Path(tempfile.mkdtemp(prefix=f'efs-k201-{case}-', dir=os.environ.get('TMPDIR')))
    fault = work / 'slow-put'
    env = dict(base, EFS_FAULT_DEST_FILE=str(fault))
    mount_env = dict(env, EFS_DCACHE_HARD_BYTES=str(32 * MB), EFS_DCACHE_DRAIN_BYTES=str(32 * MB),
                     EFS_DCACHE_BYTES=str(4 * MB))
    quota = '1G' if case in ('slow', 'down') else '24M'
    nodes = {'full4': 4, 'full6': 6}.get(case, 3)
    ids = list(range(1, nodes + 1))
    c = Cluster(work, case, ids, env)
    out = {'quota': quota, 'members': nodes, 'work': str(work)}
    try:
        # tests/test_b_geometry.py's idiom: form three, then add one at a time.
        def formed(i, n):
            c.wait_log(i, rf'raft-host: (formed: {n} members|up raft_id=\d+ n={n} formed|'
                          rf'membership revision \d+: {n} members)', timeout=90, run=False)

        for i in ids:
            c.start(i, join=None if i == 1 else 1, quota=quota)
            if i >= 3:
                for k in range(1, i + 1):
                    formed(k, i)
        c.wait_members(ids, nodes, timeout=120)
        end = time.monotonic() + 60
        while mgmt(c.env, 'raft-getattr', c.ep(1), '1')[0] != 0:  # members agree before metadata serves
            assert time.monotonic() < end, 'node 1 serves no metadata'
            time.sleep(0.3)
        m = Mount(c, 1, 'mnt-w', env=mount_env)
        o = Mount(c, 1, 'mnt-o', env=c.env)
        fd = os.open(m.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        written, old = [], None
        ino = os.fstat(fd).st_ino
        if case.startswith('full'):
            end, out['write'] = write_until_refused(fd, 'f', 0, 192 * MB)
        elif case == 'seqfar':
            end, out['write'] = write_until_refused(fd, 'f', 0, 96 * MB)
            out['far_write'] = result(os.pwrite, fd, blob('f', FAR, MB), FAR)
            if out['far_write'] == 'OK':
                written.append((FAR, FAR + MB))
        elif case == 'farfirst':
            # A far block stored first, then sequential writes below it until the store refuses.
            assert os.pwrite(fd, blob('f', FAR, MB), FAR) == MB
            os.fsync(fd)
            written.append((FAR, FAR + MB))
            end, out['write'] = write_until_refused(fd, 'f', 0, 96 * MB)
        elif case == 'overwrite':
            old = 'old'
            for i in range(6):
                assert os.pwrite(fd, blob(old, i * MB, MB), i * MB) == MB
            os.fsync(fd)
            filler = Mount(c, 1, 'mnt-f', env=mount_env)  # its refused chunks must not sit in the writer's cache
            other = os.open(filler.path / 'fill', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
            for i in range(96):
                if result(os.pwrite, other, blob('fill', i * MB, MB), i * MB) != 'OK' or result(os.fsync, other) != 'OK':
                    break
            result(os.close, other)
            out['filler_unmount'] = unmount(filler, 0)['exit']
            end, out['write'] = write_until_refused(fd, 'f', 0, 6 * MB)
        elif case == 'slow':
            fault.write_text('slow:1000 put\n')
            end, out['write'] = write_until_refused(fd, 'f', 0, 48 * MB)
        else:
            assert case == 'down', case  # one member is killed in the middle of the stream
            end, out['write'] = write_until_refused(fd, 'f', 0, 24 * MB)
            c.expect_exit(3)
            c.stop(3, signal.SIGKILL)
            if out['write'] == 'OK':
                end, out['write'] = write_until_refused(fd, 'f', end, 96 * MB)
        written.append((0, end))
        out['sequential_end'] = end
        out['accepted_end'] = max(z for _, z in written)
        out['size_before_close'] = size_at(o, 'f')
        out['close'] = result(os.close, fd)  # recorded, the "application" ignores it
        out['size_after_close'] = size_at(o, 'f')
        before = fragment_files(c, ids) if os.environ.get('K201_RECLAIM') else None
        out['unmount'] = unmount(m, ino)
        out['reached'] = out['unmount']['exit'] != 0 and out.get('far_write', 'OK') == 'OK'
        if os.environ.get('K201_RECLAIM'):
            out['reclaim'] = dict(reclaim(c, ids), files_before_unmount=before)
        if case == 'down':
            c.start(3, quota=quota)
            c.wait_members([1, 2, 3], 3)
        o.close()
        out['after'] = look(c, 'f', written, old)
        if 'reclaim' in out:
            out['reclaim']['published_files'] = 3 * (out['after']['st_blocks'] * 512 // BLK)
        lost = out['unmount']['lost_ci']
        out['unmount']['lost_ci'] = {'n': len(lost), 'first': lost[:1], 'last': lost[-1:],
                                     'below_size': sum(1 for ci in lost if ci * BLK < out['after']['st_size'])}
    finally:
        print('K201', case, json.dumps(out), flush=True)
        c.stop_all()


CASES = ['full3', 'full4', 'full6', 'seqfar', 'farfirst', 'overwrite', 'slow', 'down']
PATTERNS = ['seq', 'strand', 'stall', 'header', 'twoends', 'twoends64', 'twoends64-close', 'backwards']
assert all(a in CASES + PATTERNS + ['late', 'late-timeout'] or re.fullmatch(r'multi\d-w\d(-nocap)?(-q\d+)?', a) for a in sys.argv[2:]), CASES
for name in sys.argv[2:] or CASES:
    try:
        (multi if name.startswith('multi') else late if name.startswith('late') else pattern if name in PATTERNS else run)(name)
    except Exception as e:  # one broken case must not hide the others
        print('K201', name, 'HARNESS-ERROR', repr(e)[:1500], flush=True)
