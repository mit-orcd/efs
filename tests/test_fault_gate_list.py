#!/usr/bin/env python3
"""G part 2's list: the fault-build tests, derived (docs/testing/test-plan.md, "1. Unit gate").

A test is on it when its file states the EFS_FAULTS=1 requirement and tests/budgets.tsv has a line for it, plus
the K416 lines and the PART2 marks of test_make_test_recipe.py; its other NOT_WIRED entries and EXCLUDED are left
out. Fails when a file states the requirement and is neither on the list nor excluded with a reason.
`--list` prints the commands only, one per line, for the gate."""
import ast, re, sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
STATES = re.compile(r'EFS_FAULTS(=1\b|\s+builds?\b)')
# The K416 lines of budgets.tsv; test_startup_signal states no requirement of its own.
K416 = ('tests/test_fault_units.py', 'tests/test_startup_signal.py', 'tests/test_fault_linked.py')
EXCLUDED = {
    'tests/faults/test_kv_compact_crash.c': 'source of a harness test-long builds itself',
    'tests/test_follower_bound.c': 'source of a harness test-long builds itself',
    'tests/k389_held_slice_main.c': 'main() of test_k389_held_slice.py (NOT_WIRED)',
    'tests/test_k249_slot_put_mounted.py': 'driver: needs --work and --out from a wrapper',
    'tests/live/append_failover.py': 'live driver: needs a cluster',
    'tests/live/member_stop_loop.py': 'live driver: needs a cluster',
    'tests/measure/a9_leader_placement_loopback.py': 'measurement, not a test',
    'tests/measure/k22_follower_bound.sh': 'measurement: needs a live cluster',
    'tests/measure/w23_stalled_compactor.sh': 'measurement: needs a live cluster',
    'tests/test_faults_env_ignored.py': 'checks that a plain build ignores the fault environment (part 1)',
    'tests/test_make_test_recipe.py': 'recipe check, names the requirement of other tests',
    'tests/test_fault_gate_list.py': 'this check',
    'tests/test_k272_append_second_fd.py': 'candidate group K272, no budgets.tsv line',
    'tests/test_k273_write_past_append.py': 'candidate group K273, no budgets.tsv line',
    'tests/test_k289_first_mount.py': 'candidate group K289, no budgets.tsv line',
    'tests/test_r6_k379_space_returns.py': 'run by hand, no budgets.tsv line',
    'tests/test_r6_k383_mounted_restart.py': 'run by hand, no budgets.tsv line',
    'tests/test_symlink_unlink_after_rename.py': 'run by hand, no budgets.tsv line',
}


def recipe(name):
    for node in ast.parse((root / 'tests/test_make_test_recipe.py').read_text()).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', '') == name:
            return ast.literal_eval(node.value)
    raise AssertionError(f'test_make_test_recipe.py has no {name}')


def derive():
    """(commands, excluded {file: reason}, files that state the requirement and are neither)."""
    rows = [f[0].strip() for f in (l.split('\t') for l in (root / 'tests/budgets.tsv').read_text().splitlines())
            if len(f) >= 7 and not f[0].startswith('#') and f[0] != 'command']
    marked = recipe('PART2')
    skip = dict({k: v for k, v in recipe('NOT_WIRED').items() if k not in marked}, **EXCLUDED)
    commands, excluded, unaccounted = [], {}, []
    for path in sorted(p for p in (root / 'tests').rglob('*') if p.suffix in ('.py', '.sh', '.c')):
        name = path.relative_to(root).as_posix()
        if name not in K416 and name not in marked and not STATES.search(path.read_text(errors='replace')):
            continue
        if name in skip:
            excluded[name] = skip[name]
            continue
        binary = './' + name[:-2]
        mine = [c for c in rows if name in c.split() or (path.suffix == '.c' and binary in c.split())]
        if not mine and name in marked:    # not in test-long, so no budgets.tsv line
            mine = [f'python3 {name}']
        commands += mine
        if not mine:
            unaccounted.append(name)
    return commands, excluded, unaccounted


def main():
    commands, excluded, unaccounted = derive()
    if '--list' in sys.argv[1:]:
        print('\n'.join(commands))
    else:
        for c in commands:
            print(f'part 2: {c}')
        for name, why in sorted(excluded.items()):
            print(f'excluded: {name}: {why}')
    assert not unaccounted, ('states an EFS_FAULTS=1 build, but has no tests/budgets.tsv line and no reason in '
                             'EXCLUDED or NOT_WIRED: ' + ', '.join(unaccounted))
    missing = [t for t in K416 if not any(t in c.split() for c in commands)]
    assert not missing, f'K416 lines missing from tests/budgets.tsv: {missing}'
    if '--list' not in sys.argv[1:]:
        print(f'fault gate list: {len(commands)} commands, {len(excluded)} files excluded PASS')


main()
