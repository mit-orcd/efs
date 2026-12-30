#!/usr/bin/env python3
"""K485, second cause: a row that left the server before this mount's own commit is applied over it, and a read()
begun after the write() returned fetches the old object.

Production: pull_chunks_range() and apply_chunk_recs() (ops.c), dcache_note_committed() and the K485 cache harness
(write.c), chunk_get_worker() (read.c), the row table (metadata.c). Model: the members, whose bytes are named by the
row's generation (7 'o', 600 'A', 700 'B', 900 'C'). "Late" is a hook inside the request or the data fetch.

As in production and stubbed here: a PUT's landing writes the new object into the local row (put_row()).

The fix: a commit stamps the row and sets its "pull first" bit, removals raise a floor per inode bucket, and a read
sets its own unpublished bytes aside before its request takes a number. evicted-lru must fail with the floor
disabled (built a second time that way).

usage: test_k485_late_row.py [case]   (all without an argument)
"""
from k559_stubs import STUB, NOW, DEADLINE
K559 = STUB + NOW + DEADLINE
from pathlib import Path
import os
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'tests'))
from sanitize_env import cflags, wrap  # noqa: E402

ns = {'__file__': str(root / 'tests/test_k485_unreported_base.py'), '__name__': 'k485'}
exec((root / 'tests/test_k485_unreported_base.py').read_text().split('\nFORGET = ')[0], ns)
write = ns['write']
ops = (root / 'src/client/ops.c').read_text()
read = (root / 'src/client/read.c').read_text()


def cut(s, head, end='\n}\n'):
    a = s.index('\n' + head) + 1
    return s[a:s.index(end, a) + len(end)]


def program():
    text = ns['program'](write)
    text = text[:text.index('int main(int argc')]
    old = 'static struct { int meta_flush_started; } g_client;'
    assert text.count(old) == 1
    text = text.replace(old, 'static struct { int meta_flush_started; pthread_mutex_t idx_mu, dirty_mu; struct efs_export export;\n'
                             '    efs_export_id_t export_id; } g_client = { .idx_mu = PTHREAD_MUTEX_INITIALIZER };')
    # the row and the members' bytes are the real table's, not the cache harness's fixed row
    a = cut(text, 'static int export_chunk_copy(')
    text = text.replace(a, '''static int export_chunk_copy(efs_ino_t i, uint32_t c, struct efs_chunk_entry *o) {
    return efs_export_get_chunk(&g_client.export, i, c, o) == EFS_OK ? 0 : -1;
}
''')
    a = cut(text, 'static int efs_client_fetch_published_chunk_obs(')
    text = text.replace(a, '''static void (*during_fetch)(void);
static uint8_t bytes_of(uint64_t g) { return g == 7 ? 'o' : g == 600 ? 'A' : g == 700 ? 'B' : g == 900 ? 'C' : '?'; }
static int fetches;
static void fetched(void) { fetches++; if (during_fetch) { void (*f)(void) = during_fetch; during_fetch = 0; f(); } }
static int fetch_mapping(efs_ino_t i, uint32_t c, uint8_t *b, uint32_t n, const struct efs_chunk_entry *m, int pub) {
    (void)i; (void)c; (void)pub;
    memset(b, bytes_of(m->generation), n);
    fetched();
    return EFS_OK;
}
static int fetch_published_once(efs_ino_t i, uint32_t c, uint8_t *b, uint32_t n, struct efs_chunk_entry *o, int *h) {
    struct efs_chunk_entry e;
    int have = export_chunk_copy(i, c, &e) == 0;
    if (o) *o = e;
    if (h) *h = have;
    memset(b, have ? bytes_of(e.generation) : 0, n);
    fetched();
    return EFS_OK;
}
static int efs_client_fetch_published_chunk_obs(efs_ino_t, uint32_t, uint8_t *, uint32_t, struct efs_chunk_entry *, int *);
''')
    old = 'static void efs_client_row_committed(efs_ino_t i, uint32_t c) { (void)i; (void)c; }'
    assert text.count(old) == 1
    text = text.replace(old, 'void efs_client_row_committed(efs_ino_t i, uint32_t c);')
    stubs = r'''
static uint64_t reply_gen;
static int reply_spans;
static void (*during_rpc)(void);
static int rpcs, rpc_fail;
uint64_t efs_client_seq_next(void) { return __atomic_add_fetch(&g_seq, 1, __ATOMIC_ACQ_REL); }
struct efs_map_tag { int none; };
static void efs_client_read_tag(efs_ino_t i, struct efs_map_tag *t) { (void)i; (void)t; }
static void efs_client_read_tagged(const struct efs_map_tag *t, uint64_t snap) { (void)t; (void)snap; }
static uint64_t rpc_deadline_us; /* 0: the thread has none */
static int efs_client_rpc_past_deadline(void);
static void efs_client_lock_dir(efs_ino_t i) { (void)i; }
static void efs_client_unlock_dir(efs_ino_t i) { (void)i; }
static void efs_client_stage_touch(efs_ino_t i) { (void)i; }
static int owns, server_empty;
static int efs_client_putid_owns(efs_ino_t i, uint32_t c, uint64_t g) { (void)i; (void)c; (void)g; return owns; }
static uint64_t now_us = 1;
static uint64_t map_fresh_now_us(void) { return now_us; }
static int efs_client_rpc_past_deadline(void) { return rpc_deadline_us && now_us >= rpc_deadline_us; }
static void map_fresh_mark(efs_ino_t i, uint32_t a, uint32_t b, uint64_t us) { (void)i; (void)a; (void)b; (void)us; }
static void efs_dcache_yield_extra(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
/* GETCHUNKS: the reply is what the members held when the request arrived; the hook runs before it is applied. */
static int efs_client_rpc_getchunks(efs_export_id_t e, efs_ino_t i, uint32_t ci, struct efs_chunk_rec *r, uint32_t *n) {
    (void)e;
    rpcs++;
    now_us += 1000000; /* a request takes a second */
    if (rpc_fail)
        return rpc_fail;
    memset(r, 0, sizeof(*r));
    r->ino = i, r->chunk_index = ci, r->chunk_generation = reply_gen;
    if (reply_spans) {
        r->delta_base_n = 1, r->delta_base_seq = 11;
        r->deltas[0].generation = 8, r->deltas[0].off = 4096, r->deltas[0].len = 4096;
    }
    r->read_view.chunk_size = CS;
    r->read_view.count = 1 + (uint32_t)(reply_spans != 0);
    r->read_view.parts[0].len = CS;
    r->read_view.parts[1].off = r->read_view.parts[1].len = 4096;
    *n = server_empty ? 0 : 1;
    if (during_rpc) { void (*f)(void) = during_rpc; during_rpc = 0; f(); }
    return EFS_OK;
}
'''
    floors = ops[ops.index('#define ROW_FLOORS'):ops.index('/* asked: the request')]
    ops_part = 'static uint64_t row_floor(efs_ino_t ino);\n' + cut(ops, 'int efs_client_set_chunk(') + floors \
        + 'static uint64_t g_map_snap;\n' + ''.join(cut(ops, h) for h in (
            'static uint64_t map_snap_next(', 'static int chunk_rec_same_read(', 'static int chunk_rec_valid(',
            'static uint64_t apply_chunk_recs(', 'static void map_snapshot(', 'static void map_drop_absent(',
            'static void pull_absent_mark(', 'static uint32_t pull_group_end(', 'static int pull_chunks_range(',
            'int efs_client_row_refresh(', 'int efs_client_pull_chunks_range_mine('))
    evict_c = (root / 'src/client/stage_evict.c').read_text()
    ops_part += r'''
#define TAB_SCAN 8
#define TAB_EVICT 8
static pthread_mutex_t g_lru_mu = PTHREAD_MUTEX_INITIALIZER;
static void efs_client_table_lock(void) {}
static void efs_client_table_unlock(void) {}
static int efs_client_ino_is_dirty_locked(efs_ino_t i) { (void)i; return 0; }
static int efs_dcache_ino_pinned(efs_ino_t i) { (void)i; return 0; }
static int efs_client_stage_is_open(efs_ino_t i) { (void)i; return 0; }
static int stage_op_pinned(efs_ino_t i) { (void)i; return 0; }
static int stage_ino_has_plock(efs_ino_t i) { (void)i; return 0; }
static uint64_t lru_tick_locked(efs_ino_t i) { (void)i; return 0; }
static void lru_remove_locked(efs_ino_t i) { (void)i; }
static int tab_pin_cb() { return 0; }
static int tab_lru_cb() { return 0; }
static uint32_t stub_tabs_by_age(struct efs_export *ex, uint32_t *s, uint32_t n) { (void)ex; (void)n; s[0] = 1; return 1; }
static int stub_tab_for_each(struct efs_export *ex, uint32_t s, int (*cb)(), void *a) { (void)ex; (void)s; (void)cb; (void)a; return 0; }
static int empty_tab, evict_says_2;
static uint64_t stub_drop_tab(struct efs_export *ex, uint32_t s) { (void)s; if (!empty_tab) efs_export_drop_chunk(ex, 7, 0); return 1; }
/* the stale case: rows leave and the real call still answers 2 */
static int stub_evict_ino(struct efs_export *ex, efs_ino_t i) { int r = efs_export_evict_ino(ex, i); return evict_says_2 ? 2 : r; }
static uint64_t stub_staged(const struct efs_export *ex) { (void)ex; return 0; }
#define efs_export_tabs_by_age stub_tabs_by_age
#define efs_export_tab_for_each_ino stub_tab_for_each
#define efs_export_drop_tab stub_drop_tab
#define efs_export_evict_ino stub_evict_ino
#define efs_export_staged_bytes stub_staged
''' + cut(evict_c, 'static int evict_one(') + cut(evict_c, 'static int evict_cold_tabs(') + r'''
static void evict_lru(void) { if (!evict_one(7, 0)) abort(); reply_gen = 600; }
static void evict_tab(void) { uint64_t b = 1; if (!evict_cold_tabs(0, &b)) abort(); reply_gen = 600; }
'''
    reader = r'''
static void *committer(void *a) { for (int k = 0; k < 2000; k++) efs_client_row_committed(7, 5); return a; }
static int rdcache_acquire(efs_ino_t i, uint32_t c, uint8_t *b, uint32_t n, uint64_t *p) {
    (void)i; (void)c; (void)b; (void)n; (void)p; return 1; /* a miss, this reader fills it */
}
static uint64_t rdcache_map_gen(efs_ino_t i, uint32_t c) { (void)i; (void)c; return 0; }
static void rdcache_cancel(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
static int rdcache_put_inner(efs_ino_t i, uint32_t c, const uint8_t *s, uint32_t n, int owned, uint64_t k, int pub) {
    (void)i; (void)c; (void)s; (void)n; (void)owned; (void)k; (void)pub; return 0;
}
static int overlay_chunk_deltas_ce(efs_ino_t i, uint32_t c, uint8_t *b, uint32_t n, const struct efs_chunk_entry *e) {
    (void)i; (void)c; (void)b; (void)n; (void)e; return EFS_OK;
}
static uint64_t efs_dcache_discards(void) { return 0; }
struct get_batch;
''' + K559 + cut(read, 'struct chunk_get_job {', '\n};\n') + r'''
/* K473: the worker asks for an open window when there is no row, and marks a read()'s own fetch: no window here. */
static __thread int t_reader_fetch;
static __attribute__((unused)) int put_win_open_in(efs_ino_t i, uint32_t a, uint32_t b) { (void)i; (void)a; (void)b; return 0; }
static int get_exact(struct chunk_get_job *j, uint32_t n) { (void)j; (void)n; assert(0); return -1; }
static int efs_client_rpc_getattr(efs_export_id_t e, efs_ino_t i, struct efs_inode *r) { (void)e; (void)i; (void)r; return -1; }
''' + cut(write, 'int efs_dcache_own_aside(') + cut(write, 'void efs_dcache_aside_paint(') \
        + cut(read, 'int efs_client_fetch_published_chunk_obs(').replace('int efs_client', 'static int efs_client', 1) \
        + ''.join(cut(read, h) for h in ('static int export_row_absent(', 'static int chunk_overlay(',
                                         'static void chunk_get_local(', 'static void *chunk_get_worker('))
    main = r'''
static uint8_t out[CS];
static void put_row(uint64_t g) { /* dcache_put_now_budgeted(): the landed object goes into the local row */
    static const efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    static const uint8_t sums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
    assert(efs_client_set_chunk(&g_client.export, 7, 0, nodes, sums) == 0);
    assert(efs_export_set_chunk_gen(&g_client.export, 7, 0, g) == 0);
    assert(efs_export_set_chunk_deltas(&g_client.export, 7, 0, NULL, 0, 0) == 0);
    landed(g);
    ent->body_gen = g; /* as the landing labels the body */
}
static void pull(uint64_t g) { reply_gen = g; assert(pull_chunks_range(7, 0, 1, NULL) == EFS_OK); }
static uint64_t row_gen(void) { struct efs_chunk_entry e; assert(export_chunk_copy(7, 0, &e) == 0); return e.generation; }
static uint64_t object, object_seq;
static void commit(void) {
    assert(dcache_note_committed(7, 0, object, object, object_seq) == 1);
    if (!reply_spans)
        reply_gen = object; /* the members answer a request sent from now on with the committed row */
}
static void reader(void) {
    struct chunk_get_job j = { .ino = 7, .ci = 0, .have_ce = 1, .chunk = out };
    chunk_get_worker(&j);
    assert(j.rc == EFS_OK);
}
/* write() of the whole chunk, its flush and its PUT's landing as object g; REPORT unanswered */
static void written(uint8_t fill, uint64_t g) {
    static uint8_t whole[CS];
    memset(whole, fill, CS);
    if (!ent->data) /* the body went with the commit: write() takes a new one */
        ent->data = calloc(1, CS), ent->len = CS;
    assert(dcache_patch_full(7, 0, whole, CS) == 0);
    cas = 1;
    flush(1);
    cas = 0;
    put_row(g);
    object = g, object_seq = ent->object_seq;
}
static void start(void) {
    fresh(0, 0, 0);
    ent->have_base = 0;
    free(ent->data), ent->data = NULL, ent->len = 0;
    pulls = 1; /* the flush's own row pull is the cache harness's stub */
    pull(7);
    fresh(1, 'o', 7);
}
static int expect(const char *what, uint32_t off, uint32_t len, uint8_t v) {
    for (uint32_t k = off; k < off + len; k++)
        if (out[k] != v) {
            printf("  FAIL %s: byte %u is '%c', want '%c' (row %llu)\n", what, k, out[k] ? out[k] : '0', v,
                   (unsigned long long)row_gen());
            return 1;
        }
    return 0;
}
/* what the evictor, a truncate or a rename does to the row */
static void evict(void) {
    efs_export_drop_chunk(&g_client.export, 7, 0);
    efs_client_row_floor_raise(7);
}
static void evict_then_newer(void) { evict(); pull(600); }
static void evict_lru(void);
static void evict_tab(void);
static int row_gone(void) { struct efs_chunk_entry e; return export_chunk_copy(7, 0, &e) != 0; }
static void write_4k(void) { /* a partial write() into a chunk with no body here */
    if (!ent->data)
        ent->data = calloc(1, CS), ent->len = CS;
    app_write(0, 4096, 'P');
    app_write(8192, 4096, 'P'); /* two ranges: the store is a whole image, not a span */
}
static void evict_every(void) { evict(); during_rpc = evict_every; }
/* this mount commits object 700 while the request is out: the reply already holds the older row */
static void commit_700(void) { reply_gen = 700; efs_client_row_committed(7, 0); }
static void second_write_and_commit(void) {
    written('B', 700);
    commit();
}
static void commit_and_trim(void) {
    commit();
    free(ent->data);
    memset(ent, 0, sizeof(*ent)); /* efs_dcache_trim_metadata(): the node holds nothing of this chunk any more */
}
int main(int argc, char **argv) {
    const char *t = argv[1];
    efs_export_init(&g_client.export, 1, "t");
    start();
    if (!strcmp(t, "before-answer")) { /* the order traced on a mount: the old row is applied, then the answer */
        written('A', 600);
        pull(7);
        commit();
        reader();
        return expect(t, 0, CS, 'A');
    }
    if (!strcmp(t, "late-reply")) { /* asked before the commit, applied after it */
        written('A', 600);
        during_rpc = commit;
        pull(7);
        reader();
        return expect(t, 0, CS, 'A');
    }
    if (!strcmp(t, "two-commits")) { /* asked between two commits, applied after the second */
        written('A', 600);
        commit();
        during_rpc = second_write_and_commit;
        pull(600);
        reader();
        return expect(t, 0, CS, 'B');
    }
    if (!strcmp(t, "trimmed")) { /* the entry is gone by the time the old reply is applied */
        written('A', 600);
        during_rpc = commit_and_trim;
        pull(7);
        reader();
        return expect(t, 0, CS, 'A');
    }
    if (!strcmp(t, "commit-in-fetch")) { /* own 4 KiB over a row with a delta; its commit lands during the data fetch */
        uint64_t *none = NULL;
        struct dcache_init loaded = { .have_base = 1, .base_gen = 7, .own = &none };
        dcache_apply_init(ent, &loaded);
        app_write(0, 4096, 'P');
        object = 600, object_seq = dcache_seq_next(ent);
        ent->object_gen = object, ent->object_seq = object_seq, ent->object_span_base_gen = 7;
        ent->dirty = 0;
        reply_spans = 1;
        pull(7);
        during_fetch = commit;
        reader();
        return expect(t, 0, 4096, 'P');
    }
    if (!strcmp(t, "evicted-late")) { /* evicted, re-created by a newer reply, then the old reply arrives */
        written('A', 600);
        during_rpc = commit;
        pull(7); /* leaves the commit done */
        during_rpc = evict_then_newer;
        pull(7);
        if (row_gen() != 600)
            return printf("  FAIL %s: the late reply was installed, row %llu\n", t, (unsigned long long)row_gen()), 1;
        reader();
        return expect(t, 0, CS, 'A');
    }
    if (!strcmp(t, "floor-always")) { /* a removal during the reader's own request: one request, no row, new bytes */
        written('A', 600);
        commit();
        evict();
        static struct efs_chunk_entry mine[1];
        uint64_t hits = 0;
        uint8_t *aside = NULL;
        reply_gen = 600, rpcs = 0;
        during_rpc = evict;
        assert(efs_client_pull_chunks_range_mine(7, 0, 1, 0, 1, mine, &hits) == EFS_OK);
        assert(hits == 1 && row_gone() && rpcs == 1);
        struct chunk_get_job j = { .ino = 7, .ci = 0, .chunk = out, .mine = &mine[0], .aside = aside };
        chunk_get_worker(&j);
        assert(j.rc == EFS_OK && rpcs == 1 && row_gone());
        return expect(t, 0, CS, 'A');
    }
    if (!strncmp(t, "fail-", 5)) { /* the forced pull fails: the error, never the row from before the commit */
        written('A', 600);
        commit_and_trim();
        rpc_fail = EFS_ERR_BUSY, fetches = 0;
        int rc;
        if (!strcmp(t, "fail-read")) {
            struct chunk_get_job j = { .ino = 7, .ci = 0, .have_ce = 1, .chunk = out };
            chunk_get_worker(&j);
            rc = j.rc;
        } else { /* the flush's and a partial write()'s base fetch */
            struct efs_chunk_entry obs;
            int have = 0;
            rc = efs_client_fetch_published_chunk_obs(7, 0, out, CS, !strcmp(t, "fail-flush-base") ? &obs : NULL,
                                                      &have);
        }
        if (rc != EFS_ERR_BUSY || fetches)
            return printf("  FAIL %s: rc=%d, %d fetches\n", t, rc, fetches), 1;
        return 0;
    }
    if (!strcmp(t, "floor-every-reply")) { /* a removal under every request: an error at the bound, never zeros */
        written('A', 600);
        commit();
        evict();
        rpcs = 0;
        during_rpc = evict_every;
        int rc = pull_chunks_range(7, 0, 1, NULL);
        if (rc != EFS_ERR_NET || rpcs < 2 || rpcs > EFS_IO_TIMEOUT_MS / 1000 + 2 || !row_gone())
            return printf("  FAIL %s: rc=%d after %d requests\n", t, rc, rpcs), 1;
        return 0;
    }
    if (!strcmp(t, "evicted-lru") || !strcmp(t, "evicted-tab")) { /* the evictor's two removals, a reply in flight */
        written('A', 600);
        commit();
        during_rpc = !strcmp(t, "evicted-lru") ? evict_lru : evict_tab;
        reply_gen = 7; /* the reply in flight is from before the commit; a later request sees 600 */
        struct efs_chunk_entry obs;
        pull_chunks_range(7, 0, 1, NULL);
        if (export_chunk_copy(7, 0, &obs) == 0 && obs.generation == 7)
            return printf("  FAIL %s: the row from before the commit is back\n", t), 1;
        return 0;
    }
    if (!strcmp(t, "raise-only-rows")) { /* the floor rises when a chunk row really left, and only then */
        written('A', 600);
        commit();
        struct { efs_ino_t ino; int says_2, tab, empty, raised; } k[] = {
            { 9, 0, 0, 0, 0 }, /* only stat()ed: nothing staged */
            { 7, 0, 0, 0, 1 }, /* normal */
            { 7, 1, 0, 0, 1 }, /* the stale case: rows gone, answer 2 */
            { 7, 0, 1, 1, 0 }, /* a tab without chunk rows */
            { 7, 0, 1, 0, 1 },
        };
        for (unsigned n = 0; n < 5; n++) {
            if (k[n].raised)
                efs_client_set_chunk(&g_client.export, 7, 0, (efs_node_id_t[EFS_NUM_FRAGMENTS]){0},
                                     (uint8_t[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE]){{0}});
            uint64_t before = row_floor(k[n].ino), b = 1;
            evict_says_2 = k[n].says_2, empty_tab = k[n].empty;
            if (k[n].tab)
                evict_cold_tabs(0, &b);
            else
                evict_one(k[n].ino, 0);
            if ((row_floor(k[n].ino) != before) != k[n].raised)
                return printf("  FAIL %s: case %u\n", t, n), 1;
        }
        return 0;
    }
    if (!strcmp(t, "floor-race")) { /* a reader's pull beside this mount's commits of a chunk with no row (TSan) */
        pthread_t th;
        written('A', 600);
        reply_gen = 600;
        if (pthread_create(&th, NULL, committer, NULL))
            return 2;
        int bad_rc = 0;
        for (int k = 0; k < 2000; k++) {
            int rc = pull_chunks_range(7, 0, 1, NULL);
            bad_rc |= rc != EFS_OK && rc != EFS_ERR_NET;
        }
        pthread_join(th, NULL);
        return bad_rc;
    }
    if (!strcmp(t, "floor-deadline")) { /* the thread's deadline ends a run of refusals: EIO, never EBUSY (read()) */
        written('A', 600);
        commit();
        evict();
        rpcs = 0;
        during_rpc = evict_every;
        rpc_deadline_us = now_us + 5000000;
        int rc = pull_chunks_range(7, 0, 1, NULL);
        if (rc != EFS_ERR_NET || rpcs < 2 || !row_gone())
            return printf("  FAIL %s: rc=%d after %d requests\n", t, rc, rpcs), 1;
        return 0;
    }
    if (!strcmp(t, "kept-base")) { /* a flush merges on a kept reply that is older than this mount's newest commit */
        written('A', 600);
        commit();
        write_4k();
        ent->base_gen = 600, ent->have_base = 0;
        reply_gen = 600, during_rpc = commit_700;
        cas = 1, flush(1), cas = 0;
        /* a whole image conditional on the reply's own row: the server holds 700 and answers STALE (publish.c,
         * BASE_CAS; the source assert below) */
        if (sent_bg != 600 || sent_len || sent[4096] != 'A' || sent[0] != 'P')
            return printf("  FAIL %s: first store bg=%llu\n", t, (unsigned long long)sent_bg), 1;
        int before = rpcs;
        cas = 1; /* the REPORT's STALE answer: the replay fetches again and stores */
        int rrc = dcache_replay_stale_ex_budgeted(7, 0, 0);
        cas = 0;
        if (rrc != EFS_OK || rpcs == before || sent_bg != 700 || sent[4096] != 'B' || sent[0] != 'P')
            return printf("  FAIL %s: second store bg=%llu byte '%c'\n", t, (unsigned long long)sent_bg, sent[4096]), 1;
        return 0;
    }
    if (!strcmp(t, "kept-absent")) { /* the reply says no row and the row stays (own unreported PUT): zeros, */
        written('A', 600);            /* stored only on "there is no row", which a server with a row refuses */
        commit();
        write_4k();
        ent->base_gen = 600, ent->have_base = 0;
        owns = 1, server_empty = 1;
        cas = 1, flush(1), cas = 0;
        if (sent_bg != 0 || sent_len || sent[0] != 'P' || sent[4096] != 0 || row_gone())
            return printf("  FAIL %s: bg=%llu\n", t, (unsigned long long)sent_bg), 1;
        return 0;
    }
    if (!strcmp(t, "control-unreported")) { /* no commit yet: the entry still serves over the late old row */
        written('A', 600);
        pull(7);
        reader();
        return expect(t, 0, CS, 'A');
    }
    if (!strcmp(t, "control-newer")) { /* asked after the commit: another mount's newer row is taken */
        written('A', 600);
        commit();
        pull(900);
        reader();
        return expect(t, 0, CS, 'C');
    }
    return 2;
}
'''
    return text + stubs + ops_part + reader + main


CASES = ['before-answer', 'late-reply', 'two-commits', 'trimmed', 'commit-in-fetch', 'evicted-late', 'floor-always',
         'evicted-lru', 'evicted-tab', 'raise-only-rows', 'fail-read', 'fail-flush-base', 'fail-write-base',
         'floor-every-reply', 'floor-race', 'floor-deadline', 'kept-base', 'kept-absent', 'control-unreported', 'control-newer']

# the server's side of both: a whole image whose condition is not the committed generation (0 too) is refused
assert 'if (!p->delta_len && expect != committed)\n        PUB_STALE(EFS_PUB_STALE_BASE_CAS);' in \
    (root / 'src/meta/meta_apply/publish.c').read_text(), 'server CAS'

# condition 1: own bytes are set aside before the request that may answer them takes its number
run = cut(read, 'static int client_read_run(')
assert run.index('efs_dcache_own_aside(') < run.index('efs_client_pull_chunks_range_mine(ino, miss0'), 'order'
worker = cut(read, 'static void *chunk_get_worker(')
assert worker.index('efs_dcache_own_aside(') < worker.index('chunk_get_local('), 'order'

with tempfile.TemporaryDirectory(prefix='efs-k485-row-') as d:
    d = Path(d)
    (d / 'test.c').write_text('#include <time.h>\n' + program())
    # metadata.c and the row apply name symbols the unit never reaches
    (d / 'glue.c').write_text('#include <stdint.h>\n#include <stdlib.h>\n'
                              'uint64_t efs_setting_u64() { return 0; }\nvoid efs_telemetry_log() {}\n'
                              'int efs_pack_ref_encode() { abort(); }\nint efs_pack_ref_decode() { abort(); }\n')
    exe = str(d / 'test')
    def build(src, out):
        return ['cc'] + cflags() + ['-std=gnu11', '-D_GNU_SOURCE', '-Wall', '-Wno-unused-function',
                                    '-Werror=implicit', '-pthread', '-I' + str(root / 'include'),
                                    '-I' + str(root / 'src/common'), src, str(d / 'glue.c'),
                                    str(root / 'src/meta/metadata.c'), str(root / 'src/common/common.c'), '-o', out]
    subprocess.run(build(str(d / 'test.c'), exe), check=True)
    bad = 0
    if not sys.argv[1:]:
        floor = 'return g_row_floor[ino % ROW_FLOORS];'
        text = (d / 'test.c').read_text()
        assert text.count(floor) == 1
        (d / 'nofloor.c').write_text(text.replace(floor, 'return 0;'))
        subprocess.run(build(str(d / 'nofloor.c'), str(d / 'nofloor')), check=True)
        r = subprocess.run(wrap() + [str(d / 'nofloor'), 'evicted-lru'], capture_output=True, text=True, timeout=60)
        print('K485 late row evicted-lru with the floor disabled: %s' % ('red as required' if r.returncode == 1 else
                                                                       'FAIL (rc=%d)' % r.returncode))
        bad |= r.returncode != 1
    if 'floor-race' in sys.argv[1:] and '-fsanitize=thread' in cflags():
        lock = ('    pthread_mutex_lock(&g_client.idx_mu);\n'
                '    if (efs_export_set_chunk_own(&g_client.export, ino, ci, efs_client_seq_next(), 1) != EFS_OK)\n'
                '        efs_client_row_floor_raise(ino);\n'
                '    pthread_mutex_unlock(&g_client.idx_mu);\n')
        text = (d / 'test.c').read_text()
        assert text.count(lock) == 1
        (d / 'nolock.c').write_text(text.replace(lock, ''.join(lock.splitlines(True)[1:3])))
        subprocess.run(build(str(d / 'nolock.c'), str(d / 'nolock')), check=True)
        # the list's runner sends reports to a log it fails on; this arm's report is the expected one
        env = dict(os.environ, TSAN_OPTIONS=os.environ.get('TSAN_OPTIONS', '') + ' log_path=stderr')
        r = subprocess.run(wrap() + [str(d / 'nolock'), 'floor-race'], capture_output=True, text=True, timeout=120, env=env)
        red = r.returncode != 0 and 'data race' in r.stderr and 'g_row_floor' in r.stderr
        print('K485 late row floor-race with the commit\'s lock removed: %s' %
              ('red as required' if red else 'FAIL (rc=%d)' % r.returncode))
        bad |= not red
    for case in sys.argv[1:] or CASES:
        r = subprocess.run(wrap() + [exe, case], capture_output=True, text=True, timeout=60)
        print('\n'.join(x for x in r.stdout.splitlines() if 'span PUT' not in x))
        if r.returncode not in (0, 1):
            print(r.stderr[-800:])
        print('K485 late row %s: %s' % (case, 'PASS' if r.returncode == 0 else 'FAIL (rc=%d)' % r.returncode))
        bad |= r.returncode != 0
sys.exit(bad)
