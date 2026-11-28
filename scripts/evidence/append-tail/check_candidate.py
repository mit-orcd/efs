#!/usr/bin/env python3
"""Local source-bound append candidate checks; no mounts, network or deployment.
Each child keeps its own internal deadlines; outer limit is 60 s per command.
Temporary fixture directories clean themselves; raw output is not saved.
"""
from pathlib import Path
import subprocess
import sys
root = Path(__file__).resolve().parents[3]
tests = ['append_prepared', 'append_stage_order', 'append_extent', 'pub_units', 'client_memory', 'append_reserve_budget', 'append_cohort', 'append_prepare_batch', 'append_reservation_reply', 'write_acceptance_gate', 'append_host_authority', 'atomic_append_host', 'append_session_admission', 'append_owner_guard', 'sparse_metadata', 'wb_runtime', 'write_budget', 'k122_flush_direct', 'pressure_wait_budget', 'k170_drain_scratch', 'k129_idle_appender', 'k129_dead_appender', 'k137_shared_append', 'k137_foreign_hold', 'k142_ordered_wait', 'pressure_admission', 'pressure_background', 'append_flush_budget', 'append_burst_clock', 'append_idle_publish', 'pressure_contention', 'append_lock_attribution']
commands = [[sys.executable, 'tests/test_' + name + '.py'] for name in tests]
commands += [[sys.executable, 'tests/test_append_prepared.py', option]
             for option in ('--sanitize', '--mutations')]
commands += [[sys.executable, 'scripts/evidence/append-tail/order_probe.py']]
incomplete = []
for command in commands:
    result = subprocess.run(command, cwd=root, capture_output=True, text=True, timeout=60)
    skipped = 'SKIP' in result.stdout or 'NOTRUN' in result.stdout
    if skipped: incomplete.append(command)
    if result.stdout: sys.stdout.write(result.stdout)
    print(('NOTRUN' if skipped else 'PASS' if result.returncode == 0 else 'FAIL') + ': ' + ' '.join(command[1:]), flush=True)
    if result.returncode:
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        raise SystemExit(result.returncode)
print(f'{"INCOMPLETE" if incomplete else "PASS"}: {len(commands)} commands; {len(incomplete)} skipped; broader qualification separate')
raise SystemExit(3 if incomplete else 0)
