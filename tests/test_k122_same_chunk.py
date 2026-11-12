#!/usr/bin/env python3
"""K122 liveness gate: two mounts, two writers on each (the contention that failed on 8e51cb71b: 3 to 8 EIO in 150 to 300
rewrites per writer) rewrite the same chunk of one file a fixed number of times, every write followed by fsync. Every fsync must return 0 (a refused late image replays as a new PUT instead of failing the caller)
and the final content is one writer's whole image (whole), one writer's block (4k-same) or each writer's block
(4k-disjoint). Usage: test_k122_same_chunk.py [whole|4k-same|4k-disjoint]  (the 4k modes run spans over a base chunk)."""
import subprocess, sys
from pathlib import Path

mode = sys.argv[1] if len(sys.argv) > 1 else 'whole'
drv = Path(__file__).resolve().parents[1] / 'scripts/evidence/task-gb/same_chunk_writers.py'
count = '250' if mode == 'whole' else '150'
sys.exit(subprocess.run([sys.executable, str(drv), '4', mode, '0', '--count', count, '--check']).returncode)
