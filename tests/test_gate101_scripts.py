#!/usr/bin/env python3
"""The 1.0.1 gate's readers check themselves on the lines the parts write, so that a changed line is caught by make test."""
import subprocess, sys
from pathlib import Path

gate = Path(__file__).resolve().parents[1] / 'scripts/evidence/gate101'
for script in ('collect_results.py', 'p7_judge.py', 'p7_ab.py', 'k508_blocks.py', '../k518/window_reach.py'):
    subprocess.run([sys.executable, str(gate / script), '--self-check'], check=True)
subprocess.run(['bash', str(gate / 'test_gate_hooks.sh')], check=True)
subprocess.run([sys.executable, str(gate / 'test_p3_judge.py')], check=True)
subprocess.run([sys.executable, str(gate / 'test_p1_judge.py')], check=True)
