#!/usr/bin/env python3
"""K122 liveness gate: two mounts, two writers on each (the contention that failed on 8e51cb71b: 3 to 8 EIO in 150 to 300
rewrites per writer) rewrite the same chunk, or the same 8-chunk or 2-chunk extent, of one file a fixed number of times,
every write followed by fsync. Every fsync must return 0 (a refused late image replays as a new PUT instead of failing
the caller; a refused multi-chunk record replays each refused chunk, failed on ff3d70dec with 2 EIO per writer) and the
final content is one writer's whole tagged image (whole and the multi modes), one writer's block (4k-same) or each writer's
block (4k-disjoint). No single call takes longer than 1 s for one chunk (a normal longest call is 0.2 s; a client that
backs off after the replay instead of before it takes 5 s). For the multi-chunk extents no single call takes longer than
8 s with one writer (multi8-1w) or in multi2. multi8 (four writers on two mounts) has no time bound
(D159): every call returns 0, the contents are one writer's and the replicas identical, and the longest call is printed.
Its REPORT loop loses round after round to the other writers (K386: up to 23 s on a loaded host, 3 s alone); the 8 s
cells, with four writers and with two (under load two writers pass 8 s too), are tests/test_k386_multi8_bound.py, by hand.
multi8 makes 40 rewrites a writer, the other multi-chunk cells and the by-hand cells 60: 60 did not fit its 25 s gate
budget (24.5 to 28.5 s at 8 jobs, Dec 23). The failure it guards gave 2 EIO in each writer over 60, so about 5 in 160.
Usage: test_k122_same_chunk.py [whole|4k-same|4k-disjoint|multi8|multi8-1w|multi2]  (the 4k modes run spans over a base chunk)."""
import subprocess, sys
from pathlib import Path

mode = sys.argv[1] if len(sys.argv) > 1 else 'whole'
drv = Path(__file__).resolve().parents[1] / 'scripts/evidence/task-gb/same_chunk_writers.py'
# writers, driver mode, rewrites each, longest call allowed (None: printed, not judged), driver options
shape = {'whole': ['4', 'whole', '250', '1'], '4k-same': ['4', '4k-same', '150', '1'],
         '4k-disjoint': ['4', '4k-disjoint', '150', '1'], 'multi8': ['4', 'multi', '40', None, '--chunks', '8'],
         'multi8-1w': ['1', 'multi', '60', '8', '--chunks', '8'],
         'multi2': ['4', 'multi', '120', '8', '--chunks', '2']}[mode]
writers, kind, count, bound = shape[:4]
args = [sys.executable, str(drv), writers, kind, '0', '--count', count, '--check'] + shape[4:]
args += ['--max-call', bound] if bound else []
sys.exit(subprocess.run(args).returncode)
