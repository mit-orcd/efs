#!/usr/bin/env python3
"""ftruncate_beside.py ahead|behind|zero: what ftruncate() returns while other threads write the same file lower down.

The shape of tests/test_k201_twoends.py with ftruncate() in place of close(): three private daemons, one mount, one
file, 64 KiB write()s forward from offset 0 and from 1 GiB; meanwhile one ftruncate() after the other. The new size
follows the lower writer, so that it goes on writing past the published size: `ahead` 1 MiB past its end, `behind`
half way back into its range, `zero` 0. All three cut the upper writer's bytes. (A size above both writers puts the
lower one under the published size, so only the first such call could be affected; not run.)
Prints one `K201 ftruncate {json}` line: calls, errno or OK and the longest time, write()s that returned inside a call,
calls during which a one-file sync REPORT claimed less than 1 GiB while the upper writer had written (the records
above it were held; mount trace), and after close() what a fresh mount reads: a block must hold its write()'s bytes if
every ftruncate() that had not returned before that write() began set a size at or past the block's end. No verdict.
Run it from the built tree's root through scripts/evidence/k185/gate_ports.py. K201_FT_MB: MiB per writer (768).
Linux, FUSE.
"""
import bisect, errno, json, os, re, sys, tempfile, threading, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok, payload  # noqa: E402

mode = sys.argv[1]
assert mode in ('ahead', 'behind', 'zero'), mode
assert fuse_ok(), 'FUSE unavailable'
MB = 1 << 20
N, HIGH = MB >> 4, 1024 * MB
EACH = int(os.environ.get('K201_FT_MB', '768')) * MB
work = Path(tempfile.mkdtemp(prefix=f'efs-k201f-{mode}-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
c = Cluster(work, 'k201f', [1, 2, 3], env)
block = payload('twoends', MB)
out = {'mode': mode, 'work': str(work)}

try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='8G')
    c.wait_members([1, 2, 3], 3)
    m = Mount(c, 1, 'w', env=dict(env, EFS_DCACHE_TRACE='1'))
    fd = os.open(m.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    done, wrote, cuts, errors, front, spans = threading.Event(), [], [], [], {0: 0, HIGH: 0}, []
    ino = os.fstat(fd).st_ino

    def writer(base):
        try:
            for at in range(0, EACH, N):
                t = time.monotonic()
                assert os.pwrite(fd, block[at % MB:at % MB + N], base + at) == N
                wrote.append((t, time.monotonic(), base + at))
                front[base] = at + N
        except (OSError, AssertionError) as e:
            errors.append((base, at, repr(e)))
        finally:
            done.set()

    def cutter():
        while not done.is_set():
            size = {'ahead': front[0] + MB, 'behind': front[0] // 2, 'zero': 0}[mode]
            upper, mark = front[HIGH], m.logp.stat().st_size
            t = time.monotonic()
            try:
                os.ftruncate(fd, size)
                rc = 'OK'
            except OSError as e:
                rc = errno.errorcode.get(e.errno, e.errno)
            cuts.append((t, time.monotonic(), size, rc))
            spans.append((upper, mark, m.logp.stat().st_size))

    ts = [threading.Thread(target=writer, args=(a,)) for a in (0, HIGH)] + [threading.Thread(target=cutter)]
    began = time.monotonic()
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    rcs = {}
    for _, _, _, rc in cuts:
        rcs[rc] = rcs.get(rc, 0) + 1
    ends = sorted(e for _, e, _ in wrote)
    log = m.logp.read_bytes()
    low = re.compile(rb'report-irec ino=%d size=(\d+) only=%d sync=1 ' % (ino, ino))
    held = sum(bool(upper) and any(int(n) < HIGH for n in low.findall(log[a:b])) for upper, a, b in spans)
    out.update({
        'calls': len(cuts), 'calls_that_held': held, 'rc': rcs, 'longest_s': round(max((b - a for a, b, _, _ in cuts), default=0), 2),
        'failed': [(round(a - began, 2), round(b - a, 2), rc) for a, b, _, rc in cuts if rc != 'OK'][:8],
        'writes': len(wrote), 'writes_returned_inside_a_call':
            sum(bisect.bisect_left(ends, b) - bisect.bisect_right(ends, a) for a, b, _, _ in cuts),
        'write_errors': errors, 'writers_s': round(time.monotonic() - began, 1)})
    try:
        os.close(fd)
        out['close'] = 'OK'
    except OSError as e:
        out['close'] = errno.errorcode.get(e.errno, e.errno)
    v = Mount(c, 1, 'fresh', env=env)
    fd = os.open(v.path / 'f', os.O_RDONLY)
    try:
        # A failed call may or may not have cut: it only excuses a block, never requires one.
        must = [at for begin, _, at in wrote
                if all(size >= at + N for _, t1, size, _ in cuts if t1 >= begin)]
        out['size'] = os.fstat(fd).st_size
        out['blocks_that_must_survive'] = len(must)
        out['blocks_wrong'] = sum(os.pread(fd, N, at) != block[at % MB:at % MB + N] for at in must)
    finally:
        os.close(fd)
    v.close()
    m.close()
finally:
    print('K201 ftruncate', json.dumps(out), flush=True)
    c.stop_all()
