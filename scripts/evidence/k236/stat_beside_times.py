#!/usr/bin/env python3
"""K236: tests/test_k236_cross_mount.py --stat-beside-creates, unchanged (same 5 s bound), with its timed stat()
calls printed and the metadata leaders before and after. One run; repeat it from the shell.
The case's mounts: creator (the stat'ed files) on member 1, other (the stat() caller) on member 2, load also from
mounts on members 2, 3 and 1.
Usage (tree built with `make all tests/faults/efsd`, EFS_STORE_ROOT set): stat_beside_times.py [together]
together: both metadata leaders (groups 0 and 2) are moved to member 1 before the case starts."""
import errno, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import test_k236_cross_mount as t

real_stat, real_case = os.stat, t.stat_beside_creates


def timed(path, *args, **kw):
    if '/held/' not in str(path):
        return real_stat(path, *args, **kw)
    got, start = None, time.monotonic()
    try:
        result = real_stat(path, *args, **kw)
        got = result.st_size
        return result
    except OSError as e:
        got = errno.errorcode.get(e.errno, e.errno)
        raise
    finally:
        took = time.monotonic() - start
        print('STAT %s returned=%s seconds=%.3f' % (os.path.basename(str(path)), got, took), flush=True)


def leaders(cluster, when):
    logical = {cluster.node_id(i): i for i in cluster.ports}
    led = cluster.leader_placement(1)
    print('LEADERS %s g0=m%d g2=m%d' % (when, logical[led[0]], logical[led[2]]), flush=True)


TOGETHER = sys.argv[1:] == ['together']
assert TOGETHER or not sys.argv[1:], sys.argv[1:]


def case(cluster):
    if TOGETHER:
        t.k.place_leaders(cluster, 1, groups=(0, 2))
    leaders(cluster, 'before')
    os.stat = timed
    try:
        real_case(cluster)
    finally:
        os.stat = real_stat
        leaders(cluster, 'after')


t.stat_beside_creates = case
sys.argv = [sys.argv[0], '--stat-beside-creates']
raise SystemExit(t.main())
