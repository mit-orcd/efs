#!/usr/bin/env python3
"""K211 limit (a): how long an O_APPEND write() waits beside mounts that keep flushing multi-chunk pwrite()s past the end.

Run from the root of a built tree (efsd efs-fuse efs-mgmt; no fault build, no patch):
  limit_a.py SECS MODE PAUSE
MODE  none    the appender alone (control)
      sync    mount A: 512 KiB pwrite() past the end + fsync(), back to back
      big     mount A: the same with 2 MiB
      stream  mount A: 512 KiB pwrite()s past the end back to back, no fsync() until the end (writeback flushes)
      two     mounts A and C each as `sync`, on one file
      four    the same with two such writer threads on each of A and C
K204_LEADERS=M0,M2 places the leaders of metadata groups 0 and 2 before the mounts.
PAUSE seconds mount B waits between two appends (0: back to back; off: no appender, the publishers' control).
      Each append is a 64-byte write() + fsync().
Three servers on loopback. A's k-th block (from 1) is at 256 KiB + k * 4 * its length, so appends never overlap one.
Prints one RESULT line (on a build patched by report_ids_hooks.py with the "aborted" answers per REPORT). Exit 0 unless the run itself broke or bytes whose fsync() returned 0 are wrong.
"""
import collections, itertools, os, re, sys, tempfile, threading, time, traceback
from pathlib import Path
sys.path.insert(0, str(Path.cwd() / 'tests'))
import k33_daemons  # noqa: E402
from k33_daemons import Cluster, Mount, SLOW, place_leaders  # noqa: E402
k33_daemons.EFSD = Path.cwd() / 'efsd'  # the normal build, not the fault build

KIB = 1024
BASE = 256 * KIB
secs, mode, pause = int(sys.argv[1]), sys.argv[2], None if sys.argv[3] == 'off' else float(sys.argv[3])
size = 2048 * KIB if mode == 'big' else 512 * KIB
publishers = {'none': 0, 'two': 2, 'four': 4}.get(mode, 1)
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-k211a-', dir=os.environ.get('TMPDIR')))


def block(k):
    return bytes([65 + k % 26]) * size


def timed(fn):
    t = time.monotonic()
    try:
        fn()
        err = 0
    except OSError as e:
        err = e.errno
    return err, time.monotonic() - t


def spread(values):
    if not values:
        return 'none'
    v = sorted(values)
    return '/'.join(f'{v[min(len(v) - 1, int(q * len(v)))] * 1000:.0f}' for q in (0.5, 0.99, 1)) + ' ms'


def reopen(fd, path, flags):
    try:
        os.close(fd)
    except OSError:
        pass
    time.sleep(0.05)
    return os.open(path, flags)


c, mounts = None, []
try:
    c = Cluster(work, 'c', [1, 2, 3], env)
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='20G')
    for i in (1, 2, 3):
        c.wait_log(i, r'formed: 3 members', timeout=60)
    if os.environ.get('K204_LEADERS'):  # "M0,M2": member M0 leads metadata group 0, M2 group 2
        for g, to in zip((0, 2), map(int, os.environ['K204_LEADERS'].split(','))):
            place_leaders(c, to, groups=(g,))
    a, b, other = mounts = [Mount(c, i, f'mnt{i}', env=env) for i in (1, 2, 3)]
    (a.path / 'f').write_bytes(b'o' * BASE)
    stop = threading.Event()
    counter = itertools.count(1)  # from 1: block 0 would cover the appender's first records
    pub = {'fsync': collections.Counter(), 'pwrite': collections.Counter(), 'lat': [], 'good': set()}
    app = {'write': collections.Counter(), 'fsync': collections.Counter(), 'wlat': [], 'slat': [], 'good': [], 'gap': 0.0}

    def publisher(m):
        fd = os.open(m.path / 'f', os.O_WRONLY)
        unsynced = []
        while not stop.is_set():
            k = next(counter)
            data = block(k)

            def put(k=k, data=data):
                assert os.pwrite(fd, data, BASE + k * 4 * size) == size
            err, _ = timed(put)
            pub['pwrite'][err] += 1
            if not err:
                unsynced.append(k)
            if mode == 'stream' and not err:
                continue
            if not err:
                err, d = timed(lambda: os.fsync(fd))
                pub['fsync'][err] += 1
                pub['lat'].append(d)
                if not err:
                    pub['good'].update(unsynced)
            unsynced = []
            if err:
                fd = reopen(fd, m.path / 'f', os.O_WRONLY)
        err, d = timed(lambda: os.fsync(fd))
        pub['fsync'][err] += 1
        pub['lat'].append(d)
        if not err:
            pub['good'].update(unsynced)
        try:
            os.close(fd)
        except OSError:
            pass

    def appender():
        fd = os.open(b.path / 'f', os.O_WRONLY | os.O_APPEND)
        last = time.monotonic()
        for i in itertools.count():
            if stop.is_set():
                break
            rec = f'<{i:08d}>'.encode().ljust(64, b'.')

            def put(rec=rec):
                assert os.write(fd, rec) == len(rec)
            err, d = timed(put)
            app['write'][err] += 1
            app['wlat'].append(d)
            if not err:
                err, d = timed(lambda: os.fsync(fd))
                app['fsync'][err] += 1
                app['slat'].append(d)
            if err:
                fd = reopen(fd, b.path / 'f', os.O_WRONLY | os.O_APPEND)
            else:
                app['good'].append(i)
                app['gap'] = max(app['gap'], time.monotonic() - last - pause)
                last = time.monotonic()
            stop.wait(pause)
        app['gap'] = max(app['gap'], time.monotonic() - last - pause)
        try:
            os.close(fd)
        except OSError:
            pass

    threads = [threading.Thread(target=publisher, args=(m,), daemon=True) for m in (a, other, a, other)[:publishers]]
    if pause is not None:
        threads.append(threading.Thread(target=appender, daemon=True))
    for t in threads:
        t.start()
    time.sleep(secs)
    stop.set()
    for t in threads:
        t.join(90 * SLOW)
    stuck = sum(t.is_alive() for t in threads)
    assert not stuck, f'{stuck} threads did not return'
    got = Mount(c, 2, 'mnt-read', env=env)
    mounts.append(got)
    data = (got.path / 'f').read_bytes()
    seen = collections.Counter(int(x) for x in re.findall(rb'<(\d{8})>', data))
    lost = [(i, seen[i]) for i in app['good'] if seen[i] != 1]
    wrong = sum(data[BASE + k * 4 * size:BASE + k * 4 * size + size] != block(k) for k in pub['good'])
    fails = [len(re.findall(r'report-no-progress|report-sync-fail', m.text())) for m in mounts[:3]]

    aborted = [x for i in (1, 2, 3) for x in re.findall(r'report-receipt (\S+) ino=\d+ .* rc=-35 ', c.log(i))]

    per_report = 'not logged (build without report_ids_hooks.py)'
    if b'k211-report-ids' in (Path.cwd() / 'efs-fuse').read_bytes():
        seen_n = [[int(x) for x in re.findall(r'k211-report-ids n=(\d+)', m.text())] for m in mounts[:3]]
        per_report = (f'A/B/C REPORTs with one or more {[n.count(1) for n in seen_n]}, answers '
                      f'{[len(n) for n in seen_n]}, most in one REPORT {[max(n, default=0) for n in seen_n]}')

    def calls(counter):
        return ' '.join(f'{"ok" if not e else "errno " + str(e)}:{n}' for e, n in sorted(counter.items())) or 'none'
    print(f'RESULT {mode} pause={pause} {secs} s | B write() {calls(app["write"])}, p50/p99/max {spread(app["wlat"])}; '
          f'B fsync() {calls(app["fsync"])}, {spread(app["slat"])}; longest B span without a durable append '
          f'{app["gap"]:.1f} s | publisher pwrite() {calls(pub["pwrite"])}; fsync() {calls(pub["fsync"])}, '
          f'{spread(pub["lat"])} | records durable {len(app["good"])}, missing or doubled {len(lost)} {lost[:5]}; blocks durable '
          f'{len(pub["good"])}, wrong {wrong} | mount flush-failure lines A/B/C {fails} | aborted ids '
          f'{len(set(aborted))} | aborted per REPORT: {per_report}', flush=True)
    assert not lost and not wrong
except BaseException:
    traceback.print_exc()
    for m in mounts:
        m.closing = True
        m.p.kill()
    raise
finally:
    for m in mounts:
        m.closing = True
        m.close()
    if c:
        c.stop_all()
