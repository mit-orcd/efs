#!/usr/bin/env python3
"""K122 liveness gate: two mounts, two writers on each (the contention that failed on 8e51cb71b: 3 to 8 EIO in 150 to 300
rewrites per writer) rewrite the same chunk, or the same 8-chunk or 2-chunk extent, of one file a fixed number of times,
every write followed by fsync. Every fsync must return 0 (a refused late image replays as a new PUT instead of failing
the caller; a refused multi-chunk record replays each refused chunk, failed on ff3d70dec with 2 EIO per writer) and the
final content is one writer's whole tagged image (whole, multi8, multi2), one writer's block (4k-same) or each writer's
block (4k-disjoint). No single call takes longer than 1 s for one chunk (a normal longest call is 0.2 s; a client that
backs off after the replay instead of before it takes 5 s) and none longer than 8 s for the multi-chunk extents. That 8 s is this test's own
bound: a write(), fsync() or close() in a wait scope has no 8 s send budget (K171); its REPORT loop ends only after 30 s
in which none of its records applied (K386). A multi-chunk writer can lose several rounds in
a row: the normal longest call is 1.2 to 1.7 s, and 3 of 40 gate runs showed one writer waiting 3.4 to 5.4 s.
Usage: test_k122_same_chunk.py [whole|4k-same|4k-disjoint|multi8|multi2]  (the 4k modes run spans over a base chunk)."""
import subprocess, sys
from pathlib import Path

mode = sys.argv[1] if len(sys.argv) > 1 else 'whole'
drv = Path(__file__).resolve().parents[1] / 'scripts/evidence/task-gb/same_chunk_writers.py'
shape = {'whole': ['whole', '250', '1'], '4k-same': ['4k-same', '150', '1'], '4k-disjoint': ['4k-disjoint', '150', '1'],
         'multi8': ['multi', '60', '8', '--chunks', '8'], 'multi2': ['multi', '120', '8', '--chunks', '2']}[mode]
args = [sys.executable, str(drv), '4', shape[0], '0', '--count', shape[1], '--check', '--max-call', shape[2]] + shape[3:]
sys.exit(subprocess.run(args).returncode)
