/* K211 probe (unit, memory store): a K209 late record whose chunk is the one an O_APPEND publication writes. Not a
 * test: it prints the return codes. It replaces main() of tests/test_k211_pin_claim.c, so use a copy of the tree:
 *   python3 -c "p='tests/test_k211_pin_claim.c';s=open(p).read();open(p,'w').write(
 *       s[:s.index('int main(void)')]+open('scripts/evidence/k211/late_chunk_probe.c').read())"
 *   make -j8 tests/test_k211_pin_claim && ./tests/test_k211_pin_claim */
#define P(what, rc) printf("    %-52s %d\n", what, (int)(rc))
static int resolve_both(struct fixture *f, const struct efs_txid *t, const struct efs_txn_parts *parts)
{
    int first = EFS_OK;
    for (unsigned i = 0; i < parts->n; i++) {
        int rc = efs_meta_apply_txn_resolve(f->kv, t, parts->shard[i], EFS_TXN_COMMIT);
        if (first == EFS_OK)
            first = rc;
    }
    return first;
}
static struct efs_meta_pub append_pub(struct fixture *f, uint64_t end, uint64_t tag)
{
    struct efs_meta_pub p = pub_of(f, 2, 0, tag);
    p.new_size = end;
    p.lane_local = 0;
    p.mtime_gen = 0;
    return p;
}
static void order(int pin_first, int staged_append)
{
    struct fixture f;
    struct efs_txid t, u;
    uint64_t off = 0, claim = 3ull * CS;

    printf("%s, appender publishes %s\n", pin_first ? "stage, pin, reservation" : "stage, reservation, pin",
           staged_append ? "as a staged transaction" : "directly");
    start(&f);
    P("activate lane 2", efs_meta_apply_activate_lanes_at(f.kv, f.ino, 1ull << 2, f.row.content_epoch));
    P("bootstrap lane 2", efs_meta_apply_bootstrap_lane(f.kv, f.ino, f.row.generation, 2, f.row.content_epoch));
    CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK, "row");
    mint(&t, 40);
    struct efs_txn_parts parts = parts_for(&f, &t);
    parts.shard[parts.shard[0] == f.ish ? 1 : 0] = efs_kv_lane_shard(f.ino, 2);
    struct efs_meta_pub first = pub_of(&f, 0, 0xA0, 0xA1);
    CHECK(prep_chunk(&f, &t, &parts, &first) == EFS_OK && pin_claim(&f, &t, &parts, 2ull * CS) == EFS_OK, "first");
    decide(&f, &t, &parts, EFS_TXN_COMMIT);
    finish(&f, &t, &parts, EFS_TXN_COMMIT);
    struct efs_meta_pub late = append_pub(&f, claim, 0xB7);
    P("late stage on chunk 2 (claim 3 chunks)", prep_chunk(&f, &t, &parts, &late));
    if (pin_first)
        P("late pin", pin_claim(&f, &t, &parts, claim));
    P("reservation of 100 bytes at the size", reserve(&f, 1, &off));
    if (!pin_first)
        P("late pin", pin_claim(&f, &t, &parts, claim));
    mint(&u, 41);
    struct efs_txn_parts other = parts_for(&f, &u);
    other.shard[other.shard[0] == f.ish ? 1 : 0] = efs_kv_lane_shard(f.ino, 2);
    struct efs_meta_pub app = append_pub(&f, off + 100, 0xC1);
    P("appender's publication of chunk 2",
      staged_append ? prep_chunk(&f, &u, &other, &app) : efs_meta_apply_publish(f.kv, &app));
    P("late RESOLVE COMMIT", resolve_both(&f, &t, &parts));
    P("appender's publication again", staged_append ? prep_chunk(&f, &u, &other, &app) : efs_meta_apply_publish(f.kv, &app));
    CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK, "row");
    P("shrink", shrink(&f));
    printf("  the appender gives up\n");
    P("reservation ends as a hole", efs_meta_apply_append_resolve(f.kv, f.ino, off, EFS_META_APPEND_ABORTED_HOLE));
    P("late RESOLVE COMMIT", resolve_both(&f, &t, &parts));
    P("retire", efs_meta_apply_txn_retire(f.kv, f.ish, &t, T0 + 2000));
    P("stage still standing", efs_meta_pub_stage_peek(f.kv, f.ino, f.row.generation, 2, NULL, NULL) != EFS_ERR_NOT_FOUND);
    P("chunk 2 holds the late bytes", gen_of(&f, 2) == G(2, 0xB7));
    P("chunk 2 holds the appended bytes", gen_of(&f, 2) == G(2, 0xC1));
    CHECK(efs_meta_apply_get_inode(f.kv, f.ino, &f.row) == EFS_OK, "row");
    P("shrink", shrink(&f));
    efs_kv_mem_free(f.kv);
}
int main(void)
{
    for (int pin_first = 1; pin_first >= 0; pin_first--)
        for (int staged_append = 0; staged_append <= 1; staged_append++)
            order(pin_first, staged_append);
    printf("probe done, setup failures %d\n", failures);
    return failures != 0;
}
