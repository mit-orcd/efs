#!/usr/bin/env python3
# K485/K482 mounted loops: three members and two mounts on one host, TCP. argv: TREE NAME K473_LOAD SERVE_COND
# TREE is a tree built with `make test-bins tests/faults/efsd`; K473_LOAD is scripts/evidence/k473/k473_load.c of claude/fix-k473, built
# with `gcc -O2 -pthread`; SERVE_COND is serve_cond.py beside this file. TMPDIR and EFS_STORE_ROOT must be under
# /data1/efs/runs/<run>, so that the mounts land under /data1/efs/mounts/<run>.
import os, subprocess, sys, tempfile
from pathlib import Path
tree, name, loader, serve = sys.argv[1:5]
sys.path.insert(0, tree + '/tests')
import k33_daemons as k
work = Path(tempfile.mkdtemp(prefix='efs-k485-', dir=os.environ['TMPDIR']))
env = {x: v for x, v in os.environ.items() if not x.startswith('EFS_FAULT_')}
env['EFS_TRANSPORT'] = 'tcp'
c = k.Cluster(work, 'c', (1, 2, 3), env)
try:
    for i in (1, 2, 3):
        c.start(i, join=None if i == 1 else 1, quota='16G')
    c.wait_voters((1, 2, 3), lambda i, v: v == {0: (1, 7), 2: (1, 7)})
    a, b = k.Mount(c, 1, 'a'), k.Mount(c, 2, 'b')
    print('serve_cond rc=%d' % subprocess.run([sys.executable, serve, str(a.path), str(b.path), name], timeout=1800).returncode, flush=True)
    for mode in ('trunc0', 'trunchalf', 'newfile', 'lag0'):
        r = subprocess.run([loader, '60', 'eof', mode, str(a.path / ('l-' + mode)), str(b.path / ('l-' + mode))],
                           capture_output=True, text=True, timeout=600)
        log = a.logp.read_text(errors='replace')
        print('k473_load %s %s rc=%d reply-eio=%d %s' % (name, mode, r.returncode, log.count('reply-eio'), r.stdout.strip()), flush=True)
    print('LOOPS_DONE', name)
finally:
    c.stop_all()
