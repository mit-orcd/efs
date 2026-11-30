"""K209 probe: tests/test_pub_stage.c with its main replaced by the suspected apply order. apply_probe.py TREE OUT

The `aborted` lines are the order after an ABORT (see `aborted`). Record 0 is in the inode's group, record 1 on a lane in the other group; each order runs with record 1 as a full
chunk image and again as a span."""
import sys
from pathlib import Path
src = (Path(sys.argv[1]) / 'tests/test_pub_stage.c').read_text()
src = src[:src.rindex('int main(')]
src += r'''
static void tickets(const struct fixture *f, int order, const struct efs_meta_pub *a, const struct efs_meta_pub *b)
{
    struct efs_put_ticket ta, tb;
    uint32_t sa = 0, sb = 0;
    CHECK(efs_put_ticket_from_pub(a, &ta) == EFS_OK && efs_put_ticket_state(f->kv, &ta, &sa) == EFS_OK &&
          efs_put_ticket_from_pub(b, &tb) == EFS_OK && efs_put_ticket_state(f->kv, &tb, &sb) == EFS_OK, "tickets");
    printf("order %d: ticket states before the repeat %u %u (published %u)\n", order, sa, sb,
           EFS_PUT_TICKET_PUBLISHED);
}

/* order: 0 no repeat; 1 repeat PREPARE between RESOLVE and RETIRE; 2 repeat before RESOLVE;
 * 3 repeat (stages and mark) after RETIRE; 4 repeated stages only after RETIRE (mark entry not applied yet) */
static void k209(int order, int span)
{
    struct fixture f;
    struct efs_txid t, t2;
    struct efs_txn_parts parts, parts2;
    struct efs_meta_pub p0, p1, next;
    struct coord_ctx cc;
    setup(&f);
    cc.kv = f.kv;
    cc.fail = 0;
    mint(&t, 1);
    mint(&t2, 2);
    parts = parts_for(&f, &t);
    parts2 = parts_for(&f, &t2);
    p0 = pub_of(&f, 0, 0xA0, 0xA1);
    p1 = pub_of(&f, 1, 0xB0, 0xB1);
    if (span) {
        p1.delta_off = 7;
        p1.delta_len = 9;
        struct efs_put_ticket tk; /* pub_of admitted the full-image ticket: a span needs its own */
        p1.put_id.seq = 0xE1;
        p1.publication_id = p1.put_id;
        p1.candidate_gen = G(1, 0xE1); /* an object's name carries its sequence */
        CHECK(efs_put_ticket_from_pub(&p1, &tk) == EFS_OK && efs_put_ticket_admit(f.kv, &tk) == EFS_OK, "span ticket");
    }
    CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK && prep_chunk(&f, &t, &parts, &p1) == EFS_OK &&
          prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK, "first attempt prepares");
    CHECK(efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT) == EFS_OK, "decide commit");
    if (order == 2)
        CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK, "repeat before resolve");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK, "first resolve");
    CHECK(gen_of(&f, 0) == G(0, 0xA1) && gen_of(&f, 1) == G(1, span ? 0xB0 : 0xB1), "published");
    int r0 = -999, r1 = -999, rp = -999;
    if (order == 1)
        tickets(&f, order, &p0, &p1);
    if (order == 1) {
        r0 = prep_chunk(&f, &t, &parts, &p0);
        r1 = prep_chunk(&f, &t, &parts, &p1);
        rp = prep_pin(&f, &t, &parts, f.row.content_epoch);
    }
    CHECK(efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 1000) == EFS_OK, "retire");
    if (order == 4)
        tickets(&f, order, &p0, &p1);
    if (order >= 3) {
        r0 = prep_chunk(&f, &t, &parts, &p0);
        r1 = prep_chunk(&f, &t, &parts, &p1);
        if (order == 3)
            rp = prep_pin(&f, &t, &parts, f.row.content_epoch);
    }
    int stage = efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 0, NULL, NULL);
    int sh = shrink(&f);
    int again = efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT);
    int res = efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT);
    int why = efs_meta_apply_publish_stale_why();
    int res2 = efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT);
    struct efs_meta_row row;
    CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &row) == EFS_OK, "row");
    int sweep = -999;
    if (order && sh == EFS_OK)
        sweep = efs_meta_apply_epoch_fence(f.kv, f.ino);
    int lane = efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT);
    int lanewhy = efs_meta_apply_publish_stale_why();
    int left = efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 0, NULL, NULL);
    int left1 = efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 1, NULL, NULL);
    int read = efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 0, coord_fn, &cc, NULL);
    int read1 = efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 1, coord_fn, &cc, NULL);
    f.row = row;
    next = pub_of(&f, 0, 0xA1, 0xA2);
    int wr = prep_chunk(&f, &t2, &parts2, &next);
    printf("order %d %s: repeat prepare %d/%d mark %d, stage before shrink %d, shrink %d, decide again %d, "
           "resolve %d why %d then %d, row epoch %llu, lane fence %d, lane resolve %d why %d, stage left ci0 %d ci1 %d, "
           "ci0 published %d, read ci0 %d ci1 %d, next writer %d\n", order, span ? "span" : "full", r0, r1, rp, stage, sh, again, res, why, res2,
           (unsigned long long)row.content_epoch, sweep, lane, lanewhy, left, left1, gen_of(&f, 0) == G(0, 0xA1), read,
           read1, wr);
    efs_kv_mem_free(f.kv);
}

/* The order of K171's rerun logs (a re-PREPARE after an ABORT): ABORT decided and resolved, the stages and mark
 * applied again, the first round's inode-shard RESOLVE, a COMMIT DECIDE (refused), a TXN_RETIRE, then a shrink
 * before the ABORT's second round of RESOLVEs. */
static void aborted(int span)
{
    struct fixture f;
    struct efs_txid t, t2;
    struct efs_txn_parts parts, parts2;
    struct efs_meta_pub p0, p1, next;
    struct coord_ctx cc;
    setup(&f);
    cc.kv = f.kv;
    cc.fail = 0;
    mint(&t, 1);
    mint(&t2, 2);
    parts = parts_for(&f, &t);
    parts2 = parts_for(&f, &t2);
    p0 = pub_of(&f, 0, 0xA0, 0xA1);
    p1 = pub_of(&f, 1, 0xB0, 0xB1);
    if (span) {
        struct efs_put_ticket tk;
        p1.delta_off = 7;
        p1.delta_len = 9;
        p1.put_id.seq = 0xE1;
        p1.publication_id = p1.put_id;
        p1.candidate_gen = G(1, 0xE1);
        CHECK(efs_put_ticket_from_pub(&p1, &tk) == EFS_OK && efs_put_ticket_admit(f.kv, &tk) == EFS_OK, "span ticket");
    }
    CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK && prep_chunk(&f, &t, &parts, &p1) == EFS_OK &&
          prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK &&
          efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_ABORT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_ABORT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_ABORT) == EFS_OK, "first round aborts");
    int r0 = prep_chunk(&f, &t, &parts, &p0), r1 = prep_chunk(&f, &t, &parts, &p1);
    int rp = prep_pin(&f, &t, &parts, f.row.content_epoch);
    int late = efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_ABORT);
    int commit = efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT);
    int retire = efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 1000);
    int sh = shrink(&f);
    int stood = efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 1, NULL, NULL);
    int mid = efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 1, coord_fn, &cc, NULL);
    int again = efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_ABORT);
    int a0 = efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_ABORT);
    int a1 = efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_ABORT);
    int left0 = efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 0, NULL, NULL);
    int left1 = efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 1, NULL, NULL);
    int read0 = efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 0, coord_fn, &cc, NULL);
    int read1 = efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 1, coord_fn, &cc, NULL);
    CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK, "row");
    next = pub_of(&f, 0, 0xA0, 0xA2);
    int wr = prep_chunk(&f, &t2, &parts2, &next);
    printf("aborted %s: re-prepare %d/%d mark %d, late resolve %d, commit decide %d, retire %d, shrink %d, stage ci1 "
           "after shrink %d, read ci1 then %d, abort decide %d, abort resolves %d %d, stage left ci0 %d ci1 %d, mappings "
           "old %d, read ci0 %d ci1 %d, next writer %d\n", span ? "span" : "full", r0, r1, rp, late, commit, retire, sh,
           stood, mid, again, a0, a1, left0, left1, gen_of(&f, 0) == G(0, 0xA0) && gen_of(&f, 1) == G(1, 0xB0), read0,
           read1, wr);
    efs_kv_mem_free(f.kv);
}

int main(void)
{
    for (int span = 0; span <= 1; span++)
        aborted(span);
    for (int order = 0; order <= 4; order++)
        for (int span = 0; span <= 1; span++)
            k209(order, span);
    if (failures) {
        fprintf(stderr, "%d setup checks failed\n", failures);
        return 1;
    }
    return 0;
}
'''
Path(sys.argv[2]).write_text(src)
