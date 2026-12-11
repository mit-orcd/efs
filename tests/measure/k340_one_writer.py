#!/usr/bin/env python3
"""K340/K331 rate check: one writer, 1 GiB in 1 MiB write() calls reusing one buffer, then fsync().

Three members on this host (TCP, loopback), STORES stores per member, one mount on node 1 with both metadata
groups led by node 1 (same placement every run). Prints one JSON line: tag, stores, seconds to the end of fsync()
and GiB/s. Run from tests/ of the build tree under test with EFS_STORE_ROOT=/data1/efs/runs/<run> and
EFS_TRANSPORT=tcp:  python3 measure/k340_one_writer.py <tag> <stores>"""
import json, os, shutil, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import k33_daemons as k

tag, stores = sys.argv[1], int(sys.argv[2])
GIB, MIB = 1 << 30, 1 << 20
work = Path(tempfile.mkdtemp(prefix='efs-k340-'))
env = dict(os.environ, EFS_TRANSPORT='tcp')
c = k.Cluster(work, 'c', [1, 2, 3], env)
try:
    def store_list(i):
        dirs = [c.dir / f'n{i}s{s:02}' for s in range(stores)]
        for d in dirs:
            d.mkdir()
        # Cluster.start joins its store under c.dir and mkdirs it; an absolute comma list passes through to
        # efsd unchanged, so only the parent of that odd path must exist (it holds nothing else).
        joined = ','.join(map(str, dirs))
        Path(joined).parent.mkdir(parents=True, exist_ok=True)
        return joined
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, store=store_list(i), quota='3G', args=('--writers', '8'))
    c.wait_members([1, 2, 3], 3)
    k.place_leaders(c, 1)
    m = k.Mount(c, 1, 'one')
    buf = os.urandom(MIB)
    fd = os.open(m.path / 'f', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    t0 = time.monotonic()
    for _ in range(GIB // MIB):
        assert os.write(fd, buf) == MIB
    t1 = time.monotonic()
    os.fsync(fd)
    dt = time.monotonic() - t0
    os.close(fd)
    print(json.dumps(dict(tag=tag, stores=stores, seconds=round(dt, 3), write_loop_s=round(t1 - t0, 3), fsync_s=round(time.monotonic() - t1, 3), gib_per_s=round(GIB / (1 << 30) / dt, 3))), flush=True)
    if os.environ.get('K340_LOGS'):
        for name in ('one.log', 'n1.log'):
            print(name, (c.dir / name).read_text()[-3000:], file=sys.stderr)
    if os.environ.get('K340_KEEP'):
        os.makedirs(os.environ['K340_KEEP'], exist_ok=True)
        for p in c.dir.glob('*.log'):
            shutil.copy(p, os.environ['K340_KEEP'])
    m.close()
finally:
    c.stop_all()
    shutil.rmtree(c.dir.resolve(), ignore_errors=True)
    shutil.rmtree(work, ignore_errors=True)
