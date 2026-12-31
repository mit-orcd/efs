#!/usr/bin/env python3
"""D53 (clientflush piece c2): a write() piece whose upload failed must not be stored later.

In POSIX terms: pwrite() of a piece smaller than a chunk whose direct copy the cache refused (not -EAGAIN) goes to
the write-back pool, and the call gets the
job's result (efs_fuse/write.c 794, writeback.c 554-558). The job (chunk_put_worker) patches the cache with the
piece, takes the chunk and uploads it. When that upload fails, the call returns -1 (first piece) or the count of
the pieces before it (efs_fuse/write.c 813), so it reports the piece's bytes as not written. By D53 a failed call
changes nothing, later either. The case: the bytes must then not stay in the cache marked dirty for the file's next
flush. Equally fine for D53: the call counts the piece (job rc 0) and leaves the upload's failure to fsync().

Compiles the real chunk_put_worker, dcache_flush_complete and dcache_flush_keep (src/client/write.c). Stubs:
  - one cache entry: the patch (dcache_try_patch_run) writes the piece into it and marks it dirty;
  - the take (dcache_steal_dirty) copies it and marks it clean;
  - the upload (dcache_put_now) fails with EFS_ERR_IO;
  - no newer REPORT (dcache_snapshot_committed_after 0, no committed object), the inode exists
    (dcache_retire_gone 0);
  - the windows (put_win_failed, put_win_close) and the dirty accounting are no-ops.
The next flush is modelled as "the entry is dirty: its bytes are uploaded".
Red on devel 057029962: job rc EIO and the entry dirty with the piece's bytes (row K252; fixed by counting the
piece). See docs/status/2026-12/clientflush-close-rule-20261204.md section 21.
Usage: test_d53_failed_piece.py   (EFS_TEST_TSAN / EFS_TEST_SANITIZE pass through; WRITER_TEST_SOURCE for write.c)
"""
import dcache_own
from pathlib import Path
from put_worker_slice import inline_upload
import os
import re
import shlex
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sanitize_env import cflags, wrap  # noqa: E402

root = Path(__file__).resolve().parents[1]
text = Path(os.environ.get('WRITER_TEST_SOURCE', root / 'src/client/write.c')).read_text()


def fn(name):
    m = re.search(r'^(?:static )?[^\n;(]*\b' + name + r'\([^;]*?\)\n\{', text, re.M)
    assert m, name
    return text[m.start():text.index('\n}', m.end()) + 2]


def block(name):
    a = text.index(name + ' {')
    a = text.rfind('\n', 0, a) + 1
    return text[a:text.index('\n};', a) + 3]


code = dcache_own.CREDIT + r'''
#include "client_internal.h"
__thread int efs_put_background; /* K531: put_ticket_owner.c's */
#include "efs/put_ticket.h"
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define DTRACE(...) ((void)0)
#define CS 4096u
''' + block('struct chunk_put_job') + r'''
struct dcache_ent { efs_ino_t ino; uint32_t ci; uint8_t *data; int dirty; int committed_object; uint64_t committed_seq; };
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static uint8_t body[CS], old[CS];
static struct dcache_ent ent = { .ino = 7, .ci = 0, .data = body };
static uint64_t g_puts_done;
static int lost_recorded, keep_calls;
static uint32_t data_chunk_size(void) { return CS; }
static uint32_t dcache_slot(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; return 0; }
static pthread_mutex_t *dcache_mu(uint32_t s) { (void)s; return &mu; }
static struct dcache_ent *dcache_find(uint32_t s, efs_ino_t ino, uint32_t ci) { (void)s; return ino == ent.ino && ci == ent.ci ? &ent : NULL; }
static struct dcache_ent *dcache_find_meta(uint32_t s, efs_ino_t ino, uint32_t ci) { return dcache_find(s, ino, ci); }
static void dcache_set_dirty(struct dcache_ent *e, uint32_t s) { (void)s; e->dirty = 1; keep_calls++; }
static void dcache_note_dirty_bytes(int64_t n) { (void)n; }
static void dcache_install_image(struct dcache_ent *e, uint8_t *b, uint32_t n, uint64_t q) { (void)q; memcpy(e->data, b, n); }
static void dcache_snapshot_done(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; }
static int dcache_snapshot_committed_after(efs_ino_t ino, uint32_t ci, uint64_t seq) { (void)ino; (void)ci; (void)seq; return 0; }
static int dcache_retire_gone(efs_ino_t ino, uint32_t ci, int rc) { (void)ino; (void)ci; (void)rc; return 0; }
static void report_idle_ask(efs_ino_t ino) { (void)ino; }
static void wb_error_record_lost(efs_ino_t ino) { (void)ino; lost_recorded++; }
void put_win_failed(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; }
void put_win_close(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; }
void efs_buf_free(void *p, uint32_t n) { (void)n; free(p); }
/* The patch: the piece's bytes into the cached body, dirty (accepted). */
static int dcache_try_patch_run(efs_ino_t ino, uint64_t off, uint32_t n, const uint8_t *p)
{
    pthread_mutex_lock(&mu);
    assert(ino == ent.ino && off + n <= CS);
    memcpy(ent.data + off, p, n);
    ent.dirty = 1;
    pthread_mutex_unlock(&mu);
    return 0;
}
/* The take: a copy of the body for the upload, the entry clean while the PUT runs. */
static int dcache_steal_dirty(efs_ino_t ino, uint32_t ci, uint8_t **copy, uint32_t *len, uint64_t *bg, uint64_t *seq,
                              uint32_t *end, uint32_t *doff, uint32_t *dlen, struct efs_chunk_entry *obs, int *have_obs)
{
    (void)obs;
    pthread_mutex_lock(&mu);
    assert(ino == ent.ino && ci == ent.ci && ent.dirty);
    *copy = malloc(CS);
    memcpy(*copy, ent.data, CS);
    *len = CS; *bg = 1; *seq = 5; *end = CS; *doff = 0; *dlen = 0; *have_obs = 0;
    ent.dirty = 0;
    pthread_mutex_unlock(&mu);
    return 1;
}
/* The upload fails (a member refused it, the connection dropped). */
static int dcache_put_now(efs_ino_t ino, uint32_t ci, const uint8_t *p, uint32_t n, uint64_t bg, uint64_t q, uint32_t end,
                          uint32_t off, uint32_t len, const struct efs_chunk_entry *obs)
{
    (void)ino; (void)ci; (void)p; (void)n; (void)bg; (void)q; (void)end; (void)off; (void)len; (void)obs;
    return EFS_ERR_IO;
}
''' + '#define dcache_stop_refuses(e) 0 /* K508: no stop here */\n' + fn('dcache_flush_keep') + '\n' + fn('dcache_flush_complete') + '\n' + inline_upload(text) + fn('steal_and_put') + '\n' + fn('chunk_put_worker') + r'''
int main(void)
{
    memset(old, 'o', CS);
    memcpy(body, old, CS);            /* the file's stored contents, cached clean */
    static char piece[1024];
    memset(piece, 'P', sizeof(piece));
    struct chunk_put_job job = { .ino = 7, .ci = 0, .offset = 512, .end = 512 + sizeof(piece), .buf = piece };
    chunk_put_worker(&job);           /* the write-back job of the write() piece [512, 1536) */
    pthread_mutex_lock(&mu);
    int dirty = ent.dirty, has_piece = !memcmp(ent.data + 512, piece, sizeof(piece));
    pthread_mutex_unlock(&mu);
    /* What the write() learns: job rc != 0 is -1 (first piece) or a count ending before the piece (efs_fuse/write.c 813). */
    int reported_unwritten = job.rc != EFS_OK;
    /* What the file's next flush stores: a dirty entry's body. */
    int stored_later = dirty && has_piece;
    printf("job_rc=%d write_reports_piece_unwritten=%d entry_dirty=%d entry_holds_piece=%d lost_recorded=%d\n",
           job.rc, reported_unwritten, dirty, has_piece, lost_recorded);
    if (reported_unwritten && stored_later) {
        puts("D53 failed piece: FAIL: the write() reports the piece as not written and the next flush stores its bytes");
        return 1;
    }
    puts("D53 failed piece: a piece the write() reports as not written is not stored later PASS");
    return 0;
}
'''


def main():
    with tempfile.TemporaryDirectory(prefix='efs-d53-piece-') as d:
        c = Path(d) / 'test.c'
        c.write_text(code)
        exe = Path(d) / 'test'
        cc = shlex.split(os.environ.get('CC', 'cc')) + cflags() + [
            '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-pthread', '-Wno-unused-function', '-I' + str(root / 'include'),
            '-I' + str(root / 'src/client'), str(c), '-o', str(exe)]
        subprocess.run(cc, check=True)
        r = subprocess.run(wrap() + [str(exe)], capture_output=True, text=True)
        sys.stdout.write(r.stdout)
        sys.stderr.write(r.stderr[-4000:])
        assert 'WARNING: ThreadSanitizer' not in r.stderr, r.stderr[-4000:]
        sys.exit(r.returncode)


if __name__ == '__main__':
    main()
