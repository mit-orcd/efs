#include <sys/wait.h>
/* K391: after a restart, a new upload does not probe every storage root;
 * a repeated upload still finds the original copy and charges quota once. */
#include <assert.h>
#include <fcntl.h>
#include <errno.h>
#include <sys/uio.h>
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
static int fail_write;
static ssize_t k391_writev(int fd, const struct iovec *iov, int n)
{
    if (fail_write) {
        fail_write = 0;
        errno = EIO;
        return -1;
    }
    return writev(fd, iov, n);
}
#define writev k391_writev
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
#undef writev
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

static int failures;

static struct efs_frag_id key(unsigned n, unsigned i)
{
    struct efs_frag_id id = {.export_id = 1, .ino = 40000 + 100 * n + i, .chunk_index = 0,
                             .fragment_index = 0, .chunk_generation = 7};
    return id;
}

static void failed_create(struct efsd_server *s, struct efs_export *ex,
                          const uint8_t *body, const uint8_t *sum)
{
    uint64_t usage[EFS_MAX_STORAGE_PATHS];
    assert(!server_compute_roots_usage(s, usage) && up_enabled(s));
    const efs_ino_t ino = key(2, 30).ino;
    efs_tls_path_hint = -1;
    efs_tls_chunk_gen = 7;
    efs_tls_write_root = 0;
    fail_write = 1;
    assert(server_write_fragment_with_sum_sync(s, ex, ino, 0, 0, body, EFS_FRAGMENT_SIZE, sum) == EFS_ERR_IO);
    assert(!fail_write && !s->nodes[0].used);
    /* The retry would pick a different root if no old file was found. */
    int root = server_find_fragment_root(s, ex, ino, 0, 0);
    efs_tls_write_root = root < 0 ? 1 : root;
    assert(server_write_fragment_with_sum_sync(s, ex, ino, 0, 0, body, EFS_FRAGMENT_SIZE, sum) == EFS_OK);
    assert(copies(s, ex, ino, 0, &root) == 1 && root == 1);
    assert(s->nodes[0].used == EFS_FRAGMENT_SIZE);

    /* An overwrite failure must never remove an existing
     * file of the same generation or refund its charge. */
    efs_tls_chunk_gen = 7;
    fail_write = 1;
    assert(server_write_fragment_with_sum_sync(s, ex, ino, 0, 0, body, EFS_FRAGMENT_SIZE, sum) == EFS_ERR_IO);
    assert(!fail_write && copies(s, ex, ino, 0, &root) == 1 && root == 1);
    assert(s->nodes[0].used == EFS_FRAGMENT_SIZE && server_compute_local_usage(s) == EFS_FRAGMENT_SIZE);
    fprintf(stderr, "K391 two roots: failed create, retry and failed overwrite left one file and one charge PASS\n");
}

static void child(unsigned roots)
{
    static struct efsd_server s;
    s.id = 1; s.node_count = 1; s.storage_path_count = roots; s.quota = 1ull << 30;
    pthread_mutex_init(&s.lock, NULL);
    s.nodes[0].id = 1;
    for (unsigned i = 0; i < roots; i++) {
        char d[EFS_TEST_PATH];
        efs_test_path(d, sizeof(d), "efs-k391-XXXXXX");
        assert(efs_test_mkdtemp(d));
        strcpy(s.storage_paths[i], d);
    }
    strcpy(s.storage_path, s.storage_paths[0]);
    struct efs_export ex = {.id = 1, .chunk_size = EFS_DEFAULT_CHUNK_SIZE};
    struct efs_nvme_store nv = {.s = &s, .ex = &ex};
    uint8_t *body;
    assert(!posix_memalign((void **)&body, 4096, EFS_FRAGMENT_SIZE));
    memset(body, 0x61, EFS_FRAGMENT_SIZE);
    uint8_t sum[EFS_SUM_SIZE];
    efs_sum(body, EFS_FRAGMENT_SIZE, sum);
    run_shard = roots;
    if (roots == 2) {
        failed_create(&s, &ex, body, sum);
        free(body);
        _exit(0);
    }

    /* The previous server process leaves one fragment at its home and one away from it. */
    pid_t pid = fork();
    assert(pid >= 0);
    if (pid == 0) {
        efs_tls_path_hint = -1;
        for (unsigned i = 0; i < 2; i++) {
            struct efs_frag_id id = key(roots, i);
            uint32_t home = path_spread_hash(&s, id.ino, 0, 0) % roots;
            efs_tls_write_root = (int)(i == 0 ? home : roots - 1 == home ? 0 : roots - 1);
            efs_tls_chunk_gen = 7;
            assert(server_write_fragment_with_sum_sync(&s, &ex, id.ino, 0, 0, body,
                                                       EFS_FRAGMENT_SIZE, sum) == EFS_OK);
        }
        _exit(0);
    }
    int st = 0;
    assert(waitpid(pid, &st, 0) == pid && WIFEXITED(st) && WEXITSTATUS(st) == 0);
    int before[2] = {-1, -1};
    for (unsigned i = 0; i < 2; i++)
        assert(copies(&s, &ex, key(roots, i).ino, 0, &before[i]) == 1);

    /* Restart: the existing roots are inventoried, and this start formatted none. */
    uint64_t usage[EFS_MAX_STORAGE_PATHS];
    assert(server_compute_roots_usage(&s, usage) == EFS_OK);
    s.nodes[0].used = 2 * EFS_FRAGMENT_SIZE;
    s.fresh_roots = 0;
    /* Path construction and a refused PUT must not publish a location. */
    struct efs_frag_id rejected = key(roots, 20);
    efs_tls_chunk_gen = 7;
    efs_tls_write_root = (int)((path_spread_hash(&s, rejected.ino, 0, 0) + 1) % roots);
    struct frag_idx_entry rk = frag_idx_key(ex.id, rejected.ino, 0, 0, 7);
    uint32_t where = 0;
    size_t count = up_count;
    assert(server_write_fragment_with_sum_sync(&s, &ex, rejected.ino, 0, 0,
                                               body, EFS_FRAGMENT_SIZE + 1, sum) == EFS_ERR_INVAL);
    assert(up_count == count && !frag_idx_get(rk, &where));
    s.nwriters = 2;
    assert(!server_writer_pool_start(&s));

    struct efs_frag_id fresh = key(roots, 10);
    accesses = 0;
    assert(put(&nv, &fresh, body, sum, 1, 1) == EFS_OK);
    fprintf(stderr, "K391 %u roots: new upload after restart made %u access() calls\n", roots, accesses);
    if (accesses > 1) failures++;

    struct efs_frag_id fresh2 = key(roots, 11);
    accesses = 0;
    assert(put(&nv, &fresh2, body, sum, 2, 0) == EFS_OK);
    fprintf(stderr, "K391 %u roots: unclaimed upload after restart made %u access() calls\n", roots, accesses);
    if (accesses > 1) failures++;

    for (unsigned i = 0; i < 2; i++) {
        struct efs_frag_id id = key(roots, i);
        int root = -1;
        accesses = 0;
        assert(put(&nv, &id, body, sum, 3, 0) == EFS_OK);
        unsigned calls = accesses;
        assert(copies(&s, &ex, id.ino, 0, &root) == 1 && root == before[i]);
        fprintf(stderr, "K391 %u roots: repeated %s fragment stayed on root %d, %u access() calls\n",
                roots, i ? "displaced" : "home", root, calls);
        if (calls > 1) failures++;
    }
    int root = -1;
    assert(put(&nv, &fresh, body, sum, 1, 1) == EFS_OK);
    assert(copies(&s, &ex, fresh.ino, 0, &root) == 1);
    assert(s.nodes[0].used == 4 * EFS_FRAGMENT_SIZE);

    /* Deleted and uploaded again: one copy is stored. */
    efs_tls_chunk_gen = 7;
    assert(server_unlink_fragment_files(&s, &ex, key(roots, 1).ino, 0, 0) == EFS_OK);
    efs_tls_chunk_gen = 0;
    assert(copies(&s, &ex, key(roots, 1).ino, 0, &root) == 0);
    struct efs_frag_id again = key(roots, 1);
    assert(put(&nv, &again, body, sum, 4, 0) == EFS_OK);
    assert(copies(&s, &ex, again.ino, 0, &root) == 1);
    server_writer_pool_stop(&s);
    free(body);
    if (failures) {
        fprintf(stderr, "K391 %u roots: FAIL upload after restart walked the storage roots\n", roots);
        _exit(1);
    }
    _exit(0);
}

int main(void)
{
    const unsigned sizes[] = {2, 4, 14};
    int failed = 0;
    for (unsigned i = 0; i < sizeof(sizes)/sizeof(sizes[0]); i++) {
        pid_t pid = fork();
        assert(pid >= 0);
        if (pid == 0) child(sizes[i]);
        int st = 0;
        assert(waitpid(pid, &st, 0) == pid);
        if (!WIFEXITED(st) || WEXITSTATUS(st) != 0) failed = 1;
    }
    if (failed) return 1;
    puts("K391: uploads after restart do not walk every storage root; originals kept PASS");
    return 0;
}
