/* K664: a read stamp taken around a request is stable only while no image import writes the store and the view
 * agrees with it. The real raft_host.c and import, on the fixture of tests/test_snap_import_pump.c. */
#define SNAP_PUMP_NO_MAIN
#include "test_snap_import_pump.c"
#include "../src/meta/meta_apply/rows.h"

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

/* One leader chunk queues the image, the GC pass builds it, the next one writes the mark and one batch. */
static void one_batch(struct fixture *f)
{
    CHECK(send_chunk(f) == EFS_ERR_BUSY, "queued");
    host_snap_import_pass(f->h);
    CHECK(send_chunk(f) == EFS_ERR_BUSY && mark_present(f, 0), "marked, one batch in");
}

static void member(struct fixture *f)
{
    struct host_group *g;

    fixture_make(f);
    wide_image(f);
    g = &f->h->g[0];
    g->r = (struct efs_raft *)f;
    f->h->pump_efd = -1;
    g->applied_fd = -1;
    g->hosted = 1;
    group_view_init(&f->h->gv);
    group_view_attach(&f->h->gv, 0, 0);
    stub_applied = INCL - 3;
    host_publish_view(&f->h->gv, 0, g->r);
    g_host = f->h;
}

static void done(struct fixture *f)
{
    g_host = NULL;
    stub_applied = stub_snap_index = 0;
    stub_resync_pending = 0;
    for (int i = 0; i < HOST_NGROUPS; i++)
        efs_kv_import_close(f->h->g[i].import_im); /* an arm may leave its import half done */
    fixture_free(f);
}

static int bad;
static void expect(int got, int want, const char *arm)
{
    if (!got == !want)
        return;
    printf("K664 FAIL %s: the stamp is %s\n", arm, got ? "stable" : "not stable");
    bad = 1;
}

int main(void)
{
    struct fixture f;
    uint64_t before, during, unpublished, after;

    member(&f);
    host_request_read_groups = 1u << 0; /* the request passed group 0's read proof */
    before = server_raft_host_read_stamp();
    expect(server_raft_host_read_stable(before), 1, "control: no import");
    one_batch(&f);
    expect(server_raft_host_read_stable(before), 0, "a batch landed between the two looks");
    during = server_raft_host_read_stamp();
    expect(server_raft_host_read_stable(during), 0, "both looks between two batches");
    host_publish_hosted_and_wake(f.h); /* a pump pass while the import runs */
    during = server_raft_host_read_stamp();
    expect(server_raft_host_read_stable(during), 0, "a pump pass during the import");
    host_request_read_groups = 1u << 1;
    expect(server_raft_host_read_stable(during), 1, "a request that read only the other group");
    host_request_read_groups = 1u << 0;
    {
        unsigned had = host_reads_enter(); /* a daemon thread's next call */
        expect(server_raft_host_read_stable(server_raft_host_read_stamp()), 1, "what an earlier call read");
        host_reads_leave(&had);
        expect(host_request_read_groups == 1u << 0, 1, "the caller's read comes back");
    }
    host_request_read_groups = 1u << 0;

    CHECK(send_chunk(&f) == EFS_OK, "the last batch");
    stub_snap_index = stub_applied = INCL;
    host_snap_import_pump(f.h);
    CHECK(!f.h->g[0].import_dirty, "settled");
    unpublished = server_raft_host_read_stamp();
    expect(server_raft_host_read_stable(unpublished), 0, "settled, the view not yet published");
    host_publish_hosted_and_wake(f.h);
    expect(server_raft_host_read_stable(unpublished), 0, "a stamp from before the publish");
    after = server_raft_host_read_stamp();
    expect(server_raft_host_read_stable(after), 1, "control: published");
    done(&f);

    /* the look before a first propose, in the handler's order: stamp, request_begin, a read proof, then an import */
    member(&f);
    {
        int hint = -1;
        server_raft_host_request_stamp(server_raft_host_read_stamp());
        server_raft_host_request_begin();
        CHECK(!read_proof_host_gate(f.h, f.h->g[0].group, &hint), "the gate admits the read");
        expect(!host_request_stale(), 1, "control: no import since the request began");
        one_batch(&f);
        expect(!host_request_stale(), 0, "an import under the request, seen before its first propose");
    }
    done(&f);
    host_request_read_groups = 1u << 0;

    /* a forwarded read is not a change under way: the refusal judged after it may come from a half store */
    member(&f);
    {
        struct efs_msg_inode_reply r;
        uint8_t groups[2] = {0, 1};
        server_raft_host_request_begin();
        host_fwd_getattr(f.h, 2, &r, groups, 2);
        CHECK(!server_raft_host_request_proposed(), "a forwarded GETATTR leaves a refusal replaceable");
        host_inode_forward(f.h, EFS_MSG_INODE_CREATE, &r, 0, EFS_MSG_INODE_CREATE_REPLY, &r, groups, 2);
        CHECK(server_raft_host_request_proposed(), "a forwarded mutation makes the refusal final");
    }
    done(&f);
    host_request_read_groups = 1u << 0;

    /* the reap pass: a lane row that is not there yet, in a replica taking an image, is not a swept lane */
    member(&f);
    {
        efs_ino_t ino = 2;
        while (efs_raft_shard_group(efs_kv_lane_shard(ino, 0)) != f.h->g[0].group)
            ino++;
        CHECK(host_gc_lane_swept(f.h, ino, 7, 0), "control: no lane row and no import is a swept lane");
        one_batch(&f);
        CHECK(!host_gc_lane_swept(f.h, ino, 7, 0), "no lane row under an import is not a swept lane");
    }
    done(&f);
    host_request_read_groups = 1u << 0;

    /* SWEEP_NEXT reads the lane's group only: an import of the other group does not refuse its proposal */
    for (int own = 0; own < 2; own++) {
        member(&f);
        {
            uint8_t want = own ? f.h->g[0].group : EFS_RAFT_GROUP_SHARD2;
            uint8_t req[18] = {EFS_MD_REQ_SWEEP_NEXT}, cmd[512];
            uint32_t clen = 0;
            efs_ino_t ino = 2;
            f.h->g[1].group = EFS_RAFT_GROUP_SHARD2;
            while (efs_raft_shard_group(efs_kv_lane_shard(ino, 3)) != want)
                ino++;
            wr64be(req + 1, ino);
            wr64be(req + 9, 7);
            req[17] = 3; /* not the zeroed byte */
            one_batch(&f);
            server_raft_host_request_stamp(server_raft_host_read_stamp());
            server_raft_host_request_begin();
            (void)host_pack_sweep_next(f.h, want, req, sizeof(req), cmd, &clen);
            expect(!host_request_stale(), !own, own ? "a sweep of the importing group is refused" :
                                                      "a sweep of the other group may be proposed");
        }
        done(&f);
        host_request_read_groups = 1u << 0;
    }

    /* the REPORT reply: an error before the first look, nothing proposed, is not a verdict under an import */
    member(&f);
    {
        server_raft_host_request_begin();
        host_request_read_groups = 1u << 0;
        uint64_t seen = server_raft_host_read_stamp();
        int at = host_request_proposed;
        CHECK(host_report_answer(EFS_ERR_STALE, seen, at) == EFS_ERR_STALE, "no import: the error stands");
        one_batch(&f);
        CHECK(host_report_answer(EFS_OK, seen, at) == EFS_OK, "success is not looked at");
        CHECK(host_report_answer(EFS_ERR_STALE, seen, at - 1) == EFS_ERR_STALE, "after a proposal it stands");
        CHECK(host_report_answer(EFS_ERR_STALE, seen, at) == EFS_ERR_NOT_PRIMARY,
              "under an import with nothing proposed it is asked again");
        /* a repack: only a verdict a row can give is replaced, the rest goes out as it is */
        host_report_repacking = 1;
        const int keeps[] = {EFS_ERR_BUSY, EFS_ERR_NO_QUORUM, EFS_ERR_NET, EFS_ERR_NOT_PRIMARY};
        for (unsigned i = 0; i < 4; i++)
            CHECK(host_report_answer(keeps[i], seen, at) == keeps[i], "no verdict from a row: as it is");
        CHECK(host_report_answer(EFS_ERR_INVAL, seen, at) == EFS_ERR_STALE, "a repack's INVAL is asked again");
        CHECK(host_report_answer(EFS_ERR_QUOTA, seen, at) == EFS_ERR_STALE, "a repack's QUOTA is asked again");
        host_report_repacking = 0;
    }
    done(&f);
    host_request_read_groups = 1u << 0;

    /* a truncate finishing locks reads the active lanes' rows: a lane of the other group is counted, and only then */
    for (int active = 0; active < 2; active++) {
        member(&f);
        f.h->g[1].group = EFS_RAFT_GROUP_SHARD2;
        {
            struct efs_meta_row row = {0};
            uint8_t key[EFS_KV_KEY_MAX], val[INO_VAL];
            uint32_t klen = 0;
            efs_ino_t ino = 2;
            while (efs_raft_shard_group(efs_kv_inode_shard(ino)) == EFS_RAFT_GROUP_SHARD2 ||
                   efs_raft_shard_group(efs_kv_lane_shard(ino, 3)) != EFS_RAFT_GROUP_SHARD2)
                ino++;
            row.ino = ino;
            row.generation = 7;
            row.mode = S_IFREG | 0644;
            row.active_lanes = active ? 1ull << 3 : 0;
            pack_inode(val, &row);
            CHECK(efs_kv_key_inode(efs_kv_inode_shard(ino), ino, key, &klen) == EFS_OK, "row key");
            CHECK(efs_kv_put(f.h->kv, key, klen, val, sizeof(val)) == EFS_OK, "row put");
            CHECK(efs_meta_apply_get_inode(f.h->kv, ino, &row) == EFS_OK, "row reads back");
            host_request_read_groups = 1u << 0;
            host_locks_finish(f.h, ino);
            expect(!(host_request_read_groups & (1u << 1)) == !active, 1,
                   active ? "a lock finish that did not count an active lane's group" :
                            "a lock finish that counted a group it does not read");
        }
        done(&f);
        host_request_read_groups = 1u << 0;
    }

    /* the two other ways a group is counted: an applied wait, and a read's own mark */
    for (int by = 0; by < 2; by++) {
        member(&f);
        server_raft_host_request_begin();
        uint64_t at = server_raft_host_read_stamp();
        if (by)
        {
            uint32_t sh = 0;
            while (efs_raft_shard_group(sh) != f.h->g[0].group && sh < EFS_SESSION_BITS)
                sh++;
            host_read_mark(f.h, sh);
        }
        else
            CHECK(!host_wait_applied(f.h, f.h->g[0].group, 0, NULL), "the wait passes");
        CHECK(host_request_read_groups == 1u << 0, by ? "a marked read counts its group" : "a wait counts its group");
        one_batch(&f);
        expect(server_raft_host_read_stable(at), 0, "an import after the wait or the marked read");
        done(&f);
    }
    host_request_read_groups = 1u << 0;

    /* a publish pass that sampled during the import and finished after the settle */
    uint64_t seen[HOST_NGROUPS];
    member(&f);
    one_batch(&f);
    host_import_sample(f.h, seen);
    CHECK(send_chunk(&f) == EFS_OK, "the last batch");
    stub_snap_index = stub_applied = INCL;
    host_snap_import_pump(f.h);
    CHECK(!f.h->g[0].import_dirty, "settled");
    host_import_lower(f.h, seen);
    expect(server_raft_host_read_stable(server_raft_host_read_stamp()), 0, "a pass that began before the settle");
    host_publish_hosted_and_wake(f.h);
    expect(server_raft_host_read_stable(server_raft_host_read_stamp()), 1, "control: the next pass");
    done(&f);

    if (bad)
        return 1;
    puts("K664 import stamp PASS");
    return 0;
}
