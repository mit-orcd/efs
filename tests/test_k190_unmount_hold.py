#!/usr/bin/env python3
"""K190 piece C, mounted: the unmount waits for a background REPORT that holds the dirty files.

tests/faults/fullwait-client (EFS_FAULT_REPORT_HOLD): the first background whole-set REPORT keeps the snapshot of 1,024
files, each one write() of three chunks, for 10 s and then fails; the first synchronous REPORT after it that has files
to carry fails too. The mount gets SIGTERM while the hold lasts. The unmount's own first REPORT finds every file in
the other REPORT's hands and returns OK at once.
Expected: the unmount keeps draining (a REPORT after the hold carries the files), the mount exits as after a clean SIGTERM (exit=15 in the driver's line), and a fresh mount
reads every file whole. On a tree whose unmount treats that first OK as done, the shutdown's last REPORT is the one
that fails, nothing is stored, and the files read back short or empty: this test is red there.
Driver: scripts/evidence/k190/many_files.py (K190_HOLD_MS). Skipped (NOTRUN) without FUSE.
"""
import os, re, subprocess, sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root / 'tests'))
import k33_daemons

if not k33_daemons.fuse_ok():
    print('K190 unmount hold: NOTRUN (FUSE unavailable)')
    raise SystemExit(0)
env = dict(os.environ, K190_HOLD_MS='10000', K190_ONE_WRITE='1', K190_HANG='170', PYTHONDONTWRITEBYTECODE='1')
out = subprocess.run([sys.executable, str(root / 'scripts/evidence/k190/many_files.py'), 'stop:1024'], cwd=root, env=env,
                     capture_output=True, text=True, timeout=240)
line = next((x for x in out.stdout.splitlines() if x.startswith('stop-1024')), '')
assert out.returncode == 0 and line, out.stdout[-2000:] + out.stderr[-2000:]
read = re.search(r"read=(\{[^}]*\})", line).group(1)
assert read == "{'ok': 1024}", line
assert 'exit=15 ' in line and 'data-loss=0' in line, line
print('K190 unmount hold: 1,024 files read back whole after the held REPORT failed, clean exit PASS')
