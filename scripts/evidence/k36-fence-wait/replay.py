#!/usr/bin/env python3
"""Replay recovery-status publication between polls, without starting daemons.

Run with --source-root <checkout> to compare the old and corrected K36 tests.
Compile their actual wait function, call and following assertion, excluding
module startup (which mounts FUSE). A fake clock preserves each wait's default
deadline and poll interval without sleeping. No private capture is required.
"""
import argparse
import ast
from pathlib import Path
from types import SimpleNamespace


def exercise(root, name, waiter, reader):
    path = root / 'tests' / name
    tree = ast.parse(path.read_text(), filename=str(path))
    wait = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == waiter)
    body = next(n.body for n in tree.body if isinstance(n, ast.Try))
    calls = [(i, n) for i, n in enumerate(body) if isinstance(n, ast.Assign)
             and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Name)
             and n.value.func.id == waiter and any(isinstance(a, ast.Lambda)
             and 'fence' in ast.unparse(a) for a in n.value.args)]
    assert len(calls) == 1, (name, calls)
    index, call = calls[0]
    assertion = body[index + 1]
    assert isinstance(assertion, ast.Assert), name
    code = compile(ast.Module(body=[wait, call, assertion], type_ignores=[]), str(path), 'exec')
    held = dict(state='running', phase='fence', reason='held by EFS_FAULT_RECOVERY_HOLD_FILE')
    entering = dict(held, reason='')
    cases = {
        'phase published before reason': ([dict(entering, phase='metadata'), entering, held], True),
        'already held': ([held], True),
        'hold never published': ([entering], False),
        'wrong phase': ([dict(held, phase='metadata')], False),
        'already verified': ([dict(held, state='verified')], False),
        'failed recovery': ([dict(held, state='failed')], False),
        'different hold': ([dict(held, reason='held by another fault')], False),
    }
    for label, (samples, accept) in cases.items():
        now, reads = [0.0], [0]
        def sleep(seconds):
            now[0] += seconds
        def read(c, i):
            st = samples[min(reads[0], len(samples) - 1)].copy()
            reads[0] += 1
            return (st, repr(st)) if reader == 'status' else st
        scope = dict(time=SimpleNamespace(time=lambda: now[0], sleep=sleep),
                     c=SimpleNamespace(last_run=lambda i: 'synthetic status replay'),
                     **{reader: read})
        try:
            exec(code, scope)
        except AssertionError:
            assert not accept, (name, label, reads[0], now[0])
            # A rejection must reach the original timeout, not fail immediately
            # in the following assertion after accepting an intermediate state.
            deadline = ast.literal_eval(wait.args.defaults[-1])
            assert deadline <= now[0] < deadline + .31, (name, label, now[0])
        else:
            assert accept and scope['st'] == held, (name, label, scope['st'])
            assert reads[0] == len(samples), (name, label, reads[0])
        print(f'PASS {name}: {label}; polls={reads[0]} simulated_seconds={now[0]:.1f}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, default=Path(__file__).resolve().parents[3])
    args = parser.parse_args()
    exercise(args.source_root, 'test_k36_recovery.py', 'wait_status', 'status')
    exercise(args.source_root, 'test_k36_segment_recovery.py', 'wait_recovery', 'recovery')
