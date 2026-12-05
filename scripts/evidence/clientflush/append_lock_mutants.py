#!/usr/bin/env python3
"""clientflush piece 3: each mutant of the per-inode append lock must fail tests/test_append_lock_per_inode.py.

The mutated efs_fuse module is written to a temporary file and handed to the test through
EFS_FUSE_SOURCE; the tree is not changed. A build error counts as survived.
Usage: append_lock_mutants.py [ROUNDS]   (EFS_TEST_SANITIZE=1 / EFS_TEST_TSAN=1 build each under a sanitizer)
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(root / 'tests'))
import csrc  # noqa: E402

FIND = '    while (e && e->ino != ino)\n        e = e->next;\n'
MUTANTS = {
    # one entry per bucket again: the first entry found serves every inode of the bucket
    'key back to the bucket': [(FIND, '    (void)ino;\n', 2)],
    # a second taker of an existing entry does not raise the share: the first release frees it under him
    'share not raised on a find': [('    if (e)\n        e->shares++;\n', '    if (e && !e->shares)\n        e->shares++;\n', 1)],
    # a refused or BUSY take keeps its share: the entry is never freed
    'share kept on the refused exit': [('    if (rc != EFS_OK)\n        append_ent_drop(e);\n', '    (void)0;\n', 1)],
    # the release keeps its share
    'share kept on release': [('    efs_buf_pressure_unlock(&e->q);\n    append_ent_drop(e);\n',
                               '    efs_buf_pressure_unlock(&e->q);\n', 1)],
}

src = csrc.module('efs_fuse')
rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 1
bad = 0
for name, edits in MUTANTS.items():
    text = src
    for old, new, count in edits:
        assert text.count(old) == count, (name, old, text.count(old))
        text = text.replace(old, new)
    res = []
    for _ in range(rounds):
        with tempfile.TemporaryDirectory(prefix='efs-append-mut-') as d:
            f = Path(d) / 'efs_fuse.c'
            f.write_text(text)
            r = subprocess.run([sys.executable, str(root / 'tests/test_append_lock_per_inode.py')],
                               env=dict(os.environ, EFS_FUSE_SOURCE=str(f)), capture_output=True, text=True,
                               timeout=600)
        out = r.stdout + r.stderr
        res.append('SURVIVED' if r.returncode == 0 else
                   'build error' if 'error:' in r.stderr and 'program rc' not in r.stdout else 'killed')
        why = [x for x in out.splitlines() if x.startswith(('other_inode_waits', 'program rc', 'AssertionError'))
               or 'AddressSanitizer' in x or 'Assertion' in x][:3]
    k = res.count('killed')
    bad += k != rounds
    print('%-32s killed %d of %d %s | %s' % (name, k, rounds, '' if k == rounds else sorted(set(res)), ' | '.join(why)),
          flush=True)
print('mutants: %d of %d killed in every round' % (len(MUTANTS) - bad, len(MUTANTS)))
sys.exit(1 if bad else 0)
