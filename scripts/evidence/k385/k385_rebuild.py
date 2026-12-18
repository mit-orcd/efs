#!/usr/bin/env python3
"""K385: restart node 3 and write at once; count degraded publications and, for each, keep writing for 12 s
while polling until "Degraded chunks: 0". Every 20th restart first writes with node 3 stopped (a real outage,
which must still be recorded degraded and rebuilt). Run from a tree root:

    ITERS=200 python3 scripts/evidence/k385/k385_rebuild.py

`retried_whole` counts PUTs a later attempt acknowledged on all three (printed only by a client patched with
k385_att.py): before the fix each was recorded degraded. WANT stops early after that many hits."""
import datetime, os, re, sys, time
from pathlib import Path

test = Path.cwd() / 'tests/test_k36_recovery.py'
g = {'__file__': str(test)}
exec(compile(test.read_text().split('\nc = Cluster(work,')[0], str(test), 'exec'), g)
Cluster, Mount, put, up, work, env, mgmt = (g[k] for k in ('Cluster', 'Mount', 'put', 'up', 'work', 'env', 'mgmt'))


def stamp(line):
    return datetime.datetime.fromisoformat(line[:23] + '+00:00').timestamp()


def health():
    rc, out = mgmt(c.env, 'status', c.ep(1))
    m = re.search(r'^Degraded chunks: (\d+) .*?rebuilt=(\d+)(.*)$', out, re.M)
    return (int(m[1]), int(m[2]), m[0]) if m else (None, None, out[-300:])


def degraded_count():
    return health()[0]


def zero(limit=240):
    end = time.time() + limit
    while time.time() < end:
        if degraded_count() == 0:
            return time.time()
        time.sleep(0.2)
    raise AssertionError(f'STRIPES STILL DEGRADED after {limit} s: {degraded_count()}')


c = Cluster(work, 'k36', [1, 2, 3, 4], env)
mounts, hits, pubs, retried, outages = [], 0, 0, 0, 0
try:
    c.start(1)
    c.start(2, join=1)
    c.start(3, join=1)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members')
    a = Mount(c, 1, 'mnt-a')
    mounts.append(a)
    put(a, 'A', 4 * 1024 * 1024 + 5, sync=True)
    for it in range(int(os.environ.get('ITERS', '200'))):
        zero()
        c.stop(3)
        if it % 20 == 0:
            was = len(a.logp.read_text(errors='replace'))
            put(a, f'O{it}', 4 * 1024 * 1024 + 5)
            out = a.logp.read_text(errors='replace')[was:]
            assert 'degraded acknowledgement, fragment' in out, f'outage write at {it} not recorded degraded'
            outages += 1
        seen = len(a.logp.read_text(errors='replace'))
        c.restart(3)
        up(c, 3)
        t = time.time()
        put(a, f'R{it}', 4 * 1024 * 1024 + 5)

        def degraded():
            new = a.logp.read_text(errors='replace')[seen:].splitlines()
            return new, [x for x in new if 'degraded acknowledgement, fragment' in x]

        new, deg = degraded()
        retried += sum('put-att' in x and 'attempt=1 ' not in x and 'acked=111' in x for x in new)
        if not deg:
            continue
        hits += 1
        k, clear, seen_marked, last_write = 0, None, 0, 0
        while time.time() - t < 12:  # past the 10 s away mark
            if time.time() - last_write >= 0.5:
                put(a, f'S{it}-{k}', 256 * 1024)
                k, last_write = k + 1, time.time()
            n = degraded_count()
            seen_marked = max(seen_marked, n or 0)
            if n == 0 and clear is None:
                clear = time.time()
            elif n:
                clear = None
            time.sleep(0.05)
        new, deg = degraded()
        pubs += len(deg)
        first, last = stamp(deg[0]), stamp(deg[-1])
        zero()
        line = health()[2]
        chunks = [(re.search(r'ino=(\d+) chunk=(\d+)', x).groups()) for x in deg]
        att = [x for x in new if 'put-att' in x and any(f'ino={i} ci={ci} ' in x for i, ci in chunks)]
        nodes = a.logp.read_text(errors='replace')[seen:]
        servers = ''.join(c.last_run(i) for i in (1, 2, 3))
        bad = re.findall(r'rebuild-put .*rc=(?!0\b)-?\d+', servers)
        marked = sum('acked=111' in x and 'attempt=1' not in x for x in att)
        print(f'iter {it} degraded={len(deg)} all_three_acked={marked} first_ms={1000 * (first - t):.0f} '
              f'last_ms={1000 * (last - t):.0f} later_writes={k} max_marked_seen={seen_marked} zero_from_s={(clear - first) if clear else -1:.2f} '
              f'rebuild_put_failures={len(bad)} status=[{line}]', flush=True)
        for x in (deg + att)[:12]:
            print('  ', x[:300], flush=True)
        for x in bad[:5]:
            print('  BAD', x[:300], flush=True)
        if hits >= int(os.environ.get('WANT', '15')):
            break
    end = zero()
    print(f'restarts with a degraded publication: {hits}; publications: {pubs}; retried_whole: {retried}; outage writes recorded degraded: {outages}; Degraded chunks at end: {degraded_count()}')
finally:
    failed = sys.exc_info()[0] is not None
    for m in mounts:
        m.close()
    c.stop_all()
    if failed or os.environ.get('EFS_K36_KEEP'):
        print('kept', work)
