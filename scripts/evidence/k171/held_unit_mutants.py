#!/usr/bin/env python3
"""K171: every mutant of report_dirty_ino_complete's held-unit deadlines, of the wait for a unit's writers
and of the unit gate must fail the test named with it."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
source = (root / 'src/client/write.c').read_text()
DEADLINE = root / 'tests/test_k171_held_unit_deadline.py'
GATE = root / 'tests/test_k171_unit_gate.py'

MUTANTS = {
    'held leg stays under the REPORT 8 s': (
        '        else if (outer)\n            efs_client_rpc_set_deadline_ms(outer);\n', ''),
    'no new 8 s after the flush': (
        '                efs_client_rpc_set_deadline_ms(deadline < outer ? deadline : outer);\n', ''),
    'new 8 s not clipped': (
        'efs_client_rpc_set_deadline_ms(deadline < outer ? deadline : outer);',
        'efs_client_rpc_set_deadline_ms(deadline);'),
    'allowance not renewed with the new REPORT': (
        '                completion_deadline = deadline + efs_client_rpc_resolve_budget_ms();\n'
        '                if (outer < completion_deadline)',
        '                if (outer < completion_deadline)'),
    'allowance not clipped': (
        '                if (outer < completion_deadline)\n                    completion_deadline = outer;\n', ''),
    'receipt recovery put under the caller deadline': (
        '            efs_client_rpc_set_deadline_ms(completion_deadline);\n        else if (outer)',
        '            efs_client_rpc_set_deadline_ms(outer);\n        else if (outer)'),
    'a caller without a deadline is unbounded': (
        '        else if (outer)\n', '        else\n'),
    'gate: a whole-mount or unscoped REPORT raises one': (
        'if (applied && only_ino && !gate.up)', 'if (!gate.up)'),
    'gate: never raised': (
        '                unit_gate_raise(&gate, only_ino);', '                (void)0;', GATE),
    'gate: left up after the loop': (
        '    unit_gate_drop(&gate);\n    if (applied)', '    if (applied)'),
    'gate: the retry shapes without it': (
        '            t_unit_gate = &gate;\n', '', GATE),
    'gate: lifted though a unit is held': (
        '                gate_held = 1;', '                (void)0;', GATE),
    'gate: never lifted by the shape': (
        '        unit_gate_drop_locked(t_unit_gate); /* later', '        (void)0; /* later', GATE),
    'gate: unit writes pass it': (
        '    if (unit_range(offset, len, &lo, &hi))\n        return 1;',
        '    if (unit_range(offset, len, &lo, &hi))\n        (void)hi;', GATE),
    'gate: a single chunk inside a unit passes it': (
        '            u->span[k].hi >= offset / cs)\n            return 1;',
        '            u->span[k].hi >= offset / cs)\n            return 0;', GATE),
    'gate: single-chunk writes are not asked': (
        'if (!unit && !__atomic_load_n(&g_unit_gates, __ATOMIC_ACQUIRE) &&\n'
        '        !__atomic_load_n(&g_unit_dead, __ATOMIC_ACQUIRE))', 'if (!unit)', GATE),
    'gate: its drop wakes nobody': (
        '    g->up = 0;\n    unit_wake();', '    g->up = 0;', GATE),
    'gate: a refused write follows nobody': (
        '                efs_progress_merge(&reports, g->watch.rec, &g_unit_cv);', '                (void)0;', GATE),
    'cut: a first run has no gate to flag': (
        '    t_unit_gate = only_ino ? &gate : NULL;', '    t_unit_gate = NULL;', GATE),
    'cut: the flag is not set': (
        '    g->cut = 1;\n', '', GATE),
    'cut: writes past the floor pass': (
        'if (g->cut && len &&', 'if (0 && g->cut && len &&', GATE),
    'cut: a write across the floor passes': (
        '(offset >= g->floor || len > g->floor - offset)', '(offset >= g->floor)', GATE),
    'cut: writes below the floor are refused': (
        '(offset >= g->floor || len > g->floor - offset)', '1', GATE),
    'cut: a higher floor replaces a lower one': (
        'if (!g->cut || floor < g->floor)', 'if (1)', GATE),
    'cut: only the first gate of a file is asked': (
        '        up = g;\n    }', '        up = g;\n        break;\n    }', GATE),
    'cut: the shape without units lifts it': (
        'if (t_unit_gate && !t_unit_gate->cut)\n', 'if (t_unit_gate)\n', GATE),
    'cut: the shape over whole units lifts it': (
        'if (t_unit_gate && !t_unit_gate->cut && !gate_held', 'if (t_unit_gate && !gate_held', GATE),
    'wait: writers are not followed': (
        '            efs_progress_merge(&writers, x->rec, &g_unit_cv);', '            (void)0;', GATE),
    'wait: later writers join the set': (
        'if (x->seq > last || (ino && x->ino != ino))', 'if ((ino && x->ino != ino) || !last)', GATE),
    'wait: a departure moves nothing': (
        '            efs_wait_moved(&w, efs_wait_now_ms());\n', '', GATE),
    'wait: a departure is no progress': (
        '            efs_wait_event();\n        }\n        had = left;', '        }\n        had = left;', GATE),
    'wait: a departure wakes nobody': (
        '        efs_watch_drop(&writer->watch);\n        unit_wake();', '        efs_watch_drop(&writer->watch);', GATE),
    'wait: the watch outlives the writer': (
        '        efs_watch_drop(&writer->watch);\n', '', GATE),
}


def run(text, test):
    with tempfile.TemporaryDirectory(prefix='efs-k171-mut-') as d:
        p = Path(d) / 'write.c'
        p.write_text(text)
        return subprocess.run([sys.executable, str(test)], env={**os.environ, 'K171_WRITE_SOURCE': str(p)},
                              capture_output=True, text=True)


for test in (DEADLINE, GATE):
    assert run(source, test).returncode == 0, f'the unmutated source must pass {test.name}'
survivors = 0
for name, (old, new, *test) in MUTANTS.items():
    assert source.count(old) == 1, f'{name}: pattern found {source.count(old)} times'
    r = run(source.replace(old, new), test[0] if test else DEADLINE)
    # Only a failed assertion or a contract abort counts: a build error would prove nothing.
    killed = (r.returncode != 0 and 'error:' not in r.stderr and
              any(s in r.stderr for s in ('ssert', 'progress-contract')))
    survivors += not killed
    print(f'{"KILLED " if killed else "SURVIVED"} {name}')
sys.exit(1 if survivors else 0)
