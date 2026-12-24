#!/usr/bin/env python3
"""K485: a flush that reads an old base from the members keeps this mount's own unconfirmed bytes.

Members may answer a GETCHUNKS with the row from before this mount's upload until that upload's REPORT is applied.
Production dcache_add_range(), both flush sites and dcache_note_committed() over a fetch that returns what the test
says the members hold. Forced state: the PUT of write A has landed and its REPORT is not answered.

 partial     A, flush, B, flush: the image sent holds A, B and the members' old bytes elsewhere. A verdict for an older
             object keeps the ranges; after the newest object's REPORT the next image takes A's place from the members.
 whole       A is a whole chunk: no fetch, the body with B over it is sent.
 40 pieces   more than DCACHE_NR disjoint pieces on a body that holds no base (K474): bytes between them must come
             from the members, not from the body's zeros. Red on devel before K474.

dcache_install_image() is the production function here, not the K274 harness's stub.
For another write.c whose harness helpers differ (K474), copy this file into that tree's tests/ and run it there."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
ns = {'__file__': str(root / 'tests/test_k274_skip_flush_read.py')}
exec((root / 'tests/test_k274_skip_flush_read.py').read_text().split('with tempfile.TemporaryDirectory')[0], ns)
fn, write = ns['fn'], (root / 'src/client/write.c').read_text()

CASES = r'''
int efs_writer_state_report(struct efs_writer_state *w, uint64_t o, uint64_t q, int v)
{ (void)w; (void)o; (void)q; (void)v; assert(0); return 0; } /* no typed writer here */
void efs_buf_pressure_renew(void) {}
void efs_buf_pressure_progress(void) {}
static void wb_error_record_resolve(efs_ino_t i) { (void)i; }
static void dcache_img_to_rdcache(efs_ino_t i, uint32_t c, uint8_t *b, uint32_t n) { (void)i; (void)c; (void)n; free(b); }
void efs_rdcache_invalidate(efs_ino_t i, uint32_t c) { (void)i; (void)c; }
int efs_writer_state_free(struct efs_writer_state *w) { assert(!w); return 0; }
''' + '@SLICES@' + r'''
/* the write-back record of own bytes: ranges before K474, a bit per byte since */
static int held(const struct dcache_ent *e, uint32_t off) {
#ifdef DCACHE_OWN_BYTES
    return e->own && (e->own[off / 64] >> (off % 64) & 1);
#else
    for (int k = 0; k < e->nrange; k++)
        if (off >= e->roff[k] && off < e->roff[k] + e->rlen[k])
            return 1;
    return 0;
#endif
}
static struct dcache_ent *ent;
static uint8_t image[CS];
static uint64_t image_bg, seq_sent;

static void fresh(int have_base, uint8_t fill, uint64_t base_gen) {
    ent = &g_dcache.e[0];
    free(ent->data);
#ifdef DCACHE_OWN_BYTES
    own_zap(ent);
#endif
    memset(ent, 0, sizeof(*ent));
    *ent = (struct dcache_ent){ .ino = 7, .data = malloc(CS), .len = CS, .have_base = have_base, .base_gen = base_gen };
    memset(ent->data, fill, CS);
}
static void app_write(uint32_t off, uint32_t len, uint8_t v) {
    memset(ent->data + off, v, len);
    ent->dirty = 1;
#ifdef DCACHE_OWN_BYTES
    own_add(ent, off, len); /* the writer allocates the record before it records the range */
#endif
    dcache_add_range(ent, off, len);
}
static void stored(const uint8_t *p, uint32_t off, uint32_t n) {
    if (n) {
        memset(image, fetch_fill, CS);
        memcpy(image + off, p + off, n);
        printf("  span PUT off=%u len=%u\n", off, n);
    } else {
        memcpy(image, p, CS);
    }
}
/* one flush at either production site; `image` is what the members would hold after the PUT and its REPORT */
static void flush(int slot) {
    reads = 0;
    if (slot) {
        assert(dcache_flush_slot_inner_budgeted(0, 7, 1) == EFS_OK);
        stored(sent, sent_off, sent_len);
        image_bg = sent_bg;
        seq_sent = ent->snap_seq;
    } else {
        uint8_t *copy;
        uint32_t len, end, off, n;
        uint64_t seq;
        struct efs_chunk_entry obs;
        int have = 0;
        assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &image_bg, &seq, &end, &off, &n, &obs, &have) == 1);
        stored(copy, off, n);
        free(copy);
        seq_sent = seq;
        ent->snapshots--;
    }
}
/* the PUT was acknowledged: the entry names the object; no REPORT answer yet */
static void landed(uint64_t object) { ent->object_gen = object; ent->object_seq = seq_sent; }
static int bad;
static void want_bytes(const char *what, uint32_t off, uint32_t len, uint8_t v) {
    for (uint32_t k = off; k < off + len; k++)
        if (image[k] != v) {
            printf("  FAIL %s: byte %u is '%c', want '%c'\n", what, k, image[k] ? image[k] : '0', v);
            bad = 1;
            return;
        }
}
static uint8_t small[4096];
static void arm_a(int slot, int take, int absent) {
    fresh(1, 'o', 7);
    static uint8_t whole[CS];
    memset(whole, 'A', CS);
    if (take) {
        uint8_t *body = malloc(CS);
        memcpy(body, whole, CS);
        struct dcache_init in = { .have_base = 1, .full = 1 };
        assert(dcache_take(ent, 7, 0, body, CS) == 0);
        dcache_apply_init(ent, &in);
    } else {
        assert(dcache_patch_full(7, 0, whole, CS) == 0);
    }
    assert(ent->base_gen == EFS_CHUNK_BASE_UNCOND);
    flush(slot);
    landed(300);
    memset(small, 'C', sizeof(small));
    assert(dcache_patch(7, 0, 8192, small, sizeof(small)) == 0);
    no_row = absent; /* "row cut to 0", else the members' old generation */
    pulls = 0;
    flush(slot);
    no_row = 0;
    assert(!reads && !pulls && image_bg == EFS_CHUNK_BASE_UNCOND);
    want_bytes("A, own whole part", 0, 8192, 'A');
    want_bytes("A, small piece", 8192, 4096, 'C');
    want_bytes("A, own whole part", 12288, CS - 12288, 'A');
}
/* the whole write() arrives while the PUT of an older partial image is out */
static void whole_during_put(void) {
    static uint8_t whole[CS];
    memset(whole, 'A', CS);
    assert(dcache_patch_full(7, 0, whole, CS) == 0);
}
static void arm_a_during_put(void) {
    fresh(1, 'o', 7);
    app_write(0, 4096, 'P');
    during_put = whole_during_put;
    flush(1);
    assert(!during_put && ent->base_gen == EFS_CHUNK_BASE_UNCOND && ent->data[100] == 'A');
    landed(400);
    reads = pulls = 0;
    flush(1);
    assert(!reads && image_bg == EFS_CHUNK_BASE_UNCOND);
    want_bytes("A during a PUT, own whole part", 0, CS, 'A');
}
/* C: a lazy entry (K274: one piece over zeros, no base read), its REPORT unanswered, then a piece away from it: patch
 * refuses, the load hands over the members' chunk, which lacks the first piece. */
static void arm_c(int slot, int base_read) {
    fresh(0, 0, 0);
    uint8_t *body = calloc(1, CS);
    memset(body, 'P', 4096);
    struct dcache_init first = { .len = 4096, .lazy = 1 };
#ifdef DCACHE_OWN_BYTES /* the writer hands the own-byte record in with the piece */
    uint64_t *own1 = efs_buf_record_alloc(DCACHE_OWN_BYTES), *own2 = efs_buf_record_alloc(DCACHE_OWN_BYTES);
    first.own = &own1;
#endif
    assert(dcache_take(ent, 7, 0, body, CS) == 0);
    dcache_apply_init(ent, &first);
    assert(ent->lazy && !ent->have_base);
    flush(slot);
    landed(500);
    memset(small, 'C', sizeof(small));
    if (dcache_patch(7, 0, 8192, small, sizeof(small)) != 0) {
        uint8_t *chunk = malloc(CS);
        memset(chunk, base_read ? 'B' : 0, CS); /* dcache_load_and_patch: the read, or zeros if it failed */
        memcpy(chunk + 8192, small, sizeof(small));
        struct dcache_init in = { .have_base = base_read, .base_gen = 7, .off = 8192, .len = 4096 };
#ifdef DCACHE_OWN_BYTES
        in.own = &own2;
#endif
        assert(dcache_merge_owned(7, 0, 8192, small, sizeof(small), chunk, CS, &in) == 1);
    }
    flush(slot);
#ifdef DCACHE_OWN_BYTES
    dcache_own_unused(&own1);
    dcache_own_unused(&own2);
#endif
    want_bytes("C, first piece", 0, 4096, 'P');
    want_bytes("C, second piece", 8192, 4096, 'C');
    want_bytes("C, the members' bytes between", 4096, 4096, 'B');
    want_bytes("C, the members' bytes after", 12288, CS - 12288, 'B');
}
/* read(): what chunk_get_worker hands out for a chunk whose own image the members do not have yet: efs_dcache_copy(),
 * else their old bytes with efs_dcache_overlay() over them. */
static void serve(const char *what, int then_small, int spans) {
    fresh(1, 'o', 7);
    static uint8_t whole[CS], got[CS];
    memset(whole, 'A', CS);
    assert(dcache_patch_full(7, 0, whole, CS) == 0);
    cas = 1;
    flush(1);
    landed(600);
    if (then_small) {
        memset(small, 'C', sizeof(small));
        assert(dcache_patch(7, 0, 8192, small, sizeof(small)) == 0);
    }
    cas = 0;
    pulls = 1;
    row_spans = spans; /* the local row is still the old one, with or without a span on it */
    if (efs_dcache_copy(7, 0, 0, got, CS) != 0) {
        memset(got, 'o', CS);
        efs_dcache_overlay(7, 0, got, CS);
    }
    row_spans = 1;
    row_cut = 0;
    memcpy(image, got, CS);
    want_bytes(what, 0, 8192, 'A');
    want_bytes(what, 8192, 4096, then_small ? 'C' : 'A');
    want_bytes(what, 12288, CS - 12288, 'A');
    cas = 1;
    flush(1); /* what the REPORT will carry: read() before it and the stored chunk after it must agree */
    if (memcmp(sent, got, CS)) {
        printf("FAIL %s: read() differs from what is stored\n", what);
        bad = 1;
    }
}
/* A byte of the unreported whole write() is given up and the body is cut there (dcache_cut_at_lost, production). With a
 * delta on the row such an entry is not the chunk: its own recorded ranges below the cut come from the body, everything
 * else from the row. Its zeros past the cut are never read over the row (fsync() has said EIO; K508 is what is stored).
 * K508 gives the cut image own ranges [0, cut): a whole write()'s accepted bytes below the cut are read from the body. */
static void cut_read(uint8_t *got) {
    memset(got, 'r', CS); /* the row's bytes */
    if (efs_dcache_copy(7, 0, 0, got, CS) != 0)
        efs_dcache_overlay(7, 0, got, CS);
}
static void given(void) {
    static uint8_t whole[CS], got[CS];
    memset(whole, 'A', CS);
    for (int then_small = 0; then_small < 2; then_small++) {
        fresh(1, 'o', 7);
        assert(dcache_patch_full(7, 0, whole, CS) == 0);
        struct dcache_ent *e = dcache_find(dcache_slot(7, 0), 7, 0);
        if (then_small) {
            memset(small, 'C', sizeof(small));
            assert(dcache_patch(7, 0, 8192, small, sizeof(small)) == 0);
        }
        lost = CS / 2;
        assert(dcache_cut_at_lost(e, dcache_slot(7, 0)));
        pulls = 1;
        row_spans = 1;
        cut_read(got);
        for (uint32_t k = 0; k < CS; k++) {
            /* K508: the accepted bytes below the lost one are this mount's, the store's from it on */
            uint8_t want = k >= CS / 2 ? 'r' : then_small && k >= 8192 && k < 12288 ? 'C' : 'A';
            if (got[k] != want) {
                printf("FAIL cut whole write%s, delta on the row: byte %u is '%c', want '%c'\n",
                       then_small ? " then small" : "", k, got[k] ? got[k] : '0', want);
                bad = 1;
                break;
            }
        }
        lost = UINT64_MAX; /* settled (fsync() told, a truncate): the zeros may still be in the body */
        cut_read(got);
        if (got[CS - 1] != 'r') {
            printf("FAIL cut, note settled, delta on the row: the cut image is read over it\n");
            bad = 1;
        }
        lost = CS / 2;
        row_spans = 0; /* control, as before: no delta, the cut body is what this mount will store */
        cut_read(got);
        if (got[0] != 'A' || got[CS - 1] != 'r') {
            printf("FAIL control: cut body without a delta\n");
            bad = 1;
        }
        lost = UINT64_MAX;
        row_spans = 1; /* a new whole write() makes the body whole again */
        assert(dcache_patch_full(7, 0, whole, CS) == 0);
        cut_read(got);
        if (memcmp(got, whole, CS)) {
            printf("FAIL whole write after a cut: read() does not serve it over the delta\n");
            bad = 1;
        }
        /* the other two places a whole new body goes in clear the mark */
        struct dcache_init full = { .have_base = 1, .full = 1 };
        uint8_t *body = malloc(CS);
        memcpy(body, whole, CS);
#ifdef DCACHE_HAS_CUT
        e->cut = 1;
        assert(dcache_take(e, 7, 0, body, CS) == 0 && !e->cut);
        e->cut = 1;
        dcache_apply_init(e, &full);
        assert(!e->cut);
#else
        assert(dcache_take(e, 7, 0, body, CS) == 0);
        dcache_apply_init(e, &full);
#endif
    }
}
/* Control: once the whole write() is reported, another mount's delta on its row is not hidden by a cached image. */
static void reported(void) {
    fresh(1, 'o', 7);
    static uint8_t whole[CS], got[CS];
    memset(whole, 'A', CS);
    assert(dcache_patch_full(7, 0, whole, CS) == 0);
    cas = 1;
    flush(1);
    landed(600);
    cas = 0;
    struct dcache_ent *e = dcache_find(dcache_slot(7, 0), 7, 0);
#ifdef DCACHE_HAS_BODY
    e->body_gen = e->object_gen; /* as the PUT's landing labels the body */
#endif
    server_gen = 600;
    pulls = 1;
    /* the REPORT's answer, production function: it frees a committed whole image */
    dcache_note_committed(7, 0, 600, 600, e->object_seq);
    if (e->data || efs_dcache_copy(7, 0, 0, got, CS) == 0) {
        printf("FAIL reported whole write: the body is still there after its REPORT's answer\n");
        bad = 1;
        return;
    }
    /* A clean UNCOND body with a confirmed object, set by hand (no path above leaves one): the clause must not serve it
     * over a delta either. */
    e->data = malloc(CS), e->len = CS, e->have_base = 1, e->base_gen = EFS_CHUNK_BASE_UNCOND;
    memset(e->data, 'A', CS);
#ifdef DCACHE_HAS_BODY
    e->body_gen = e->object_gen;
#endif
    e->committed_object = e->object_gen, e->committed_seq = e->object_seq;
    e->dirty = 0, e->pin_held = 0;
    row_spans = 0;
    assert(efs_dcache_copy(7, 0, 0, got, CS) == 0); /* without the delta the body serves */
    row_spans = 1;
    if (efs_dcache_copy(7, 0, 0, got, CS) == 0 || efs_dcache_overlay(7, 0, got, CS)) {
        printf("FAIL reported whole write, another mount's delta: the cached image still serves\n");
        bad = 1;
    }
    server_gen = 7;
}
/* The upload failed: the flush put the image back as dirty, and read() still serves it over the delta. */
static void put_failed(void) {
    fresh(1, 'o', 7);
    static uint8_t whole[CS], got[CS];
    memset(whole, 'A', CS);
    assert(dcache_patch_full(7, 0, whole, CS) == 0);
    cas = 1;
    put_fail = 1;
    assert(dcache_flush_slot_inner_budgeted(0, 7, 1) != EFS_OK);
    put_fail = 0;
    cas = 0;
    pulls = 1;
    row_spans = 1;
    memset(got, 'r', CS);
    if (efs_dcache_copy(7, 0, 0, got, CS) != 0 && !efs_dcache_overlay(7, 0, got, CS))
        got[0] = 'r';
    if (got[0] != 'A') {
        printf("FAIL control: upload failed: read() does not serve this mount's pending image\n");
        bad = 1;
    }
}
/* Which bytes read() gives for a whole write() beside another mount's span on the row ('r': the row's). "Still on its way"
 * is: dirty, an upload newer than everything published or given up (committed_seq), or an object not yet reported. */
static struct dcache_ent *whole_write(uint8_t v) {
    static uint8_t w[CS];
    memset(w, v, CS);
    assert(dcache_patch_full(7, 0, w, CS) == 0);
    return dcache_find(dcache_slot(7, 0), 7, 0);
}
/* a PUT of the dirty image goes out and stays out (production: dcache_steal_dirty_budgeted) */
static void put_out(void) {
    uint8_t *copy;
    uint32_t len, end, off, n;
    uint64_t bg, seq;
    struct efs_chunk_entry obs;
    int have = 0;
    cas = 1;
    assert(dcache_steal_dirty_budgeted(7, 0, &copy, &len, &bg, &seq, &end, &off, &n, &obs, &have) == 1);
    cas = 0;
    free(copy);
}
static void answers(const char *what, uint32_t at, uint8_t want) {
    static uint8_t got[CS];
    pulls = 1;
    memset(got, 'r', CS);
    if (efs_dcache_copy(7, 0, 0, got, CS) != 0)
        efs_dcache_overlay(7, 0, got, CS);
    if (got[at] != want) {
        printf("FAIL %s: byte %u is '%c', want '%c'\n", what, at, got[at] ? got[at] : '0', want);
        bad = 1;
    }
}
/* 'A' written, its PUT landed (object 600), no REPORT answer */
static struct dcache_ent *uploaded(void) {
    fresh(1, 'o', 7);
    whole_write('A');
    cas = 1;
    flush(1);
    cas = 0;
    landed(600);
    row_spans = 1;
    return dcache_find(dcache_slot(7, 0), 7, 0);
}
static void give_up(struct dcache_ent *e, uint64_t seq, int past_published) {
    noted = past_published; /* 1: the write() reached past the published size, the entry stays for the settle */
    assert(dcache_identity_abandon(7, 0, 600, seq ? seq : e->object_seq) == past_published); /* production */
}
static void free_body_during_put(void) {
    struct dcache_ent *e = dcache_find(dcache_slot(7, 0), 7, 0);
    free(e->data);
    e->data = NULL, e->len = 0, e->have_base = 0, e->dirty = 0;
    lost = CS / 2;
}
static void done(void) {
    struct dcache_ent *e = dcache_find(dcache_slot(7, 0), 7, 0);
    e->snapshots = 0, e->stalled = 0, e->given_up_seq = 0, e->taken_back = 0;
    lost = UINT64_MAX;
}
/* 'A' with a first PUT still out, a second PUT acknowledged (object 600), and the STALE replay of its REPORT whose own
 * PUT fails (production): nothing newer than the second image exists anywhere. */
/* A partial write() accepted while the replay's own PUT is out. */
static void write_during_replay(void) {
    static uint8_t small[4096];
    memset(small, 'S', sizeof(small));
    assert(dcache_patch(7, 0, 8192, small, sizeof(small)) == 0);
}
static uint64_t number_before;
static struct dcache_ent *failed_replay(int at_fetch) {
    fresh(1, 'o', 7);
    whole_write('A');
    row_spans = 1;
    put_out();
    whole_write('A');
    cas = 1;
    flush(1);
    landed(600);
    pulls = 1;
    number_before = dcache_find(dcache_slot(7, 0), 7, 0)->snap_seq;
    if (at_fetch == 2)
        during_put = write_during_replay;
    if (at_fetch == 1)
        fetch_fail = 1;
    else
        put_fail = 1;
    assert(dcache_replay_stale_ex_budgeted(7, 0, 0) != EFS_OK);
    cas = 0, put_fail = 0, fetch_fail = 0, server_gen = 7;
    return dcache_find(dcache_slot(7, 0), 7, 0);
}
/* K512, open, red: run by hand with the argument k512. A newer PUT finishes while the replay holds its number, is
 * thrown away as carried by that replay (dcache_snapshot_superseded(), production; what follows it is modelled), and
 * the replay fails. With an older PUT still out, giving up the older identity then notes no lost byte.
 * The state is reached: neither flush site waits for an earlier PUT or for a REPORT's answer (K501's rule of one
 * unanswered object per part is not built, K527). */
static void newer_put_finishes(void) {
    struct dcache_ent *e = dcache_find(dcache_slot(7, 0), 7, 0);
    assert(dcache_snapshot_superseded(7, 0, number_before));
    e->snapshots--;
    fetch_fail = 1;
}
static int k512(void) {
    fresh(1, 'o', 7);
    row_spans = 1;
    whole_write('A');
    cas = 1;
    flush(1);
    landed(600);
    struct dcache_ent *e = dcache_find(dcache_slot(7, 0), 7, 0);
    whole_write('B');
    put_out(); /* the older PUT */
    uint64_t older = e->snap_seq;
    whole_write('C');
    put_out(); /* the newer one */
    assert(e->snapshots == 2 && !e->dirty && e->object_gen == 600 && e->committed_object != 600);
    number_before = e->snap_seq;
    pulls = 1;
    during_fetch = newer_put_finishes;
    assert(dcache_replay_stale_ex_budgeted(7, 0, 0) != EFS_OK);
    fetch_fail = 0, cas = 0;
    /* the number is C's again, so the older PUT, ending well, is thrown away too */
    assert(e->snapshots == 1 && dcache_snapshot_superseded(7, 0, older));
    notes = 0, noted = 1;
    (void)dcache_identity_abandon(7, 0, 600, e->object_seq);
    if (notes != 1) {
        printf("FAIL K512: the newer PUT's bytes are recorded nowhere, and no lost byte is noted\n");
        return 1;
    }
    return 0;
}
static void given_up(void) {
    struct dcache_ent *e = uploaded();
    give_up(e, 0, 1);
    answers("given up past the published size", 0, 'r');
    done();
    /* a PUT in flight, nothing dirty: after the given-up mark, and between the give-up and the mark (noted 1 is both
     * that window and the give-up past the published size) */
    e = uploaded();
    e->snapshots = 1;
    give_up(e, 0, 0);
    answers("given up, a PUT out, after the mark", 0, 'r');
    done();
    e = uploaded();
    e->snapshots = 1;
    give_up(e, 0, 1);
    answers("given up, a PUT out, before the mark", 0, 'r');
    done();
    e = uploaded();
    e->stalled = 1;
    answers("control: publish stalled, body kept and retried", 0, 'A');
    give_up(e, 0, 1);
    answers("stalled, then given up", 0, 'r');
    done();
    fresh(1, 'o', 7);
    whole_write('A');
    row_spans = 1;
    put_out();
    answers("control: first PUT still out", 0, 'A');
    done();
    /* the given-up image's PUT is out; the program writes the chunk again and that is uploaded too */
    e = uploaded();
    e->snapshots = 1;
    give_up(e, 0, 0);
    whole_write('N');
    put_out();
    assert(e->snapshots == 2 && !e->dirty);
    answers("written again after the give-up, both PUTs out", 0, 'N');
    done();
    /* the newer PUT is already out when the older object is given up */
    e = uploaded();
    uint64_t old = e->object_seq;
    whole_write('N');
    put_out();
    give_up(e, old, 0);
    answers("newer PUT out at the give-up", 0, 'N');
    done();
    /* the given-up object was never recorded on the entry: abandon leaves committed_* alone; the newer PUT's bytes are
     * this mount's and pending */
    fresh(1, 'o', 7);
    whole_write('A');
    row_spans = 1;
    put_out();
    e = whole_write('N');
    put_out();
    noted = 1;
    assert(dcache_identity_abandon(7, 0, 600, e->snap_seq - 1) == 0 || e->object_gen != 600);
    answers("given-up object never recorded, newer PUT out", 0, 'N');
    done();
    /* K236 take-back marked, then a write() (the caller refuses one while pending; here: dirty bytes are still read) */
    e = uploaded();
    e->snapshots = 1, e->taken_back = 1;
    whole_write('N');
    answers("taken back, then written again", 0, 'N');
    done();
    /* K236 take-back marked while the first PUT is out: its bytes are of a failed write() */
    fresh(1, 'o', 7);
    e = whole_write('A');
    row_spans = 1;
    put_out();
    e->taken_back = 1;
    answers("taken back, first PUT still out", 0, 'r');
    done();
    for (int at_fetch = 0; at_fetch < 2; at_fetch++) {
        e = failed_replay(at_fetch);
        answers("replay failed, not given up: still on its way", 0, 'A');
        give_up(e, 0, 0);
        answers("replay failed, then given up, an older PUT out", 0, 'r');
        done();
        /* the give-up itself: no newer bytes will publish the chunk, so its lost byte is noted */
        e = failed_replay(at_fetch);
        notes = 0, noted = 1;
        (void)dcache_identity_abandon(7, 0, 600, e->object_seq);
        if (notes != 1) {
            printf("FAIL K511: replay failed, then given up, an older PUT out: no lost byte noted\n");
            bad = 1;
        }
        done();
    }
    /* the replay fails after a write() to the part: nothing was sent under its number, so the number goes back. The
     * write()'s bytes are pending and will publish the chunk, so giving up the older object notes nothing. */
    e = failed_replay(2);
    if (e->snap_seq != number_before || !e->dirty) {
        printf("FAIL replay failed after a write(): its number was not put back\n");
        bad = 1;
    }
    notes = 0, noted = 1;
    (void)dcache_identity_abandon(7, 0, 600, e->object_seq);
    if (notes) {
        printf("FAIL replay failed after a write(): a lost byte noted with that write() pending\n");
        bad = 1;
    }
    done();
    /* control: the same without the replay */
    fresh(1, 'o', 7);
    whole_write('A');
    put_out();
    whole_write('A');
    cas = 1;
    flush(1);
    landed(600);
    cas = 0;
    e = dcache_find(dcache_slot(7, 0), 7, 0);
    notes = 0, noted = 1;
    (void)dcache_identity_abandon(7, 0, 600, e->object_seq);
    if (notes != 1) {
        printf("FAIL control: given up with an older PUT out, no replay: no lost byte noted\n");
        bad = 1;
    }
    done();
    /* a given-up image over a row without spans: as the base */
    e = uploaded();
    give_up(e, 0, 1);
    row_spans = 0;
    answers("given up, row without spans", 0, 'A');
    done();
    /* the lost byte is noted and no flush has cut the image yet */
    fresh(1, 'o', 7);
    whole_write('A');
    row_spans = 1;
    lost = CS / 2;
    answers("lost byte noted, image not cut yet", CS / 2, 'r');
    lost = 0;
    answers("whole chunk past the lost byte", 0, 'r');
    done();
    /* a failed whole PUT puts its uncut copy back into an entry without a body */
    fresh(1, 'o', 7);
    whole_write('A');
    row_spans = 1;
    cas = 1, put_fail = 1, during_put = free_body_during_put;
    assert(dcache_flush_slot_inner_budgeted(0, 7, 1) != EFS_OK);
    cas = 0, put_fail = 0;
    e = dcache_find(dcache_slot(7, 0), 7, 0);
    assert(e->data && e->dirty);
    answers("failed PUT's uncut copy put back", CS / 2, 'r');
    done();
}
int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "k512"))
        return k512();
    if (argc > 1 && !strcmp(argv[1], "given-up")) {
        given_up();
        return bad;
    }
    if (argc > 1 && !strcmp(argv[1], "serve")) {
        reported();
        put_failed();
        serve("whole write, old row without spans", 0, 0);
        serve("whole then small write, old row without spans", 1, 0);
        serve("whole write, old row with a span", 0, 1);
        serve("whole then small write, old row with a span", 1, 1);
        row_cut = 1; /* the row another mount's (or an earlier own) ftruncate() left: one part, shorter than the chunk */
        serve("whole write, row cut short", 0, 0);
        row_cut = 1;
        serve("whole then small write, row cut short", 1, 0);
        given();
        return bad;
    }
    int pieces = argc > 1 && !strcmp(argv[1], "pieces");
    cas = 1; /* the harness's recording PUT */
    for (int k = 0; k < 8 && !pieces; k++)
        arm_a(k & 1, k >> 1 & 1, k >> 2 & 1);
    if (!pieces)
        arm_a_during_put();
    for (int k = 0; k < 4 && !pieces; k++)
        arm_c(k & 1, k >> 1);
    for (int slot = 0; slot < 2 && !pieces; slot++) {
        fresh(1, 'B', 7);
        app_write(0, 4096, 'A');
        flush(slot);
        landed(100);
        app_write(8192, 4096, 'C');
        flush(slot);
        want_bytes("partial, A after an old base", 0, 4096, 'A');
        want_bytes("partial, B", 8192, 4096, 'C');
        want_bytes("partial, old bytes elsewhere", 4096, 4096, 'B');
        want_bytes("partial, old bytes elsewhere", 12288, CS - 12288, 'B');
        /* an older object's verdict leaves the ranges: the newest one is not confirmed */
        uint64_t first_seq = ent->object_seq;
        landed(101);
        assert(!dcache_note_committed(7, 0, 100, 100, first_seq - 1) && held(ent, 0) && held(ent, 8192));
        /* the newest object's REPORT: the members have A now, and what they answer is what counts */
        assert(dcache_note_committed(7, 0, 101, 101, ent->object_seq));
        assert(!held(ent, 0) && !held(ent, 8192));
        if (!ent->data)
            ent->data = malloc(CS);
        ent->len = CS;
        ent->have_base = 1;
        memset(ent->data, 'B', CS);
        memset(ent->data, 'A', 4096);
        app_write(20000, 100, 'D');
        fetch_fill = 'N'; /* the members' bytes since: not what the body holds */
        flush(slot);
        want_bytes("partial, after the REPORT A comes from the members", 0, 4096, 'N');
        want_bytes("partial, after the REPORT, D", 20000, 100, 'D');
        fetch_fill = 'B';

        fresh(1, 'A', EFS_CHUNK_BASE_UNCOND); /* a whole-chunk write(): dcache_take / dcache_patch_full */
        ent->dirty = 1;
        ent->wend = CS;
        flush(slot);
        landed(200);
        app_write(8192, 4096, 'C');
        flush(slot);
        assert(reads == 0 && image_bg == EFS_CHUNK_BASE_UNCOND);
        want_bytes("whole, A", 0, 8192, 'A');
        want_bytes("whole, B", 8192, 4096, 'C');
        want_bytes("whole, A", 12288, CS - 12288, 'A');
    }
    for (int slot = 0; slot < 2 && pieces; slot++) {
        fresh(0, 0, 7);
        for (uint32_t k = 0; k < 40; k++)
            app_write(100 + k * 3200, 100, 'P');
        flush(slot);
        want_bytes("40 pieces, the gap after the first", 200, 3000, 'B');
        want_bytes("40 pieces, the tail", 40 * 3200, CS - 40 * 3200, 'B');
        want_bytes("40 pieces, the first piece", 100, 100, 'P');
    }
    free(g_dcache.e[0].data);
    return bad;
}
'''


GIVE_UP_STUBS = r'''
static pthread_mutex_t g_unit_mu = PTHREAD_MUTEX_INITIALIZER;
static int noted, notes;
int efs_client_lost_note(efs_ino_t i, uint64_t at, uint64_t end) { (void)i; (void)at; (void)end; notes++; return noted; }
static int unit_kill(efs_ino_t i, uint32_t c, uint64_t *at, uint64_t *end) { (void)i; (void)c; (void)at; (void)end; return 0; }
static void wb_error_given_up(efs_ino_t i) { (void)i; }
static void putid_drop_snapshot(efs_ino_t i, uint32_t c, uint64_t g, uint64_t q) { (void)i; (void)c; (void)g; (void)q; assert(0); }
static void dcache_drop_locked(efs_ino_t i, uint32_t c, int k) { (void)i; (void)c; (void)k; assert(0); }
static void dcache_forget_images(efs_ino_t i, uint32_t c) { (void)i; (void)c; assert(0); }
static void efs_client_map_opened(efs_ino_t i) { (void)i; assert(0); }
'''

base_program = ns['program']


def program(source):
    text = base_program(source)
    text = text[:text.index('/* The members\' check of a REPORT')]
    for old, new in (('static void dcache_given_up_drop(efs_ino_t i, uint32_t c, uint64_t g, uint64_t q) { (void)i; (void)c; (void)g; (void)q; assert(0); }',
                      'static void dcache_given_up_drop(efs_ino_t ino, uint32_t ci, uint64_t gen, uint64_t seq);'),
                     ('static void dcache_pin_add(struct dcache_ent *e) { (void)e; }', 'static void dcache_pin_add(struct dcache_ent *e) { e->pin_held = 1; }'),
                     ('static void dcache_pin_release(struct dcache_ent *e) { (void)e; }',
                      'static void dcache_pin_release(struct dcache_ent *e) { if (!e->stalled && !e->snapshots) e->pin_held = 0; }'),
                     ("reads++; memset(b, 'B', n)", 'reads++; if (during_fetch) { void (*f)(void) = during_fetch; during_fetch = 0; f(); } if (fetch_fail) return EFS_ERR_NET; memset(b, fetch_fill, n)'),
                     ('if (cas) { assert(!off && !len); sent_bg', 'if (cas) { sent_off = off; sent_len = len; sent_bg'),
                     ('memcpy(sent, p, CS); return EFS_OK; }',
                      'memcpy(sent, p, CS); if (during_put) { void (*f)(void) = during_put; during_put = 0; f(); } if (put_fail) return EFS_ERR_NET; return EFS_OK; }'),
                     ('static void dcache_install_image(struct dcache_ent *e, uint8_t *b, uint32_t n, uint64_t q) { (void)q; memcpy(e->data, b, n); }',
                      'static void dcache_install_image(struct dcache_ent *e, uint8_t *b, uint32_t n, uint64_t q);'),
                     ('static uint64_t dcache_seq_next(struct dcache_ent *e) { return ++e->snap_seq; }\nstatic uint64_t dcache_seq_now(void) { return 1; }',
                      'static uint64_t g_seq;\nstatic uint64_t dcache_seq_next(struct dcache_ent *e) { return e->snap_seq = ++g_seq; }\nstatic uint64_t dcache_seq_now(void) { return g_seq; }'),
                     ('o->deltas[0].generation = 8;', 'o->ndelta = (uint16_t)row_spans; o->deltas[0].generation = 8; '
                      'if (row_cut) { o->read_view.count = 1; o->read_view.parts[0].len = CS / 2; o->read_view.chunk_size = CS; }'),
                     ('static uint64_t server_gen = 7;', 'static uint64_t server_gen = 7;\nstatic int row_spans = 1, row_cut;'),
                     ('static uint8_t sent[CS];', "static uint8_t sent[CS];\nstatic uint8_t fetch_fill = 'B';\nstatic uint32_t sent_off, sent_len;\nstatic void (*during_put)(void);\nstatic int put_fail, fetch_fail;\nstatic void (*during_fetch)(void);")):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    if 'unsigned char cut;' in source:
        text = '#define DCACHE_HAS_CUT\n' + text
    if ' body_gen;' in source:
        text = '#define DCACHE_HAS_BODY\n' + text
    lost_stub = 'int efs_client_lost_note(efs_ino_t i, uint64_t a, uint64_t e) { (void)i; (void)a; (void)e; return ++k508_noted; }'
    assert text.count(lost_stub) == 1
    text = text.replace(lost_stub, 'int efs_client_lost_note(efs_ino_t i, uint64_t a, uint64_t e);') # K508's, in the K274 harness: GIVE_UP_STUBS has this file's
    a = source.index('struct dcache_init {')
    slices = 'static void efs_client_row_committed(efs_ino_t i, uint32_t c) { (void)i; (void)c; }\n'
    slices += source[a:source.index('\n};', a) + 3] + '\n' + ''.join(fn(source, n) + '\n' for n in (
        'dcache_add_range', 'dcache_body_to_rdcache', 'dcache_note_committed', 'dcache_lazy_open', 'dcache_lazy_takes',
        'dcache_lazy_settle', 'dcache_patch_full', 'dcache_patch', 'dcache_take', 'dcache_apply_init', 'dcache_install_image', 'dcache_keep_on_drop', 'dcache_merge_owned'))
    def ext(n):
        m = re.search(r'^(?:static )?[a-z0-9_ ]*\b' + n + r'\([^;]+?\)\n\{', source, re.M)
        assert m, n
        return source[m.start():source.index('\n}', m.end()) + 2] + '\n'
    slices += ext('export_chunk_gen_of') if 'export_chunk_gen_of(' in source else ''
    slices += 'static uint64_t put_win_mark(void) { return 0; }\n' if 'dcache_look(' in source else ''
    slices += ''.join(ext(n) for n in ('dcache_range_covered', 'dcache_unpublished', 'dcache_snapshot_superseded',
                                       'dcache_image_current') + (('dcache_look',) if 'dcache_look(' in source else ()) +
                      ('efs_dcache_copy', 'efs_dcache_overlay'))
    slices += GIVE_UP_STUBS + ext('dcache_given_up_drop') + ext('dcache_identity_abandon')
    stub = ('static void dcache_account_extra(efs_ino_t i, uint32_t c) { (void)i; (void)c; }\n'
            'static int dcache_store_owned_locked(efs_ino_t i, uint32_t c, uint8_t *b, uint32_t n, const void *in)\n'
            '{ (void)i; (void)c; (void)b; (void)n; (void)in; assert(0); return -1; } /* the entry is always kept here */\n')
    at = slices.index('static int dcache_merge_owned')
    return text + CASES.replace('@SLICES@', slices[:at] + stub + slices[at:])


ns['program'] = program
FORGET = 'e->nrange = 0' if 'dcache_run(' not in write else 'own_zap(e)'
MUTANT = ('            dcache_install_image(e, copy, len, seq);\n',
          '            ' + FORGET + '; /* mutant: the own bytes are forgotten when the PUT lands */\n'
          '            dcache_install_image(e, copy, len, seq);\n')

with tempfile.TemporaryDirectory(prefix='efs-k485-') as d:
    if sys.argv[1:] == ['k512']: # open defect, red: not part of the default run
        assert ns['run'](write, Path(d), 'test', quiet=True) == 0
        sys.exit(subprocess.run([str(Path(d) / 'test'), 'k512'], timeout=60).returncode)
    exe = str(Path(d) / 'test')
    status = ns['run'](write, Path(d), 'test')
    assert status == 0, 'K485 unreported base: FAIL'
    assert write.count(MUTANT[0]) == 1
    assert ns['run'](write.replace(*MUTANT), Path(d), 'mutant', quiet=True), 'mutant not caught: nrange cleared on landing'
    AFTER_PUT = ('            if (e->base_gen != EFS_CHUNK_BASE_UNCOND)\n                e->base_gen = slot_bg;\n',
                 '            e->base_gen = slot_bg; /* mutant */\n')
    assert write.count(AFTER_PUT[0]) == 1
    assert ns['run'](write.replace(*AFTER_PUT), Path(d), 'mutant2', quiet=True), 'mutant not caught: UNCOND reset after the PUT'
    OVERLAY = ('                    memcpy(chunk + e->roff[i], e->data + e->roff[i], e->rlen[i]);\n', '                    ;\n')
    if write.count(OVERLAY[0]) == 1: # K474 has its own overlay
        assert ns['run'](write.replace(*OVERLAY), Path(d), 'mutant3', quiet=True), 'mutant not caught: lazy piece lost'
    pieces = subprocess.run([exe, 'pieces'], capture_output=True, text=True, timeout=60)
    served = subprocess.run([exe, 'serve'], capture_output=True, text=True, timeout=60)
    given_up = subprocess.run([exe, 'given-up'], capture_output=True, text=True, timeout=60)
print('K485 unreported base PASS: A and B kept over an old base at both flush sites; mutant red')
print('K474 40 pieces on a body without a base: %s' % ('PASS' if pieces.returncode == 0 else
                                                      'FAIL (rc=%d)\n%s%s' % (pieces.returncode, pieces.stdout, pieces.stderr[-600:])))
print('K485 read() of an unreported whole write: %s' % ('PASS' if served.returncode == 0 else
                                                        'FAIL (rc=%d)\n%s%s' % (served.returncode, served.stdout,
                                                                                served.stderr[-600:])))
print('K485 given-up image and another mount\'s span: %s' % ('PASS' if given_up.returncode == 0 else
      'FAIL (rc=%d)\n%s%s' % (given_up.returncode, given_up.stdout, given_up.stderr[-600:])))
sys.exit(pieces.returncode != 0 or served.returncode != 0 or given_up.returncode != 0)
