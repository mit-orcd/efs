#!/usr/bin/env python3
"""fsync() latency of one client against three loopback members, each with
ROOTS storage roots (comma-separated store argument), for the DATA_COMMIT
barrier page (docs/status/2026-12/commit-roots-20261204.md).

Usage: TMPDIR=<dir> python3 scripts/evidence/commitroots/fsync_roots.py ROOTS [CALLS [KIB]]
Each call writes KIB KiB (default 64) at the end of one file and times
os.fsync() alone. Prints every non-zero fsync result, the roots each member
attached (its `store: put sync root=` lines, must equal ROOTS), the barriers
each root ran during the timed calls (`efs-mgmt sync-status`; the syncer also
runs one per 200 ms window), then median, p90 and max in ms. Needs
tests/faults/efsd, efs-fuse and /dev/fuse; all roots go under TMPDIR, so they
share TMPDIR's file system. Cleans its work directory on exit.
"""
import os, shutil, statistics, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import re
from k33_daemons import EFSD, NO_COPY, Cluster, Mount, mgmt  # noqa: E402

roots = int(sys.argv[1])
calls = int(sys.argv[2]) if len(sys.argv) > 2 else 60
kib = int(sys.argv[3]) if len(sys.argv) > 3 else 64
work = Path(tempfile.mkdtemp(prefix='efs-commitroots-fsync-', dir=os.environ.get('TMPDIR')))
env = {k: v for k, v in os.environ.items() if not k.startswith('EFS_FAULT')}
c = Cluster(work, 'c', [1, 2, 3], env)
times, errors = [], []


def barriers():
    """{(member, root index): barriers} from efs-mgmt sync-status."""
    out = {}
    for i in (1, 2, 3):
        rc, text = mgmt(env, 'sync-status', c.ep(i))
        assert rc == 0, text
        for k, b in enumerate(re.findall(r'barriers=(\d+)', text)):
            out[(i, k)] = int(b)
    return out


try:
    for i in (1, 2, 3):
        paths = [c.dir / f'n{i}' / f'r{k}' for k in range(roots)]
        for p in paths:
            p.mkdir(parents=True)
        if i > 1:
            c.wait_log(1, r'raft-host: up ')
        # Cluster.start takes one store; build its argv with the comma-separated root list.
        argv = [str(EFSD)] + (['--join', c.ep(1), '--listen'] if i > 1 else []) + [
            c.ep(i), ','.join(str(p) for p in paths), '--quota', '1G', '--writers', '2',
            '--discovery-port', '0']
        log = open(c.dir / f'n{i}.log', 'a')
        st = os.fstat(log.fileno())
        marker = f'\n==== start {time.time():.3f} {" ".join(argv)}\n'
        log.write(marker)
        log.flush()
        c._log_starts[i] = st, marker
        c.procs[i] = subprocess.Popen(argv, stdout=log, stderr=subprocess.STDOUT, env=env, **NO_COPY)
    for i in (1, 2, 3):
        c.wait_log(i, r'raft-host: formed: 3 members', timeout=60)
    m = Mount(c, 1, 'mnt')
    for i in (1, 2, 3):
        attached = len(re.findall(r'store: put sync root=\S+ async', c.last_run(i)))
        assert attached == roots, f'member {i}: {attached} roots attached, want {roots}'
    block = os.urandom(kib << 10)
    fd = os.open(str(m.path / 'f'), os.O_WRONLY | os.O_CREAT, 0o644)
    for k in range(calls + 5):
        os.write(fd, block)
        t0 = time.monotonic()
        try:
            os.fsync(fd)
            if k >= 5:  # the first five warm the mount and the members
                times.append((time.monotonic() - t0) * 1000)
        except OSError as e:
            errors.append(f'call {k}: fsync errno {e.errno}')
        if k == 4:  # also after a failed call: `before` must exist
            before = barriers()
    after = barriers()
    os.close(fd)
    m.close()
finally:
    c.stop_all()
    shutil.rmtree(work, ignore_errors=True)
for e in errors:
    print(e)
times.sort()
ran = {key: after[key] - before.get(key, 0) for key in after}
print('barriers per root during the timed calls: ' + ' '.join(f'n{n}r{r}={v}' for (n, r), v in sorted(ran.items())))
print(f'roots={roots} kib={kib} attached_per_member={roots} calls={len(times)} errors={len(errors)} median_ms={statistics.median(times):.2f} '
      f'p90_ms={times[int(len(times) * 0.9)]:.2f} max_ms={times[-1]:.2f}')
sys.exit(1 if errors else 0)
