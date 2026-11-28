#!/usr/bin/env python3
"""K188: each source mutant of the owed-end rules in write.c must fail tests/test_k188_written_end.py.

Run from the repository root: python3 scripts/evidence/k188/owed_mutants.py (needs a C compiler)."""
import os, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[3]
src = (root / 'src/client/write.c').read_text()
mutants = {  # name: pairs of (text, replacement)
    'settle_drops_open': ('if (*at && !(*at)->open)', 'if (*at)', 'int drops = o && !o->open;', 'int drops = o != NULL;'),
    'no_floor': ('irecs[out].size = size > under ? size : under;', 'irecs[out].size = size; (void)under;'),
    'ignore_rank': ('(r < nfirst && size >= (*at)->open)', '(size >= (*at)->open || r > 99)'),
    'ignore_open_on_ok': ('if (!(*at)->open || (r < nfirst && size >= (*at)->open))', 'if (r < 999)'),
    'no_claim_kept': ('else if (size > (*at)->end)', 'else if (size > (*at)->end + (1u << 30))'),
    'no_grant_clamp': ('if (o && o->end > start)', 'if (o && o->end > start && !o)'),
    'floor_not_bounded_by_open': (': o->end < o->open ? o->end : o->open;', ': o->open ? o->end : 0;'),
}
survived = []
with tempfile.TemporaryDirectory(prefix='efs-k188-mut-') as d:
    for name, pairs in mutants.items():
        text = src
        for a, b in zip(pairs[::2], pairs[1::2]):
            assert text.count(a) == 1, (name, a)
            text = text.replace(a, b)
        path = Path(d) / 'write.c'
        path.write_text(text)
        rc = subprocess.run([sys.executable, str(root / 'tests/test_k188_written_end.py')], capture_output=True,
                            env=dict(os.environ, K188_WRITE_SOURCE=str(path)), timeout=120).returncode
        print(name, 'killed' if rc else 'SURVIVED', flush=True)
        survived += [] if rc else [name]
assert not survived, survived
