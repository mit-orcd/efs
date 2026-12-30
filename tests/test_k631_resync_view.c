/* K631 red unit: a follower that takes an image below its applied index answers from the older store before its
 * view is published. The real raft_host.c: the settle (cursor lowered, import mark cleared), then, before
 * host_publish_hosted_and_wake, the real read gate and apply wait with the leader's read index = the old applied
 * index. The view still says that index, so the reader is let through over a store that ends at the image.
 * Control: an image above the applied index lets the same reader through over a store that has its index.
 * With the argument `wide`: the same gate and wait while the import is writing (see below).
 * Exit 1 while the reader is let through. Fixture of tests/test_snap_import_pump.c. Linux; from the root:
 *   make tests/test_snap_import_pump &&
 *   cmd=$(make -n -B tests/test_snap_import_pump | grep -- '-o tests/test_snap_import_pump ') &&
 *   eval "${cmd//snap_import_pump/k631_resync_view} -Wno-unused-function" && ./tests/test_k631_resync_view */
#define SNAP_PUMP_NO_MAIN
#include "test_snap_import_pump.c"

/* Returns 1 if a reader holding read index `before` is let through once the store is the image at INCL. */
static int let_through(uint64_t before)
{
    struct fixture f;
    struct host_group *g;
    struct host_view v;
    int hint = -1, gate, wait = EFS_ERR_BUSY;
    uint64_t cursor, us = 0;

    fixture_make(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    g->applied_fd = -1;
    g->hosted = 1;
    group_view_init(&f.h->gv);
    group_view_attach(&f.h->gv, 0, 0);
    stub_applied = before;
    stub_resync_pending = 1; /* efs-mgmt raft-resync: an image at or below applied is taken */
    host_publish_view(&f.h->gv, 0, g->r);
    CHECK(drive(&f, 8) == EFS_OK, "the retry path completes the import");
    CHECK(read_proof_host_gate(f.h, 0, &hint) == 1, "a store being imported is refused");

    stub_snap_index = stub_applied = INCL; /* the core installed the image */
    stub_resync_pending = 0;
    host_snap_import_pump(f.h);
    CHECK(!g->import_dirty && !mark_present(&f, 0), "settled: the mark is gone");

    CHECK(converged(&f), "the store is exactly the image");
    host_view_get(&f.h->gv, 0, &v);
    gate = read_proof_host_gate(f.h, 0, &hint);
    cursor = cursor_of(&f); /* how far the store has applied */
    if (!gate) {
        us = now_us_();
        wait = read_proof_host_wait_applied(f.h, 0, before, &hint);
        us = now_us_() - us;
    }
    printf("applied %llu, image %u: view says %llu, gate %d, wait for %llu rc %d after %llu us, store cursor %llu\n",
           (unsigned long long)before, INCL, (unsigned long long)v.applied, gate,
           (unsigned long long)before, wait, (unsigned long long)us, (unsigned long long)cursor);
    stub_snap_index = stub_applied = 0;
    fixture_free(&f);
    CHECK(cursor <= INCL, "the store is not past the image"); /* 0 on 1.0.1: its import writes no cursor */
    return !gate && wait == EFS_OK;
}

/* The wider window, `wide`: a read past the gate is held while the import writes its mark and the first of its two
 * batches. No hook or timing: the import steps only when this thread sends the leader's next chunk, so it stands
 * between the batches while the read runs. Rows 150 and 290 are old (i + 1) in the member's store and new (i) in the
 * image; the first batch ends near 255. */
#define N_WIDE 400u
static void wide_image(struct fixture *f)
{
    char sub[EFS_TEST_PATH + 16];
    struct efs_kv_lsm_cfg nosync = {.sync_mode = EFS_KV_LSM_NOSYNC};
    struct efs_kv_lsm_view *view;
    struct efs_kv *src;
    FILE *fp;

    snprintf(sub, sizeof(sub), "%s/wide", f->dir);
    src = efs_kv_lsm_open(sub, &nosync);
    CHECK(src != NULL, "open wide source");
    for (uint32_t i = 1; i <= N_WIDE; i++)
        put_ino(src, i, 0);
    CHECK(efs_kv_lsm_flush(src) == EFS_OK, "flush");
    CHECK(efs_kv_lsm_view_pin(src, &view) == EFS_OK, "pin");
    snprintf(f->img_path, sizeof(f->img_path), "%s/wide.kvx", f->dir);
    CHECK(efs_kv_lsm_view_export(view, 0, f->img_path) == EFS_OK, "export");
    efs_kv_lsm_view_unpin(view);
    efs_kv_lsm_close(src);
    fp = fopen(f->img_path, "rb");
    CHECK(fp != NULL, "open");
    fseek(fp, 0, SEEK_END);
    f->img_len = (size_t)ftell(fp);
    rewind(fp);
    free(f->img);
    f->img = malloc(f->img_len);
    CHECK(f->img && fread(f->img, 1, f->img_len, fp) == f->img_len, "read");
    fclose(fp);
}

static const char *row_state(struct fixture *f, uint32_t i)
{
    uint8_t k[64], v[VLEN];
    uint32_t kl, vl = sizeof(v);

    CHECK(efs_kv_key_inode(1, i, k, &kl) == EFS_OK, "key");
    CHECK(efs_kv_get(f->h->kv, k, kl, v, &vl) == EFS_OK && vl == VLEN, "row");
    CHECK(v[0] == (uint8_t)i || v[0] == (uint8_t)(i + 1), "row value");
    return v[0] == (uint8_t)i ? "new" : "old";
}

/* One leader chunk queues the image, the GC pass builds it, the next one writes the mark and one batch. */
static void one_batch(struct fixture *f)
{
    CHECK(send_chunk(f) == EFS_ERR_BUSY, "queued");
    host_snap_import_pass(f->h);
    CHECK(send_chunk(f) == EFS_ERR_BUSY && mark_present(f, 0), "marked, one batch in");
}

/* before: the member's applied index; ridx: the leader index the read got; early: the gate is passed before the
 * import's first batch. Returns 1 if the read reaches the rows and they are one old, one new. */
static int mid_import(const char *arm, uint64_t before, uint64_t ridx, int early)
{
    struct fixture f;
    struct host_group *g;
    const char *a = "-", *b = "-";
    int hint = -1, gate = 0, wait = EFS_ERR_BUSY, mixed;

    fixture_make(&f);
    wide_image(&f);
    g = &f.h->g[0];
    g->r = (struct efs_raft *)&f;
    f.h->pump_efd = -1;
    g->hosted = 1;
    group_view_init(&f.h->gv);
    group_view_attach(&f.h->gv, 0, 0);
    stub_applied = before;
    stub_resync_pending = INCL < before;
    host_publish_view(&f.h->gv, 0, g->r);
    CHECK(!strcmp(row_state(&f, 150), "old") && !strcmp(row_state(&f, 290), "old"), "old before");
    if (early)
        gate = read_proof_host_gate(f.h, 0, &hint);
    one_batch(&f);
    if (!early)
        gate = read_proof_host_gate(f.h, 0, &hint);
    if (!gate)
        wait = read_proof_host_wait_applied(f.h, 0, ridx, &hint);
    if (wait == EFS_OK) {
        a = row_state(&f, 150);
        b = row_state(&f, 290);
    }
    mixed = !strcmp(a, "new") && !strcmp(b, "old");
    CHECK(send_chunk(&f) == EFS_OK && !strcmp(row_state(&f, 150), "new") && !strcmp(row_state(&f, 290), "new"),
          "the second batch is the last one");
    printf("%s: applied %llu, image %u, read index %llu: gate %d, wait rc %d, row 150 %s, row 290 %s\n", arm,
           (unsigned long long)before, INCL, (unsigned long long)ridx, gate, wait, a, b);
    stub_applied = 0;
    stub_resync_pending = 0;
    fixture_free(&f);
    return mixed;
}

static int wide_arms(void)
{
    int above = mid_import("image above applied, read admitted first", INCL - 3, INCL - 3, 1);
    int below = mid_import("image below applied, read admitted first", INCL + 5, INCL + 5, 1);
    int after = mid_import("control: import first", INCL - 3, INCL - 3, 0);
    int ahead = mid_import("control: read index past applied", INCL - 3, INCL - 2, 1);

    CHECK(!after, "control: a read that starts after the first batch is refused");
    CHECK(!ahead, "control: a read index past applied waits");
    if (above || below) {
        puts("K631 WIDE RED: an admitted read sees one row from the image and one from before it");
        return 1;
    }
    puts("K631 WIDE PASS");
    return 0;
}

int main(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "wide"))
        return wide_arms();
    int forward = let_through(INCL - 3);
    int back = let_through(INCL + 5);

    CHECK(forward, "control: above the applied index the same reader is let through, its index is in the store");
    if (back) {
        puts("K631 RED: a reader is let through over a store older than its read index");
        return 1;
    }
    puts("K631 PASS");
    return 0;
}
