#!/usr/bin/env python3
"""K148: each edit of the recovery's hand-off to the finisher must fail test_txn_decision_sweep.

handoff_mutants.py TREE   (needs `make libefs.a` there; the source is restored after each edit)."""
import subprocess, sys
from pathlib import Path

tree = Path(sys.argv[1]).resolve()
path = tree / 'src/server/raft_host.c'
IF = 'if (miss.unanswered && !unnamed && now_ns() < txid_ns(&rec->t) + HOST_REC_AGE_NS)'
ADD = 'host_fin_add(h, &rec->t, &rec->parts, coord, 0);'
MUTANTS = {
    'never': (ADD, '(void)coord;'),
    'as-abort': (ADD, ADD.replace('0);', '2);')),
    'refused-too': (IF, IF.replace('miss.unanswered && ', '')),
    'unnamed-shard-too': (IF, IF.replace('!unnamed && ', '')),
    'scan-records-too': (IF, IF.replace('now_ns() < ', 'now_ns() <= ')),
}
text = path.read_text()
test = [sys.executable, 'tests/test_txn_decision_sweep.py']
bad = []
for name, (old, new) in MUTANTS.items():
    assert text.count(old) == 1, name
    try:
        path.write_text(text.replace(old, new))
        run = subprocess.run(test, cwd=tree, capture_output=True, text=True, timeout=300)
        why = [x for x in (run.stdout + run.stderr).splitlines() if 'Assertion' in x]
        print('%s: %s %s' % (name, 'killed' if why else 'SURVIVED', (why or [''])[0][-150:]))
        if not why:
            bad.append(name)
    finally:
        path.write_text(text)
run = subprocess.run(test, cwd=tree, capture_output=True, timeout=300)
print('restored rc=%d' % run.returncode)
sys.exit(1 if bad or run.returncode else 0)
