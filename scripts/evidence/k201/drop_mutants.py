#!/usr/bin/env python3
"""drop_mutants.py: each edit below breaks one rule of K201's discard or of its dead publication units; the unit test named must fail on it.

Copies include/, src/ and tests/ to a temporary directory per edit and runs the test there. Prints one line per edit;
exit 1 if an edit does not match exactly once or its test still passes. Mac or Linux, no daemons.
"""
import shutil, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[3]
W, O, H = 'src/client/write.c', 'src/client/ops.c', 'include/efs/wb_recovery.h'
UNIT, RUNTIME, RECOVERY = 'tests/test_k201_ordered_size.py', 'tests/test_wb_runtime.py', 'tests/test_wb_recovery.c'
PUB = 'tests/test_pub_units.py'
STALE, FOLD, FLUSH = ('tests/test_k38_stale_span_replay.py', 'tests/test_fold_observation.py',
                      'tests/test_put_window_callers.py')
OBJECT_OF = ('    if (e && e->object_gen &&\n'
             '        (e->committed_object != e->object_gen || e->committed_seq != e->object_seq)) {')
UNIT_OF = ('        if (!gen && e->object_gen &&\n'
           '            (e->committed_object != e->object_gen || e->committed_seq != e->object_seq))\n')
M = [
    # K171's gate, asked by the cut
    ('gate-not-asked', W, '            unit_gate_cut(published);', '            if (0) unit_gate_cut(published);', UNIT),
    ('gate-floor-is-cut', W, '            unit_gate_cut(published);', '            unit_gate_cut(cut);', UNIT),
    ('gate-on-lost-byte', W, 'if (cut < lost && hi > lo && car[hi - 1].ci >= from)', 'if (hi > lo && car[hi - 1].ci >= from)', UNIT),
    ('gate-with-nothing-held', W, 'if (cut < lost && hi > lo && car[hi - 1].ci >= from)', 'if (cut < lost && hi > lo)', UNIT),
    ('never-gone', W, 'int gone = cut != UINT64_MAX && cut == efs_client_lost_byte(ino);', 'int gone = 0;', UNIT),
    ('gone-without-a-record', W, 'int gone = cut != UINT64_MAX && cut == efs_client_lost_byte(ino);',
     'uint64_t l2;(void)efs_client_published(ino, &l2);int gone = cut != UINT64_MAX && cut == l2;', UNIT),
    ('byte-chunk-left', W, 'grown[(*nheld)++] = (struct report_held){ino, (uint32_t)(cut / cs), 0};', '(void)0;', UNIT),
    ('truncated-still-dropped', W, 'if (!dead && lost == UINT64_MAX)\n        return 0;\n    int past', 'int past', UNIT),
    ('held-dropped', W, 'if (past && held)\n        return 0;', '', UNIT),
    ('unpublished-below-dropped', W, 'if (!past && (!had || held || busy))', 'if (!past && (!had || held || (busy && 0)))', UNIT),
    ('loss-not-told', W, 'if (wend) /* told before', 'if (wend && 0) /* told before', UNIT),
    ('flight-dropped', W, '(efs_writer_state_owned(e->writer) || e->snapshots)', 'efs_writer_state_owned(e->writer)', UNIT),
    ('stall-kept', W, 'if (e->stalled) { /* its pending error', 'if (0 && e->stalled) { /* its pending error', UNIT),
    ('dropped-counted-held', W, '            left++;\n        }\n        if (i + 1 < nheld',
     '            left++;\n        } else\n            left++;\n        if (i + 1 < nheld', UNIT),
    ('row-kept', W, '    export_forget_unreported(ino, ci);\n    efs_rdcache_invalidate(ino, ci);\n    pthread_mutex_lock',
     '    if (0) export_forget_unreported(ino, ci);\n    efs_rdcache_invalidate(ino, ci);\n    pthread_mutex_lock', UNIT),
    ('no-entry-not-noted', W, 'end = base + data_chunk_size();\n    if (e && e->object_gen', '(void)0;\n    if (e && e->object_gen', UNIT),
    ('error-not-counted', W, 'if (noted)\n        wb_error_given_up(ino);', 'if (noted && 0)\n        wb_error_given_up(ino);', UNIT),
    ('unrecorded-counted', W, 'if (noted)\n        wb_error_given_up(ino);', 'if (noted || 1)\n        wb_error_given_up(ino);', UNIT),
    ('unit-not-killed', W, 'if (end && unit_kill(ino, ci, &at, &end))', 'if (end && 0 && unit_kill(ino, ci, &at, &end))', UNIT),
    ('unit-start-not-noted', W, 'if (end && unit_kill(ino, ci, &at, &end))', 'if (end && unit_kill(ino, ci, &at, &end) && 0)', UNIT),
    ('unmount-unit-not-killed', W, 'if (unit_kill(ino, ci, &at, &end) && end)', 'if (0 && unit_kill(ino, ci, &at, &end) && end)', UNIT),
    ('unmount-chunk-not-noted', W, 'efs_client_lost_note(ino, base + (e->object_gen ? stored : 0), end);', '(void)stored;', UNIT),
    ('member-end-ignored', W, 'if (w > *end)\n            *end = w;', 'if (0 && w > *end)\n            *end = w;', UNIT),
    ('byte-unit-lives', W, 'if (lost != UINT64_MAX && unit_kill(', 'if (lost != UINT64_MAX && 0 && unit_kill(', UNIT),
    ('one-chunk-joins-dead', W, ' &&\n        !__atomic_load_n(&g_unit_dead, __ATOMIC_ACQUIRE))', ')', PUB),
    ('kill-not-counted', W, '__atomic_add_fetch(&g_unit_dead, 1, __ATOMIC_RELEASE);\n            u->span[k].dead',
     '(void)0;\n            u->span[k].dead', UNIT),
    ('retired-still-counted', W, '__atomic_sub_fetch(&g_unit_dead, 1, __ATOMIC_RELEASE);\n            u->span[k] = u->span[--u->n];\n        } else\n',
     '(void)0;\n            u->span[k] = u->span[--u->n];\n        } else\n', UNIT),
    ('dead-records-stay', W, 'if (!sp->dead)\n                continue;', 'if (1)\n                continue;', UNIT),
    ('dead-held-twice', W, 'if (grown[h].ino != ino ||', 'if (1 || grown[h].ino != ino ||', UNIT),
    ('dead-not-told-apart', W, 'held[i].gone == 2, &chunks', '0, &chunks', UNIT),
    ('dead-below-kept', W, 'int past = dead || (uint64_t)ci * cs >= lost;', 'int past = (uint64_t)ci * cs >= lost;', UNIT),
    ('forgot-not-asked-again', W, 'efs_client_map_opened(ino); /* the rows', 'if (0) efs_client_map_opened(ino); /* the rows', UNIT),
    ('dead-not-retired', W, '    free(ci);\n    unit_retire_dead(ino);', '    free(ci);\n    if (0) unit_retire_dead(ino);', UNIT),
    ('copying-retired', W, 'int empty = !sp->writers;', 'int empty = 1;', UNIT),
    ('shape-retires-dead', W, 'int whole = sp->writers == 0 && !sp->dead, any = 0;', 'int whole = sp->writers == 0, any = 0;', UNIT),
    ('success-retires-dead', W, '!u->span[k].writers && !u->span[k].dead) {', '!u->span[k].writers) {', UNIT),
    ('write-joins-dead', W, '} else if (unit_empty(ino, &u->span[k])) {', '} else if (1 || unit_empty(ino, &u->span[k])) {', PUB),
    ('rest-not-swept', W, '            report_drop_rest(ino, &chunks, &bytes, &kept);', '            if (0) report_drop_rest(ino, &chunks, &bytes, &kept);', UNIT),
    ('rest-takes-below', W, '|| (uint64_t)e->ci * cs < lost || e->snapshots)',
     '|| ((uint64_t)e->ci * cs < lost && 0) || e->snapshots)', UNIT),
    ('rest-takes-clean', W, 'if (e->ino != ino || !e->wend ||', 'if (e->ino != ino ||', UNIT),
    ('truncate-silent', O, 'if (cleared)\n        efs_wb_loss_cleared(ino);', 'if (cleared && 0)\n        efs_wb_loss_cleared(ino);', UNIT),
    ('lost-read-only-before-walk', W, '(void)efs_client_published(ino, &lost);\n        if (lost < cut)',
     '(void)efs_client_published;\n        if (lost < cut)', UNIT),
    ('lost-read-only-after-walk', W, 'cap[k], car ? car + lo : NULL, hi - lo);\n        if (lost < cut)\n            cut = lost;\n',
     'cap[k], car ? car + lo : NULL, hi - lo);\n        lost = UINT64_MAX;\n', UNIT),
    ('error-stays', W, 'while (n->given_up && efs_wb_error_resolve(&n->state))\n        --n->given_up;', '', RUNTIME),
    ('all-errors-end', W, 'while (n->given_up && efs_wb_error_resolve(&n->state))', 'while (efs_wb_error_resolve(&n->state))', RUNTIME),
    ('recovery-hides-it', W, 'n->state.lost = n->state.sequence; /* no call that ends the error may hide it */', '', RUNTIME),
    ('lost-ignored', H, '*cursor < s->lost || ', '', RECOVERY),
    ('stale-stored-end', W, '            de->stored_end = snap_end;\n',
     '            if (snap_seq == de->snap_seq)\n                de->stored_end = snap_end;\n', UNIT),
    ('kill-without-a-byte', W, '(void)efs_client_lost_note(ino, from, end); /* or', '(void)0; /* or', UNIT),
    ('busy-unmarked', W, 'return !(held || busy); /*', 'return 1; /*', UNIT),
    ('held-lost-without-memory', W, 'if (!grown)\n                continue; /* held entries stay',
     'if (!grown)\n                *nheld = 0;\n            if (!grown)\n                continue; /* held entries stay', UNIT),
    ('cleared-before-count-stays', W, 'wb_loss_settle(ino, n);\n    }\n    pthread_mutex_unlock',
     '}\n    pthread_mutex_unlock', RUNTIME),
    ('new-byte-ignored', W, 'if (!n->given_up || efs_client_lost_byte(ino) != UINT64_MAX)', 'if (!n->given_up || (efs_client_lost_byte(ino) != UINT64_MAX && 0))', RUNTIME),
    ('settled-stays-busy', W, 'int busy = e && !settled && (', 'int busy = e && (', UNIT),
    ('settled-loss-untold', W, 'if (e && (past || settled) && !held) {', 'if (e && past && !held) {', UNIT),
    ('settled-despite-dirty', W, 'int settled = e && !e->dirty &&', 'int settled = e &&', UNIT),
    ('settled-despite-uncommitted', W, 'e->committed_object == e->object_gen &&\n                  e->committed_seq == e->object_seq;', '1;', UNIT),
    ('older-put-lands', W, 'if (de && (!snap_seq || snap_seq >= de->object_seq)) {', 'if (de) {', UNIT),
    ('reput-end-lost', W, 'snap_seq, snap_end, 0, 0, obs);', 'snap_seq, 0 * snap_end, 0, 0, obs);', FOLD),
    ('snapshot-end-lost', W, '*end_out = e->wend;\n', '*end_out = 0;\n', FLUSH),
    ('body-replay-end-lost', W, 'uint32_t end = e->wend;', 'uint32_t end = 0 * e->wend;', FOLD),
    # which object a REPORT may name, what is marked again for it, and what counts as settled
    ('given-up-named', W, OBJECT_OF, '    if (e && e->object_gen && dcache_unpublished(e)) {', UNIT),
    ('dirty-reopens-published', W, OBJECT_OF, OBJECT_OF.replace('(e->committed', '(e->dirty || e->committed'), UNIT),
    ('dirty-object-unnamed', W, OBJECT_OF, OBJECT_OF.replace('(e->committed', '!e->dirty && (e->committed'), UNIT),
    ('unit-awaits-published', W, UNIT_OF, '        if (!gen && e->object_gen && dcache_unpublished(e))\n', UNIT),
    ('body-pin-marked', W, 'pending = e && !body_only && dcache_keep_on_drop(e);',
     'pending = e && body_only >= 0 && dcache_keep_on_drop(e);', UNIT),
    ('flying-pin-unmarked', W, 'int body_only = e && !e->dirty && !e->stalled && !e->snapshots &&',
     'int body_only = e && !e->dirty && !e->stalled &&', UNIT),
    ('objectless-pin-unmarked', W, 'e->object_gen && e->committed_object == e->object_gen && e->committed_seq == e->object_seq;\n    pending',
     'e->committed_object == e->object_gen && e->committed_seq == e->object_seq;\n    pending', UNIT),
    ('settled-without-object', W, 'int settled = e && !e->dirty && e->object_gen &&', 'int settled = e && !e->dirty &&', UNIT),
    ('replay-end-lost', W, 'end = e->stored_end; /*', 'end = 0; /*', STALE),
]


def run(where, test):
    if test.endswith('.c'):
        exe = where / 'unit'
        built = subprocess.run(['cc', '-std=gnu11', '-I' + str(where / 'include'), str(where / test), '-o', str(exe)],
                               capture_output=True, text=True)
        assert built.returncode == 0, built.stderr[-2000:]
        return subprocess.run([str(exe)], capture_output=True, text=True, timeout=120)
    return subprocess.run([sys.executable, str(where / test)], capture_output=True, text=True, timeout=300)


bad = 0
for name, path, old, new, test in M:
    with tempfile.TemporaryDirectory(prefix='efs-k201-mut-') as d:
        where = Path(d)
        for sub in ('include', 'src', 'tests'):
            shutil.copytree(root / sub, where / sub, ignore=shutil.ignore_patterns('*.o', '__pycache__'))
        text = (where / path).read_text()
        if text.count(old) != 1:
            print(f'{name}: matches {text.count(old)} times')
            bad += 1
            continue
        (where / path).write_text(text.replace(old, new))
        r = run(where, test)
        said = r.stdout + r.stderr
        # a failing check or assert counts; an edit that merely does not compile does not
        killed = r.returncode != 0 and ('K201 FAIL' in said or 'Assert' in said or 'assert' in said or 'SIGABRT' in said) \
            and 'error generated' not in said and 'errors generated' not in said and ': error:' not in said
        print(f'{name}: {"fails " + Path(test).name if killed else "NOT CAUGHT rc=%d %s" % (r.returncode, said[-600:])}', flush=True)
        bad += not killed
print(f'K201 drop mutants: {len(M) - bad} of {len(M)} caught')
sys.exit(1 if bad else 0)
