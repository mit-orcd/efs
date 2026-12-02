"""K231: member lookups of a name that is opened with O_TRUNC and stat()ed, N times.

python3 lookups.py [N]   one mount, three loopback members: create `v`, then N times open(v, O_WRONLY|O_TRUNC), close, stat(v).
Needs the measurement build of rows_patch.py with the `lk` option (every 1000th call of each lookup RPC prints
`k231-lookups <function> <calls>` to the mount log); prints `LOOKUPS N {function: calls}` (the last number seen, so a
function called under 1000 times does not show). EFS_EVIDENCE_PORTS=lo-hi limits the ports. Linux, FUSE."""
import os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k  # noqa: E402

N = int(sys.argv[1]) if len(sys.argv) > 1 else 10000
work = Path(tempfile.mkdtemp(prefix='efs-k231l-', dir=os.environ.get('TMPDIR')))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env.update(EFS_TRANSPORT='tcp')
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1)
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    k.place_leaders(c, 3, groups=(0, 2), timeout=30)
    a = k.Mount(c, 1, 'mntA')
    d = a.path / 'd'
    d.mkdir()
    (d / 'v').write_bytes(b'v')
    for i in range(N):
        fd = os.open(d / 'v', os.O_WRONLY | os.O_TRUNC)
        os.write(fd, b'v')  # the next round has a byte to cut
        os.close(fd)
        os.stat(d / 'v')
    last = {}
    for x in a.logp.read_text(errors='replace').splitlines():
        if 'k231-lookups ' in x:
            fn, n = x.split('k231-lookups ')[1].split()
            last[fn] = int(n)
    print('LOOKUPS', N, last)
finally:
    c.stop_all()
    subprocess.run(['rm', '-rf', str(work)])
