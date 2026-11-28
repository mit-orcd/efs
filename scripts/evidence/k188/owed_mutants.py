#!/usr/bin/env python3
"""K188: each source mutant of the owed-end rules in write.c must fail tests/test_k188_written_end.py.

Run from the repository root: python3 scripts/evidence/k188/owed_mutants.py (needs a C compiler)."""
import os, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[3]
src = (root / 'src/client/write.c').read_text()
mutants = {  # name: pairs of (text, replacement)
    'close_keeps': ('if (*at)\n        report_owed_unlink(at);', 'if (*at && !*at)\n        report_owed_unlink(at);'),
    'size_makes_entry': ('    if (o && end > o->end)\n        o->end = end;\n    pthread_mutex_unlock(&g_size_owed_mu);',
                         '    pthread_mutex_unlock(&g_size_owed_mu);\n    if (!o && ino && end) {\n'
                         '        efs_client_append_reserved(ino, 0, end);\n        report_owed_add(ino, end);\n        return;\n    }\n'
                         '    pthread_mutex_lock(&g_size_owed_mu);\n    if (o && end > o->end)\n        o->end = end;\n'
                         '    pthread_mutex_unlock(&g_size_owed_mu);'),
    'no_floor': ('size > under ? size : under;', 'size; (void)under;'),
    'ignore_rank': ('(r < nfirst && size >= (*at)->open)', '(size >= (*at)->open || r > 99)'),
    'ignore_open_on_ok': ('(r < nfirst && size >= (*at)->open)', '(r < 999)'),
    'no_claim_kept': ('else if (size > (*at)->end)', 'else if (size > (*at)->end + (1u << 30))'),
    'no_grant_clamp': ('if ((*at)->end > start)', 'if ((*at)->end > start && !start && !end)'),
    'floor_not_bounded_by_open': (': o->end < o->open ? o->end : o->open;', ': o->open ? o->end : 0;'),
    'no_hold': ('if (!report_hold_file(irecs[k].ino, crecs, cseq, pcn, sent, nsent, held, nheld))\n                continue;',
                'continue;'),
    'hold_keeps_units': ('    *nsent = units;\n', '    (void)units;\n'),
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
