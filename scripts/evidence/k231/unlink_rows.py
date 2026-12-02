"""K231: does a file that is created, closed and unlinked 10,000 times leave rows in the mount's table?

python3 unlink_rows.py [N]   one mount, three loopback members: N (default 10000) times write `v` and unlink it.
Needs the measurement build of rows_patch.py (it prints `k231-rows <inode_count>` to the mount log every 1000 calls);
prints `UNLINK-ROWS N [...]`. EFS_EVIDENCE_PORTS=lo-hi limits the ports. Linux, FUSE. Run from the tree under test."""
import os, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tests'))
import k33_daemons as k
N=int(sys.argv[1]) if len(sys.argv) > 1 else 10000
work=Path(tempfile.mkdtemp(prefix='efs-k231u-',dir=os.environ.get('TMPDIR')))
env={x:v for x,v in os.environ.items() if not x.startswith('EFS_FAULT_')}; env.update(EFS_TRANSPORT='tcp')
c=k.Cluster(work,'c',(1,2,3),env)
try:
    for i in (1,2,3): c.start(i, join=None if i==1 else 1)
    c.wait_voters((1,2,3), lambda i,v: v=={0:(1,7),2:(1,7)})
    k.place_leaders(c,3,groups=(0,2),timeout=30)
    a=k.Mount(c,1,'mntA'); d=a.path/'d'; d.mkdir()
    for i in range(N):
        (d/'v').write_bytes(b'v')
        if os.environ.get('K231_TRUNC'): (d/'v').write_bytes(b'w')  # open(O_TRUNC) of the existing file
        os.unlink(d/'v')
    rows=[x.split('k231-rows ')[1] for x in a.logp.read_text(errors='replace').splitlines() if 'k231-rows ' in x]
    for x in a.logp.read_text(errors='replace').splitlines():
        if 'k231-dump' in x: print(x[x.index('k231-dump'):])
    print('UNLINK-ROWS',N,rows)
finally:
    c.stop_all(); subprocess.run(['rm','-rf',str(work)])
