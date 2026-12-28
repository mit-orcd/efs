#!/usr/bin/env python3
"""K501, the 1.0.1 piece: after a "stored" answer only the bytes written since that upload's snapshot are this
mount's own, and nothing a write() accepted is lost. Sliced src/client/write.c; the row and the PUT are modelled.
Two arms assert today's wrong outcome, row K527 in their message: the answer still out, and one `since` map for two
uploads. The 1.2 upload wait turns them red."""
from pathlib import Path
import sys, tempfile
sys.path.insert(0, str(Path(__file__).resolve().parent))
root = Path(__file__).resolve().parents[1]
k274 = (root / 'tests/test_k274_skip_flush_read.py').read_text()
ns = {'__file__': str(root / 'tests/test_k274_skip_flush_read.py')}
exec(k274[:k274.index('MUTANTS = [')], ns)
write = ns['write']
code = ns['program'](write)
code = code[:code.index('int main(void) {')]
stub = 'if (cas) { assert(!off && !len);'
assert stub in code
code = code.replace(stub, 'if (cas) { put_off = off; put_len = len;')
code = code.replace('static uint8_t sent[CS];', 'static uint8_t sent[CS];\nstatic uint32_t put_off, put_len;')

# K474: an entry's own bytes are a byte map (tests/dcache_own.py), not ranges: listed() and take() read either tree.
BYTEMAP = 'dcache_own_mark(' in write
code += ('#define listed(e) own_runs(e)\n#define take(e, o, n) (own_add(e, o, n), dcache_add_range(e, o, n))\n'
         '#define zap(e) own_zap(e)\n' if BYTEMAP else
         '#define listed(e) ((unsigned)(e)->nrange)\n#define take(e, o, n) dcache_add_range(e, o, n)\n#define zap(e) ((void)0)\n')
# The real dcache_seq_next(): it is where `since` begins again (the K274 harness stubs it).
seq_stub = 'static uint64_t dcache_seq_next(struct dcache_ent *e) { return ++e->snap_seq; }'
assert seq_stub in code
code = code.replace(seq_stub, 'static uint64_t g_dcache_seq;\nuint64_t efs_client_seq_next(void) { return ++g_dcache_seq; } /* K485 */\n'
                    'void efs_client_row_committed(efs_ino_t i, uint32_t c) { (void)i; (void)c; }\n'
                    'static uint64_t dcache_seq_next(struct dcache_ent *e);')
SINCE = 'static void dcache_since_reset(' in write
SINCE_FNS = ('dcache_since_reset',) if SINCE else ()
if not SINCE:
    code += '#define dcache_since_reset(e) ((void)0)\n'
i = code.index('static int replay_unheard(')
j = code.index('\n', code.index('}', code.index('{', i)))
STUB = code[i:j + 1]
code = code.replace(STUB, 'static int replay_unheard(efs_ino_t ino, uint32_t ci, uint64_t object, uint64_t seq, uint64_t put_seq,\n'
                    '                          uint64_t taken, uint64_t before, int *stored, int *left);\n')
# K531: above half a ticket stream there is no span; one arm below turns that on.
small = 'int efs_client_put_stream_crowded(efs_ino_t i,uint32_t c){(void)i;(void)c;return 0;}'
if small in code:
    code = code.replace(small, 'static int crowded;\nint efs_client_put_stream_crowded(efs_ino_t i,uint32_t c){(void)i;(void)c;return crowded;}')
else:
    code = code.replace('static uint8_t sent[CS];', 'static uint8_t sent[CS];\nstatic int crowded;')
fetch = "reads++; memset(b, 'B', n);"
assert fetch in code
code = code.replace(fetch, fetch + ' if (have_row) memcpy(b, row_img, n); if (row_x) memset(b + row_x_at, row_x, 4);')
code = code.replace('static uint8_t sent[CS];', 'static uint8_t sent[CS];\nstatic int row_x, row_x_at, have_row, put_rc;\nstatic uint8_t row_img[CS];')
rec = 'if (cas) { put_off = off; put_len = len;'
assert rec in code
code = code.replace(rec, 'if (put_rc) return put_rc; ' + rec)
code += r'''
int efs_writer_state_report(struct efs_writer_state *w, uint64_t o, uint64_t q, int v) { (void)w; (void)o; (void)q; (void)v; assert(0); return 0; }
static void efs_buf_pressure_renew(void) {}
static void efs_buf_pressure_progress(void) {}
static void dcache_img_to_rdcache(efs_ino_t i, uint32_t c, uint8_t *img, uint32_t len) { (void)i; (void)c; (void)img; (void)len; }
static void wb_error_record_resolve(efs_ino_t i) { (void)i; }
void efs_rdcache_invalidate(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
static int dcache_body_to_rdcache(struct dcache_ent *e, uint8_t **img, uint32_t *len) { (void)e; (void)img; (void)len; return 0; }
''' + ''.join(ns['fn'](write, n) + '\n' for n in SINCE_FNS + ('dcache_seq_next', 'dcache_add_range', 'dcache_note_committed', 'dcache_cycle_sent', 'dcache_patch_full')) + r'''
#define X_AT 4000
#define Y_AT 100000
/* 1: the flush of Y stored A's X over B's */
static int arm(int before_answer, int slot) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .have_base = 1, .base_gen = 3 };
    memset(e->data, 'a', CS);
    memset(e->data + X_AT, 'X', 4);
    take(e, X_AT, 4);
    dcache_since_reset(e); /* what object 1's snapshot does: nothing outstanding, so `since` begins here */
    e->object_gen = 101; e->object_seq = e->snap_seq = 1; /* object 1 holds X, its REPORT is out */
    if (before_answer) { memset(e->data + Y_AT, 'Y', 4); take(e, Y_AT, 4); e->dirty = 1; }
    (void)dcache_note_committed(7, 0, 101, 101, 1); /* REPORT OK */
    if (!before_answer) {
        assert(e->data && !listed(e));
        memset(e->data + Y_AT, 'Y', 4); take(e, Y_AT, 4); e->dirty = 1;
    }
    unsigned n_listed = listed(e);
    /* B wrote over X: every byte of the fetched row's data is 'B' */
    reads = pulls = no_row = no_local = 0; lost = UINT64_MAX; server_gen = 7; cas = 1;
    memset(sent, 0, CS);
    if (slot) {
        assert(dcache_flush_slot_inner_budgeted(0, 7, 1) == EFS_OK);
    } else {
        uint8_t *copy;
        uint32_t len, end, off, n;
        uint64_t bg, seq;
        struct efs_chunk_entry obs;
        int have = 0;
        assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg, &seq, &end, &off, &n, &obs, &have) == 1);
        assert(dcache_put_now(7, 0, copy, len, bg, seq, end, off, n, &obs) == EFS_OK);
        free(copy);
    }
    cas = 0;
    int x = !put_len || (X_AT >= put_off && X_AT < put_off + put_len); /* is X in what is uploaded */
    printf("Y written %s the answer, %s: own ranges=%u, PUT %s on base %llu, byte uploaded at X='%c' at Y='%c'\n",
           before_answer ? "before" : "after", slot ? "slot flush" : "steal", n_listed, put_len ? "span" : "image",
           (unsigned long long)sent_bg, x ? sent[X_AT] : '-', sent[Y_AT]);
    assert(sent[Y_AT] == 'Y' && reads == 1);
    return x && sent[X_AT] == 'X';
}
/* The hole in the form: X's record is applied, its answer is still out. A's flush of Y runs first. b_wrote: B then
 * wrote X' over X (the row reads 'B' there), else the row holds X as applied. stored: 1 the answer is OK; 0 it is "not
 * stored" (the row never got X, the replay runs) and X must still reach the server.
 * 1: the flush's upload replaces the row's byte at X (stored), or X is lost (not stored). */
static int held(int b_wrote, int stored, int slot) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .have_base = 1, .base_gen = 3 };
    memset(e->data, 'a', CS);
    memset(e->data + X_AT, 'X', 4);
    take(e, X_AT, 4);
    e->object_gen = 101; e->object_seq = e->snap_seq = 1;
    struct efs_chunk_rec r = { .ino = 7, .chunk_index = 0, .chunk_generation = 101, .base_gen = 3, .delta_off = X_AT,
                               .delta_len = 4 };
    dcache_cycle_sent(&r, 1); /* the record is out */
    memset(e->data + Y_AT, 'Y', 4); take(e, Y_AT, 4); e->dirty = 1;
    reads = pulls = no_row = no_local = 0; lost = UINT64_MAX; server_gen = 7; cas = 1;
    row_x_at = X_AT; row_x = !stored ? 'o' : b_wrote ? 'B' : 'X'; /* what the row holds at X */
    memset(sent, 0, CS);
    if (slot) {
        assert(dcache_flush_slot_inner_budgeted(0, 7, 1) == EFS_OK);
    } else {
        uint8_t *copy;
        uint32_t len, end, off, n;
        uint64_t bg, seq;
        struct efs_chunk_entry obs;
        int have = 0;
        assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg, &seq, &end, &off, &n, &obs, &have) == 1);
        assert(dcache_put_now(7, 0, copy, len, bg, seq, end, off, n, &obs) == EFS_OK);
        free(copy);
    }
    int x = !put_len || (X_AT >= put_off && X_AT < put_off + put_len);
    uint8_t at_x = x ? sent[X_AT] : (uint8_t)row_x; /* a span without X leaves the row's byte */
    int red;
    if (stored) {
        (void)dcache_note_committed(7, 0, 3, 101, 1); /* the OK answer arrives after the flush */
        red = at_x != row_x;
        printf("answer held, B %s, %s: upload leaves '%c' at X, row had '%c'\n", b_wrote ? "wrote" : "did not write",
               slot ? "slot flush" : "steal", at_x, row_x);
    } else {
        memset(sent, 0, CS); put_off = put_len = 0;
        assert(dcache_replay_stale_ex_budgeted(7, 0, 0) == EFS_OK);
        x = !put_len || (X_AT >= put_off && X_AT < put_off + put_len);
        red = !x || sent[X_AT] != 'X';
        printf("answer held then not stored, %s: the replay uploads '%c' at X\n", slot ? "slot flush" : "steal",
               x ? sent[X_AT] : '-');
    }
    cas = 0; row_x = 0;
    return red;
}
#ifdef DCACHE_OWN_SINCE
#define HAS(e, at) ((int)(((e)->own[(at) / 64] >> ((at) % 64)) & 1))
#define W1_AT 20000
#define W2_AT 30000
#define V_AT 40000
/* What an answer leaves as this mount's own when a second upload is out (`since`, one per entry).
 * 1: W1, written between S and S+1, is dropped by S's answer (the order that loses an accepted write); or fable's
 * window below is no longer what this asserts. */
static int sets(void) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .have_base = 1, .base_gen = 3 };
    memset(e->data, 'a', CS);
    take(e, X_AT, 4);
    dcache_since_reset(e); e->object_gen = 101; e->object_seq = e->snap_seq = 1;   /* S is uploaded */
    take(e, W1_AT, 4);
    memset(e->data + W1_AT, '1', 4);
    dcache_since_reset(e); e->snap_seq = 2; e->snapshots = 1;                      /* S+1 is in its PUT */
    (void)dcache_note_committed(7, 0, 3, 101, 1);                                  /* S stored */
    int w1_lost = !HAS(e, W1_AT), kept_x = HAS(e, X_AT); /* `lost` is the harness's */
    printf("two uploads out, S stored: own has W1=%d X=%d\n", !w1_lost, kept_x);
    e->snapshots = 0; e->object_gen = 102; e->object_seq = 2;
    take(e, V_AT, 4); e->dirty = 1;                                                /* newer work waits */
    (void)dcache_note_committed(7, 0, 3, 102, 2);                                  /* S+1 stored */
    take(e, W2_AT, 4); memset(e->data + W2_AT, '2', 4);
    /* Another mount now writes over W1's range (the row reads 'B' there), and A uploads the part again over the
     * fetched row, as the replay of a STALE answer does. shortcut: with one `since` it lays W1 over that newer byte although S+1 stored it. This asserts the
     * window as it is today; row K527 (1.2), a set per snapshot, turns it red. */
    row_x_at = W1_AT; row_x = 'B';
    reads = pulls = no_row = no_local = 0; lost = UINT64_MAX; server_gen = 7; cas = 1;
    memset(sent, 0, CS); put_off = put_len = 0;
    e->dirty = 1;
    assert(dcache_flush_slot_inner_budgeted(0, 7, 1) == EFS_OK);
    cas = 0; row_x = 0;
    int in = !put_len || (W1_AT >= put_off && W1_AT < put_off + put_len);
    int w2 = !put_len || (W2_AT >= put_off && W2_AT < put_off + put_len);
    printf("the window left open: the next upload has '%c' at W1 over the other mount's 'B'\n", in ? sent[W1_AT] : '-');
    if (!(in && sent[W1_AT] == '1'))
        printf("K527: W1 is no longer laid over the other mount's byte: the window is closed, rewrite this arm\n");
    return w1_lost || kept_x || !(in && sent[W1_AT] == '1') || !(w2 && sent[W2_AT] == '2');
}
#define SINCE(e, at) ((int)((DCACHE_OWN_SINCE((e)->own)[(at) / 64] >> ((at) % 64)) & 1))
/* `since` is emptied by a real flush's snapshot with nothing outstanding, so `own` shrinks at the next answer: a count
 * raised before dcache_seq_next() would keep it for ever. A record only lives through an answer when newer work waits.
 * 1: it is kept. */
static int resets(int slot) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .have_base = 1, .base_gen = 3 };
    memset(e->data, 'a', CS);
    static const int at[3] = { W1_AT, W2_AT, V_AT };
    int bad = 0;
    take(e, at[0], 4); e->dirty = 1;
    for (int w = 0; w < 2; w++) {
        reads = pulls = no_row = no_local = 0; lost = UINT64_MAX; server_gen = 3; cas = 1;
        if (slot) {
            assert(dcache_flush_slot_inner_budgeted(0, 7, 1) == EFS_OK);
        } else {
            uint8_t *copy;
            uint32_t len, end, off, n;
            uint64_t bg, seq;
            struct efs_chunk_entry obs;
            int have = 0;
            assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg, &seq, &end, &off, &n, &obs, &have) == 1);
            assert(dcache_put_now(7, 0, copy, len, bg, seq, end, off, n, &obs) == EFS_OK);
            free(copy);
        }
        cas = 0;
        bad |= w && SINCE(e, at[1]); /* what the second snapshot takes is not "since" it */
        /* The PUT is a stub here: give the entry what a finished one leaves. */
        assert(e->data && e->own && e->snapshots == (slot ? 0 : 1)); /* the slot flush ends its own count */
        e->snapshots = 0; e->object_gen = 201 + w; e->object_seq = e->snap_seq;
        take(e, at[w + 1], 4); e->dirty = 1; /* newer work, then this object's answer */
        (void)dcache_note_committed(7, 0, 3, e->object_gen, e->object_seq);
        assert(e->data && e->own);
        bad |= HAS(e, at[w]) || !HAS(e, at[w + 1]);
    }
    printf("%s: each answer leaves only the newer bytes own: %s\n", slot ? "slot flush" : "steal", bad ? "NO" : "yes");
    return bad;
}
#else
static int sets(void) { return 0; }
static int resets(int slot) { (void)slot; return 0; }
#endif
/* The row as the store holds it: an upload that is answered "stored" writes its span, or the whole image. */
static void stored_on_row(void) {
    if (put_len) memcpy(row_img + put_off, sent + put_off, put_len);
    else memcpy(row_img, sent, CS);
}
static void flush_part(int slot) {
    struct dcache_ent *e = &g_dcache.e[0];
    reads = pulls = no_row = no_local = 0; pulls = 1; /* span_of() reads the row this mount already holds */ lost = UINT64_MAX; server_gen = 3; cas = 1;
    memset(sent, 0, CS); put_off = put_len = 0;
    if (slot) {
        assert(dcache_flush_slot_inner_budgeted(0, 7, 1) == (put_rc ? put_rc : EFS_OK));
    } else {
        uint8_t *copy;
        uint32_t len, end, off, n;
        uint64_t bg, seq;
        struct efs_chunk_entry obs;
        int have = 0;
        assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg, &seq, &end, &off, &n, &obs, &have) == 1);
        assert(dcache_put_now(7, 0, copy, len, bg, seq, end, off, n, &obs) == EFS_OK);
        free(copy);
    }
    cas = 0;
    assert(e->data);
}
/* The object of the last flush gets its number (the PUT is a stub): record first, then the count goes down, the order
 * of dcache_put_now() and its callers. */
static uint64_t recorded(uint64_t gen) {
    struct dcache_ent *e = &g_dcache.e[0];
    e->object_gen = gen; e->object_seq = e->snap_seq; e->snapshots = 0;
    return e->snap_seq;
}
#define W0 20000
#define RUN(img, at) ((img)[at] == 'w' && (img)[(at) + 3] == 'w')
static void part_write(uint32_t at, char c) {
    struct dcache_ent *e = &g_dcache.e[0];
    memset(e->data + at, c, 4); take(e, at, 4); e->dirty = 1;
}
/* A: w0, sent. B: w1 far away (or next to it), sent. Then, per `order`: 0 B stored, A refused; 1 B still out, A
 * refused; 2 A stored after B was recorded, B refused. Each byte a write() accepted is on the row at the end.
 * 1: one is missing. */
static int carried(int order, uint32_t w1, int slot) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .have_base = 1, .base_gen = 3 };
    memset(e->data, 'a', CS);
    memset(row_img, 'a', CS); have_row = 1;
    part_write(W0, 'w');
    flush_part(slot);
    uint32_t a_off = put_off, a_len = put_len;
    uint64_t a_seq = recorded(101);
    part_write(w1, 'w');
    flush_part(slot);
    uint32_t b_off = put_off, b_len = put_len;
    int b_carries = !b_len || (W0 >= b_off && W0 < b_off + b_len);
    uint64_t b_seq = recorded(102);
    static uint8_t b_img[CS];
    memcpy(b_img, sent, CS);
    if (order == 0) { stored_on_row(); (void)dcache_note_committed(7, 0, 3, 102, b_seq); }
    if (order == 2) (void)dcache_note_committed(7, 0, 3, 101, a_seq);
    if (order == 2) { /* A is on the row, B is not */
        memcpy(row_img + W0, "wwww", 4);
    }
    int own0 = e->data && e->own ? (int)((e->own[W0 / 64] >> (W0 % 64)) & 1) : 0;
    int own1 = e->data && e->own ? (int)((e->own[w1 / 64] >> (w1 % 64)) & 1) : 0;
    have_row = 1;
    reads = pulls = no_row = no_local = 0; pulls = 1; lost = UINT64_MAX; server_gen = 7; cas = 1;
    memset(sent, 0, CS); put_off = put_len = 0;
    int rc = e->data ? dcache_replay_stale_ex_budgeted(7, 0, 0) : EFS_OK;
    cas = 0;
    int put = put_off || put_len || sent[W0] || sent[w1];
    if (rc == EFS_OK && put) stored_on_row();
    if (order == 1 && e->data) { /* B's answer comes last, refused: the next replay */
        reads = pulls = no_row = no_local = 0; pulls = 1; cas = 1; memset(sent, 0, CS); put_off = put_len = 0;
        rc = dcache_replay_stale_ex_budgeted(7, 0, 0);
        cas = 0;
        if (rc == EFS_OK && (put_len || sent[W0] || sent[w1])) stored_on_row();
    }
    if (order == 3) { /* B's answer comes last, stored: its bytes go on the row over the replay's */
        if (b_len) memcpy(row_img + b_off, b_img + b_off, b_len);
        else memcpy(row_img, b_img, CS);
        (void)dcache_note_committed(7, 0, 3, 102, b_seq);
    }
    int lost_w = rc != EFS_OK ? 0 : !(RUN(row_img, W0) && RUN(row_img, w1));
    printf("%s, w1 %s, %s: A sent %s, B sent %s%s; own before the replay w0=%d w1=%d; replay rc=%d %s; row w0=%d w1=%d\n",
           order == 0 ? "B stored, A refused" : order == 1 ? "B out, A refused then B refused" : order == 3 ? "B out, A refused then B stored" : "A stored, B refused",
           w1 == W0 + 4 ? "adjacent" : "far", slot ? "slot flush" : "steal", a_len ? "a span" : "an image",
           b_len ? "a span" : "an image", b_carries ? "" : " WITHOUT w0", own0, own1, rc,
           !put ? "no upload" : put_len ? "a span" : "an image", RUN(row_img, W0), RUN(row_img, w1));
    (void)a_off;
    have_row = 0;
    return lost_w || !b_carries;
}
#ifdef DCACHE_OWN_SINCE
/* fable's pin: a snapshot between the end of a PUT and the recording of its object. The count is still up then, so
 * `since` is not emptied. The source records the object inside dcache_put_now(), before any caller lowers it. */
static int pin(void) {
    struct dcache_ent *e = &g_dcache.e[0];
    zap(e);
    take(e, W0, 4);
    e->object_gen = e->committed_object = 7; e->unheard = 0; e->snapshots = 1; /* S1's PUT is over, not recorded */
    (void)dcache_seq_next(e);
    int kept = (int)((DCACHE_OWN_SINCE(e->own)[W0 / 64] >> (W0 % 64)) & 1);
    e->snapshots = 0;
    printf("snapshot before the object is recorded: `since` %s\n", kept ? "kept" : "EMPTIED");
    return !kept;
}
#endif
/* A PUT that fails leaves no object; the next flush carries what it held. 1: a byte is missing. */
static int failed(void) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .have_base = 1, .base_gen = 3 };
    memset(e->data, 'a', CS);
    memset(row_img, 'a', CS); have_row = 1;
    part_write(W0, 'w');
    put_rc = EFS_ERR_IO; flush_part(1); put_rc = 0;
    int dirty = e->dirty;
    part_write(100000, 'w');
    flush_part(1);
    stored_on_row();
    uint64_t seq = recorded(103);
    (void)dcache_note_committed(7, 0, 3, 103, seq);
    int bad = !(dirty && RUN(row_img, W0) && RUN(row_img, 100000));
    printf("PUT failed then flushed again: dirty kept=%d, row w0=%d w1=%d\n", dirty, RUN(row_img, W0),
           RUN(row_img, 100000));
    have_row = 0;
    return bad;
}
static int efs_client_put_verdict(efs_ino_t i, uint32_t c, uint64_t o, uint64_t q) { (void)i; (void)c; (void)o; (void)q; return 0; } /* not stored */
static void putid_drop_snapshot(efs_ino_t i, uint32_t c, uint64_t o, uint64_t q) { (void)i; (void)c; (void)o; (void)q; }
''' + ns['fn'](write, 'replay_unheard') + r'''
/* A: a write() of the whole part ('w'), sent and marked. B, sent after it: a second whole write() ('v', which clears
 * the mark) or 4 bytes at W0 ('z'). B stored or still out, then A refused. 1: an accepted byte is not on the row. */
static int whole(int b_whole, int b_stored, int slot) {
    struct dcache_ent *e = &g_dcache.e[0];
    static uint8_t buf[CS], want[CS];
    free(e->data);
    zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .have_base = 1, .base_gen = 3 };
    memset(e->data, 'a', CS);
    memset(row_img, 'a', CS); have_row = 1;
    memset(buf, 'w', CS);
    assert(dcache_patch_full(7, 0, buf, CS) == 0);
    flush_part(slot);
    uint64_t a_seq = recorded(101);
    struct efs_chunk_rec r = { .ino = 7, .chunk_index = 0, .chunk_generation = 101, .base_gen = EFS_CHUNK_BASE_UNCOND };
    dcache_cycle_sent(&r, a_seq);
    int marked = e->unheard == 101;
    memcpy(want, buf, CS);
    if (b_whole) {
        memset(buf, 'v', CS);
        assert(dcache_patch_full(7, 0, buf, CS) == 0);
        memcpy(want, buf, CS);
    } else {
        part_write(W0, 'z');
        memset(want + W0, 'z', 4);
    }
    int mark_left = e->unheard != 0;
    flush_part(slot);
    uint32_t b_len = put_len;
    uint64_t b_seq = recorded(102);
    if (b_stored) { stored_on_row(); (void)dcache_note_committed(7, 0, 102, 102, b_seq); }
    reads = pulls = no_row = no_local = 0; pulls = 1; lost = UINT64_MAX; server_gen = 7; cas = 1;
    memset(sent, 0, CS); put_off = put_len = 0;
    int rc = e->data ? dcache_replay_stale_ex_budgeted(7, 0, 0) : EFS_OK;
    cas = 0;
    int put = put_len || sent[0] || sent[W0];
    if (rc == EFS_OK && put) stored_on_row();
    int bad = rc == EFS_OK && memcmp(row_img, want, CS) != 0;
    printf("whole A marked=%d, B %s %s (mark left=%d, sent %s), A refused, %s: replay rc=%d, row %s\n", marked,
           b_whole ? "whole" : "4 bytes", b_stored ? "stored" : "still out", mark_left, b_len ? "a span" : "an image",
           slot ? "slot flush" : "steal", rc, bad ? "MISSING accepted bytes" : "has them all");
    have_row = 0;
    return bad || !marked;
}
#ifdef DCACHE_OWN_SINCE
/* A sent and unanswered; then either B's PUT fails and the part is flushed again (inflight 0), or B is snapshotted while
 * A's PUT is still out (inflight 1, B stored). A is refused. Every accepted byte is on the row. 1: one is missing. */
static int second(int inflight) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .have_base = 1, .base_gen = 3 };
    memset(e->data, 'a', CS);
    memset(row_img, 'a', CS); have_row = 1;
    part_write(W0, 'w');
    flush_part(0);                                   /* A: the count stays up until recorded() */
    int bad = 0;
    if (inflight) {
        uint64_t a_seq = e->snap_seq;
        part_write(100000, 'w');
        flush_part(0);
        assert(e->snapshots == 2);
        bad = put_len && !(W0 >= put_off && W0 < put_off + put_len); /* B must carry w0 */
        e->snapshots = 1; e->object_gen = 101; e->object_seq = a_seq;
        uint64_t b_seq = recorded(102);
        stored_on_row();
        (void)dcache_note_committed(7, 0, 3, 102, b_seq);
    } else {
        (void)recorded(101);
        part_write(100000, 'w');
        put_rc = EFS_ERR_IO; flush_part(1); put_rc = 0;
        assert(e->dirty);
        flush_part(1);
        stored_on_row();
        uint64_t c_seq = recorded(103);
        (void)dcache_note_committed(7, 0, 3, 103, c_seq);
    }
    reads = pulls = no_row = no_local = 0; pulls = 1; lost = UINT64_MAX; server_gen = 7; cas = 1;
    memset(sent, 0, CS); put_off = put_len = 0;
    int rc = e->data ? dcache_replay_stale_ex_budgeted(7, 0, 0) : EFS_OK;
    cas = 0;
    if (rc == EFS_OK && (put_len || sent[W0] || sent[100000])) stored_on_row();
    bad |= rc == EFS_OK && !(RUN(row_img, W0) && RUN(row_img, 100000));
    printf("%s, A refused: replay rc=%d, row w0=%d w1=%d\n", inflight ? "B snapshotted while A's PUT is out, B stored"
           : "B's PUT failed, sent again, stored", rc, RUN(row_img, W0), RUN(row_img, 100000));
    have_row = 0;
    return bad;
}
#endif
#ifdef DCACHE_OWN_SINCE
/* K531: a crowded stream records A although B's newer snapshot was taken, so A's REPORT can be refused while B is out
 * (before K531 A was dropped unrecorded). b_first: B's object was recorded before A's answer, else B is still in its PUT
 * and is dropped later, the replay's object being newer. over: B wrote over A's bytes. The other mount's byte at P_AT
 * stays and each of this mount's bytes ends with its newest value. 1: not so. */
#define P_AT 60000
static int overtaken(int over, int b_first, int slot) {
    struct dcache_ent *e = &g_dcache.e[0];
    free(e->data);
    zap(e);
    memset(e, 0, sizeof(*e));
    *e = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .have_base = 1, .base_gen = 3 };
    memset(e->data, 'a', CS);
    memset(row_img, 'a', CS); have_row = 1;
    crowded = 1;
    uint32_t at = over ? W0 : 100000;
    part_write(W0, 'w');
    flush_part(0);                                   /* A */
    int bad = put_len != 0;                          /* an image: a span cannot be recorded here */
    uint64_t a_seq = e->snap_seq;
    part_write(at, 'v');
    flush_part(slot);                                /* B's snapshot, taken before A is recorded */
    uint64_t b_seq = e->snap_seq;
    bad |= put_len != 0 || b_seq <= a_seq;
    e->object_gen = 101; e->object_seq = a_seq;      /* A recorded, newer take or not */
    if (b_first) { e->object_gen = 102; e->object_seq = b_seq; }
    e->snapshots = b_first ? 0 : 1;
    memcpy(row_img + P_AT, "PPPP", 4);               /* why A is refused: the other mount's write */
    reads = pulls = no_row = no_local = 0; pulls = 1; lost = UINT64_MAX; server_gen = 7; cas = 1;
    memset(sent, 0, CS); put_off = put_len = 0;
    int rc = e->data ? dcache_replay_stale_ex_budgeted(7, 0, 0) : EFS_OK;
    cas = 0;
    if (rc == EFS_OK && (put_len || sent[W0] || sent[at])) stored_on_row();
    bad |= rc != EFS_OK || !(row_img[at] == 'v' && row_img[W0] == (over ? 'v' : 'w') && row_img[P_AT] == 'P');
    printf("crowded, A refused, B %s, %s, B %s: replay rc=%d, row W0='%c' B's='%c' other='%c'\n",
           b_first ? "recorded first" : "still out", over ? "over A's bytes" : "far", slot ? "slot flush" : "steal",
           rc, row_img[W0], row_img[at], row_img[P_AT]);
    crowded = 0; have_row = 0;
    return bad;
}
#endif
int main(void) {
    int hole = 0, ctl = 0, kept = 0;
    for (int slot = 0; slot < 2; slot++) {
        ctl |= held(0, 1, slot);
        /* Today's outcome, not a wish: A uploads again while the first answer is out, and A's older byte replaces B's. */
        if (!held(1, 1, slot)) {
            printf("K527: the answer-still-out window is closed: rewrite this arm\n");
            hole = 1;
        }
        kept |= held(0, 0, slot);
    }
    printf("answer held: control %s, B wrote %s, not stored %s\n", ctl ? "RED" : "green",
           hole ? "closed: see K527" : "open as before (K527)", kept ? "RED: X lost" : "green");
    int twice = sets() | resets(0) | resets(1);
#ifdef DCACHE_OWN_SINCE
    for (int slot = 0; slot < 2; slot++)
        for (int order = 0; order < 4; order++)
            twice |= carried(order, 100000, slot) | carried(order, W0 + 4, slot);
    twice |= pin() | failed() | second(0) | second(1);
    for (int k = 0; k < 8; k++)
        twice |= overtaken(k & 1, (k >> 1) & 1, k >> 2);
    for (int slot = 0; slot < 2; slot++)
        for (int b = 0; b < 4; b++)
            twice |= whole(b & 1, b >> 1, slot);
#endif
    int control = 0, red = 0;
    for (int slot = 0; slot < 2; slot++) {
        control |= arm(0, slot);
        red |= arm(1, slot);
    }
    printf("control %s, Y before the answer %s\n", control ? "RED" : "green",
           red ? "RED: B's bytes replaced by A's X" : "green");
    free(g_dcache.e[0].data);
    return hole || ctl || kept || twice || control || red;
}
'''
from sanitize_env import cflags, wrap
import subprocess
with tempfile.TemporaryDirectory(prefix='efs-k501-') as d:
    c = Path(d) / 't.c'; c.write_text(code)
    b = subprocess.run(['cc', '-std=gnu11', '-D_GNU_SOURCE', *cflags(), '-pthread', '-I' + str(root / 'include'),
                        str(c), str(root / 'src/common/common.c'), '-o', str(c.with_suffix(''))],
                       capture_output=True, text=True)
    if b.returncode:
        sys.exit('build failed:\n' + b.stderr[-4000:])
    p = subprocess.run(wrap() + [str(c.with_suffix(''))], capture_output=True, text=True, timeout=30)
    print(p.stdout, end='')
    if p.returncode:
        sys.exit(f'K501 after an answer: FAIL (rc {p.returncode}) {p.stderr[-1500:]}')
print('K501 after an answer: the other mount\'s bytes stay PASS')
