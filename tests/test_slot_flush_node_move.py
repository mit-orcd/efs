#!/usr/bin/env python3
"""K250: a failed PUT of the slot flush (dcache_flush_slot_inner_budgeted: the flush of all slots, or the inline help
of a write() past twice the soft target) must mark its chunk unsent again even when the chunk's cache node moved while
the PUT ran, and must not bring bytes back into an entry that is not the flush's.

In POSIX terms: write() returned the full count for chunk N of file F. The slot flush takes N: it copies the body and
clears dirty, keeping e->data. While N's PUT runs, the slot's head A is dropped: dcache_drop_locked's head branch copies
the next node, N, into the head and frees it (*head = *n). N's PUT fails. Before the fix the flush looked for its old
node (dcache_chain_has), did not find it, and re-marked the moved copy only when it had no body, which it had: N stayed
clean, a later fsync()/close() of F returned 0 with the bytes on no storage node (red on devel 3121d413d).

The fix finds the entry by (ino, ci) and tells three states apart by this flush's outstanding snapshot reference
(dcache_drop_locked keeps an entry with snapshots unless the inode was removed, skip_dirty < 0):
  moved           A (head) dropped as efs_dcache_drop_if_clean does; N moved into the head: N must be dirty again
  moved_third     as moved, with a third dirty chunk M (file 4) behind N whose PUT lands: N is marked unsent again
                  and the walk goes on after it, so M is sent (clean, its image installed, uncounted)
  moved_reused    as moved, and a node of another chunk allocated right after (it may get the freed address): the
                  same (the old pointer is not trusted)
  moved_landed    as moved, the PUT lands: N stays clean, gets the landed image (as an unmoved node), rc 0 (red on
                  devel: it skipped dcache_install_image for a moved node)
  moved_landed_merged  as moved_landed for a partial write merged onto a fetched base: the moved entry gets the image
                  and the merged base generation (red on devel)
  moved_bodyless  as moved, and the moved entry's body went while the PUT ran: the failed copy is installed as a whole
                  image and marked unsent (the arm the removed node_gone loop of test_put_window_callers.py covered).
                  Pins the install, not that it is right. By reading (piece c), on a mount the only way an entry in
                  upload loses its body is a newer REPORT in dcache_note_committed (owns_body does not count
                  snapshots); that REPORT supersedes the failure (committed_late below). In code one more route:
                  a writer bound before the take and still unowned, then efs_dcache_retire_clipped (no caller in src)
  removed         N's own inode removed while the PUT ran (dcache_drop_locked(.., -1), as dcache_retire_gone), the
                  PUT fails with an error that is not "gone": nothing of N's comes back
  recreated       as removed, then a later write() made a new dirty entry of (ino, ci) from other bytes: it keeps
                  its bytes and its own state
  recreated_meta  as removed, then a body-less entry of (ino, ci) that is not the flush's (no snapshot of it): the
                  failed bytes must not be installed into it (red on devel: it installed them and marked it dirty)
  recreated_snap  as recreated_meta, but the later entry at N's old address carries another flusher's snapshot:
                  pins devel's result (it is taken as the flush's: marked unsent with its own bytes, and its holder's
                  snapshot reference is taken; the inode is removed, so its own PUT gets the gone answer)
  recreated_snap_landed  as recreated_snap, the PUT lands: the older image is not installed over it (snap_seq)
  truncated       N's own drop-if-clean (a truncate below N) while the PUT ran: refused, N has a snapshot
                  (dcache_drop_locked); the failed PUT marks N unsent again. Pins devel's result (the same without a
                  move), not a statement that it is right; the effect on the size after the truncate is not traced
                  (K249's owed text: the server's epoch refusal, the STALE replay, the published size)
  committed_early while N's PUT (S1) runs, a write() patches N, another flusher takes S2, S2 lands, and its REPORT
                  frees the body (dcache_note_committed, owns_body); then S1's PUT fails (STALE): the newer commit
                  supersedes the failure, rc 0, nothing installed (devel's unlocked test catches it)
  committed_late  as committed_early, but S2's REPORT lands after that unlocked test, before the relock (here: in
                  the getattr of dcache_retire_gone): S1's older copy must not come back as a whole image over the
                  confirmed write (red on devel a191e6c62: installed, dirty, base UNCOND; the next flush publishes it)
  control         no drop: N dirty again
Every case marked unsent also checks the accounting: on the dirty list, its bytes counted, its body pinned.

Compiled for real: dcache_flush_slot_inner_budgeted, dcache_drop_locked, dcache_keep_on_drop,
dcache_snapshot_done_locked, dcache_snapshot_committed_after, dcache_retire_gone, dcache_cut_at_lost,
dcache_full_overwrite (write.c), and put_window.c and progress.c. Stubbed: one slot whose chain is head A (file 2,
chunk 0: clean, reported, nothing pinned) and N (file 1, chunk 0: dirty, a whole image, so no merge base is fetched);
the PUT (runs the case's drop, then fails or lands); the dirty list, pins and metadata allocator; newer_commit models
dcache_note_committed's owns_body release (write.c 11103-11125: body freed, nrange cleared; not modelled: wend,
stored_end, the pin release, whole_seq/sent_whole). The flush is called as its two callers call it (dcache_flush_slot
for all slots, and the inline help of write()): (s, 0, 0), no file, every entry; A is clean and skipped.

Usage: test_slot_flush_node_move.py [CASE...] [--mutants]   default: every case but moved_third, which make test runs
by name; --mutants: every case, and each mutant of the fixes (K250, piece c) must fail a case.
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
WRITE = Path(os.environ.get('WRITER_TEST_SOURCE', root / 'src/client/write.c')).read_text()
write = WRITE


def function(name):
    m = re.search(r'^static [^\n;]*\b' + name + r'\([^;]+?\)\n\{', write, re.M)
    if not m:
        raise RuntimeError(name)
    return write[m.start():write.index('\n}', m.end()) + 2]


def block(start):
    a = write.index(start)
    return write[a:write.index('\n};', a) + 3]


def source_text():
    return r'''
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
static int64_t dirty_bytes; /* as g_dcache's count: N's body is dirty at the start */
static void dcache_note_dirty_bytes(int64_t n) { dirty_bytes += n; }
static void dcache_pin_add(struct dcache_ent *e) { e->pin_held = 1; }
static void dcache_pin_release(struct dcache_ent *e) { if (!e->snapshots) e->pin_held = 0; }
static void dcache_uncount_extra(efs_ino_t ino) { (void)ino; }
int efs_writer_state_free(struct efs_writer_state *s) { (void)s; return 0; }
/* A freed node is poisoned and handed to the next node allocation of the case, as an allocator may: so a later node
 * sits at the freed address in every build (the sanitizers' quarantine would not reuse it). */
static void *freed_node;
void efs_buf_metadata_free(void *p, size_t n) { memset(p, 0xa5, n); free(freed_node); freed_node = p; }
static struct dcache_ent *node_alloc(void) { struct dcache_ent *x = freed_node; freed_node = NULL; if (!x) x = malloc(sizeof(*x)); assert(x); memset(x, 0, sizeof(*x)); return x; }
void *efs_buf_alloc(uint32_t n) { return malloc(n); }
void efs_buf_free(void *p, uint32_t n) { (void)n; free(p); }
static void report_idle_ask(efs_ino_t i) { (void)i; }
static void meta_flush_queue(efs_ino_t i, unsigned d) { (void)i; (void)d; }
uint64_t efs_client_lost_byte(efs_ino_t ino) { (void)ino; return UINT64_MAX; }
static unsigned wb_errors;
int efs_wb_inode_stalled(efs_ino_t ino) { (void)ino; return wb_errors != 0; }
static int wb_error_record_add(efs_ino_t ino) { (void)ino; wb_errors++; return 0; }
static void wb_error_record_resolve(efs_ino_t ino) { (void)ino; if (wb_errors) wb_errors--; } /* K403: the counter's unresolved */
static void wb_error_record_lost(efs_ino_t ino) { (void)ino; } /* K403: this harness does not model the lost byte */
static void dcache_given_up_drop(efs_ino_t ino, uint32_t ci, uint64_t gen, uint64_t seq) { (void)ino; (void)ci; (void)gen; (void)seq; abort(); }
static int shared_take_back_chunk(efs_ino_t ino, uint32_t ci) { (void)ino; (void)ci; abort(); } /* K236: no entry here is taken back */
static int merged; /* moved_landed_merged: N is a partial write; its base is generation 8 */
static int dcache_fetch_merge_base(efs_ino_t ino, uint32_t ci, uint8_t *base, uint32_t len, struct efs_chunk_entry *obs, int *have)
{
    (void)ino; (void)ci;
    if (!merged)
        abort(); /* N is a whole image: no base */
    memset(base, 'B', len);
    obs->generation = 8;
    *have = 1;
    return EFS_OK;
}
static void span_of(efs_ino_t ino, uint32_t ci, uint64_t bg, uint8_t nr, const uint32_t *off, const uint32_t *len, uint32_t cs, uint32_t *o, uint32_t *l)
{ (void)ino; (void)ci; (void)bg; (void)nr; (void)off; (void)len; (void)cs; *o = *l = 0; }
static void dcache_drop_locked(efs_ino_t ino, uint32_t ci, int skip_dirty);
static int dcache_snapshot_done_locked(struct dcache_ent *e);
static void dcache_snapshot_done(efs_ino_t ino, uint32_t ci) { pthread_mutex_lock(&mu); (void)dcache_snapshot_done_locked(dcache_find_meta(0, ino, ci)); pthread_mutex_unlock(&mu); }
static struct dcache_ent *installed; /* the entry the landed snapshot's image went to */
static void dcache_install_image(struct dcache_ent *e, uint8_t *b, uint32_t n, uint64_t q) { (void)q; memcpy(e->data, b, n); installed = e; }
static int put_rc = EFS_ERR_IO;
static const char *kase;
/* committed_*: a write() patched N after S1's take, S2 took it, landed, and S2's REPORT freed the body (owns_body). */
static void newer_commit(void)
{
    pthread_mutex_lock(&mu);
    struct dcache_ent *x = dcache_find_meta(0, 1, 0);
    assert(x && x->snapshots == 1);
    x->snap_seq = x->object_seq = x->committed_seq = 50;
    x->object_gen = x->committed_object = 6;
    efs_buf_free(x->data, x->len);
    x->data = NULL;
    x->len = 0;
    x->have_base = 0;
    x->nrange = 0;
    pthread_mutex_unlock(&mu);
}
static struct dcache_ent *reused_node;
/* N's PUT: while it runs (no cache lock held), the case's drop. */
static int dcache_put_now(efs_ino_t ino, uint32_t ci, const uint8_t *body, uint32_t len, uint64_t bg, uint64_t seq,
                          uint32_t end, uint32_t off, uint32_t span, const struct efs_chunk_entry *obs)
{
    (void)ci; (void)body; (void)len; (void)bg; (void)seq; (void)end; (void)off; (void)span; (void)obs;
    assert(!pthread_mutex_trylock(&mu)); pthread_mutex_unlock(&mu);
    if (ino == 4) /* M, the third chunk: the walk went on after N; its PUT lands */
        return EFS_OK;
    if (!strncmp(kase, "moved", 5))
        dcache_drop_locked(2, 0, 1); /* A at the head, as efs_dcache_drop_if_clean (truncate, attribute refresh) */
    if (!strcmp(kase, "moved_reused")) { /* another chunk's node, allocated right after the free */
        reused_node = node_alloc();
        *reused_node = (struct dcache_ent){.ino = 3, .ci = 0, .len = CS, .have_base = 1};
        pthread_mutex_lock(&mu);
        reused_node->next = g_dcache.e[0].next;
        g_dcache.e[0].next = reused_node;
        pthread_mutex_unlock(&mu);
    }
    if (!strncmp(kase, "removed", 7) || !strncmp(kase, "recreated", 9))
        dcache_drop_locked(1, 0, -1); /* N's inode removed, as dcache_retire_gone */
    if (!strcmp(kase, "moved_bodyless")) { /* the moved entry's body went while the PUT ran (handed off, freed) */
        pthread_mutex_lock(&mu);
        efs_buf_free(g_dcache.e[0].data, g_dcache.e[0].len);
        g_dcache.e[0].data = NULL;
        g_dcache.e[0].pin_held = 0;
        pthread_mutex_unlock(&mu);
    }
    if (!strncmp(kase, "recreated", 9)) { /* a later entry of (1, 0), not this flush's, at N's freed address */
        struct dcache_ent *x = node_alloc();
        int meta = !strcmp(kase, "recreated_meta"), snap = !strncmp(kase, "recreated_snap", 14);
        *x = (struct dcache_ent){.ino = 1, .ci = 0, .len = meta ? 0 : CS, .have_base = !meta, .dirty = !meta && !snap,
                                 .on_dirty = !meta && !snap, .base_gen = 9};
        if (snap) { /* another flusher has taken it: its own snapshot, a later sequence, its PUT in flight */
            x->snapshots = 1;
            x->snap_seq = 1000;
            x->pin_held = 1;
        }
        if (!meta) { x->data = malloc(CS); memset(x->data, 'S', CS); }
        pthread_mutex_lock(&mu);
        x->next = g_dcache.e[0].next;
        g_dcache.e[0].next = x;
        pthread_mutex_unlock(&mu);
    }
    if (!strcmp(kase, "committed_early"))
        newer_commit();
    if (!strcmp(kase, "truncated"))
        dcache_drop_locked(1, 0, 1); /* N's own drop-if-clean: refused while its snapshot is out; pins devel's result */
    if (!strncmp(kase, "committed", 9))
        return EFS_ERR_STALE; /* the server holds S2: S1's ticket is refused */
    return strstr(kase, "landed") ? EFS_OK : put_rc;
}
int efs_client_rpc_getattr(uint32_t ex, efs_ino_t ino, struct efs_inode *out)
{
    (void)ex; (void)ino; (void)out;
    if (!strcmp(kase, "committed_late"))
        newer_commit(); /* after the unlocked committed test, before the relock */
    return EFS_OK;
}
''' + function('dcache_newer_dirt') + function('dcache_owed_clear_locked') + function('dcache_owed_mark') + function('dcache_keep_on_drop') + function('dcache_drop_locked') + \
        (function('dcache_chain_has') if 'dcache_chain_has(' in write else '') + \
    function('dcache_snapshot_done_locked') + function('dcache_snapshot_committed_after') + \
    function('dcache_retire_gone') + function('dcache_cut_at_lost') + function('dcache_full_overwrite') + \
    function('dcache_flush_slot_inner_budgeted') + r'''
int main(int argc, char **argv)
{
    (void)argc;
    kase = argv[1];
    struct dcache_ent *head = &g_dcache.e[0];
    /* A: file 2 chunk 0, clean, its object reported (committed == object), nothing pinned */
    *head = (struct dcache_ent){.ino = 2, .ci = 0, .len = CS, .have_base = 1, .object_gen = 5, .object_seq = 3,
                                .committed_object = 5, .committed_seq = 3, .base_gen = 5};
    head->data = calloc(1, CS);
    /* N: file 1 chunk 0, dirty, a whole image written by write() */
    struct dcache_ent *n = calloc(1, sizeof(*n));
    *n = (struct dcache_ent){.ino = 1, .ci = 0, .len = CS, .have_base = 1, .dirty = 1, .on_dirty = 1,
                             .base_gen = EFS_CHUNK_BASE_UNCOND, .wend = CS, .pin_held = 1};
    n->data = malloc(CS);
    memset(n->data, 'W', CS);
    dirty_bytes = CS;
    merged = !strcmp(kase, "moved_landed_merged");
    if (merged) { /* a partial write of 10 bytes onto generation 7 */
        n->base_gen = 7;
        n->nrange = 1;
        n->roff[0] = 0;
        n->rlen[0] = 10;
    }
    head->next = n;
    struct dcache_ent *m = NULL;
    if (!strcmp(kase, "moved_third")) { /* M: file 4 chunk 0, dirty, a whole image, behind N */
        m = calloc(1, sizeof(*m));
        *m = (struct dcache_ent){.ino = 4, .ci = 0, .len = CS, .have_base = 1, .dirty = 1, .on_dirty = 1,
                                 .base_gen = EFS_CHUNK_BASE_UNCOND, .wend = CS, .pin_held = 1};
        m->data = malloc(CS);
        memset(m->data, 'M', CS);
        dirty_bytes += CS;
        n->next = m;
    }
    /* As devel's two callers (dcache_flush_slot for all slots and the inline help): no file, all entries. */
    int rc = dcache_flush_slot_inner_budgeted(0, 0, 0);
    struct dcache_ent *e = dcache_find_meta(0, 1, 0);
    int dirty = e && e->dirty, in_head = e == head;
    char body = e && e->data ? (char)e->data[0] : '-';
    /* The accounting of a chunk marked unsent: on the dirty list, its bytes counted, its body pinned. */
    int unsent = e && dirty && e->on_dirty && e->pin_held && dirty_bytes == (int64_t)CS;
    int honest;
    const char *want;
    if (!strcmp(kase, "moved_landed")) {
        honest = rc == EFS_OK && e && !dirty && !e->on_dirty && dirty_bytes == 0 && e->pin_held && body == 'W' &&
                 installed == e;
        want = "the PUT landed: the moved chunk stays clean (off the dirty list, uncounted, pinned until REPORT) with "
               "its body and gets the landed image, rc 0";
    } else if (!strcmp(kase, "moved_landed_merged")) {
        honest = rc == EFS_OK && e && !dirty && dirty_bytes == 0 && installed == e && e->base_gen == 8 && body == 'W';
        want = "a partial write landed after the move: the moved entry gets the image and the merged base generation 8";
    } else if (!strcmp(kase, "moved_bodyless")) {
        honest = rc != EFS_OK && unsent && body == 'W' && e->whole_seq && e->base_gen == EFS_CHUNK_BASE_UNCOND;
        want = "the moved entry lost its body: the failed copy is installed as a whole image and marked unsent";
    } else if (!strcmp(kase, "recreated_snap")) {
        honest = rc != EFS_OK && e && body == 'S' && dirty && e->on_dirty && !e->snapshots && (void *)e == (void *)n; /* at N's old address */
        want = "devel's result, pinned: the later entry (removed inode) keeps its own bytes, is marked unsent, and "
               "this flush takes its holder's snapshot reference (bounded: its PUT gets the gone answer)";
    } else if (!strcmp(kase, "recreated_snap_landed")) {
        honest = rc == EFS_OK && e && body == 'S' && !dirty && installed != e && !e->snapshots && (void *)e == (void *)n; /* at N's old address */
        want = "devel's result, pinned: the older landed image is not installed over the later entry (its snap_seq is "
               "later); its holder's reference is taken";
    } else if (!strcmp(kase, "moved_third")) {
        m = dcache_find_meta(0, 4, 0);
        honest = rc != EFS_OK && unsent && body == 'W' && m && !m->dirty && !m->on_dirty && m->data &&
                 m->data[0] == 'M' && installed == m;
        want = "N's PUT failed after the move: N is marked unsent again, and the walk goes on after it: M behind it "
               "is sent (clean, its image installed, uncounted)";
    } else if (!strncmp(kase, "committed", 9)) {
        honest = rc == EFS_OK && e && !dirty && !e->on_dirty && body == '-' && dirty_bytes == 0 && !e->snapshots && !e->whole_seq;
        want = "a newer write's REPORT covers the chunk: the failed older copy is not put back (nothing installed, "
               "not dirty), rc 0";
    } else if (!strcmp(kase, "removed")) {
        honest = rc != EFS_OK && !e;
        want = "the inode was removed: nothing of the chunk comes back";
    } else if (!strcmp(kase, "recreated")) {
        honest = rc != EFS_OK && e && dirty && body == 'S' && e->base_gen == 9;
        want = "the later entry keeps its own bytes and state";
    } else if (!strcmp(kase, "recreated_meta")) {
        honest = rc != EFS_OK && e && !dirty && body == '-';
        want = "the failed bytes are not installed into an entry that is not the flush's";
    } else {
        honest = rc != EFS_OK && unsent && body == 'W';
        want = "the failed PUT's chunk is marked unsent again with its body (a later fsync()/close() sends it)";
    }
    printf("%s: flush rc=%d chunk(1,0) found=%d in_head=%d dirty=%d body=%c %s\n", kase, rc, e != NULL,
           in_head, dirty, body, honest ? "PASS" : "FAIL");
    if (!honest)
        printf("%s: FAIL: want: %s\n", kase, want);
    return honest ? 0 : 1;
}
'''


ALL = ('control', 'moved', 'moved_third', 'moved_reused', 'moved_landed', 'moved_landed_merged', 'moved_bodyless', 'removed',
         'recreated', 'recreated_meta', 'recreated_snap', 'recreated_snap_landed', 'truncated', 'committed_early',
         'committed_late')
# moved_third runs under its own command (make test: test_slot_flush_node_move.py moved_third), so the default set costs
# what it did before it; --mutants runs every case.
OWN = ('moved_third',)
ARGS = [a for a in sys.argv[1:] if not a.startswith('--')]
assert all(a in ALL for a in ARGS), ARGS
CASES = ALL if '--mutants' in sys.argv else tuple(ARGS) or tuple(c for c in ALL if c not in OWN)
# Mutants of the fix (K250): each must fail a case.
MUTANTS = [
    ('moved: the old pointer trusted (devel)', '        e = held;\n', ''),
    ('a later entry at the old address taken for the flush\'s', 'if (!ours) {', 'if (!ours && held != e) {'),
    ('moved: handled as dropped (no re-mark, no image)', 'if (!ours) {', 'if (held != e || !ours) {'),
    ('ours: any entry of (ino, ci)', 'int ours = held && held->snapshots;', 'int ours = held != NULL;'),
    ('moved: the walk stops after the re-mark',
     '            efs_buf_free(copy, len);\n            e = e->next;\n            continue;\n        }\n        if (e->ino == ino',
     '            efs_buf_free(copy, len);\n            break;\n        }\n        if (e->ino == ino'),
]
# Mutants of piece (c): the committed test repeated under the relocked mutex.
MUTANTS += [
    ('a newer REPORT tested only before the relock (devel)',
     'if (prc != EFS_OK && ours && seq && held->committed_object && held->committed_seq > seq)\n            prc = EFS_OK;',
     '(void)0;'),
]


def run(src):
    global write
    write = src
    text = source_text()
    with tempfile.TemporaryDirectory(prefix='efs-slot-node-move-') as d:
        p = Path(d) / 't.c'
        p.write_text(text)
        exe = p.with_suffix('')
        subprocess.run(['cc'] + sanitize_env.cflags() + ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wextra', '-Werror',
                        '-Wno-unused-function', '-pthread', '-g', '-I' + str(root / 'include'),
                        '-I' + str(root / 'src/client'), str(root / 'src/client/put_window.c'),
                        str(root / 'src/client/progress.c'), str(p), '-o', str(exe)], check=True)
        out = {}
        for case in CASES:
            r = subprocess.run(sanitize_env.wrap() + [str(exe), case], capture_output=True, text=True,
                               timeout=sanitize_env.timeout(30))
            out[case] = (r.returncode, r.stdout, r.stderr)
        return out


res = run(WRITE)
for case in CASES:
    rc, so, se = res[case]
    sys.stdout.write(so)
    assert rc in (0, 1) and 'WARNING:' not in se and 'ERROR: AddressSanitizer' not in se, se[-3000:]
failed = [c for c in CASES if res[c][0]]
assert not failed, 'K250: the slot flush after a failed PUT: cases %s' % failed
if '--mutants' in sys.argv:
    killed = 0
    for name, old, new in MUTANTS:
        assert WRITE.count(old) == 1, name
        out = run(WRITE.replace(old, new))
        bad = [c for c in CASES if out[c][0]]
        print('mutant %-60s %s' % (name, 'killed by ' + ' '.join(bad) if bad else 'SURVIVED'))
        killed += bool(bad)
    assert killed == len(MUTANTS), 'mutants killed %d/%d' % (killed, len(MUTANTS))
    print('mutants killed %d/%d' % (killed, len(MUTANTS)))
print('slot flush: a failed PUT marks its chunk unsent again where its node moved, and brings nothing back where it '
      'was dropped PASS')
