/* Standalone: make tests/test_bufpool (bufpool.c is included, progress.c linked). */
#include <assert.h>
#include <stdlib.h>
#include <stdio.h>
#include <stdint.h>
#include <pthread.h>
static int fail_malloc, fail_calloc;
static void *test_calloc(size_t n, size_t size) { return fail_calloc ? NULL : calloc(n, size); }
static void *test_malloc(size_t n) { return fail_malloc ? NULL : malloc(n); }
int efs_rdma_zc_region_add(void *p, size_t n);
int efs_rdma_zc_region_add(void *p, size_t n) { (void)p; (void)n; return 0; }
uint64_t efs_net_deadline_ms(void);
uint64_t efs_net_deadline_ms(void) { return 0; } /* progress.c */
#define malloc test_malloc
#define calloc test_calloc
#include "../src/client/bufpool.c"
#include "../src/client/writer_state.c"
#include "test_tmpdir.h"
#undef malloc
#undef calloc

static void check(uint64_t expected)
{
    uint64_t live, reserved, backing, limit;
    efs_buf_budget_stats(&live, &reserved, &backing, &limit);
    assert(live == expected);
    assert(live + reserved <= limit);
    assert(backing <= limit);
}
static void *churn(void *arg)
{
    (void)arg;
    for (int i = 0; i < 1000; i++) {
        if (efs_buf_reserve(EFS_CHUNK_SIZE * 2))
            continue;
        void *p = efs_buf_alloc(1);
        assert(p);
        efs_buf_unreserve();
        efs_buf_free(p, 1);
    }
    return NULL;
}
#ifdef __linux__
static pthread_barrier_t speculative_barrier;
static void *speculative_churn(void *unused)
{
    (void)unused;
    void *bodies[128]; unsigned n=0;
    while (n<128 && (bodies[n]=efs_buf_alloc_prefetch(1))) n++;
    pthread_barrier_wait(&speculative_barrier);
    pthread_mutex_lock(&g_bp_mu);
    assert(g_live+g_reserved<=g_hard/2);
    pthread_mutex_unlock(&g_bp_mu);
    pthread_barrier_wait(&speculative_barrier);
    for (unsigned i=0;i<n;i++) efs_buf_free(bodies[i],1);
    return NULL;
}

#endif
static void *abandon_credit(void *unused)
{
    (void)unused;
    assert(!efs_buf_reserve_request(1u << 20, 4096));
    return NULL; /* pthread-key destructor must release both reservations */
}
/* free() and report() on a state built by hand: nothing in src attaches one any more. */
static void writer_state_lifetime(void)
{
    uint64_t before = g_metadata;
    struct efs_writer_state *state = efs_buf_metadata_alloc(sizeof(*state));
    assert(state && g_metadata == before + sizeof(*state));
    memset(state, 0, sizeof(*state));
    state->ranges.bytes.chunk_size = EFS_CHUNK_SIZE;
    state->ranges.ino = 100; state->ranges.generation = 1;
    state->ranges.bytes.mutation = state->ranges.bytes.count = 1;
    state->ranges.bytes.ranges[0] = (struct efs_fence_part){.len = 100};
    struct efs_writer_plan plan = {.ino = 100, .generation = 1,
        .original = state->ranges.bytes, .surviving = state->ranges.bytes};
    assert(efs_writer_state_free(state) == EFS_ERR_BUSY);
    assert(efs_writer_state_report(state, 1000, 1, EFS_OK) == EFS_ERR_INVAL);
    state->publication = (struct efs_writer_publication){.plan = plan,
        .object_generation = 1000, .snapshot_sequence = 1};
    state->after_publication = (struct efs_dirty_ranges){.chunk_size = EFS_CHUNK_SIZE,
                                                         .mutation = state->ranges.bytes.mutation};
    state->has_publication = 1;
    assert(efs_writer_state_report(state, 1000, 1, EFS_OK) == EFS_ERR_BUSY);
    state->publication_ready = 1;
    assert(efs_writer_state_report(state, 1000, 1, EFS_ERR_IO) == EFS_ERR_IO);
    assert(state->has_publication && state->ranges.bytes.count);
    assert(efs_writer_state_report(state, 1001, 1, EFS_OK) == EFS_ERR_STALE);
    assert(state->has_publication);
    struct efs_writer_state intact = *state;
    state->publication.plan.surviving.ranges[0].off = 100;
    assert(efs_writer_state_report(state, 1000, 1, EFS_OK) == EFS_ERR_INVAL);
    *state = intact; state->ranges.generation++;
    assert(efs_writer_state_report(state, 1000, 1, EFS_OK) == EFS_ERR_STALE);
    *state = intact; state->ranges.bytes.count = EFS_DIRTY_RANGE_MAX + 1;
    assert(efs_writer_state_report(state, 1000, 1, EFS_OK) == EFS_ERR_INVAL);
    assert(state->has_publication);
    *state = intact; state->ranges.bytes.mutation++; state->after_publication.mutation++;
    assert(efs_writer_state_report(state, 1000, 1, EFS_OK) == EFS_ERR_STALE);
    assert(!state->has_publication && state->ranges.bytes.count == 0); /* a newer write's bytes are after_publication's */
    *state = intact;
    assert(efs_writer_state_report(state, 1000, 1, EFS_OK) == EFS_OK);
    assert(!state->has_publication && !efs_writer_state_owned(state));
    assert(efs_writer_state_free(state) == EFS_OK && g_metadata == before);
}

int main(void)
{
    setenv("EFS_DCACHE_HARD_BYTES", "33554432", 1);
    setenv("EFS_DCACHE_DRAIN_BYTES", "33554432", 1);
    setenv("EFS_DCACHE_READ_BYTES", "33554432", 1);
    fail_malloc = 1;
    assert(!efs_buf_alloc(1));
    check(0);
    fail_malloc = 0;
    void *large = efs_buf_alloc(1u << 20);
    assert(large);
    check(1u << 20);
    efs_buf_free(large, 1u << 20);
    check(0);
    setenv("EFS_TEST_BUDGET", "33554432junk", 1);
    assert(budget_env("EFS_TEST_BUDGET", 17, 1, UINT64_MAX)==17);
    setenv("EFS_TEST_BUDGET", "-1", 1);
    assert(budget_env("EFS_TEST_BUDGET", 17, 1, UINT64_MAX)==17);
    assert(efs_buf_reserve(33ull << 20)==EFS_ERR_BUSY);
    /* Reservation excludes competing allocators, and consumes actual pool
     * capacity even for a one-byte sparse patch/parity buffer. */
    assert(efs_buf_reserve(32ull << 20) == 0);
    assert(!efs_buf_alloc(64u << 20));
    void *p[512];
    for (int i = 0; i < 256; i++) {
        p[i] = efs_buf_alloc(1);
        assert(p[i]);
    }
    efs_buf_unreserve();
    check(32ull << 20);
    assert(!efs_buf_alloc(1));
    assert(efs_buf_reserve(EFS_CHUNK_SIZE) == EFS_ERR_BUSY);
    /* Writer exhaustion cannot consume the dedicated drain reserve. */
    efs_buf_drain_enter();
    efs_buf_drain_enter();
    /* K170: chunk-sized drain copies stop short of the parity reserve; the parity fragments of
     * their PUTs (half a chunk, charged a chunk) take the rest of the drain headroom. */
    int copies = 512 - (int)(BUF_PARITY_RESERVE / EFS_CHUNK_SIZE);
    for (int i = 256; i < copies; i++) {
        p[i] = efs_buf_alloc(EFS_CHUNK_SIZE);
        assert(p[i]);
    }
    assert(!efs_buf_alloc(EFS_CHUNK_SIZE));
    for (int i = copies; i < 512; i++) {
        p[i] = efs_buf_alloc(EFS_CHUNK_SIZE / 2);
        assert(p[i]);
    }
    assert(!efs_buf_alloc(1));
    efs_buf_drain_leave();
    efs_buf_drain_leave();
    check(64ull << 20);
    /* Ownership transfer doesn't reduce the charge. Retained failed bodies
     * cannot permit admission until their actual allocation is released. */
    assert(efs_buf_reserve(1) == EFS_ERR_BUSY);
    for (int i = 0; i < 512; i++) efs_buf_free(p[i], EFS_CHUNK_SIZE);
    check(0);
    assert(g_bp_n == 512);
    /* An accepted writer's reservation remains usable while another thread
     * consumes the drain reserve. Previously alloc rechecked the hard cap
     * against drain bytes and failed despite fully reserved credit. */
    assert(!efs_buf_reserve(32ull << 20));
    efs_buf_drain_enter();
    for (int i=0;i<256;i++) { p[i]=efs_buf_alloc(1); assert(p[i]); }
    efs_buf_drain_leave();
    assert(g_live==(32ull<<20) && g_reserved==(32ull<<20));
    for (int i=256;i<512;i++) { p[i]=efs_buf_alloc(1); assert(p[i]); }
    assert(!g_reserved && g_live==(64ull<<20));
    assert(!efs_buf_alloc(1)); /* no credit cannot spend drain capacity */
    efs_buf_unreserve();
    for (int i=0;i<512;i++) efs_buf_free(p[i],EFS_CHUNK_SIZE);
    check(0);
    /* W60: queued speculative bodies cannot exhaust demand capacity. */
    for (int i=0; i<128; i++) {
        p[i]=efs_buf_alloc_prefetch(1); assert(p[i]);
    }
    assert(!efs_buf_alloc_prefetch(1));
    for (int i=128; i<256; i++) { p[i]=efs_buf_alloc(1); assert(p[i]); }
    assert(!efs_buf_alloc(1));
    for (int i=0; i<256; i++) efs_buf_free(p[i],1);
    assert(!efs_buf_reserve(16ull<<20));
    assert(!efs_buf_alloc_prefetch(1));
    assert(t_credit_owner->body==(16ull<<20));
    efs_buf_unreserve();
    efs_buf_drain_enter();
    void *spec=efs_buf_alloc_prefetch(1); assert(spec);
    assert(g_live==EFS_CHUNK_SIZE);
    efs_buf_free(spec,1);
    efs_buf_drain_leave();
    pthread_t workers[16];
    for (int i = 0; i < 16; i++) assert(!pthread_create(&workers[i], NULL, churn, NULL));
    for (int i = 0; i < 16; i++) assert(!pthread_join(workers[i], NULL));
    check(0);
    assert(g_reserved == 0 && g_bp_n == 512);
#ifdef __linux__
    assert(!pthread_barrier_init(&speculative_barrier,NULL,16));
    for (int i=0;i<16;i++) assert(!pthread_create(&workers[i],NULL,speculative_churn,NULL));
    for (int i=0;i<16;i++) assert(!pthread_join(workers[i],NULL));
    assert(!pthread_barrier_destroy(&speculative_barrier));
    check(0);
#endif

    pthread_t retired;
    assert(!pthread_create(&retired, NULL, abandon_credit, NULL));
    assert(!pthread_join(retired, NULL));
    assert(!g_reserved && !g_meta_reserved);
    assert(!efs_buf_reserve_request(1u << 20, 8u << 20));
    void *meta = efs_buf_metadata_alloc(1024);
    assert(meta && !efs_buf_metadata_alloc(8u << 20));
    efs_buf_unreserve();
    efs_buf_metadata_free(meta, 1024);
    assert(!g_metadata && !g_meta_reserved);
    void *m[32];
    for (int i = 0; i < 32; i++) { m[i] = efs_buf_metadata_alloc(256u << 10); assert(m[i]); }
    assert(!efs_buf_metadata_alloc(1));
    for (int i = 0; i < 32; i++) efs_buf_metadata_free(m[i], 256u << 10);
    assert(g_metadata == 0);
    writer_state_lifetime();
#if EFS_FAULTS
    char fault_path[EFS_TEST_PATH];efs_test_path(fault_path,sizeof(fault_path),"efs-drain-budget-XXXXXX");
    int fault_fd=efs_test_mkstemp(fault_path);assert(fault_fd>=0);close(fault_fd);
    assert(!setenv("EFS_FAULT_DRAIN_FILE",fault_path,1));
    efs_buf_drain_enter();assert(!efs_buf_alloc(1));efs_buf_drain_leave();
    assert(fault_drain_count==512 && g_live==(64ull<<20));
    assert(!unlink(fault_path));
    assert(!efs_buf_reserve(EFS_CHUNK_SIZE));
    assert(!fault_drain_count && !g_live);efs_buf_unreserve();
    unsetenv("EFS_FAULT_DRAIN_FILE");
#endif
    /* Pending writes filling the budget cannot starve demand reads: reads
     * have the drain and read headroom above it, and no more (orcd-mini big
     * test: reads failed ENOMEM/EBUSY while writers held the budget). */
    {
        static void *w[256], *r[512];
        for (int i=0;i<256;i++) { w[i]=efs_buf_alloc(EFS_CHUNK_SIZE); assert(w[i]); }
        assert(!efs_buf_alloc(1) && !efs_buf_alloc_prefetch(1));
        for (int i=0;i<512;i++) { r[i]=efs_buf_alloc_read(EFS_CHUNK_SIZE); assert(r[i]); }
        assert(!efs_buf_alloc_read(1));
        assert(!efs_buf_alloc(1)); /* writes never spend read headroom */
        for (int i=0;i<512;i++) efs_buf_free(r[i],EFS_CHUNK_SIZE);
        { void *x=efs_buf_alloc_read(1); assert(x); efs_buf_free(x,1); }
        for (int i=0;i<256;i++) efs_buf_free(w[i],EFS_CHUNK_SIZE);
        check(0);
    }
    puts("test_bufpool: OK (hard bound, reserve, failures, concurrency, metadata, read headroom)");
    return 0;
}
