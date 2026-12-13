#!/usr/bin/env python3
"""K369/K35: restart node 3 and write at once, ITERS times, on the k36 3-member cluster (no injected crash).

Per restart: ms from the restart call to node 3's "listening" line and to its first new fragment file,
degraded publications, and the client's put-result lines for them (printed only by a client wired with
efs_put_result_begin/end). Run from a tree root: python3 scripts/evidence/k369/stale_conn.py"""
import datetime, os, re, sys, time
from pathlib import Path

test = Path.cwd() / 'tests/test_k36_recovery.py'
g = {'__file__': str(test)}
exec(compile(test.read_text().split('\nc = Cluster(work,')[0], str(test), 'exec'), g)
Cluster, Mount, put, up, frags, work, env = (g[k] for k in ('Cluster', 'Mount', 'put', 'up', 'frags', 'work', 'env'))
ITERS = int(os.environ.get('ITERS', '30'))


def stamp(line):
    return datetime.datetime.fromisoformat(line[:23] + '+00:00').timestamp()


c = Cluster(work, 'k36', [1, 2, 3, 4], env)
mounts, hits = [], 0
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    a = Mount(c, 1, 'mnt-a')
    mounts.append(a)
    put(a, 'A', 4 * 1024 * 1024 + 5, sync=True)
    for it in range(ITERS):
        c.stop(3)
        old = set(frags(c, 3))
        seen = len(a.logp.read_text(errors='replace'))
        t = time.time()
        c.restart(3)
        up(c, 3)
        put(a, f'R{it}', 4 * 1024 * 1024 + 5)
        new = a.logp.read_text(errors='replace')[seen:].splitlines()
        deg = [x for x in new if 'degraded acknowledgement, fragment' in x]
        listening = next(stamp(x) for x in c.last_run(3).splitlines() if 'listening on' in x and x[:2] == '20')
        first = min((f.stat().st_mtime for f in set(frags(c, 3)) - old), default=float('nan'))
        resent = sum('put-result' in x and 'attempts=2' in x for x in new)
        print(f'iter {it} listening_ms={1000 * (listening - t):.0f} first_put_ms={1000 * (first - t):.0f} '
              f'degraded={len(deg)} resent_puts={resent}', flush=True)
        if deg:
            hits += 1
            chunks = {re.search(r'chunk=(\d+)', x)[1] for x in deg}
            for x in new:
                if x in deg or ('put-result' in x and re.search(r' ci=(\d+) ', x)[1] in chunks):
                    print('  ', x[:600], flush=True)
    print(f'iterations with a degraded publication: {hits} of {ITERS}')
finally:
    failed = sys.exc_info()[0] is not None
    for m in mounts:
        m.close()
    c.stop_all()
    if failed or os.environ.get('EFS_K36_KEEP'):
        print('kept', work)
