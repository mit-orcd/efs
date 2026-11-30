#!/usr/bin/env python3
"""fsync_retry.py TREE ARGS...: TREE/tests/live/append_failover.py with ARGS, unchanged but for one thing: a writer
whose final fsync() fails with EIO calls fsync() again on the same descriptor, 0.05 s apart (as
scripts/evidence/k111/second_kill.py), until it does not fail with EIO or 90 s have passed. Every call goes to
ROOT/fsync-calls-<pid>.json as [wall time at the call, seconds, errno]. The harness is still given the FIRST result, so
its verdict is the unchanged one; its readbacks run after the retries. Do not pass --fsync-every."""
import errno, importlib.util, json, os, sys, time

tree = sys.argv.pop(1)
spec = importlib.util.spec_from_file_location('append_failover', os.path.join(tree, 'tests/live/append_failover.py'))
af = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = af
spec.loader.exec_module(af)
assert '--fsync-every' not in sys.argv
root = sys.argv[sys.argv.index('--root') + 1]
real = os.fsync


def fsync(fd):
    calls, first, end = [], None, time.monotonic() + 90
    while True:
        wall, t, e = time.time(), time.monotonic(), 0
        try:
            real(fd)
        except OSError as x:
            e, first = x.errno, first or x
        calls.append([wall, round(time.monotonic() - t, 4), e])
        if e != errno.EIO or time.monotonic() > end:
            break
        time.sleep(0.05)  # pacing of this script between retries; the product is untouched
    with open(os.path.join(root, 'fsync-calls-%d.json' % os.getpid()), 'w') as f:
        json.dump(calls, f)
    if first:
        raise first


os.fsync = fsync  # the writers are forked from this process and inherit it
af.main()
