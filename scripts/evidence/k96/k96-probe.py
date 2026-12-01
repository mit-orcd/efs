#!/usr/bin/env python3
"""k96-probe.py TREE LABEL SIZE: one K96 round (24 efs-bench copies of SIZE, --io-size K96_IO or 64K) on three members, with what it cost.

Same cluster, placement and writers as tests/test_k96_status_slots_live.py. Prints one JSON line: phase seconds,
copy seconds, failures, and between leader placement and the last writer's exit: each member's io-stats, CPU and
write_bytes, and md0's writes and flushes (the whole host's)."""
import json, os, re, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
TREE, label, size = Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3]
IO = os.environ.get('K96_IO', '64K')
sys.path.insert(0, str(TREE / 'tests'))
import k33_daemons as k
k.EFSD = Path(os.environ.get('K96_EFSD', TREE / 'efsd'))
env = {key: value for key, value in os.environ.items() if not key.startswith(('EFS_', 'K96_'))}
env['EFS_TRANSPORT'] = 'tcp'
work = Path(tempfile.mkdtemp(prefix='efs-k96-', dir=os.environ.get('TMPDIR')))
c = k.Cluster(work, 'k96', [1, 2, 3], env)


def stats():
    d = {'t': time.monotonic()}
    for i in (1, 2, 3):
        pid = c.procs[i].pid
        rc, info = k.mgmt(env, 'io-stats', c.ep(i))
        s = Path('/proc/%d/stat' % pid).read_text().rsplit(') ', 1)[1].split()
        io = dict(l.split(': ') for l in Path('/proc/%d/io' % pid).read_text().splitlines())
        d[i] = {'cpu_s': (int(s[11]) + int(s[12])) / os.sysconf('SC_CLK_TCK'), 'write_bytes': int(io['write_bytes'])}
        for name, ops, byt in re.findall(r'^\s*(put_chunk|disk_write)\s+ops=(\d+) bytes=(\d+)', info, re.M):
            d[i][name] = (int(ops), int(byt))
    for line in Path('/proc/diskstats').read_text().splitlines():
        w = line.split()
        if w[2] == 'md0':
            v = [int(x) for x in w[3:]]
            d['md0'] = {'writes': v[4], 'bytes': v[6] * 512, 'write_ms': v[7], 'busy_ms': v[9]}
    return d


def one(i):
    t = time.monotonic()
    try:
        p = subprocess.run([str(TREE / 'efs-bench'), c.ep(1 + i % 3), '--size', size, '--io-size', IO, '--workers',
                            '4', '--id', str(200000 + i)], env=env, text=True, capture_output=True,
                           timeout=120 * k.SLOW)
    except subprocess.TimeoutExpired:   # the test fails on this too: the exception ends it
        return 'timeout', 0, time.monotonic() - t
    return p.returncode, len(re.findall(r'^bench worker=\d+ .*rc=-13$', p.stderr, re.M)), time.monotonic() - t


t0 = time.monotonic()
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='4G')
    c.wait_members((1, 2, 3), 3)
    c.wait_voters((1, 2, 3), lambda n, v: k.voters_ok(n, v, 3))
    k.place_leaders(c, 1, groups=(0,))
    k.place_leaders(c, 2, groups=(2,))
    t1 = time.monotonic()
    a = stats()
    w0 = time.monotonic()
    with ThreadPoolExecutor(24) as pool:
        rows = list(pool.map(one, range(24)))
    w1 = time.monotonic()
    b = stats()
finally:
    t2 = time.monotonic()
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
    t3 = time.monotonic()
secs = sorted(r[2] for r in rows)
out = {'label': label, 'size': size, 'io': IO, 'setup_s': round(t1 - t0, 2), 'writers_s': round(w1 - w0, 2),
       'teardown_s': round(t3 - t2, 2), 'total_s': round(t1 - t0 + w1 - w0 + t3 - t2, 2),
       'copy_med_s': round(secs[12], 2), 'copy_max_s': round(secs[-1], 2),
       'failed': sum(1 for r in rows if r[0] or r[1]), 'busy_workers': sum(r[1] for r in rows),
       'timeouts': sum(1 for r in rows if r[0] == 'timeout'),
       'cpu_s': round(sum(b[i]['cpu_s'] - a[i]['cpu_s'] for i in (1, 2, 3)), 2),
       'member_write_MB': sum(b[i]['write_bytes'] - a[i]['write_bytes'] for i in (1, 2, 3)) >> 20}
for name in ('put_chunk', 'disk_write'):
    out[name] = [sum(b[i][name][j] - a[i][name][j] for i in (1, 2, 3)) for j in (0, 1)]
if 'md0' in a:
    out['md0'] = {x: b['md0'][x] - a['md0'][x] for x in a['md0']}
    out['md0']['MB'] = out['md0'].pop('bytes') >> 20
print(json.dumps(out), flush=True)
