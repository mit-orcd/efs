/* K340: a fresh fragment makes no per-root access() walk; a retry, a duplicate
 * or any store on roots this start did not format still walks and finds the
 * original copy, charging quota once. Real files, 4 and 14 roots. */
#include <assert.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
/* -DK340_BASELINE builds this file against a tree without the field (red-before on devel). */
#ifdef K340_BASELINE
#define SET_FRESH(s, v) ((void)(s), (void)(v))
struct efs_put_first_ctx { uint8_t uuid[16]; uint32_t epoch, shard; uint64_t seq; };
static const struct efs_put_first_ctx *efs_tls_put_first_ctx;
static int server_put_stream_first(const uint8_t *u, uint32_t e, uint32_t sh, uint64_t q) { (void)u; (void)e; (void)sh; (void)q; return 0; }
static unsigned server_put_stream_first_count(void) { return 0; }
static void server_put_stream_first_release(const uint8_t *u, uint32_t f) { (void)u; (void)f; }
#else
#define SET_FRESH(s, v) ((s)->fresh_roots = (v))
#endif
static unsigned accesses;
static int counting_access(const char *p, int m) { accesses++; return access(p, m); }
#define access counting_access
#define EFS_BENCH_BUILD
#include "../src/server/store.c"
#include "../src/server/cluster_nodes.c"
#include "../src/server/meta_nodes.c"
#include "../src/server/reclaim.c"
#include "../src/server/segment_store.c"
#include "../src/server/store_nvme.c"
#include "../src/server/put_fence.c"
#include "test_tmpdir.h"
#undef access
/* No Raft host exists in this physical-store fixture. */
void server_raft_host_expiry_status(struct efs_expiry_status *out){memset(out,0,sizeof(*out));}
int64_t server_raft_host_ledger_count(unsigned gi,int kind){(void)gi;(void)kind;return -1;}
int server_raft_host_active(void){return 0;}
int server_raft_host_store_failed(void){return 0;}
int server_raft_host_inode_reaped(efs_ino_t ino,int *dead){(void)ino;*dead=0;return EFS_ERR_NOT_PRIMARY;}
void server_raft_host_inodes_reaped(const efs_ino_t *ino,uint32_t n,int *rc,uint8_t *dead)
{for(uint32_t i=0;i<n;i++){int d=0;rc[i]=server_raft_host_inode_reaped(ino[i],&d);dead[i]=d!=0;}}

/* One ticketed store as put_upload.c makes it: the stream context is set around nvme_put. */
static uint32_t run_shard;
static int put(struct efs_nvme_store *nv, const struct efs_frag_id *id, const uint8_t *body,
               const uint8_t *sum, uint64_t seq, int ticketed)
{
    struct efs_put_first_ctx st = {.uuid = {7, 7}, .epoch = 1, .shard = run_shard, .seq = seq};
    efs_tls_put_first_ctx = ticketed ? &st : NULL;
    int rc = nvme_put(nv, id, body, EFS_FRAGMENT_SIZE, sum);
    efs_tls_put_first_ctx = NULL;
    return rc;
}

static unsigned copies(struct efsd_server *s, struct efs_export *ex, efs_ino_t ino, uint32_t ci, int *root)
{
    unsigned n = 0;
    char p[8192];
    efs_tls_chunk_gen = 7; /* the generation nvme_put stored */
    for (uint32_t r = 0; r < s->storage_path_count; r++) {
        fragment_path_at(s, r, ex, ino, ci, 0, p, sizeof(p));
        if (!access(p, F_OK)) { n++; *root = (int)r; }
    }
    efs_tls_chunk_gen = 0;
    return n;
}

static void run(unsigned roots)
{
    struct efsd_server s = {.id = 1, .node_count = 1, .storage_path_count = roots, .quota = 1ull << 30};
    pthread_mutex_init(&s.lock, NULL);
    s.nodes[0].id = 1;
    for (unsigned i = 0; i < roots; i++) {
        char d[EFS_TEST_PATH];
        efs_test_path(d, sizeof(d), "efs-k340-XXXXXX");
        assert(efs_test_mkdtemp(d));
        strcpy(s.storage_paths[i], d);
    }
    strcpy(s.storage_path, s.storage_paths[0]);
    struct efs_export ex = {.id = 1, .chunk_size = EFS_DEFAULT_CHUNK_SIZE};
    uint8_t *body, sum[EFS_SUM_SIZE];
    assert(!posix_memalign((void **)&body, 4096, EFS_FRAGMENT_SIZE));
    memset(body, 0x61, EFS_FRAGMENT_SIZE);
    memset(sum, 0x62, sizeof(sum));
    run_shard = roots;
    struct efs_nvme_store nv = {.s = &s, .ex = &ex};
    struct efs_frag_id id = {.export_id = 1, .ino = 4000 + roots, .chunk_index = 0,
                             .fragment_index = 0, .chunk_generation = 7};
    int root = -1;
    SET_FRESH(&s, 1); /* what server_storage_roots_init sets for roots formatted by this start */
    /* Fresh fragment: no walk. */
    accesses = 0;
    assert(put(&nv, &id, body, sum, 1, 1) == EFS_OK);
    fprintf(stderr, "K340 %u roots: fresh fragment made %u access() calls\n", roots, accesses);
    assert(accesses == 0 && "fresh fragment walked the roots");
    assert(copies(&s, &ex, id.ino, 0, &root) == 1 && s.nodes[0].used == EFS_FRAGMENT_SIZE);
    int first_root = root;
    /* Retry / duplicate PUT of the same key: walks, finds the original, one copy, one charge. */
    for (int again = 0; again < 2; again++) {
        accesses = 0;
        assert(put(&nv, &id, body, sum, 1, 1) == EFS_OK); /* same ticket seq */
        assert(accesses >= 1 && accesses <= roots);
        assert(copies(&s, &ex, id.ino, 0, &root) == 1 && root == first_root);
        assert(s.nodes[0].used == EFS_FRAGMENT_SIZE);
    }
    /* Another fresh key still skips the walk. */
    struct efs_frag_id id2 = id;
    id2.chunk_index = 1;
    accesses = 0;
    assert(put(&nv, &id2, body, sum, 5, 1) == EFS_OK);
    assert(accesses == 0);
    /* A seq below the stream's mark (arrived out of order) cannot be proven first: it walks. */
    struct efs_frag_id idlow = id;
    idlow.chunk_index = 9;
    accesses = 0;
    assert(put(&nv, &idlow, body, sum, 4, 1) == EFS_OK);
    assert(accesses == roots);
    /* A store without a ticket stream (rebuild) never takes the proof. */
    struct efs_frag_id idrb = id;
    idrb.chunk_index = 10;
    accesses = 0;
    assert(put(&nv, &idrb, body, sum, 6, 0) == EFS_OK);
    assert(accesses == roots);
    /* Restart on existing roots (marked, not fresh): no proof, the stock walk finds the original. */
    SET_FRESH(&s, 0);
    accesses = 0;
    assert(put(&nv, &id, body, sum, 1, 1) == EFS_OK);
    assert(accesses >= 1);
    assert(copies(&s, &ex, id.ino, 0, &root) == 1 && root == first_root);
    assert(s.nodes[0].used == 4 * EFS_FRAGMENT_SIZE && server_compute_local_usage(&s) == 4 * EFS_FRAGMENT_SIZE); /* id, id2, idlow, idrb; the duplicate adds none */
    /* K391: after the inventory, an unclaimed key on non-fresh roots consults
     * its index; without the index it still walks every root. */
    struct efs_frag_id id3 = id;
    id3.chunk_index = 2;
    accesses = 0;
    assert(put(&nv, &id3, body, sum, 7, 1) == EFS_OK);
    assert(accesses == 0);
    assert(copies(&s, &ex, id3.ino, id3.chunk_index, &root) == 1);
#ifndef K340_BASELINE
    up_fail();
    struct efs_frag_id id4 = id;
    id4.chunk_index = 3;
    accesses = 0;
    assert(put(&nv, &id4, body, sum, 8, 0) == EFS_OK);
    assert(accesses == roots);
    assert(copies(&s, &ex, id4.ino, id4.chunk_index, &root) == 1);
    efs_tls_chunk_gen = 7;
    assert(server_find_fragment_root(&s, &ex, id.ino, id.chunk_index, 0) == first_root);
    efs_tls_chunk_gen = 0;
#endif
    free(body);
}

/* No lifetime cap: far more than 65,536 stores and streams in one process still prove "first"
 * (the earlier table gave up at 65,536 keys); entries go when the session floor passes the epoch. */
static void many(void)
{
    enum { N = 70000 };
    uint8_t u[16] = {9};
    unsigned base = server_put_stream_first_count(); /* streams left by run() */
    for (uint64_t seq = 1; seq <= N; seq++) /* one stream, 70,000 stores */
        assert(server_put_stream_first(u, 1, 0, seq) == 1);
    assert(server_put_stream_first(u, 1, 0, N) == 0);   /* a retry of the last one */
    assert(server_put_stream_first(u, 1, 0, 3) == 0);   /* and of an early one */
    for (unsigned k = 1; k <= N; k++) {                 /* 70,000 streams, one store each */
        uint8_t w[16] = {8, (uint8_t)k, (uint8_t)(k >> 8), (uint8_t)(k >> 16)};
        assert(server_put_stream_first(w, 1, 0, 1) == 1);
    }
    assert(server_put_stream_first_count() == base + N + 1);
    for (unsigned k = 1; k <= N; k++) {
        uint8_t w[16] = {8, (uint8_t)k, (uint8_t)(k >> 8), (uint8_t)(k >> 16)};
        server_put_stream_first_release(w, 2);          /* floor passed epoch 1 */
    }
    server_put_stream_first_release(u, 1);              /* floor 1: epoch 1 not below it, kept */
    assert(server_put_stream_first_count() == base + 1);
    server_put_stream_first_release(u, 2);
    assert(server_put_stream_first_count() == base);
}

int main(void)
{
    run(4);
    run(14);
    many();
    puts("K340: fresh fragment 0 access() at 4 and 14 roots; retry, duplicate, out-of-order, rebuild and restart walk and charge once; 70,000 stores and streams still prove first PASS");
    return 0;
}
