#!/usr/bin/env python3
"""K189 report path: each edit of the answer host_pub_unit_commit gives a PROTO COMMIT must fail test_k32_entry_count.

report_mutants.py TREE   (needs `make libefs.a` there; the source is restored after each edit)."""
import subprocess, sys
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
path = tree / 'src/server/raft_host.c'
READ = 'host_commit_aborted(h, &t, ish, &hh, &aborted) == EFS_OK && aborted == 1;'
# host_commit_aborted's own refusal of a failed ReadIndex: the failed-read publication case alone kills its removal
FAILED = 'if (rc != EFS_OK)\n        return rc;\n    rc = efs_txn_decision_get(h->kv, coord, t, &decision);'
MUTANTS = {
    'takes-reclaimed': (READ, 'host_commit_aborted(h, &t, ish, &hh, &aborted) == EFS_OK && aborted;'),
    'new-id-unless-reclaimed': (READ, '(host_commit_aborted(h, &t, ish, &hh, &aborted), aborted != 2);'),
    'never-new-id': (READ, 'host_commit_aborted(h, &t, ish, &hh, &aborted) == EFS_OK && aborted == 3;'),
    'failed-read-reads-record': (FAILED, FAILED.replace('return rc;', 'rc = EFS_OK;')),
}
text = path.read_text()
bad = []
for name, (old, new) in MUTANTS.items():
    assert text.count(old) == 1, name
    try:
        path.write_text(text.replace(old, new))
        run = subprocess.run([sys.executable, 'tests/test_k32_entry_count.py'], cwd=tree, capture_output=True,
                             text=True, timeout=300)
        why = [x for x in (run.stdout + run.stderr).splitlines() if 'Assertion' in x]
        print('%s: %s %s' % (name, 'killed' if why else 'SURVIVED', (why or [''])[0][-150:]))
        if not why:
            bad.append(name)
    finally:
        path.write_text(text)
run = subprocess.run([sys.executable, 'tests/test_k32_entry_count.py'], cwd=tree, capture_output=True, timeout=300)
print('restored rc=%d' % run.returncode)
sys.exit(1 if bad or run.returncode else 0)
