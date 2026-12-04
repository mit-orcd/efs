#!/usr/bin/env python3
"""clientflush piece 4, C: the slot flush's failed PUT of a chunk whose node moved into the slot's head while the
PUT ran leaves the chunk clean with the unsent bytes (red on devel; no row yet).

In POSIX terms: write() returned the full count for chunk N of file F. The slot flush
(dcache_flush_slot_inner_budgeted: the flush of all slots, write.c 9525, or the inline help of a write() past
twice the soft target, 12094) takes N: it copies the body and clears dirty (9311-9316). N's node is not the
slot's head: another chunk A is. While N's PUT runs, A is dropped (dcache_drop_locked, the head branch: the
next node, N, is copied into the head and freed, 7873). N's PUT fails. dcache_chain_has (9418) no longer finds
the old node; the moved copy (cur) still has its body, so 9427 (`!cur->data`) re-marks nothing, and the comment
at 9439 says "re-dirtied". N is clean: a later fsync()/close() of F finds nothing dirty and returns 0, its bytes
are on no storage node, another mount reads the old content, and the bytes go when the cache entry goes.

Compiled for real: dcache_flush_slot_inner_budgeted, dcache_drop_locked, dcache_chain_has, dcache_keep_on_drop,
dcache_snapshot_done_locked, dcache_snapshot_committed_after, dcache_retire_gone, dcache_cut_at_lost,
dcache_full_overwrite (write.c), and put_window.c and progress.c. Stubbed: one slot whose chain is head A (file 2,
chunk 0: clean, reported, nothing pinned, so a drop-if-clean of it goes ahead) and N (file 1, chunk 0: dirty, a
whole image, so no merge base is fetched); the PUT (fails, after dropping A as efs_dcache_drop_if_clean does,
write.c 7919-7921); the dirty list, pins and metadata allocator.

Asserted where an application sees it: after the failed PUT, N must be dirty (a later fsync()/close() sends it
again) or the call that ran the flush must carry an error a later fsync()/close() of F returns. On devel N is
clean and nothing records an error for F: FAIL.
Not wired (red on devel). Usage: test_slot_flush_node_move.py
Sanitizers: EFS_TEST_TSAN=1 / EFS_TEST_SANITIZE=1. Source: WRITER_TEST_SOURCE.
"""
from pathlib import Path
import os
import re
import subprocess
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
import sanitize_env  # noqa: E402

root = Path(__file__).resolve().parents[1]
write = Path(os.environ.get('WRITER_TEST_SOURCE', root / 'src/client/write.c')).read_text()


def function(name):
    m = re.search(r'^static [^\n;]*\b' + name + r'\([^;]+?\)\n\{', write, re.M)
    if not m:
        raise RuntimeError(name)
    return write[m.start():write.index('\n}', m.end()) + 2]


def block(start):
    a = write.index(start)
    return write[a:write.index('\n};', a) + 3]


source = r'''
#include "client_internal.h"
__attribute__((unused)) static uint64_t g_puts_done;
#include "put_window.h"
#include "efs/writer_state.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define DCACHE_NR 32
#define DTRACE(...) ((void)0)
#define CS EFS_MIN_CHUNK_SIZE
void efs_buf_pressure_progress(void) {}
''' + block('struct dcache_ent {') + r'''
static struct { struct dcache_ent e[1]; } g_dcache;
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER, io = PTHREAD_MUTEX_INITIALIZER;
struct efs_client g_client;
uint64_t efs_client_rpc_deadline_ms(void) { return 0; }
uint64_t efs_net_deadline_ms(void) { return 0; } /* progress.c */
static uint32_t dcache_slot(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; return 0; }
static pthread_mutex_t *dcache_mu(uint32_t s) { (void)s; return &mu; }
static pthread_mutex_t *dcache_io_mu(uint32_t s) { (void)s; return &io; }
/* As write.c's dcache_find_meta and dcache_find (which also needs a body). */
static struct dcache_ent *dcache_find_meta(uint32_t s, efs_ino_t ino, uint32_t ci)
{
    for (struct dcache_ent *e = &g_dcache.e[s]; e; e = e->next)
        if (e->ino == ino && e->ci == ci)
            return e;
    return NULL;
}
static struct dcache_ent *dcache_find(uint32_t s, efs_ino_t ino, uint32_t ci)
{
    for (struct dcache_ent *e = &g_dcache.e[s]; e; e = e->next)
        if (e->data && e->ino == ino && e->ci == ci)
            return e;
    return NULL;
}
static uint64_t data_chunk_size(void) { return CS; }
static uint64_t g_seq = 40;
static uint64_t dcache_seq_next(struct dcache_ent *e) { return e->snap_seq = ++g_seq; }
static uint64_t dcache_seq_now(void) { return g_seq; }
static void dcache_dirty_unlink(struct dcache_ent *e, uint32_t s) { (void)s; e->on_dirty = 0; }
static void dcache_dirty_link(struct dcache_ent *e, uint32_t s) { (void)s; e->on_dirty = 1; }
static void dcache_set_dirty(struct dcache_ent *e, uint32_t s) { (void)s; e->dirty = e->on_dirty = 1; }
static void dcache_note_dirty_bytes(int64_t n) { (void)n; }
static void dcache_pin_add(struct dcache_ent *e) { e->pin_held = 1; }
static void dcache_pin_release(struct dcache_ent *e) { if (!e->snapshots) e->pin_held = 0; }
static void dcache_uncount_extra(efs_ino_t ino) { (void)ino; }
int efs_writer_state_free(struct efs_writer_state *s) { (void)s; return 0; }
void efs_buf_metadata_free(void *p, size_t n) { (void)n; free(p); }
void *efs_buf_alloc(uint32_t n) { return malloc(n); }
void efs_buf_free(void *p, uint32_t n) { (void)n; free(p); }
static void report_idle_ask(efs_ino_t i) { (void)i; }
static void meta_flush_queue(efs_ino_t i, unsigned d) { (void)i; (void)d; }
uint64_t efs_client_lost_byte(efs_ino_t ino) { (void)ino; return UINT64_MAX; }
int efs_client_rpc_getattr(uint32_t ex, efs_ino_t ino, struct efs_inode *out) { (void)ex; (void)ino; (void)out; return EFS_OK; }
static unsigned wb_errors;
int efs_wb_inode_stalled(efs_ino_t ino) { (void)ino; return wb_errors != 0; }
static int wb_error_record_add(efs_ino_t ino) { (void)ino; wb_errors++; return 0; }
static void dcache_given_up_drop(efs_ino_t ino, uint32_t ci, uint64_t gen, uint64_t seq) { (void)ino; (void)ci; (void)gen; (void)seq; abort(); }
static int dcache_fetch_merge_base(efs_ino_t ino, uint32_t ci, uint8_t *base, uint32_t len, struct efs_chunk_entry *obs, int *have)
{ (void)ino; (void)ci; (void)base; (void)len; (void)obs; (void)have; abort(); } /* N is a whole image: no base */
static void span_of(efs_ino_t ino, uint32_t ci, uint64_t bg, uint8_t nr, const uint32_t *off, const uint32_t *len, uint32_t cs, uint32_t *o, uint32_t *l)
{ (void)ino; (void)ci; (void)bg; (void)nr; (void)off; (void)len; (void)cs; *o = *l = 0; }
static void dcache_drop_locked(efs_ino_t ino, uint32_t ci, int skip_dirty);
static int dcache_snapshot_done_locked(struct dcache_ent *e);
static void dcache_snapshot_done(efs_ino_t ino, uint32_t ci) { pthread_mutex_lock(&mu); (void)dcache_snapshot_done_locked(dcache_find_meta(0, ino, ci)); pthread_mutex_unlock(&mu); }
static void dcache_install_image(struct dcache_ent *e, uint8_t *b, uint32_t n, uint64_t q) { (void)q; memcpy(e->data, b, n); }
static int put_rc = EFS_ERR_IO, drop_head_in_put = 1;
/* N's PUT: while it runs (no cache lock held), A at the head is dropped as efs_dcache_drop_if_clean does (7921). */
static int dcache_put_now(efs_ino_t ino, uint32_t ci, const uint8_t *body, uint32_t len, uint64_t bg, uint64_t seq,
                          uint32_t end, uint32_t off, uint32_t span, const struct efs_chunk_entry *obs)
{
    (void)ino; (void)ci; (void)body; (void)len; (void)bg; (void)seq; (void)end; (void)off; (void)span; (void)obs;
    assert(!pthread_mutex_trylock(&mu)); pthread_mutex_unlock(&mu);
    if (drop_head_in_put)
        dcache_drop_locked(2, 0, 1);
    return put_rc;
}
''' + function('dcache_keep_on_drop') + function('dcache_drop_locked') + function('dcache_chain_has') + \
    function('dcache_snapshot_done_locked') + function('dcache_snapshot_committed_after') + \
    function('dcache_retire_gone') + function('dcache_cut_at_lost') + function('dcache_full_overwrite') + \
    function('dcache_flush_slot_inner_budgeted') + r'''
int main(int argc, char **argv)
{
    (void)argc;
    drop_head_in_put = strcmp(argv[1], "control") != 0;
    struct dcache_ent *head = &g_dcache.e[0];
    /* A: file 2 chunk 0, clean, its object reported (committed == object), nothing pinned */
    *head = (struct dcache_ent){.ino = 2, .ci = 0, .len = CS, .have_base = 1, .object_gen = 5, .object_seq = 3,
                                .committed_object = 5, .committed_seq = 3, .base_gen = 5};
    head->data = calloc(1, CS);
    /* N: file 1 chunk 0, dirty, a whole image written by write() */
    struct dcache_ent *n = calloc(1, sizeof(*n));
    *n = (struct dcache_ent){.ino = 1, .ci = 0, .len = CS, .have_base = 1, .dirty = 1, .on_dirty = 1,
                             .base_gen = EFS_CHUNK_BASE_UNCOND, .wend = CS};
    n->data = malloc(CS);
    memset(n->data, 'W', CS);
    head->next = n;
    int rc = dcache_flush_slot_inner_budgeted(0, 1, 1);
    struct dcache_ent *e = dcache_find_meta(0, 1, 0);
    int dirty = e && e->dirty, moved = e == head;
    int body = e && e->data && e->data[0] == 'W';
    int windows = put_win_busy(1);
    int honest = dirty || wb_errors; /* unsent and marked, or an error a later fsync()/close() of F returns */
    printf("%s: flush rc=%d chunk(1,0) found=%d in_head=%d dirty=%d body_kept=%d wb_error=%u window_open=%d %s\n",
           argv[1], rc, e != NULL, moved, dirty, body, wb_errors, windows,
           honest ? "PASS" : "FAIL: the failed PUT's bytes are clean in the cache: a later fsync()/close() returns 0 "
                             "with them on no storage node");
    free(e ? e->data : NULL);
    return honest ? 0 : 1;
}
'''
with tempfile.TemporaryDirectory(prefix='efs-slot-node-move-') as d:
    p = Path(d) / 't.c'
    p.write_text(source)
    exe = p.with_suffix('')
    subprocess.run(['cc'] + sanitize_env.cflags() + ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror',
                    '-Wno-unused-function', '-pthread', '-g', '-I' + str(root / 'include'),
                    '-I' + str(root / 'src/client'), str(root / 'src/client/put_window.c'),
                    str(root / 'src/client/progress.c'), str(p), '-o', str(exe)], check=True)
    out = {}
    for case in ('control', 'moved'):
        r = subprocess.run(sanitize_env.wrap() + [str(exe), case], capture_output=True, text=True,
                           timeout=sanitize_env.timeout(30))
        sys.stdout.write(r.stdout)
        assert r.returncode in (0, 1) and 'WARNING:' not in r.stderr, r.stderr[-3000:]
        out[case] = r.returncode
assert out['control'] == 0, 'control: a failed PUT of a node that did not move must leave the chunk dirty'
assert out['moved'] == 0, 'node move: a failed slot-flush PUT left its chunk clean (write.c 9418-9439)'
print('slot flush: a failed PUT leaves its chunk dirty even when its node moved PASS')
