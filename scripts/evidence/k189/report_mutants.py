#!/usr/bin/env python3
"""K189 report path: each edit of the answer host_pub_unit_commit gives a PROTO COMMIT must fail test_k32_entry_count.

report_mutants.py TREE   (needs `make libefs.a` there; the source is restored after each edit)."""
import subprocess, sys
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
path = tree / 'src/server/raft_host.c'
READ = 'host_commit_aborted(h, &t, ish, &at, &aborted) == EFS_OK && aborted == 1;'
MUTANTS = {
    'takes-reclaimed': 'host_commit_aborted(h, &t, ish, &at, &aborted) == EFS_OK && aborted;',
    'ignores-failed-read': '(host_commit_aborted(h, &t, ish, &at, &aborted), aborted != 2);',
    'never-new-id': 'host_commit_aborted(h, &t, ish, &at, &aborted) == EFS_OK && aborted == 3;',
}
text = path.read_text()
assert text.count(READ) == 1
bad = []
for name, new in MUTANTS.items():
    try:
        path.write_text(text.replace(READ, new))
        run = subprocess.run([sys.executable, 'tests/test_k32_entry_count.py'], cwd=tree, capture_output=True,
                             text=True, timeout=300)
        why = [x for x in (run.stdout + run.stderr).splitlines() if 'Assertion' in x]
        print('%s: %s %s' % (name, 'killed' if why else 'SURVIVED', (why or [''])[0][-90:]))
        if not why:
            bad.append(name)
    finally:
        path.write_text(text)
run = subprocess.run([sys.executable, 'tests/test_k32_entry_count.py'], cwd=tree, capture_output=True, timeout=300)
print('restored rc=%d' % run.returncode)
sys.exit(1 if bad or run.returncode else 0)
