#!/usr/bin/env python3
"""K258: fsync() of one file while other files hold dirty chunks. usage: drive.py TREE WORK [LEVEL ...]

TREE is built (`make all efsd`) and patched by probe.py. WORK must not exist and must be on a disk, not tmpfs. Three
private loopback members on TCP, 2+1, one mount on member 1. A holder keeps LEVEL dirty chunks in 8 files (one 4 KiB
pwrite() per 128 KiB chunk of a new file, no fsync()); a second writer rewrites 64 chunks of its own file in a loop;
the target does 8 x 4 KiB pwrite() into 8 chunks, then fsync() (ITERS times), then the same writes with utime() instead
(the non-owning flush, which runs dcache_dirty_cis_of()). Calls are timed by `strace -T`; the target reads its file back.
EFS_DCACHE_BYTES / EFS_DCACHE_HARD_BYTES from the environment reach the mount. EFS_EVIDENCE_PORTS keeps ports in range."""
import os, re, subprocess, sys, time
from pathlib import Path

CS, K = 128 * 1024, 4096
FILES, OTHER, ITERS, UITERS = 8, 64, 200, 40


def holder(mnt):
    fds = [os.open('%s/hold%d' % (mnt, i), os.O_RDWR | os.O_CREAT, 0o644) for i in range(FILES)]
    done = 0
    for line in sys.stdin:
        want = int(line)
        for i in range(done, want):
            assert os.pwrite(fds[i % FILES], b'h' * K, i // FILES * CS) == K
        if want > done:
            for i in range(max(done, want - FILES), want):  # a read() waits for the file's queued writes
                assert os.pread(fds[i % FILES], K, i // FILES * CS) == b'h' * K
        done = max(done, want)
        print('ok', flush=True)


def other(path, stop):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    i = 0
    while i % 256 or not os.path.exists(stop):
        os.pwrite(fd, b'o' * K, i % OTHER * CS)
        i += 1
    os._exit(0)


def target(path, call, iters):
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o644)
    held = {}
    for i in range(iters):
        for c in range(8):
            at, b = c * CS + i % 32 * K, bytes([(i + c) % 251 + 1]) * K
            assert os.pwrite(fd, b, at) == K
            held[at] = b
        os.fsync(fd) if call == 'fsync' else os.utime(path)
    os.fsync(fd)
    for at, b in held.items():
        assert os.pread(fd, K, at) == b, ('readback', at)
    os.close(fd)


def pct(v):
    v = sorted(v)
    if not v:
        return 'n=0'
    return 'n=%d p50=%.3f p95=%.3f max=%.3f' % (len(v), v[len(v) // 2], v[len(v) * 95 // 100], v[-1])


def times(trace, name):
    return [float(t) * 1000 for t in re.findall(r'^%s\(.*<([\d.]+)>$' % name, trace.read_text(errors='replace'), re.M)]


def main(tree, work, levels):
    sys.path.insert(0, str(tree / 'tests'))
    import k33_daemons
    from k33_daemons import Cluster, Mount
    k33_daemons.EFSD = tree / 'efsd'
    work.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    me = Path(__file__).resolve()
    c, m, hold = Cluster(work, 'c', [1, 2, 3], env), None, None
    try:
        c.start(1, quota='40G'); c.start(2, join=1, quota='40G'); c.start(3, join=1, quota='40G')
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        m = Mount(c, 1, 'a')
        print('leaders', c.leader_placement(1), 'mount on node', c.node_id(1), 'load', os.getloadavg(),
              {k: v for k, v in env.items() if k.startswith('EFS_DCACHE')}, flush=True)
        hold = subprocess.Popen([sys.executable, str(me), 'holder', str(m.path)],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        for level in levels:
            hold.stdin.write('%d\n' % level); hold.stdin.flush()
            assert hold.stdout.readline() == 'ok\n'
            stop = work / ('stop.%d' % level)
            out = {n: work / ('strace.%s.%d' % (n, level)) for n in ('other', 'fsync', 'utime')}
            trace = ['strace', '-T', '-qq', '-e', 'trace=pwrite64,fsync,utimensat', '-o']
            o = subprocess.Popen(trace + [str(out['other']), sys.executable, str(me), 'other',
                                          str(m.path / ('other%d' % level)), str(stop)])
            for call, iters in (('fsync', ITERS), ('utime', UITERS)):
                tpath = m.path / ('target.%s.%d' % (call, level))
                mark = m.logp.stat().st_size
                subprocess.run(trace + [str(out[call]), sys.executable, str(me), 'target', str(tpath), call, str(iters)],
                               check=True, timeout=600)
                report(level, call, iters, out, m.logp.read_bytes()[mark:].decode(errors='replace'), tpath.stat().st_ino)
            stop.write_text('')
            assert o.wait(timeout=120) == 0
            print('  other file pwrite() ms', pct(times(out['other'], 'pwrite64')), flush=True)
    finally:
        if m:
            m.p.kill()  # do not drain the holder's chunks at unmount
            m.p.wait()
        if hold:
            hold.kill()
        c.stop_all()


def report(level, call, iters, out, text, ino):
    rows = [dict(re.findall(r'(\w+)=(\w+)', line)) for line in re.findall(r'k258 fn=.*$', text, re.M)]
    mine = [r for r in rows if int(r['ino']) == ino]
    calls = times(out[call], 'fsync' if call == 'fsync' else 'utimensat')[:iters]
    print('level=%d %s() ms %s  load %.1f' % (level, call, pct(calls), os.getloadavg()[0]))
    for fn in ('capture', 'cis'):
        r = [x for x in mine if x['fn'] == fn]
        if not r:
            continue
        ns = [int(x['loop_ns']) / 1e3 for x in r]
        v, g = sum(int(x['visited']) for x in r), sum(int(x['got']) for x in r)
        print('  %-7s scans %d (%.2f per call) us %s | visited p50 %d, got p50 %d, visited/got %s | %.2f%% of %s() time'
              % (fn, len(r), len(r) / iters, pct(ns), sorted(int(x['visited']) for x in r)[len(r) // 2],
                 sorted(int(x['got']) for x in r)[len(r) // 2], '%.1f' % (v / g) if g else 'inf',
                 sum(ns) / 1e3 / sum(calls) * 100, call))
        if any(int(x['max_hold_ns']) for x in r):
            print('    one shard hold us', pct([int(x['max_hold_ns']) / 1e3 for x in r]), '(per scan max); all 64 held us p50 %.1f'
                  % sorted(int(x['sum_hold_ns']) / 1e3 for x in r)[len(r) // 2])
    print('  scans of other inodes in the window', len(rows) - len(mine), flush=True)


if __name__ == '__main__':
    if sys.argv[1] == 'holder':
        holder(sys.argv[2])
    elif sys.argv[1] == 'other':
        other(sys.argv[2], sys.argv[3])
    elif sys.argv[1] == 'target':
        target(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    else:
        main(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), [int(x) for x in sys.argv[3:]] or [0, 1000, 10000, 30000])
