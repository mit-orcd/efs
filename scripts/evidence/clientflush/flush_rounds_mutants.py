#!/usr/bin/env python3
"""clientflush piece 5b (K249): each mutant of the flush rounds must fail the test that names it.

exits: tests/test_put_window_callers.py exits (the real capture, every failure exit, the set).
rounds: tests/test_flush_foreign_put_fail.py, default set (A and B included).
I, deadline, stalled_series (the stalled-scope mark wait): tests/test_flush_foreign_put_fail.py I; tests/test_put_window_deadline.py
(its cases a_mark_wait_behind_an_old_record_ends_at_its_first_look and, for the B re-anchored at every look,
a_foreign_close_does_not_move_its_b); tests/test_k171_progress.py stalled_series.
marked: tests/test_put_window_callers.py exits, its marked part (the real dcache_put_now wrapper and the real opens of the take and
the slot flush; the rounds harness stubs both, so F and G show the wait, not that the product marks and passes the
sequence).
The mutated file goes to a temporary directory (put_window.h beside put_window.c) and is handed to the test
through WRITER_TEST_SOURCE or PUT_WINDOW_SOURCE; the tree is not changed. A build error counts as survived.
Equivalent, not listed: put_win_flush_done after the flush's own landed send (the next pop's stored test removes
the chunk; one more wait for windows open at that look); a stored chunk left in the set (each later failure of it
is popped, found stored by the test that comes first, and its storing PUT's mark is waited for, which has no RPC in it:
one look per failure, no error and no wait to a bound).
Usage: flush_rounds_mutants.py [ROUNDS]   (EFS_TEST_TSAN / EFS_TEST_SANITIZE pass through)
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[3]
PW, WR, PR = 'src/client/put_window.c', 'src/client/write.c', 'src/client/progress.c'
VAR = {PW: 'PUT_WINDOW_SOURCE', WR: 'WRITER_TEST_SOURCE', PR: 'EFS_PROGRESS_SOURCE'}
TEST = {'exits': ['tests/test_put_window_callers.py', 'exits'], 'rounds': ['tests/test_flush_foreign_put_fail.py'],
        'marked': ['tests/test_put_window_callers.py', 'exits'],
        'I': ['tests/test_flush_foreign_put_fail.py', 'I'], 'deadline': ['tests/test_put_window_deadline.py'],
        'stalled_series': ['tests/test_k171_progress.py', 'stalled_series']}
EXIT = 'put_win_failed(ino, ci); /* K249: before the close, the chunk dirty again or mu held until it is */'
EXITS = ['take alloc', 'take fetch', 'take fault hold', 'keep', 'slot alloc', 'slot fetch']
# name: (test, file, old, new, occurrence of old: None = exactly one)
MUTANTS = {'exit %s: no put_win_failed' % n: ('exits', WR, EXIT, ';', i) for i, n in enumerate(EXITS)}
MUTANTS.update({
    'exit slot put: no put_win_failed': ('exits', WR, 'if (prc != EFS_OK && !retired) /* K249: the window closes',
                                         'if (0) /* K249: the window closes', None),
    'exit slot put: after the close': ('exits', WR, '            put_win_failed(ino, ci);\n        put_win_close(ino, ci);',
                                       '            (void)0; /* gcc: no empty body */\n        put_win_close(ino, ci);\n        if (prc != EFS_OK && !retired) put_win_failed(ino, ci);', None),
    'set: a failure while capturing not taken in': ('exits', PW, 'if (r->capturing)\n            put_win_flush_add_locked(r, ci);', '', None),
    'set: queued twice': ('exits', PW, '(r->flag[at] & (PWF_SET | PWF_PENDING)) != PWF_SET', '(r->flag[at] & PWF_SET) != PWF_SET', None),
    'set: done ignored': ('exits', PW, 'r->flag[at] &= (uint8_t)~PWF_SET;', '(void)0; /* gcc: no empty body */', None),
    'set: probe stops at the first slot': ('exits', PW, 'if (r->key[i] == ci)\n            return i;', 'return r->key[i] == ci ? (int64_t)i : -1;', None),
    'set: NOMEM ignored': ('exits', PW, 'int rc = r->nomem ? EFS_ERR_NOMEM : r->nfailed ? 1 : 0;', 'int rc = r->nfailed ? 1 : 0;', None),
    'rounds: no round 1': ('rounds', WR, 'rc = dcache_flush_ino_devel(ino);', 'rc = EFS_OK;', None),
    'rounds: no stored test first': ('rounds', WR, '        if (landed > seq0) {', '        if (0) {', None),
    'rounds: no stored test before an error': ('rounds', WR, 'if (rc != EFS_OK && dcache_landed_seq(ino, ci) > seq0)', 'if (0)', None),
    'rounds: no look again after a wait (a)': ('rounds', WR, 'if (w == 1)\n                put_win_flush_again(&r, ci);',
                                               'if (w == 1)\n                ;', None),
    'rounds: wait renewed by later windows (a)': ('rounds', PW, 'return put_win_wait_ci_open(ino, ci, max_ms);',
                                                  'return put_win_wait_range(ino, ci, ci, max_ms);', None),
    'rounds: mark wait on every window open (F, G)': ('rounds', WR, 'w = put_win_wait_marked(ino, ci, landed);',
                                                       'w = put_win_wait_ci_open(ino, ci, 8000u);', None),
    'rounds: mark wait for any snapshot (F)': ('rounds', PW, 'w->seq == seq && !w->marked', '!w->marked', None),
    'rounds: mark wait to the close, not the mark (G)': ('rounds', PW, 'w->seq == seq && !w->marked', 'w->seq == seq', None),
    'marked: no put_win_marked in dcache_put_now': ('marked', WR, '        put_win_marked(ino, ci, snap_seq);\n',
                                                    '        (void)0; /* gcc: no empty body */\n', None),
    'marked: sequence 0 at the take\'s open': ('marked', WR, 'int window_rc = put_win_open(ino, ci, *seq_out);',
                                              'int window_rc = put_win_open(ino, ci, 0);', None),
    'marked: sequence 0 at the slot flush\'s open': ('marked', WR, 'if (put_win_open(ino, ci, seq) != EFS_OK) {',
                                                    'if (put_win_open(ino, ci, 0) != EFS_OK) {', None),
    'marked: put_win_marked before the upload': ('marked', WR,
        '    efs_buf_drain_enter();\n    rc = dcache_put_now_budgeted(ino, ci, chunk, chunk_size, base_gen,',
        '    put_win_marked(ino, ci, snap_seq);\n    efs_buf_drain_enter();\n    rc = dcache_put_now_budgeted(ino, ci, chunk, chunk_size, base_gen,', None),
    'rounds: mark wait matches a later snapshot too (F)': ('rounds', PW, 'w->seq == seq && !w->marked', 'w->seq >= seq && !w->marked', None),
    'exits: no second window pass in the capture': ('exits', WR,
        '        pthread_mutex_unlock(&g_dcache.shard[sh]);\n    }\n    put_win_flush_add_windows(r);',
        '        pthread_mutex_unlock(&g_dcache.shard[sh]);\n    }', None),
    'rounds: a mark wakes no sleeping mark waiter (H)': ('rounds', PW,
        '    if (__atomic_load_n(&put_win_mark_waiters, __ATOMIC_RELAXED)) /* every upload of the mount marks; only a mark waiter needs the wake */\n        efs_cv_broadcast(&put_win_cv);',
        '    (void)0; /* gcc: no empty body */', None),
    'rounds: a mark waiter not counted (H)': ('rounds', PW,
        '        __atomic_add_fetch(&put_win_mark_waiters, 1, __ATOMIC_RELAXED);\n        int slept = efs_wait_cond(&wait, &put_win_cv, &put_win_mu, &holders, 0);\n        __atomic_sub_fetch(&put_win_mark_waiters, 1, __ATOMIC_RELAXED);',
        '        int slept = efs_wait_cond(&wait, &put_win_cv, &put_win_mu, &holders, 0);', None),
    'exits: K251 pipeline, a newer REPORT not tested under the keep\'s lock': ('exits', WR,
        '        if (seq && m && m->committed_object && m->committed_seq > seq) {', '        if (0 && m) {', None),
    'rounds: capture NOMEM still runs round 1 (r)': ('rounds', WR, '    if (rc == EFS_OK)\n        rc = dcache_flush_ino_devel(ino);',
        '    (void)dcache_flush_ino_devel(ino);', None),
    'I: mark wait behind no record starts at the stall': ('I', PW,
        '        else /* no record, so no event: a stall before this wait says nothing of it ("Waits in series") */\n            wait.from_ms = wait.since_ms;\n',
        '', None),
    'deadline: every mark wait starts at its own begin': ('deadline', PW,
        '        else /* no record, so no event: a stall before this wait says nothing of it ("Waits in series") */\n            wait.from_ms = wait.since_ms;\n',
        '        wait.from_ms = wait.since_ms;\n', None),
    'deadline: the B re-anchored at every look': ('deadline', PW,
        '            wait.from_ms = wait.since_ms;\n', '            wait.from_ms = efs_wait_now_ms();\n', None),
    'stalled_series: every wait exempt in efs_wait_begin': ('stalled_series', PR,
        '        if (stalled && advanced_at(t_scope->rec, stalled) == stalled)\n            w->from_ms = stalled;',
        '        (void)stalled;', None),
})


def apply(src, old, new, nth):
    if nth is None:
        return src.replace(old, new) if src.count(old) == 1 else None
    at = -1
    for _ in range(nth + 1):
        at = src.find(old, at + 1)
        if at < 0:
            return None
    return src[:at] + new + src[at + len(old):]


def run(test, path, old, new, nth):
    src = apply((root / path).read_text(), old, new, nth)
    if src is None:
        return 'not applied'
    with tempfile.TemporaryDirectory(prefix='efs-k249-mut-') as d:
        f = Path(d) / Path(path).name
        f.write_text(src)
        if path == PW:
            shutil.copy(root / 'src/client/put_window.h', d)
        env = dict(os.environ, **{VAR[path]: str(f)})
        try:
            r = subprocess.run([sys.executable, str(root / TEST[test][0])] + TEST[test][1:], env=env,
                               capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired:
            return 'killed'
    if r.returncode == 0:
        return 'SURVIVED'
    return 'build error' if ' error:' in r.stderr and 'Assertion' not in r.stderr and 'FAIL' not in r.stdout + r.stderr else 'killed'


rounds = int(sys.argv[1]) if len(sys.argv) > 1 else 1
bad = 0
for name, m in MUTANTS.items():
    res = [run(*m) for _ in range(rounds)]
    k = res.count('killed')
    bad += k != rounds
    print('%-50s killed %d of %d %s' % (name, k, rounds, '' if k == rounds else sorted(set(res))), flush=True)
print('mutants: %d of %d killed in every round' % (len(MUTANTS) - bad, len(MUTANTS)))
sys.exit(1 if bad else 0)
