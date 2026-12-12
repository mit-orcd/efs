#!/usr/bin/env python3
"""One writer, 1 GiB in 1 MiB write() calls, then fsync(), with the binaries of BINDIR.

tests/measure/k340_one_writer.py plus what a two-build pair needs: the binaries come from BINDIR (one harness for
both arms), every write() is timed, the leaders are read before and after, and the file's SHA-256 is read back
through a fresh mount. Three members on this host (TCP, loopback), 4 stores each, both metadata groups led by
node 1, the writer's mount on node 1. Run through scripts/evidence/k185/gate_ports.py with EFS_STORE_ROOT and
TMPDIR in the run's directories; EFS_LOG_OUT, if set, receives the member and mount logs. OWP_DRIVES, if set, is a
comma list of 12 directories on different drives: one per store, instead of all 12 under EFS_STORE_ROOT.
Usage: run.py TAG BINDIR"""
import hashlib, json, os, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k

tag, bindir = sys.argv[1], Path(sys.argv[2])
k.EFSD, k.MGMT, k.FUSE = bindir / 'efsd', bindir / 'efs-mgmt', bindir / 'efs-fuse'
STORES, N, MIB = 4, 1024, 1 << 20
work = Path(tempfile.mkdtemp(prefix='efs-owp-'))
c = k.Cluster(work, 'c', [1, 2, 3], dict(os.environ, EFS_TRANSPORT='tcp'))
try:
    def store_list(i):
        drives = os.environ.get('OWP_DRIVES')
        dirs = [(Path(drives.split(',')[(i - 1) * STORES + s]) if drives else c.dir) / f'n{i}s{s:02}' for s in range(STORES)]
        for d in dirs:
            d.mkdir(parents=True)
        # an absolute comma list passes through Cluster.start to efsd; only the parent of that odd path must exist
        joined = ','.join(map(str, dirs))
        Path(joined).parent.mkdir(parents=True, exist_ok=True)
        return joined
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, store=store_list(i), quota='3G', args=('--writers', '8'))
    c.wait_members([1, 2, 3], 3)
    before = k.place_leaders(c, 1)
    m = k.Mount(c, 1, 'one')
    buf = os.urandom(MIB)
    want = hashlib.sha256()
    for _ in range(N):
        want.update(buf)
    lat = []
    fd = os.open(m.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    t0 = time.monotonic()
    for _ in range(N):
        s = time.monotonic()
        assert os.write(fd, buf) == MIB
        lat.append(time.monotonic() - s)
    t1 = time.monotonic()
    os.fsync(fd)
    t2 = time.monotonic()
    os.close(fd)
    after = c.leader_placement(1)
    m.close()
    v = k.Mount(c, 1, 'verify')
    got = hashlib.sha256()
    with open(v.path / 'f', 'rb') as f:
        while block := f.read(MIB):
            got.update(block)
    v.close()
    lat.sort()
    print('RESULT ' + json.dumps(dict(
        tag=tag, gib_per_s=round(1 / (t2 - t0), 4), seconds=round(t2 - t0, 3), write_loop_s=round(t1 - t0, 3),
        fsync_s=round(t2 - t1, 3), write_p50_ms=round(lat[N // 2] * 1000, 3),
        write_p95_ms=round(lat[int(N * .95)] * 1000, 3), write_max_ms=round(lat[-1] * 1000, 1),
        hash_ok=got.digest() == want.digest(),
        leaders_on_node1=all(p[g] == c.node_id(1) for p in (before, after) for g in (0, 2)),
        mount_member=1)), flush=True)
finally:
    out = os.environ.get('EFS_LOG_OUT')
    if out:
        os.makedirs(out, exist_ok=True)
        for p in c.dir.glob('*.log'):
            shutil.copy(p, out)
    c.stop_all()
    shutil.rmtree(c.dir.resolve(), ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
