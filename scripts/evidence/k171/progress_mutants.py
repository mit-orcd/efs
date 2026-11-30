#!/usr/bin/env python3
"""K171 change 1: every mutant of src/client/progress.c must fail tests/test_k171_progress.py.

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

GRANT = 'if (v.end >= until && !w->step_used_ms) {'
COUNTED = 'uint64_t counted = v.end < w->step_used_ms ? v.end : w->step_used_ms;'
HANDOFF = '        stamp(t_scope->rec, load(&source->event_ms));\n'

MUTANTS = {
    # events and expiry
    'a renewal stamps now': (
        'stamp(self, v.event);', 'if (v.event) stamp(self, efs_wait_now_ms());'),
    'the source is ignored': ('    efs_wait_moved(w, v.event);\n', ''),
    'the start of the wait is ignored': (
        '(w->seen_ms > w->since_ms ? w->seen_ms : w->since_ms) +', 'w->seen_ms +'),
    'what was seen is ignored': (
        '(w->seen_ms > w->since_ms ? w->seen_ms : w->since_ms) +', 'w->since_ms +'),
    'an event time can go down': ('if (old >= at)\n', 'if (old == at)\n'),
    'the absolute end does not clip': (
        'if (t_scope->absolute_ms && t_scope->absolute_ms < until)', 'if (0)'),
    'the thread deadline does not clip': ('if (deadline && deadline < until)', 'if (0)'),
    'a nested scope gets its own record': (
        's->rec = s->prev ? s->prev->rec : &s->own;', 's->rec = &s->own;'),
    'the predicate ignores the scope': (
        'return (t_scope && !t_scope->follow_only) || efs_net_deadline_ms() != 0;',
        'return efs_net_deadline_ms() != 0;'),
    'a follow_only scope bounds the RPCs': (
        'return (t_scope && !t_scope->follow_only) || efs_net_deadline_ms() != 0;',
        'return t_scope || efs_net_deadline_ms() != 0;'),
    # steps
    'no step extension': ('        until = counted + EFS_WAIT_B_MS;\n', '        (void)counted;\n'),
    'a step counts more than once': (GRANT, 'if (v.end >= until) {'),
    'a step ending at the expiry is not granted': (GRANT, 'if (v.end > until && !w->step_used_ms) {'),
    'a step ending at the expiry does not hold': ('counted >= until &&', 'counted > until &&'),
    'a counted end expires an open step': ('until = counted + EFS_WAIT_B_MS;', 'until = counted;'),
    'the time past the end follows the clock': (
        'until = counted + EFS_WAIT_B_MS;', 'until = efs_wait_now_ms() + EFS_WAIT_B_MS;'),
    'no further end for an overlapping step': (
        '} else if (w->step_used_ms && !w->step_more', '} else if (0 && !w->step_more'),
    'any number of further ends': ('!w->step_more &&', ''),
    'a step begun after the counted end is granted': ('v.end - v.bound < w->step_used_ms', '1'),
    'a retry is granted the further end': ('v.seq < v.closed.seq', '1'),
    'a counted step holds after it ended': ('v.since <= w->step_used_seq', '1'),
    'only the youngest open step is shown': (
        'if (!since || s->since < since)', 'if (s->since > since)'),
    'a passed step loses the older ones': (
        'v.bound, v.seq, v.since);', 'v.bound, v.seq, v.seq);'),
    'a step is passed back to the record it came from': (
        'if (v.end && !source->of_self)', 'if (v.end)'),
    'a merge keeps the later begin': (
        'since < load(&set->step_since)', 'since > load(&set->step_since)'),
    'a merge loses closes': ('    closed_raise(set, &from->closed);\n', ''),
    'a close is not recorded': ('    step_drop(s, 1);\n', '    step_drop(s, 0);\n'),
    'a close is not passed up': ('        closed_raise(self, &v.closed);\n', ''),
    'a close wakes nobody': (
        '    rec->closed = *to;\n    rec_wake(rec, CLOSE);\n', '    rec->closed = *to;\n'),
    'movement does not renew the further end': ('        w->step_more = 0;\n', ''),
    'a counted step holds after the source left it': (COUNTED, 'uint64_t counted = w->step_used_ms;'),
    'a longer later end is followed': (COUNTED, 'uint64_t counted = w->step_used_ms ? v.end : 0;'),
    'the latest step begun hides the others': ('        if (s->end_ms > end) {', '        if (!end) {'),
    'an ended step stays visible': (
        '    *at = s->next;\n    step_publish(s->rec);\n', '    *at = s->next;\n'),
    'a refusal counts as progress': (
        'void efs_step_end(struct efs_step *s)\n{\n',
        'void efs_step_end(struct efs_step *s)\n{\n'
        '    if (s->rec)\n        stamp(s->rec, efs_wait_now_ms() + 1);\n'),
    'progress is not stamped': (
        '    if (s->rec)\n        stamp(s->rec, efs_wait_now_ms());\n', ''),
    'movement does not renew the step grant': ('        w->step_used_ms = 0;\n', ''),
    # hand-over, chains, fixed sets
    'a completed wait does not take over the last event': (HANDOFF, '        (void)0;\n'),
    'an ended wait keeps what it passed up': (
        HANDOFF + '    step_drop(&w->behind, 0);\n', HANDOFF + '    (void)w;\n'),
    'a step further down the chain is not passed on': (
        'step_set(&w->behind, self, v.end, v.bound, v.seq, v.since);', '(void)0;'),
    'a merge keeps the last holder\'s step': ('if (end > load(&set->step_end_ms)) {', 'if (1) {'),
    'a merge loses events': ('    stamp(set, load(&from->event_ms));\n', ''),
    'a hand-over loses events': ('    stamp(slot, load(&from->event_ms));\n', ''),
    "a job's events stay with the job": (
        '    s->rec = rec;\n    s->joined = 1;', '    s->rec = &s->own;\n    s->joined = 1;'),
    # the lock
    'lock overtakes the queue': ('    if (!l->held && !l->head) {', '    if (!l->held) {'),
    'trylock overtakes the queue': (
        'int rc = l->held || l->head ? EFS_ERR_BUSY : EFS_OK;', 'int rc = l->held ? EFS_ERR_BUSY : EFS_OK;'),
    'a waiter that gave up stays queued': (
        '    qlock_unqueue(l, &me);\n', '    if (rc == EFS_OK)\n        qlock_unqueue(l, &me);\n'),
    'unlock wakes nobody': (
        '    if (l->head)\n        efs_cv_broadcast(&l->cv);\n', ''),
    # a pool's line
    'a newcomer takes the room': ('if (!l->head && ready(arg) > 0)', 'if (ready(arg) > 0)'),
    'any waiter in line takes the room': (
        'if (l->head == &me) {\n            int is', 'if (1) {\n            int is'),
    'a caller served renews nobody': ('        b->served_ms = now;\n', '        (void)now;\n'),
    'the line credits those behind before the caller has taken': (
        '    if (!prev) /* a new head',
        '    if (rc == EFS_OK)\n        efs_line_served(l);\n    if (!prev) /* a new head'),
    'a head nearer than ever is not renewed': ('if (is < 0) /* nearer', 'if (0) /* nearer'),
    'a head nearer than ever takes the room': ('if (is > 0)\n                break;', 'if (is)\n                break;'),
    'a waiter ignores its credit': ('        efs_wait_moved(&w, me.served_ms);\n', ''),
    'the line ignores the work': (
        '        if (l->work[i].rec)\n', '        if (!l)\n'),
    'only the head follows the work': (
        '        line_work(l, &work);\n        efs_wait_moved(',
        '        line_work(l, &work);\n        if (l->head != &me)\n'
        '            efs_progress_set(&work, &l->cv);\n        efs_wait_moved('),
    'the line ignores its end': ('if (end_ms && efs_wait_now_ms() >= end_ms) {', 'if (0) {'),
    'a waiter that quit stays in line': ('    *at = me.next;\n', '    if (rc == EFS_OK)\n        *at = me.next;\n'),
    'a new head is not told': (
        '    if (!prev) /* a new head, which may have room at once */\n'
        '        efs_line_wake(l);\n', '    (void)prev;\n'),
    'room made signals the whole line': ('        if (s->tag == l->head)\n', '        if (s->tag)\n'),
    'a worker may be given two jobs': (
        'require(!l->work[worker].rec, "a worker given a second job");', ''),
    'any worker has a place': (
        '    require(worker < l->nwork, "a worker the line has no place for");\n    require(!l',
        '    require(!l'),
    'a job taken leaves the relays asleep': (
        '    watch_link(&l->work[worker], rec, &l->cv);\n    relays_wake(rec);\n',
        '    watch_link(&l->work[worker], rec, &l->cv);\n'),
    'a job done stays followed': (
        '    efs_watch_drop(&l->work[worker]);\n', ''),
    # wakes
    'an event wakes nobody': (
        '    pthread_mutex_lock(&state_mu);\n    rec_wake(rec, EVENT);\n', '    pthread_mutex_lock(&state_mu);\n'),
    'a step change wakes nobody': ('    if (changed)\n        rec_wake(rec, STEP);\n', '    (void)changed;\n'),
    'only an ending step wakes': (
        'int changed = end != load(&rec->step_end_ms) ||', 'int changed = end < load(&rec->step_end_ms) ||'),
    'a change of the oldest begin wakes nobody': (
        ' ||\n                  since != load(&rec->step_since);', ';'),
    'a new watch wakes nobody': ("    cv_wake(c); /* a source", "    (void)0; /* a source"),
    'a broadcast is not counted': ('    c->gen++;\n', ''),
    'a change of a record is not counted': ('        w->cv->gen++;\n', ''),
    'a copied source is not read again': ('me.woken = w->cv_gen != c->gen;', 'me.woken = 0;'),
    'a wake before the sleep is slept through': (
        'while (!me.woken && !rc)', 'me.woken = 0;\n        while (!me.woken && !rc)'),
    'its own record is not watched': (
        '        watch_link(&watch, t_scope->rec, c);\n', '        (void)0;\n'),
    "a joined job's record is not its own": (
        'if (t_scope && source == t_scope->rec) {', 'if (own && source == own) {'),
    # wrong use aborts
    'a wait on any source': (
        'require(!source || source->set_cv == c || watched_with(source, c),',
        'require(1,'),
    'any watch lets a wait or a merge pass': (
        'if (w->cv == c && !w->passing)', 'if ((w->cv == c || w) && !w->passing)'),
    "another sleeper's own-record watch lets a wait pass": (
        'if (w->cv == c && !w->passing)', 'if (w->cv == c)'),
    'a late look drops the step that hides an older one': (
        'if (v.end >= until && !w->step_used_ms) {',
        'if (v.end >= until && v.end - v.bound < until && !w->step_used_ms) {'),
    'a set made for another condition passes': ('source->set_cv == c ||', 'source->set_cv ||'),
    'a merge into anything': ('require(c && set->set_cv == c,', 'require(c != NULL,'),
    'a merge of an unwatched record': ('require(watched_with(from, c),', 'require(1,'),
    'a set for a foreign condition': (
        'require(c->made == CV_MADE, "a set for a condition efs_cv_init did not make");', ''),
    'any record may be looked at': (
        'require(!source || (t_scope && source == t_scope->rec),', 'require(1,'),
    'a hand-over inside a step': ('require(!from->steps,', 'require(1,'),
    'only a held lock tags its source': (
        'efs_progress_set(out, &l->cv); /* with or without a holder to merge */\n'
        '    if (l->held && l->holder)\n',
        'memset(out, 0, sizeof(*out));\n'
        '    if (l->held && l->holder)\n        efs_progress_set(out, &l->cv);\n'
        '    if (l->held && l->holder)\n'),
    'the lock does not watch its holder': (
        '        efs_watch_set(&l->watch, l->holder, &l->cv);\n', '        (void)0;\n'),
    'the lock keeps its watch': ('    efs_watch_drop(&l->watch);\n', ''),
    'a release time enters the record': (
        '    if (me->event_ms > out->event_ms)\n        out->event_ms = me->event_ms;',
        '    if (me->moved_ms > out->event_ms)\n        out->event_ms = me->moved_ms;'),
    'the queue moving renews nothing': ('q->moved_ms = now;', '(void)now;'),
    "the releaser's last event is lost": ('            q->event_ms = event;\n', '            (void)0;\n'),
    'the lock waiter drops the final hand-over': (
        '    efs_wait_end(&w, &source);\n    qlock_unqueue', '    efs_wait_end(&w, NULL);\n    qlock_unqueue'),
    'no report at one second': ('#define QLOCK_REPORT_MS 1000u', '#define QLOCK_REPORT_MS 3600000u'),
    'a cancelled wait is logged as a timeout': ('if (!efs_wait_cancelled())', 'if (1)'),
    # who a change signals
    'a change signals every sleeper': ('if (s->all || (s->relay', 'if (1 || (s->relay'),
    'a sleep keeps taking every change': ('        me.all = 0;\n', '        me.all = 1;\n'),
    'a relay is not signalled': (
        '(s->relay && followed(s->rec))', '(s->relay && followed(s->rec) && 0)'),
    'an unread relay is signalled': (
        '(s->relay && followed(s->rec))', '(s->relay && (followed(s->rec) || 1))'),
    'a joined record is not read': (
        'if (__atomic_load_n(&rec->joined, __ATOMIC_ACQUIRE))', 'if (0)'),
    'a held sleeper is signalled like any other': ('if (s->held) /*', 'if (0) /*'),
    'a close signals nobody': (
        'rec->closed.end_ms >= s->expiry;', 'rec->closed.end_ms >= s->expiry && !s;'),
    'every close signals': (
        'rec->closed.end_ms >= s->expiry;', '(rec->closed.end_ms >= s->expiry || s);'),
    'a change of steps signals every follower': (
        'return what == CLOSE && s->expiry && rec->closed.end_ms >= s->expiry;',
        'return what != EVENT && s->expiry && (what == STEP || rec->closed.end_ms >= s->expiry);'),
    'an event signals every follower': (
        'return what == CLOSE && s->expiry && rec->closed.end_ms >= s->expiry;',
        'return s->expiry && (what == EVENT || (what == CLOSE && rec->closed.end_ms >= s->expiry));'),
    'a held sleep skips the plain expiry': ('        until = w->plain_ms;\n', '        (void)0;\n'),
    # a step counted at its close
    'a closed step is not counted': (
        'if (!w->step_used_ms && x->seq', 'if (0 && x->seq'),
    'a closed step replaces a counted one': (
        'if (!w->step_used_ms && x->seq', 'if (x->seq'),
    'a closed step short of the expiry is counted': ('x->seq && x->end_ms >= until', 'x->seq'),
    'a step closed before the wait is counted': ('        x->at >= w->since_ms && ', '        '),
    'a step closed before the event is counted': ('&& x->at > w->seen_ms) {', ') {'),
    'a new watch leaves the relays asleep': (
        '    relays_wake(rec);\n    pthread_mutex_unlock(&state_mu);\n}\n\nvoid efs_watch_drop',
        '    pthread_mutex_unlock(&state_mu);\n}\n\nvoid efs_watch_drop'),
    'a new job leaves the relays asleep': (
        '    pthread_mutex_lock(&state_mu);\n    relays_wake(rec);\n    pthread_mutex_unlock(&state_mu);\n',
        ''),
    'a wait can be cancelled': (
        '    int was = cancel_off();\n    int rc = wait_cond(', '    int was = PTHREAD_CANCEL_ENABLE;\n    int rc = wait_cond('),
    'a line wait can be cancelled': (
        '    int was = cancel_off();\n    int rc = line_wait(', '    int was = PTHREAD_CANCEL_ENABLE;\n    int rc = line_wait('),
    'a lock wait can be cancelled': (
        'int was = cancel_off(); /* the report', 'int was = PTHREAD_CANCEL_ENABLE; /* the report'),
    'the cancel state is not restored': (
        '    int rc = wait_cond(w, c, mu, source, wake_ms, NULL);\n    pthread_setcancelstate(was, NULL);',
        '    int rc = wait_cond(w, c, mu, source, wake_ms, NULL);\n    (void)was;'),
    # contract aborts
    'a foreign condition is accepted': (
        'require(c->made == CV_MADE, "a wait on a condition efs_cv_init did not make");', ''),
    'a foreign condition is broadcast': (
        'require(c->made == CV_MADE, "a broadcast of a condition efs_cv_init did not make");', ''),
    'a foreign condition is watched': (
        '    require(c->made == CV_MADE, "a watch with a condition efs_cv_init did not make");\n', ''),
    'a watch may be set twice': ('require(!w->rec, "a watch set twice");', ''),
    'a watch not on the record may be dropped': (
        'require(*at == w, "a watch dropped that its record does not have");', 'if (!*at) return;'),
    'a record may be left watched': (
        'require(!s->own.watches, "a record left while it is watched");', ''),
    'a fault build goes on past a leaked watch': (
        '#if EFS_FAULTS || EFS_WATCH_LEAK_ABORT', '#if EFS_WATCH_LEAK_ABORT'),
    'a leaked watch stays set': ('            w->rec = NULL;\n        }\n        pthread', '        }\n        pthread'),
    'a leaked watch is not reported': ('    if (leaked)\n', '    if (0)\n'),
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
    'a cancel is ignored': ('        busy = 1;\n    if (!busy) {', '        (void)0;\n    if (!busy) {'),
    'a cancel wakes nobody': ('        if (s->own)\n            sleeper_wake(s);\n', '        (void)s;\n'),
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
