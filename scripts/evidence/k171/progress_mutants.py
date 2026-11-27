#!/usr/bin/env python3
"""K171 change 1, commit 1: every mutant of src/client/progress.c must fail tests/test_k171_progress.py.

A mutant is killed by an assertion, a contract abort or a hang; a build error
counts as survived. Each runs in its own process group under a time limit.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import re
import signal
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
source = (root / 'src/client/progress.c').read_text()
test = root / 'tests/test_k171_progress.py'
LIMIT_S = 60

GRANT = 'if (end > until && !w->step_used_ms) {'
COUNTED = 'uint64_t counted = end < w->step_used_ms ? end : w->step_used_ms;'
HANDOFF = '        raise_to(&t_scope->rec->event_ms, load(&source->event_ms));\n'
WAKE = ('    pthread_mutex_lock(mu);\n    pthread_cond_broadcast(cv);\n'
        '    pthread_mutex_unlock(mu);\n')

MUTANTS = {
    # events and expiry
    'a renewal stamps now': (
        'raise_to(&self->event_ms, event);', 'if (event) raise_to(&self->event_ms, efs_wait_now_ms());'),
    'the source is ignored': ('    efs_wait_moved(w, event);\n', ''),
    'the start of the wait is ignored': (
        '(w->seen_ms > w->since_ms ? w->seen_ms : w->since_ms) +', 'w->seen_ms +'),
    'what was seen is ignored': (
        '(w->seen_ms > w->since_ms ? w->seen_ms : w->since_ms) +', 'w->since_ms +'),
    'an event time can go down': ('while (old < v &&', 'while (old != v &&'),
    'the absolute end does not clip': (
        'if (t_scope->absolute_ms && t_scope->absolute_ms < until)', 'if (0)'),
    'the thread deadline does not clip': ('if (deadline && deadline < until)', 'if (0)'),
    'a nested scope gets its own record': (
        's->rec = s->prev ? s->prev->rec : &s->own;', 's->rec = &s->own;'),
    'the predicate ignores the scope': (
        'return t_scope || efs_net_deadline_ms() != 0;', 'return efs_net_deadline_ms() != 0;'),
    # steps
    'no step extension': ('        until = counted;\n', '        (void)counted;\n'),
    'a step counts more than once': (GRANT, 'if (end > until) {'),
    'a counted step holds after the source left it': (COUNTED, 'uint64_t counted = w->step_used_ms;'),
    'a longer later end is followed': (COUNTED, 'uint64_t counted = w->step_used_ms ? end : 0;'),
    'the latest step begun hides the others': ('        if (s->end_ms > end) {', '        if (!end) {'),
    'an ended step stays visible': (
        '    *at = s->next;\n    step_publish(s->rec);\n', '    *at = s->next;\n'),
    'a refusal counts as progress': (
        'void efs_step_end(struct efs_step *s)\n{\n',
        'void efs_step_end(struct efs_step *s)\n{\n'
        '    if (s->rec)\n        raise_to(&s->rec->event_ms, efs_wait_now_ms() + 1);\n'),
    'progress is not stamped': (
        '    if (s->rec)\n        raise_to(&s->rec->event_ms, efs_wait_now_ms());\n', ''),
    'movement does not renew the step grant': ('        w->step_used_ms = 0;\n', ''),
    # hand-over, chains, fixed sets
    'a completed wait does not take over the last event': (HANDOFF, '        (void)0;\n'),
    'an ended wait keeps what it passed up': (
        HANDOFF + '    step_drop(&w->behind);\n', HANDOFF + '    (void)w;\n'),
    'a step further down the chain is not passed on': (
        'step_set(&w->behind, self, end, bound);', '(void)0;'),
    'a merge keeps the last holder\'s step': ('if (end > load(&into->step_end_ms)) {', 'if (1) {'),
    'a merge loses events': ('    raise_to(&into->event_ms, load(&from->event_ms));\n', ''),
    "a job's events stay with the job": (
        '    s->rec = rec;\n    s->joined = 1;', '    s->rec = &s->own;\n    s->joined = 1;'),
    # the lock
    'lock overtakes the queue': ('    if (!l->held && !l->head) {', '    if (!l->held) {'),
    'trylock overtakes the queue': (
        'int rc = l->held || l->head ? EFS_ERR_BUSY : EFS_OK;', 'int rc = l->held ? EFS_ERR_BUSY : EFS_OK;'),
    'a waiter that gave up stays queued': (
        '    qlock_unqueue(l, &me);\n', '    if (rc == EFS_OK)\n        qlock_unqueue(l, &me);\n'),
    'unlock wakes nobody': ('        pthread_cond_broadcast(&l->cv.cv);\n', '        (void)0;\n'),
    'a release time enters the record': (
        '    if (me->event_ms > out->event_ms)\n        out->event_ms = me->event_ms;',
        '    if (me->moved_ms > out->event_ms)\n        out->event_ms = me->moved_ms;'),
    'the queue moving renews nothing': ('q->moved_ms = now;', '(void)now;'),
    "the releaser's last event is lost": ('            q->event_ms = event;\n', '            (void)0;\n'),
    'the lock waiter drops the final hand-over': (
        '    efs_wait_end(&w, &source);\n    qlock_unqueue', '    efs_wait_end(&w, NULL);\n    qlock_unqueue'),
    'no report at one second': ('#define QLOCK_REPORT_MS 1000u', '#define QLOCK_REPORT_MS 3600000u'),
    'a cancelled wait is logged as a timeout': ('if (!efs_wait_cancelled())', 'if (1)'),
    # contract aborts
    'a foreign condition is accepted': (
        'require(c->made == CV_MADE, "a wait on a condition efs_cv_init did not make");', ''),
    'a scope may be left holding a lock': (
        'require(t_qlocks <= s->qlocks, "a scope left holding a lock");', ''),
    'a scope may be left out of order': (
        'require(t_scope == s, "a scope left out of order or on another thread");', ''),
    'a record may be left while joined': (
        'require(!__atomic_load_n(&s->own.joined, __ATOMIC_ACQUIRE),\n'
        '                "a record left while a job has joined it");', ''),
    'a record may be left with an open step': (
        'require(!s->own.steps, "a record left with an open step or wait");', ''),
    'a job may join over another scope': (
        'require(!t_scope || t_scope->rec == rec,\n'
        '            "a job joined on a thread that is in another operation\'s scope");', ''),
    'any thread may unlock': (
        'require(l->held && pthread_equal(l->owner, pthread_self()),\n'
        '            "a lock released by a thread that does not hold it");', ''),
    # cancel
    'a cancel is ignored': ('        if (cancelled)\n            return EFS_ERR_BUSY;\n', ''),
    'a cancel wakes nobody': (WAKE, '    (void)mu;\n'),
    'a cancel wakes without the mutex': (WAKE, '    (void)mu;\n    pthread_cond_broadcast(cv);\n'),
    'a woken waiter leaves the canceller behind': (
        'int waking = own->waking;', 'int waking = 0;'),
    'a woken waiter keeps the mutex from the canceller': (
        '            pthread_mutex_unlock(mu);\n            while (own->waking)',
        '            while (own->waking)'),
    'a job run inline cannot be cancelled': (
        's->borrowed = s->prev ? s->prev->borrowed : 1;', 's->borrowed = 1;'),
    'a job is cancelled with its operation': (
        'return t_scope && !t_scope->borrowed ? t_scope->rec : NULL;', 'return t_scope ? t_scope->rec : NULL;'),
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
    """(exit status or None for a hang, stdout, stderr)"""
    with tempfile.TemporaryDirectory(prefix='efs-k171-mut-') as d:
        p = Path(d) / 'progress.c'
        p.write_text(text)
        child = subprocess.Popen(
            [sys.executable, str(test)], env={**os.environ, 'EFS_PROGRESS_SOURCE': str(p), 'TMPDIR': d},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace',
            start_new_session=True)
        try:
            out, err = child.communicate(timeout=LIMIT_S)
            return child.returncode, out, err
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            out, err = child.communicate()
            return None, out, err


def judge(item):
    name, (old, new) = item
    assert source.count(old) == 1, f'{name}: pattern found {source.count(old)} times'
    rc, out, err = run(source.replace(old, new))
    # A build error would prove nothing.
    killed = rc is None or (rc != 0 and 'error:' not in err and any(
        s in err for s in ('ssert', 'progress-contract', 'TimeoutExpired')))
    cases = [line[5:] for line in out.splitlines() if line.startswith('CASE ')]
    death = re.search(r"AssertionError: \('(\w+)'", err)
    where = ('hang (time limit)' if rc is None else
             'threads' if 'threads harness' in err or 'threaded harness' in err else
             f'{cases[-1] if cases else "?"}{" (hang)" if "TimeoutExpired" in err else ""}'
             if 'stepped harness' in err else
             f'die {death.group(1)}' if death else 'log lines')
    return killed, name, where, err


rc, out, err = run(source)
assert rc == 0, 'the unmutated source must pass:\n' + out + err
with ThreadPoolExecutor(4) as pool:
    results = list(pool.map(judge, MUTANTS.items()))
for killed, name, where, err in results:
    print(f'{"KILLED " if killed else "SURVIVED"} {name}: {where}')
    if not killed:
        print(err[-1500:])
survivors = sum(not r[0] for r in results)
print(f'{len(results) - survivors} of {len(results)} killed')
sys.exit(1 if survivors else 0)
