#!/usr/bin/env python3
"""K188: each source mutant of the owed-end rules in write.c must fail tests/test_k188_written_end.py.

Run from the repository root: python3 scripts/evidence/k188/owed_mutants.py (needs a C compiler)."""
import os, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[3]
src = (root / 'src/client/write.c').read_text()
mutants = {  # name: pairs of (text, replacement)
    'close_keeps': ('if (*at)\n        report_owed_unlink(at);', 'if (*at && !*at)\n        report_owed_unlink(at);'),
    'nothing_claimed': ('o->claimed = size;', ';'),
    'nothing_kept': ('o->end = o->claimed;', ';'),
    'end_survives_cut': ('(*at)->end = (*at)->claimed = 0;', '(*at)->claimed = 0;'),
    'claim_survives_cut': ('(*at)->end = (*at)->claimed = 0;', '(*at)->end = 0;'),
    'late_grant_resets': ('else if (epoch > (*at)->epoch)', 'else if (epoch != (*at)->epoch)'),
    'epoch_not_sent': ('*epoch = end ? o->epoch : 0;', '*epoch = 0;'),
    'owed_not_sent': ('irecs[out].owed_end = owed;', 'irecs[out].owed_end = 0;'),
    'owed_capped': ('irecs[out].owed_end = owed;', 'irecs[out].owed_end = owed < cap[out] ? owed : cap[out];'),
    'owed_alone_held': ('if (carried && !end && !owed)', 'if (carried && !end)'),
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
