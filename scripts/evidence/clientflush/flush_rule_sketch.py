#!/usr/bin/env python3
"""clientflush piece 4: two sketches of the flush of fsync()/close(), run against
tests/test_flush_foreign_put_fail.py. Evidence for the design note, not a fix: src/ is not changed; each sketch edits
temporary copies of src/client/write.c and src/client/put_window.c and runs the harness on them.

--rule step1 (default): K249 alone, today's window wait kept. Per inode, a PUT that fails and leaves its chunk to send
again is counted while a flush of that inode holds a pin (put_window.c: put_win_flush_begin/_failed_since/_end,
put_win_failed). Here only dcache_flush_keep counts (after its re-dirty, before dcache_flush_complete closes the
window); a fix counts at every failure exit that re-dirties (write.c 8930, 8951, 9003, 9330, 9356, and 9398-9470
under the shard mutex before the close). devel's sequence (pass, wait, second pass) becomes one round;
another round runs only when this inode's count moved during the round, and only while efs_wait_over (B after the
later of the flush's start and the operation's last event, or the thread deadline) is false; without a scope also
within the first wait's 8 s. With no failed PUT it runs exactly devel's sequence. Required: every case passes.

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
/* SKETCH step 1 (clientflush piece 4, K249): per inode, the failed PUTs that left their chunk to send
 * again, counted only while a flush of that inode holds a pin (a fix: here, or on the inode's
 * wb_inode_error node in write.c). Keyed by the inode, not the cache entry: an entry cleared or reused
 * (D4) does not lose a count. Under put_win_mu, the lock put_win_close already takes under the shard
 * mutex (write.c 9398), so a failure exit adds no lock order. */
struct put_win_fail {
    struct put_win_fail *next;
    efs_ino_t ino;
    uint64_t fails;
    unsigned pins;
};
static struct put_win_fail *put_win_failing;
static __thread uint64_t put_win_t_fails;     /* this thread's flush: its count at its round's start */
static struct put_win_fail *put_win_fail_find(efs_ino_t ino)
{
    struct put_win_fail *f = put_win_failing;
    while (f && f->ino != ino)
        f = f->next;
    return f;
}
int put_win_flush_begin(efs_ino_t ino)
{
    pthread_mutex_lock(&put_win_mu);
    struct put_win_fail *f = put_win_fail_find(ino);
    if (!f && (f = calloc(1, sizeof(*f))) != NULL) {
        f->ino = ino;
        f->next = put_win_failing;
        put_win_failing = f;
    }
    if (f) {
        f->pins++;
        put_win_t_fails = f->fails;
    }
    pthread_mutex_unlock(&put_win_mu);
    return f ? EFS_OK : EFS_ERR_NOMEM;
}
/* 1 when a PUT of ino failed since the round began; the next round starts now. */
int put_win_flush_failed_since(efs_ino_t ino)
{
    pthread_mutex_lock(&put_win_mu);
    struct put_win_fail *f = put_win_fail_find(ino);
    int moved = f->fails != put_win_t_fails;
    put_win_t_fails = f->fails;
    pthread_mutex_unlock(&put_win_mu);
    return moved;
}
void put_win_flush_end(efs_ino_t ino)
{
    pthread_mutex_lock(&put_win_mu);
    for (struct put_win_fail **at = &put_win_failing; *at; at = &(*at)->next)
        if ((*at)->ino == ino) {
            struct put_win_fail *f = *at;
            if (--f->pins == 0) {
                *at = f->next;
                free(f);
            }
            break;
        }
    pthread_mutex_unlock(&put_win_mu);
}
/* A failure exit, before the window closes, with the chunk dirty again or the shard mutex held until it is. */
void put_win_failed(efs_ino_t ino)
{
    pthread_mutex_lock(&put_win_mu);
    struct put_win_fail *f = put_win_fail_find(ino);
    if (f)
        f->fails++;
    pthread_mutex_unlock(&put_win_mu);
}
"""
STEP1_PW_EDITS = []  # put_win_wait_range is devel's
STEP1_EDITS = [  # (old, new) in write.c; each must occur once
    # devel's whole sequence becomes one round; its wait gets what is left of the first wait's bound
    ('int efs_dcache_flush_ino(efs_ino_t ino)\n{\n    EFS_METRIC_SCOPE(EM_FLUSH);\n',
     'static int dcache_flush_ino_seq(efs_ino_t ino, unsigned max_ms)\n{\n    EFS_METRIC_SCOPE(EM_FLUSH);\n'),
    ('    w = put_win_wait(ino, 8000u);\n', '    w = put_win_wait(ino, max_ms);\n'),
    ('    if (w == 1)\n        rc = dcache_flush_ino_pass(ino, 0);\n    return rc;\n}\n',
     '    if (w == 1)\n        rc = dcache_flush_ino_pass(ino, 0);\n    return rc;\n}\n\n'
     'int put_win_flush_begin(efs_ino_t ino);\nint put_win_flush_failed_since(efs_ino_t ino);\n'
     'void put_win_flush_end(efs_ino_t ino);\nvoid put_win_failed(efs_ino_t ino);\n'
     '/* K249: a PUT of this inode that failed during a round left its chunk dirty again, perhaps after the\n'
     ' * round\'s pass listed the dirty chunks and after its wait looked: one more round. No failure, one round:\n'
     ' * devel\'s sequence. A further round runs only within the call\'s bound: efs_wait_over (B after the\n'
     ' * later of the flush\'s start and the\n'
     ' * operation\'s last event, or the thread deadline), and without a scope the first wait\'s 8 s. */\n'
     'int efs_dcache_flush_ino(efs_ino_t ino)\n{\n'
     '    if (put_win_flush_begin(ino) != EFS_OK) /* no node (NOMEM): devel\'s one round */\n'
     '        return dcache_flush_ino_seq(ino, 8000u);\n'
     '    struct efs_wait loop;\n'
     '    efs_wait_begin(&loop);\n'
     '    const uint64_t end = efs_wait_now_ms() + 8000u;\n'
     '    int rc;\n\n'
     '    for (;;) {\n'
     '        uint64_t now = efs_wait_now_ms();\n'
     '        rc = dcache_flush_ino_seq(ino, now < end ? (unsigned)(end - now) : 0u);\n'
     '        if (rc != EFS_OK || !put_win_flush_failed_since(ino))\n            break;\n'
     '        if (efs_wait_over(&loop) || (!efs_wait_current() && efs_wait_now_ms() >= end)) {\n'
     '            rc = EFS_ERR_BUSY; /* a fix logs dcache-flush-fail stage=put-retry */\n'
     '            break;\n'
     '        }\n'
     '    }\n'
     '    efs_wait_end(&loop, NULL);\n'
     '    put_win_flush_end(ino);\n'
     '    return rc;\n}\n'),
    ('            DTRACE(e, "keep-putfail");\n        }\n        pthread_mutex_unlock(mu);',
     '            DTRACE(e, "keep-putfail");\n        }\n'
     '        put_win_failed(ino); /* K249: chunk dirty again, its window not yet closed */\n'
     '        pthread_mutex_unlock(mu);'),
]
STEP1_MUTANTS = [
    ('count: not raised in dcache_flush_keep', 'write',
     '        put_win_failed(ino); /* K249: chunk dirty again, its window not yet closed */\n', ''),
    ('count: read after the first pass lists', 'write',  # the first round's snapshot taken after its pass
     '    int rc = dcache_flush_ino_pass(ino, 0);\n    int w;\n',
     '    int rc = dcache_flush_ino_pass(ino, 0);\n    int w;\n'
     '    if (max_ms > 7990u)\n        (void)put_win_flush_failed_since(ino);\n'),
    ('rounds: one only (devel)', 'write',
     '        if (rc != EFS_OK || !put_win_flush_failed_since(ino))\n',
     '        if (put_win_flush_failed_since(ino) || 1)\n'),
    ('rounds: no failure check (a round whenever the round ended OK)', 'write',
     '        if (rc != EFS_OK || !put_win_flush_failed_since(ino))\n',
     '        if (rc != EFS_OK || (!put_win_flush_failed_since(ino) && 0))\n'),
    ('bound: no check before a further round', 'write',
     '        if (efs_wait_over(&loop) || (!efs_wait_current() && efs_wait_now_ms() >= end)) {\n',
     '        if (0) {\n'),
    ('bound: a fresh bound each round', 'write',
     '        if (efs_wait_over(&loop) || (!efs_wait_current() && efs_wait_now_ms() >= end)) {\n',
     '        efs_wait_end(&loop, NULL);\n        efs_wait_begin(&loop);\n'
     '        if (efs_wait_over(&loop) || (!efs_wait_current() && efs_wait_now_ms() >= end)) {\n'),
    ('rounds: the pass only, no wait', 'write',
     '        rc = dcache_flush_ino_seq(ino, now < end ? (unsigned)(end - now) : 0u);\n',
     '        rc = end - now < 7990u ? dcache_flush_ino_pass(ino, 0) : dcache_flush_ino_seq(ino, now < end ? (unsigned)(end - now) : 0u);\n'),
    ('slot exit (stub): count raised after the re-dirty, outside the close', 'harness',
     '            failure_note();                       /* step 1: counted before the close, with mu held to the re-dirty */\n'
     '            put_win_close(INO, X);                /* 9398: the window closes first */\n'
     '            for (uint64_t t = now_ms(); !ld(&waits_done_pub) && now_ms() - t < 50;) sched_yield();\n'
     '            g_ent[X].dirty = 1;                   /* 9466-9470: then the failed PUT re-dirties */\n',
     '            put_win_close(INO, X);\n'
     '            for (uint64_t t = now_ms(); !ld(&waits_done_pub) && now_ms() - t < 50;) sched_yield();\n'
     '            g_ent[X].dirty = 1;\n'
     '            pthread_mutex_unlock(&mu);\n'
     '            for (uint64_t t = now_ms(); !ld(&flush_returned) && now_ms() - t < 50;) sched_yield();\n'
     '            failure_note();\n'
     '            pthread_mutex_lock(&mu);\n'),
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
        p2 = pw
        for old, new in STEP1_PW_EDITS:
            assert p2.count(old) == 1, old[:60]
            p2 = p2.replace(old, new)
        a = p2.index('int put_win_open(')
        p2 = p2[:a] + STEP1_PW + p2[a:]
        if mutant:
            target = {'write': w, 'pw': p2, 'harness': h}[mutant[1]]
            assert target.count(mutant[2]) == 1, mutant[0]
            target = target.replace(mutant[2], mutant[3])
            if mutant[1] == 'write': w = target
            elif mutant[1] == 'pw': p2 = target
            else: h = target
        return w, p2, h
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
    args = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h', 'i', 'j', 'k', 'm', 'n', 'o']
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
