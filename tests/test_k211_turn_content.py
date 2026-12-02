#!/usr/bin/env python3
"""K211 piece 2, mounted: after runs in which writer turns happened, both writers' bytes are intact.

Runs scripts/evidence/k190/append_beside.py (three members, split leaders, mount A pwrite()s 1 MiB and fsync()s, mount B
O_APPEND write()s 4 KiB, EFS_RAFT_DBG on) for 15 s in each of `past` and `below` with 4 write()s per fsync(). The script's
own check reads every finished file through mount C: A's ranges exact, 4096 'b' bytes for every write() B returned, zeros
elsewhere (no hole, no lost or doubled record). Required here: exit 0, no bad file, at least one file compared, and at least
one `k211 turn` line in the members' logs (a writer's turn was taken: the run exercised the code).
Skipped (NOTRUN, exit 0) without /dev/fuse, fusermount3 or efs-fuse. Needs a built efsd, efs-fuse, efs-mgmt in the tree root.
"""
import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from k33_daemons import fuse_ok  # noqa: E402

for b in ('efsd', 'efs-fuse', 'efs-mgmt'):
    if not (root / b).exists():
        sys.exit(f'{b} missing: run make first')
if not fuse_ok():
    print('K211 turn content: NOTRUN (no /dev/fuse, fusermount3 or efs-fuse)')
    sys.exit(0)
work = Path(tempfile.mkdtemp(prefix='efs-k211c-', dir=os.environ.get('TMPDIR')))
try:
    for shape in ('past', 'below'):
        trace = work / shape
        trace.mkdir()
        env = dict(os.environ, EFS_RAFT_DBG='1', K204_LEADERS='1,3', K211_B_WRITES='4', K190_KEEP='1',
                   K190_TRACE=str(trace), TMPDIR=str(work))
        r = subprocess.run([sys.executable, str(root / 'scripts/evidence/k190/append_beside.py'), '15', shape],
                           cwd=root, env=env, capture_output=True, text=True, timeout=200)
        m = re.search(r"shape %s (\{.*?\}) first bad: (\[.*?\])" % shape, r.stdout)
        assert r.returncode == 0 and m, (shape, r.returncode, r.stdout[-600:], r.stderr[-300:])
        assert m.group(2) == '[]', (shape, 'bad file', m.group(2))
        assert "'compared': 0" not in m.group(1), (shape, 'nothing compared', m.group(1))
        turns = sum(f.read_text(errors='replace').count('k211 turn ino=') for f in trace.glob('member*.log'))
        assert turns > 0, (shape, 'no writer turn was taken in the run')
        print('[k211 content] %s: %s, %d turns, content intact' % (shape, m.group(1)[:90], turns))
    print('K211 turn content: both writers\' bytes intact after runs with turns PASS')
finally:
    shutil.rmtree(work, ignore_errors=True)
