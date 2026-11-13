#!/usr/bin/env python3
"""K137: healthy mounts appending to shared O_APPEND files must not stall or fail.

3 mounts x 4 threads x 4 files, one 4 KiB record per write for 4 s, no fault. On devel 5 of 5 runs
failed (intel2, Nov 13) with EIO after the ~26 s reserve loop (waiting appends pinned the 16-slot identity window while
the owners that had to publish waited for a slot; docs/status/2026-11/k137-shared-append-stall-20261113.md).
With the foreign-OPEN status the waiting append fences its identity and waits without a slot. The driver
also reads every file from every mount and requires every record exactly once.
Three loopback daemons, three efs-fuse mounts, about 15 s; make test-long.
"""
import os, subprocess, sys
from pathlib import Path
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
from k33_daemons import fuse_ok  # noqa: E402


def main():
    if not fuse_ok():
        print('k137 shared append: SKIP (no /dev/fuse, fusermount3 or efs-fuse)')
        return 0
    r = subprocess.run([sys.executable, str(root / 'scripts/evidence/task-gh/k137_shared.py'),
                        '--mounts', '3', '--threads', '4', '--files', '4', '--seconds', '4'],
                       capture_output=True, text=True, timeout=240)
    verdict = [l for l in r.stdout.splitlines() if 'VERDICT' in l or 'data check' in l or 'failed calls' in l]
    assert r.returncode == 0 and any(l.endswith('VERDICT PASS') for l in verdict), r.stdout[-3000:] + r.stderr[-2000:]
    print('k137 shared append: PASS (3 mounts x 4 threads x 4 files, no error, every record exactly once from every mount)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
