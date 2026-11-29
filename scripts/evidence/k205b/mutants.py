#!/usr/bin/env python3
"""python3 mutants.py <tree>: every mutant of efs_client_conn_await_reply's RDMA arm must fail
`tests/test_node_waiter_cut.py rdma`. Works on copies of tests/, include/ and src/ under a temporary directory.
Linux. Exit 0 when the unchanged source passes and every mutant is killed."""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
MUTANTS = {
    'rdma-left-out (devel)': ('if (idx < 0 || !conn || conn->fd < 0)', 'if (idx < 0 || !conn || conn->rc || conn->fd < 0)'),
    'no-control-socket-poll': ('{{.fd = conn->fd, .events = POLLIN}, {.fd = -1,',
                               '{{.fd = conn->rc ? -1 : conn->fd, .events = POLLIN}, {.fd = -1,'),
    'no-completion-fd-poll': ('int ready = poll(pfd, 2, (int)wait);', 'int ready = poll(pfd, 1, (int)wait);'),
    'leaves-on-any-wake': ('if ((ready > 0 && !conn->rc) ||', 'if (ready > 0 ||'),
    'no-repost-step': ('if (step >= 0 && step < wait)', 'if (step >= 0 && step > wait)'),
}
ok = True
for name, change in [('unchanged', None)] + list(MUTANTS.items()):
    with tempfile.TemporaryDirectory(prefix='efs-k205b-mut-', dir=os.environ.get('TMPDIR')) as d:
        for sub in ('tests', 'include', 'src'):
            shutil.copytree(tree / sub, Path(d) / sub, symlinks=True,
                            ignore=shutil.ignore_patterns('*.o', '__pycache__'))
        if change:
            p = Path(d) / 'src/client/node_cache.c'
            s = p.read_text()
            assert s.count(change[0]) == 1, name
            p.write_text(s.replace(*change))
        q = subprocess.run([sys.executable, str(Path(d) / 'tests/test_node_waiter_cut.py'), 'rdma'],
                           capture_output=True, text=True, timeout=200)
        passed = q.returncode == 0
        why = '' if passed else ([x for x in q.stderr.splitlines() if 'ssert' in x] or [q.stderr[-300:]])[-1]
        if change:
            ok &= not passed
            print(f"mutant {name}: {'SURVIVED' if passed else 'killed'} {why[:200]}", flush=True)
        else:
            ok &= passed
            print(f"unchanged source: {'PASS' if passed else 'FAIL ' + q.stderr[-2000:]}", flush=True)
print('MUTANTS', 'PASS' if ok else 'FAIL')
sys.exit(0 if ok else 1)
