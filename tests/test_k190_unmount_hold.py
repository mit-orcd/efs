#!/usr/bin/env python3
"""K190 piece C, mounted: the unmount waits for REPORTs, and its own are not cut at 8 s.

tests/faults/fullwait-client (EFS_FAULT_REPORT_HOLD). Three cases, `hold` (the default) in `make test-long`, `slow` and `loss` by hand (57 and 38 s alone on intel2, results on the page) of 800, 1,024 and 256 files, each one write() of three chunks, a
mount that gets SIGTERM:
  hold   the first background whole-set REPORT keeps the files for 4 s and fails; the first synchronous REPORT after it
         with files fails too; SIGTERM arrives during the hold. The unmount's own first REPORT finds every file in the
         other REPORT's hands and returns OK at once. Expected: it keeps draining, a fresh mount reads every file whole,
         no loss line, the drain did not give up. On a tree whose unmount treats that first OK as done (devel's main.c)
         files read back short: the case is red there.
  slow   every synchronous whole-set REPORT takes 14 ms for each record before it is sent: a REPORT of 768 records takes
         more than 8 s. Expected: all files whole, no loss line. With a fixed 8 s for each attempt (no wait scope) every
         attempt fails and the unmount gives up after 30 s.
  loss   every synchronous REPORT after the hold fails: the drain gives up after 30 s.
         Expected: one UNMOUNT DATA LOSS line, files short.
The driver's exit=15 only says SIGTERM ended the daemon; data-loss= and read= are the checks. Only an unmount through
umount(2) or fusermount gives exit status 1 for a loss, and umount(2) itself returns 0.
Driver: scripts/evidence/k190/many_files.py. Skipped (NOTRUN) without FUSE.
"""
import os, re, subprocess, sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / 'tests'))
import k33_daemons

if not k33_daemons.fuse_ok():
    print('K190 unmount hold: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)


def run(case, files, **extra):
    env = dict(os.environ, K190_ONE_WRITE='1', K190_HANG='170', PYTHONDONTWRITEBYTECODE='1', **extra)
    out = subprocess.run([sys.executable, str(root / 'scripts/evidence/k190/many_files.py'), f'stop:{files}'], cwd=root,
                         env=env, capture_output=True, text=True, timeout=400)
    line = next((x for x in out.stdout.splitlines() if x.startswith(f'stop-{files}')), '')
    if 'NOTRUN' in out.stdout and not line:
        return None, None
    assert out.returncode == 0 and line, out.stdout[-2000:] + out.stderr[-2000:]
    return line, re.search(r"read=(\{[^}]*\})", line).group(1)


mode = sys.argv[1] if len(sys.argv) > 1 else 'hold'
if mode == 'loss':
    line, read = run('loss', 256, K190_HOLD_MS='2500', K190_FAIL_SYNC='100000')
    assert 'data-loss=1 ' in line and "'ok': 256" not in read, line
    print('K190 unmount loss: one UNMOUNT DATA LOSS line, files short PASS')
elif mode == 'slow':
    line, read = run('slow', 1024, K190_SLOW_MS='14')
    assert read == "{'ok': 1024}" and 'data-loss=0' in line and 'gave-up=0' in line, line
    assert not re.search(r'slow-reports=0 ', line), line
    print('K190 unmount, slow store: 1,024 files read back whole, no loss line PASS')
else:
    assert mode == 'hold', mode
    line, read = run('hold', 800, K190_HOLD_MS='4000')
    if line is None:   # the driver's NOTRUN line: the trigger never took the files, so this is not a pass
        print('K190 unmount hold: NOTRUN (no background REPORT took the files: the hold precondition was not reached)')
        raise SystemExit(0)
    assert read == "{'ok': 800}" and 'data-loss=0' in line and 'gave-up=0' in line, line
    print('K190 unmount hold: 800 files read back whole, no loss line PASS')
