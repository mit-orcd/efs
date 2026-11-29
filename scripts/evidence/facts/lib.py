"""Shared setup of the facts-* reproductions: three private members on loopback, TCP, FUSE mounts.

Run every script from the root of a built tree through the port gate:
  EFS_EVIDENCE_PORTS=19400-19499 python3 -u scripts/evidence/k185/gate_ports.py scripts/evidence/facts/SCRIPT.py ...
"""
import contextlib, errno, os, subprocess, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / 'tests'))
from k33_daemons import Cluster, Mount, fuse_ok  # noqa: E402

MIB = 1 << 20
CHUNK = 128 * 1024


def err(e):
    return errno.errorcode.get(e.errno, str(e.errno))


def call(fn, *args):
    """(result or None, 'OK' or errno name, seconds)"""
    t = time.monotonic()
    try:
        return fn(*args), 'OK', round(time.monotonic() - t, 3)
    except OSError as e:
        return None, err(e), round(time.monotonic() - t, 3)


def pct(v):
    """n/median/p99/max in ms of a list of seconds."""
    v = sorted(v)
    if not v:
        return '0'
    return '%d/%.1f/%.1f/%.1f' % (len(v), v[len(v) // 2] * 1e3, v[len(v) * 99 // 100] * 1e3, v[-1] * 1e3)


def runs(data, labels):
    """[(label, start, end)] of a read: labels = [(name, bytes of the same offsets)]; else 'x'. 512-byte steps."""
    out = []
    for i in range(0, len(data), 512):
        blk = data[i:i + 512]
        lab = next((n for n, ref in labels if ref[i:i + len(blk)] == blk), 'x')
        if out and out[-1][0] == lab:
            out[-1][2] = i + len(blk)
        else:
            out.append([lab, i, i + len(blk)])
    return [tuple(r) for r in out]


@contextlib.contextmanager
def cluster(name, mounts=('a', 'b', 'c'), member_env=None, mount_env=None, quota='64G'):
    """-> (work, cluster, {mount name: Mount}); mount i uses member i % 3 + 1. EFS_FAULT_* of the caller is dropped."""
    assert fuse_ok(), 'NOTRUN: FUSE unavailable'
    work = Path(tempfile.mkdtemp(prefix='efs-facts-%s-' % name, dir=os.environ.get('TMPDIR'))).resolve()
    env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT_')}
    env['EFS_TRANSPORT'] = 'tcp'
    c = Cluster(work, name, [1, 2, 3], env)
    print('work', work, 'ports', c.ports, flush=True)
    try:
        for i in (1, 2, 3):
            c.start(i, join=None if i == 1 else 1, quota=quota, extra_env=(member_env or {}))
        c.wait_members([1, 2, 3], 3)
        for i in (1, 2, 3):
            c.wait_log(i, r'raft-host: formed: 3 members')
        ms = {}
        for k, n in enumerate(mounts):
            ms[n] = Mount(c, k % 3 + 1, n, env=dict(env, **((mount_env or {}).get(n, {}))))
        yield work, c, ms
    finally:
        c.stop_all()
        # the stores are bulk; logs stay
        for i in (1, 2, 3):
            subprocess.run([str(Path.home() / 'bin/edelete'), '--force', '--delete', str(c.dir / ('n%d' % i))],
                           capture_output=True)
