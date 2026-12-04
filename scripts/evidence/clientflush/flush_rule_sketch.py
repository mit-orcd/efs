#!/usr/bin/env python3
"""clientflush piece 4: two sketches of the flush of fsync()/close(), run against
tests/test_flush_foreign_put_fail.py. Evidence for the design note, not a fix: src/ is not changed; each sketch edits
temporary copies of src/client/write.c and src/client/put_window.c and runs the harness on them.

--rule step1 (default): K249 alone, today's window wait kept. A PUT that fails and leaves its chunk to send again is
counted (put_win_failed, in dcache_flush_keep after the re-dirty and before its window closes; in a fix also at the other failure exits that
re-dirty, write.c 8930-8935, 8951-8956, 9003-9010, 9330-9336, 9350-9362, 9398-9470). The flush reads the count before
its first pass; when it moved by the end of today's sequence (pass, wait, second pass), it runs the sequence again.
With no failed PUT it runs exactly devel's sequence. Required: every case but e passes (e is K171, not addressed).

--rule first: the first note's rule (need per entry chunk, done when object_seq >= need), kept as it was reviewed, to
show it fails the cases the review named (e: D1, h: D2, i: D4).

Usage: python3 scripts/evidence/clientflush/flush_rule_sketch.py [--rule step1|first] [--mutants] [cases]
--mutants: also run each mutant of the rule; each must make the harness fail (killed).
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
write = (ROOT / 'src/client/write.c').read_text()
pw = (ROOT / 'src/client/put_window.c').read_text()

FLUSH = r'''/* SKETCH (clientflush piece 4): PUT the chunks the flush needs that are dirty; *left counts
 * the needed chunks not yet landed at the pass's start, *stole the PUTs it sent. */
static int dcache_flush_needed_pass(efs_ino_t ino, const uint32_t *cis, const uint64_t *need, int n,
                                    int *left, int *stole)
{
    struct flush_pipe pipe;

    flush_pipe_init(&pipe);
    *left = *stole = 0;
    for (int i = 0; i < n && pipe.rc == EFS_OK; i++) {
        if (dcache_landed_seq(ino, cis[i]) >= need[i])
            continue;
        (*left)++;
        if (efs_client_rpc_deadline_ms() && efs_client_rpc_past_deadline()) {
            pipe.rc = EFS_ERR_BUSY;
            break;
        }
        uint8_t *copy = NULL;
        uint32_t len = 0, end = 0, doff = 0, dlen = 0;
        uint64_t bg = 0, seq = 0;
        struct efs_chunk_entry obs;
        int have_obs = 0;
        int st = dcache_steal_dirty(ino, cis[i], &copy, &len, &bg, &seq, &end, &doff, &dlen, &obs, &have_obs);
        if (st < 0 && dcache_retire_gone(ino, cis[i], st))
            continue;
        if (st < 0)
            pipe.rc = st;
        else if (st > 0) {
            (*stole)++;
            if (flush_pipe_add(&pipe, ino, cis[i], copy, len, bg, seq, end, doff, dlen,
                               have_obs ? &obs : NULL) != EFS_OK)
                break;
        }
    }
    (void)flush_pipe_drain(&pipe);
    return pipe.rc;
}

int efs_dcache_flush_ino(efs_ino_t ino)
{
    EFS_METRIC_SCOPE(EM_FLUSH);
    uint32_t *cis = NULL;
    uint64_t *need = NULL;
    int n = dcache_entry_needs(ino, &cis, &need);
    int rc = EFS_OK;

    if (n < 0)
        return n;
    uint64_t moved = efs_wait_now_ms();
    for (;;) {
        uint64_t seen = put_win_close_count();
        int left, stole, still = 0;
        rc = dcache_flush_needed_pass(ino, cis, need, n, &left, &stole);
        if (rc != EFS_OK)
            break;
        for (int i = 0; i < n; i++)
            still += dcache_landed_seq(ino, cis[i]) < need[i];
        if (!still)
            break;
        if (still < left)
            moved = efs_wait_now_ms(); /* a needed chunk landed: progress (D64) */
        if (efs_wait_now_ms() - moved >= EFS_WAIT_B_MS) {
            rc = EFS_ERR_BUSY;
            break;
        }
        int w = put_win_wait_close(ino, seen, 8000u);
        if (w < 0) {
            fprintf(stderr, "dcache-flush-fail ino=%llu stage=put-window rc=%d\n",
                    (unsigned long long)ino, w);
            rc = w;
            break;
        }
        if (w == 0 && !stole) { /* needed, not landed, nothing closed, none dirty, none in a PUT: by reading, never */
            rc = EFS_ERR_IO;
            break;
        }
    }
    free(cis);
    free(need);
    return rc;
}
'''

WAIT = r'''
/* SKETCH (clientflush piece 4): closes of any window, under put_win_mu. */
static uint64_t put_win_closes;
uint64_t put_win_close_count(void)
{
    pthread_mutex_lock(&put_win_mu);
    uint64_t v = put_win_closes;
    pthread_mutex_unlock(&put_win_mu);
    return v;
}

/* 1: a window closed since `seen`; 0: none closed and no window of ino is open; EFS_ERR_BUSY at the bound. */
int put_win_wait_close(efs_ino_t ino, uint64_t seen, unsigned max_ms)
{
    const uint64_t end = efs_wait_current() ? 0 : efs_wait_now_ms() + max_ms;
    struct efs_wait wait;
    int rc = 0;

    pthread_mutex_lock(&put_win_mu);
    efs_wait_begin(&wait);
    for (;;) {
        if (put_win_closes != seen) { /* first: a close since `seen` may have re-dirtied or landed a needed chunk */
            rc = 1;
            break;
        }
        int open = 0;
        for (struct put_win *w = put_wins; w && !open; w = w->next)
            open = w->ino == ino;
        if (!open)
            break;
        if (end && efs_wait_now_ms() >= end) {
            rc = EFS_ERR_BUSY;
            break;
        }
        int slept = efs_wait_cond(&wait, &put_win_cv, &put_win_mu, NULL, end);
        if (slept != EFS_OK) {
            rc = slept;
            break;
        }
    }
    efs_wait_end(&wait, NULL);
    pthread_mutex_unlock(&put_win_mu);
    return rc;
}
'''

STEP1_PW = r"""
/* SKETCH step 1 (clientflush piece 4, K249): failed PUTs that left their chunk to send again, all inodes. */
static uint64_t put_win_fails;
void put_win_failed(void) { __atomic_add_fetch(&put_win_fails, 1, __ATOMIC_RELEASE); }
uint64_t put_win_failures(void) { return __atomic_load_n(&put_win_fails, __ATOMIC_ACQUIRE); }
"""
STEP1_EDITS = [  # (old, new) in write.c; each must occur once
    ('int efs_dcache_flush_ino(efs_ino_t ino)\n{\n    EFS_METRIC_SCOPE(EM_FLUSH);\n    int rc = dcache_flush_ino_pass(ino, 0);\n    int w;\n',
     'void put_win_failed(void);\nuint64_t put_win_failures(void);\n'
     'int efs_dcache_flush_ino(efs_ino_t ino)\n{\n    EFS_METRIC_SCOPE(EM_FLUSH);\n'
     '    uint64_t fails = put_win_failures(); /* K249: read before the pass lists the dirty chunks */\n'
     '    int rc = dcache_flush_ino_pass(ino, 0);\n    int w;\n\nagain:\n'),
    ('    if (w == 1)\n        rc = dcache_flush_ino_pass(ino, 0);\n    return rc;\n}',
     '    if (w == 1)\n        rc = dcache_flush_ino_pass(ino, 0);\n'
     '    if (rc == EFS_OK && put_win_failures() != fails) {\n'
     '        /* K249: a PUT failed since the count was read and left its chunk to send again: the pass\n'
     '         * may have missed it (it was in another flusher\'s window then) and the wait may not have\n'
     '         * seen its window. The same sequence again; only a further failed PUT repeats it. */\n'
     '        fails = put_win_failures();\n        rc = dcache_flush_ino_pass(ino, 0);\n        goto again;\n    }\n'
     '    return rc;\n}'),
    ('            DTRACE(e, "keep-putfail");\n        }\n        pthread_mutex_unlock(mu);',
     '            DTRACE(e, "keep-putfail");\n        }\n'
     '        put_win_failed(); /* K249: after the re-dirty, before its window closes */\n'
     '        pthread_mutex_unlock(mu);'),
]
STEP1_MUTANTS = [
    ('count: not raised in dcache_flush_keep', 'write',
     '        put_win_failed(); /* K249: after the re-dirty, before its window closes */\n', ''),
    ('count: read after the first pass lists', 'write',
     '    uint64_t fails = put_win_failures(); /* K249: read before the pass lists the dirty chunks */\n'
     '    int rc = dcache_flush_ino_pass(ino, 0);\n',
     '    int rc = dcache_flush_ino_pass(ino, 0);\n    uint64_t fails = put_win_failures();\n'),
    ('again: a further round without a failed PUT', 'write',
     '    if (rc == EFS_OK && put_win_failures() != fails) {', '    if (rc == EFS_OK && (put_win_failures() != fails || 1)) {'),
    ('again: the pass only, no wait', 'write',
     '        rc = dcache_flush_ino_pass(ino, 0);\n        goto again;\n',
     '        rc = dcache_flush_ino_pass(ino, 0);\n        if (rc == EFS_OK && put_win_failures() != fails) {\n'
     '            fails = put_win_failures();\n            rc = dcache_flush_ino_pass(ino, 0);\n        }\n        if (0)\n            goto again;\n        return rc;\n'),
]
RULE = 'first' if '--rule=first' in sys.argv or ('--rule' in sys.argv and sys.argv[sys.argv.index('--rule') + 1] == 'first') else 'step1'


# Mutants of the rule: (name, where, old, new). 'harness' edits the harness's model of the entry walk,
# which a fix writes in write.c.
MUTANTS = [
    ('set: taken again each round (chases later bytes)', 'write',
     '    for (;;) {\n        uint64_t seen = put_win_close_count();',
     '    for (;;) {\n        free(cis);\n        free(need);\n        n = dcache_entry_needs(ino, &cis, &need);\n'
     '        uint64_t seen = put_win_close_count();'),
    ('set: an in-flight chunk left out (dirty ones only)', 'harness',
     '(g_ent[ci].dirty || ld(&inflight[ci]))', '(g_ent[ci].dirty)'),
    ('need: not raised for a dirty chunk', 'harness',
     'g_ent[ci].snap_seq + (g_ent[ci].dirty ? 1 : 0)', 'g_ent[ci].snap_seq'),
    ('pass: a needed dirty chunk is not PUT again (wait only)', 'write',
     '        int st = dcache_steal_dirty(ino, cis[i],', '        int st = 0;\n        if (0) st = dcache_steal_dirty(ino, cis[i],'),
    ('wait: "none open" answered before "a close since seen"', 'pw',
     '        if (put_win_closes != seen) { /* first', '        if (put_win_closes != seen && 0) { /* first'),
]


def build(mutant=None):
    h = (ROOT / 'tests/test_flush_foreign_put_fail.py').read_text()
    for o, n in (('root = Path(__file__).resolve().parents[1]', 'root = Path(%r)' % str(ROOT)),
                 ('sys.path.insert(0, str(Path(__file__).resolve().parent))', 'sys.path.insert(0, %r)' % str(ROOT / 'tests'))):
        assert h.count(o) == 1, o
        h = h.replace(o, n)
    flush = FLUSH
    if mutant and RULE == 'first':
        if mutant[1] == 'write':
            assert flush.count(mutant[2]) == 1, mutant[0]
            flush = flush.replace(mutant[2], mutant[3])
        elif mutant[1] == 'pw':
            pass
        else:
            assert h.count(mutant[2]) == 1, mutant[0]
            h = h.replace(mutant[2], mutant[3])
    if RULE == 'step1':
        w = write
        for old, new in STEP1_EDITS:
            assert w.count(old) == 1, old[:60]
            w = w.replace(old, new)
        if mutant:
            assert w.count(mutant[2]) == 1, mutant[0]
            w = w.replace(mutant[2], mutant[3])
        return w, pw + STEP1_PW, h
    m = re.search(r'^int efs_dcache_flush_ino\(efs_ino_t ino\)\n\{', write, re.M)
    assert m, 'efs_dcache_flush_ino'
    w = write[:m.start()] + flush + write[write.index('\n}', m.end()) + 2:]
    o = '    efs_cv_broadcast(&put_win_cv);\n    pthread_mutex_unlock(&put_win_mu);\n    efs_buf_pressure_progress();\n}'
    assert pw.count(o) == 1, 'put_win_close tail'
    p2 = pw.replace(o, '    put_win_closes++;\n' + o, 1)
    a = p2.index('int put_win_open(')
    p2 = p2[:a] + 'static uint64_t put_win_closes;\n' + p2[a:]
    wait = WAIT.replace('static uint64_t put_win_closes;\n', '', 1)
    if mutant and mutant[1] == 'pw':
        assert wait.count(mutant[2]) == 1, mutant[0]
        wait = wait.replace(mutant[2], mutant[3])
    return w, p2 + wait, h


def run(mutant, args):
    w, p2, h = build(mutant)
    with tempfile.TemporaryDirectory(prefix='efs-flush-sketch-') as d:
        (Path(d) / 'write.c').write_text(w)
        (Path(d) / 'put_window.c').write_text(p2)
        (Path(d) / 'harness.py').write_text(h)
        env = dict(os.environ, WRITER_TEST_SOURCE=str(Path(d) / 'write.c'), PUT_WINDOW_SOURCE=str(Path(d) / 'put_window.c'))
        return subprocess.run([sys.executable, str(Path(d) / 'harness.py')] + args, env=env,
                              capture_output=True, text=True, timeout=600)


args = [a for a in sys.argv[1:] if a not in ('--mutants', '--rule', 'first', 'step1', '--rule=first', '--rule=step1')]
if RULE == 'step1' and not args:
    args = ['a', 'b', 'c', 'd', 'f', 'g', 'h', 'i', 'j', 'k', 'm']  # e is K171: step 1 leaves it as devel has it
print('rule: %s' % RULE)
r = run(None, args)
sys.stdout.write(r.stdout)
sys.stderr.write(r.stderr[-3000:])
print('sketch: harness rc=%d' % r.returncode)
rc = r.returncode
if '--mutants' in sys.argv[1:]:
    killed = 0
    for mu in (STEP1_MUTANTS if RULE == 'step1' else MUTANTS):
        r = run(mu, args)
        out = r.stdout + r.stderr
        fails = sorted(set(re.findall(r'^case (\w)\b.*(?:FAIL|never saw)', out, re.M)))
        if not fails:
            fails = ['(no case failed: ' + (out.strip().splitlines() or ['?'])[-1][:120] + ')']
        print('mutant %-58s %s %s' % (mu[0], 'killed' if r.returncode else 'SURVIVED', 'cases ' + ' '.join(fails)))
        killed += r.returncode != 0
    n = len(STEP1_MUTANTS if RULE == 'step1' else MUTANTS)
    print('mutants killed %d/%d' % (killed, n))
    rc = rc or killed != n
sys.exit(rc)
