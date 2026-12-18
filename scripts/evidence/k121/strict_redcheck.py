#!/usr/bin/env python3
"""K121 strict-exit red check: a runner is strict only if a "test" that fails for a reason of its own is not a kill.

usage (inside a Linux tree that builds): python3 scripts/evidence/k121/strict_redcheck.py RUNNER.py
Loads RUNNER (guard_mutants.py of any commit), adds one no-op mutant (the replaced text is identical) whose named
"test" is `python3 -c 'sys.exit(2)'` (a harness-style failure, no assertion, also failing on the clean tree), runs only
that mutant and prints the runner's exit code. A strict runner exits 1 (control failed on the clean tree); the old
runner counted any nonzero rc as KILLED and exits 0. Exit of this script: 0 when the runner exited 1 (strict), 3 when it
exited 0 (not strict)."""
import importlib.util, sys
spec = importlib.util.spec_from_file_location('runner', sys.argv[1])
m = importlib.util.module_from_spec(spec)
sys.argv = [sys.argv[1], '--only', 'noop-mutant-harness-failure']
spec.loader.exec_module(m)
old = 'if (memcmp(dg, cmp->digest, sizeof(dg)))'
m.MUTANTS[:] = [('noop-mutant-harness-failure', m.PINS, old, old,
                 ('tests/test_txn', ['python3', '-c', 'import sys; sys.exit(2)']), 'nothing: not an assertion')]
rc = m.main()
print(f'runner exit {rc}: ' + ('STRICT' if rc == 1 else 'NOT STRICT (a failure without an assertion was called a kill)'))
sys.exit(0 if rc == 1 else 3)
