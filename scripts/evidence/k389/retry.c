/* Keep the pinned fixture and its normal entry point intact. */
#define main pub_stage_suite
#include "tests/test_pub_stage.c"
#undef main

/* Direct memory KV. Keep the fixture tickets fixed across an ABORT and a fresh transaction. */
static int republications;
static void k389_retry(int staged, int conflict, int newer)
{
    struct fixture f;
    struct efs_txid t, late, blockers[2];
    struct efs_meta_pub p[2];
    setup(&f);
    p[0] = pub_of(&f, 0, 0xA0, 0xC1);
    p[1] = pub_of(&f, 1, 0xB0, 0xD1);
    mint(&t, 80);
    struct efs_txn_parts parts = parts_for(&f, &t);
    for (int i = 0; i < 2; ++i) {
        p[i].report_seq = 7;
        if (conflict) {
            mint(&blockers[i], 90 + i);
            struct efs_txn_parts bp = parts_for(&f, &blockers[i]);
            struct efs_meta_pub other = pub_of(&f, i, i ? 0xB0 : 0xA0, 0xE1 + i);
            other.report_seq = 6;
            CHECK(prep_chunk(&f, &blockers[i], &bp, &other) == EFS_OK, "blocker");
            CHECK(prep_chunk(&f, &t, &parts, &p[i]) == EFS_ERR_BUSY, "conflicting prepare");
        } else if (i < staged) {
            CHECK(prep_chunk(&f, &t, &parts, &p[i]) == EFS_OK, "initial stage");
        }
    }
    CHECK(prep_pin(&f, &t, &parts, f.row.content_epoch) == EFS_OK, "original pin");
    CHECK(efs_meta_pub_pin_held(f.kv, f.ino, f.row.generation, &t) == 1, "original owner");
    CHECK(efs_txn_decide_parts(f.kv, f.ish, &t, &parts, EFS_TXN_ABORT) == EFS_OK, "abort");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_ABORT) == EFS_OK, "abort group 0");
    CHECK(efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_ABORT) == EFS_OK, "abort group 2");
    CHECK(efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 1000) == EFS_OK, "retire");
    CHECK(efs_meta_pub_pinned(f.kv, f.ino, f.row.generation) == EFS_OK, "pin cleared");
    if (conflict) {
        for (int i = 0; i < 2; ++i)
            CHECK(efs_txn_drop(f.kv, &blockers[i], i ? f.lsh1 : f.ish) == EFS_OK, "drop blocker");
    }
    mint(&late, 81);
    struct efs_txn_parts lp = parts_for(&f, &late);
    int accepted = 0;
    for (int i = 0; i < 2; ++i) {
        struct efs_put_ticket tk;
        uint32_t state = 0;
        uint64_t seq = 99;
        CHECK(efs_put_ticket_from_pub(&p[i], &tk) == EFS_OK &&
              efs_put_ticket_get(f.kv, &tk, &state) == EFS_OK && state == EFS_PUT_TICKET_ADMITTED &&
              efs_put_ticket_aborted_seq(f.kv, &tk, &seq) == EFS_OK &&
              seq == (i < staged ? 7u : 0u), "ticket before retry");
        if (newer)
            p[i].report_seq = 9;
        int rc = prep_chunk(&f, &late, &lp, &p[i]);
        CHECK(rc == (newer || i >= staged ? EFS_OK : EFS_ERR_REPORT_ABORTED), "late prepare");
        accepted += rc == EFS_OK;
    }
    CHECK(gen_of(&f, 0) == G(0, 0xA0) && gen_of(&f, 1) == G(1, 0xB0), "no early visibility");
    if (accepted == 2) {
        CHECK(prep_pin(&f, &late, &lp, f.row.content_epoch) == EFS_OK, "late pin");
        CHECK(efs_txn_decide_parts(f.kv, f.ish, &late, &lp, EFS_TXN_COMMIT) == EFS_OK, "commit");
        CHECK(efs_meta_apply_txn_resolve(f.kv, &late, f.ish, EFS_TXN_COMMIT) == EFS_OK, "commit group 0");
        CHECK(efs_meta_apply_txn_resolve(f.kv, &late, f.lsh1, EFS_TXN_COMMIT) == EFS_OK, "commit group 2");
    }
    int both = gen_of(&f, 0) == G(0, 0xC1) && gen_of(&f, 1) == G(1, 0xD1);
    printf("staged=%d conflicts=%d seq=%d accepted=%d both_visible=%d\n",
           staged, conflict * 2, newer ? 9 : 7, accepted, both);
    CHECK(both == (accepted == 2), "visibility control");
    if (accepted != 2)
        CHECK(gen_of(&f, 0) == G(0, 0xA0) && gen_of(&f, 1) == G(1, 0xB0), "partial visibility");
    if (!newer && both) {
        fprintf(stderr, "FAIL K389 seq7 republished staged=%d conflicts=%d\n", staged, conflict * 2);
        republications++;
    }
    efs_kv_mem_free(f.kv);
}

#include "replay.inc"

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "suite"))
        return pub_stage_suite();
    if (argc == 2 && !strcmp(argv[1], "replay"))
        return replay_cases();
    if (argc != 1)
        return 2;
    for (int newer = 0; newer <= 1; ++newer) {
        for (int staged = 0; staged <= 2; ++staged)
            k389_retry(staged, 0, newer);
        k389_retry(0, 1, newer);
    }
    printf("control_failures=%d republications=%d\n", failures, republications);
    if (failures)
        return 2;
    return republications ? 1 : 0;
}
