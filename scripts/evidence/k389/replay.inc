/* Same tickets and sequence. Separate the txid from the member's packing time. */
#include "efs/request_receipt.h"

enum lifetime { LIVE_ABORT, RETIRED_ABORT, RECLAIMED };
#define REQUIRE(c) do { if (!(c)) { fprintf(stderr, "control failed line %d: %s\n", \
                                            __LINE__, #c); exit(2); } } while (0)

static void put64be(uint8_t *p, uint64_t v)
{
    for (int i = 7; i >= 0; --i, v >>= 8)
        p[i] = (uint8_t)v;
}

/* Mirror the pinned host's session, zero grant, reach and member time. */
static int timed_pin(const struct fixture *f, const struct efs_txid *t,
                     const struct efs_txn_parts *parts, uint64_t born)
{
    uint8_t key[EFS_KV_KEY_MAX], pin[EFS_PUB_PIN_LEN];
    uint32_t n = 0;
    efs_meta_pub_pin_encode(f->row.generation, f->row.content_epoch, 2ull * CS, pin);
    memcpy(pin + 25, g_session.client_uuid, 16);
    REQUIRE(g_session.session_epoch == 1);
    pin[44] = 1;
    put64be(pin + 45, 0);
    put64be(pin + EFS_PUB_PIN_REACH_AT, 2ull * CS);
    put64be(pin + EFS_PUB_PIN_TIME_AT, born);
    REQUIRE(efs_kv_key_inode(f->ish, f->ino, key, &n) == EFS_OK);
    return efs_txn_apply_prepare(f->kv, EFS_TXN_PUBLISH, t, parts, key, n, pin, sizeof(pin));
}

static void check_abort(struct fixture *f, struct efs_txid *t, enum lifetime life, uint64_t born)
{
    uint8_t key[EFS_KV_KEY_MAX], val[EFS_TXN_DECISION_LIVE_MAX], floor[8];
    uint32_t n = 0, len = sizeof(val);
    int dec = 0;
    REQUIRE(efs_kv_key_decision(f->ish, t->bytes, key, &n) == EFS_OK);
    REQUIRE(efs_kv_get(f->kv, key, n, val, &len) ==
            (life == LIVE_ABORT ? EFS_OK : EFS_ERR_NOT_FOUND));
    len = sizeof(val);
    REQUIRE(efs_kv_key_decision_retired(f->ish, t->bytes, key, &n) == EFS_OK);
    REQUIRE(efs_kv_get(f->kv, key, n, val, &len) ==
            (life == RETIRED_ABORT ? EFS_OK : EFS_ERR_NOT_FOUND));
    int rc = efs_txn_decision_get(f->kv, f->ish, t, &dec);
    if (life != RECLAIMED) {
        REQUIRE(rc == EFS_OK && dec == EFS_TXN_ABORT);
        return;
    }
    REQUIRE(rc == EFS_ERR_STALE);
    REQUIRE(efs_kv_key_decision_cursor(f->ish, key, &n) == EFS_OK);
    len = sizeof(val);
    put64be(floor, born);
    REQUIRE(efs_kv_get(f->kv, key, n, val, &len) == EFS_OK && len >= sizeof(floor) &&
            !memcmp(val, floor, sizeof(floor)));
}

static void replay_case(int staged, int busy, enum lifetime life, int other, int fresh)
{
    struct fixture f;
    struct efs_txid t, retry, blockers[2];
    setup(&f);
    REQUIRE(!failures);
    struct efs_meta_pub p[2] = {pub_of(&f, 0, 0xA0, 0xC1), pub_of(&f, 1, 0xB0, 0xD1)};
    uint64_t born = p[0].now, retire = T0 + 1000;
    uint64_t boundary = retire + EFS_TXN_DECISION_RETAIN_NS;
    mint(&t, 80);
    struct efs_txn_parts parts = parts_for(&f, &t);
    for (int i = 0; i < 2; i++) {
        p[i].report_seq = 7;
        if (busy) {
            mint(&blockers[i], 90 + i);
            struct efs_txn_parts bp = parts_for(&f, &blockers[i]);
            struct efs_meta_pub b = pub_of(&f, i, i ? 0xB0 : 0xA0, 0xE1 + i);
            b.report_seq = 6;
            REQUIRE(prep_chunk(&f, &blockers[i], &bp, &b) == EFS_OK);
            REQUIRE(prep_chunk(&f, &t, &parts, &p[i]) == EFS_ERR_BUSY);
        } else if (i < staged)
            REQUIRE(prep_chunk(&f, &t, &parts, &p[i]) == EFS_OK);
    }
    REQUIRE(timed_pin(&f, &t, &parts, born) == EFS_OK);
    struct efs_txn_pending_rec rec[8];
    uint32_t n = 0;
    REQUIRE(efs_txn_scan_pending(f.kv, f.ish, rec, 8, &n) == EFS_OK);
    int seen = 0;
    for (uint32_t i = 0; i < n; i++)
        if (!memcmp(rec[i].t.bytes, t.bytes, sizeof(t.bytes))) {
            REQUIRE(rec[i].born == born && !!rec[i].pin_only == !staged);
            seen++;
        }
    REQUIRE(seen == 1);
    REQUIRE(efs_txn_decide_at(f.kv, f.ish, &t, &parts, EFS_TXN_ABORT, born) == EFS_OK);
    REQUIRE(efs_meta_apply_txn_resolve(f.kv, &t, f.ish, EFS_TXN_ABORT) == EFS_OK);
    REQUIRE(efs_meta_apply_txn_resolve(f.kv, &t, f.lsh1, EFS_TXN_ABORT) == EFS_OK);
    check_abort(&f, &t, LIVE_ABORT, born);
    if (life != LIVE_ABORT) {
        REQUIRE(efs_meta_apply_txn_retire(f.kv, f.ish, &t, retire) == EFS_OK);
        check_abort(&f, &t, RETIRED_ABORT, born);
    }
    REQUIRE(efs_meta_pub_pin_held(f.kv, f.ino, f.row.generation, &t) == (life == LIVE_ABORT));
    if (life == RECLAIMED) {
        /* Exercise a bounded RETIRE scan on each side of the actual retention limit. */
        for (int i = 0; i < 2; ++i) {
            struct efs_txid driver;
            uint64_t when = boundary - 1 + i;
            k382_mint(&driver, when, 100 + i);
            struct efs_txn_parts dp = parts_for(&f, &driver);
            REQUIRE(efs_txn_decide_parts(f.kv, f.ish, &driver, &dp, EFS_TXN_ABORT) == EFS_OK);
            REQUIRE(efs_txn_retire(f.kv, f.ish, &driver, when) == EFS_OK);
            check_abort(&f, &t, i ? RECLAIMED : RETIRED_ABORT, born);
        }
    }
    if (busy)
        for (int i = 0; i < 2; i++)
            REQUIRE(efs_txn_drop(f.kv, &blockers[i], i ? f.lsh1 : f.ish) == EFS_OK);
    retry = t;
    if (other) mint(&retry, 81);
    struct efs_txn_parts rp = other ? parts_for(&f, &retry) : parts;
    uint64_t at = fresh ? (life == RECLAIMED ? boundary : retire) + 10 : born;
    int accepted = 0;
    for (int i = 0; i < 2; i++) {
        struct efs_put_ticket tk;
        uint32_t state = 0;
        uint64_t seq = 99;
        REQUIRE(efs_put_ticket_from_pub(&p[i], &tk) == EFS_OK);
        REQUIRE(efs_put_ticket_get(f.kv, &tk, &state) == EFS_OK && state == EFS_PUT_TICKET_ADMITTED);
        REQUIRE(efs_put_ticket_aborted_seq(f.kv, &tk, &seq) == EFS_OK && seq == (i < staged ? 7 : 0));
        if (fresh) {
            p[i].now = at;
            p[i].stamp += at - born;
        }
        int rc = prep_chunk(&f, &retry, &rp, &p[i]);
        REQUIRE(rc == (i < staged ? EFS_ERR_REPORT_ABORTED : EFS_OK));
        accepted += rc == EFS_OK;
    }
    REQUIRE(gen_of(&f, 0) == G(0, 0xA0) && gen_of(&f, 1) == G(1, 0xB0));
    const char *verdict = "SKIP";
    int published = 0;
    if (accepted == 2) {
        REQUIRE(timed_pin(&f, &retry, &rp, at) == EFS_OK);
        int want = life == RECLAIMED ? (fresh ? EFS_OK : EFS_ERR_STALE)
                                    : (other ? EFS_OK : EFS_ERR_PROTO);
        int old = 0;
        int lookup = efs_txn_decision_get(f.kv, f.ish, &retry, &old);
        if (want == EFS_ERR_PROTO)
            REQUIRE(lookup == EFS_OK && old == EFS_TXN_ABORT);
        else
            REQUIRE(lookup == (want == EFS_OK ? EFS_ERR_NOT_FOUND : EFS_ERR_STALE));
        int rc = efs_txn_decide_at(f.kv, f.ish, &retry, &rp, EFS_TXN_COMMIT, at);
        REQUIRE(rc == want);
        if (rc == EFS_OK) {
            int decision = 0;
            REQUIRE(efs_txn_decision_get(f.kv, f.ish, &retry, &decision) == EFS_OK &&
                    decision == EFS_TXN_COMMIT);
            REQUIRE(efs_meta_apply_txn_resolve(f.kv, &retry, f.ish, EFS_TXN_COMMIT) == EFS_OK);
            REQUIRE(efs_meta_apply_txn_resolve(f.kv, &retry, f.lsh1, EFS_TXN_COMMIT) == EFS_OK);
            verdict = "COMMIT";
            published = 1;
        } else {
            verdict = rc == EFS_ERR_PROTO ? "PROTO" : "STALE";
            check_abort(&f, &t, life, born);
        }
    }
    REQUIRE(gen_of(&f, 0) == G(0, published ? 0xC1 : 0xA0) &&
            gen_of(&f, 1) == G(1, published ? 0xD1 : 0xB0));
    printf("life=%d staged=%d busy=%d id=%d fresh=%d accepted=%d decision=%s published=%d\n",
           life, staged, 2 * busy, 80 + other, fresh, accepted, verdict, published);
    efs_kv_mem_free(f.kv);
}

/* Independent receipt gate. These callbacks model outcomes, not REPORT processing. */
static int receipt_attempt(void *ctx, int *proposed, const char **phase,
                           struct efs_receipt_stale *stale)
{
    int *calls = ctx;
    (void)stale;
    *proposed = 1;
    if (++*calls == 1) {
        *phase = "prepare";
        return EFS_ERR_BUSY;
    }
    return EFS_OK;
}

static void receipt_gate(void)
{
    struct efs_receipt_table table;
    struct efs_receipt_key key = {.epoch = 1, .mint_ns = T0, .seq = 3};
    key.uuid[15] = 0x77;
    int calls = 0;
    REQUIRE(efs_receipt_table_init(&table, 16) == EFS_OK);
    for (int i = 0; i < 3; i++) {
        int how = -1;
        struct efs_receipt out;
        int rc = efs_receipt_run(&table, &key, 42, 2, 10, receipt_attempt, &calls, &how, &out);
        REQUIRE(rc == (i ? EFS_OK : EFS_ERR_BUSY));
        REQUIRE(how == (i == 2 ? EFS_RECEIPT_REPLAY : EFS_RECEIPT_RAN));
        REQUIRE(out.state == EFS_RECEIPT_STATE_DONE && !table.evictions);
        REQUIRE(out.outcome == (i ? EFS_RECEIPT_OUT_APPLIED : EFS_RECEIPT_OUT_UNKNOWN));
        REQUIRE(calls == (i ? 2 : 1) && out.attempts == (uint32_t)calls);
    }
    efs_receipt_table_free(&table);
    puts("receipt RAN/BUSY RAN/OK REPLAY/OK executions=2");
}

static int replay_cases(void)
{
    receipt_gate();
    for (int life = LIVE_ABORT; life <= RECLAIMED; ++life)
        for (int scenario = 0; scenario < 4; ++scenario)
            for (int other = 0; other < 2; ++other)
                for (int fresh = 0; fresh < 2; ++fresh)
                    replay_case(scenario == 3 ? 0 : scenario, scenario == 3, life, other, fresh);
    return 0;
}
