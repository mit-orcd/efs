#!/usr/bin/env python3
"""K386, the red-before of alpha 1.1 (D159): multi8 with its 8 s bound. Four writers on two mounts rewrite one 8-chunk
extent, each write followed by fsync; every call must return 0 within 8 s. RED on devel under load (one writer's REPORT
is refused while the others publish: 7 to 23 s with eight copies at once), green alone. By hand, not in the gate, where
test_k122_same_chunk.py multi8 keeps the content and errno guard: from a tree with tests/faults/efsd, efs-fuse and
efs-mgmt built, EFS_STORE_ROOT=<run dir> TMPDIR=<run dir> python3 tests/test_k386_multi8_bound.py
(eight at once: scripts/evidence/k386/eight.sh)."""
import subprocess, sys
from pathlib import Path

drv = Path(__file__).resolve().parents[1] / 'scripts/evidence/task-gb/same_chunk_writers.py'
sys.exit(subprocess.run([sys.executable, str(drv), '4', 'multi', '0', '--count', '60', '--chunks', '8', '--check',
                         '--max-call', '8']).returncode)
