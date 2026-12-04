#!/usr/bin/env python3
"""clientflush piece 4: a sketch of the flush rule keyed to the bytes present at entry, run against
tests/test_flush_foreign_put_fail.py. Evidence for the design note, not a fix: src/ is not changed.

The rule: at entry, the flush of fsync()/close() records each chunk of the file that is dirty or in
a PUT, with the snapshot sequence that carries its present bytes (need = the entry's snap_seq, +1
when dirty: the next snapshot). It returns 0 only when each of them has a landed PUT of a snapshot
at or past its need (img_seq), PUTting itself any of them it finds dirty (a failed PUT re-dirties)
and otherwise waiting for a PUT window of the file to close. Windows of later bytes neither hold it
nor are waited for. It fails BUSY EFS_WAIT_B_MS after the last needed chunk landed (D64), or at the
caller's deadline.

The sketch replaces efs_dcache_flush_ino in a copy of src/client/write.c (adding
dcache_flush_needed_pass) and adds put_win_wait_close/put_win_close_count to a copy of
src/client/put_window.c, then runs the harness with WRITER_TEST_SOURCE and PUT_WINDOW_SOURCE.
The harness models dcache_entry_needs and dcache_landed_seq (in a fix: a walk of the inode's dcache
entries reading dirty/snap_seq/snapshots, and the entry's img_seq).
Required: every case of the harness PASS (devel: a, b, c, e FAIL).
Usage: python3 scripts/evidence/clientflush/flush_rule_sketch.py [harness args]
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
        if (w == 0 && !stole) { /* needed, not landed, neither dirty nor in a PUT: by reading, never */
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

/* 0: no window of ino is open; 1: a window closed since `seen`; EFS_ERR_BUSY at the bound. */
int put_win_wait_close(efs_ino_t ino, uint64_t seen, unsigned max_ms)
{
    const uint64_t end = efs_wait_current() ? 0 : efs_wait_now_ms() + max_ms;
    struct efs_wait wait;
    int rc = 0;

    pthread_mutex_lock(&put_win_mu);
    efs_wait_begin(&wait);
    for (;;) {
        int open = 0;
        for (struct put_win *w = put_wins; w && !open; w = w->next)
            open = w->ino == ino;
        if (!open)
            break;
        if (put_win_closes != seen) {
            rc = 1;
            break;
        }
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

m = re.search(r'^int efs_dcache_flush_ino\(efs_ino_t ino\)\n\{', write, re.M)
assert m, 'efs_dcache_flush_ino'
write2 = write[:m.start()] + FLUSH + write[write.index('\n}', m.end()) + 2:]
o = '    efs_cv_broadcast(&put_win_cv);\n    pthread_mutex_unlock(&put_win_mu);\n    efs_buf_pressure_progress();\n}'
assert pw.count(o) == 1, 'put_win_close tail'
pw2 = pw.replace(o, '    put_win_closes++;\n' + o, 1)
a = pw2.index('int put_win_open(')
pw2 = pw2[:a] + 'static uint64_t put_win_closes;\n' + pw2[a:]
pw2 += WAIT.replace('static uint64_t put_win_closes;\n', '', 1)
with tempfile.TemporaryDirectory(prefix='efs-flush-sketch-') as d:
    (Path(d) / 'write.c').write_text(write2)
    (Path(d) / 'put_window.c').write_text(pw2)
    env = dict(os.environ, WRITER_TEST_SOURCE=str(Path(d) / 'write.c'), PUT_WINDOW_SOURCE=str(Path(d) / 'put_window.c'))
    r = subprocess.run([sys.executable, str(ROOT / 'tests/test_flush_foreign_put_fail.py')] + sys.argv[1:],
                       env=env, capture_output=True, text=True, timeout=600)
sys.stdout.write(r.stdout)
sys.stderr.write(r.stderr[-3000:])
print('sketch: harness rc=%d' % r.returncode)
sys.exit(r.returncode)
