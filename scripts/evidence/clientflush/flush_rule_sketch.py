#!/usr/bin/env python3
"""clientflush piece 4: a sketch of the flush rule keyed to the bytes present at entry, run against
tests/test_flush_foreign_put_fail.py. Evidence for the design note, not a fix: src/ is not changed.

The rule: at entry, the flush of fsync()/close() records each chunk of the file that is dirty or in
a PUT, with the snapshot sequence that carries its present bytes (need = the entry's snap_seq, +1
when dirty: the next snapshot). It returns 0 only when each of them has a landed PUT of a snapshot
at or past its need (object_seq: the snapshot of the newest landed PUT), PUTting itself any of them it finds dirty (a failed PUT re-dirties)
and otherwise waiting for a PUT window of the file to close. Windows of later bytes neither hold it
nor are waited for. It fails BUSY EFS_WAIT_B_MS after the last needed chunk landed (D64), or at the
caller's deadline.

The sketch replaces efs_dcache_flush_ino in a copy of src/client/write.c (adding
dcache_flush_needed_pass) and adds put_win_wait_close/put_win_close_count to a copy of
src/client/put_window.c, then runs the harness with WRITER_TEST_SOURCE and PUT_WINDOW_SOURCE.
The harness models dcache_entry_needs and dcache_landed_seq (in a fix: a walk of the inode's dcache
entries reading dirty/snap_seq/snapshots, and the entry's object_seq).
Required: every case of the harness PASS (devel: a, b, c, e FAIL).
Usage: python3 scripts/evidence/clientflush/flush_rule_sketch.py [--mutants] [harness cases]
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
    if mutant:
        if mutant[1] == 'write':
            assert flush.count(mutant[2]) == 1, mutant[0]
            flush = flush.replace(mutant[2], mutant[3])
        elif mutant[1] == 'pw':
            pass
        else:
            assert h.count(mutant[2]) == 1, mutant[0]
            h = h.replace(mutant[2], mutant[3])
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


args = [a for a in sys.argv[1:] if a != '--mutants']
r = run(None, args)
sys.stdout.write(r.stdout)
sys.stderr.write(r.stderr[-3000:])
print('sketch: harness rc=%d' % r.returncode)
rc = r.returncode
if '--mutants' in sys.argv[1:]:
    killed = 0
    for mu in MUTANTS:
        r = run(mu, args)
        out = r.stdout + r.stderr
        fails = sorted(set(re.findall(r'^case (\w)\b.*(?:FAIL|never saw)', out, re.M)))
        if not fails:
            fails = ['(no case failed: ' + (out.strip().splitlines() or ['?'])[-1][:120] + ')']
        print('mutant %-58s %s %s' % (mu[0], 'killed' if r.returncode else 'SURVIVED', 'cases ' + ' '.join(fails)))
        killed += r.returncode != 0
    print('mutants killed %d/%d' % (killed, len(MUTANTS)))
    rc = rc or killed != len(MUTANTS)
sys.exit(rc)
