#!/usr/bin/env python3
"""clientflush piece 2: each mutant of the PUT window by chunk must fail tests/test_put_window_chunk.py.

The mutated file is written to a temporary directory and handed to the test through its
source variable (PUT_WINDOW_SOURCE, EFS_WRITE_SOURCE, EFS_READ_SOURCE); the tree is not
changed. A build error counts as survived. Usage: put_window_mutants.py [ROUNDS]
"""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
PW, WR, RD = 'src/client/put_window.c', 'src/client/write.c', 'src/client/read.c'
VAR = {PW: 'PUT_WINDOW_SOURCE', WR: 'EFS_WRITE_SOURCE', RD: 'EFS_READ_SOURCE'}
MUTANTS = {
    'overlap always false': (PW, 'if (w->ino != ino || w->ci < ci0 || w->ci > ci_last)',
                             'if ((void)ino, (void)ci0, (void)ci_last, 1)'),
    'overlap always true (inode only)': (PW, 'if (w->ino != ino || w->ci < ci0 || w->ci > ci_last)',
                                         'if ((void)ci0, (void)ci_last, w->ino != ino)'),
    'last chunk excluded': (PW, 'w->ci > ci_last)', 'w->ci >= ci_last)'),
    'close ignores the chunk': (PW, 'if (w->ino != ino || w->ci != ci || w->watch.rec != rec)',
                                'if ((void)ci, w->ino != ino || w->watch.rec != rec)'),
    'reader range from the first byte only': (PW, 'last = (offset + size - 1) / cs;', 'last = offset / cs;'),
    'steal opens chunk 0': (WR, 'int window_rc = put_win_open(ino, ci, *seq_out);', 'int window_rc = put_win_open(ino, 0, *seq_out);'),
    'completion closes chunk 0': (WR, 'put_win_close(job->ino, job->ci);', 'put_win_close(job->ino, 0);'),
    'read() line names no range': (RD, 'efs_dcache_put_win_wait(ino, data_chunk_size(), offset, size)',
                                   'efs_dcache_put_win_wait(ino, 0, offset, size)'),
    'zero-copy line names no range': (RD, 'efs_dcache_put_win_wait(ino, cs, offset, size)',
                                      'efs_dcache_put_win_wait(ino, cs, offset, 0)'),
}


def run(name, path, old, new):
    src = (root / path).read_text()
    if src.count(old) != 1:
        return 'not applied'
    with tempfile.TemporaryDirectory(prefix='efs-pw-mut-') as d:
        f = Path(d) / Path(path).name
        f.write_text(src.replace(old, new))
        env = dict(os.environ, **{VAR[path]: str(f)})
        r = subprocess.run([sys.executable, str(root / 'tests/test_put_window_chunk.py')], env=env,
                           capture_output=True, text=True, timeout=120)
    if r.returncode == 0:
        return 'SURVIVED'
    return 'build error' if 'error:' in r.stderr and 'Assertion' not in r.stderr else 'killed'


rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 1
bad = 0
for name, (path, old, new) in MUTANTS.items():
    res = [run(name, path, old, new) for _ in range(rounds)]
    k = res.count('killed')
    bad += k != rounds
    print('%-40s killed %d of %d %s' % (name, k, rounds, '' if k == rounds else sorted(set(res))), flush=True)
print('mutants: %d of %d killed in every round' % (len(MUTANTS) - bad, len(MUTANTS)))
sys.exit(1 if bad else 0)
