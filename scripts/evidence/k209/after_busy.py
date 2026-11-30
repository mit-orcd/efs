#!/usr/bin/env python3
"""after_busy.py: on a tree without the K209 rule, how long does the stuck file stay stuck? Runs
tests/test_k209_late_prepare.py (which fails there with read() EBUSY) and, before its cluster stops, reads again after
65 s without traffic, then writes and fsyncs one further chunk of the same file through a descriptor held since before
(open() of the stuck file fails EBUSY too): its TXN_RETIRE on the inode's shard reclaims decision records retired more
than 60 s ago. Then it reads until the written bytes come back or 30 s pass.
Run in a built tree with the test's hook but the old src/meta/meta_apply/pub_stage.c, about 2 minutes."""
import os, runpy, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tests'))
import k33_daemons as k  # noqa: E402

SIZE = 1 << 20
mounts, held, real_fsync = [], [], os.fsync


def keep_then_fsync(fd):
    held.append(os.dup(fd))
    real_fsync(fd)


class Mount(k.Mount):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        mounts.append(self)


def read(path):
    try:
        with open(path, 'rb') as f:
            got = f.read(SIZE)
        return 'the written bytes' if got == k.payload('k209', SIZE) else 'other bytes'
    except OSError as e:
        return e.strerror


def after(cluster):
    cutter = mounts[1].path / 'f'
    print('after: read at once: %s' % read(cutter), flush=True)
    time.sleep(65)  # not a wait for an event: whether 65 idle seconds change the answer is the measurement
    print('after: read after 65 s without traffic: %s' % read(cutter), flush=True)
    try:
        os.pwrite(held[0], b'x' * (128 << 10), 2 << 20)
        real_fsync(held[0])
        print('after: pwrite() and fsync() of one further chunk: 0', flush=True)
    except OSError as e:
        print('after: pwrite() or fsync() of one further chunk: %s' % e.strerror, flush=True)
    start = time.monotonic()
    got = read(cutter)
    while got != 'the written bytes' and time.monotonic() - start < 30:
        got = read(cutter)
    print('after: read %.1f s later: %s' % (time.monotonic() - start, got), flush=True)
    seen = {}
    for i in cluster.ports:
        for line in cluster.last_run(i).splitlines():
            for key in ('unknown decision (reclaimed)', ' resolve sh='):
                if key in line:
                    seen.setdefault(key, []).append('member %d: %s' % (i, line))
    for key, lines in seen.items():
        print('after: %d lines with "%s", first: %s' % (len(lines), key.strip(), lines[0]))


stop_all = k.Cluster.stop_all


def probe_then_stop(cluster):
    try:
        if len(mounts) >= 2:
            after(cluster)
    finally:
        for fd in held:
            try:
                os.close(fd)
            except OSError as e:
                print('after: close(): %s' % e.strerror)
        stop_all(cluster)


k.Mount, k.Cluster.stop_all, os.fsync = Mount, probe_then_stop, keep_then_fsync
runpy.run_path(str(ROOT / 'tests/test_k209_late_prepare.py'), run_name='__main__')
