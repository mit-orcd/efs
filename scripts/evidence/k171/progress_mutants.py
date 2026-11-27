#!/usr/bin/env python3
"""K171 change 1, commit 1: every mutant of src/client/progress.c must fail tests/test_k171_progress.py."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
source = (root / 'src/client/progress.c').read_text()
test = root / 'tests/test_k171_progress.py'

MUTANTS = {
    'a renewal stamps now': (
        'raise_to(&self->event_ms, event);', 'if (event) raise_to(&self->event_ms, efs_wait_now_ms());'),
    'the source is ignored': ('    if (event > w->seen_ms) {', '    if (0) {'),
    'no step extension': (
        'if (end > until && (!w->step_used_ms || w->step_used_ms == end)) {', 'if (0) {'),
    'a step counts more than once': (
        'if (end > until && (!w->step_used_ms || w->step_used_ms == end)) {', 'if (end > until) {'),
    'the absolute end does not clip': (
        'if (t_scope->absolute_ms && t_scope->absolute_ms < until)', 'if (0)'),
    'the thread deadline does not clip': ('if (deadline && deadline < until)', 'if (0)'),
    'a nested scope gets its own record': (
        's->rec = s->prev ? s->prev->rec : &s->own;', 's->rec = &s->own;'),
    'the predicate ignores the scope': (
        'return t_scope || efs_net_deadline_ms() != 0;', 'return efs_net_deadline_ms() != 0;'),
    'an inner step end clears the outer step': (
        'store(&t_scope->rec->step_end_ms, previous.end_ms);', 'store(&t_scope->rec->step_end_ms, 0);'),
    'a step further down the chain is not inherited': (
        'if (source != self && load(&source->behind_end_ms) > end) {', 'if (0) {'),
    'an ended wait keeps what it passed up': (
        'store(&t_scope->rec->behind_end_ms, 0);', ''),
    'lock overtakes the queue': ('    if (!l->held && !l->head) {', '    if (!l->held) {'),
    'trylock overtakes the queue': (
        'int rc = l->held || l->head ? EFS_ERR_BUSY : EFS_OK;', 'int rc = l->held ? EFS_ERR_BUSY : EFS_OK;'),
    'a waiter that gave up stays queued': (
        '    qlock_unqueue(l, &me);\n', '    if (rc == EFS_OK)\n        qlock_unqueue(l, &me);\n'),
    'a release time enters the record': (
        '    if (l->released_event_ms > out->event_ms)\n        out->event_ms = l->released_event_ms;',
        '    if (l->released_ms > out->event_ms)\n        out->event_ms = l->released_ms;'),
    'the queue moving renews nothing': ('    if (l->released_ms > w->seen_ms) {', '    if (0) {'),
    "the releaser's last event is lost": (
        '        l->released_event_ms = load(&l->holder->event_ms);\n', '        (void)0;\n'),
    'no report at one second': ('#define QLOCK_REPORT_MS 1000u', '#define QLOCK_REPORT_MS 3600000u'),
}
# Compiled out on macOS, which has no clock for a condition variable.
LINUX_MUTANTS = {
    'the condition clock is not the monotonic one': (
        'rc = pthread_condattr_setclock(&attr, CLOCK_MONOTONIC);', 'rc = 0;'),
}
if sys.platform == 'linux':
    MUTANTS.update(LINUX_MUTANTS)
else:
    for name in LINUX_MUTANTS:
        print(f'NOTRUN   {name}: Linux only')


def run(text):
    with tempfile.TemporaryDirectory(prefix='efs-k171-mut-') as d:
        p = Path(d) / 'progress.c'
        p.write_text(text)
        return subprocess.run([sys.executable, str(test)], env={**os.environ, 'EFS_PROGRESS_SOURCE': str(p)},
                              capture_output=True, text=True)


assert run(source).returncode == 0, 'the unmutated source must pass'
survivors = 0
for name, (old, new) in MUTANTS.items():
    assert source.count(old) == 1, f'{name}: pattern found {source.count(old)} times'
    r = run(source.replace(old, new))
    # Only a failed assertion counts: a build error would prove nothing.
    killed = r.returncode != 0 and 'ssert' in r.stderr and 'error:' not in r.stderr
    survivors += not killed
    cases = [line[5:] for line in r.stdout.splitlines() if line.startswith('CASE ')]
    where = ('threads' if 'threaded harness failed' in r.stderr else
             'log lines' if 'stepped harness failed' not in r.stderr else cases[-1] if cases else '?')
    print(f'{"KILLED " if killed else "SURVIVED"} {name}: {where}')
sys.exit(1 if survivors else 0)
