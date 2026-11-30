"""K209 probe: tests/test_pub_stage.c with its main replaced by the suspected apply order. gen_probe.py TREE OUT"""
import sys
from pathlib import Path
src = (Path(sys.argv[1]) / 'tests/test_pub_stage.c').read_text()
src = src[:src.rindex('int main(')]
src += r'''
/* order: 0 no repeat; 1 repeat PREPARE between RESOLVE and RETIRE; 2 repeat before RESOLVE;
 * 3 repeat (stages and mark) after RETIRE; 4 repeated stages only after RETIRE (mark entry not applied yet) */
static void k209(int order)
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
    CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK && prep_chunk(&f, &t, &parts, &p1) == EFS_OK &&
          prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK, "first attempt prepares");
    CHECK(efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_COMMIT) == EFS_OK, "decide commit");
    if (order == 2)
        CHECK(prep_chunk(&f, &t, &parts, &p0) == EFS_OK, "repeat before resolve");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_COMMIT) == EFS_OK &&
          efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_COMMIT) == EFS_OK, "first resolve");
    CHECK(gen_of(&f, 0) == G(0, 0xA1) && gen_of(&f, 1) == G(1, 0xB1), "published");
    int r0 = -999, r1 = -999, rp = -999;
    if (order == 1) {
        r0 = prep_chunk(&f, &t, &parts, &p0);
        r1 = prep_chunk(&f, &t, &parts, &p1);
        rp = prep_pin(&f, &t, &parts, f.row.content_epoch);
    }
    CHECK(efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 1000) == EFS_OK, "retire");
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
    int left = efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 0, NULL, NULL);
    int left1 = efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 1, NULL, NULL);
    int read = efs_meta_pub_stage_visible(f.kv, f.ino, f.row.generation, 0, coord_fn, &cc, NULL);
    f.row = row;
    next = pub_of(&f, 0, 0xA1, 0xA2);
    int wr = prep_chunk(&f, &t2, &parts2, &next);
    printf("order %d: repeat prepare %d/%d mark %d, stage before shrink %d, shrink %d, decide again %d, "
           "resolve %d why %d then %d, row epoch %llu, lane fence %d, lane resolve %d, stage left ci0 %d ci1 %d, "
           "ci0 published %d, read %d, next writer %d\n", order, r0, r1, rp, stage, sh, again, res, why, res2,
           (unsigned long long)row.content_epoch, sweep, lane, left, left1, gen_of(&f, 0) == G(0, 0xA1), read, wr);
    efs_kv_mem_free(f.kv);
}

int main(void)
{
    for (int order = 0; order <= 4; order++)
        k209(order);
    if (failures) {
        fprintf(stderr, "%d setup checks failed\n", failures);
        return 1;
    }
    return 0;
}
'''
Path(sys.argv[2]).write_text(src)
