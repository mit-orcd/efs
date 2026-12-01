#!/usr/bin/env python3
"""K224: what the table lock held by a whole-set REPORT snapshot, and by the two new locked readers, costs a mount.

  stall.py patch <copy of a tree>            measurement build: one stderr line per whole-set snapshot span (its hold,
                                             CLOCK_MONOTONIC ns) and one with the first span's record counts. While the
                                             file named by K224_HOLD_FILE exists the flush pool drops every kick; the
                                             first kick after it is gone asks for a whole-set REPORT. (Closed files
                                             are otherwise published one by one and no whole-set REPORT runs.)
  stall.py stall <tree> <out> <files> <rounds>
        one mount; two reader processes loop O_DIRECT pread() on a clean file (128 KiB aligned: the zero-copy path;
        4 KiB: the copying path) for K224_QUIET s alone, then while <rounds> times 16 threads create <files> files with
        one 256 KiB (2-chunk) write() each, with the kicks held, and keep them open (close() publishes a file by itself); K224_SETTLE
        s later the hold goes, one more small file asks for the whole-set REPORT, and the round ends, closing the files, when no
        snapshot span has been logged for K224_SETTLE s
  stall.py contend <tree> <out> <seconds>    16 processes stat() the mount's root; then 16 truncate() one file each
EFS_EVIDENCE_PORTS=lo-hi is required. Three loopback TCP members. Linux, FUSE. result.json and logs in <out>.
"""
import json, mmap, os, re, resource, subprocess, sys, threading, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'two-restart'))
import window as w  # noqa: E402  cluster() and finish()

SLOW_US = 1000


def patch(tree):
    p = tree / 'src/client/write.c'
    s = p.read_text()
    for verb in ('lock', 'unlock'):
        head = 'static void report_snapshot_%s(efs_ino_t ino)\n{' % verb
        assert s.count(head) == 1, head
        if verb == 'lock':
            body = ('    report_snapshot_lock_(ino);\n    if (!ino) k224_t0 = k224_ns();\n')
        else:
            body = ('    uint64_t t1 = ino ? 0 : k224_ns();\n    report_snapshot_unlock_(ino);\n'
                    '    if (!ino) fprintf(stderr, "k224-hold t0=%llu t1=%llu\\n", (unsigned long long)k224_t0,\n'
                    '                      (unsigned long long)t1);\n')
        pre = 'static void report_snapshot_%s_(efs_ino_t ino);\n' % verb
        if verb == 'lock':
            pre = ('static __thread uint64_t k224_t0;\nstatic uint64_t k224_ns(void)\n{\n    struct timespec ts;\n'
                   '    clock_gettime(CLOCK_MONOTONIC, &ts);\n'
                   '    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;\n}\n') + pre
        s = s.replace(head, '%sstatic void report_snapshot_%s(efs_ino_t ino)\n{\n%s}\n\n'
                            'static void report_snapshot_%s_(efs_ino_t ino)\n{' % (pre, verb, body, verb))
    head = 'static void meta_flush_queue(efs_ino_t ino, unsigned delay_ms)\n{\n'
    assert s.count(head) == 1
    s = s.replace(head, head + '    static int held;\n    const char *h = getenv("K224_HOLD_FILE");\n'
                  '    if (h && !access(h, F_OK)) {\n        __atomic_store_n(&held, 1, __ATOMIC_SEQ_CST);\n        return;\n    }\n'
                  '    if (ino && __atomic_exchange_n(&held, 0, __ATOMIC_SEQ_CST))\n        ino = 0;\n')
    tail = '    report_snapshot_unlock(only_ino);\n\n    /* Repair chunk-rec'
    assert s.count(tail) == 1
    s = s.replace(tail, '    if (!only_ino) fprintf(stderr, "k224-snap chunks=%u inos=%u\\n", cn, in);\n' + tail)
    p.write_text(s)


def reader(path, bs, stop, out):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECT)
    size, buf = os.fstat(fd).st_size, mmap.mmap(-1, bs)
    n, i, slow, worst = 0, 0, [], 0
    while True:
        t0 = time.monotonic_ns()
        assert os.preadv(fd, [buf], i * bs) == bs
        t1 = time.monotonic_ns()
        n, i = n + 1, (i + 1) % (size // bs)
        us = (t1 - t0) // 1000
        worst = max(worst, us)
        if us >= SLOW_US:
            slow.append((t0, t1))
        if not n % 64 and os.path.exists(stop):
            break
    Path(out).write_text(json.dumps({'reads': n, 'max_us': worst, 'slow': slow}))


def spin(call, path, seconds):
    end, n, worst, i = time.monotonic() + float(seconds), 0, 0, 0
    while time.monotonic() < end:
        t0 = time.monotonic_ns()
        if call == 'stat':
            os.stat(path)
        else:
            i += 1
            os.truncate(path, (i % 7) * 512)
        worst, n = max(worst, (time.monotonic_ns() - t0) // 1000), n + 1
    print(json.dumps({'n': n, 'max_us': worst}))


def child(*args):
    return subprocess.Popen([sys.executable, __file__, *map(str, args)], stdout=subprocess.PIPE, text=True)


def mounted(tree, out, extra=()):
    assert 'EFS_EVIDENCE_PORTS' in os.environ
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons as k
    k.EFSD, k.FUSE = tree / 'efsd', tree / 'efs-fuse'
    assert k.fuse_ok(), 'FUSE unavailable'
    out.mkdir(parents=True)
    env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    env.update(extra)
    work, c = w.cluster(k, tree, env, '16G')
    return k, work, c


def readers_for(a, out, name, body):
    stop = out / ('stop-' + name)
    ps = {bs: child('reader', a.path / 'clean', bs, stop, out / ('%s-%d.json' % (name, bs))) for bs in (131072, 4096)}
    try:
        body()
    finally:
        stop.touch()
        for p in ps.values():
            assert p.wait(120) == 0
    return {bs: json.loads((out / ('%s-%d.json' % (name, bs))).read_text()) for bs in ps}


def stall(tree, out, files, rounds):
    hold = out / 'hold'
    # room for every body: at the default 128 and 256 MiB the cache publishes files by itself while they are written
    k, work, c = mounted(tree, out, {'K224_HOLD_FILE': str(hold), 'EFS_DCACHE_BYTES': str(2 << 30),
                                  'EFS_DCACHE_HARD_BYTES': str(3 << 30)})
    quiet, settle = float(os.environ.get('K224_QUIET', '10')), float(os.environ.get('K224_SETTLE', '5'))
    res = {'files': files, 'rounds': rounds, 'write_seconds': []}
    try:
        a = k.Mount(c, 1, 'mnta')
        with open(a.path / 'clean', 'wb') as f:
            f.write(os.urandom(8 << 20))
            f.flush()
            os.fsync(f.fileno())
        (a.path / 'clean').read_bytes()
        time.sleep(settle)
        res['quiet'] = readers_for(a, out, 'quiet', lambda: time.sleep(quiet))
        before = len(a.logp.read_text(errors='replace'))
        data = os.urandom(256 << 10)  # 2 chunks: 1,300 files stay under the 8192-record REPORT limit
        hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
        resource.setrlimit(resource.RLIMIT_NOFILE, (hard, hard))

        def storm():
            for r in range(rounds):
                d = a.path / ('d%03d' % r)
                d.mkdir()

                held = []

                def make(t):
                    for j in range(t, files, 16):
                        fd = os.open(d / ('f%05d' % j), os.O_WRONLY | os.O_CREAT, 0o644)
                        assert os.write(fd, data) == len(data)
                        held.append(fd)
                hold.touch()
                began = time.monotonic()
                ts = [threading.Thread(target=make, args=(t,)) for t in range(16)]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join()
                res['write_seconds'].append(round(time.monotonic() - began, 2))
                time.sleep(settle)  # the PUTs land: only a stored chunk gives a record
                seen = a.logp.stat().st_size
                hold.unlink()
                (d / 'ask').write_bytes(b'x')
                end, last, moved = time.monotonic() + 120, seen, time.monotonic()
                while time.monotonic() < end and time.monotonic() - moved < settle:
                    time.sleep(0.2)
                    with open(a.logp, 'rb') as log:
                        log.seek(last)
                        new = log.read()
                    last += len(new)
                    if b'k224-hold' in new:
                        moved = time.monotonic()
                for fd in held:
                    os.close(fd)
                assert len(held) == files
                for j in range(files):
                    os.unlink(d / ('f%05d' % j))
        res['storm'] = readers_for(a, out, 'storm', storm)
        text = a.logp.read_text(errors='replace')[before:]
    finally:
        w.finish(c, work, out)
    holds = [(int(x), int(y)) for x, y in re.findall(r'k224-hold t0=(\d+) t1=(\d+)', text)]
    snaps = [(int(x), int(y)) for x, y in re.findall(r'k224-snap chunks=(\d+) inos=(\d+)', text)]
    us = sorted((y - x) // 1000 for x, y in holds)
    res['whole_set'] = {'spans': len(us), 'hold_us_median': us[len(us) // 2] if us else None,
                        'hold_us_max': us[-1] if us else None, 'hold_us': us, 'snapshots': len(snaps),
                        'chunks_max': max((x for x, _ in snaps), default=0),
                        'inos_max': max((y for _, y in snaps), default=0),
                        'report_failed': len(re.findall(r'report-sync-fail|report-loop ', text))}
    for bs, r in res['storm'].items():
        hit = [(t1 - t0) // 1000 for t0, t1 in r['slow'] if any(x < t1 and t0 < y for x, y in holds)]
        r.update(slow_reads=len(r.pop('slow')), overlapping_slow=len(hit), overlapping_max_us=max(hit, default=0))
    for r in res['quiet'].values():
        r['slow_reads'] = len(r.pop('slow'))
    (out / 'result.json').write_text(json.dumps(res, indent=1))
    print('RESULT', json.dumps(res), flush=True)


def contend(tree, out, seconds):
    k, work, c = mounted(tree, out)
    res = {}
    try:
        a = k.Mount(c, 1, 'mnta')
        for i in range(16):
            (a.path / ('t%02d' % i)).write_bytes(b'x' * 4096)
        for call in ('stat', 'truncate'):
            ps = [child('spin', call, a.path if call == 'stat' else a.path / ('t%02d' % i), seconds) for i in range(16)]
            got = [json.loads(p.communicate(timeout=float(seconds) + 120)[0]) for p in ps]
            res[call] = {'per_s': round(sum(x['n'] for x in got) / float(seconds)),
                         'max_us': max(x['max_us'] for x in got)}
    finally:
        w.finish(c, work, out)
    (out / 'result.json').write_text(json.dumps(res, indent=1))
    print('RESULT', json.dumps(res), flush=True)


if __name__ == '__main__':
    mode, args = sys.argv[1], sys.argv[2:]
    if mode == 'patch':
        patch(Path(args[0]).resolve())
    elif mode == 'reader':
        reader(args[0], int(args[1]), args[2], args[3])
    elif mode == 'spin':
        spin(*args)
    elif mode == 'stall':
        stall(Path(args[0]).resolve(), Path(args[1]).resolve(), int(args[2]), int(args[3]))
    else:
        contend(Path(args[0]).resolve(), Path(args[1]).resolve(), args[2])
