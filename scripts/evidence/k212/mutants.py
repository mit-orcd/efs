#!/usr/bin/env python3
"""mutants.py: the deliberately broken builds of the K212 change, one exact replacement each in src/client/read.c.

mutants.py NAME   write that replacement into the tree's read.c (then build and run what should fail; restore by
                  copying read.c back).
mutants.py        for every name: apply, run the four cache unit tests, say which fail, restore.

Run from the root of the tree."""
import subprocess, sys
from pathlib import Path

WHOLE = 'int whole = !efs_dcache_overlay(job->ino, job->ci, job->chunk, chunk_size) && observed_key;'
OVERLAY = 'efs_dcache_overlay(job->ino, job->ci, job->chunk, chunk_size); '
MUTANTS = {
    'whole-always': (WHOLE, OVERLAY + 'int whole = observed_key != 0;'),
    'whole-never': (WHOLE, OVERLAY + 'int whole = 0;'),
    'writer-put': ('rdcache_put_inner(ino, ci, buf, len, 1, key, 0)', 'rdcache_put_inner(ino, ci, buf, len, 1, key, 1)'),
    'skip-always': ('else if (published == cached_key)', 'else if (1)'),
    'put-drops-mark': ('    e->published = published;\n', '    (void)published;\n'),
    'put-marks-all': ('    e->published = published;\n', '    e->published = 1; (void)published;\n'),
    'hit-says-marked': ('*published = e->published ? tg : 0;', '*published = tg;'),
}
UNITS = ('test_k185_read', 'test_get_pool_budget', 'test_fence_read', 'test_rdcache_steal')

read_c = Path('src/client/read.c')
good = read_c.read_text()


def apply(name):
    old, new = MUTANTS[name]
    assert good.count(old) == 1, f'{name}: not applied, wanted exactly one {old!r}'
    read_c.write_text(good.replace(old, new))


if len(sys.argv) > 1:
    apply(sys.argv[1])
else:
    survivors = []
    try:
        for name in MUTANTS:
            apply(name)
            killed = [t for t in UNITS
                      if subprocess.run([sys.executable, f'tests/{t}.py'], capture_output=True, timeout=300).returncode]
            print(f'{name}: ' + ('fails ' + ' '.join(killed) if killed else 'SURVIVES'), flush=True)
            survivors += [] if killed else [name]
    finally:
        read_c.write_text(good)
    sys.exit(1 if survivors else 0)
