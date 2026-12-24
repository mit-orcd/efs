#!/usr/bin/env python3
"""The 1.0.1 gate's readers check themselves on the lines the parts write, so that a changed line is caught by make test."""
import subprocess, sys
from pathlib import Path

gate = Path(__file__).resolve().parents[1] / 'scripts/evidence/gate101'
checks = [[sys.executable, str(gate / script), '--self-check']
          for script in ('collect_results.py', 'p7_judge.py', 'p7_ab.py', 'k508_blocks.py',
                         '../k518/window_reach.py')]
checks += [['bash', str(gate / 'test_gate_hooks.sh')], ['bash', str(gate / 'test_gate_rdma.sh')], [sys.executable, str(gate / 'test_p3_judge.py')]]
checks += [[sys.executable, str(gate / 'test_p1_judge.py')], ['bash', str(gate / 'test_pair_load_checks.sh')]]
for check in checks:
    # their output only on failure: a passing command's text with a verdict word in it is counted as not run
    r = subprocess.run(check, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if r.returncode:
        sys.exit('%s: rc %d\n%s' % (' '.join(check), r.returncode, r.stdout))
print('PASS: gate101 readers check themselves (%d)' % len(checks))
