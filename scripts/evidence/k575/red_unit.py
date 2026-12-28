#!/usr/bin/env python3
"""K575 red unit: a failed shared write()'s bytes must not be marked for a REPORT when their late upload lands.

Three take-back orders (before the landing, between its unlock and its mark, around it inside the take-back) and
two controls (not taken back: marked; after the upload's end: row forgotten).

Sliced: the landing tail of dcache_put_now_budgeted(), dcache_snapshot_done(), shared_take_back_chunk() and
efs_dcache_take_back(). The assert is between the landing and dcache_snapshot_done(), at the mark: a repair that skips
taken-back entries where the REPORT collects needs the assert moved there. Red on 99b14b1145ca (exit 1), so not in
`make test`. Usage: red_unit.py [write.c]"""
import os, re, subprocess, sys, tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[3]
w = Path(sys.argv[1] if len(sys.argv) > 1 else root / 'src/client/write.c').read_text()


def fn(head):  # the definition, not a forward declaration
    a = next(m.start() for m in re.finditer('\n' + re.escape(head) + r'[^;{]*\{', w))
    return w[a:w.index('\n}', a) + 2] + '\n'


a = w.index('    {\n        uint64_t obj = object_gen, superseded = 0;')
landing = w[a:w.index('    return EFS_OK;\n}', a)]

pre = r'''
#include <assert.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef uint64_t efs_ino_t;
#define EFS_OK 0
#define EFS_CHUNK_REC_F_FRESH_OBJECT 1
#define EFS_CHUNK_REC_F_CAPTURED_EPOCH 2
#define DTRACE(e, ...) ((void)0)
struct efs_put_ticket {struct {uint64_t seq;} id; uint64_t inode_gen, delegation_grant; uint32_t fragment_len, member_mask;};
struct tag {struct {uint64_t fence_epoch; uint32_t count;} read_view;};
struct dcache_ent {int snapshots, taken_back, dirty, stalled, writer, object_publish_flags;
  uint64_t object_gen, object_seq, stored_end, committed_object, committed_seq, given_up_seq, object_span_base_gen,
    object_delta_base_seq, object_file_generation, object_delegation_grant, object_put_seq, object_publish_epoch;
  uint32_t object_delta_off, object_delta_len, object_delta_base_n, object_put_fragment_len, object_put_member_mask;
  uint32_t object_nodes[3], object_cks[3];};
struct ino_dirty {uint64_t chunk_count; uint32_t *chunk_idxs;};
static struct dcache_ent ent;
static struct {int pressure_slots;} g_dcache;
static struct {pthread_mutex_t dirty_mu;} g_client = {PTHREAD_MUTEX_INITIALIZER};
static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static unsigned g_taken_back;
static __thread efs_ino_t t_shared_call;
/* the chunk's REPORT mark and its row in the export table: what a REPORT sends */
static int marked, forgot, take_back_after_unlock, land_after_marks_freed;
static struct ino_dirty dirt;
static uint32_t idx0;
static struct ino_dirty *idirty_find(efs_ino_t i) {(void)i; return marked ? &dirt : NULL;}
static void idirty_free(struct ino_dirty *r) {(void)r; marked = 0;}
static void efs_client_mark_chunk_dirty(efs_ino_t i, uint32_t c) {(void)i; (void)c; marked = 1; dirt.chunk_count = 1; dirt.chunk_idxs = &idx0;}
static void export_forget_unreported(efs_ino_t i, uint32_t c) {(void)i; (void)c; forgot++;}
static uint32_t dcache_slot(efs_ino_t i, uint32_t c) {(void)i; (void)c; return 0;}
static pthread_mutex_t *dcache_mu(uint32_t s) {(void)s; return &mu;}
static struct dcache_ent *dcache_find_meta(uint32_t s, efs_ino_t i, uint32_t c) {(void)s; (void)i; (void)c; return &ent;}
static void dcache_pin_release(struct dcache_ent *e) {(void)e;}
static void dcache_given_up_drop(efs_ino_t i, uint32_t c, uint64_t g, uint64_t s) {(void)i; (void)c; (void)g; (void)s;}
static void dcache_index_set(int x, uint32_t s) {(void)x; (void)s;}
static int dcache_body_first_put(struct dcache_ent *e) {(void)e; return 0;}
static int dcache_drop_held(efs_ino_t i, uint32_t c, int x) {(void)i; (void)c; (void)x; return 0;}
static void dcache_uncount_extra(efs_ino_t i) {(void)i;}
static void dcache_forget_images(efs_ino_t i, uint32_t c) {(void)i; (void)c;}
static void unit_wake(void) {}
static void efs_buf_pressure_renew(void) {}
static void efs_client_put_release(uint64_t s, int x) {(void)s; (void)x;}
static void efs_client_mark_ino_dirty(efs_ino_t i) {(void)i;}
static void report_landed_note(efs_ino_t i) {(void)i;}
static void report_snapshot_lock(efs_ino_t i) {(void)i;}
static void report_snapshot_unlock(efs_ino_t i);
static int pub_get_locked(efs_ino_t i, int r, uint64_t end) {(void)i; (void)r; (void)end; return -1;}
static void pub_release(int p) {(void)p;}
static int shared_call_locked(efs_ino_t i) {(void)i; return 0;}
static int efs_writer_state_owned(int w) {(void)w; return 0;}
static void wb_error_record_resolve(efs_ino_t i) {(void)i;}
static void putid_drop(efs_ino_t i, uint32_t c, uint64_t o) {(void)i; (void)c; (void)o;}
static void efs_client_map_opened(efs_ino_t i) {(void)i;}
static void efs_client_put_done(efs_ino_t i, uint32_t c, uint64_t o);
static int shared_take_back_chunk(efs_ino_t ino, uint32_t ci);
'''

mid = r'''
static int land(efs_ino_t ino, uint32_t ci);
static void report_snapshot_unlock(efs_ino_t i) /* take-back: the marks are freed, the parts not yet flagged */
{
    if (land_after_marks_freed) {
        land_after_marks_freed = 0;
        land(i, 0);
    }
}
static void efs_client_put_done(efs_ino_t i, uint32_t c, uint64_t o)
{
    (void)o;
    if (take_back_after_unlock) /* the slot lock is dropped here, the mark not yet made */
        efs_dcache_take_back(i, c, c + 1);
}
static int land(efs_ino_t ino, uint32_t ci)
{
    uint64_t object_gen = 7, snap_seq = 1, base_gen = 0, obs_seq = 0;
    uint32_t snap_end = 4096, delta_off = 0, delta_len = 0, obs_n = 0, nodes[3] = {1, 2, 3}, checksums[3] = {0};
    int span = 0;
    struct efs_put_ticket ticket = {{1}, 1, 1, 0, 0};
    struct tag *tag = NULL;
''' + landing + r'''    return EFS_OK;
}
int main(void)
{
    static const char *const name[] = {"not taken back", "taken back before the landing",
                                       "taken back between the unlock and the mark",
                                       "landed between the take-back freeing the marks and flagging the part"};
    int bad = 0;
    for (int c = 0; c < 4; c++) {
        memset(&ent, 0, sizeof(ent));
        ent.snapshots = 1; /* one upload is out */
        marked = forgot = 0;
        take_back_after_unlock = c == 2;
        land_after_marks_freed = c == 3;
        if (c == 1 || c == 3)
            efs_dcache_take_back(42, 0, 1);
        if (c != 3)
            land(42, 0);
        int m = marked, before = forgot;
        dcache_snapshot_done(42, 0);
        assert(c == 0 || ent.taken_back == 0); /* the last copy ran the discard */
        printf("%s: marked for a REPORT after the landing=%d (want %d), row forgotten at the upload's end=%d\n",
               name[c], m, c == 0, forgot > before);
        bad |= m != (c == 0) || (forgot > before) != (c != 0);
    }
    puts(bad ? "RED: a REPORT could carry the bytes of a failed write()" : "PASS");
    return bad;
}
'''

real = (fn('static int dcache_snapshot_done_locked(') + fn('static void dcache_snapshot_done(')
        + fn('static int shared_take_back_chunk(') + fn('void efs_dcache_take_back('))
with tempfile.TemporaryDirectory(prefix='efs-k575-') as d:
    c = Path(d) / 'a.c'
    c.write_text(pre + real + mid)
    subprocess.run([os.environ.get('CC', 'cc'), '-std=gnu11', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                    '-Wno-unused-function', '-pthread', str(c), '-o', d + '/a'], check=True, timeout=120)
    sys.exit(subprocess.run([d + '/a'], timeout=20).returncode)
