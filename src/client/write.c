#include "efs/busy_pace.h"
#include "efs/metrics.h"
#include "efs/settings.h"
#include "client_internal.h"
#include "rw_span.h"
#include "degraded_reason.h"
#include "put_window.h"
#include "put_phase.h"
#include "progress.h"
#include "put_full.h"
#include "sparse_metadata.h"
#include "efs/protocol.h"
#include "efs/network.h"
#include "efs/erasure.h"
#include "efs/checksum.h"
#include "efs/placement.h"
#include "efs/meta_apply.h"
#include "efs/wb_recovery.h"
#include "efs/writer_state.h"
#include "efs/publication.h"
#include "efs/put_ticket.h"
#include "efs/put_upload.h"
#include "efs/write_extent.h"
#include "efs/delegation.h"
#include "efs/pack_mapping.h"
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <fcntl.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <time.h>
#include <poll.h>
#if EFS_FAULTS
#include <signal.h>
#endif
#include <pthread.h>
#include <sys/stat.h>

/* U1 deterministic mounted schedule. Fault builds only; no wait under a
 * cache/table mutex. A one-shot file names "phase ci fifo [ino]" (with ino, only that inode's chunk). The controller
 * writes one byte to release (L: EFS_ERR_IO, the others EFS_OK); poll shares the caller's existing deadline. */
#if EFS_FAULTS
static int u1_fault_hold(const char *phase, efs_ino_t ino, uint32_t ci)
{
    const char *path = getenv("EFS_FAULT_U1_HOLD");
    char selected[32], fifo[512], ready[544];
    unsigned target;
    unsigned long long only_ino;
    FILE *f = path ? fopen(path, "r") : NULL;
    if (!f)
        return EFS_OK;
    int got = fscanf(f, "%31s %u %511s %llu", selected, &target, fifo, &only_ino);
    fclose(f);
    int match = got == 3 || (got == 4 && only_ino == (unsigned long long)ino);
    if (!match || strcmp(selected, phase) || target != ci || unlink(path))
        return EFS_OK;
    int fd = open(fifo, O_RDWR | O_NONBLOCK);
    if (fd < 0)
        return EFS_ERR_IO;
    if (snprintf(ready, sizeof(ready), "%s.ready", fifo) >= (int)sizeof(ready)) {
        close(fd);
        return EFS_ERR_INVAL;
    }
    int mark = open(ready, O_CREAT | O_EXCL | O_WRONLY, 0600);
    if (mark < 0) {
        close(fd);
        return EFS_ERR_IO;
    }
    close(mark);
    fprintf(stderr, "u1-held phase=%s ino=%llu ci=%u\n", phase,
            (unsigned long long)ino, ci);
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    uint64_t end = (uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000 + 8000;
    uint64_t outer = efs_client_rpc_deadline_ms();
    if (outer && outer < end)
        end = outer;
    int rc = EFS_ERR_BUSY;
    for (;;) {
        clock_gettime(CLOCK_MONOTONIC, &now);
        uint64_t ms = (uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
        if (ms >= end)
            break;
        struct pollfd pfd = { fd, POLLIN, 0 };
        int n = poll(&pfd, 1, (int)(end - ms));
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            break;
        char byte;
        if (read(fd, &byte, 1) == 1) {
            rc = byte == 'L' ? EFS_ERR_IO : EFS_OK;
            break;
        }
    }
    close(fd);
    fprintf(stderr, "u1-released phase=%s ino=%llu ci=%u rc=%d\n", phase,
            (unsigned long long)ino, ci, rc);
    return rc;
}

int efs_fault_delegation_hold(const char *phase, efs_ino_t ino)
{
    return u1_fault_hold(phase, ino, 0);
}

/* K388: logs each WRITE request and holds the one that starts in MiB `mib` of its file, before it is admitted. */
/* K388: "write-request <n> <fifo> [ino]" holds WRITE number n (from 0) that this mount got for one inode since the file
 * was armed: two requests of one unaligned write() start in the same MiB, so an offset cannot name the second. Once
 * such a file has been seen every WRITE is logged; the order test reads them after the one-shot file is gone. */
void efs_fault_write_hold(efs_ino_t ino, uint32_t mib)
{
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    static efs_ino_t counted;
    static uint32_t next;
    static int seen;
    const char *path = getenv("EFS_FAULT_U1_HOLD");
    char phase[32] = "";
    if (!path)
        return;
    pthread_mutex_lock(&mu);
    FILE *f = fopen(path, "r");
    int armed = f && fscanf(f, "%31s", phase) == 1 && !strcmp(phase, "write-request");
    if (f)
        fclose(f);
    if (armed && ino != counted) {
        counted = ino;
        next = 0;
    }
    uint32_t n = armed ? next++ : 0;
    if (!armed)
        counted = 0;
    seen |= armed;
    int log = seen;
    pthread_mutex_unlock(&mu);
    if (log)
        fprintf(stderr, "write-request ino=%llu mib=%u\n", (unsigned long long)ino, mib);
    if (armed)
        (void)u1_fault_hold("write-request", ino, n);
}

static int u1_fault_patch_refused(efs_ino_t ino, uint32_t ci)
{
    const char *path = getenv("EFS_FAULT_U1_PATCH_REFUSE");
    unsigned target;
    FILE *f = path ? fopen(path, "r") : NULL;
    if (!f)
        return 0;
    int match = fscanf(f, "%u", &target) == 1;
    fclose(f);
    if (!match || target != ci || unlink(path))
        return 0;
    fprintf(stderr, "u1-patch-refused ino=%llu ci=%u\n",
            (unsigned long long)ino, ci);
    return 1;
}

/* K249 mounted case: set around the slot flush's upload only (dcache_flush_slot_inner_budgeted), so the "slot-put"
 * hold in dcache_put_now_budgeted reaches no other uploader. */
static __thread int t_slot_put;
#endif

/* D27 registry. Cache shard locks may take this mutex; never the reverse.
 * Nodes survive description close while a stalled record still owns bytes. */
#define WB_ERROR_BUCKETS 256
struct wb_inode_error {
    efs_ino_t ino;
    struct efs_wb_error_state state;
    uint64_t descriptions;
    uint64_t given_up; /* unresolved errors of records given up behind a recorded lost byte */
    struct wb_inode_error *next;
};
struct efs_wb_description {
    struct wb_inode_error *inode;
    uint64_t cursor;
};

/* Named test seams delegate to the shared client geometry rules. */
static uint32_t data_chunk_size(void)
{
    return efs_client_chunk_size();
}

static pthread_mutex_t g_wb_error_mu = PTHREAD_MUTEX_INITIALIZER;
static struct wb_inode_error *g_wb_errors[WB_ERROR_BUCKETS];

static struct wb_inode_error *wb_error_get(efs_ino_t ino, int create)
{
    unsigned b = ino % WB_ERROR_BUCKETS;
    struct wb_inode_error *n = g_wb_errors[b];
    for (; n; n = n->next)
        if (n->ino == ino)
            return n;
    if (!create)
        return NULL;
    n = calloc(1, sizeof(*n));
    if (n) {
        n->ino = ino;
        n->next = g_wb_errors[b];
        g_wb_errors[b] = n;
    }
    return n;
}

/* K459: files with unresolved > 0. Written under g_wb_error_mu only where that changes; write() reads it without the
 * mutex, so the ordinary path takes no lock. A give-up is counted before the REPORT releases the slot (dirty_mu) a
 * write() enters, so a write() that waited for it sees the count. */
static uint32_t g_wb_stalled_files;

static void wb_stalled_moved(const struct wb_inode_error *n, uint64_t was)
{
    if (!was != !n->state.unresolved)
        __atomic_add_fetch(&g_wb_stalled_files, was ? UINT32_MAX : 1, __ATOMIC_RELEASE);
}

static void wb_error_retire(struct wb_inode_error *n)
{
    if (n->descriptions || n->state.unresolved || n->state.unreported)
        return;
    struct wb_inode_error **p = &g_wb_errors[n->ino % WB_ERROR_BUCKETS];
    while (*p != n)
        p = &(*p)->next;
    *p = n->next;
    free(n);
}

struct efs_wb_description *efs_wb_description_open(efs_ino_t ino)
{
    struct efs_wb_description *d = calloc(1, sizeof(*d));
    if (!d)
        return NULL;
    pthread_mutex_lock(&g_wb_error_mu);
    d->inode = wb_error_get(ino, 1);
    if (d->inode) {
        ++d->inode->descriptions;
        d->cursor = efs_wb_error_sample(&d->inode->state);
    }
    pthread_mutex_unlock(&g_wb_error_mu);
    if (!d->inode) {
        free(d);
        return NULL;
    }
    return d;
}

void efs_wb_description_close(struct efs_wb_description *d)
{
    if (!d)
        return;
    pthread_mutex_lock(&g_wb_error_mu);
    --d->inode->descriptions;
    wb_error_retire(d->inode);
    pthread_mutex_unlock(&g_wb_error_mu);
    free(d);
}

int efs_wb_description_sync(struct efs_wb_description *d, int recovered_here)
{
    int error = 0;
    if (!d)
        return 0;
    pthread_mutex_lock(&g_wb_error_mu);
    error = efs_wb_error_sync(&d->inode->state, &d->cursor, recovered_here);
    pthread_mutex_unlock(&g_wb_error_mu);
    return error;
}

int efs_wb_inode_stalled(efs_ino_t ino)
{
    if (!__atomic_load_n(&g_wb_stalled_files, __ATOMIC_ACQUIRE))
        return 0;
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *n = wb_error_get(ino, 0);
    int stalled = n && n->state.unresolved;
    pthread_mutex_unlock(&g_wb_error_mu);
    return stalled;
}

/* The record's sequence; 0: no memory for the node, nothing is recorded. */
static uint64_t wb_error_record_add(efs_ino_t ino)
{
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *n = wb_error_get(ino, 1);
    uint64_t at = 0;
    if (n) {
        uint64_t was = n->state.unresolved;
        efs_wb_error_add(&n->state);
        wb_stalled_moved(n, was);
        at = n->state.sequence;
    }
    pthread_mutex_unlock(&g_wb_error_mu);
    return at;
}

/* A range refused by the cache is dropped. The writing fd gets the error from
 * write() itself and then EIO again at its next fsync/close; so does every
 * other description of this inode open at that moment, read-only ones included
 * (the double report is intended). A description opened later does not see it.
 * No node means no description is open to tell. */
/* K625: the file whose refused bytes this thread is dropping at its last release. No description is owed that loss:
 * each close() of a writer has said ENOSPC, and one opened since never had the bytes. */
static __thread efs_ino_t t_give_back_drop;

static void wb_error_record_lost(efs_ino_t ino)
{
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *n = wb_error_get(ino, 0);
    if (n && ino != t_give_back_drop)
        efs_wb_error_lose(&n->state);
    pthread_mutex_unlock(&g_wb_error_mu);
}

/* K459: the discard of a given-up copy while its give-up stands is that loss, recorded then: no second EIO for it.
 * Bytes a write() staged after the give-up are not that copy (wb_error_record_lost). */
static void wb_error_record_dropped(efs_ino_t ino)
{
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *n = wb_error_get(ino, 0);
    if (n && !n->given_up && ino != t_give_back_drop)
        efs_wb_error_lose(&n->state);
    pthread_mutex_unlock(&g_wb_error_mu);
}

/* K403: a give-up below the published size keeps nothing and leaves no lost byte, so the record its site added is
 * turned into one EIO per description open now, or opened before anyone is told. `at` is what the add returned: an
 * fsync() between the two has already told its description. */
static void wb_error_record_discarded(efs_ino_t ino, uint64_t at)
{
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *n = wb_error_get(ino, 0);
    if (n) {
        uint64_t was = n->state.unresolved;
        efs_wb_error_discard(&n->state, at);
        wb_stalled_moved(n, was);
        wb_error_retire(n); /* may free n */
    }
    pthread_mutex_unlock(&g_wb_error_mu);
}

/* The file is deleted: nobody can open it, so an unreported loss has no one left to go to. */
void efs_wb_error_forget(efs_ino_t ino)
{
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *n = wb_error_get(ino, 0);
    if (n) {
        n->state.unreported = 0;
        wb_error_retire(n);
    }
    pthread_mutex_unlock(&g_wb_error_mu);
}

/* Ends the given-up errors once no lost byte stands: a truncate removed it, possibly before the error was counted
 * here; a byte noted since keeps them for the next truncate. Caller holds g_wb_error_mu; n may be freed. */
static void wb_loss_settle(efs_ino_t ino, struct wb_inode_error *n)
{
    if (!n->given_up || efs_client_lost_byte(ino) != UINT64_MAX)
        return;
    uint64_t was = n->state.unresolved;
    while (n->given_up && efs_wb_error_resolve(&n->state))
        --n->given_up;
    n->given_up = 0;
    wb_stalled_moved(n, was);
    wb_error_retire(n);
}

/* The record just given up (its error is recorded) sits behind a lost byte a truncate can clear. */
static void wb_error_given_up(efs_ino_t ino)
{
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *n = wb_error_get(ino, 0);
    if (n && n->given_up < n->state.unresolved) {
        ++n->given_up;
        n->state.lost = n->state.sequence; /* no call that ends the error may hide it */
        wb_loss_settle(ino, n);
    }
    pthread_mutex_unlock(&g_wb_error_mu);
}

/* K201: a truncate removed the lost byte, so what was given up behind it no longer stands: write() and fsync() work
 * again. A descriptor that has not seen the loss still gets it once. */
void efs_wb_loss_cleared(efs_ino_t ino)
{
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *n = wb_error_get(ino, 0);
    if (n)
        wb_loss_settle(ino, n);
    pthread_mutex_unlock(&g_wb_error_mu);
}

/* K459: the REPORT ended the byte itself: a loss no call has reported outlives it, also with no descriptor open. */
/* K625: a loss the next fsync() or close() hears of, on a descriptor opened later too. */
static void wb_error_tell_next(efs_ino_t ino)
{
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *n = wb_error_get(ino, 1); /* the last release closed the descriptions: none is left */
    if (n) {
        efs_wb_error_lose(&n->state);
        n->state.unreported = 1;
    }
    pthread_mutex_unlock(&g_wb_error_mu);
}

static void wb_loss_ended(efs_ino_t ino)
{
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *n = wb_error_get(ino, 0);
    if (n && n->given_up && n->state.seen < n->state.lost)
        n->state.unreported = 1;
    pthread_mutex_unlock(&g_wb_error_mu);
    efs_wb_loss_cleared(ino);
}

static void wb_error_record_resolve(efs_ino_t ino)
{
    pthread_mutex_lock(&g_wb_error_mu);
    struct wb_inode_error *n = wb_error_get(ino, 0);
    if (n) {
        uint64_t was = n->state.unresolved;
        (void)efs_wb_error_resolve(&n->state);
        wb_stalled_moved(n, was);
        wb_error_retire(n);
    }
    pthread_mutex_unlock(&g_wb_error_mu);
}

static void dcache_cycle_sent(struct efs_chunk_rec *r, uint64_t seq);
static int dcache_cycle_verdict(efs_ino_t ino, uint32_t ci,
                                const struct efs_chunk_entry *ce,
                                uint64_t object_seq);


/* chunk_keys / chunks realloc under set/reserve. Lookups must hold idx_mu. */
static int export_chunk_exists(efs_ino_t ino, uint32_t ci, int *grow)
{
    pthread_mutex_lock(&g_client.idx_mu);
    int ok = (efs_export_get_chunk(&g_client.export, ino, ci, NULL) == 0);
    if (ok)
        *grow = efs_export_needs_chunk_grow(&g_client.export);
    pthread_mutex_unlock(&g_client.idx_mu);
    return ok;
}

static int export_chunk_copy(efs_ino_t ino, uint32_t ci, struct efs_chunk_entry *out)
{
    pthread_mutex_lock(&g_client.idx_mu);
    int rc = efs_export_get_chunk(&g_client.export, ino, ci, out);
    pthread_mutex_unlock(&g_client.idx_mu);
    return rc;
}

static void export_reserve_chunks_locked(uint64_t extra)
{
    efs_client_table_lock();
    pthread_mutex_lock(&g_client.idx_mu);
    (void)efs_export_reserve_chunks(&g_client.export, extra);
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_table_unlock();
}

static uint64_t dcache_base_gen_of(efs_ino_t ino, uint32_t ci, uint64_t fallback);
static int dcache_trace_on(void);
static int dcache_object_of(efs_ino_t ino, uint32_t ci, struct efs_chunk_rec *rec,
                             uint64_t *seq);
static int dcache_note_committed(efs_ino_t ino, uint32_t ci, uint64_t gen,
                                  uint64_t object_gen, uint64_t object_seq);
static int dcache_replay_stale_ex(efs_ino_t ino, uint32_t ci, int absent);
static int report_replay_stale(efs_ino_t ino);
struct dirty_snap;
static uint64_t report_snap_live(const struct dirty_snap *ds);
static uint64_t dcache_written_end(efs_ino_t ino, uint32_t ci);
static uint64_t dcache_object_seq_of(efs_ino_t ino, uint32_t ci);
static int dcache_identity_abandon(efs_ino_t ino, uint32_t ci, uint64_t gen,
                                   uint64_t seq);
static void dcache_given_up_drop(efs_ino_t ino, uint32_t ci, uint64_t gen, uint64_t seq);

static int dcache_pending_of(efs_ino_t ino, uint32_t ci);
static int dcache_retire_rejected(efs_ino_t ino, uint32_t ci, uint64_t object, uint64_t seq);
/* A unit the REPORT carries whole. */
struct unit_sent {
    efs_ino_t ino;
    uint32_t lo, hi;
    uint64_t version;
};
struct report_held {
    efs_ino_t ino;
    uint32_t ci;
    int gone; /* K201: discarded, not marked again: 1 past a given-up byte, 2 a member of a dead unit */
    int first; /* K201: its unit's first cut: counted as discarded with or without a cache entry */
};
static int report_units_shape(struct efs_chunk_rec *crecs, uint64_t *cseq, uint32_t *pcn,
                              struct unit_sent **sent, uint32_t *nsent,
                              struct report_held **held, uint32_t *nheld);
static void report_units_published(const struct unit_sent *sent, uint32_t nsent);
static uint32_t report_units_remark(const struct report_held *held, uint32_t nheld);
static int report_drop_chunk(efs_ino_t ino, uint32_t ci, int dead, uint32_t *chunks, uint64_t *bytes, uint32_t *kept);
static pthread_mutex_t g_unit_mu;
static int unit_kill(efs_ino_t ino, uint32_t ci, uint64_t *at, uint64_t *end);
static void report_cut_units(struct efs_chunk_rec *crecs, uint64_t *cseq, uint32_t *pcn,
                             const struct efs_ino_size_rec *irecs, uint32_t in,
                             struct report_held **held, uint32_t *nheld);
static uint32_t report_drop_rest(efs_ino_t ino, uint32_t *chunks, uint64_t *bytes, uint32_t *kept);
static void report_lost_ends(efs_ino_t only_ino, const struct dirty_snap *ds);
static int shared_take_back_chunk(efs_ino_t ino, uint32_t ci);
/* K236: entries marked taken_back, so that a write looks for one only while there is one. */
static unsigned g_taken_back;
static int unit_wait_idle(efs_ino_t ino);
static void unit_wake(void);
static uint64_t unit_change_gen(void);
static int unit_wait_change(uint64_t seen, struct efs_wait *w, int *slept);
/* While up, unit_begin refuses the writes that could keep a unit of ino from
 * becoming whole, and after unit_gate_cut every write that ends past floor.
 * On the stack of the REPORT's thread, whose record rec is. */
struct unit_gate {
    struct unit_gate *next;
    efs_ino_t ino;
    int up;
    int cut;
    uint64_t floor;
    uint64_t raised; /* order of raising */
    struct efs_watch watch;
};
static void unit_gate_raise(struct unit_gate *g, efs_ino_t ino);
static void unit_gate_drop(struct unit_gate *g);
static void unit_gate_cut(uint64_t floor);
static uint64_t g_unit_raised; /* gates raised so far, under g_unit_mu */
/* 0, or this thread's write() waits at a gate: only the gates raised before it
 * first waited hold it, so a stream of fsync()s cannot keep it out. */
static __thread uint64_t t_gate_seen;
/* The gate of the per-file REPORT this thread runs: unless cut, shape lifts it
 * as soon as it finds every unit of that file whole. */
static __thread struct unit_gate *t_unit_gate;
/* K190 piece C: records the thread's last report_dirty_ino_run applied; 0 after a run that published nothing. */
static __thread __attribute__((unused)) uint32_t t_run_progress;
static __thread __attribute__((unused)) int t_shape_capped; /* K190 piece C: the last shape held a whole file for the cap */

/* A pulled span-only row has no local PUT identity. Retain its report mark
 * only when local cache ownership proves there are bytes still to publish. */
static void report_retry_without_identity(efs_ino_t ino, uint32_t ci)
{
    if (dcache_pending_of(ino, ci))
        efs_client_mark_chunk_dirty(ino, ci);
}

/* Each new PUT owns a fresh object name: the admitted ticket's sequence
 * derives it (K13). A content-derived name could be republished after
 * supersession while an older GC record still names it. Retries of this
 * PUT retain its ticket and name. */

/* Last successful PUT, independent of dcache_find (which requires e->data).
 * GETCHUNKS/apply_chunk_recs must not be the source of REPORT mappings —
 * that is how a ftruncate stub gen was republished and remount DECODE'd.
 *
 * This table holds every PUT this client has not yet seen committed, so
 * it is a real hash table, not a direct-mapped cache. The direct-mapped
 * version (4096, then 65536 slots) lost an entry on every collision; the
 * REPORT rec builder then fell back to the staging table's nodes, and a
 * STALE-round repull (apply_chunk_recs) had just overwritten those with
 * the SERVER's row — nodes 0,0,0 for a span-only chunk a peer had
 * published first. That rec was INVAL at the server ("skipping rec",
 * reply OK), the client marked it committed, and the bytes were gone:
 * 9x4 IOR hard, 31k chunks per client, ~100 client-boundary pieces of
 * shared chunks per run read back as zeros (Sep 30 2026,
 * results/io500/20260930-104500-rdma). An entry is dropped when the
 * REPORT that carried it returns OK (putid_drop), so the table is bounded
 * by the unpublished set. */
struct put_id {
    efs_ino_t ino; /* 0 = empty, PUTID_TOMB = deleted */
    uint32_t ci;
    uint64_t gen;
    uint64_t seq; /* dcache snapshot seq of this PUT (0 = unordered) */
    uint64_t delegation_grant;
    uint64_t span_base_gen; /* immutable base observed by this span's PUT */
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    uint8_t cks[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
    uint32_t delta_off;
    uint32_t delta_len; /* 0 = this PUT is a full-chunk image */
    uint32_t delta_base_n;
    uint64_t delta_base_seq;
    uint64_t publish_epoch;
    uint32_t publish_flags;
    uint32_t own_run; /* K631: efs_chunk_entry.own_run of this image */
    /* The admitted ticket that names gen (K13); REPORT carries it. */
    uint64_t put_seq;
    uint64_t file_generation;
    uint32_t put_fragment_len;
    uint32_t put_member_mask;
};
#define PUTID_TOMB ((efs_ino_t)~0ull)
#define PUTID_MIN 65536u
static struct put_id *g_putid;
static uint64_t g_putid_mask;   /* capacity - 1 (capacity is a power of 2) */
static uint64_t g_putid_live;   /* entries with a real ino */
static uint64_t g_putid_used;   /* live + tombstones */
static pthread_mutex_t g_putid_mu = PTHREAD_MUTEX_INITIALIZER;

static uint64_t putid_hash(efs_ino_t ino, uint32_t ci)
{
    uint64_t h = ((uint64_t)ino * 1315423911ull) ^ ((uint64_t)ci << 1);

    h *= 0x9E3779B97F4A7C15ull;
    return h ^ (h >> 29);
}

/* Caller holds g_putid_mu. Live entry for (ino, ci) or NULL. */
static struct put_id *putid_find(efs_ino_t ino, uint32_t ci)
{
    uint64_t i, n;

    if (!g_putid)
        return NULL;
    i = putid_hash(ino, ci) & g_putid_mask;
    for (n = 0; n <= g_putid_mask; n++) {
        struct put_id *p = &g_putid[i];

        if (p->ino == 0)
            return NULL;
        if (p->ino == ino && p->ci == ci)
            return p;
        i = (i + 1) & g_putid_mask;
    }
    return NULL;
}

/* Caller holds g_putid_mu. Rebuild at `cap` slots without tombstones. */
static int putid_rehash(uint64_t cap)
{
    struct put_id *nt = calloc(cap, sizeof(*nt));
    uint64_t i;

    if (!nt)
        return -1;
    for (i = 0; g_putid && i <= g_putid_mask; i++) {
        struct put_id *p = &g_putid[i];
        uint64_t j;

        if (p->ino == 0 || p->ino == PUTID_TOMB)
            continue;
        j = putid_hash(p->ino, p->ci) & (cap - 1);
        while (nt[j].ino)
            j = (j + 1) & (cap - 1);
        nt[j] = *p;
    }
    free(g_putid);
    g_putid = nt;
    g_putid_mask = cap - 1;
    g_putid_used = g_putid_live;
    return 0;
}

/* Caller holds g_putid_mu. Slot for a new (ino, ci): first tombstone or
 * empty on its probe path. Grows at 1/2 live, sweeps tombstones at 3/4
 * used. NULL only on NOMEM. */
static struct put_id *putid_insert_slot(efs_ino_t ino, uint32_t ci)
{
    uint64_t i, n;
    struct put_id *tomb = NULL;

    if (!g_putid && putid_rehash(PUTID_MIN) != 0)
        return NULL;
    if ((g_putid_live + 1) * 2 > g_putid_mask + 1) {
        if (putid_rehash((g_putid_mask + 1) * 2) != 0)
            return NULL;
    } else if ((g_putid_used + 1) * 4 > (g_putid_mask + 1) * 3) {
        if (putid_rehash(g_putid_mask + 1) != 0)
            return NULL;
    }
    i = putid_hash(ino, ci) & g_putid_mask;
    for (n = 0; n <= g_putid_mask; n++) {
        struct put_id *p = &g_putid[i];

        if (p->ino == 0) {
            if (tomb)
                return tomb;
            g_putid_used++;
            return p;
        }
        if (p->ino == PUTID_TOMB && !tomb)
            tomb = p;
        i = (i + 1) & g_putid_mask;
    }
    return tomb;
}

/* Record only if this PUT's snapshot is at least as new as the recorded
 * one for the same chunk (see dcache_ent.object_seq). */
static void putid_note(efs_ino_t ino, uint32_t ci, uint64_t gen, uint64_t seq,
                      const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                      const uint8_t cks[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                      uint32_t delta_off, uint32_t delta_len,
                      uint32_t delta_base_n, uint64_t delta_base_seq,
                      const struct efs_chunk_entry *obs, uint64_t span_base_gen,
                      const struct efs_put_ticket *ticket)
{
    struct put_id *p;
    uint64_t superseded = 0;

    if (!ino || !gen || ino == PUTID_TOMB || !ticket || ticket->object != gen)
        return;
    /* K38: the slot refuses an older snapshot whose PUT lands last
     * (put-SKIP-old). Once the newer snapshot's REPORT had dropped its
     * entry, this table took the older span back, with a span base the
     * newer commit had superseded, and every REPORT re-sent it STALE
     * (orcd-mini ior hard, Oct 25). The newer snapshot carries its bytes. */
    if (seq && dcache_object_seq_of(ino, ci) > seq) {
        efs_client_put_done(ino, ci, gen);
        return;
    }
    pthread_mutex_lock(&g_putid_mu);
    p = putid_find(ino, ci);
    if (p && seq && p->seq && seq < p->seq) {
        pthread_mutex_unlock(&g_putid_mu);
        return;
    }
    if (p && p->gen != gen)
        superseded = p->gen;
    if (!p) {
        p = putid_insert_slot(ino, ci);
        if (!p) {
            static int said;

            if (!said) {
                said = 1;
                fprintf(stderr, "efs: putid table NOMEM at %llu live\n",
                        (unsigned long long)g_putid_live);
            }
            pthread_mutex_unlock(&g_putid_mu);
            return;
        }
        g_putid_live++;
    }
    p->ino = ino;
    p->ci = ci;
    p->gen = gen;
    p->seq = seq;
    p->span_base_gen = span_base_gen;
    memcpy(p->nodes, nodes, sizeof(p->nodes));
    memcpy(p->cks, cks, sizeof(p->cks));
    p->delta_off = delta_off;
    p->delta_len = delta_len;
    p->delta_base_n = delta_base_n;
    p->delta_base_seq = delta_base_seq;
    p->own_run = obs ? obs->own_run : 0;
    p->publish_epoch = obs ? obs->read_view.fence_epoch : 0;
    p->publish_flags = EFS_CHUNK_REC_F_FRESH_OBJECT |
        (obs && obs->read_view.count ? EFS_CHUNK_REC_F_CAPTURED_EPOCH : 0);
    p->put_seq = ticket->id.seq;
    p->delegation_grant = ticket->delegation_grant;
    p->file_generation = ticket->inode_gen;
    p->put_fragment_len = ticket->fragment_len;
    p->put_member_mask = ticket->member_mask;
    pthread_mutex_unlock(&g_putid_mu);
    /* No REPORT carries the superseded object any more (K13 settle). */
    efs_client_put_done(ino, ci, superseded);
}

/* Ticket fields of one REPORT record. */
static void rec_ticket(struct efs_chunk_rec *rec, uint64_t put_seq, uint64_t file_generation,
                       uint32_t fragment_len, uint32_t member_mask)
{
    rec->put_seq = put_seq;
    rec->file_generation = file_generation;
    rec->put_fragment_len = fragment_len;
    rec->put_member_mask = member_mask;
    rec->written_len = 0; /* report_claim_sizes sets it */
}

static int putid_fill(efs_ino_t ino, uint32_t ci, struct efs_chunk_rec *rec,
                       uint64_t *seq)
{
    struct put_id *p;
    int hit = 0;

    if (!ino || !rec)
        return 0;
    pthread_mutex_lock(&g_putid_mu);
    p = putid_find(ino, ci);
    if (p && p->gen) {
        memcpy(rec->nodes, p->nodes, sizeof(rec->nodes));
        memcpy(rec->checksums, p->cks, sizeof(rec->checksums));
        rec->chunk_generation = p->gen;
        if (seq) *seq = p->seq;
        rec->delta_off = p->delta_off;
        rec->delta_len = p->delta_len;
        /* K500: the entry's base_gen moves on (a second flush's fetch, a whole-chunk write()) while this object is
         * still unreported. The CAS base comes from the PUT that built the object, never from the entry. */
        rec->base_gen = p->span_base_gen;
        rec->delta_base_n = p->delta_base_n;
        rec->delta_base_seq = p->delta_base_seq;
        rec->publish_epoch = p->publish_epoch;
        rec->publish_flags = p->publish_flags;
        rec->delegation_grant = p->delegation_grant;
        rec_ticket(rec, p->put_seq, p->file_generation, p->put_fragment_len,
                   p->put_member_mask);
        hit = 1;
    }
    pthread_mutex_unlock(&g_putid_mu);
    return hit;
}

/* 1 when the staging table's object `gen` for (ino, ci) is this client's
 * own PUT that no REPORT has confirmed yet: its row may legitimately be
 * absent on the host, and the entry is the only record of the PUT. */
int efs_client_putid_owns(efs_ino_t ino, uint32_t ci, uint64_t gen)
{
    struct efs_chunk_rec obj;
    uint64_t seq = 0;

    (void)gen;
    if (!ino)
        return 0;
    /* The STALE classifier's identity sources, in its order. */
    memset(&obj, 0, sizeof(obj));
    return putid_fill(ino, ci, &obj, &seq) || dcache_object_of(ino, ci, &obj, &seq);
}

/* The host committed object `gen` for (ino, ci) (gen 0: the chunk is
 * gone, e.g. truncated). A newer PUT of the same chunk keeps its entry. */
static void putid_drop(efs_ino_t ino, uint32_t ci, uint64_t gen)
{
    struct put_id *p;

    if (!ino)
        return;
    uint64_t dropped = 0;
    pthread_mutex_lock(&g_putid_mu);
    p = putid_find(ino, ci);
    if (p && (gen == 0 || p->gen == gen)) {
        dropped = p->gen;
        p->ino = PUTID_TOMB;
        p->gen = 0;
        g_putid_live--;
    }
    pthread_mutex_unlock(&g_putid_mu);
    efs_client_put_done(ino, ci, dropped);
}

static void putid_drop_snapshot(efs_ino_t ino, uint32_t ci, uint64_t gen,
                                 uint64_t seq)
{
    int dropped = 0;
    pthread_mutex_lock(&g_putid_mu);
    struct put_id *p = putid_find(ino, ci);
    if (p && p->gen == gen && p->seq == seq) {
        p->ino = PUTID_TOMB;
        p->gen = 0;
        g_putid_live--;
        dropped = 1;
    }
    pthread_mutex_unlock(&g_putid_mu);
    if (dropped) efs_client_put_done(ino, ci, gen);
}

/* The REPORT rec builder had neither a putid nor a dcache object for a
 * dirty chunk and is about to use the staging table's mapping. That
 * mapping may be the server's row (a repull), not this client's PUT. */
static void putid_miss_note(efs_ino_t ino, uint32_t ci,
                            const efs_node_id_t nodes[EFS_NUM_FRAGMENTS])
{
    static uint64_t n, last_ms;
    uint64_t now;
    struct timespec ts;

    uint64_t count = __sync_add_and_fetch(&n, 1);
    clock_gettime(CLOCK_MONOTONIC, &ts);
    now = (uint64_t)ts.tv_sec * 1000ull + (uint64_t)ts.tv_nsec / 1000000ull;
    uint64_t previous = __sync_val_compare_and_swap(&last_ms, 0, 0);
    if (now - previous < 1000ull ||
        !__sync_bool_compare_and_swap(&last_ms, previous, now))
        return;
    fprintf(stderr,
            "efs: report rec ino=%llu ci=%u rejected unowned staging observation "
            "nodes=%u,%u,%u (putid miss, n=%llu)\n",
            (unsigned long long)ino, ci, nodes[0], nodes[1], nodes[2],
            (unsigned long long)count);
}

/* Both initial and STALE-rebuilt REPORTs use the same ownership rule.
 * Nonzero nodes in a fetched table are observations, never PUT evidence. */
static int report_fill_owned(efs_ino_t ino, uint32_t ci,
                             struct efs_chunk_rec *rec, uint64_t *seq,
                             const efs_node_id_t observed[EFS_NUM_FRAGMENTS])
{
    if (putid_fill(ino, ci, rec, seq) || dcache_object_of(ino, ci, rec, seq))
        return 1;
    putid_miss_note(ino, ci, observed);
    report_retry_without_identity(ino, ci);
    return 0;
}

/* K88: a chunk written through client_write_run has no dcache slot, so
 * nothing remembers that a REPORT already committed its earlier image. The
 * next image of that chunk (same writer, a superset of the first) still
 * says base=0, loses to its own earlier REPORT (a background one while the
 * writer was mid-chunk) and every retry is identical. Remember the full
 * image the host committed, per (inode, chunk) and FileID, and use it as the
 * CAS base of the next base=0 record. One REPORT notes every chunk it
 * committed, in dirty-table order, so each chunk needs its own slot (K88 Task
 * DK: the old slot dropped the chunk index and a sibling's note replaced the
 * hint). Bounded: 4096 slots of 32 bytes (128 KiB, as before), direct-mapped;
 * a file's chunks take consecutive slots, so up to 4096 chunks of one file
 * never evict each other, and a new note evicts the slot's older hint, which
 * only forgets (the pre-K88 behaviour). A hint matters only between a commit
 * and the writer's next REPORT of that chunk. A recreate changes the FileID
 * and so ignores it; a truncate keeps the FileID and its sweep removes the
 * row, so a hint can outlive its base: the pull of a partial image's merge
 * base retires it when the row is absent (K190), and cbase_reconcile on the
 * first STALE repull that disproves it (K38). */
#define CBASE_SLOTS 4096
/* K631: how far each sent record's image reaches, by its object, for the note of its commit. An object is one PUT's
 * (efs_meta_candidate_gen), so a generation never comes back with other bytes. A collision only forgets. */
static struct { uint64_t gen; uint32_t len; } g_sent_len[CBASE_SLOTS];
static struct { efs_ino_t ino; uint32_t ci, len; uint64_t gen, file_gen; }
    g_cbase[CBASE_SLOTS];

static uint32_t cbase_slot(efs_ino_t ino, uint32_t ci)
{
    return (uint32_t)(((ino * 0x9E3779B97F4A7C15ULL) >> 40) + ci) % CBASE_SLOTS;
}

static void cbase_note(const struct efs_chunk_rec *r)
{
    if (!r->ino || r->delta_len || !r->chunk_generation || !r->file_generation)
        return;
    uint32_t s = cbase_slot(r->ino, r->chunk_index);
    pthread_mutex_lock(&g_putid_mu);
    g_cbase[s].ino = r->ino;
    g_cbase[s].ci = r->chunk_index;
    g_cbase[s].len = g_sent_len[r->chunk_generation % CBASE_SLOTS].gen == r->chunk_generation
                         ? g_sent_len[r->chunk_generation % CBASE_SLOTS].len
                         : data_chunk_size(); /* unknown: as far as a chunk goes */
    g_cbase[s].gen = r->chunk_generation;
    g_cbase[s].file_gen = r->file_generation;
    pthread_mutex_unlock(&g_putid_mu);
}

static void cbase_apply(struct efs_chunk_rec *r)
{
    if (r->delta_len || !r->file_generation)
        return;
    uint32_t s = cbase_slot(r->ino, r->chunk_index);
    pthread_mutex_lock(&g_putid_mu);
    /* K631: the remembered base only for an image that replaces everything it holds with the program's own bytes: a run
     * from 0 reaching at least as far. Any other byte is assumed (zeros for "no row", a tail not carried). */
    const struct put_id *p = putid_find(r->ino, r->chunk_index);
    const uint32_t run = p && p->gen == r->chunk_generation ? p->own_run : 0;
    g_sent_len[r->chunk_generation % CBASE_SLOTS].gen = r->chunk_generation;
    g_sent_len[r->chunk_generation % CBASE_SLOTS].len = run ? run : data_chunk_size();
    if (r->base_gen == 0 && run && run >= g_cbase[s].len &&
        g_cbase[s].ino == r->ino && g_cbase[s].ci == r->chunk_index &&
        g_cbase[s].file_gen == r->file_generation &&
        g_cbase[s].gen != r->chunk_generation)
        r->base_gen = g_cbase[s].gen;
    pthread_mutex_unlock(&g_putid_mu);
}

/* K38 (`pub-stale why=image-base`): a successful repull disproved the base
 * this sent record used. Forget only that exact hint: a newer commit noted
 * meanwhile wins, and a failed pull proves nothing (the caller has none). */
static void cbase_reconcile(const struct efs_chunk_rec *sent, uint64_t observed)
{
    uint32_t s = cbase_slot(sent->ino, sent->chunk_index);
    pthread_mutex_lock(&g_putid_mu);
    if (g_cbase[s].ino == sent->ino && g_cbase[s].ci == sent->chunk_index &&
        g_cbase[s].file_gen == sent->file_generation &&
        g_cbase[s].gen == sent->base_gen && g_cbase[s].gen != observed)
        memset(&g_cbase[s], 0, sizeof(g_cbase[s]));
    pthread_mutex_unlock(&g_putid_mu);
}

/* The hinted generation of (ino, ci), 0 none; a hint of generation `drop` is forgotten. */
static uint64_t cbase_hint(efs_ino_t ino, uint32_t ci, uint64_t drop)
{
    uint32_t s = cbase_slot(ino, ci);
    uint64_t gen = 0;
    pthread_mutex_lock(&g_putid_mu);
    if (g_cbase[s].ino == ino && g_cbase[s].ci == ci) {
        gen = g_cbase[s].gen;
        if (drop && gen == drop)
            memset(&g_cbase[s], 0, sizeof(g_cbase[s]));
    }
    pthread_mutex_unlock(&g_putid_mu);
    return gen;
}

static void now_ns(uint64_t *sec, uint32_t *nsec)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    *sec = (uint64_t)ts.tv_sec;
    *nsec = (uint32_t)ts.tv_nsec;
}

static uint64_t pack_dirty_chunk(efs_ino_t ino, uint32_t chunk_index)
{
    uint64_t k = ino ^ ((uint64_t)chunk_index * 0x9E3779B97F4A7C15ULL);
    return k ? k : 1;
}

static int dirty_set_ensure(uint64_t **keys, uint64_t *mask, uint64_t count)
{
    if (*keys && count * 2 <= *mask + 1)
        return 0;
    uint64_t old_mask = *mask;
    uint64_t *old_keys = *keys;
    uint64_t cap = 16;
    while (cap < (count ? count * 4 : 16))
        cap *= 2;
    uint64_t *nk = calloc(cap, sizeof(uint64_t));
    if (!nk)
        return -1;
    *keys = nk;
    *mask = cap - 1;
    if (old_keys) {
        for (uint64_t i = 0; i <= old_mask; i++) {
            uint64_t k = old_keys[i];
            if (!k)
                continue;
            uint64_t j = k & *mask;
            while ((*keys)[j] != 0)
                j = (j + 1) & *mask;
            (*keys)[j] = k;
        }
        free(old_keys);
    }
    return 0;
}

static void dirty_set_put(uint64_t *keys, uint64_t mask, uint64_t key, uint64_t *count)
{
    if (!keys || mask == 0 || key == 0)
        return;
    uint64_t i = key & mask;
    for (uint64_t n = 0; n <= mask; n++) {
        if (keys[i] == 0) {
            keys[i] = key;
            (*count)++;
            return;
        }
        if (keys[i] == key)
            return;
        i = (i + 1) & mask;
    }
}

static int dirty_set_has(const uint64_t *keys, uint64_t mask, efs_ino_t ino)
{
    if (!keys || !mask)
        return 0;
    uint64_t i = (uint64_t)ino & mask;
    for (uint64_t n = 0; n <= mask; n++) {
        if (keys[i] == 0)
            return 0;
        if (keys[i] == (uint64_t)ino)
            return 1;
        i = (i + 1) & mask;
    }
    return 0;
}

/* W41 (decided, Oct 2 2026): the live dirty state is one record per
 * inode, so a REPORT detaches one inode's marks and leaves every other
 * inode's in place. Before, one process-wide set was detached whole on
 * every REPORT (an fsync of file A re-marked every other file's chunks
 * one by one under dirty_mu) and one `report_mu` serialized every
 * REPORT: a 16-stream dd's close() waited 74.6 s behind the other
 * streams' publishes, and a file looping on STALE held every other
 * close. Records live under g_client.dirty_mu. */
struct ino_dirty {
    efs_ino_t ino;
    uint64_t *chunk_keys, chunk_mask, chunk_count; /* dedupe set */
    efs_ino_t *chunk_inos;                          /* parallel arrays */
    uint32_t *chunk_idxs;
    uint64_t chunk_cap;
    int ino_marked;   /* the row (size/mtime) needs an irec */
    uint64_t since_ms; /* oldest unpublished mark, monotonic */
    unsigned landed;  /* D24: landed PUTs since this inode's last kick */
    /* A chunk landed while this record existed (report_idle_ask). A REPORT
     * takes the record, so after one began that means: since then. */
    unsigned char arrived;
    struct ino_dirty *next;
};
#define IDIRTY_BUCKETS 4096
static struct ino_dirty *g_idirty[IDIRTY_BUCKETS];
static uint64_t g_idirty_n; /* records */

static struct ino_dirty *idirty_find(efs_ino_t ino)
{
    struct ino_dirty *r = g_idirty[(uint64_t)ino % IDIRTY_BUCKETS];

    while (r && r->ino != ino)
        r = r->next;
    return r;
}

static struct ino_dirty *idirty_get(efs_ino_t ino)
{
    struct ino_dirty *r = idirty_find(ino);

    if (r)
        return r;
    r = calloc(1, sizeof(*r));
    if (!r)
        return NULL;
    r->ino = ino;
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    r->since_ms = (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
    r->next = g_idirty[(uint64_t)ino % IDIRTY_BUCKETS];
    g_idirty[(uint64_t)ino % IDIRTY_BUCKETS] = r;
    g_idirty_n++;
    return r;
}

/* REPORT record budget admissions, set up with the publication slots below. */
static struct efs_line report_room;

/* Unlink and free a record. Clear any transferred array pointer first,
 * retaining the counts until the live dirty totals are debited. */
static void idirty_free(struct ino_dirty *r)
{
    struct ino_dirty **pp = &g_idirty[(uint64_t)r->ino % IDIRTY_BUCKETS];

    while (*pp && *pp != r)
        pp = &(*pp)->next;
    if (*pp)
        *pp = r->next;
    if (r->ino_marked && g_client.dirty_ino_count)
        g_client.dirty_ino_count--;
    if (g_client.dirty_chunk_count >= r->chunk_count)
        g_client.dirty_chunk_count -= r->chunk_count;
    else
        g_client.dirty_chunk_count = 0;
    free(r->chunk_keys);
    free(r->chunk_inos);
    free(r->chunk_idxs);
    free(r);
    if (g_idirty_n)
        g_idirty_n--;
    efs_line_wake(&report_room); /* fewer records in use */
}

static void dirty_sets_clear(void)
{
    for (size_t b = 0; b < IDIRTY_BUCKETS; b++)
        while (g_idirty[b])
            idirty_free(g_idirty[b]);
    g_client.dirty_ino_count = 0;
    g_client.dirty_chunk_count = 0;
    g_idirty_n = 0;
}

void efs_client_dirty_sets_free(void)
{
    dirty_sets_clear();
}

/* The inodes a REPORT is currently publishing (W41: one slot per
 * in-flight REPORT; a whole-set REPORT parks its snapshot's ino set, a
 * per-inode REPORT parks the ino). dirty_snap_save_locked detaches the
 * live marks the moment a report starts, so without this an inode looks
 * clean from snapshot until the owner has actually applied the size --
 * and lookup_walk would then serve the owner's older size while this
 * client still holds the newer one. A second REPORT of an inode that is
 * in flight waits here (sync) or leaves it for the next kick (async), so
 * two REPORTs never carry the same chunk. Guarded by g_client.dirty_mu;
 * pub_cv is broadcast when a slot is released.
 *
 * Two waits. For an inode that is held: on pub_cv, in order of arrival, ended by
 * a lack of progress of the holders. For a free slot: first come, first served
 * in pub_room, renewed by the holders' progress. Holders with a wait scope are
 * followed. */
#define PUB_SLOTS 64
struct pub_slot {
    int used;
    unsigned acceptors; /* writes installing bodies and their logical EOF */
    unsigned exclusive; /* prepared append: no other body admission */
    unsigned wanted;    /* a caller waited while this slot held its file */
    efs_ino_t ino;       /* single-inode REPORT */
    uint64_t *keys;      /* whole-set REPORT: alias of ds->ino_keys */
    uint64_t mask;
    uint64_t pressure_records, since_ms;
    uint64_t files; /* whole-set REPORT: the files in its snapshot (K190 piece C: the unmount counts what is not stored) */
};
/* On the stack of a caller waiting for an inode's publication. */
struct pub_queued {
    struct pub_queued *next;
    efs_ino_t ino;
    int report;
    uint64_t moved_ms; /* a holder left, or one ahead was served */
};
static struct pub_slot pub_slots[PUB_SLOTS];
static struct efs_cv pub_cv = EFS_CV_INIT;
static struct efs_watch pub_held[PUB_SLOTS], pub_work[PUB_SLOTS];
static struct efs_line pub_room = EFS_LINE_INIT(pub_work, PUB_SLOTS);
static struct pub_queued *pub_queue;
/* Admissions to the REPORT record budget, first come, first served. */
static struct efs_line report_room = EFS_LINE_INIT(NULL, 0);

static int pub_slot_holds(int i, efs_ino_t ino)
{
    return pub_slots[i].used && (pub_slots[i].ino == ino ||
           dirty_set_has(pub_slots[i].keys, pub_slots[i].mask, ino));
}

/* K236 (D53, D74): the files with a shared-mode write() in progress, under dirty_mu. A background REPORT leaves such a
 * file to its caller: what the call staged is published by the call's own REPORT or discarded by it
 * (efs_dcache_take_back), never sent by a drain between the call's failed REPORT and the discard.
 * No call runs unlisted: with every cell taken a call waits for one as every wait of the operation does (D64),
 * and without one it stages nothing. */
#define SHARED_CALLS 64
static efs_ino_t g_shared_call[SHARED_CALLS];
static struct efs_cv g_shared_call_free = EFS_CV_INIT;
/* The listed call of this thread. A close(), fsync() or truncate of another thread that waited for the file behind the
 * call's failed REPORT runs before the discard: its REPORT leaves the call's records alone as well. */
static __thread efs_ino_t t_shared_call;

static int shared_call_locked(efs_ino_t ino)
{
    for (int i = 0; ino && i < SHARED_CALLS; i++)
        if (g_shared_call[i] == ino)
            return 1;
    return 0;
}

/* The cell to pass back at the call's end, or -1: none came free and the call must stage nothing. */
int efs_dcache_shared_write_begin(efs_ino_t ino)
{
    struct efs_wait w;
    int cell = -1, rc = EFS_OK;
    efs_wait_begin(&w);
    pthread_mutex_lock(&g_client.dirty_mu);
    while (rc == EFS_OK) {
        for (int i = 0; i < SHARED_CALLS && cell < 0; i++)
            if (!g_shared_call[i]) {
                g_shared_call[i] = ino;
                cell = i;
            }
        if (cell >= 0)
            break;
        rc = efs_wait_cond(&w, &g_shared_call_free, &g_client.dirty_mu, NULL, 0);
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
    efs_wait_end(&w, NULL);
    if (cell >= 0)
        t_shared_call = ino;
    return cell;
}

void efs_dcache_shared_write_end(int cell)
{
    if (cell < 0)
        return;
    pthread_mutex_lock(&g_client.dirty_mu);
    g_shared_call[cell] = 0;
    pthread_mutex_unlock(&g_client.dirty_mu);
    efs_cv_broadcast(&g_shared_call_free);
    t_shared_call = 0;
}

/* Caller holds dirty_mu. */
static int pub_has_locked(efs_ino_t ino)
{
    for (int i = 0; i < PUB_SLOTS; i++)
        if (pub_slot_holds(i, ino))
            return 1;
    return 0;
}

static int pub_full_locked(void)
{
    for (int i = 0; i < PUB_SLOTS; i++)
        if (!pub_slots[i].used)
            return 0;
    return 1;
}

static int pub_has_room(const void *arg)
{
    (void)arg;
    return !pub_full_locked();
}

/* K347: a REPORT without a wait scope (a background one) lends its slot this record, which each applied record
 * stamps: its waiters count 30 s from the last one, as behind a foreground holder. */
static __thread struct efs_progress *t_bg_report;

/* Caller holds dirty_mu. Returns the slot index, or -1 when all are in
 * use. */
static int pub_take_locked(efs_ino_t ino, uint64_t *keys, uint64_t mask)
{
    for (int i = 0; i < PUB_SLOTS; i++) {
        if (pub_slots[i].used)
            continue;
        pub_slots[i].used = 1;
        pub_slots[i].ino = ino;
        pub_slots[i].keys = keys;
        pub_slots[i].mask = mask;
        struct efs_progress *rec = efs_wait_record();
        if (!rec)
            rec = t_bg_report;
        if (rec) {
            efs_watch_set(&pub_held[i], rec, &pub_cv);
            efs_line_busy(&pub_room, (unsigned)i, rec);
        }
        return i;
    }
    return -1;
}

/* Caller holds dirty_mu: the slot's record may leave its scope after this. */
static void pub_unfollow_locked(int slot)
{
    efs_watch_drop(&pub_held[slot]);
    efs_line_idle(&pub_room, (unsigned)slot);
}

/* A holder of the slot left: those queued for what it holds moved. */
static void pub_moved_locked(int slot)
{
    uint64_t now = efs_wait_now_ms();
    for (struct pub_queued *q = pub_queue; q; q = q->next)
        if (pub_slot_holds(slot, q->ino))
            q->moved_ms = now;
}

/* K171: the files whose background REPORT found no slot, oldest first; each
 * slot freed asks for one, as nobody else does for an idle writer. A count above
 * PUB_SLOTS: too many to keep, ask for the whole set. Under dirty_mu. */
static efs_ino_t pub_missed[PUB_SLOTS];
static unsigned pub_missed_n;
static void meta_flush_queue(efs_ino_t ino, unsigned delay_ms);

static void pub_miss_locked(efs_ino_t ino)
{
    unsigned i = 0;
    if (pub_missed_n > PUB_SLOTS)
        return;
    while (i < pub_missed_n && pub_missed[i] != ino)
        i++;
    if (i < pub_missed_n)
        return;
    if (i < PUB_SLOTS)
        pub_missed[i] = ino;
    pub_missed_n++;
}

static void pub_ask_missed_locked(void)
{
    if (!g_client.meta_flush_started)
        return;
    if (pub_missed_n > PUB_SLOTS) {
        pub_missed_n = 0;
        meta_flush_queue(0, 10);
        return;
    }
    while (pub_missed_n) {
        efs_ino_t ino = pub_missed[0];
        memmove(pub_missed, pub_missed + 1,
                --pub_missed_n * sizeof(pub_missed[0]));
        /* A file published since takes no slot, so no later release would
         * follow from it: go on to the next. */
        if (!ino || idirty_find(ino)) {
            meta_flush_queue(ino, 10);
            return;
        }
    }
}

/* K171: the files whose REPORT failed and kept their records, oldest first. Nothing
 * says when the next may succeed except a REPORT that does: each of those asks for
 * one, while the one asked before is done. A count above PUB_SLOTS: too many to
 * keep, ask for the whole set. Under dirty_mu. */
static efs_ino_t pub_failed[PUB_SLOTS], pub_retrying;
static unsigned pub_failed_n;

static void pub_fail_locked(efs_ino_t ino)
{
    unsigned i = 0;
    if (pub_failed_n > PUB_SLOTS)
        return;
    while (i < pub_failed_n && pub_failed[i] != ino)
        i++;
    if (i < pub_failed_n)
        return;
    if (i < PUB_SLOTS)
        pub_failed[i] = ino;
    pub_failed_n++;
}

static void report_ask_failed(void)
{
    pthread_mutex_lock(&g_client.dirty_mu);
    if (g_client.meta_flush_started &&
        !(pub_retrying && (pub_has_locked(pub_retrying) || idirty_find(pub_retrying)))) {
        while (pub_failed_n) {
            efs_ino_t ino = 0;
            if (pub_failed_n > PUB_SLOTS) {
                pub_failed_n = 0;
            } else {
                ino = pub_failed[0];
                memmove(pub_failed, pub_failed + 1,
                        --pub_failed_n * sizeof(pub_failed[0]));
                if (!idirty_find(ino))
                    continue; /* published since */
            }
            pub_retrying = ino;
            meta_flush_queue(ino, 10);
            break;
        }
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
}

static void pub_free_locked(int slot)
{
    if (pub_retrying && pub_slot_holds(slot, pub_retrying))
        pub_retrying = 0;
    pub_moved_locked(slot);
    pub_unfollow_locked(slot);
    pub_slots[slot] = (struct pub_slot){0};
    efs_cv_broadcast(&pub_cv);
    efs_line_wake(&pub_room);
    efs_line_wake(&report_room);
    if (pub_missed_n)
        pub_ask_missed_locked();
}

/* Drop the alias. Must run before the snapshot array is freed or merged
 * back on every exit path, or ino_is_dirty reads freed memory. */
static void pub_release(int slot)
{
    if (slot < 0)
        return;
    pthread_mutex_lock(&g_client.dirty_mu);
    pub_free_locked(slot);
    pthread_mutex_unlock(&g_client.dirty_mu);
}

/* Is anyone queued for ino ahead of me (NULL: of all queued) that this caller
 * lets go first? A writer passes no queued REPORT, a REPORT passes nobody. */
static int pub_behind_locked(const struct pub_queued *me, efs_ino_t ino,
                             int report)
{
    for (const struct pub_queued *q = pub_queue; q && q != me; q = q->next)
        if (q->ino == ino && (report || q->report))
            return 1;
    return 0;
}

/* Whom a queued caller waits on: the holders of its inode or, with none (the
 * one ahead waits for a free slot), the holders of the slots. */
static void pub_holders_locked(efs_ino_t ino, struct efs_progress *set)
{
    int held = pub_has_locked(ino);
    efs_progress_set(set, &pub_cv);
    for (int i = 0; i < PUB_SLOTS; i++)
        if (pub_held[i].rec && (!held || pub_slot_holds(i, ino)))
            efs_progress_merge(set, pub_held[i].rec, &pub_cv);
}

/* Caller holds dirty_mu. A caller waits for ino: its holders keep that until
 * they leave, also when the caller gives up. */
static void pub_want_locked(efs_ino_t ino)
{
    for (int i = 0; i < PUB_SLOTS; i++)
        if (pub_slot_holds(i, ino))
            pub_slots[i].wanted = 1;
}

static int pub_wanted(int slot)
{
    pthread_mutex_lock(&g_client.dirty_mu);
    int wanted = pub_slots[slot].wanted != 0;
    pthread_mutex_unlock(&g_client.dirty_mu);
    return wanted;
}

/* A background pass whose send got no answer leaves when a caller waits for the
 * file: its writers, fsync and close wait for this slot. Its records stay
 * marked. A sync REPORT never leaves for a waiter. */
static int report_yields(int sync, int pub, efs_ino_t ino, int rounds,
                         uint32_t recs, int rc)
{
    if (sync || !pub_wanted(pub))
        return 0;
    fprintf(stderr, "report-yield ino=%llu rounds=%d recs=%u rc=%d: no "
            "answer, and a caller waited for the file\n",
            (unsigned long long)ino, rounds, recs, rc);
    return 1;
}

#define PUB_HELD (-1) /* wait for the inode */
#define PUB_FULL (-2) /* wait for a free slot */
/* The slot taken, or for a writer joined; ino 0 is a whole-set REPORT. turn:
 * this caller left pub_room as its head. */
static int pub_enter_locked(efs_ino_t ino, int report,
                            const struct pub_queued *me, int turn)
{
    if (!report && !pub_behind_locked(me, ino, 0))
        for (int i = 0; i < PUB_SLOTS; i++)
            if (pub_slots[i].used && pub_slots[i].ino == ino &&
                pub_slots[i].acceptors && !pub_slots[i].exclusive) {
                pub_slots[i].acceptors++;
                return i;
            }
    if (ino && (pub_behind_locked(me, ino, report) || pub_has_locked(ino)))
        return PUB_HELD;
    if (!turn && pub_room.head)
        return PUB_FULL;
    int slot = pub_take_locked(ino, NULL, 0);
    if (slot < 0)
        return PUB_FULL;
    if (!report)
        pub_slots[slot].acceptors = 1;
    if (turn)
        efs_line_served(&pub_room);
    return slot;
}

/* A background REPORT's slot: it waits for none. Caller holds dirty_mu. */
static int pub_try_report_locked(efs_ino_t ino)
{
    if (shared_call_locked(ino)) /* K236: its write() publishes or discards */
        return PUB_HELD;
    int slot = pub_enter_locked(ino, 1, NULL, 0);
    if (slot == PUB_FULL)
        pub_miss_locked(ino);
    return slot;
}

/* Caller holds dirty_mu, which a wait releases. Returns the slot, or
 * PUB_REFUSED at end_ms (0 none; the clock of efs_wait_now_ms), at the thread
 * deadline or, in a wait scope, after B without progress. */
#define PUB_REFUSED (-3)
static int pub_get_locked(efs_ino_t ino, int report, uint64_t end_ms)
{
    struct pub_queued me = { NULL, ino, report, 0 };
    struct efs_wait w;
    struct efs_progress holders;
    int listed = 0, waited = 0, turn = 0, got = PUB_REFUSED;
    while (!end_ms || efs_wait_now_ms() < end_ms) {
        int slot = pub_enter_locked(ino, report, listed ? &me : NULL, turn);
        if (slot >= 0) {
            got = slot;
            break;
        }
        turn = 0;
        if (slot == PUB_HELD)
            pub_want_locked(ino);
        if (!listed && ino) {
            struct pub_queued **at = &pub_queue;
            while (*at)
                at = &(*at)->next;
            *at = &me;
            listed = 1;
        }
        if (slot == PUB_FULL) {
            if (efs_line_wait(&pub_room, &g_client.dirty_mu, pub_has_room,
                              NULL, end_ms) != EFS_OK)
                break;
            turn = 1;
            continue;
        }
        if (!waited) {
            efs_wait_begin(&w);
            waited = 1;
        }
        pub_holders_locked(ino, &holders);
        efs_wait_moved(&w, me.moved_ms);
        if (efs_wait_cond(&w, &pub_cv, &g_client.dirty_mu, &holders,
                          end_ms) != EFS_OK)
            break;
    }
    if (waited) {
        pub_holders_locked(ino, &holders);
        efs_wait_end(&w, &holders);
    }
    if (listed) {
        struct pub_queued **at = &pub_queue;
        while (*at != &me)
            at = &(*at)->next;
        *at = me.next;
        /* Those behind may go now; only a served caller renews them. */
        uint64_t now = efs_wait_now_ms();
        for (struct pub_queued *q = me.next; got >= 0 && q; q = q->next)
            if (q->ino == ino)
                q->moved_ms = now;
        if (pub_queue)
            efs_cv_broadcast(&pub_cv);
    }
    return got;
}
/* ---- end of the publication slots ---- */

/* A reclaim PUT may finish as soon as a dirty body becomes visible. Keep
 * REPORT from snapshotting that body before its matching logical EOF is
 * installed. Share a bounded slot across simultaneous writers of one inode;
 * no cache/table mutex is held while waiting or doing data I/O. */
static uint64_t report_clock_ms(void);
static void meta_flush_enqueue(efs_ino_t ino);
/* The end a publication slot wait is given. In a wait scope it is a lack of
 * progress (0 here); the thread deadline clips either way. */
static uint64_t pub_wait_end_ms(void)
{
    if (efs_wait_current())
        return 0;
    uint64_t end = efs_wait_now_ms() + 30000;
    uint64_t outer = efs_client_rpc_deadline_ms();
    return outer && outer < end ? outer : end;
}

static void write_accept_end(int slot);

/* Slot index on success; -EAGAIN or -EIO means no body was accepted by this gate. */
static int write_accept_begin(efs_ino_t ino)
{
    uint64_t end = pub_wait_end_ms();
    pthread_mutex_lock(&g_client.dirty_mu);
    int slot = pub_get_locked(ino, 0, end);
    pthread_mutex_unlock(&g_client.dirty_mu);
    if (slot < 0)
        return -EAGAIN;
    /* K459: the REPORT waited for may have given a write up: refused here, so no byte lands behind a lost byte that
     * is about to end. */
    if (efs_wb_inode_stalled(ino)) {
        write_accept_end(slot);
        return -EIO;
    }
    return slot;
}

static void write_accept_end(int slot)
{
    efs_ino_t ino = 0;
    pthread_mutex_lock(&g_client.dirty_mu);
    if (--pub_slots[slot].acceptors == 0) {
        ino = pub_slots[slot].ino;
        pub_free_locked(slot);
    } else {
        /* The first writer's record goes with its scope. */
        if (pub_held[slot].rec && pub_held[slot].rec == efs_wait_record())
            pub_unfollow_locked(slot);
        pub_moved_locked(slot);
        efs_cv_broadcast(&pub_cv);
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
    if (ino)
        meta_flush_enqueue(ino);
}

/* Admission counts live marks, detached REPORTs and concurrent requests.
 * One chunk is charged twice: its chunk record and companion inode record.
 * This is a conservative REPORT workload budget, separate from data buffers. */
#define REPORT_PRESSURE_RECORD_BYTES 2048ull
#define EFS_REPORT_REPAIR_MAX 8
_Static_assert(sizeof(struct efs_chunk_rec) + sizeof(struct efs_ino_size_rec) +
               2 * sizeof(uint64_t) <= REPORT_PRESSURE_RECORD_BYTES,
               "REPORT admission byte charge must cover a chunk and inode");
static uint64_t report_reserved, report_waits, report_timeouts;
/* Built in (A8): 8192 records, 16 MiB, 8000 ms admission wait; the unit
 * test (test_report_pressure.py) sets these statics. */
static uint64_t report_limit_records = 8192, report_limit_bytes = 16ull << 20, report_admit_ms = 8000;
static __thread uint64_t report_request_records;
static void meta_flush_enqueue(efs_ino_t ino);

static uint64_t report_clock_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

/* dirty_mu held. Detached snapshots remain charged until release. */
static void report_pressure_locked(struct efs_report_pressure *out, int with_age)
{
    memset(out, 0, sizeof(*out));
    out->pending_records = g_client.dirty_ino_count + 2 * g_client.dirty_chunk_count;
    uint64_t oldest = 0, now = report_clock_ms();
    for (size_t b = 0; with_age && b < IDIRTY_BUCKETS; ++b)
        for (struct ino_dirty *r = g_idirty[b]; r; r = r->next)
            if ((r->ino_marked || r->chunk_count) &&
                (!oldest || r->since_ms < oldest))
                oldest = r->since_ms;
    for (int i = 0; i < PUB_SLOTS; ++i) {
        if (!pub_slots[i].used || !pub_slots[i].pressure_records)
            continue;
        out->pending_records += pub_slots[i].pressure_records;
        out->inflight_records += pub_slots[i].pressure_records;
        if (!oldest || pub_slots[i].since_ms < oldest)
            oldest = pub_slots[i].since_ms;
    }
    out->reserved_records = report_reserved;
    out->pending_bytes = out->pending_records * REPORT_PRESSURE_RECORD_BYTES;
    out->oldest_ms = oldest && now > oldest ? now - oldest : 0;
    out->admission_waits = report_waits;
    out->admission_timeouts = report_timeouts;
}

void efs_client_report_pressure_stats(struct efs_report_pressure *out)
{
    efs_client_ensure_dir_locks();
    pthread_mutex_lock(&g_client.dirty_mu);
    report_pressure_locked(out, 1);
    pthread_mutex_unlock(&g_client.dirty_mu);
}

struct report_need {
    uint64_t records, limit;
    uint64_t *best; /* the fewest records seen in use by this wait */
};

/* dirty_mu held. 1 it fits; -1 not yet, with fewer records in use than ever. */
static int report_fits(const void *arg)
{
    const struct report_need *need = arg;
    struct efs_report_pressure s;
    report_pressure_locked(&s, 0);
    uint64_t used = s.pending_records + report_reserved;
    if (used <= need->limit - need->records)
        return 1;
    if (used >= *need->best)
        return 0;
    int first = *need->best == UINT64_MAX;
    *need->best = used;
    return first ? 0 : -1;
}

static void meta_flush_enqueue_in(efs_ino_t ino, unsigned delay_ms);

/* While an admission waits for record room, ask the flush pool for a whole-set
 * drain. The callers are what leaves a drain something to do; one that skipped
 * an inode or found no slot is followed by the end of what was in its way.
 * delay_ms 100: a REPORT failed and kept its records, and no event says when
 * the next may succeed. */
static void report_drain_again(unsigned delay_ms)
{
    pthread_mutex_lock(&g_client.dirty_mu);
    int waits = report_room.head != NULL;
    pthread_mutex_unlock(&g_client.dirty_mu);
    if (waits)
        meta_flush_enqueue_in(0, delay_ms);
}

int efs_client_report_admit(uint64_t records)
{
    if (!g_client.meta_batch || !records)
        return EFS_OK;
    if (report_request_records)
        return EFS_ERR_INVAL; /* caller must finish its previous reservation */
    uint64_t limit = report_limit_records;
    if (limit > report_limit_bytes / REPORT_PRESSURE_RECORD_BYTES)
        limit = report_limit_bytes / REPORT_PRESSURE_RECORD_BYTES;
    if (records > limit)
        return EFS_ERR_BUSY;
    efs_client_ensure_dir_locks();
    uint64_t start = report_clock_ms(), best = UINT64_MAX;
    struct report_need need = { records, limit, &best };
    int rc = EFS_OK, waited = 0;
    pthread_mutex_lock(&g_client.dirty_mu);
    if (efs_client_rpc_past_deadline()) {
        rc = EFS_ERR_BUSY;
    } else if (report_room.head || report_fits(&need) != 1) {
        struct efs_report_pressure stats;
        report_pressure_locked(&stats, 1);
        ++report_waits;
        waited = 1;
        fprintf(stderr, "report-pressure records=%llu inflight=%llu bytes=%llu "
                "reserved=%llu oldest_ms=%llu waits=%llu timeouts=%llu\n",
                (unsigned long long)stats.pending_records,
                (unsigned long long)stats.inflight_records,
                (unsigned long long)stats.pending_bytes,
                (unsigned long long)stats.reserved_records,
                (unsigned long long)stats.oldest_ms,
                (unsigned long long)report_waits,
                (unsigned long long)report_timeouts);
        /* A drain that ends before the line is joined is seen on joining. */
        pthread_mutex_unlock(&g_client.dirty_mu);
        meta_flush_enqueue(0);
        pthread_mutex_lock(&g_client.dirty_mu);
        /* With no wait scope: report_admit_ms, as the thread deadline allows. */
        rc = efs_line_wait(&report_room, &g_client.dirty_mu, report_fits, &need,
                           efs_wait_current() ? 0
                               : efs_wait_now_ms() + report_admit_ms);
        if (rc == EFS_OK && efs_client_rpc_past_deadline())
            rc = EFS_ERR_BUSY;
    }
    if (rc == EFS_OK) {
        report_reserved += records;
        report_request_records = records;
        efs_line_served(&report_room);
    } else {
        ++report_timeouts;
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
    if (rc != EFS_OK && waited)
        fprintf(stderr, "report-admission timeout records=%llu waited_ms=%llu\n",
                (unsigned long long)records,
                (unsigned long long)(report_clock_ms() - start));
    return rc;
}

void efs_client_report_unreserve(void)
{
    if (!report_request_records)
        return;
    pthread_mutex_lock(&g_client.dirty_mu);
    report_reserved -= report_request_records;
    report_request_records = 0;
    efs_line_wake(&report_room);
    int waits = report_room.head != NULL;
    pthread_mutex_unlock(&g_client.dirty_mu);
    if (waits) /* its records are marked: a drain can take them */
        meta_flush_enqueue(0);
}

int efs_client_ino_is_dirty(efs_ino_t ino)
{
    if (!ino)
        return 0;
    pthread_mutex_lock(&g_client.dirty_mu);
    int hit = efs_client_ino_is_dirty_locked(ino);
    pthread_mutex_unlock(&g_client.dirty_mu);
    return hit;
}

/* Caller holds g_client.dirty_mu. Used by the staging-table evictor, whose
 * eviction commit already holds dirty_mu (client-cache design Part A). */
int efs_client_ino_is_dirty_locked(efs_ino_t ino)
{
    return idirty_find(ino) != NULL || pub_has_locked(ino);
}

/* An inode-only snapshot may retire its mark while a dcache body still
 * owns accepted bytes. Observe both ownership representations while marks
 * cannot move: PUT establishes its dirty/publication mark before dropping
 * the body pin. Separate unlocked probes can miss that handoff entirely.
 * Lock order matches staging eviction: dirty_mu -> dcache pin mutex. */
int efs_client_ino_has_unpublished_data(efs_ino_t ino)
{
    if (!ino) return 0;
    pthread_mutex_lock(&g_client.dirty_mu);
    int owned = efs_client_ino_is_dirty_locked(ino) ||
                efs_dcache_ino_pinned(ino);
    pthread_mutex_unlock(&g_client.dirty_mu);
    return owned;
}

#define MTIME_PIN_MAX 256
static efs_ino_t mtime_pin[MTIME_PIN_MAX];
static int mtime_pin_n;

void efs_client_mtime_pin(efs_ino_t ino)
{
    if (!ino)
        return;
    pthread_mutex_lock(&g_client.dirty_mu);
    for (int i = 0; i < mtime_pin_n; i++) {
        if (mtime_pin[i] == ino) {
            pthread_mutex_unlock(&g_client.dirty_mu);
            return;
        }
    }
    if (mtime_pin_n < MTIME_PIN_MAX) {
        mtime_pin[mtime_pin_n++] = ino;
    } else {
        /* Only a write() unpins, so a copy of many files fills this
         * and every later pin is dropped. Say so once instead of
         * silently (Sep 30 2026). */
        static int said;
        if (!said) {
            said = 1;
            fprintf(stderr, "mtime-pin: table full (%d), ino=%llu not pinned\n",
                    MTIME_PIN_MAX, (unsigned long long)ino);
        }
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
}

void efs_client_mtime_unpin(efs_ino_t ino)
{
    if (!ino)
        return;
    pthread_mutex_lock(&g_client.dirty_mu);
    for (int i = 0; i < mtime_pin_n; i++) {
        if (mtime_pin[i] == ino) {
            mtime_pin[i] = mtime_pin[mtime_pin_n - 1];
            mtime_pin_n--;
            break;
        }
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
}

int efs_client_mtime_is_pinned(efs_ino_t ino)
{
    if (!ino)
        return 0;
    pthread_mutex_lock(&g_client.dirty_mu);
    int hit = 0;
    for (int i = 0; i < mtime_pin_n; i++) {
        if (mtime_pin[i] == ino) {
            hit = 1;
            break;
        }
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
    return hit;
}

void efs_client_mark_ino_dirty(efs_ino_t ino)
{
    if (!g_client.meta_batch || ino == 0)
        return;
    efs_client_ensure_dir_locks();
    pthread_mutex_lock(&g_client.dirty_mu);
    struct ino_dirty *r = idirty_get(ino);
    if (!r) {
        pthread_mutex_unlock(&g_client.dirty_mu);
        return;
    }
    if (!r->ino_marked) {
        r->ino_marked = 1;
        g_client.dirty_ino_count++;
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
}

void efs_client_mark_chunk_dirty(efs_ino_t ino, uint32_t chunk_index)
{
    if (!g_client.meta_batch || ino == 0)
        return;
    efs_client_ensure_dir_locks();
    pthread_mutex_lock(&g_client.dirty_mu);
    struct ino_dirty *r = idirty_get(ino);
    uint64_t before = 0;
    if (!r)
        goto out;
    if (r->chunk_keys && r->chunk_mask) {
        uint64_t key = pack_dirty_chunk(ino, chunk_index);
        uint64_t i = key & r->chunk_mask;
        for (uint64_t n = 0; n <= r->chunk_mask; n++) {
            if (r->chunk_keys[i] == 0)
                break;
            if (r->chunk_keys[i] == key)
                goto out;
            i = (i + 1) & r->chunk_mask;
        }
    }
    before = r->chunk_count;
    /* Grow the list before the key goes into the set, so a failed
     * realloc leaves no key without a list entry (the old process-wide
     * set could end with count > listed entries). */
    if (before + 1 > r->chunk_cap) {
        uint64_t ncap = r->chunk_cap ? r->chunk_cap * 2 : 64;
        efs_ino_t *ni = realloc(r->chunk_inos, ncap * sizeof(efs_ino_t));
        uint32_t *nx = realloc(r->chunk_idxs, ncap * sizeof(uint32_t));
        if (ni)
            r->chunk_inos = ni;
        if (nx)
            r->chunk_idxs = nx;
        if (!ni || !nx)
            goto out;
        r->chunk_cap = ncap;
    }
    if (dirty_set_ensure(&r->chunk_keys, &r->chunk_mask, before + 1) != 0)
        goto out;
    dirty_set_put(r->chunk_keys, r->chunk_mask,
                  pack_dirty_chunk(ino, chunk_index), &r->chunk_count);
    if (r->chunk_count == before)
        goto out;
    uint64_t slot = r->chunk_count - 1;
    r->chunk_inos[slot] = ino;
    r->chunk_idxs[slot] = chunk_index;
    g_client.dirty_chunk_count++;
out:
    pthread_mutex_unlock(&g_client.dirty_mu);
}

/* D24 (Oct 1 2026): publish landed chunks while the file is still being
 * written. W30 PUTs every completed chunk during the write, but nothing
 * REPORTed them until close(): a 20 GiB dd's close() was one REPORT of
 * 163 840 records (~27 MB) that the server answered in 2.3 s alone and in
 * minutes when eight such closes met (every recv timeout re-sent the
 * whole REPORT, attempts=6, 116 s; the killed writers sat in D-state
 * in the kernel's forced FLUSH and the mount was wedged for every other
 * process). Now every REPORT_LANDED_CHUNKS landed PUTs (1 GiB) kick the
 * flush thread, which REPORTs the whole dirty set without waiting for a
 * commit (the same records close would send, in the same code path).
 * close() then publishes only the tail. W41 (Oct 2): the count is per
 * inode and the kick names the inode, so each writer's REPORT carries
 * its own ≤ 1 GiB of records and a pool thread publishes it without
 * waiting for the other writers' REPORTs. A REPORT at 8192 records is
 * ~1.4 MB and ~100 ms of server time. Internal constant, not a knob. */
#define REPORT_LANDED_CHUNKS 8192u

static void meta_flush_enqueue(efs_ino_t ino);

/* Asks for ino's REPORT when a chunk of it has landed that none has taken and
 * no PUT window of it is open: nobody else does once its writer is idle. Called
 * after a landing, after a window closes and when a REPORT leaves its slot, so
 * the last of these asks. A stream keeps windows open and asks seldom. */
static void report_idle_ask(efs_ino_t ino)
{
    if (put_win_busy(ino))
        return;
    pthread_mutex_lock(&g_client.dirty_mu);
    struct ino_dirty *r = idirty_find(ino);
    int ask = r && r->arrived;
    pthread_mutex_unlock(&g_client.dirty_mu);
    if (ask)
        meta_flush_enqueue(ino);
}

/* Called right after efs_client_mark_chunk_dirty(ino, ci) for a landed
 * PUT. The record exists unless a REPORT detached it between the two
 * calls; then this PUT rides in that REPORT's successor. */
static void report_landed_note(efs_ino_t ino)
{
    struct ino_dirty *r;
    unsigned n = 0;

    pthread_mutex_lock(&g_client.dirty_mu);
    r = idirty_find(ino);
    if (r) {
        r->arrived = 1;
        if (++r->landed >= REPORT_LANDED_CHUNKS) {
            n = r->landed;
            r->landed = 0;
        }
    }
    int waits = report_room.head != NULL;
    pthread_mutex_unlock(&g_client.dirty_mu);
    if (waits) /* a record landed for a drain to take */
        meta_flush_enqueue(0);
    if (n) {
        fprintf(stderr, "report-landed: ino=%llu %u chunks landed, kicking REPORT\n",
                (unsigned long long)ino, n);
        meta_flush_enqueue(ino);
    } else {
        report_idle_ask(ino);
    }
}

/* The client-driven metadata flush (flush_snapshot / send_meta_root /
 * META_FLUSH_BEGIN election / take_write_lease) was removed: the server is
 * the sole metadata writer (Phase 2b REPORT_CHUNKS + server-side flush with
 * two-phase root commit). A client that builds and PUT_METAs a root is a
 * rogue second writer — concurrent client heal flushes collided on the same
 * gen/next_ci and tore the CoW pages (the shard-0 "gen raced with GC"
 * wedge). */

/* Dirty state swapped out of g_client at snapshot time. Ops that race the
 * unlocked serialize populate fresh sets and stay dirty for the next flush;
 * on flush failure the saved marks are merged back so nothing is lost. */
struct dirty_snap {
    uint64_t *ino_keys, ino_mask, ino_count;
    uint64_t *chunk_keys, chunk_mask, chunk_count;
    efs_ino_t *chunk_inos;
    uint32_t *chunk_idxs;
    uint64_t chunk_cap;
    int meta_dirty;
    uint32_t dirty_ops;
    uint64_t since_ms;
    /* K384: every file whose marks were taken, chunk marks alone too: the whole-set slot lists these, so fsync()
     * of one waits for this REPORT. ino_keys also sizes the irecs and the re-mark, so it cannot hold them. */
    uint64_t *held_keys, held_mask, held_count;
    int take_failed; /* No record detached. The REPORT must return NOMEM. */
};

/* Copy under dirty_mu. Leave every live record in place until the entire
 * snapshot fits, so rollback itself never has to allocate memory. */
static int dirty_snap_take_record(struct dirty_snap *ds, struct ino_dirty *r)
{
    if (r->ino_marked || r->chunk_count) {
        if (dirty_set_ensure(&ds->held_keys, &ds->held_mask,
                             ds->held_count + 1) != 0)
            return -1;
        dirty_set_put(ds->held_keys, ds->held_mask, r->ino, &ds->held_count);
    }
    if (r->ino_marked) {
        if (dirty_set_ensure(&ds->ino_keys, &ds->ino_mask,
                             ds->ino_count + 1) != 0)
            return -1;
        dirty_set_put(ds->ino_keys, ds->ino_mask, r->ino, &ds->ino_count);
    }
    if (r->chunk_count) {
        uint64_t need = ds->chunk_count + r->chunk_count;

        if (need > ds->chunk_cap) {
            uint64_t ncap = ds->chunk_cap ? ds->chunk_cap : 64;
            efs_ino_t *ni;
            uint32_t *nx;

            while (ncap < need)
                ncap *= 2;
            ni = realloc(ds->chunk_inos, ncap * sizeof(*ni));
            if (ni)
                ds->chunk_inos = ni;
            nx = realloc(ds->chunk_idxs, ncap * sizeof(*nx));
            if (nx)
                ds->chunk_idxs = nx;
            if (!ni || !nx)
                return -1;
            ds->chunk_cap = ncap;
        }
        memcpy(ds->chunk_inos + ds->chunk_count, r->chunk_inos,
               r->chunk_count * sizeof(*ds->chunk_inos));
        memcpy(ds->chunk_idxs + ds->chunk_count, r->chunk_idxs,
               r->chunk_count * sizeof(*ds->chunk_idxs));
        ds->chunk_count += r->chunk_count;
    }
    if (!ds->since_ms || r->since_ms < ds->since_ms)
        ds->since_ms = r->since_ms;
    return 0;
}

static void dirty_snap_free(struct dirty_snap *ds)
{
    free(ds->ino_keys);
    free(ds->held_keys);
    free(ds->chunk_keys);
    free(ds->chunk_inos);
    free(ds->chunk_idxs);
    memset(ds, 0, sizeof(*ds));
}

/* Detach the marks a REPORT will publish. only_ino: that inode's record
 * (nothing else moves). 0: every record that is not already in flight,
 * plus the process-wide meta_dirty flag. Caller holds the table lock
 * and dirty_mu. ds->chunk_keys stays NULL — the snapshot is a list, the
 * dedupe set belongs to the live record. */
static void dirty_snap_save_locked(struct dirty_snap *ds, efs_ino_t only_ino)
{
    if (only_ino) {
        struct ino_dirty *r = idirty_find(only_ino);

        if (r && (t_shared_call == only_ino || !shared_call_locked(only_ino))) {
            if (dirty_snap_take_record(ds, r) != 0)
                goto failed;
            idirty_free(r);
        }
        return;
    }
    /* Publication slots and shared calls cannot change under dirty_mu.
     * In particular, a failure on a later file must leave the earlier
     * files' chunk arrays, ages and arrival flags intact. */
    for (size_t b = 0; b < IDIRTY_BUCKETS; b++)
        for (struct ino_dirty *r = g_idirty[b]; r; r = r->next)
            if (!pub_has_locked(r->ino) && !shared_call_locked(r->ino) &&
                dirty_snap_take_record(ds, r) != 0)
                goto failed;

    ds->meta_dirty = g_client.meta_dirty;
    ds->dirty_ops = g_client.meta_dirty_ops;
    g_client.meta_dirty = 0;
    g_client.meta_dirty_ops = 0;
    for (size_t b = 0; b < IDIRTY_BUCKETS; b++) {
        struct ino_dirty *next;
        for (struct ino_dirty *r = g_idirty[b]; r; r = next) {
            next = r->next;
            if (!pub_has_locked(r->ino) && !shared_call_locked(r->ino))
                idirty_free(r);
        }
    }
    return;
failed:
    dirty_snap_free(ds);
    ds->take_failed = 1;
}

/* A REPORT leaves its slot, its marks applied or put back. An ask for one of
 * its files that found the slot taken was dropped, so each is asked for here.
 * Before ds is freed. */
static void report_release(int pub, efs_ino_t only_ino, const struct dirty_snap *ds)
{
    pub_release(pub);
    if (only_ino) {
        report_idle_ask(only_ino);
        return;
    }
    for (uint64_t i = 0; ds->held_keys && i <= ds->held_mask; i++)
        if (ds->held_keys[i])
            report_idle_ask(ds->held_keys[i]);
}

/* Flush failed: re-mark everything the snapshot covered so the next flush
 * retries it. g_client.lock must be held. The snapshot is NOT freed here
 * (W41: the caller releases the pub slot that aliases ds->held_keys first,
 * then dirty_snap_free). */
static void dirty_snap_remark_locked(struct dirty_snap *ds)
{
    for (uint64_t i = 0; i <= ds->ino_mask; i++) {
        if (ds->ino_keys && ds->ino_keys[i])
            efs_client_mark_ino_dirty(ds->ino_keys[i]);
    }
    for (uint64_t i = 0; i < ds->chunk_count; i++)
        if (ds->chunk_inos[i])
            efs_client_mark_chunk_dirty(ds->chunk_inos[i], ds->chunk_idxs[i]);
    /* Failure restores the original age as well as the marks. */
    pthread_mutex_lock(&g_client.dirty_mu);
    for (uint64_t i = 0; ds->ino_keys && i <= ds->ino_mask; ++i) {
        struct ino_dirty *r = ds->ino_keys[i] ? idirty_find(ds->ino_keys[i]) : NULL;
        if (r)
            pub_fail_locked(ds->ino_keys[i]);
        if (r && ds->since_ms && ds->since_ms < r->since_ms)
            r->since_ms = ds->since_ms;
    }
    for (uint64_t i = 0; i < ds->chunk_count; ++i) {
        struct ino_dirty *r = ds->chunk_inos[i] ? idirty_find(ds->chunk_inos[i]) : NULL;
        if (r)
            pub_fail_locked(ds->chunk_inos[i]);
        if (r && ds->since_ms && ds->since_ms < r->since_ms)
            r->since_ms = ds->since_ms;
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
    g_client.meta_dirty |= ds->meta_dirty;
    g_client.meta_dirty_ops += ds->dirty_ops;
}

struct stale_pair {
    efs_ino_t ino;
    uint32_t ci;
    uint32_t idx;    /* index into the dirty snapshot */
    uint8_t valid;   /* successful authoritative repull */
    uint8_t absent;  /* the repull found no row on the host */
    const struct efs_chunk_rec *source; /* exact record being rebased */
};

static int stale_pair_cmp(const void *a, const void *b)
{
    const struct stale_pair *x = a, *y = b;

    if (x->ino != y->ino)
        return x->ino < y->ino ? -1 : 1;
    if (x->ci != y->ci)
        return x->ci < y->ci ? -1 : 1;
    return 0;
}

/* STALE recovery for one report round. The server aborts the batch at the
 * first losing CAS but commits the prefix, so most chunks in a round did
 * NOT move. The old code re-pulled and re-replayed every dirty chunk every
 * round — one GETCHUNKS plus a full 128 KiB GET+PUT re-merge per chunk —
 * which at 36 ranks on one shared file is ~1 GB of EC traffic per client
 * per round and livelocks (9x4 ior-hard: 58-443 s fsync reports, one
 * 85-min report then STALE EIO). Pull the map in bulk (64 recs/RPC over
 * gap-tolerant runs) and replay only chunks whose committed gen moved.
 *
 * The host commits every rec that is not a CAS loser and returns STALE for
 * the residual, so after a STALE round most of OUR recs are committed: the
 * committed gen is our object gen. Those chunks are done — advance the
 * slot base and drop them from the snapshot. Treating them as "moved"
 * re-merged and re-PUT all of them and resent them on the OLD base, which
 * lost to itself every round (9x4 ior-hard: 15860/15860 replayed x 64
 * rounds, 572 s, then EIO) and each round's fresh gens failed every other
 * rank's CAS too. */
static uint64_t report_mono_ms(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000ull + (uint64_t)ts.tv_nsec / 1000000ull;
}

/* The replays of one STALE round, run REPLAY_THREADS wide. Each replay is
 * a fetch (2 fragment GETs plus a GET per span) and a 3-fragment PUT,
 * 5-12 ms serial; the 9x4 ior-hard round replays ~2600 boundary chunks
 * per client, 10-16 s serially, past the 8 s REPORT wall before the
 * second round could send (Sep 30). Different chunks take different
 * slot locks; two chunks on one slot serialize on the slot's io lock. */
#define REPLAY_THREADS 16
/* K171: B has passed since the start of this wait and since its last movement:
 * a PUT's own new acknowledgements, a REPORT's own applied records, a replay
 * fan's replays done. The operation's record also carries other work, so it is
 * not asked. */
static int own_wait_expired(struct efs_wait *own)
{
    uint64_t until = efs_wait_until(own, NULL);
    return until && efs_wait_now_ms() >= until;
}

struct replay_fan {
    struct stale_pair *pp;
    uint64_t n;
    uint64_t next; /* under mu */
    pthread_mutex_t mu;
    uint64_t deadline;
    struct efs_progress *rec; /* K171: the submitter's wait scope, if any: its record and end */
    uint64_t absolute_ms;
    struct efs_wait over;     /* under mu: B without a replay done ends the claims */
    struct efs_progress *bg; /* K347: the record a background REPORT lent its slot; each acknowledged re-upload stamps it */
    int pressure_alloc; /* the submitter's pressure scope */
    struct efs_buf_pressure_waiter *owner; /* the submitter's waiter: replay frees are its own */
    int error;
};

static void *replay_fan_thread(void *arg)
{
    struct replay_fan *f = arg;
    uint64_t previous = efs_client_rpc_deadline_ms();
    efs_client_rpc_set_deadline_ms(f->deadline);
    struct efs_wait_scope joined; /* the replays' waits and progress are the submitter's */
    efs_wait_scope_join(&joined, f->rec, f->absolute_ms);
    struct efs_progress *outer_bg = t_bg_report;
    t_bg_report = f->bg;
    int outer_alloc = efs_buf_pressure_alloc_scope(f->pressure_alloc);
    struct efs_buf_pressure_waiter *outer = efs_buf_pressure_behalf(f->owner);

    for (;;) {
        uint64_t k;

        pthread_mutex_lock(&f->mu);
        if (f->next >= f->n) {
            pthread_mutex_unlock(&f->mu);
            break;
        }
        /* Not the operation's record: a refused PUT's reclaim stamp (K176) or
         * one PUT's acknowledgements there would renew this wait for ever. */
        if (efs_client_rpc_past_deadline() || own_wait_expired(&f->over) ||
            efs_progress_cancelled(f->rec)) {
            if (!f->error) /* BUSY ranks lowest: see below */
                f->error = EFS_ERR_BUSY;
            pthread_mutex_unlock(&f->mu);
            break;
        }
        k = f->next++;
        pthread_mutex_unlock(&f->mu);
        const struct efs_chunk_rec *prior = efs_replay_source;
        efs_replay_source = f->pp[k].source;
        int rc = dcache_replay_stale_ex(f->pp[k].ino, f->pp[k].ci,
                                        f->pp[k].absent);
        efs_replay_source = prior;
        pthread_mutex_lock(&f->mu);
        if (rc == EFS_OK) {
            efs_wait_moved(&f->over, efs_wait_now_ms());
        } else {
            /* One order for a round, here and at the deadline above: a real error,
             * then a budget cut, then BUSY; the first of a rank stays. A cut returns
             * unchanged and the writer waits within its own deadline. BUSY goes to
             * the REPORT's receipt lookup, which ends as EIO if the completion
             * allowance is spent too, although the host's STALE was definite. */
            if (!f->error || (f->error == EFS_ERR_BUSY && rc != EFS_ERR_BUSY) ||
                (f->error == EFS_ERR_DRAIN_BUDGET && rc != EFS_ERR_DRAIN_BUDGET &&
                 rc != EFS_ERR_BUSY))
                f->error = rc;
            /* In a wait scope with no deadline, a full store or a hard failure
             * ends the claims; a retry verdict leaves them to the wait above. */
            if (f->rec && !f->deadline && rc != EFS_ERR_BUSY &&
                rc != EFS_ERR_DRAIN_BUDGET && rc != EFS_ERR_STALE)
                f->next = f->n;
        }
        pthread_mutex_unlock(&f->mu);
    }
    efs_buf_pressure_behalf(outer);
    efs_buf_pressure_alloc_scope(outer_alloc);
    t_bg_report = outer_bg;
    efs_wait_scope_leave(&joined);
    efs_client_rpc_set_deadline_ms(previous);
    return NULL;
}

static int replay_fan_run(struct stale_pair *rp, uint64_t n)
{
    struct replay_fan f;
    pthread_t tid[REPLAY_THREADS];
    int nt = 0, i;

    if (!n)
        return EFS_OK;
    if (efs_client_rpc_past_deadline())
        return EFS_ERR_BUSY;
    f.deadline = efs_client_rpc_deadline_ms();
    f.rec = efs_wait_record();
    f.bg = t_bg_report;
    f.absolute_ms = efs_wait_current() ? efs_wait_current()->absolute_ms : 0;
    efs_wait_begin(&f.over);
    f.pressure_alloc = efs_buf_pressure_alloc_active();
    f.owner = efs_buf_pressure_self();
    f.error = EFS_OK;
    f.pp = rp;
    f.n = n;
    f.next = 0;
    pthread_mutex_init(&f.mu, NULL);
    for (i = 0; i < REPLAY_THREADS && (uint64_t)i + 1 < n; i++) {
        if (pthread_create(&tid[nt], NULL, replay_fan_thread, &f) != 0)
            break;
        nt++;
    }
    replay_fan_thread(&f); /* the caller is one of the workers */
    for (i = 0; i < nt; i++)
        pthread_join(tid[i], NULL);
    efs_wait_done(&f.over);
    pthread_mutex_destroy(&f.mu);
    return f.error;
}

/* A record the STALE round sent, by chunk (K38: the classifier's identity). */
struct stale_sent {
    efs_ino_t ino;
    uint32_t ci, idx;
};

static int stale_sent_cmp(const void *a, const void *b)
{
    const struct stale_sent *x = a, *y = b;

    if (x->ino != y->ino)
        return x->ino < y->ino ? -1 : 1;
    return x->ci < y->ci ? -1 : x->ci > y->ci;
}

struct stale_retry_view {
    efs_ino_t ino;
    uint64_t generation;
    int rc;
    struct efs_msg_inode_writer_view_reply authority;
};

/* The host refuses this span by rule, whatever the base: it overlaps a live
 * span (an overlap needs a fold of the fetched image, see span_of) or the
 * chain is full (meta_apply publish.c, EFS_PUB_STALE_OVERLAP / CHAIN_FULL).
 * Sending the same record again can never win (K38 recurrence, Nov 9: the
 * mapping and delta view matched, 1,500 identical OVERLAP refusals). */
static int span_refused(const struct efs_chunk_rec *r, const struct efs_chunk_entry *ce)
{
    uint32_t live = 0;

    for (uint32_t i = 0; i < ce->ndelta && i < EFS_CHUNK_DELTA_MAX; i++) {
        const struct efs_chunk_delta *d = &ce->deltas[i];

        if (!d->len)
            continue;
        live++;
        if (d->generation == r->chunk_generation && d->off == r->delta_off &&
            d->len == r->delta_len)
            continue; /* this record's own landed span: the classifier's done case */
        if (d->off < r->delta_off + r->delta_len && r->delta_off < d->off + d->len)
            return 1;
    }
    return live >= EFS_CHUNK_DELTA_MAX;
}

/* A transaction can abort on admission/lock BUSY while its chunk mapping
 * did not change. Its uploaded immutable body is still owned: retry that
 * object under the next publication id, rather than settle it REJECTED and
 * upload identical bytes again. This is never an ACK. The server rechecks
 * the ticket, CAS and atomic unit. Reuse proves the
 * same live ticket is ADMITTED; terminal tickets take normal replay and
 * unknown authority preserves the body as a failure. Every reuse proves it
 * at once, not from the second round: the server rejects the ticket of an
 * image it refuses as late (K122, publish.c), and a resend under that ticket
 * can only answer 'ticket-settled' and burn a round. Existing REPORT
 * attempt/deadline bounds still terminate persistent refusals. */
static int stale_retry_owned(const struct efs_chunk_rec *r, uint64_t seq,
                              const struct efs_chunk_entry *ce, int absent,
                              struct stale_retry_view *view)
{
    int keep = 0;
    if (!seq || !r->put_seq || !r->file_generation ||
        (r->delta_len && r->base_gen==EFS_CHUNK_BASE_UNCOND) ||
        !(r->publish_flags & EFS_CHUNK_REC_F_FRESH_OBJECT) ||
        (r->publish_epoch && !(r->publish_flags & EFS_CHUNK_REC_F_CAPTURED_EPOCH)))
        return 0;
    /* A full UNCOND image has no mapping CAS predicate. Its exact owned
     * body is reusable over an existing row too: server publication still
     * validates FileID/epoch/ticket and orders this overwrite. Requiring
     * absence here replayed every unchanged overwrite after admission BUSY.
     * Conditional images/spans still need the fresh exact mapping proof;
     * no inference from a staging placeholder on an absent server row.
     * The span list the record names still has to be the host's: an UNCOND
     * image refuses a span newer than its delta_base_seq (FOLD_LIST), and a
     * client that added its own span locally names seq 0 for it (K130), so
     * a record whose view differs replays under the fresh view. */
    if ((r->base_gen != EFS_CHUNK_BASE_UNCOND &&
         r->base_gen != (absent ? 0 : ce->generation)) ||
        r->delta_base_n != (absent ? 0 : ce->ndelta) ||
        r->delta_base_seq != (absent ? 0 : ce->delta_seq))
        return 0;
    if (r->delta_len && !absent && span_refused(r, ce))
        return 0; /* ordinary rebase: fold the span into the fetched image */
    /* One fresh FileID/epoch proof per inode in this repull round, not one
     * network round-trip per chunk of a large atomic write. No global cache. */
    if (view->ino != r->ino || view->generation != r->file_generation) {
        view->ino = r->ino;
        view->generation = r->file_generation;
        view->rc = efs_client_rpc_writer_view(r->ino, r->file_generation,
                                             r->chunk_index, &view->authority);
    }
    if (view->rc != EFS_OK || view->authority.generation != r->file_generation ||
        view->authority.authority_epoch != r->publish_epoch)
        return 0; /* a truncate/FileID change needs ordinary repull/replay */
    pthread_mutex_lock(&g_putid_mu);
    struct put_id *p = putid_find(r->ino, r->chunk_index);
    if (p && p->gen == r->chunk_generation && p->seq == seq &&
        p->put_seq == r->put_seq && p->file_generation == r->file_generation &&
        p->delta_off==r->delta_off && p->delta_len==r->delta_len &&
        (!r->delta_len || p->span_base_gen==r->base_gen) &&
        p->delta_base_n==r->delta_base_n && p->delta_base_seq==r->delta_base_seq &&
        p->publish_epoch == r->publish_epoch &&
        !memcmp(p->nodes, r->nodes, sizeof(p->nodes)) &&
        !memcmp(p->cks, r->checksums, sizeof(p->cks))) {
        keep = 1;
    }
    pthread_mutex_unlock(&g_putid_mu);
    if (!keep) return 0;
    int live=efs_client_put_retry_admitted(r->ino,r->chunk_index,
                                          r->chunk_generation,r->put_seq);
    if (live<=0) return live;
    /* Another PUT may replace this exact snapshot while status is read. */
    pthread_mutex_lock(&g_putid_mu);
    p=putid_find(r->ino,r->chunk_index);
    keep=p && p->gen==r->chunk_generation && p->seq==seq &&
         p->put_seq==r->put_seq && p->file_generation==r->file_generation &&
         p->delta_off==r->delta_off && p->delta_len==r->delta_len &&
         (!r->delta_len || p->span_base_gen==r->base_gen) &&
         p->delta_base_n==r->delta_base_n && p->delta_base_seq==r->delta_base_seq &&
         p->publish_epoch==r->publish_epoch &&
         !memcmp(p->nodes,r->nodes,sizeof(p->nodes)) &&
         !memcmp(p->cks,r->checksums,sizeof(p->cks));
    pthread_mutex_unlock(&g_putid_mu);
    return keep;
}

/* sent[0..nsent) and sent_seq: the records the STALE round carried and their
 * snapshot seqs. A chunk is done only when the host holds the object that
 * round SENT. The putid and the local table can already name a newer PUT
 * of the chunk that landed after the pull: its PUT sets the table's
 * generation (and span list) to its own unpublished object, which then read
 * as committed, its identity was dropped and its body freed, and the host
 * kept the older image (K38 loopback test, Oct 25: two records of one chunk
 * read back as zeros). A chunk the round did not send is left to the
 * rebuild. */
static int stale_repull_replay(struct dirty_snap *ds, efs_ino_t only_ino,
                               const struct efs_chunk_rec *sent,
                               const uint64_t *sent_seq, uint32_t nsent)
{
    struct stale_pair *pp, *rp = NULL;
    struct stale_sent *sx = NULL;
    struct stale_retry_view reuse = {0};
    uint64_t n = 0, i, runs = 0, replayed = 0, committed = 0, retained = 0;
    uint64_t t_start = report_mono_ms();
    int error = EFS_OK;
    static int dbg_s = -1; /* any thread may be first: atomic, local copy (TSan) */
    int dbg = __atomic_load_n(&dbg_s, __ATOMIC_ACQUIRE);
    if (dbg < 0) {
        dbg = getenv("EFS_REPORT_DBG") != NULL;
        __atomic_store_n(&dbg_s, dbg, __ATOMIC_RELEASE);
    }
    if (!ds->chunk_count)
        return EFS_OK;
    pp = malloc((size_t)ds->chunk_count * sizeof(*pp));
    if (pp)
        rp = malloc((size_t)ds->chunk_count * sizeof(*rp));
    if (!rp) {
        free(pp);
        pp = NULL;
    }
    if (pp && nsent && !(sx = malloc((size_t)nsent * sizeof(*sx)))) {
        free(rp);
        free(pp);
        pp = NULL;
    }
    if (!pp)
        return EFS_ERR_NOMEM; /* retain snapshot; no unverifiable replay */
    for (uint32_t k = 0; k < nsent; k++)
        sx[k] = (struct stale_sent){sent[k].ino, sent[k].chunk_index, k};
    if (nsent)
        qsort(sx, nsent, sizeof(*sx), stale_sent_cmp);
    for (i = 0; i < ds->chunk_count; i++) {
        if (!ds->chunk_inos[i])
            continue;
        if (only_ino && ds->chunk_inos[i] != only_ino)
            continue;
        pp[n].ino = ds->chunk_inos[i];
        pp[n].ci = ds->chunk_idxs[i];
        pp[n].idx = (uint32_t)i;
        pp[n].absent = 0;
        pp[n].valid = 0;
        n++;
    }
    qsort(pp, (size_t)n, sizeof(*pp), stale_pair_cmp);
    /* Gap-tolerant runs, one paged pull per run (64 recs/RPC). A chunk
     * the host has no row for is marked absent: the table then still
     * holds our own PUT's identity and must not read as committed. */
    i = 0;
    while (i < n) {
        efs_ino_t ino = pp[i].ino;
        uint32_t lo = pp[i].ci, hi = pp[i].ci;
        uint64_t j = i + 1, k;
        uint8_t *bits;

        while (j < n && pp[j].ino == ino && pp[j].ci - hi <= 64) {
            if (pp[j].ci > hi)
                hi = pp[j].ci;
            j++;
        }
        bits = calloc(((size_t)(hi - lo) + 8) / 8, 1);
        if (bits) {
            int pull_rc = efs_client_pull_chunks_range_absent(ino, lo, hi + 1, bits);
            if (pull_rc != EFS_OK)
                error = pull_rc;
            for (k = i; k < j; k++) {
                uint32_t b = pp[k].ci - lo;

                pp[k].absent = (bits[b >> 3] >> (b & 7)) & 1u;
                pp[k].valid = pull_rc == EFS_OK;
            }
            free(bits);
        } else {
            error = EFS_ERR_NOMEM; /* absence proof is required */
        }
        runs++;
        i = j;
    }
    /* Classify each chunk against the freshly pulled committed gen. */
    efs_ino_t judged = 0; /* K208: the file `passed` is about; sx and pp are both sorted by inode */
    uint32_t at = 0;
    uint64_t newest = 0; /* the epoch a reply showed for it, 0 = none known */
    int passed = 0;
    i = 0;
    while (i < n) {
        struct efs_chunk_entry ce;
        struct efs_chunk_rec obj;
        uint64_t j = i + 1, object_seq = 0;
        int done = 0;

        while (j < n && pp[j].ino == pp[i].ino && pp[j].ci == pp[i].ci)
            j++; /* [i,j) = duplicate snapshot entries for one chunk */
        if (!pp[i].valid) {
            i = j;
            continue;
        }
        struct stale_sent key = {pp[i].ino, pp[i].ci, 0};
        const struct stale_sent *was =
            nsent ? bsearch(&key, sx, nsent, sizeof(*sx), stale_sent_cmp) : NULL;
        if (!was) {
            i = j;
            continue; /* not in this round: the rebuild sends it */
        }
        if (export_chunk_copy(pp[i].ino, pp[i].ci, &ce) != 0) {
            i = j;
            continue; /* truncated away; the rec rebuild skips it */
        }
        /* Committed gen is the object this round sent: the host took
         * this rec (not a newer PUT that landed since, see above).
         * A span does not move the base generation; it shows up in the
         * chunk's delta list instead — and only as OUR range: the object
         * name is a content hash, so two clients that merged to the same
         * image name one object under two ranges (IOR hard, Sep 30).
         * A chunk the host has no row for is never done: the table's
         * generation there is our own unreported PUT. */
            obj = sent[was->idx];
            cbase_reconcile(&obj, pp[i].absent ? 0 : ce.generation);
            object_seq = sent_seq ? sent_seq[was->idx] : 0;
            if (!pp[i].absent) {
                uint32_t di;

                if (!obj.delta_len && obj.chunk_generation &&
                    obj.chunk_generation == ce.generation)
                    done = 1;
                for (di = 0; obj.delta_len && di < ce.ndelta && !done;
                     di++) {
                    if (ce.deltas[di].generation != obj.chunk_generation)
                        continue;
                    if (ce.deltas[di].len == 0 ||
                        (ce.deltas[di].off == obj.delta_off &&
                         ce.deltas[di].len == obj.delta_len))
                        done = 1;
                }
            }
            /* K225: a record the row does not show may still be stored and replaced since, by another mount: only its
             * ticket tells. Stored is committed: what it carried is not stored again, whatever the row holds now. A
             * record whose base is still the row's was refused: no read. */
            int by_ticket = 0;
            if (!done && object_seq && obj.put_seq && obj.chunk_generation &&
                (pp[i].absent || obj.base_gen == EFS_CHUNK_BASE_UNCOND || obj.base_gen != ce.generation)) {
                int stored = efs_client_put_published(pp[i].ino, pp[i].ci, obj.chunk_generation, obj.put_seq);
                if (stored < 0) { error = stored; break; }
                done = by_ticket = stored;
            }
            if (done) {
                if (!by_ticket)
                    cbase_note(&obj);
                (void)dcache_note_committed(
                    pp[i].ino, pp[i].ci,
                    obj.delta_len ? (by_ticket ? 0 : ce.generation) : obj.chunk_generation,
                    obj.chunk_generation, object_seq);
                putid_drop_snapshot(pp[i].ino, pp[i].ci, obj.chunk_generation,
                                    object_seq);
            }
            if (dcache_trace_on())
                fprintf(stderr,
                        "dcache ino=%llu ci=%u stale-class committed=%llx ours=%llx done=%d base=%llx\n",
                        (unsigned long long)pp[i].ino, pp[i].ci,
                        (unsigned long long)ce.generation,
                        (unsigned long long)obj.chunk_generation, done,
                        (unsigned long long)dcache_base_gen_of(pp[i].ino, pp[i].ci, 0));
        if (done) {
            uint64_t k;

            for (k = i; k < j; k++)
                ds->chunk_inos[pp[k].idx] = 0;
            committed++;
            i = j;
            continue;
        }
        /* K208: a file's epoch only rises. A record older than the newest a reply showed replays without the writer
         * view, which can only answer BUSY (up to 3.15 s of pauses, until the lane is swept) or that newer epoch. When
         * such a record captured its epoch, a truncate refused the unit and the file's other records replay too. */
        if (pp[i].ino != judged) {
            uint64_t seen;
            judged = pp[i].ino;
            newest = efs_client_epoch_seen(judged, &seen) == EFS_OK ? seen : 0;
            passed = 0;
            for (; at < nsent && sx[at].ino <= judged; at++)
                passed |= sx[at].ino == judged && sent[sx[at].idx].publish_epoch < newest &&
                          (sent[sx[at].idx].publish_flags & EFS_CHUNK_REC_F_CAPTURED_EPOCH);
        }
        int owned_retry = passed || obj.publish_epoch < newest ? 0 :
                          stale_retry_owned(&obj, object_seq, &ce, pp[i].absent, &reuse);
        if (owned_retry<0) { error=owned_retry;break; }
#if EFS_FAULTS
        /* K225 test: L takes the ordinary replay, as a moved map does; no second mount can move it under a delegation */
        if (owned_retry && u1_fault_hold("resend", pp[i].ino, pp[i].ci) == EFS_ERR_IO)
            owned_retry = 0;
#endif
        if (owned_retry) {
            retained++;
            i = j;
            continue;
        }
        struct efs_chunk_entry observed = ce;
        if (pp[i].absent)
            memset(&observed, 0, sizeof(observed));
        if (dcache_cycle_verdict(pp[i].ino, pp[i].ci, &observed, object_seq))
            error = EFS_ERR_IO;
        /* A verified loser must fetch/rebase before the next publication.
         * An unchanged map is not proof that an unreported image landed. */
        pp[i].source = &sent[was->idx];
        rp[replayed++] = pp[i];
        i = j;
    }
    {
        uint64_t t1 = report_mono_ms();

        if (error == EFS_OK)
            error = replay_fan_run(rp, replayed);
        /* Always logged when a round replayed: this is the wall the
         * REPORT budget pays for (chunks = snapshot entries pulled). */
        if (dbg || replayed || retained)
            fprintf(stderr,
                    "report-stale: chunks=%llu runs=%llu committed=%llu "
                    "replayed=%llu retained=%llu pull_ms=%llu replay_ms=%llu\n",
                    (unsigned long long)n, (unsigned long long)runs,
                    (unsigned long long)committed,
                    (unsigned long long)replayed,
                    (unsigned long long)retained,
                    (unsigned long long)(t1 - t_start),
                    (unsigned long long)(report_mono_ms() - t1));
    }
    free(sx);
    free(rp);
    free(pp);
    return error;
}

/* K188: an end of an O_APPEND of this client's that a later REPORT may still have to claim to complete the
 * reservation: one whose record a STALE round applied while the host could not complete it (another record of the file
 * lost). One entry per file this client was granted an append of and still holds open; only a grant makes one, the last
 * release drops it (the host completes the append from then on). epoch is the grant's content epoch, and the host takes
 * end only for a file still at it (K194): an end from before a cut is refused there, so nothing here forgets it.
 * claimed: the largest size a REPORT has claimed for the file; end takes it when a round applies records without
 * completing. A grant of a newer epoch starts both over, so a round sent before it cannot raise end afterwards. */
struct size_owed { efs_ino_t ino; uint64_t end, claimed, epoch;
    uint64_t granted; /* K273: end of the last append staged here and not yet seen published */
    struct size_owed *next; };
#define SIZE_OWED_BUCKETS 256u
static struct size_owed *g_size_owed[SIZE_OWED_BUCKETS]; /* g_size_owed_mu */
static size_t g_size_owed_n;                             /* g_size_owed_mu; K273 reads it without, so atomic */
static pthread_mutex_t g_size_owed_mu = PTHREAD_MUTEX_INITIALIZER;

/* shortcut: 256 chains, entries one per open file with an append not yet shown complete; resize if a mount keeps
 * many thousands of those. */
static struct size_owed **report_owed_find(efs_ino_t ino)
{
    struct size_owed **at = &g_size_owed[ino % SIZE_OWED_BUCKETS];
    while (*at && (*at)->ino != ino)
        at = &(*at)->next;
    return at;
}

static void report_owed_unlink(struct size_owed **at)
{
    struct size_owed *o = *at;
    *at = o->next;
    __atomic_sub_fetch(&g_size_owed_n, 1, __ATOMIC_RELAXED);
    free(o);
}

/* The host granted this client an append of ino at content epoch epoch. */
void efs_client_append_reserved(efs_ino_t ino, uint64_t epoch)
{
    pthread_mutex_lock(&g_size_owed_mu);
    struct size_owed **at = report_owed_find(ino);
    if (!*at && (*at = calloc(1, sizeof(**at))) != NULL) {
        (*at)->ino = ino;
        __atomic_add_fetch(&g_size_owed_n, 1, __ATOMIC_RELAXED);
    }
    if (!*at)
        fprintf(stderr, "efs: report ino=%llu size not retained (no memory)\n", (unsigned long long)ino);
    else if (epoch > (*at)->epoch) {
        (*at)->end = (*at)->claimed = 0;
        (*at)->epoch = epoch;
    }
    pthread_mutex_unlock(&g_size_owed_mu);
}

/* This client's last release of ino: the caller holds the inode's open stripe, so no descriptor is left to append. */
void efs_client_append_closed(efs_ino_t ino)
{
    pthread_mutex_lock(&g_size_owed_mu);
    struct size_owed **at = report_owed_find(ino);
    if (*at)
        report_owed_unlink(at);
    pthread_mutex_unlock(&g_size_owed_mu);
}

/* A round applied records and completed nothing: what was claimed is owed. Only a file with an entry: any other
 * size reached the host with each record it applied, and claimed again it would undo a later truncate. */
static void report_owed_keep(efs_ino_t ino)
{
    pthread_mutex_lock(&g_size_owed_mu);
    struct size_owed *o = *report_owed_find(ino);
    if (o && o->claimed > o->end)
        o->end = o->claimed;
    pthread_mutex_unlock(&g_size_owed_mu);
}

/* Note that a REPORT claims size for ino. Returns the owed end (0 none) and, in *epoch, the content epoch it was
 * granted at. */
static uint64_t report_owed_claim(efs_ino_t ino, uint64_t size, uint64_t *epoch)
{
    pthread_mutex_lock(&g_size_owed_mu);
    struct size_owed *o = *report_owed_find(ino);
    if (o && size > o->claimed)
        o->claimed = size;
    uint64_t end = o ? o->end : 0;
    *epoch = end ? o->epoch : 0;
    pthread_mutex_unlock(&g_size_owed_mu);
    return end;
}

/* Largest end of this client's own written bytes among the records of ino (0 none); *carried: one is there. */
static uint64_t report_written_end(const struct efs_chunk_rec *crecs, uint32_t cn, efs_ino_t ino, int *carried)
{
    uint64_t end = 0;
    *carried = 0;
    for (uint32_t c = 0; c < cn; c++) {
        if (crecs[c].ino != ino)
            continue;
        *carried = 1;
        uint64_t w = dcache_written_end(ino, crecs[c].chunk_index);
        if (w > end)
            end = w;
    }
    return end;
}

/* Take ino's records from chunk `from` on out of the REPORT and hold them for a later one; the units they formed stay
 * pending, and a unit goes whole. Returns 0 without memory, with everything left in. */
static int report_hold_file(efs_ino_t ino, uint64_t from, struct efs_chunk_rec *crecs, uint64_t *cseq, uint32_t *pcn,
                             struct unit_sent *sent, uint32_t *nsent, struct report_held **held, uint32_t *nheld)
{
    uint32_t cn = *pcn, mine = 0, out = 0, units = 0;
    for (uint32_t u = 0; u < *nsent; u++)
        if (sent[u].ino == ino && sent[u].lo < from && sent[u].hi >= from)
            from = sent[u].lo;
    for (uint32_t c = 0; c < cn; c++)
        mine += crecs[c].ino == ino && crecs[c].chunk_index >= from;
    if (!mine)
        return 1;
    struct report_held *grown = realloc(*held, ((size_t)*nheld + mine) * sizeof(*grown));
    if (!grown)
        return 0;
    *held = grown;
    for (uint32_t c = 0; c < cn; c++) {
        if (crecs[c].ino == ino && crecs[c].chunk_index >= from) {
            grown[(*nheld)++] = (struct report_held){ino, crecs[c].chunk_index, 0, 0};
            continue;
        }
        crecs[out] = crecs[c];
        cseq[out++] = cseq[c];
    }
    *pcn = out;
    for (uint32_t u = 0; u < *nsent; u++)
        if (sent[u].ino != ino || sent[u].hi < from)
            sent[units++] = sent[u];
    *nsent = units;
    return 1;
}

/* The chunk records of a REPORT by file and chunk, for the cut. */
struct cut_carried {
    efs_ino_t ino;
    uint64_t gen;
    uint32_t ci;
};

static int cut_carried_cmp(const void *a, const void *b)
{
    const struct cut_carried *x = a, *y = b;
    if (x->ino != y->ino)
        return x->ino < y->ino ? -1 : 1;
    return x->ci < y->ci ? -1 : x->ci > y->ci;
}

static uint64_t dcache_unpublished_from(efs_ino_t ino, uint64_t from, uint64_t upto, const struct cut_carried *car,
                                        uint32_t n);

/* K201: no file is claimed at or past its cut, and its records from there wait. Run before the claims, so that they see
 * only the records that stay. Each file's cut is left in its size record's size, which the claim reads and replaces.
 * The records are indexed once: a file with nothing at or past its cut costs no pass over them. Without memory for the
 * index no record counts as carried, so more is held. Returns the count of size records left. */
static uint32_t report_cut_files(struct efs_chunk_rec *crecs, uint64_t *cseq, uint32_t *pcn,
                                 struct efs_ino_size_rec *irecs, uint64_t *cap, uint32_t in,
                                 struct unit_sent *sent, uint32_t *nsent,
                                 struct report_held **held, uint32_t *nheld)
{
    uint32_t n = *pcn, out = 0;
    struct cut_carried *car = n ? malloc((size_t)n * sizeof(*car)) : NULL;
    if (!car)
        n = 0;
    efs_client_published_round(); /* a cut from here on voids this REPORT's raise of its file */
    for (uint32_t c = 0; c < n; c++)
        car[c] = (struct cut_carried){crecs[c].ino, crecs[c].chunk_generation, crecs[c].chunk_index};
    if (n)
        qsort(car, n, sizeof(*car), cut_carried_cmp);
    for (uint32_t k = 0; k < in; k++) {
        efs_ino_t ino = irecs[k].ino;
        uint32_t lo = 0, hi = n;
        while (lo < hi) {
            uint32_t mid = lo + (hi - lo) / 2;
            if (car[mid].ino < ino)
                lo = mid + 1;
            else
                hi = mid;
        }
        for (hi = lo; hi < n && car[hi].ino == ino; hi++)
            ;
        uint64_t lost, published = efs_client_published(ino, &lost);
        uint64_t cut = dcache_unpublished_from(ino, published, cap[k], car ? car + lo : NULL, hi - lo);
        if (lost < cut)
            cut = lost;
        /* Again after the walk: a discard beside it notes its byte, under the entry's slot lock, before the walk can
         * find that entry clean. The first read stays for a byte this mount's truncate clears meanwhile. */
        (void)efs_client_published(ino, &lost);
        if (lost < cut)
            cut = lost;
        uint64_t cs = data_chunk_size(), from = cut / cs + !!(cut % cs);
        /* Cut at a given-up byte: nothing ever publishes what is past it, so it is marked to be discarded. A unit
         * that holds the byte's chunk left the REPORT in report_cut_units. */
        int gone = cut != UINT64_MAX && cut == efs_client_lost_byte(ino);
        uint32_t first = *nheld;
        if (cut != UINT64_MAX && (!car || (hi > lo && car[hi - 1].ci >= from)) &&
            !report_hold_file(ino, from, crecs, cseq, pcn, sent, nsent, held, nheld))
            continue;
        if (cut < lost && hi > lo && car[hi - 1].ci >= from)
            unit_gate_cut(published); /* K171: new writes past it wait, so the held rounds do not chase them */
        if (gone) { /* and the chunk of the byte itself, whose record was the one given up */
            struct report_held *grown = realloc(*held, ((size_t)*nheld + 1) * sizeof(*grown));
            if (grown) {
                *held = grown;
                grown[(*nheld)++] = (struct report_held){ino, (uint32_t)(cut / cs), 0, 0};
            }
            for (uint32_t h = first; h < *nheld; h++)
                (*held)[h].gone = 1;
        }
        irecs[out] = irecs[k];
        cap[out] = cap[k];
        irecs[out++].size = cut;
    }
    free(car);
    return out;
}

/* Mix all inode bits before masking a power-of-two aggregation table. */
static size_t report_size_hash(efs_ino_t ino)
{
    uint64_t h = ino;
    h = (h ^ (h >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
    h = (h ^ (h >> 27)) * UINT64_C(0x94d049bb133111eb);
    return (size_t)(h ^ (h >> 31));
}

#if EFS_FAULTS /* tests/faults/fullwait-client */
/* K190 piece C: $EFS_FAULT_REPORT_HOLD holds "<ms> <n> [<slow>]": the first background whole-set REPORT with something to
 * carry keeps its slot and snapshot for ms, then fails and re-marks everything; the first n synchronous ones after it
 * that have something to carry fail at once (n of 1000 or more: background ones too, and without end). It makes a REPORT hold the dirty files across the unmount's first REPORT.
 * slow: every synchronous whole-set REPORT with records takes slow ms for each before it is sent, as on a slow store. */
static int report_fault_hold(efs_ino_t only_ino, int sync, uint64_t files, unsigned *hold_ms, unsigned *slow_ms)
{
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    static int read, held;
    static unsigned ms, fail_sync, slow;
    const char *path = getenv("EFS_FAULT_REPORT_HOLD");
    int fail = 0;
    unsigned hold = 0;
    *hold_ms = *slow_ms = 0;
    if (!path || only_ino || !files)
        return 0;
    pthread_mutex_lock(&mu);
    if (!read) {
        FILE *f = fopen(path, "r");
        int got = f ? fscanf(f, "%u %u %u", &ms, &fail_sync, &slow) : 0;
        read = 1;
        if (got < 2)
            ms = fail_sync = 0;
        if (got < 3)
            slow = 0;
        if (f)
            fclose(f);
    }
    if (!sync && ms && !held) {
        held = 1;
        hold = ms;
        fail = 1;
    } else if (held && fail_sync && (sync || fail_sync >= 1000)) {
        fail_sync--;
        fail = 1;
    }
    pthread_mutex_unlock(&mu);
    *hold_ms = hold;
    *slow_ms = sync ? slow : 0;
    return fail;
}
#endif

#if EFS_FAULTS /* tests/faults/fullwait-client */
/* K201: the record of the chunk whose index $EFS_FAULT_GIVE_UP holds is given up as report-stuck gives one up. The file
 * is removed when that happens. */
static void report_fault_give_up(struct efs_chunk_rec *crecs, uint64_t *cseq, uint32_t *pcn)
{
    const char *path = getenv("EFS_FAULT_GIVE_UP");
    FILE *f = path ? fopen(path, "r") : NULL;
    unsigned ci = 0;
    if (!f)
        return;
    int read = fscanf(f, "%u", &ci);
    fclose(f);
    for (uint32_t c = 0; read == 1 && c < *pcn; c++) {
        if (crecs[c].chunk_index != ci || !cseq[c])
            continue;
        struct efs_chunk_rec r = crecs[c];
        uint64_t seq = cseq[c];
        unlink(path);
        fprintf(stderr, "fault-give-up ino=%llu ci=%u\n", (unsigned long long)r.ino, ci);
        uint64_t owed = wb_error_record_add(r.ino);
        if (!dcache_identity_abandon(r.ino, ci, r.chunk_generation, seq) && owed)
            wb_error_record_discarded(r.ino, owed);
        putid_drop_snapshot(r.ino, ci, r.chunk_generation, seq);
        if (c)
            crecs[c - 1].publish_flags &= ~(uint32_t)EFS_CHUNK_REC_F_UNIT_NEXT;
        memmove(crecs + c, crecs + c + 1, (size_t)(*pcn - c - 1) * sizeof(*crecs));
        memmove(cseq + c, cseq + c + 1, (size_t)(*pcn - c - 1) * sizeof(*cseq));
        --*pcn;
        return;
    }
}
#endif

/* K231: a chunk record leaves with its file's size record or not at all: the member rejects the whole batch when a
 * record's file has none and its row is live, which fails every other file in it. A file whose size record could not
 * be built (no staged row, the repair list full, GETATTR failed) has its records held for a later REPORT. gone[] are
 * the files the server answered NOT_FOUND: their records ship and the member skips them. Without memory for the sorted
 * list the records are checked one by one. Returns the count of files held. */
static int report_ino_cmp(const void *a, const void *b)
{
    efs_ino_t x = *(const efs_ino_t *)a, y = *(const efs_ino_t *)b;
    return x < y ? -1 : x > y;
}

static uint32_t report_hold_unsized(struct efs_chunk_rec *crecs, uint64_t *cseq, uint32_t *pcn,
                                const struct efs_ino_size_rec *irecs, uint32_t in,
                                const efs_ino_t *gone, uint32_t ngone,
                                struct unit_sent *sent, uint32_t *nsent,
                                struct report_held **held, uint32_t *nheld)
{
    efs_ino_t *sized = in ? malloc((size_t)in * sizeof(*sized)) : NULL;
    if (sized) {
        for (uint32_t k = 0; k < in; k++)
            sized[k] = irecs[k].ino;
        qsort(sized, in, sizeof(*sized), report_ino_cmp);
    }
    uint32_t files = 0;
    for (uint32_t c = 0; c < *pcn;) {
        efs_ino_t ino = crecs[c].ino;
        int has = 0;
        if (sized) {
            has = bsearch(&ino, sized, in, sizeof(*sized), report_ino_cmp) != NULL;
        } else {
            for (uint32_t k = 0; k < in && !has; k++)
                has = irecs[k].ino == ino;
        }
        for (uint32_t g = 0; g < ngone && !has; g++)
            has = gone[g] == ino;
        if (has) {
            c++;
            continue;
        }
        static int logged;
        if (logged < 10) {
            logged++;
            fprintf(stderr, "efs: report ino=%llu has chunk records and no size record; held for a later report\n",
                    (unsigned long long)ino);
        }
        if (!report_hold_file(ino, 0, crecs, cseq, pcn, sent, nsent, held, nheld))
            c++; /* no memory to hold them: they stay, and the member rejects the batch, which retains everything */
        else
            files++; /* the file's records are gone from c on: the next record is now at c */
    }
    free(sized);
    return files;
}

/* K188: the size a REPORT claims for a file is that end, never the cached or a server-learned size, which may
 * predate another client's truncate. cap is the cached size (UINT64_MAX without a row): it only lowers it. An owed end
 * travels beside it with its epoch (K194), uncapped: the host judges it.
 * Called after every report_units_shape: a held record's end is not claimed, a released one's is. A file with
 * records but no end, owed or written, has no size to send them with, and a record without a size record has the
 * server reject the whole batch: they are held back instead. The end is read from the live cache after the snapshot; no
 * path that leaves a record without one was established, and none was proved impossible.
 * A held file keeps its size record at 0, which the host reads only for a chunk record: a REPORT rebuilt after STALE
 * can send the file again. Without memory to hold them the size record goes, and the host rejects the batch, which
 * retains everything. Returns the count of size records left.
 * shortcut: a file that never gets an end stays held, so its fsync fails EBUSY after the held-record passes. */
static uint32_t report_claim_sizes(struct efs_chunk_rec *crecs, uint64_t *cseq, uint32_t *pcn,
                                   struct efs_ino_size_rec *irecs, uint64_t *cap, uint32_t in,
                                   struct unit_sent *sent, uint32_t *nsent,
                                   struct report_held **held, uint32_t *nheld)
{
    /* Rebuild on every claim, including STALE retries: cache ends and the carried
     * record set may both have changed. Keep wire and held-record ordering intact.
     * Allocation failure uses the allocation-free lookup below, retaining the
     * existing fail-closed hold behavior. */
    if (!in)
        return 0;
#if EFS_FAULTS
    report_fault_give_up(crecs, cseq, pcn);
#endif
    /* K201 first: the ends below are of the records that stay. */
    report_cut_units(crecs, cseq, pcn, irecs, in, held, nheld);
    in = report_cut_files(crecs, cseq, pcn, irecs, cap, in, sent, nsent, held, nheld);
    struct claim_end { efs_ino_t ino; uint64_t end; int carried, used; };
    uint64_t demand = (uint64_t)in * 2;
    size_t slots = 1;
    while ((uint64_t)slots < demand && slots <= SIZE_MAX / 2)
        slots *= 2;
    struct claim_end *index = (uint64_t)slots >= demand && slots <= SIZE_MAX / sizeof(*index)
                                  ? calloc(slots, sizeof(*index)) : NULL;
    if (index) {
        for (uint32_t k = 0; k < in; k++) {
            size_t at = report_size_hash(irecs[k].ino) & (slots - 1);
            while (index[at].used && index[at].ino != irecs[k].ino)
                at = (at + 1) & (slots - 1);
            index[at].ino = irecs[k].ino;
            index[at].used = 1;
        }
        for (uint32_t c = 0; c < *pcn; c++) {
            efs_ino_t ino = crecs[c].ino;
            size_t at = report_size_hash(ino) & (slots - 1);
            crecs[c].written_len = 0;
            while (index[at].used && index[at].ino != ino)
                at = (at + 1) & (slots - 1);
            if (!index[at].used)
                continue;
            index[at].carried = 1;
            uint64_t end = dcache_written_end(ino, crecs[c].chunk_index);
            if (end) /* K190 */
                crecs[c].written_len = (uint32_t)(end - (uint64_t)crecs[c].chunk_index * data_chunk_size());
            if (end > index[at].end)
                index[at].end = end;
        }
    }
    uint32_t out = 0;
    for (uint32_t k = 0; k < in; k++) {
        int carried;
        uint64_t end;
        size_t at = 0;
        if (index) {
            at = report_size_hash(irecs[k].ino) & (slots - 1);
            while (index[at].used && index[at].ino != irecs[k].ino)
                at = (at + 1) & (slots - 1);
            carried = index[at].carried;
            end = index[at].end;
        } else {
            end = report_written_end(crecs, *pcn, irecs[k].ino, &carried);
        }
        uint64_t epoch, size = end < cap[k] ? end : cap[k];
        if (irecs[k].size < size)
            size = irecs[k].size; /* K201: the cut */
        uint64_t owed = report_owed_claim(irecs[k].ino, size, &epoch);
        if (owed > irecs[k].size)
            owed = irecs[k].size; /* K201: an owed end passes the cut no more than the claim does; it stays owed */
        if (!owed)
            epoch = 0; /* the host refuses an epoch that dates no end */
        if (carried && !end && !owed) {
            static int logged;
            if (logged < 10) {
                logged++;
                fprintf(stderr,
                        "efs: report ino=%llu has no written end for its dirty "
                        "chunks; held for a later report\n",
                        (unsigned long long)irecs[k].ino);
            }
            if (!report_hold_file(irecs[k].ino, 0, crecs, cseq, pcn, sent, nsent, held, nheld))
                continue;
            /* A duplicate size row now sees no carried records, just as a
             * rescan would after the first row held this file. */
            if (index)
                index[at].carried = 0;
        }
        irecs[out] = irecs[k];
        cap[out] = cap[k];
        irecs[out].size = size;
        irecs[out].owed_end = owed;
        irecs[out].owed_epoch = epoch;
        out++;
    }
    free(index);
    return out;
}

/* The exact sent snapshot remains owned until a definite STALE verdict
 * has reconciled it. A receipt can provide that verdict after transport
 * returned; rebuilding from live cache rows first loses this authority. */
static int report_replay_snapshot(struct dirty_snap *ds, efs_ino_t only_ino,
    const struct efs_chunk_rec *crecs, const uint64_t *cseq, uint32_t cn,
    const struct efs_ino_size_rec *irecs, uint32_t in)
{
    /* A stale range may be rebased only under the same file grant. This
     * also covers a partial verdict from a different member of the set. */
    struct efs_opid id;
    if (cn) {
        int rc = efs_client_publication_id(1, &id);
        if (rc != EFS_OK)
            return rc;
    }
    for (uint32_t k = 0; k < cn; k++) {
        const struct efs_chunk_rec *rec = &crecs[k];
        if (k && crecs[k-1].ino == rec->ino && crecs[k-1].file_generation == rec->file_generation &&
            crecs[k-1].delegation_grant == rec->delegation_grant)
            continue;
        struct efs_delegation_view view;
        int rc = efs_client_delegation_view_retry(rec->ino, rec->file_generation, &id, &view);
        if (rc != EFS_OK)
            return rc;
        int owner_only = view.phase == EFS_DELEG_EXCLUSIVE || view.phase == EFS_DELEG_RECALL ||
                         view.phase == EFS_DELEG_PAUSING;
        if (rec->delegation_grant ? (!owner_only || !view.owner || view.grant != rec->delegation_grant)
                                  : owner_only)
            return EFS_ERR_DELEGATION;
    }
    for (uint32_t k=0;k<in;k++)
        if (irecs[k].ino) (void)report_replay_stale(irecs[k].ino);
    uint64_t live=report_snap_live(ds);
    int rc=stale_repull_replay(ds,only_ino,crecs,cseq,cn);
    if (report_snap_live(ds) < live)
        for (uint32_t k=0;k<in;k++)
            report_owed_keep(irecs[k].ino);
    return rc;
}

/* Records of the snapshot still to publish. */
static uint64_t report_snap_live(const struct dirty_snap *ds)
{
    uint64_t n = 0;
    for (uint64_t i = 0; i < ds->chunk_count; i++)
        n += ds->chunk_inos[i] != 0;
    return n;
}

/* K171: records of this publication applied. That is the operation's progress
 * and renews a sync REPORT's own wait (NULL without a wait scope). Each record
 * applies once, so the renewals end. Nothing else renews that wait: not a
 * replay's PUT acknowledgement, not a host view another writer moved. */
__thread void (*efs_client_recall_progress)(efs_ino_t);
__thread const struct efs_unknown_report *efs_reclaimed_report;
/* D86: the last run ended on the members' final refusal (the same records refused twice against the same state). */
static __thread int t_report_refused;

static void report_applied(struct efs_wait *applied, efs_ino_t ino)
{
    if (ino && efs_client_recall_progress)
        efs_client_recall_progress(ino);
    if (ino)
        efs_file_stored(ino);
    efs_wait_event();
    if (t_bg_report)
        efs_progress_event(t_bg_report);
    if (applied)
        efs_wait_moved(applied, efs_wait_now_ms());
}

/* K208: the file's epoch rose between two refused rounds, so this call waits on whoever raises it. That wait has no
 * end of its own while they go on, so here, and only here, any signal ends the call (EINTR), not just SIGKILL. */
static void report_waits_on_epoch(struct efs_wait *applied, efs_ino_t ino)
{
    static int told;

    if (efs_wait_interrupted()) {
        efs_wait_cancel(efs_wait_record());
        return;
    }
    efs_wait_moved(applied, efs_wait_now_ms());
    if (!__atomic_exchange_n(&told, 1, __ATOMIC_RELAXED))
        fprintf(stderr, "report-wait ino=%llu: another mount keeps truncating or appending to this file; fsync() and "
                "write() wait until a publication gets through, a signal ends the wait with EINTR (logged once)\n",
                (unsigned long long)ino);
}

/* Phase 2b: report the dirty set to the metadata primary (chunk mappings +
 * inode size/mtime) instead of blob-flushing the whole table. The primary
 * applies them to its in-memory table; the server meta-flush thread persists
 * them (or, for sync=1, commits before replying — the fsync durability
 * barrier). On success the dirty set is dropped; on failure it is merged back
 * so the next flush retries. The dirty set / rebase machinery is unchanged —
 * only the flush mechanism (blob PUT -> targeted RPC) differs. */
int efs_client_report_dirty(int sync)
{
    return efs_client_report_dirty_ino(0, sync);
}

/* only_ino=0 reports the whole dirty set. A per-file fsync passes the ino
 * so 9 concurrent 2g jobs do not build one 147k-rec REPORT (that times
 * out as NET). Other inodes stay dirty. */
#if EFS_FAULTS
#ifndef EFS_FAULT_FILE
#define EFS_FAULT_FILE "/tmp/efs/fault"
#endif
static int report_fault_withhold(efs_ino_t ino, uint32_t ci)
{
    char line[128], pair[96];
    const char *target = getenv("EFS_FAULT_WITHHOLD");
    const char *path = getenv("EFS_FAULT_REPORT_FILE");
    FILE *file = fopen(path && *path ? path : EFS_FAULT_FILE, "r");
    if (file) {
        target = NULL; /* OFF/empty file overrides the startup environment */
        if (fgets(line, sizeof(line), file) &&
            sscanf(line, "WITHHOLD %95s", pair) == 1)
            target = pair;
        fclose(file);
    }
    if (target && !strcmp(target, "ALL"))
        return 1;
    unsigned long long target_ino;
    unsigned target_ci;
    char trailing;
    return target && sscanf(target, "%llu:%u%c", &target_ino,
                             &target_ci, &trailing) == 2 &&
           target_ino == (unsigned long long)ino && target_ci == ci;
}
#endif


/* WITHHOLD omits the selected record BEFORE RPC serialization. Successful
 * transmitted records are reconciled through the normal authoritative
 * repull; the local batch remains incomplete while an omitted record exists. */
static int report_send_records(const struct efs_chunk_rec *records, uint32_t n,
                                const struct efs_ino_size_rec *inodes, uint32_t ni,
                                int sync, const struct efs_report_pubid *pubid)
{
#if EFS_FAULTS
    uint32_t withheld = 0;
    for (uint32_t i = 0; i < n; ++i)
        withheld += report_fault_withhold(records[i].ino, records[i].chunk_index);
    if (withheld) {
        struct efs_chunk_rec *send = malloc((size_t)n * sizeof(*send));
        if (!send)
            return EFS_ERR_NOMEM;
        uint32_t count = 0;
        for (uint32_t i = 0; i < n; ++i)
            if (!report_fault_withhold(records[i].ino, records[i].chunk_index))
                send[count++] = records[i];
        int rc = count || ni ? efs_client_rpc_report_dirty_pub(
            g_client.export_id, send, count, inodes, ni, sync, pubid) : EFS_OK;
        free(send);
        return count < n && rc == EFS_OK ? EFS_ERR_STALE : rc;
    }
#endif
    return efs_client_rpc_report_dirty_pub(g_client.export_id, records,
                                           n, inodes, ni, sync, pubid);
}

static int report_retry_pause(unsigned delay_us)
{
    uint64_t deadline = efs_client_rpc_deadline_ms();
    uint64_t now = report_clock_ms();
    if (deadline && now >= deadline)
        return EFS_ERR_BUSY;
    if (deadline && deadline - now < (delay_us + 999u) / 1000u)
        delay_us = (unsigned)(deadline - now) * 1000u;
    usleep(delay_us);
    return efs_client_rpc_past_deadline() || efs_wait_cancelled() ? EFS_ERR_BUSY : EFS_OK;
}

/* W77: one publication id per built REPORT; a re-send of the same records
 * reuses it, a rebuild mints a new one. */
static uint64_t report_sequence;

uint64_t efs_client_last_report_sequence(void)
{
    return __atomic_load_n(&report_sequence, __ATOMIC_ACQUIRE);
}

static void report_pubid_mint(struct efs_report_pubid *id)
{
    struct timespec ts;

    clock_gettime(CLOCK_REALTIME, &ts);
    id->mint_ns = (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
    id->seq = __atomic_add_fetch(&report_sequence, 1, __ATOMIC_RELEASE);
}

/* K224: set while this thread holds idx_mu through report_snapshot_lock. */
static __thread int t_report_idx;

/* A single-file REPORT snapshots only that inode's marks and rows. Taking
 * every directory stripe lets an unrelated long write stall every close.
 * The index mutex still protects shared table/slab allocation; the global
 * client mutex retains eviction and whole-snapshot exclusion. No RPC runs
 * under these guards. Whole-set snapshots retain their original coverage and
 * take the index mutex for each table read (report_get_chunk, report_get_inode):
 * held across the set it made every cached read() wait for the whole snapshot
 * (K224: 4 to 7 ms at 1,000 and 1,300 files). */
static void report_snapshot_lock(efs_ino_t ino)
{
    if (!ino) { efs_client_table_lock(); return; }
    pthread_mutex_lock(&g_client.lock);
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    t_report_idx = 1;
}

static void report_snapshot_unlock(efs_ino_t ino)
{
    if (!ino) { efs_client_table_unlock(); return; }
    t_report_idx = 0;
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);
    pthread_mutex_unlock(&g_client.lock);
}

#if EFS_FAULTS /* tests/faults/fullwait-client */
/* The hold of report_fault_hold, with the table lock given up while it lasts. */
static void report_fault_hold_wait(efs_ino_t ino, uint64_t ms, uint64_t files, const char *what)
{
    report_snapshot_unlock(ino);
    if (ms) {
        fprintf(stderr, "fault-report-%s ms=%llu files=%llu\n", what, (unsigned long long)ms, (unsigned long long)files);
        usleep((useconds_t)(ms * 1000u));
    }
    report_snapshot_lock(ino);
}
#endif

/* K224: one table read inside a snapshot; only_ino 0 is the whole set, which does not hold idx_mu by itself. */
static int report_get_chunk(efs_ino_t only_ino, efs_ino_t ino, uint32_t ci, struct efs_chunk_entry *ce)
{
    if (!only_ino)
        pthread_mutex_lock(&g_client.idx_mu);
    int rc = efs_export_get_chunk(&g_client.export, ino, ci, ce);
    if (!only_ino)
        pthread_mutex_unlock(&g_client.idx_mu);
    return rc;
}

static int report_get_inode(efs_ino_t only_ino, efs_ino_t ino, struct efs_inode *inode)
{
    if (!only_ino)
        pthread_mutex_lock(&g_client.idx_mu);
    int rc = efs_export_get_inode(&g_client.export, ino, inode);
    if (!only_ino)
        pthread_mutex_unlock(&g_client.idx_mu);
    return rc;
}

/* K38 bound: what one REPORT sent in its last STALE rounds. `stale` counts
 * the consecutive STALE rounds that sent this exact record. */
struct report_streak {
    efs_ino_t ino;
    uint32_t ci;
    uint32_t stale;
    uint64_t gen, base;
    uint32_t off, len;
    uint32_t alone; /* K514: in a round's build: the record would be judged stuck but for the count */
};

static int report_streak_cmp(const void *a, const void *b)
{
    const struct report_streak *x = a, *y = b;

    if (x->ino != y->ino)
        return x->ino < y->ino ? -1 : 1;
    return x->ci < y->ci ? -1 : x->ci > y->ci;
}

static const struct report_streak *report_streak_find(const struct report_streak *st,
                                                      uint32_t n, efs_ino_t ino,
                                                      uint32_t ci)
{
    struct report_streak key = {.ino = ino, .ci = ci};

    return n ? bsearch(&key, st, n, sizeof(*st), report_streak_cmp) : NULL;
}

static int report_streak_same(const struct report_streak *s,
                              const struct efs_chunk_rec *r)
{
    return s->gen == r->chunk_generation && s->base == r->base_gen &&
           s->off == r->delta_off && s->len == r->delta_len;
}

/* The round that sent crecs[0..cn) got STALE. On NOMEM the previous streaks
 * stay (the bound may come one round late; the REPORT budget still holds).
 * K514: only a round the record lost on its own counts (judged[].alone, taken when the round was built); a STALE
 * with a unit on the committed base says nothing about the record. */
static void report_streak_note(struct report_streak **st, uint32_t *n,
                               const struct efs_chunk_rec *crecs, uint32_t cn,
                               const struct report_streak *judged, uint32_t nj)
{
    struct report_streak *next = cn ? malloc((size_t)cn * sizeof(*next)) : NULL;

    if (cn && !next)
        return;
    for (uint32_t k = 0; k < cn; k++) {
        const struct report_streak *was =
            report_streak_find(*st, *n, crecs[k].ino, crecs[k].chunk_index);
        const struct report_streak *j =
            report_streak_find(judged, nj, crecs[k].ino, crecs[k].chunk_index);
        next[k] = (struct report_streak){
            .ino = crecs[k].ino, .ci = crecs[k].chunk_index,
            .stale = !(j && j->alone) ? 0 : was && report_streak_same(was, &crecs[k]) ? was->stale + 1 : 1,
            .gen = crecs[k].chunk_generation, .base = crecs[k].base_gen,
            .off = crecs[k].delta_off, .len = crecs[k].delta_len};
    }
    if (cn)
        qsort(next, cn, sizeof(*next), report_streak_cmp);
    free(*st);
    *st = next;
    *n = cn;
}

/* K122 no-progress exit: what one STALE round sent, as a 64-bit digest of
 * every record's identity (chunk, object, ticket, CAS base, delta view, span).
 * A round that sends exactly what the previous STALE round sent, and is
 * refused again, replayed nothing and committed nothing; the host's reason
 * does not change on a resend, so the error is returned instead of looping to
 * the deadline (B-1: 340 rounds per 8 s, retained=1 replayed=0, for a refusal
 * that is not the stamp guard). */
static uint64_t report_round_sig(const struct efs_chunk_rec *r, uint32_t cn)
{
    uint64_t h = 1469598103934665603ull;

    for (uint32_t k = 0; k < cn; k++) {
        const uint64_t f[9] = {r[k].ino, r[k].chunk_index, r[k].chunk_generation,
            r[k].put_seq, r[k].base_gen, r[k].delta_base_n, r[k].delta_base_seq,
            r[k].delta_off, r[k].delta_len};

        for (unsigned i = 0; i < 9; i++)
            h = (h ^ f[i]) * 1099511628211ull;
    }
    return h | 1;
}

/* What the pull showed of one record's chunk, folded into the round's view
 * hash: another writer's publish moves it, so a changed view is progress. */
static uint64_t report_view_mix(uint64_t h, const struct efs_chunk_entry *ce)
{
    h = ((h ^ ce->generation) * 1099511628211ull ^ ce->ndelta) * 1099511628211ull;
    return (h ^ ce->delta_seq) * 1099511628211ull;
}

/* 1 when this STALE round sent the records the previous STALE round sent,
 * against the same pulled host state. An empty rebuild has nothing to compare
 * (and its two seeds cancel): the loop sends the inode records instead. */
static int report_no_progress(uint64_t *prev, const struct efs_chunk_rec *r,
                              uint32_t cn, uint64_t view_h)
{
    uint64_t sig;

    if (!cn) {
        *prev = 0;
        return 0;
    }
    sig = report_round_sig(r, cn) ^ view_h;
    if (sig == *prev)
        return 1;
    *prev = sig;
    return 0;
}

/* A STALE of this record would be its own loss: it goes on a CAS base other than the chunk's committed
 * generation. */
static int report_rec_lost_alone(const struct efs_chunk_rec *r, uint64_t committed)
{
    if (r->base_gen == EFS_CHUNK_BASE_UNCOND || r->base_gen == committed)
        return 0;
    /* The export table also carries our unpublished PUT placeholder. For
     * a full image, observing its own generation there is not proof that
     * the server's CAS base moved: an absent row still expects base zero.
     * The STALE classifier alone may ACK a fresh authoritative match. Do
     * not convert a unit bystander's unchanged owned retry into permanent
     * writeback failure from this ambiguous table observation. The normal
     * REPORT attempt/deadline and failed-rebase bounds still apply. */
    return r->delta_len || r->chunk_generation != committed;
}

/* A rebuilt record that two consecutive STALE rounds already sent unchanged,
 * on a CAS base other than the chunk's committed generation, can only lose
 * again (the base never comes back) and takes its K32 unit with it. Its
 * replay changed nothing: stop sending it. A record on the committed base
 * lost with its unit, not on its own, and stays. */
static const struct report_streak *report_rec_stuck(const struct report_streak *st,
                                                    uint32_t n,
                                                    const struct efs_chunk_rec *r,
                                                    uint64_t committed)
{
    const struct report_streak *was;

    if (!report_rec_lost_alone(r, committed))
        return NULL;
    was = report_streak_find(st, n, r->ino, r->chunk_index);
    return was && was->stale >= 2 && report_streak_same(was, r) ? was : NULL;
}

/* K231: one entry per file in the repair list; false when it is full and the file is not in it. */
static int report_repair_add(efs_ino_t *repair, uint32_t *n, efs_ino_t ino)
{
    for (uint32_t r = 0; r < *n; r++)
        if (repair[r] == ino)
            return 1;
    if (*n >= EFS_REPORT_REPAIR_MAX)
        return 0;
    repair[(*n)++] = ino;
    return 1;
}

/* K231: files whose records the last report_dirty_ino_run held for want of a size record. They are not waiting for a
 * unit or a writer: a sync caller that finds them twice ends with EIO and does not wait for rounds that cannot differ. */
static __thread uint32_t t_report_unsized;

static int report_dirty_ino_run(efs_ino_t only_ino, int sync,
                               uint64_t completion_deadline, int *resolved_stale,
                               struct efs_wait *applied)
{
    *resolved_stale = 0;
    t_report_refused = 0;
    t_run_progress = 0;
    t_shape_capped = 0;
    t_report_unsized = 0;
    if (efs_client_rpc_past_deadline())
        return EFS_ERR_BUSY;
    struct dirty_snap ds;
    int pub = -1;
    memset(&ds, 0, sizeof(ds));

    /* W41: no process-wide report lock. An inode is published by at most
     * one REPORT at a time (pub slot). A sync caller (fsync/close/
     * setattr drain) whose inode is in flight waits for that REPORT and
     * then publishes what accumulated since; an async caller leaves it
     * for the next kick. A whole-set REPORT skips in-flight inodes. */
    efs_client_ensure_dir_locks();
    /* Fast exits, no table lock. */
    pthread_mutex_lock(&g_client.dirty_mu);
    if ((only_ino && !sync && pub_has_locked(only_ino)) ||
        (g_idirty_n == 0 && !g_client.meta_dirty && !sync) ||
        (only_ino && !sync && !idirty_find(only_ino))) {
        pthread_mutex_unlock(&g_client.dirty_mu);
        return EFS_OK;
    }
    pthread_mutex_unlock(&g_client.dirty_mu);

    /* Take the pub slot BEFORE detaching the marks, so the inode never
     * reads clean while its REPORT is being set up. The slot is waited for
     * with no table lock held (the in-flight REPORT needs it to finish); lock
     * order is table lock, then dirty_mu. */
    uint64_t slot_begin = report_clock_ms();
    pthread_mutex_lock(&g_client.dirty_mu);
    pub = sync ? pub_get_locked(only_ino, 1, 0)
               : pub_try_report_locked(only_ino);
    pthread_mutex_unlock(&g_client.dirty_mu);
    if (pub < 0) {
        if (!sync)
            return EFS_OK;
        fprintf(stderr, "report-slot-timeout ino=%llu wait_ms=%llu\n",
                (unsigned long long)only_ino,
                (unsigned long long)(report_clock_ms()-slot_begin));
        return EFS_ERR_BUSY;
    }
    uint64_t slot_waited = report_clock_ms() - slot_begin; /* behind another REPORT */
    report_snapshot_lock(only_ino);
    pthread_mutex_lock(&g_client.dirty_mu);
    dirty_snap_save_locked(&ds, only_ino);
    pub_slots[pub].pressure_records = ds.ino_count + 2 * ds.chunk_count;
    pub_slots[pub].files = only_ino ? 0 : ds.held_count;
    pub_slots[pub].since_ms = ds.since_ms;
    /* Keep these inodes reading as dirty until the owner has the size. */
    if (!only_ino) {
        pub_slots[pub].keys = ds.held_keys;
        pub_slots[pub].mask = ds.held_mask;
    }
    pthread_mutex_unlock(&g_client.dirty_mu);

    /* Build chunk + inode size/mtime recs from the live table (still holding
     * the table lock so the entries are consistent). */
    struct efs_chunk_rec *crecs = NULL;
    uint64_t *cseq = NULL;
    struct efs_ino_size_rec *irecs = NULL;
    uint32_t cn = 0, in = 0;
    struct report_streak *judged = NULL; /* K514: the built round's verdicts; one allocation with cseq */
    uint32_t nj = 0;
    /* Chunk-rec inos whose staged row was missing: validated by a read-only
     * server getattr after the snapshot unlock (RPCs do not belong under the
     * table lock). Bounded; beyond the cap the rec ships without a size
     * and the server rejects the batch (visible EIO, retained, retried). */
    efs_ino_t repair[EFS_REPORT_REPAIR_MAX];
    uint32_t n_repair = 0;
    efs_ino_t gone[EFS_REPORT_REPAIR_MAX]; /* K231: the server has no such file: its records ship and are skipped */
    uint32_t n_gone = 0;
    /* W77: units this REPORT carries whole, and records held back. */
    struct unit_sent *usent = NULL;
    struct report_held *uheld = NULL;
    uint32_t nusent = 0, nuheld = 0;
    struct efs_report_pubid pubid;
    uint64_t report_sent = 0; /* W155: nodes this pubid reached (bit nid-1) */
    int shape_rc;
    /* A chunk rec whose ino has no irec is REJECTED by the server
     * (raft_host.c report loop, "pack-nosize"): an EOF guessed from the
     * chunk end would commit to the grow-only lane MAX and a later irec
     * could not shrink it — ecopy's mpfr Makefile.in was 32398 bytes on
     * XFS and 131072 on efs (Sep 30 03:18:27, ecopy.strace). The ino mark
     * trails the chunk mark on every write path, so a snapshot taken
     * between the two would ship the chunk alone. Count the chunk inos
     * that are not in the ino set and reserve irecs for them. */
    uint64_t extra_cap = 0;
    for (uint64_t i = 0; i < ds.chunk_count; i++) {
        if (ds.chunk_inos[i] &&
            !dirty_set_has(ds.ino_keys, ds.ino_mask, ds.chunk_inos[i]))
            extra_cap++;
    }
    /* calloc: flags/padding must be zero on the wire. */
    if (ds.chunk_count) {
        crecs = calloc(ds.chunk_count, sizeof(*crecs));
        cseq = calloc(ds.chunk_count, sizeof(*cseq) + sizeof(*judged));
        if (cseq)
            judged = (struct report_streak *)(cseq + ds.chunk_count);
    }
    uint64_t *icap = NULL; /* K188: per irec, the cached size; one allocation with irecs */
    if (ds.ino_count + extra_cap)
        irecs = calloc(ds.ino_count + extra_cap, sizeof(*irecs) + sizeof(*icap));
    if (irecs)
        icap = (uint64_t *)(irecs + ds.ino_count + extra_cap);
    int fault_fail = 0; /* EFS_FAULTS: the hold below fails the REPORT through the allocation-failure exit */
#if EFS_FAULTS
    unsigned fault_hold_ms, fault_slow_ms;
    if (report_fault_hold(only_ino, sync, ds.ino_count + ds.chunk_count, &fault_hold_ms, &fault_slow_ms)) {
        fault_fail = 1;
        report_fault_hold_wait(only_ino, fault_hold_ms, ds.ino_count, "hold");
    } else if (fault_slow_ms) {
        report_fault_hold_wait(only_ino, (uint64_t)fault_slow_ms * (ds.ino_count + ds.chunk_count), ds.ino_count, "slow");
    }
#endif
    if (ds.take_failed || fault_fail || (ds.chunk_count && (!crecs || !cseq)) ||
        ((ds.ino_count + extra_cap) && !irecs)) {
        free(crecs);
        free(cseq);
        free(irecs);
        /* table lock held (not dirty_mu — the marks take it internally).
         * Re-mark, then release the slot, then free (see the tail). */
        dirty_snap_remark_locked(&ds);
        report_release(pub, only_ino, &ds);
        dirty_snap_free(&ds);
        report_snapshot_unlock(only_ino);
        report_drain_again(100);
        return EFS_ERR_NOMEM;
    }
    /* W41: a per-inode snapshot holds only only_ino's marks (the old
     * process-wide snapshot re-marked every other inode here). */
    for (uint64_t i = 0; i < ds.chunk_count; i++) {
        struct efs_chunk_entry ce;
        if (!ds.chunk_inos[i])
            continue;
        if (only_ino && ds.chunk_inos[i] != only_ino)
            continue;
        if (report_get_chunk(only_ino, ds.chunk_inos[i], ds.chunk_idxs[i], &ce) != 0) {
            /* truncated away before the report; skip */
            putid_drop(ds.chunk_inos[i], ds.chunk_idxs[i], 0);
            continue;
        }
        crecs[cn].ino = ds.chunk_inos[i];
        crecs[cn].chunk_index = ds.chunk_idxs[i];
        memcpy(crecs[cn].nodes, ce.fragment_nodes, sizeof(crecs[cn].nodes));
        memcpy(crecs[cn].checksums, ce.checksums, sizeof(crecs[cn].checksums));
        crecs[cn].delta_off = 0;
        crecs[cn].delta_len = 0;
        crecs[cn].delta_base_n = 0;
        crecs[cn].delta_base_seq = 0;
        crecs[cn].publish_epoch = 0;
        crecs[cn].publish_flags = 0;
        cseq[cn] = 0;
        if (!report_fill_owned(ds.chunk_inos[i], ds.chunk_idxs[i],
                               &crecs[cn], &cseq[cn], ce.fragment_nodes)) {
            ds.chunk_inos[i] = 0;
            continue;
        }
        cbase_apply(&crecs[cn]);
        judged[nj++] = (struct report_streak){.ino = crecs[cn].ino, .ci = crecs[cn].chunk_index,
                                              .alone = report_rec_lost_alone(&crecs[cn], ce.generation)};
        cn++;
    }
    if (nj) /* a record the shaping below holds back leaves an unused verdict: looked up by (ino, chunk), harmless */
        qsort(judged, nj, sizeof(*judged), report_streak_cmp);
    shape_rc = report_units_shape(crecs, cseq, &cn, &usent, &nusent, &uheld, &nuheld);
    report_pubid_mint(&pubid);
    report_sent = 0;
    if (shape_rc != EFS_OK) {
        free(crecs);
        free(cseq);
        free(irecs);
        free(usent);
        free(uheld);
        dirty_snap_remark_locked(&ds);
        report_release(pub, only_ino, &ds);
        dirty_snap_free(&ds);
        report_snapshot_unlock(only_ino);
        report_drain_again(100);
        return shape_rc;
    }
    for (uint64_t i = 0; i <= ds.ino_mask; i++) {
        if (!ds.ino_keys || !ds.ino_keys[i])
            continue;
        if (only_ino && ds.ino_keys[i] != only_ino)
            continue;
        struct efs_inode inode;
        if (report_get_inode(only_ino, ds.ino_keys[i], &inode) != 0) {
            /* No staged row. K231: its chunk records are not sent without a size record: the repair pass below asks
             * the server (NOT_FOUND: the file is gone, its records ship and are skipped; otherwise they are held). */
            for (uint32_t c = 0; c < cn; c++)
                if (crecs[c].ino == ds.ino_keys[i]) {
                    (void)report_repair_add(repair, &n_repair, ds.ino_keys[i]);
                    break;
                }
            continue;
        }
        irecs[in].ino = ds.ino_keys[i];
        icap[in] = inode.size;
        irecs[in].mtime = inode.mtime;
        irecs[in].mtime_nsec = inode.mtime_nsec;
        if (efs_client_mtime_is_pinned(ds.ino_keys[i]))
            irecs[in].flags = EFS_INO_REC_F_TIMES;
        irecs[in].atime = inode.atime;
        in++;
    }
    /* Every chunk rec travels with its ino's size (see extra_cap). Inos in
     * the ino set were handled above (the set test is O(1); the irec scan
     * runs only for the rare chunk-only ino). */
    for (uint32_t c = 0; c < cn && extra_cap; c++) {
        efs_ino_t cino = crecs[c].ino;
        uint32_t k;
        struct efs_inode inode;

        if (dirty_set_has(ds.ino_keys, ds.ino_mask, cino))
            continue;
        for (k = 0; k < in; k++)
            if (irecs[k].ino == cino)
                break;
        if (k < in)
            continue;
        if (report_get_inode(only_ino, cino, &inode) != 0) {
            /* Staged row unavailable: the shard tab may not be instantiated
             * (transient), or the inode was unlinked mid-report. Defer the
             * decision to the repair pass below the snapshot unlock. */
            (void)report_repair_add(repair, &n_repair, cino);
            continue;
        }
        irecs[in].ino = cino;
        icap[in] = inode.size;
        irecs[in].mtime = inode.mtime;
        irecs[in].mtime_nsec = inode.mtime_nsec;
        if (efs_client_mtime_is_pinned(cino))
            irecs[in].flags = EFS_INO_REC_F_TIMES;
        irecs[in].atime = inode.atime;
        in++;
        extra_cap--;
    }
    report_snapshot_unlock(only_ino);

    /* Repair chunk-rec inos whose staged row was missing at snapshot time.
     * Read the server row for its times without adopting it into the local
     * staging table. Its size is never claimed (K188): the claim is this
     * client's written end; with none known report_claim_sizes holds the
     * file's records for a later REPORT. NOT_FOUND means the inode was unlinked
     * mid-report: its recs ship without a size and the server skips them. */
    for (uint32_t r = 0; r < n_repair; r++) {
        struct efs_inode ri;

        int grc = efs_client_rpc_getattr(g_client.export_id, repair[r], &ri);
        if (grc == EFS_ERR_NOT_FOUND && n_gone < EFS_REPORT_REPAIR_MAX)
            gone[n_gone++] = repair[r];
        if (grc != EFS_OK)
            continue;
        irecs[in].ino = repair[r];
        icap[in] = UINT64_MAX;
        irecs[in].mtime = ri.mtime;
        irecs[in].mtime_nsec = ri.mtime_nsec;
        if (efs_client_mtime_is_pinned(repair[r]))
            irecs[in].flags = EFS_INO_REC_F_TIMES;
        irecs[in].atime = ri.atime;
        in++;
    }
    t_report_unsized += report_hold_unsized(crecs, cseq, &cn, irecs, in, gone, n_gone, usent, &nusent, &uheld, &nuheld);
    in = report_claim_sizes(crecs, cseq, &cn, irecs, icap, in, usent, &nusent, &uheld, &nuheld);

    /* A flush of a clean fd (the rd() after wr() already published)
     * used to send a sync REPORT with no records. That is a Raft
     * commit per read-close — names_crazy_dirs pays it once per name. */
    if (cn == 0 && in == 0) {
        free(crecs);
        free(cseq);
        free(irecs);
        free(usent);
        nuheld = report_units_remark(uheld, nuheld);
        report_lost_ends(only_ino, &ds);
        report_release(pub, only_ino, &ds);
        free(uheld);
        dirty_snap_free(&ds);
        return nuheld ? EFS_ERR_AGAIN : EFS_OK;
    }

    /* Send the report as ONE batch to a dual-host voter (a node that is a
     * voter of every metadata group, so it can apply the whole batch
     * locally). NOT_PRIMARY follows the hint; transient NET/NO_QUORUM/BUSY
     * retried a few times. On failure the whole snap is merged back. */
    int rc = EFS_ERR_NET;
    /* W17.1: one sync report, 8s wall. The data flush is not capped.
     * A killed writer used to sit in this loop (64 STALE rounds, each
     * REPORT up to 16 retries) until the kernel FUSE request returned.
     * K171: in a wait scope (applied) there is no 8 s: the loop ends B after
     * the later of its start and the last records of it that applied. */
    struct timespec ts_budget;
    uint64_t budget0 = report_clock_ms();
    uint64_t outer = efs_client_rpc_deadline_ms();
    int hit_budget = 0, nstale = 0, nbusy = 0, rounds = 0;
    uint64_t t_rpc_ms = 0, t_replay_ms = 0, t_sleep_ms = 0;
    struct report_streak *streaks = NULL; /* K38 */
    uint64_t prev_sig = 0;                /* K122 no-progress exit */
    uint64_t prev_epoch = 0;              /* K208: the captured epoch of the previous STALE round */
    uint32_t nstreaks = 0, nstuck = 0, naborted = 0; /* K211: aborted answers, for a sync caller since the last replay */
    if (sync) {
        clock_gettime(CLOCK_MONOTONIC, &ts_budget);
        budget0 = (uint64_t)ts_budget.tv_sec * 1000ull +
                  (uint64_t)ts_budget.tv_nsec / 1000000ull;
        if (!applied && (!outer || outer > budget0 + 8000ull))
            efs_client_rpc_set_deadline_ms(budget0 + 8000ull);
        if (applied && !applied->since_ms)
            efs_wait_begin(applied);
    }
    /* STALE needs more than the NET budget: the peer fsyncs the same
     * chunk many times (n1 = 16 pwrite+fsync per 128 KiB) and each
     * publish invalidates this client's expected gen. K122: a replay that
     * loses to another live writer is a normal outcome, so the number of
     * STALE rounds is not a bound. The bounds are the 8 s budget of a sync
     * caller, or in a wait scope its wait for applied records (at that end
     * it gets EIO, report-loop below), the async cut at attempt 2 and the
     * attempt 7 cut of every non-STALE error. Rounds under a new id after an
     * aborted one (K211) end at the same budget and count towards neither cut. */
    for (int attempt = 0; ; attempt++) {
        if (sync) {
            struct timespec ts;
            uint64_t now;
            clock_gettime(CLOCK_MONOTONIC, &ts);
            now = (uint64_t)ts.tv_sec * 1000ull +
                  (uint64_t)ts.tv_nsec / 1000000ull;
            if ((applied ? own_wait_expired(applied)
                         : now >= budget0 + 8000ull) ||
                (efs_client_rpc_deadline_ms() &&
                 now >= efs_client_rpc_deadline_ms())) {
                hit_budget = 1;
                break;
            }
        }
        /* K171: after at least one answer time behind another REPORT, with
         * less than that left, no first copy is sent; the records stay
         * marked. Not every short deadline: the 1 s idle publication always
         * has less than one answer time. A sent one is re-sent as before:
         * that is how its outcome is learned. */
        uint64_t left;
        if (!report_sent && slot_waited >= EFS_RPC_ANSWER_MS &&
            efs_client_rpc_too_late(&left)) {
            fprintf(stderr, "report-late ino=%llu recs=%u waited_ms=%llu "
                    "left_ms=%llu: not sent, too little time left to wait for "
                    "its answer\n", (unsigned long long)only_ino, cn,
                    (unsigned long long)slot_waited, (unsigned long long)left);
            rc = EFS_ERR_BUSY;
            break;
        }
        rounds++;
#if EFS_FAULTS
        {
            /* test-only (K236): released with L, a sync REPORT is not sent and fails: a definite refusal, nothing to resolve */
            int unsent = 0;
            for (uint32_t k = 0; sync && k < cn; k++)
                unsent |= u1_fault_hold("report-send", crecs[k].ino, crecs[k].chunk_index) == EFS_ERR_IO;
            if (unsent) {
                rc = EFS_ERR_IO;
                break;
            }
        }
#endif
        {
            uint64_t t0 = report_mono_ms();

            for (uint32_t k = 0; k < cn; ++k)
                dcache_cycle_sent(&crecs[k], cseq[k]);
            /* K171: a background pass has no caller's end. It sends one
             * receive bound at a time, so that a lost reply comes back here. */
            if (!sync && !outer)
                efs_client_rpc_set_deadline_ms(report_clock_ms() +
                                               EFS_IO_TIMEOUT_MS + cn / 2);
            rc = report_send_records(crecs, cn, irecs, in, sync, &pubid);
#if EFS_FAULTS
            /* test-only (K225): the answer is here and not yet acted on; released with L it is lost */
            for (uint32_t k = 0; k < cn; k++)
                if (u1_fault_hold("reply", crecs[k].ino, crecs[k].chunk_index) == EFS_ERR_IO)
                    rc = EFS_ERR_IO;
#endif
            if (!sync && !outer)
                efs_client_rpc_set_deadline_ms(0);
            report_sent |= efs_client_rpc_last_sent();
            t_rpc_ms += report_mono_ms() - t0;
        }
        if (rc == EFS_ERR_STALE)
            nstale++;
        else if (rc == EFS_ERR_BUSY)
            nbusy++;
        if (rc == EFS_OK)
            break;
        if (rc == EFS_ERR_REPORT_ABORTED) {
            /* K211: that id is decided ABORT and applied nothing: no resend of it can succeed, the same records go
             * again under a new one, at the BUSY pace. What the caller gets if none gets through is BUSY. These
             * rounds do not count towards the cuts on attempt; a background pass stops at the third. */
            rc = EFS_ERR_BUSY;
            naborted++;
            report_pubid_mint(&pubid);
            report_sent = 0; /* nothing of the new id is sent, and the old one applied nothing: nothing to resolve */
            if ((!sync && naborted >= 3) || report_yields(sync, pub, only_ino, rounds, cn, rc))
                break;
            uint64_t sleep0 = report_clock_ms();
            int pause_rc = report_retry_pause(EFS_BUSY_PACE_MS(naborted - 1) * 1000u);
            t_sleep_ms += report_clock_ms() - sleep0;
            if (pause_rc != EFS_OK) {
                hit_budget = 1;
                break;
            }
            if (report_yields(sync, pub, only_ino, rounds, cn, rc))
                break;
            prev_sig = 0; /* not two STALE rounds in a row */
            attempt--;
            continue;
        }
        if (rc == EFS_ERR_STALE) {
            /* Inode records are immutable in this detached snapshot. With
             * no chunk to repull/replay, another send cannot change a
             * definite refusal. Retain the dirty snapshot below; STALE is
             * never an acknowledgement or permission to retire ownership. */
            if (!cn)
                break;
            unsigned slp;
            /* An async REPORT does not spin 64 STALE rounds (it used to
             * hold the process-wide report lock while doing so and
             * starved posix symlink/utimens for 15 s after
             * dir_many_files; W41 removed that lock, but a whole-set
             * async REPORT still parks every inode it carries). A later
             * fsync/close retries. */
            if (!sync && attempt >= 2)
                break;
            report_streak_note(&streaks, &nstreaks, crecs, cn, judged, nj);
            /* Back off BEFORE the replay, not after it: the replay admits new
             * tickets, and a ticket is late (K122) when another image
             * publishes between its admission and its REPORT. A pause in
             * that gap made a loser lose again, round after round. */
            slp = 2000u * (unsigned)(attempt + 1);
            if (slp > 20000u)
                slp = 20000u;
            uint64_t sleep0 = report_clock_ms();
            int pause_rc = report_retry_pause(slp);
            t_sleep_ms += report_clock_ms() - sleep0;
            if (pause_rc != EFS_OK) {
                rc = pause_rc;
                hit_budget = 1;
                break;
            }
            {
                uint64_t t0 = report_mono_ms();

                uint64_t live = report_snap_live(&ds);
                int replay_rc = report_replay_snapshot(&ds, only_ino, crecs, cseq, cn, irecs, in);
                /* Only a record found applied leaves the snapshot there. */
                if (report_snap_live(&ds) < live)
                    report_applied(applied, only_ino);
                if (replay_rc != EFS_OK) {
                    rc = replay_rc;
                    break;
                }
                /* K211: a caller's pace starts again after a replay, or at its top pace every resend after the pause
                 * is STALE. A background pass keeps the count: it stops at the third. */
                if (sync)
                    naborted = 0;
                t_replay_ms += report_mono_ms() - t0;
            }
            report_snapshot_lock(only_ino);
            uint64_t view_h = 1469598103934665603ull; /* what the pull showed of every record's chunk */
            uint64_t epoch_max = 0;
            cn = 0;
            nj = 0;
            for (uint64_t i = 0; i < ds.chunk_count; i++) {
                struct efs_chunk_entry ce;
                if (!ds.chunk_inos[i])
                    continue;
                if (only_ino && ds.chunk_inos[i] != only_ino)
                    continue;
                if (report_get_chunk(only_ino, ds.chunk_inos[i], ds.chunk_idxs[i], &ce) != 0) {
                    putid_drop(ds.chunk_inos[i], ds.chunk_idxs[i], 0);
                    continue;
                }
                crecs[cn].ino = ds.chunk_inos[i];
                crecs[cn].chunk_index = ds.chunk_idxs[i];
                memcpy(crecs[cn].nodes, ce.fragment_nodes,
                       sizeof(crecs[cn].nodes));
                memcpy(crecs[cn].checksums, ce.checksums,
                       sizeof(crecs[cn].checksums));
                crecs[cn].delta_off = 0;
                crecs[cn].delta_len = 0;
                crecs[cn].delta_base_n = 0;
                crecs[cn].delta_base_seq = 0;
                crecs[cn].publish_epoch = 0;
                crecs[cn].publish_flags = 0;
                cseq[cn] = 0;
                if (!report_fill_owned(ds.chunk_inos[i], ds.chunk_idxs[i],
                                       &crecs[cn], &cseq[cn], ce.fragment_nodes)) {
                    ds.chunk_inos[i] = 0;
                    continue;
                }
                cbase_apply(&crecs[cn]);
                if (crecs[cn].publish_epoch > epoch_max)
                    epoch_max = crecs[cn].publish_epoch;
                view_h = report_view_mix(view_h, &ce);
                const struct report_streak *stuck =
                    report_rec_stuck(streaks, nstreaks, &crecs[cn], ce.generation);
                if (stuck) {
                    /* Fail this record closed: the inode's writeback error
                     * reaches write/fsync/close; the rest of the unit goes. */
                    fprintf(stderr, "report-stuck ino=%llu ci=%u gen=%llx base=%llx "
                            "committed=%llx span=%u+%u stale_rounds=%u: not re-sent, "
                            "writeback error\n", (unsigned long long)crecs[cn].ino,
                            crecs[cn].chunk_index,
                            (unsigned long long)crecs[cn].chunk_generation,
                            (unsigned long long)crecs[cn].base_gen,
                            (unsigned long long)ce.generation, crecs[cn].delta_off,
                            crecs[cn].delta_len, stuck->stale);
                    uint64_t owed = wb_error_record_add(crecs[cn].ino);
                    if (!dcache_identity_abandon(crecs[cn].ino, crecs[cn].chunk_index,
                                                 crecs[cn].chunk_generation, cseq[cn]) && owed)
                        wb_error_record_discarded(crecs[cn].ino, owed);
                    putid_drop_snapshot(crecs[cn].ino, crecs[cn].chunk_index,
                                        crecs[cn].chunk_generation, cseq[cn]);
                    ds.chunk_inos[i] = 0;
                    nstuck++;
                    continue;
                }
                judged[nj++] = (struct report_streak){.ino = crecs[cn].ino, .ci = crecs[cn].chunk_index,
                                                      .alone = report_rec_lost_alone(&crecs[cn], ce.generation)};
                cn++;
            }
            if (nj)
                qsort(judged, nj, sizeof(*judged), report_streak_cmp);
            /* A rebuilt REPORT is a new publication with its own units. */
            shape_rc = report_units_shape(crecs, cseq, &cn, &usent, &nusent,
                                          &uheld, &nuheld);
            t_report_unsized += report_hold_unsized(crecs, cseq, &cn, irecs, in, gone, n_gone, usent, &nusent, &uheld, &nuheld);
            in = report_claim_sizes(crecs, cseq, &cn, irecs, icap, in, usent, &nusent, &uheld, &nuheld);
            report_pubid_mint(&pubid);
            report_sent = 0;
            report_snapshot_unlock(only_ino);
            if (shape_rc != EFS_OK) {
                rc = shape_rc;
                break;
            }
            /* K208: the file's epoch rose since the previous round: another mount's truncate or append landed between
             * the pulls, a cluster that answers and a file that changes, not a stuck one. That renews this wait as an
             * applied record does (D64: a call waits on progress; an unchanged epoch renews nothing). */
            if (applied && prev_epoch && epoch_max > prev_epoch)
                report_waits_on_epoch(applied, only_ino);
            if (epoch_max > prev_epoch)
                prev_epoch = epoch_max; /* only up: members that answer 5, 6, 5, 6 renew once */
            /* Two refusals in a row of the same records against the same
             * host state: nothing was replayed, committed or moved by
             * anyone, and the host's answer does not change on a resend.
             * A host that moved between the rounds is progress (a race
             * with another writer), and keeps the loop going. */
            if (report_no_progress(&prev_sig, crecs, cn, view_h)) {
                fprintf(stderr, "report-no-progress rounds=%d records=%u: the "
                        "previous round sent the same records against the same "
                        "host state and was refused the same way\n", rounds, cn);
                t_report_refused = 1;
                break; /* rc is the host's STALE */
            }
            continue;
        }
        /* NOT_FOUND here is not a missing inode: the server skips a
         * deleted row and replies OK. What still arrives is a Raft
         * index a snapshot ate under the propose. Retry it like BUSY.
         * Failing the first one is the 9-client fsync EIO. */
        if (rc != EFS_ERR_NET && rc != EFS_ERR_NO_QUORUM &&
            rc != EFS_ERR_NOT_PRIMARY && rc != EFS_ERR_BUSY &&
            rc != EFS_ERR_NOT_FOUND)
            break;
        if (report_yields(sync, pub, only_ino, rounds, cn, rc))
            break;
        if (attempt >= 7)
            break;
        prev_sig = 0; /* a resend after BUSY/NET is not two STALE rounds in a row */
        uint64_t sleep0 = report_clock_ms();
        int pause_rc = report_retry_pause(50000u << (attempt < 4 ? attempt : 3));
        t_sleep_ms += report_clock_ms() - sleep0;
        if (pause_rc != EFS_OK) {
            rc = pause_rc;
            hit_budget = 1;
            break;
        }
        /* Marked during the pause: leave before the next send, not after it. */
        if (report_yields(sync, pub, only_ino, rounds, cn, rc))
            break;
    }
    efs_client_rpc_set_deadline_ms(outer);
    if (hit_budget) {
        struct timespec ts;
        uint64_t now, ms;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        now = (uint64_t)ts.tv_sec * 1000ull +
              (uint64_t)ts.tv_nsec / 1000000ull;
        ms = now > budget0 ? now - budget0 : 0;
        /* G3: the publication id joins this line to report-resolve and
         * the server's report-receipt lines. */
        fprintf(stderr, "report-loop ino=%llu rounds=%d stale=%d busy=%d "
                "ms=%llu rpc_ms=%llu replay_ms=%llu sleep_ms=%llu recs=%u stuck=%u rc=%d "
                "pub=%llx:%llu sent=%llx\n",
                (unsigned long long)only_ino, rounds, nstale, nbusy,
                (unsigned long long)ms, (unsigned long long)t_rpc_ms,
                (unsigned long long)t_replay_ms,
                (unsigned long long)t_sleep_ms, cn, nstuck, rc,
                (unsigned long long)pubid.mint_ns, (unsigned long long)pubid.seq,
                (unsigned long long)report_sent);
        if (rc == EFS_OK)
            rc = EFS_ERR_IO;
    }
    /* W155: a sync REPORT that reached a host and then ran out of budget or
     * lost its reply has an unknown outcome; it may have applied. Resolve it
     * against its receipt (same identity, bounded) before failing: applied
     * is success, a definite verdict stands, and only a still-unknown
     * outcome becomes EIO (efs_client_rpc_report_resolve logs which). */
    if (sync && report_sent && cn) {
        int sent_rc = rc;
        /* Resolution may outlive the 8 s send phase, as before, but every
         * lookup/rebuild shares the caller's original completion deadline.
         * In a wait scope the lookup gets what is left of this run's wait, no
         * second one (K171, waits in series): nothing after a send that had no
         * answer for B, nearly all of B after one that failed early. The
         * rebuild follows the scope. */
        efs_client_rpc_set_deadline_ms(applied ? efs_wait_until(applied, NULL) : completion_deadline);
        rc = efs_client_rpc_report_resolve(g_client.export_id, crecs, cn, irecs, in, sync,
                                           &pubid, report_sent, rc, only_ino);
        efs_client_rpc_set_deadline_ms(completion_deadline);
        if (rc == EFS_ERR_IO && !nuheld && cn == 1 && in == 1 && cseq[0] &&
            ds.ino_count == 1 && ds.chunk_count == 1 && !crecs[0].delegation_grant &&
            !crecs[0].delta_len && efs_last_unknown_report.ino == only_ino &&
            efs_last_unknown_report.publication.seq == pubid.seq &&
            efs_last_unknown_report.publication.mint_ns == pubid.mint_ns)
            efs_last_unknown_report.cache_seq = cseq[0];
        /* K211: its resend was told the id is aborted: definite, handled like STALE (replay, then a new id). */
        if (rc == EFS_ERR_REPORT_ABORTED)
            rc = EFS_ERR_STALE;
        *resolved_stale = 0;
        if (sent_rc != EFS_ERR_STALE && rc == EFS_ERR_STALE) {
            /* PARTIAL is definite, never an acknowledgement. Reconcile the
             * original snapshot before freeing it or shaping another REPORT.
             * Use only the remaining absolute completion allowance. */
            uint64_t before=report_mono_ms();
            uint64_t live=report_snap_live(&ds);
            int replay_rc=efs_client_rpc_past_deadline() ? EFS_ERR_BUSY :
                report_replay_snapshot(&ds,only_ino,crecs,cseq,cn,irecs,in);
            t_replay_ms+=report_mono_ms()-before;
            if (report_snap_live(&ds) < live)
                report_applied(applied, only_ino);
            if (replay_rc==EFS_OK) *resolved_stale=1;
            else rc=replay_rc;
        }
        efs_client_rpc_set_deadline_ms(outer);
    }
    if (dcache_trace_on()) {
        for (uint32_t k = 0; k < cn; k++)
            fprintf(stderr, "report ino=%llu ci=%u only=%llu sync=%d rc=%d\n",
                    (unsigned long long)crecs[k].ino, crecs[k].chunk_index,
                    (unsigned long long)only_ino, sync, rc);
        for (uint32_t k = 0; k < in; k++)
            fprintf(stderr, "report-irec ino=%llu size=%llu only=%llu sync=%d rc=%d\n",
                    (unsigned long long)irecs[k].ino,
                    (unsigned long long)irecs[k].size,
                    (unsigned long long)only_ino, sync, rc);
    }
    if (rc == EFS_OK) {
        /* Every rec committed: its object gen is now the slot's CAS base.
         * Otherwise the NEXT publish of a chunk this client already owns
         * (n1: 16 pwrite+fsync per chunk) CASes on the pre-publish base,
         * loses to itself, and pays a full GET+PUT replay round. */
        for (uint32_t k = 0; k < cn; k++) {
            cbase_note(&crecs[k]);
            (void)dcache_note_committed(
                crecs[k].ino, crecs[k].chunk_index,
                crecs[k].delta_len ? crecs[k].base_gen
                                   : crecs[k].chunk_generation,
                crecs[k].chunk_generation, cseq[k]);
            putid_drop_snapshot(crecs[k].ino, crecs[k].chunk_index,
                                crecs[k].chunk_generation, cseq[k]);
        }
        report_units_published(usent, nusent);
        for (uint32_t k = 0; k < in; k++)
        {
            efs_client_published_raise(irecs[k].ino, irecs[k].size);
            efs_client_append_stored(irecs[k].ino, irecs[k].size);
        }
        /* Held-back units stay dirty for the next REPORT; a sync caller
         * waits for them (efs_client_report_dirty_ino). */
        nuheld = report_units_remark(uheld, nuheld);
        if (cn)
            report_applied(applied, only_ino);
        t_run_progress = cn;
        if (nuheld)
            rc = EFS_ERR_AGAIN;
    }
    /* A deleted FileID with no remaining description cannot receive this
     * object. Keep the failed drain's errno. A later, empty drain must still
     * complete normally before the owner can acknowledge its recall. */
    const struct efs_unknown_report *removed = efs_reclaimed_report;
    int retired_removed = 0;
    if ((rc == EFS_ERR_NOT_FOUND || rc == EFS_ERR_STALE) && sync && removed &&
        only_ino == removed->ino && cn == 1 && in == 1 && !nuheld &&
        ds.ino_count == 1 && ds.chunk_count == 1 &&
        crecs[0].ino == only_ino && crecs[0].file_generation == removed->generation &&
        crecs[0].delegation_grant == removed->grant && crecs[0].chunk_index == removed->ci &&
        crecs[0].chunk_generation == removed->object && crecs[0].put_seq == removed->put_sequence &&
        irecs[0].ino == only_ino && !irecs[0].owed_end && cseq[0] &&
        efs_client_put_rejected(removed)) {
        retired_removed = dcache_retire_rejected(only_ino, removed->ci, removed->object, cseq[0]);
        if (retired_removed && dcache_trace_on())
            fprintf(stderr, "reclaim: rejected object retired ino=%llu gen=%llu ticket=%llu\n",
                    (unsigned long long)only_ino, (unsigned long long)removed->generation,
                    (unsigned long long)removed->put_sequence);
    }
    free(usent);
    free(crecs);
    free(cseq);
    free(irecs);
    free(streaks);
    if (retired_removed || rc == EFS_OK || rc == EFS_ERR_AGAIN) {
        /* The owner now has these sizes: stop reporting them as
         * in-flight. */
        report_lost_ends(only_ino, &ds);
        report_release(pub, only_ino, &ds);
        dirty_snap_free(&ds);
        /* Applied records: what was marked meanwhile can go. Held units wait
         * for their writer, whose end asks. */
        /* The cap held whole files back: nothing else asks for their REPORT until a later kick. A sync caller
         * (fsync, close, unmount) runs the next round itself. */
        if (rc == EFS_ERR_AGAIN && !sync && t_shape_capped)
            meta_flush_enqueue_in(0, 10);
        if (rc == EFS_OK) {
            report_drain_again(10);
            report_ask_failed();
        }
    } else {
        /* Re-mark first, release the slot second, so the inodes never
         * read clean in between (the evictor would drop a row with
         * unpublished chunks). The slot's alias of ds.ino_keys is
         * dropped before the snapshot is freed. */
        report_lost_ends(only_ino, &ds);
        report_snapshot_lock(only_ino);
        dirty_snap_remark_locked(&ds);
        report_release(pub, only_ino, &ds);
        dirty_snap_free(&ds);
        report_snapshot_unlock(only_ino);
        report_drain_again(100);
    }
    free(uheld);
    return rc;
}


/* D86: fsync(), close() or write() now returns -1 for bytes the members refuse for good. They are discarded here, so
 * nothing of them is stored after that return, the caller's next read() shows what is stored, and another mount's
 * recall finds nothing left to flush (it got FLUSH_FAILED and -1 EIO while they were kept). Not for a recall's own
 * drain or a background pass (no call has reported those bytes lost), and not for any other error (no quorum, a
 * lost reply, a budget: the bytes stay and are offered again). */
static void report_refused_end(efs_ino_t ino, int rc, int foreground)
{
    if (rc != EFS_ERR_STALE || !t_report_refused || !foreground || !ino || efs_client_recall_progress)
        return;
    fprintf(stderr, "report-refused-discard ino=%llu\n", (unsigned long long)ino);
    efs_dcache_take_back(ino, 0, 0);
}

static int report_dirty_ino_complete(efs_ino_t only_ino, int sync, int wait_held)
{
    uint64_t started = report_clock_ms(), wait_ms = 0, flush_ms = 0;
    const char *stage = "report";
    uint64_t outer = efs_client_rpc_deadline_ms();
    uint64_t completion_deadline = outer;
    /* K171: in a wait scope a sync REPORT narrows no deadline; its own wait,
     * begun by the run, ends it for lack of applied records. */
    struct efs_wait own = {0};
    struct efs_wait *applied = sync && efs_wait_current() ? &own : NULL;
    if (sync && !applied) {
        uint64_t deadline = report_clock_ms() + 8000;
        completion_deadline = deadline + efs_client_rpc_resolve_budget_ms();
        if (outer && outer < completion_deadline)
            completion_deadline = outer;
        if (!outer || deadline < outer)
            efs_client_rpc_set_deadline_ms(deadline);
    }
    int resolved_stale = 0, unsized_rounds = 0, unsized_end = 0;
    struct unit_gate gate = {0};
    struct efs_wait idle = {0}; /* K237: the held-unit rounds that applied nothing wait for a change on this */
    uint64_t refused = efs_client_put_refused();
    uint64_t seen = unit_change_gen(); /* read before each run: a change during it ends the next wait at once */
    t_unit_gate = only_ino ? &gate : NULL; /* a first run may cut (K201) */
    struct efs_progress bg = {0};
    if (!efs_wait_current())
        t_bg_report = &bg;
    int rc = report_dirty_ino_run(only_ino, sync,
                                  completion_deadline, &resolved_stale, applied);
    t_bg_report = NULL; /* the run released its slot, and with it the watch on bg */
    t_unit_gate = NULL;
    /* W77: wait/flush held units. K38/K45: a lost reply can resolve to a
     * definite PARTIAL/STALE AFTER the inner send loop has ended. The run
     * retained its snapshot and putids; a new run mints a new pubid and uses
     * normal authoritative STALE repull/replay. Only that definite receipt
     * result may use the remaining resolution allowance for recovery.
     * Unknown outcomes (IO) remain failures. That recovery renews nothing.
     * K171: a held unit follows a REPORT that applied. Waiting for it and
     * flushing it is the caller's own work, under the caller's deadline, and
     * the REPORT after it is a new publication with a new 8 s and allowance,
     * both inside that deadline. A caller without one has only the first 8 s, except a whole-mount
     * REPORT, which gets 8 s for each (K190 piece C).
     * In a wait scope the new publication has a new wait, and a recovery
     * shares the old one: it renews only by records its replay found applied. */
    for (unsigned round = 0; sync &&
         ((wait_held && rc == EFS_ERR_AGAIN) || resolved_stale) && round < 16; round++) {
        int idle_round = 0; /* K237: a held-unit round that applied nothing: it waits for a change below */
        /* K231: records held for want of a size record wait for no unit or writer, so a second round with them is the
         * last: each round asks the server again, and a stack of rounds would stack their timeouts. The records stay
         * dirty; the next flush tries again. */
        if (rc == EFS_ERR_AGAIN && t_report_unsized && unsized_rounds++) {
            unsized_end = 1;
            break;
        }
        if (resolved_stale)
            efs_client_rpc_set_deadline_ms(completion_deadline);
        else if (outer)
            efs_client_rpc_set_deadline_ms(outer);
        if (efs_client_rpc_past_deadline() ||
            (applied && resolved_stale && own_wait_expired(applied)))
            break;
        if (rc == EFS_ERR_AGAIN) {
            if (!outer && !only_ino && !applied && !t_run_progress)
                break; /* K190 piece C (D64): a whole-mount round that applied nothing ends the attempt, as devel does */
            stage = "held-unit-wait";
            /* New writes of the file wait until its units are whole, or a
             * stream of them keeps this REPORT for ever. A caller without a
             * wait scope gives them nothing to follow.
             * shortcut: no gate for a whole-mount REPORT (it would stop every
             * writer); its writers are a fixed set, but later ones can still
             * use up its rounds. */
            if (applied && only_ino && !gate.up)
                unit_gate_raise(&gate, only_ino);
            uint64_t before = report_clock_ms();
            rc = unit_wait_idle(only_ino);
            wait_ms += report_clock_ms() - before;
            if (rc == EFS_OK) {
                stage = "held-unit-flush";
                before = report_clock_ms();
                rc = only_ino ? efs_dcache_flush_ino(only_ino) : efs_dcache_flush_all();
                flush_ms += report_clock_ms() - before;
            }
            if (rc == EFS_OK && !t_run_progress) {
                /* K237 (D64): the last run applied nothing, and the writers are gone and the data flushed: the unit is
                 * held by something else. Go round again only after something has changed, so that sixteen rounds
                 * cannot pass in a few ms and end in BUSY; a round that waited is not counted against the sixteen. */
                stage = "held-unit-change";
                before = report_clock_ms();
                /* Not under the gate: a write() waiting at it would wait as long as this does (EAGAIN to a blocking write
                 * after the budget); the gate goes up again for the run that follows. */
                unit_gate_drop(&gate);
                rc = unit_wait_change(seen, &idle, &idle_round);
                if (rc == EFS_OK && applied && only_ino)
                    unit_gate_raise(&gate, only_ino);
                wait_ms += report_clock_ms() - before;
            }
            if (rc == EFS_OK && applied) {
                efs_wait_end(applied, NULL);
                applied->since_ms = 0; /* the next run begins its own */
            } else if (rc == EFS_OK && (outer || !only_ino)) {
                /* K190 piece C: a whole-mount REPORT without a deadline (the unmount drain) gets 8 s for each REPORT
                 * too, after a round that applied records; its first deadline otherwise ends the later REPORTs of a
                 * drain the 768-record cap splits. */
                uint64_t deadline = report_clock_ms() + 8000;
                completion_deadline = deadline + efs_client_rpc_resolve_budget_ms();
                if (outer && outer < completion_deadline)
                    completion_deadline = outer;
                efs_client_rpc_set_deadline_ms(outer && outer < deadline ? outer : deadline);
            }
        } else {
            rc = EFS_OK;
        }
        if (rc == EFS_OK) {
            stage = "report-retry";
            t_unit_gate = &gate;
            seen = unit_change_gen();
            rc = report_dirty_ino_run(only_ino, sync,
                                      completion_deadline, &resolved_stale, applied);
            t_unit_gate = NULL;
        }
        if (idle_round)
            round--; /* K237: it waited; the budget of the wait, not the count, bounds these */
    }
    if (idle.since_ms)
        efs_wait_end(&idle, NULL);
    unit_gate_drop(&gate);
    uint64_t scope_since = applied ? applied->since_ms : 0; /* K237: for report-giveup */
    int was_again = rc == EFS_ERR_AGAIN;
    if (applied)
        efs_wait_end(applied, NULL);
    if (rc == EFS_ERR_AGAIN) {
        rc = !(sync && wait_held) ? EFS_OK : unsized_end || t_report_unsized ? EFS_ERR_IO : EFS_ERR_BUSY;
        if ((rc == EFS_ERR_BUSY || rc == EFS_ERR_IO) && !efs_client_session_fenced() &&
            (efs_client_put_cluster_full() || efs_client_put_full_since(refused)))
            rc = EFS_ERR_QUOTA; /* K201: held behind a refused byte */
    }
    if (sync && rc != EFS_OK)
        fprintf(stderr, "report-sync-fail ino=%llu stage=%s total_ms=%llu wait_ms=%llu "
                "flush_ms=%llu resolved_stale=%d rc=%d\n", (unsigned long long)only_ino,
                stage, (unsigned long long)(report_clock_ms()-started),
                (unsigned long long)wait_ms, (unsigned long long)flush_ms, resolved_stale, rc);
    report_refused_end(only_ino, rc, sync && wait_held);
    if (sync && rc == EFS_ERR_BUSY) {
        /* K237: which answer a BUSY was given up on: the member that spoke last and its status (0: none, the run ended
         * on its own), whether the run applied a record, the wait scope, the deadline. A failed path only. */
        uint32_t nid, status;
        uint64_t dl = efs_client_rpc_deadline_ms(), now = report_clock_ms();

        efs_client_rpc_last_answer(&nid, &status);
        fprintf(stderr, "report-giveup ino=%llu stage=%s answer_member=%u answer_status=%u applied=%d scope=%d "
                "scope_since_ms=%llu run_ended_again=%d resolved_stale=%d held_wait=%d deadline_left_ms=%lld\n",
                (unsigned long long)only_ino, stage, nid, status, t_run_progress != 0, applied != NULL,
                (unsigned long long)scope_since, was_again, resolved_stale, wait_held, dl ? (long long)(dl - now) : -1ll);
    }
    if (sync)
        efs_client_rpc_set_deadline_ms(outer);
    /* Settle off this thread: an fsync never waits for ticket retirement. */
    efs_client_put_settle_kick();
    return rc;
}


/* K190 piece C: the unmount drain. Files not stored: marked dirty, or in the snapshot of a REPORT in flight. dirty_mu held. */
static uint64_t report_unstored_locked(int *inflight)
{
    uint64_t n = g_idirty_n;
    *inflight = 0;
    for (int i = 0; i < PUB_SLOTS; i++)
        if (pub_slots[i].used) {
            *inflight = 1;
            n += pub_slots[i].files;
        }
    return n;
}

/* After a REPORT of the unmount drain: EFS_OK when nothing is dirty and no REPORT is in flight (and the attempt did
 * not fail); EFS_ERR_AGAIN when the caller should run the next REPORT, now if no other is in flight, otherwise after the
 * last one leaves (a slot release wakes pub_cv); EFS_ERR_BUSY when the files not stored, or data_left chunks not put,
 * have not gone down for budget_ms, with the count in st->files. A REPORT that fails and re-marks is not progress.
 * A failed attempt waits retry_ms for an event before the next, so a fast refusal does not spin. */
int efs_client_drain_wait(struct efs_drain_wait *st, uint64_t data_left, int failed, uint64_t budget_ms,
                          uint64_t retry_ms)
{
    struct efs_wait w;
    int rc = EFS_ERR_AGAIN, once = 0;
    efs_wait_begin(&w);
    pthread_mutex_lock(&g_client.dirty_mu);
    w.cv_gen = pub_cv.gen; /* a release before this call is in the table below; a fresh wait would take it as a wake and spin */
    for (;;) {
        int inflight;
        uint64_t now = efs_wait_now_ms(), files = report_unstored_locked(&inflight);
        if (!st->started) {
            st->started = 1;
            st->last_ms = now;
            st->min_files = files;
            st->min_data = data_left;
        }
        if (files < st->min_files || data_left < st->min_data) {
            st->min_files = files < st->min_files ? files : st->min_files;
            st->min_data = data_left < st->min_data ? data_left : st->min_data;
            st->last_ms = now;
        }
        st->files = files;
        if (!inflight && !g_idirty_n && !g_client.meta_dirty && !failed) {
            rc = EFS_OK;
            break;
        }
        if (now - st->last_ms >= budget_ms) {
            rc = EFS_ERR_BUSY;
            break;
        }
        if (!inflight && (!failed || once))
            break; /* nothing else will move it: the caller runs the next REPORT */
        uint64_t wake = inflight ? st->last_ms + budget_ms : now + retry_ms;
        once = !inflight;
        if (efs_wait_cond(&w, &pub_cv, &g_client.dirty_mu, NULL, wake) != EFS_OK)
            break;
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
    efs_wait_end(&w, NULL);
    return rc;
}

int efs_client_report_dirty_ino(efs_ino_t only_ino, int sync)
{
    return report_dirty_ino_complete(only_ino, sync, 1);
}

/* Pressure is a finite publication pass, not an fsync of future writes.
 * Keep the same synchronous REPORT/receipt proof for carried records, but
 * leave held units dirty and charged. In particular, do not recursively
 * enter the whole-inode PUT-window flush while writers keep arriving. */
int efs_client_report_pressure_ino(efs_ino_t only_ino)
{
    /* Its STALE replay allocates drain buffers: a refused one is a budget cut. */
    int outer_alloc = efs_buf_pressure_alloc_scope(1);
    int rc = report_dirty_ino_complete(only_ino, 1, 0);
    efs_buf_pressure_alloc_scope(outer_alloc);
    return rc;
}


/* W41: the flush pool. Each queued entry is an inode (D24: that writer
 * crossed REPORT_LANDED_CHUNKS landed PUTs) or 0 (the op-count
 * threshold: REPORT the whole dirty set). A pool thread pops one and
 * runs the blocking REPORT off the FUSE worker threads; an inode that
 * is already in flight is left for its next kick by report_dirty_ino.
 * The queue dedupes, so a burst of kicks for one inode is one entry.
 *
 * meta_flush_queue is the queue of a running pool: it takes meta_flush_mu and
 * nothing else, so a caller may hold cache mutexes.
 * delay_ms: from the first kick of a burst to its dispatch. */
static void meta_flush_queue(efs_ino_t ino, unsigned delay_ms)
{
    unsigned i;

    pthread_mutex_lock(&g_client.meta_flush_mu);
    /* Background-only coalescing. A later kick never moves this boundary
     * later; one with a shorter delay may move it earlier. Explicit
     * fsync/close and pressure drains bypass this queue. */
    if (!g_client.meta_flush_qn || delay_ms < g_client.meta_flush_delay_ms) {
        struct timespec due;
        clock_gettime(CLOCK_MONOTONIC, &due);
        due.tv_nsec += (long)delay_ms * 1000000L;
        if (due.tv_nsec >= 1000000000) {
            due.tv_nsec -= 1000000000;
            due.tv_sec++;
        }
        struct timespec *ready = &g_client.meta_flush_ready;
        if (!g_client.meta_flush_qn) {
            *ready = due;
            g_client.meta_flush_delay_ms = delay_ms;
        } else if (due.tv_sec < ready->tv_sec ||
                   (due.tv_sec == ready->tv_sec && due.tv_nsec < ready->tv_nsec)) {
            *ready = due;
            g_client.meta_flush_delay_ms = delay_ms;
            /* Workers sleep to the old boundary. */
            pthread_cond_broadcast(&g_client.meta_flush_cv);
        }
    }
    for (i = 0; i < g_client.meta_flush_qn; i++) {
        unsigned k = (g_client.meta_flush_qh + i) % EFS_META_FLUSH_QLEN;

        if (g_client.meta_flush_q[k] == ino) {
            pthread_mutex_unlock(&g_client.meta_flush_mu);
            return;
        }
    }
    if (g_client.meta_flush_qn == EFS_META_FLUSH_QLEN) {
        /* Full: collapse into a whole-set REPORT (0 = everything). */
        g_client.meta_flush_q[g_client.meta_flush_qh] = 0;
        g_client.meta_flush_qn = 1;
    } else {
        unsigned k = (g_client.meta_flush_qh + g_client.meta_flush_qn) %
                     EFS_META_FLUSH_QLEN;

        g_client.meta_flush_q[k] = ino;
        g_client.meta_flush_qn++;
    }
    pthread_cond_signal(&g_client.meta_flush_cv);
    pthread_mutex_unlock(&g_client.meta_flush_mu);
}

static void meta_flush_enqueue_in(efs_ino_t ino, unsigned delay_ms)
{
    if (!g_client.meta_flush_started) {
        /* No pool (C tests / before enable): the next forced REPORT
         * carries it. */
        efs_client_ensure_dir_locks();
        pthread_mutex_lock(&g_client.dirty_mu);
        g_client.meta_dirty = 1;
        pthread_mutex_unlock(&g_client.dirty_mu);
        return;
    }
    meta_flush_queue(ino, delay_ms);
}

static void meta_flush_enqueue(efs_ino_t ino)
{
    meta_flush_enqueue_in(ino, 10);
}

static void *meta_flush_main(void *arg)
{
    (void)arg;
    pthread_mutex_lock(&g_client.meta_flush_mu);
    for (;;) {
        efs_ino_t ino;

        while (g_client.meta_flush_qn == 0 && !g_client.meta_flush_stop)
            pthread_cond_wait(&g_client.meta_flush_cv,
                              &g_client.meta_flush_mu);
        if (g_client.meta_flush_stop)
            break;
        /* Keep the inode queued while collecting a burst, so duplicate kicks
         * coalesce. All workers share the first kick's deadline. A condition
         * signal/spurious wake cannot extend it or force premature dispatch. */
        while (g_client.meta_flush_qn && !g_client.meta_flush_stop) {
            struct timespec now, until = g_client.meta_flush_ready;
            clock_gettime(CLOCK_MONOTONIC, &now);
            if (now.tv_sec > until.tv_sec ||
                (now.tv_sec == until.tv_sec && now.tv_nsec >= until.tv_nsec))
                break;
            /* Copy before unlocking: another worker may empty the queue and
             * the next kick install a NEW deadline while this wait expires. */
            pthread_cond_timedwait(&g_client.meta_flush_cv,
                                   &g_client.meta_flush_mu, &until);
        }
        if (g_client.meta_flush_stop) break;
        if (!g_client.meta_flush_qn) continue;
        ino = g_client.meta_flush_q[g_client.meta_flush_qh];
        g_client.meta_flush_qh = (g_client.meta_flush_qh + 1) %
                                 EFS_META_FLUSH_QLEN;
        g_client.meta_flush_qn--;
        pthread_mutex_unlock(&g_client.meta_flush_mu);
        /* Phase 2b: background flush reports dirty state via RPC. */
#if EFS_FAULTS
        /* K190 C step 2 test hook: $EFS_FAULT_BG_REPORT_HOLD set: a background REPORT is not sent (the marks stay), so that
         * the unmount drain's REPORT carries every file and a wave is certain. */
        if (getenv("EFS_FAULT_BG_REPORT_HOLD")) {
            pthread_mutex_lock(&g_client.meta_flush_mu);
            continue;
        }
#endif
        (void)efs_client_report_dirty_ino(ino, 0);
        pthread_mutex_lock(&g_client.meta_flush_mu);
    }
    pthread_mutex_unlock(&g_client.meta_flush_mu);
    return NULL;
}

void efs_client_enable_meta_batch(uint32_t every_n_ops)
{
    g_client.meta_batch = 1;
    g_client.meta_batch_ops = every_n_ops ? every_n_ops : 4096;
    g_client.meta_dirty = 0;
    g_client.meta_dirty_ops = 0;
    efs_client_ensure_dir_locks();
    pthread_mutex_lock(&g_client.dirty_mu);
    dirty_sets_clear();
    pthread_mutex_unlock(&g_client.dirty_mu);

    if (!g_client.meta_flush_started) {
        pthread_mutex_init(&g_client.meta_flush_mu, NULL);
        pthread_condattr_t attr;
        pthread_condattr_init(&attr);
        pthread_condattr_setclock(&attr, CLOCK_MONOTONIC);
        pthread_cond_init(&g_client.meta_flush_cv, &attr);
        pthread_condattr_destroy(&attr);
        g_client.meta_flush_qh = 0;
        g_client.meta_flush_qn = 0;
        g_client.meta_flush_stop = 0;
        g_client.meta_flush_n = 0;
        for (int i = 0; i < EFS_META_FLUSH_POOL; i++) {
            if (pthread_create(&g_client.meta_flush_tids[g_client.meta_flush_n],
                               NULL, meta_flush_main, NULL) != 0)
                break;
            g_client.meta_flush_n++;
        }
        if (g_client.meta_flush_n > 0)
            g_client.meta_flush_started = 1;
    }

    /* Bound the staging table (client-cache design Part A). */
    efs_client_stage_evict_start();
}


/* Files the shutdown's last whole-mount REPORT left unstored (K190 piece C); main.c prints the loss once, after it. */
static uint64_t g_shutdown_unstored;
static int g_shutdown_meta;
uint64_t efs_client_shutdown_unstored(void)
{
    return g_shutdown_unstored;
}
/* The same REPORT left the metadata change flag set: some change was never published. */
int efs_client_shutdown_meta_unstored(void)
{
    return g_shutdown_meta;
}

void efs_client_stop_meta_flush(void)
{
    if (!g_client.meta_flush_started)
        return;
    pthread_mutex_lock(&g_client.meta_flush_mu);
    g_client.meta_flush_stop = 1;
    pthread_cond_broadcast(&g_client.meta_flush_cv);
    pthread_mutex_unlock(&g_client.meta_flush_mu);
    for (int i = 0; i < g_client.meta_flush_n; i++)
        pthread_join(g_client.meta_flush_tids[i], NULL);
    g_client.meta_flush_n = 0;
    g_client.meta_flush_started = 0;
    /* W41: a REPORT that was in flight on a pool thread and failed has
     * re-marked its inodes; nothing kicks the pool after this point, so
     * publish what is left once, synchronously. */
    pthread_mutex_lock(&g_client.dirty_mu);
    int left = g_idirty_n > 0 || g_client.meta_dirty;
    pthread_mutex_unlock(&g_client.dirty_mu);
    if (left) {
        /* In a wait scope, as the drain's attempts: it ends one no-progress budget after the last acknowledged record. */
        struct efs_wait_scope scope;
        int inflight;
        efs_wait_scope_enter(&scope, 0);
        int rc = efs_client_report_dirty_ino(0, 1);
        efs_wait_scope_leave(&scope);
        pthread_mutex_lock(&g_client.dirty_mu);
        /* What the failed REPORT left, as it is: files in the table and a metadata flag; nothing of either is no loss. */
        g_shutdown_unstored = rc == EFS_OK ? 0 : report_unstored_locked(&inflight);
        g_shutdown_meta = rc != EFS_OK && g_client.meta_dirty;
        pthread_mutex_unlock(&g_client.dirty_mu);
    }
    /* Retire what this mount settled; the rest stays for the collector. */
    efs_client_put_settle_stop();
}

int efs_client_note_meta_change(int force)
{
    if (!g_client.meta_batch || force)
        /* Forced flush (fsync/unmount) or non-batched C API: durable report. */
        return efs_client_report_dirty(1);

    efs_client_ensure_dir_locks();
    pthread_mutex_lock(&g_client.dirty_mu);
    g_client.meta_dirty = 1;
    g_client.meta_dirty_ops++;
    uint32_t ops = g_client.meta_dirty_ops;
    uint32_t thresh = g_client.meta_batch_ops ? g_client.meta_batch_ops : 4096;
    /* stripe_ops counted lifetime marks and was never reset by snapshots:
     * after 4096 marks every write forced a whole-set background REPORT.
     * Use the snapshot-owned operation count, restored on failure. */
    int flush = ops >= thresh;
    pthread_mutex_unlock(&g_client.dirty_mu);

    /* Batched threshold flush: hand off to the dedicated flush thread so the
     * O(table) serialize/encode/PUT never runs on a FUSE worker. The thread
     * coalesces all dirty ops into one flush; forced flushes (fsync/unmount)
     * above stay blocking for durability. */
    if (flush) {
        if (g_client.meta_flush_started) {
            meta_flush_enqueue(0);
            return EFS_OK;
        }
        return efs_client_report_dirty(0);
    }
    return EFS_OK;
}

/* A fault build can lose the first accepted reply for each fragment of one
 * object before the real outer retry: the same ticket and bytes are resent. */
#if EFS_FAULTS
static int put_reply_fault(efs_node_id_t nid, efs_ino_t ino, uint32_t ci,
                            uint8_t fi)
{
    static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
    static efs_ino_t target;
    static uint32_t chunk, mask;
    const char *enabled = getenv("EFS_FAULT_PUT_REPLY_COLLISION");
    if (!enabled || strcmp(enabled, "1")) return 0;
    pthread_mutex_lock(&mu);
    if (!target) { target = ino; chunk = ci; }
    int lose = target == ino && chunk == ci && !(mask & (1u << fi));
    if (lose) mask |= 1u << fi;
    pthread_mutex_unlock(&mu);
    if (lose)
        fprintf(stderr, "put-reply fault node=%u ino=%llu ci=%u fi=%u lost=1\n",
                (unsigned)nid, (unsigned long long)ino, ci, fi);
    return lose;
}
#endif

/* K176: each member's latest refusal as full (put_full.h). */
static struct put_full_member g_put_full[EFS_MAX_NODES + 1];
static pthread_mutex_t g_put_full_mu = PTHREAD_MUTEX_INITIALIZER;
static uint64_t g_put_full_latest; /* the latest refusal of any member; 0 none */
static __thread uint64_t g_put_refusals; /* the refusals this thread's PUTs read */
static uint64_t g_put_refused_all;  /* the refusals every PUT of the mount read */
static uint64_t g_put_refused_kept; /* that count when a chunk was last stored */

/* How long a full member that may free room is waited on after its last rise. */
static uint64_t put_full_wait_ms(void)
{
#if EFS_FAULTS /* tests/faults/fullwait-client */
    const char *e = getenv("EFS_FAULT_FULL_WAIT_MS");
    if (e)
        return strtoull(e, NULL, 10);
#endif
    return EFS_WAIT_B_MS;
}

/* One line when a member's verdict is first final and one when room is seen
 * there again, so an operator sees when the store became full and when it
 * stopped being so. Both are due when a PUT reply shows it. */
struct put_full_lines {
    unsigned n;
    struct { efs_node_id_t id; int full; const char *cause; } line[EFS_NUM_FRAGMENTS];
};

/* g_put_full_mu held: note a line that is due. */
static void put_full_mark(struct put_full_lines *due, efs_node_id_t id, int full,
                          const char *cause)
{
    if (full)
        cause = g_put_full[id].wait ? "nothing-reclaimed" : "nothing-pending";
    if (g_put_full[id].said == full)
        return;
    g_put_full[id].said = (uint8_t)full;
    due->line[due->n].id = id;
    due->line[due->n].full = full;
    due->line[due->n++].cause = cause;
}

/* Without the lock: stderr may block, and every PUT reply takes it. */
static void put_full_say(const struct put_full_lines *due)
{
    for (unsigned i = 0; i < due->n; i++)
        fprintf(stderr, "put-full-verdict node=%u full=%d cause=%s\n",
                (unsigned)due->line[i].id, due->line[i].full, due->line[i].cause);
}

static void put_full_accepted(efs_node_id_t id)
{
    if (!id || id > EFS_MAX_NODES ||
        !__atomic_load_n(&g_put_full[id].last_ms, __ATOMIC_RELAXED))
        return;
    struct put_full_lines due = {0};
    pthread_mutex_lock(&g_put_full_mu);
    __atomic_store_n(&g_put_full[id].last_ms, 0, __ATOMIC_RELAXED);
    put_full_mark(&due, id, 0, "accepted");
    pthread_mutex_unlock(&g_put_full_mu);
    put_full_say(&due);
}

static int put_full_refused(efs_node_id_t id, const struct efs_put_full *answer)
{
    if (!id || id > EFS_MAX_NODES)
        return 0;
    g_put_refusals++;
    __atomic_add_fetch(&g_put_refused_all, 1, __ATOMIC_RELAXED);
    uint64_t quiet = put_full_wait_ms();
    struct put_full_lines due = {0};
    pthread_mutex_lock(&g_put_full_mu);
    uint64_t now = report_clock_ms();
    int rose = put_full_note(&g_put_full[id], answer, now, EFS_WAIT_B_MS);
    if (put_full_final(&g_put_full[id], now, EFS_WAIT_B_MS, quiet))
        put_full_mark(&due, id, 1, NULL);
    else if (rose)
        put_full_mark(&due, id, 0, "reclaimed");
    __atomic_store_n(&g_put_full_latest, now, __ATOMIC_RELAXED);
    pthread_mutex_unlock(&g_put_full_mu);
    put_full_say(&due);
    return rose;
}

/* One of the refusing slots has no room to wait for. */
static int put_full_slots_final(const efs_node_id_t nodes[EFS_NUM_FRAGMENTS], uint32_t mask)
{
    uint64_t quiet = put_full_wait_ms();
    int final = 0;
    struct put_full_lines due = {0};
    pthread_mutex_lock(&g_put_full_mu);
    uint64_t now = report_clock_ms();
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
        if ((mask & (1u << i)) && nodes[i] && nodes[i] <= EFS_MAX_NODES &&
            put_full_final(&g_put_full[nodes[i]], now, EFS_WAIT_B_MS, quiet)) {
            put_full_mark(&due, nodes[i], 1, NULL);
            final = 1;
        }
    pthread_mutex_unlock(&g_put_full_mu);
    put_full_say(&due);
    return final;
}

/* g_put_full_mu held. Some member counts as full and the others cannot take a
 * stripe: that needs two of them up, and a third that is not full, which may be
 * down (a degraded acknowledgement). Full: its latest answer says so, or with
 * `final` != 0 its verdict is final after that many ms without a rise. */
static int put_full_no_stripe(uint64_t now, uint64_t final)
{
    uint32_t count = __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE);
    unsigned full = 0, open = 0, down = 0;
    for (uint32_t n = 0; n < count && n < EFS_MAX_NODES; n++) {
        efs_node_id_t id = g_client.nodes[n].id;
        if (!id || id > EFS_MAX_NODES)
            continue;
        if (final ? put_full_final(&g_put_full[id], now, EFS_WAIT_B_MS, final)
                  : put_full_refusing(&g_put_full[id], now, EFS_WAIT_B_MS))
            full++;
        else if (efs_client_node_is_down(id))
            down++;
        else
            open++;
    }
    return full && (open < EFS_NUM_FRAGMENTS - 1 || open + down < EFS_NUM_FRAGMENTS);
}

/* No chunk can be placed because members refuse as full. After a refusal of the
 * caller's own PUT the latest answers say so; otherwise only a final verdict
 * does, so that a failure with another cause keeps its own name. */
static int put_full_cluster(int refused)
{
    uint64_t quiet = refused ? 0 : put_full_wait_ms();
    pthread_mutex_lock(&g_put_full_mu);
    int full = put_full_no_stripe(report_clock_ms(), quiet);
    pthread_mutex_unlock(&g_put_full_mu);
    return full;
}

int efs_client_put_cluster_full(void)
{
    return put_full_cluster(0);
}

/* A chunk was stored: the refusals so far no longer speak for the store. */
static void put_full_stored(void)
{
    uint64_t seen = __atomic_load_n(&g_put_refused_all, __ATOMIC_RELAXED);
    uint64_t kept = __atomic_load_n(&g_put_refused_kept, __ATOMIC_RELAXED);
    /* PUT threads race: the mark only moves forward. */
    while (kept < seen &&
           !__atomic_compare_exchange_n(&g_put_refused_kept, &kept, seen, 0,
                                        __ATOMIC_RELAXED, __ATOMIC_RELAXED))
        ;
}

uint64_t efs_client_put_refused(void)
{
    return __atomic_load_n(&g_put_refused_all, __ATOMIC_RELAXED);
}

int efs_client_put_full_since(uint64_t mark)
{
    uint64_t refused = efs_client_put_refused();
    return refused != mark &&
           __atomic_load_n(&g_put_refused_kept, __ATOMIC_RELAXED) != refused &&
           put_full_cluster(1);
}

static struct put_full_ask g_put_full_ask; /* under g_put_full_mu */
static __thread int g_put_full_asking;

int efs_client_put_full_ask(int claim)
{
    /* Every write() short of buffer room asks this: no lock unless a member
     * refused as full lately. */
    uint64_t latest = __atomic_load_n(&g_put_full_latest, __ATOMIC_RELAXED);
    if (!latest || report_clock_ms() - latest >= EFS_WAIT_B_MS)
        return 0;
    uint64_t quiet = put_full_wait_ms();
    int memory = 0;
    pthread_mutex_lock(&g_put_full_mu);
    uint64_t now = report_clock_ms();
    if (put_full_no_stripe(now, quiet)) {
        memory = put_full_ask_begin(&g_put_full_ask, now, PUT_FULL_ASK_MS,
                                    EFS_WAIT_B_MS, claim);
        if (claim && !memory)
            g_put_full_asking = 1;
    }
    pthread_mutex_unlock(&g_put_full_mu);
    return memory;
}

void efs_client_put_full_asked(void)
{
    if (!g_put_full_asking)
        return;
    g_put_full_asking = 0;
    pthread_mutex_lock(&g_put_full_mu);
    g_put_full_ask.out = 0;
    pthread_mutex_unlock(&g_put_full_mu);
}

/* Consume one PUT reply from a conn that reply_watch marked ready (or whose
 * poll fd fired). 1: stored; 0: quota; -2: retryable pressure/leadership;
 * -3: terminal ticket refusal (not ADMITTED or session fenced); -1: the
 * conn was dropped. */
static int put_recv_reply(efs_node_id_t nid, struct efs_conn *conn,
                          efs_ino_t ino, uint32_t ci, uint8_t fi,
                          uint64_t *seq_out, uint64_t *epoch_out, uint64_t *ack_out)
{
    uint8_t reply_type = 0, status = 0, path = 0xff;
    uint64_t epoch = 0, ack = 0;
    struct efs_put_full full = {0};
    (void)ci; (void)fi;
    if (efs_conn_recv_put_reply(conn, &reply_type, &status, &path, &epoch, &ack, &full) != 0 ||
        reply_type != EFS_MSG_PUT_CHUNK_REPLY || !epoch) {
        efs_client_conn_drop(nid, conn);
        efs_client_node_note_fail(nid);
        return -1;
    }
    efs_client_node_note_reply(nid); /* K106: BUSY, quota and stale replies too */
    if (status == EFS_PUT_CHUNK_STALE) {
        efs_client_conn_release(nid, conn);
        return -3;
    }
    if (status == EFS_PUT_CHUNK_OK) {
        /* Acknowledged (not yet durable): fsync proves it by a COMMIT
         * from this incarnation (K35). */
        uint64_t seq = efs_client_commit_note(nid);
#if EFS_FAULTS
        if (put_reply_fault(nid, ino, ci, fi)) {
            efs_client_conn_drop(nid, conn);
            return -1;
        }
#endif
        efs_client_node_note_ok(nid);
        efs_client_conn_release(nid, conn);
        put_full_accepted(nid);
        efs_wait_event(); /* a new acknowledgement: the operation advanced */
        efs_file_stored(ino); /* K347: and so did the file */
        if (t_bg_report)
            efs_progress_event(t_bg_report); /* K347: and the background REPORT whose replay this is */
        if (seq_out)
            *seq_out = seq;
        if (epoch_out)
            *epoch_out = epoch;
        if (ack_out)
            *ack_out = ack;
        return 1;
    }
    if (status == EFS_PUT_CHUNK_QUOTA_EXCEEDED) {
        efs_client_conn_release(nid, conn);
        if (put_full_refused(nid, &full))
            efs_wait_event(); /* K176: room being reclaimed is progress */
        return 0;
    }
    if (status == EFS_PUT_CHUNK_BUSY) {
        efs_client_conn_release(nid, conn);
        return -2;
    }
    efs_client_conn_drop(nid, conn);
    efs_client_node_note_fail(nid);
    return -1;
}

/* W154: PUT objects that two of three nodes acknowledged, keyed by
 * (ino, ci, object generation), until a REPORT or publication carrying the
 * object succeeds. The send paths stamp EFS_CHUNK_REC_F_MISSING bits from
 * here, so the metadata records the stripe as degraded in the publication's
 * own batch and the group leader rebuilds the fragment when its node
 * returns. Bounded: an insert into a full table fails the PUT (never an
 * undeclared two-fragment stripe). */
struct dg_obj {
    efs_ino_t ino; /* 0 = empty, DGOBJ_TOMB = deleted */
    uint32_t ci;
    uint32_t mask;
    uint64_t gen;
};
#define DGOBJ_TOMB ((efs_ino_t)~0ull)
#define DGOBJ_MIN 1024u
#define DGOBJ_CAP (1u << 21) /* slots; at most half live */
static struct dg_obj *g_dgobj;
static uint64_t g_dgobj_mask, g_dgobj_live, g_dgobj_used;
static pthread_mutex_t g_dgobj_mu = PTHREAD_MUTEX_INITIALIZER;

static uint64_t dgobj_hash(efs_ino_t ino, uint32_t ci, uint64_t gen)
{
    uint64_t h = ((uint64_t)ino * 1315423911ull) ^ ((uint64_t)ci << 1) ^ gen;
    h *= 0x9E3779B97F4A7C15ull;
    return h ^ (h >> 29);
}

/* Caller holds g_dgobj_mu. */
static struct dg_obj *dgobj_find(efs_ino_t ino, uint32_t ci, uint64_t gen)
{
    uint64_t i, n;

    if (!g_dgobj)
        return NULL;
    i = dgobj_hash(ino, ci, gen) & g_dgobj_mask;
    for (n = 0; n <= g_dgobj_mask; n++, i = (i + 1) & g_dgobj_mask) {
        struct dg_obj *p = &g_dgobj[i];
        if (p->ino == 0)
            return NULL;
        if (p->ino == ino && p->ci == ci && p->gen == gen)
            return p;
    }
    return NULL;
}

/* Caller holds g_dgobj_mu. */
static int dgobj_rehash(uint64_t cap)
{
    struct dg_obj *nt = calloc(cap, sizeof(*nt));

    if (!nt)
        return -1;
    for (uint64_t i = 0; g_dgobj && i <= g_dgobj_mask; i++) {
        struct dg_obj *p = &g_dgobj[i];
        uint64_t j;
        if (p->ino == 0 || p->ino == DGOBJ_TOMB)
            continue;
        j = dgobj_hash(p->ino, p->ci, p->gen) & (cap - 1);
        while (nt[j].ino)
            j = (j + 1) & (cap - 1);
        nt[j] = *p;
    }
    free(g_dgobj);
    g_dgobj = nt;
    g_dgobj_mask = cap - 1;
    g_dgobj_used = g_dgobj_live;
    return 0;
}

static int dgobj_note(efs_ino_t ino, uint32_t ci, uint64_t gen, uint32_t mask)
{
    struct dg_obj *p;
    int rc = EFS_OK;

    if (!ino || ino == DGOBJ_TOMB || !gen || !mask || !efs_chunk_missing_valid(mask))
        return EFS_ERR_INVAL;
    pthread_mutex_lock(&g_dgobj_mu);
    p = dgobj_find(ino, ci, gen);
    if (!p) {
        uint64_t cap = g_dgobj ? g_dgobj_mask + 1 : 0;
        if (!g_dgobj || (g_dgobj_live + 1) * 2 > cap) {
            if (cap >= DGOBJ_CAP || dgobj_rehash(cap ? cap * 2 : DGOBJ_MIN) != 0)
                rc = EFS_ERR_NOMEM;
        } else if ((g_dgobj_used + 1) * 4 > cap * 3 && dgobj_rehash(cap) != 0) {
            rc = EFS_ERR_NOMEM;
        }
        if (rc == EFS_OK) {
            uint64_t i = dgobj_hash(ino, ci, gen) & g_dgobj_mask;
            while (g_dgobj[i].ino && g_dgobj[i].ino != DGOBJ_TOMB)
                i = (i + 1) & g_dgobj_mask;
            if (!g_dgobj[i].ino)
                g_dgobj_used++;
            p = &g_dgobj[i];
            p->ino = ino;
            p->ci = ci;
            p->gen = gen;
            __atomic_store_n(&g_dgobj_live, g_dgobj_live + 1, __ATOMIC_RELEASE);
        }
    }
    if (p)
        p->mask = mask;
    pthread_mutex_unlock(&g_dgobj_mu);
    return rc;
}

uint32_t efs_client_degraded_flags(efs_ino_t ino, uint32_t ci, uint64_t gen)
{
    uint32_t flags = 0;
    struct dg_obj *p;

    if (!__atomic_load_n(&g_dgobj_live, __ATOMIC_ACQUIRE) || !gen)
        return 0;
    pthread_mutex_lock(&g_dgobj_mu);
    p = dgobj_find(ino, ci, gen);
    if (p)
        flags = p->mask << EFS_CHUNK_REC_F_MISSING_SHIFT;
    pthread_mutex_unlock(&g_dgobj_mu);
    return flags;
}

void efs_client_degraded_drop(efs_ino_t ino, uint32_t ci, uint64_t gen)
{
    struct dg_obj *p;

    if (!__atomic_load_n(&g_dgobj_live, __ATOMIC_ACQUIRE) || !gen)
        return;
    pthread_mutex_lock(&g_dgobj_mu);
    p = dgobj_find(ino, ci, gen);
    if (p) {
        p->ino = DGOBJ_TOMB;
        __atomic_store_n(&g_dgobj_live, g_dgobj_live - 1, __ATOMIC_RELEASE);
    }
    pthread_mutex_unlock(&g_dgobj_mu);
}

uint64_t efs_client_degraded_pending(void)
{
    return __atomic_load_n(&g_dgobj_live, __ATOMIC_ACQUIRE);
}

/* One line per degraded acknowledgement; past 100 in a second the rest of
 * that second are counted and summarized. */
static void degraded_ack_log(efs_ino_t ino, uint32_t ci, uint64_t gen,
                             const efs_node_id_t nodes[EFS_NUM_FRAGMENTS], int fi,
                             const char *why)
{
    static uint64_t sec, n, suppressed;
    uint64_t now = report_clock_ms() / 1000u;
    uint64_t was = __atomic_load_n(&sec, __ATOMIC_RELAXED);

    if (was != now && __atomic_compare_exchange_n(&sec, &was, now, 0, __ATOMIC_RELAXED,
                                                  __ATOMIC_RELAXED)) {
        uint64_t s = __atomic_exchange_n(&suppressed, 0, __ATOMIC_RELAXED);
        __atomic_store_n(&n, 0, __ATOMIC_RELAXED);
        if (s)
            fprintf(stderr, "put_fragments: %llu more degraded acknowledgements in the "
                    "previous second (log capped at 100/s)\n", (unsigned long long)s);
    }
    if (__atomic_fetch_add(&n, 1, __ATOMIC_RELAXED) >= 100) {
        __atomic_fetch_add(&suppressed, 1, __ATOMIC_RELAXED);
        return;
    }
    fprintf(stderr,
            "put_fragments ino=%llu chunk=%u gen=%llx nodes=%u,%u,%u: degraded "
            "acknowledgement, fragment %d for node %u not acknowledged; published "
            "degraded for rebuild on return (%s)\n",
            (unsigned long long)ino, ci, (unsigned long long)gen,
            (unsigned)nodes[0], (unsigned)nodes[1], (unsigned)nodes[2], fi,
            (unsigned)nodes[fi], why ? why : "-");
    fflush(stderr);
}

/* A reply that arrives after the quorum (the drain). K34: it still counts.
 * A BUSY member is alive and may complete the stripe on a retry; a ticket
 * refusal is as terminal here as before the quorum; a full member (B5) is
 * named in quota_out, also when its refusal arrives here. */
static void put_drain_verdict(int r, int i, int failed_out[EFS_NUM_FRAGMENTS],
                              int acked_out[EFS_NUM_FRAGMENTS],
                              int quota_out[EFS_NUM_FRAGMENTS], int *stale_errors)
{
    if (r > 0) {
        if (acked_out) acked_out[i] = 1;
    } else if (r == 0) {
        if (quota_out) quota_out[i] = 1;
    } else if (r == -2) {
        if (failed_out) failed_out[i] = 3;
    } else if (r == -3) {
        (*stale_errors)++;
        if (failed_out) failed_out[i] = 2;
    } else if (r < 0 && failed_out)
        failed_out[i] = 1;
}

/* A reply wait on an RDMA conn polls its TCP socket too: the peer's exit
 * closes it, while the idle QP never errors. Without it the 2 s drain and
 * a short-of-quorum wait ran to their bounds on a crashed member (Task DZ:
 * every k36 crash paid the 2 s drain, 1 in 10 the 30 s operation budget). */
static int put_reply_pollfds(const struct efs_conn *c, int w, int i,
                             struct pollfd *pfds, int *map, int npoll)
{
    pfds[npoll] = (struct pollfd){ .fd = w, .events = POLLIN };
    map[npoll++] = i;
    if (c->rc && c->fd >= 0 && c->fd != w) {
        pfds[npoll] = (struct pollfd){ .fd = c->fd, .events = POLLIN };
        map[npoll++] = i;
    }
    return npoll;
}

/* K106: the early end of a PUT attempt is logged at most once a second (the pattern of putid_miss_note). */
static void put_early_exit_note(efs_ino_t ino, uint32_t ci, int acks, int owed)
{
    static uint64_t n, last_ms;
    struct timespec ts;

    uint64_t count = __sync_add_and_fetch(&n, 1);
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t now = (uint64_t)ts.tv_sec * 1000ull + (uint64_t)ts.tv_nsec / 1000000ull;
    uint64_t previous = __sync_val_compare_and_swap(&last_ms, 0, 0);
    if (now - previous < 1000ull || !__sync_bool_compare_and_swap(&last_ms, previous, now))
        return;
    fprintf(stderr, "put-early-exit ino=%llu ci=%u acks=%d owed=%d (n=%llu)\n",
            (unsigned long long)ino, ci, acks, owed, (unsigned long long)count);
}

/* K106: replies received in this attempt (BUSY while a lane group changes leader, quota, stale, a lost
 * conn) that are not acknowledgements: with two of them at most one acknowledgement is possible, so waiting
 * for the third reply (the member may be halted) cannot reach a quorum. True ends the attempt; the caller
 * retries with the same ticket after its pause. A slot never sent in this attempt is not a refusal, and one
 * refusal still leaves two replies to wait for. Called after every harvest, before the loop can block. */
static int put_attempt_futile(const int pending[EFS_NUM_FRAGMENTS], struct efs_conn *const conns[EFS_NUM_FRAGMENTS],
                              int sent_n, int acks, int acks0, int *owed_out)
{
    int owed = 0;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
        owed += pending[i] && conns[i];
    *owed_out = owed;
    return sent_n - owed - (acks - acks0) >= 2;
}

/* failed_out[i]=1 marks placement slots that need invalidate/retry, 2 a
 * slot this attempt could not send or finish (budget, backpressure, a
 * terminal ticket refusal), 3 a member that answered BUSY: alive, its
 * fragment not stored (K34). acked_out[i]=1 (when given) marks the slots
 * acknowledged; a slot already set on entry was acknowledged by an earlier
 * attempt of the same object, is not resent and counts toward the two.
 * ack_seq/ack_epoch/ack_pos[i] then hold that acknowledgement's sequence, the
 * acknowledging incarnation's PUT verifier (K35) and its root/barrier
 * position (K110); a slot acknowledged by an
 * earlier attempt keeps the values that attempt stored.
 * quota_out[i]=1 (when given) marks the slots whose member refused the
 * fragment as full (QUOTA), also when the refusal arrives after the
 * quorum, in the drain (B5). Every attempt sends the same admitted ticket
 * and bytes (K13). */
static int put_fragments_parallel_once(const struct efs_put_ticket *ticket,
                                      const uint8_t *fragments[EFS_NUM_FRAGMENTS],
                                      int failed_out[EFS_NUM_FRAGMENTS],
                                      int acked_out[EFS_NUM_FRAGMENTS],
                                      int quota_out[EFS_NUM_FRAGMENTS],
                                      uint64_t ack_seq[EFS_NUM_FRAGMENTS],
                                      uint64_t ack_epoch[EFS_NUM_FRAGMENTS],
                                      uint64_t ack_pos[EFS_NUM_FRAGMENTS])
{
    efs_ino_t ino = ticket->ino;
    uint32_t chunk_index = ticket->ci;
    const efs_node_id_t *nodes = ticket->nodes;
    uint32_t frag_len = ticket->fragment_len;
    struct efs_conn *conns[EFS_NUM_FRAGMENTS];
    int pending[EFS_NUM_FRAGMENTS];
    uint8_t hdrs[EFS_NUM_FRAGMENTS][EFS_PUT_UPLOAD_HEADER_LEN];
    int acks = 0;
    int quota_errors = 0;
    int busy_errors = 0;
    int stale_errors = 0;
    int reachable = 0;
    /* One budget spans checkout, sends, quorum replies and optional drain.
     * Starting it after sends gave an inherited 8s flush a fresh 30s poll. */
    int64_t deadline_ms = (int64_t)report_clock_ms() + EFS_IO_TIMEOUT_MS;
    uint64_t outer_deadline = efs_client_rpc_deadline_ms();
    if (outer_deadline && outer_deadline < (uint64_t)deadline_ms)
        deadline_ms = (int64_t)outer_deadline;

    if (failed_out) {
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
            failed_out[i] = 0;
    }

    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        conns[i] = NULL;
        pending[i] = 0;
        memset(hdrs[i], 0, sizeof(hdrs[i]));
    }

    /* Unreachable peers count as missing acks — do not abort the whole PUT.
     * An acknowledgement from an earlier attempt of this object stands
     * (W154, K35): only the slots still missing are sent again, and it
     * counts once (K39: it was counted here and in the loop above, so one
     * earlier acknowledgement made a quorum and the attempt could return
     * OK holding a single fragment). */
    /* K387: take the connections in node-id order, so no PUT waits for one member's pool while it holds a higher
     * member's (rotating fragment order deadlocked full pools until the 5 s checkout gave up). Sends keep fragment
     * order. */
    int order[EFS_NUM_FRAGMENTS];
    for (int k = 0; k < EFS_NUM_FRAGMENTS; k++) {
        int j = k;
        for (; j && nodes[order[j - 1]] > nodes[k]; j--)
            order[j] = order[j - 1];
        order[j] = k;
    }
    for (int k = 0; k < EFS_NUM_FRAGMENTS; k++) {
        int i = order[k];
        if (acked_out && acked_out[i]) {
            acks++;
            continue;
        }
        if ((int64_t)report_clock_ms() >= deadline_ms) {
            if (failed_out) failed_out[i] = 2; /* local budget, not peer health */
            continue;
        }
        if (nodes[i] == 0) {
            if (failed_out)
                failed_out[i] = 1;
            continue;
        }
        /* K106: a member whose declaration was silent for a whole bound earlier in this PUT is not dialled
         * again by a later attempt of the same PUT (a second silent dial costs the put window another 5 s). */
        if (efs_client_node_is_down(nodes[i]) || efs_client_op_silent(nodes[i])) {
            if (failed_out)
                failed_out[i] = 1;
            continue;
        }
        conns[i] = efs_client_conn_get(nodes[i]);
        if (!conns[i]) {
            /* NULL is a connect failure (already counted inside
             * conn_get), a node in cooldown (counting is a no-op), or
             * the pool's 5 s checkout timeout. Counting that last one
             * marked a live node DOWN for 30 s after four full pools —
             * 400 ecopy threads on 16 conns did it twice in a minute and
             * every RPC to the node returned NULL until the cooldown
             * ran out (Sep 30 2026, the 28 s client-wide freezes in
             * results/measure/20260930-051000-review2). */
            if (failed_out)
                failed_out[i] = 1;
            continue;
        }
        reachable++;
        if (efs_put_upload_header(ticket, g_client.export_id, (uint32_t)i, hdrs[i]) != EFS_OK) {
            efs_client_conn_release(nodes[i], conns[i]);
            conns[i] = NULL;
            if (failed_out) failed_out[i] = 2;
            continue;
        }
#if EFS_FAULTS
        if (getenv("EFS_FAULT_PUT_REPLY_COLLISION"))
            fprintf(stderr, "put-attempt ino=%llu ci=%u fi=%d gen=%llu seq=%llu\n",
                    (unsigned long long)ino, chunk_index, i,
                    (unsigned long long)ticket->object,
                    (unsigned long long)ticket->id.seq);
#endif
    }

    /* Send on every live conn before waiting (overlap RTTs).
     * Never enter a blocking writev: a slow peer fills the TCP window and SO_SNDTIMEO stalls the whole chunk. So wait
     * for POLLOUT; a miss is backpressure (failed=2), not a dead peer. 8ms was too short under 8-job 1M.
     * K595: one poll over every member not yet sent to, so a full socket delays no other send. The bound is fixed at the
     * first look: 100 ms for each member not writable then, so a PUT under pressure ends no sooner than with one poll per
     * member. RDMA sends post to the SQ without touching socket buffers, so the check is TCP-only. */
    int64_t send_until = 0;
    for (;;) {
        struct pollfd pfds[EFS_NUM_FRAGMENTS];
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            pfds[i] = (struct pollfd){ .fd = conns[i] && !pending[i] && !conns[i]->rc ? conns[i]->fd : -1,
                                       .events = POLLOUT };
        }
        int64_t now = (int64_t)report_clock_ms();
        /* an RDMA frame does not wait for a TCP socket: it goes in the first pass; with no TCP member, no poll */
        int tcp = 0, rdma = 0;
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            tcp |= pfds[i].fd >= 0;
            rdma |= conns[i] && !pending[i] && conns[i]->rc;
        }
        int pr = !tcp ? 0 : poll(pfds, EFS_NUM_FRAGMENTS, rdma || send_until <= now ? 0 : (int)(send_until - now));
        now = (int64_t)report_clock_ms(); /* a failed poll (EINTR) shows nothing writable: look again */
        if (!send_until) { /* the first look did not wait (send_until <= now) */
            int waiting = 0;
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
                waiting += pfds[i].fd >= 0 && !(pr > 0 && (pfds[i].revents & (POLLOUT | POLLERR | POLLHUP | POLLNVAL)));
            send_until = now + 100 * waiting < deadline_ms ? now + 100 * waiting : deadline_ms;
        }
        int left = 0;
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            if (!conns[i] || pending[i])
                continue;
            short ev = pr > 0 ? pfds[i].revents : 0;
            /* A send before this one may have blocked past the deadline. send_until stays on the pass's clock, so a slow
             * send gives no member up without another look. */
            int64_t at = (int64_t)report_clock_ms();
            if (at < deadline_ms && (ev & (POLLERR | POLLHUP | POLLNVAL))) {
                efs_client_conn_drop(nodes[i], conns[i]);
                efs_client_node_note_fail(nodes[i]);
                if (failed_out)
                    failed_out[i] = 1;
                conns[i] = NULL;
                continue;
            }
            if (at < deadline_ms && (conns[i]->rc || (ev & POLLOUT))) {
                if (efs_conn_send_msg_held(conns[i], EFS_MSG_PUT_CHUNK, hdrs[i], (uint32_t)sizeof(hdrs[i]),
                                           fragments[i], frag_len) != 0) {
                    efs_client_conn_drop(nodes[i], conns[i]);
                    efs_client_node_note_fail(nodes[i]);
                    if (failed_out)
                        failed_out[i] = 1;
                    conns[i] = NULL;
                    continue;
                }
                pending[i] = 1;
                continue;
            }
            if (now >= send_until || at >= deadline_ms) {
                /* No request sent on this connection: safely return it to pool. */
                efs_client_conn_release(nodes[i], conns[i]);
                if (failed_out)
                    failed_out[i] = 2;
                conns[i] = NULL;
                continue;
            }
            left++;
        }
        if (!left)
            break;
    }

    /* Poll for replies; return as soon as we have ≥2 acks so one dead peer
     * cannot serialize a full SO_RCVTIMEO wait. */
    /* K106: sent_n fragments went out in this attempt, acks0 acknowledgements came from earlier attempts. */
    int early = 0, sent_n = 0, acks0 = acks, owed = 0;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
        sent_n += pending[i];
    const uint64_t sent_ms = report_clock_ms(); /* K550 */
    while (acks < 2 && (int64_t)report_clock_ms() < deadline_ms) {
        /* Harvest replies that are already here (RDMA CQE / readable fd).
         * Quick (non-spinning) checks: a full-budget spin per conn per
         * iteration was the single-client CPU sink (up to 6 spins per
         * chunk across the two loops). */
        for (int i = 0; i < EFS_NUM_FRAGMENTS && acks < 2; i++) {
            if (!pending[i] || !conns[i])
                continue;
            int w = efs_conn_put_reply_watch(conns[i], 0);
            if (w == EFS_CONN_REPLY_READY) {
                int r = put_recv_reply(nodes[i], conns[i], ino, chunk_index, (uint8_t)i,
                                       &ack_seq[i], &ack_epoch[i], &ack_pos[i]);
                if (r > 0) {
                    acks++;
                    if (acked_out) acked_out[i] = 1;
                }
                else if (r == 0) {
                    quota_errors++;
                    if (quota_out) quota_out[i] = 1;
                }
                else if (r == -2) {
                    busy_errors++;
                    if (failed_out) failed_out[i] = 3;
                } else if (r == -3) {
                    stale_errors++;
                    if (failed_out) failed_out[i] = 2;
                } else if (failed_out)
                    failed_out[i] = 1;
                conns[i] = NULL;
                pending[i] = 0;
            } else if (w < 0) {
                efs_client_conn_drop(nodes[i], conns[i]);
                efs_client_node_note_fail(nodes[i]);
                if (failed_out)
                    failed_out[i] = 1;
                conns[i] = NULL;
                pending[i] = 0;
            }
        }
        if (acks >= 2)
            break;

        if (put_attempt_futile(pending, conns, sent_n, acks, acks0, &owed)) {
            early = 1;
            if (owed)
                put_early_exit_note(ino, chunk_index, acks, owed);
            break;
        }

        /* Nothing ready: a few pauses on the first pending conn, then
         * the poll below blocks on the CQ event fd. A PUT reply waits
         * on a disk write, so a clock spin here ran out on every chunk. */
        for (int i = 0; i < EFS_NUM_FRAGMENTS && acks < 2; i++) {
            if (!pending[i] || !conns[i])
                continue;
            int w = efs_conn_put_reply_watch(conns[i], 24);
            if (w == EFS_CONN_REPLY_READY) {
                int r = put_recv_reply(nodes[i], conns[i], ino, chunk_index, (uint8_t)i,
                                       &ack_seq[i], &ack_epoch[i], &ack_pos[i]);
                if (r > 0) {
                    acks++;
                    if (acked_out) acked_out[i] = 1;
                }
                else if (r == 0) {
                    quota_errors++;
                    if (quota_out) quota_out[i] = 1;
                }
                else if (r == -2) {
                    busy_errors++;
                    if (failed_out) failed_out[i] = 3;
                } else if (r == -3) {
                    stale_errors++;
                    if (failed_out) failed_out[i] = 2;
                } else if (failed_out)
                    failed_out[i] = 1;
                conns[i] = NULL;
                pending[i] = 0;
            } else if (w < 0) {
                efs_client_conn_drop(nodes[i], conns[i]);
                efs_client_node_note_fail(nodes[i]);
                if (failed_out)
                    failed_out[i] = 1;
                conns[i] = NULL;
                pending[i] = 0;
            }
            break; /* spin on one conn per iteration at most */
        }
        if (acks >= 2)
            break;
        if (put_attempt_futile(pending, conns, sent_n, acks, acks0, &owed)) {
            early = 1;
            if (owed)
                put_early_exit_note(ino, chunk_index, acks, owed);
            break;
        }

        struct pollfd pfds[2 * EFS_NUM_FRAGMENTS];
        int map[2 * EFS_NUM_FRAGMENTS];
        int npoll = 0;
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            if (!pending[i] || !conns[i])
                continue;
            int w = efs_conn_put_reply_watch(conns[i], 0);
            if (w == EFS_CONN_REPLY_READY) {
                int r = put_recv_reply(nodes[i], conns[i], ino, chunk_index, (uint8_t)i,
                                       &ack_seq[i], &ack_epoch[i], &ack_pos[i]);
                if (r > 0) {
                    acks++;
                    if (acked_out) acked_out[i] = 1;
                }
                else if (r == 0) {
                    quota_errors++;
                    if (quota_out) quota_out[i] = 1;
                }
                else if (r == -2) {
                    busy_errors++;
                    if (failed_out) failed_out[i] = 3;
                } else if (r == -3) {
                    stale_errors++;
                    if (failed_out) failed_out[i] = 2;
                } else if (failed_out)
                    failed_out[i] = 1;
                conns[i] = NULL;
                pending[i] = 0;
                continue;
            } else if (w < 0) {
                efs_client_conn_drop(nodes[i], conns[i]);
                efs_client_node_note_fail(nodes[i]);
                if (failed_out)
                    failed_out[i] = 1;
                conns[i] = NULL;
                pending[i] = 0;
                continue;
            }
            /* K106: a member the client has marked down since this attempt sent to it (the node waiter's
             * verdict, a probe) will not answer: count it failed instead of waiting out the attempt's whole
             * budget for it (a PUT held a put-pool worker 30 s that way). The mark is read at each re-entry
             * of this loop, at most one poll slice (2 s) after it is set; its reply is not read again (the
             * conn is dropped), so a late reply cannot be counted. The per-PUT silent-dial mark adds
             * nothing here: a member that was silent for this PUT's dial has no conn in this loop. */
            /* K550: no reply to this PUT for the admission time and no new connection either */
            if (efs_client_put_give_up(nodes, pending, EFS_NUM_FRAGMENTS, i, acks, report_clock_ms() - sent_ms) ||
                efs_client_node_is_down(nodes[i])) {
                efs_client_conn_drop(nodes[i], conns[i]);
                if (failed_out)
                    failed_out[i] = 1;
                conns[i] = NULL;
                pending[i] = 0;
                continue;
            }
            npoll = put_reply_pollfds(conns[i], w, i, pfds, map, npoll);
        }
        if (acks >= 2)
            break;
        if (npoll && put_attempt_futile(pending, conns, sent_n, acks, acks0, &owed)) {
            early = 1;
            if (owed)
                put_early_exit_note(ino, chunk_index, acks, owed);
            break;
        }
        if (npoll == 0)
            break;

        struct timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        int64_t now_ms = (int64_t)ts.tv_sec * 1000 + (int64_t)ts.tv_nsec / 1000000;
        int64_t left = deadline_ms - now_ms;
        if (left <= 0) {
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
                if (!pending[i] || conns[i] == NULL)
                    continue;
                efs_client_conn_drop(nodes[i], conns[i]);
                if (!efs_client_rpc_past_deadline())
                    efs_client_node_note_fail(nodes[i]);
                if (failed_out)
                    failed_out[i] = efs_client_rpc_past_deadline() ? 2 : 1;
                conns[i] = NULL;
                pending[i] = 0;
            }
            break;
        }
        /* Cap each poll slice so we re-check the deadline promptly. */
        int wait_ms = left > 2000 ? 2000 : (int)left;
        int pr = poll(pfds, (nfds_t)npoll, wait_ms);
        if (pr < 0)
            continue;
        if (pr == 0)
            continue;

        for (int p = 0; p < npoll; p++) {
            if (!(pfds[p].revents & (POLLIN | POLLERR | POLLHUP)))
                continue;
            int i = map[p];
            if (!pending[i] || !conns[i])
                continue;
            int watch = efs_conn_put_reply_watch(conns[i], 0);
            if (watch >= 0) continue;
            int r;
            if (watch == EFS_CONN_REPLY_READY)
                r = put_recv_reply(nodes[i], conns[i], ino, chunk_index, (uint8_t)i,
                                   &ack_seq[i], &ack_epoch[i], &ack_pos[i]);
            else {
                efs_client_conn_drop(nodes[i], conns[i]);
                efs_client_node_note_fail(nodes[i]);
                r = -1;
            }
            if (r > 0) {
                acks++;
                if (acked_out) acked_out[i] = 1;
            }
            else if (r == 0) {
                quota_errors++;
                if (quota_out) quota_out[i] = 1;
            }
            else if (r == -2) {
                busy_errors++;
                if (failed_out) failed_out[i] = 3;
            } else if (r == -3) {
                stale_errors++;
                if (failed_out) failed_out[i] = 2;
            } else if (failed_out)
                failed_out[i] = 1;
            conns[i] = NULL;
            pending[i] = 0;
        }
    }

    /* Quorum met: wait for remaining replies so pooled conns stay reusable.
     * poll(0)+drop used to close the third peer on almost every chunk;
     * 8-job 1M then spent its time in efs_connect_tcp. Cap the drain so a
     * truly stuck peer cannot sit on SO_RCVTIMEO. */
    /* K176: an attempt ended early by a refusal as full drains the same way:
     * the owed reply is usually a refusal too, and dropping its connection
     * would reconnect on every resend. */
    if (acks >= 2 || (early && quota_errors)) {
        struct timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        int64_t now_ms = (int64_t)ts.tv_sec * 1000 +
                         (int64_t)ts.tv_nsec / 1000000;
        int64_t left = deadline_ms - now_ms;
        if (left > 2000)
            left = 2000;
        int64_t drain_end = now_ms + (left > 0 ? left : 0);
        while (now_ms < drain_end) {
            struct pollfd pfds[2 * EFS_NUM_FRAGMENTS];
            int map[2 * EFS_NUM_FRAGMENTS];
            int npoll = 0;
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
                if (!conns[i])
                    continue;
                int w = efs_conn_put_reply_watch(conns[i], 0);
                if (w == EFS_CONN_REPLY_READY) {
                    int r = put_recv_reply(nodes[i], conns[i], ino, chunk_index, (uint8_t)i,
                                           &ack_seq[i], &ack_epoch[i], &ack_pos[i]);
                    put_drain_verdict(r, i, failed_out, acked_out, quota_out, &stale_errors);
                    conns[i] = NULL;
                    pending[i] = 0;
                    continue;
                } else if (w < 0) {
                    /* K39: a lost connection after the quorum is a hard
                     * failure of that slot (not a peer-health verdict): the
                     * caller resends or places it around rather than
                     * acknowledging the stripe on two fragments. */
                    efs_client_conn_drop(nodes[i], conns[i]);
                    if (failed_out) failed_out[i] = 1;
                    conns[i] = NULL;
                    pending[i] = 0;
                    continue;
                }
                npoll = put_reply_pollfds(conns[i], w, i, pfds, map, npoll);
            }
            if (npoll == 0)
                break;
            int wait_ms = (int)(drain_end - now_ms);
            if (wait_ms < 1)
                wait_ms = 1;
            int pr = poll(pfds, (nfds_t)npoll, wait_ms);
            if (pr <= 0)
                break;
            for (int p = 0; p < npoll; p++) {
                if (!(pfds[p].revents & (POLLIN | POLLERR | POLLHUP)))
                    continue;
                int i = map[p];
                if (!conns[i])
                    continue;
                int watch = efs_conn_put_reply_watch(conns[i], 0);
                if (watch >= 0) continue;
                if (watch == EFS_CONN_REPLY_READY) {
                    int r = put_recv_reply(nodes[i], conns[i], ino, chunk_index, (uint8_t)i,
                                           &ack_seq[i], &ack_epoch[i], &ack_pos[i]);
                    put_drain_verdict(r, i, failed_out, acked_out, quota_out, &stale_errors);
                } else {
                    efs_client_conn_drop(nodes[i], conns[i]);
                    if (failed_out) failed_out[i] = 1;
                }
                conns[i] = NULL;
                pending[i] = 0;
            }
            clock_gettime(CLOCK_MONOTONIC, &ts);
            now_ms = (int64_t)ts.tv_sec * 1000 +
                     (int64_t)ts.tv_nsec / 1000000;
        }
    }

    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        if (!conns[i])
            continue;
        if (early)
            efs_client_conn_drop_one(nodes[i], conns[i]);
        else
            efs_client_conn_drop(nodes[i], conns[i]);
        if (acks < 2 && !early && !efs_client_rpc_past_deadline())
            efs_client_node_note_fail(nodes[i]);
        if (failed_out)
            failed_out[i] = early || efs_client_rpc_past_deadline() ? 2 : 1; /* early: abandoned, not a verdict on the peer */
        conns[i] = NULL;
        pending[i] = 0;
    }

    /* A ticket refusal is authoritative (fresh ReadIndex STATUS): never
     * publish an object any member refused, even with a quorum of ACKs. */
    if (stale_errors)
        return EFS_ERR_STALE;
    if (quota_errors >= 2)
        return EFS_ERR_QUOTA;
    if (acks >= 2)
        return EFS_OK;
    if (busy_errors || efs_client_rpc_past_deadline())
        return EFS_ERR_BUSY;
    if (reachable == 0)
        return EFS_ERR_NET;
    return EFS_ERR_NO_QUORUM;
}

/* B5: a member that refused a fragment as full (QUOTA) takes no new
 * placement for PUT_FULL_MARK_MS; after that it is tried again (reclaim
 * may have freed space). Never a reason to acknowledge a stripe degraded. */
#define PUT_FULL_MARK_MS 10000u
static uint64_t g_node_full_until_ms[EFS_MAX_NODES + 1];

static void node_note_full(efs_node_id_t id)
{
    if (id && id <= EFS_MAX_NODES)
        __atomic_store_n(&g_node_full_until_ms[id], report_clock_ms() + PUT_FULL_MARK_MS,
                         __ATOMIC_RELAXED);
}

static int node_is_full(efs_node_id_t id)
{
    return id && id <= EFS_MAX_NODES &&
           __atomic_load_n(&g_node_full_until_ms[id], __ATOMIC_RELAXED) > report_clock_ms();
}

/* K35 (D42): a member that failed a PUT hard takes no new placement for
 * PUT_AWAY_MARK_MS, before the four failures that mark it down. With four
 * or more members its fragment goes to an available one instead of being
 * acknowledged degraded. The mark is a preference among spares, never a
 * reason for protection debt: an acknowledgement from the member clears it
 * (it is demonstrably back), and when every other member is unavailable
 * an away member is still placed on before a stripe is acknowledged on
 * two fragments. Found by tests/test_k35_fsync_degraded.py case 7: node 3
 * marked away by a write during its restart kept a 4-member cluster from
 * placing around node 4, stopped a few seconds later, so every stripe
 * touching node 4 was acknowledged degraded. A8: the window is built in
 * (no fault hook; efs-fuse is never built with EFS_FAULTS). */
#define PUT_AWAY_MARK_MS 10000u
static uint64_t g_node_away_until_ms[EFS_MAX_NODES + 1];

static void node_note_away(efs_node_id_t id)
{
    if (id && id <= EFS_MAX_NODES)
        __atomic_store_n(&g_node_away_until_ms[id], report_clock_ms() + PUT_AWAY_MARK_MS,
                         __ATOMIC_RELAXED);
}

/* An acknowledged fragment proves the member back. */
static void node_note_back(efs_node_id_t id)
{
    if (id && id <= EFS_MAX_NODES &&
        __atomic_load_n(&g_node_away_until_ms[id], __ATOMIC_RELAXED))
        __atomic_store_n(&g_node_away_until_ms[id], 0, __ATOMIC_RELAXED);
}

static int node_is_away(efs_node_id_t id)
{
    return id && id <= EFS_MAX_NODES &&
           __atomic_load_n(&g_node_away_until_ms[id], __ATOMIC_RELAXED) > report_clock_ms();
}

/* K39: a member this client marks down may be back: the mark is a 30 s
 * cooldown that its background probe ends about a second after the
 * member returns. When no other spare is left, placement probes the
 * marked members outside the stripe itself before the stripe stays on two
 * fragments (or goes to an away member), each at
 * most once per PUT_SPARE_PROBE_MS and each connect bounded by that (a
 * blackholed member costs one short wait, not the connect timeout). Found
 * by tests/test_k35_fsync_degraded.py case 7: node 3 returned 0.3 s before
 * node 4 stopped and every stripe touching node 4 was acknowledged
 * degraded, the only spare still marked down. */
#define PUT_SPARE_PROBE_MS 250u
static uint64_t g_node_spare_probe_ms[EFS_MAX_NODES + 1];

static int spare_reprobe(efs_node_id_t id)
{
    if (!id || id > EFS_MAX_NODES || efs_client_rpc_past_deadline())
        return 0;
    uint64_t now = report_clock_ms();
    uint64_t last = __atomic_load_n(&g_node_spare_probe_ms[id], __ATOMIC_RELAXED);
    if ((last && now < last + PUT_SPARE_PROBE_MS) ||
        !__atomic_compare_exchange_n(&g_node_spare_probe_ms[id], &last, now, 0,
                                     __ATOMIC_RELAXED, __ATOMIC_RELAXED))
        return 0;
    uint64_t previous = efs_client_rpc_deadline_ms();
    if (!previous || previous > now + PUT_SPARE_PROBE_MS)
        efs_client_rpc_set_deadline_ms(now + PUT_SPARE_PROBE_MS);
    int back = efs_client_node_reprobe(id);
    efs_client_rpc_set_deadline_ms(previous);
    return back;
}

/* If a stripe member is down or full (or failed the last attempt), put
 * that fragment on an unused live member that is not full. Four-node
 * cluster, one down or full: the remaining three still take a full 2+1
 * stripe. The spare is hashed per (ino, chunk, slot) over the eligible
 * members, so a down node's share spreads over all of them rather than
 * the first in the list. */
static void reroute_untried_fragments(efs_ino_t ino, uint32_t chunk_index,
                                      efs_node_id_t nodes[EFS_NUM_FRAGMENTS])
{
    efs_node_id_t live[EFS_MAX_NODES], away[EFS_MAX_NODES], down[EFS_MAX_NODES];
    uint32_t nlive = 0, naway = 0, ndown = 0;
    int built = 0, probed = 0;

    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        int bad = (nodes[i] == 0) || efs_client_node_is_down(nodes[i]) ||
                  node_is_full(nodes[i]) || node_is_away(nodes[i]);
        if (!bad)
            continue;
        if (!built) {
            /* away[] holds the members that are only away-marked: the
             * spares of last resort before a degraded acknowledgement;
             * down[] the down-marked ones, probed before that (K39). */
            for (uint32_t n = 0; n < g_client.node_count && nlive < EFS_MAX_NODES; n++) {
                efs_node_id_t id = g_client.nodes[n].id;
                if (id == 0 || node_is_full(id))
                    continue;
                if (efs_client_node_is_down(id))
                    down[ndown++] = id;
                else if (!node_is_away(id))
                    live[nlive++] = id;
                else
                    away[naway++] = id;
            }
            built = 1;
        }
        efs_node_id_t spare = efs_place_spare(live, nlive, ino, chunk_index, i, nodes);
        if (!spare && ndown && !probed) {
            /* Spare candidates only: a stripe member's own mark is probed
             * by the PUT (put_fragments_parallel_run), so three members
             * with one down never probe here. */
            probed = 1;
            for (uint32_t k = 0; k < ndown; k++) {
                int in_stripe = 0;
                for (int j = 0; j < EFS_NUM_FRAGMENTS; j++)
                    in_stripe |= nodes[j] == down[k];
                if (in_stripe || !spare_reprobe(down[k]))
                    continue;
                if (node_is_away(down[k]))
                    away[naway++] = down[k];
                else
                    live[nlive++] = down[k];
            }
            spare = efs_place_spare(live, nlive, ino, chunk_index, i, nodes);
        }
        /* No other member left: an away member outside the stripe is
         * better than a two-fragment acknowledgement. */
        if (!spare)
            spare = efs_place_spare(away, naway, ino, chunk_index, i, nodes);
        if (spare)
            nodes[i] = spare;
    }
}

/* K39: why a stripe stays on two fragments, for its log line: what the
 * missing slot's member did (`failed`: 1 hard, 2 budget or refusal, 3 BUSY,
 * -1 no spare to place around it) and every member this client holds a
 * down, away or full mark on. */
static void degraded_why(int failed, char *buf, size_t cap)
{
    int at = snprintf(buf, cap, "why=%s marks=", efs_degraded_reason(failed));
    int any = 0;
    for (uint32_t n = 0; n < g_client.node_count && at > 0 && (size_t)at < cap; n++) {
        efs_node_id_t id = g_client.nodes[n].id;
        int d = efs_client_node_is_down(id), a = node_is_away(id), f = node_is_full(id);
        if (!d && !a && !f)
            continue;
        at += snprintf(buf + at, cap - (size_t)at, "%s%u:%s%s%s", any ? "," : "", (unsigned)id,
                       d ? "D" : "", a ? "A" : "", f ? "F" : "");
        any = 1;
    }
    if (!any && at > 0 && (size_t)at < cap)
        snprintf(buf + at, cap - (size_t)at, "none");
}

/* Two acks (the quorum loop) leave exactly one missing. Write availability
 * is kept (D40): record and announce it, or refuse the write. */
static int degraded_record(efs_ino_t ino, uint32_t chunk_index, uint64_t object,
                           const efs_node_id_t nodes[EFS_NUM_FRAGMENTS], uint32_t missing,
                           int failed)
{
    if (dgobj_note(ino, chunk_index, object, missing) != EFS_OK) {
        fprintf(stderr,
                "put_fragments ino=%llu chunk=%u: degraded acknowledgement "
                "could not be recorded (missing=%x) — refusing the write\n",
                (unsigned long long)ino, chunk_index, missing);
        fflush(stderr);
        return EFS_ERR_NOMEM;
    }
    efs_degraded_count(failed);
    char why[160];
    degraded_why(failed, why, sizeof(why));
    degraded_ack_log(ino, chunk_index, object, nodes, __builtin_ctz(missing), why);
    return EFS_OK;
}

/* Preserve immediate placement around full members when enough unused live
 * members exist. Otherwise the same immutable ticket may wait for local
 * packing/reclaim to return space, within the existing PUT retry budget. */
static int put_quota_has_spares(const efs_node_id_t nodes[EFS_NUM_FRAGMENTS], uint32_t mask)
{
    unsigned need = (unsigned)__builtin_popcount(mask), available = 0;
    if (!need) return 0;
    uint32_t count = __atomic_load_n(&g_client.node_count, __ATOMIC_ACQUIRE);
    for (uint32_t n = 0; n < count && n < EFS_MAX_NODES; n++) {
        efs_node_id_t id = g_client.nodes[n].id;
        if (!id || node_is_full(id) || efs_client_node_is_down(id) || node_is_away(id))
            continue;
        int used = 0;
        for (unsigned i = 0; i < EFS_NUM_FRAGMENTS; i++) used |= nodes[i] == id;
        if (!used && ++available >= need) return 1;
    }
    return 0;
}

/* Its latest answer to this client says full. */
static int put_full_member(efs_node_id_t id)
{
    if (!id || id > EFS_MAX_NODES)
        return 0;
    pthread_mutex_lock(&g_put_full_mu);
    int full = put_full_refusing(&g_put_full[id], report_clock_ms(), EFS_WAIT_B_MS);
    pthread_mutex_unlock(&g_put_full_mu);
    return full;
}

/* Retries reuse the ticket: same object name, placement and bytes.
 * *quota_mask gets the slots whose member refused the object as full.
 * On EFS_OK seq/epoch hold each acknowledged slot's acknowledgement (0 for
 * the slot of a degraded acknowledgement) and *unreachable_mask the
 * missing slot when its member failed hard (connect, send, reply), not by
 * pressure or the local budget. On NO_QUORUM and NET it holds the slots
 * that failed hard with no acknowledgement (K585). */
static int put_fragments_parallel_run(const struct efs_put_ticket *ticket,
                                      const uint8_t *fragments[EFS_NUM_FRAGMENTS],
                                      uint32_t *quota_mask,
                                      uint64_t seq[EFS_NUM_FRAGMENTS],
                                      uint64_t epoch[EFS_NUM_FRAGMENTS],
                                      uint64_t pos[EFS_NUM_FRAGMENTS],
                                      uint32_t *unreachable_mask,
                                      struct efs_wait *own)
{
    efs_ino_t ino = ticket->ino;
    uint32_t chunk_index = ticket->ci;
    const efs_node_id_t *nodes = ticket->nodes;
    /* Retry transient blips; only invalidate peers that actually failed. */
    int rc = EFS_ERR_NET;
    int failed[EFS_NUM_FRAGMENTS] = {0, 0, 0};
    /* W154: every attempt PUTs the same object, so an ack from any attempt
     * is a stored fragment of it. */
    int acked[EFS_NUM_FRAGMENTS] = {0, 0, 0};
    int quota[EFS_NUM_FRAGMENTS] = {0, 0, 0};
    int hard_attempts = 0, resent = 0;
    uint32_t refused = 0; /* K176: slots whose member answered "full" to any attempt */
    *quota_mask = 0;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
        seq[i] = epoch[i] = pos[i] = 0;
    int reprobed = 0, quota_waited = 0;
    /* In a wait scope a BUSY member does not use up the 128 attempts, nor does a
     * full one: those resends end when own_wait_expired does (a full member's
     * earlier, on the members' verdict). Everything else counts as before. */
    const int scoped = efs_wait_current() != NULL;
    for (int attempt = 1, counted = 0; counted < 128; attempt++, counted++) {
        int had = acked[0] + acked[1] + acked[2];
        memset(quota, 0, sizeof(quota));
        *quota_mask = 0;
        *unreachable_mask = 0; /* K385: this attempt's hard failures, never an earlier one's */
        struct efs_put_phase_token attempt_phase=efs_put_phase_begin(EFS_PP_ATTEMPT);
        rc = put_fragments_parallel_once(ticket, fragments, failed, acked, quota, seq, epoch, pos);
        efs_put_phase_end(attempt_phase,rc);
        if (acked[0] + acked[1] + acked[2] > had)
            efs_wait_moved(own, efs_wait_now_ms());
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            if (acked[i])
                node_note_back(nodes[i]);
            if (quota[i] && !acked[i])
                *quota_mask |= 1u << i;
        }
        refused |= *quota_mask;
        if (*quota_mask && (rc == EFS_OK || rc == EFS_ERR_QUOTA) &&
            !put_quota_has_spares(nodes, *quota_mask) && !quota_waited) {
            quota_waited = 1;
            fprintf(stderr, "put quota backpressure ino=%llu ci=%u ticket=%llu: "
                    "retaining object and ACKs within existing retry budget\n",
                    (unsigned long long)ino, chunk_index,
                    (unsigned long long)ticket->id.seq);
        }
        if (rc == EFS_OK) {
            uint32_t missing = 0;
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
                if (!acked[i]) {
                    missing |= 1u << i;
                    seq[i] = epoch[i] = pos[i] = 0;
                    if (failed[i] == 1)
                        *unreachable_mask |= 1u << i;
                }
            if (!missing)
                return rc;
            /* K35: a member that failed hard while the other two
             * acknowledged is often only a stale pooled connection (the
             * peer restarted). Send its fragment once more on a fresh
             * connection, same ticket, before the stripe is acknowledged
             * degraded or placed again. */
            int slot = __builtin_ctz(missing);
            if (!resent && (*unreachable_mask & (1u << slot)) && !(missing & *quota_mask) &&
                !efs_client_node_is_down(nodes[slot]) && !efs_client_op_silent(nodes[slot]) && !efs_client_rpc_past_deadline()) {
                resent = 1;
                efs_client_conn_invalidate_node(nodes[slot]);
                continue;
            }
            /* B5: a full member is not an outage. Acknowledging the stripe
             * on two fragments would create protection debt that no
             * rebuild can pay while the member stays full; the caller
             * places the object again without it, or reports ENOSPC.
             * K176: nor is a full member whose resend has no answer: failed
             * 2, or failed 1 once the caller's deadline has passed (a
             * connection the deadline cut). The earlier "full" stands. */
            const int unanswered = !(missing & *quota_mask) && !efs_client_node_is_down(nodes[slot]) &&
                                   (failed[slot] == 2 ||
                                    (failed[slot] == 1 && efs_client_rpc_past_deadline())) &&
                                   ((refused & missing) || put_full_member(nodes[slot]));
            if (unanswered) *quota_mask |= missing;
            if (missing & *quota_mask) rc = EFS_ERR_QUOTA;
            if (rc == EFS_ERR_QUOTA) {
                if (put_quota_has_spares(nodes, *quota_mask)) return rc;
                if (put_full_slots_final(nodes, *quota_mask) || efs_client_rpc_past_deadline() ||
                    (scoped && own_wait_expired(own)) ||
                    EFS_PUT_PHASE_VALUE(EFS_PP_PAUSE, report_retry_pause(PUT_FULL_ASK_MS * 1000)) != EFS_OK)
                    return rc;
                /* K176: resends after an answered "full" end on the verdict above, unanswered ones also count.
                 * K171: either way none after the PUT's own wait: room reclaimed and refilled by others would
                 * keep the verdict open for ever. */
                counted -= !unanswered;
                continue;
            }
            /* K34: two acks with the third member alive but BUSY (its
             * ticket read during a group leader change, pressure) are not
             * a degraded stripe: either acknowledging member may be the
             * next to stop, and the object then has one fragment. Resend
             * the missing fragment only, within the operation budget; a
             * budget that runs out fails the write, nothing acknowledged. */
            int mi = __builtin_ctz(missing);
            if (failed[mi] == 3 && nodes[mi] != 0 && !efs_client_node_is_down(nodes[mi])) {
                if (efs_client_rpc_past_deadline() || (scoped && own_wait_expired(own)))
                    return EFS_ERR_BUSY;
                int pause_rc = EFS_PUT_PHASE_VALUE(EFS_PP_PAUSE, report_retry_pause(50000));
                if (pause_rc != EFS_OK) return pause_rc;
                counted -= scoped;
                continue;
            }
            /* A member skipped only by this client's down-mark (a cooldown
             * from an earlier stop) may be back: probe it once and resend
             * before naming it missing. */
            if (!reprobed && nodes[mi] != 0 && efs_client_node_is_down(nodes[mi]) &&
                !efs_client_op_silent(nodes[mi]) &&
                efs_client_node_reprobe(nodes[mi])) {
                reprobed = 1;
                continue;
            }
            /* Two acks leave exactly one missing: its member is unreachable or
             * failed it. */
            /* K35: an unreachable member may still be placed around; the
             * caller records the degraded acknowledgement if it is not. */
            if (*unreachable_mask)
                return rc;
            return degraded_record(ino, chunk_index, ticket->object, nodes, missing,
                                   failed[mi]);
        }
        if (rc == EFS_ERR_QUOTA && *quota_mask && !put_quota_has_spares(nodes, *quota_mask)) {
            if (put_full_slots_final(nodes, *quota_mask) || efs_client_rpc_past_deadline() ||
                (scoped && own_wait_expired(own)) ||
                EFS_PUT_PHASE_VALUE(EFS_PP_PAUSE, report_retry_pause(PUT_FULL_ASK_MS * 1000)) != EFS_OK)
                return rc;
            counted--;
            continue;
        }
        if (rc == EFS_ERR_QUOTA || rc == EFS_ERR_STALE)
            return rc;
        if (efs_client_rpc_past_deadline())
            return EFS_ERR_BUSY;
        /* Pressure is a healthy negative reply. Keep the same ticket and
         * placement, retry only inside the inherited whole-operation budget. */
        if (rc == EFS_ERR_BUSY) {
            if (scoped && own_wait_expired(own))
                return rc;
            int pause_rc = EFS_PUT_PHASE_VALUE(EFS_PP_PAUSE, report_retry_pause(50000));
            if (pause_rc != EFS_OK) return pause_rc;
            counted -= scoped;
            continue;
        }
        /* K387: fewer than two members can store a copy and one of the others is only silent, or at its
         * connection cap with no conn of ours held: wait for it, inside this PUT's own budget, and do not
         * count the attempt. A refused one is not waited for. */
        int usable = 0;
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
            usable += nodes[i] != 0 && (acked[i] || (!efs_client_node_is_down(nodes[i]) && !efs_client_node_full_unheld(nodes[i])));
        if (usable < 2) {
            int back = efs_client_nodes_wait_answer(nodes, EFS_NUM_FRAGMENTS, own);
            if (back < 0)
                return back;
            if (back > 0) {
                counted -= scoped;
                continue;
            }
        }
        ++hard_attempts;
        /* Only hard I/O failures invalidate a node's idle pool. failed[] is
         * also set for POLLOUT soft-misses (window backpressure) and down-skip,
         * which must NOT trigger a reconnect storm — the node is not dead. */
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            if (failed[i] == 1 && nodes[i] != 0 &&
                !efs_client_node_is_down(nodes[i]))
                efs_client_conn_invalidate_node(nodes[i]);
        }
        /* Fail fast when fewer than 2 peers are even reachable — retrying a
         * quorum we cannot reach only stacks latency. */
        int live = 0;
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
            if (nodes[i] != 0 && !efs_client_node_is_down(nodes[i]))
                live++;
        if (live < 2) {
            if (attempt == 1) {
                fprintf(stderr,
                        "put_fragments ino=%llu chunk=%u: only %d/%u peers live, "
                        "clearing down-marks and re-probing\n",
                        (unsigned long long)ino, chunk_index, live,
                        (unsigned)EFS_NUM_FRAGMENTS);
                fflush(stderr);
                efs_client_nodes_force_reprobe();
                continue;
            }
            fprintf(stderr,
                    "put_fragments ino=%llu chunk=%u: only %d/%u peers live, "
                    "cannot reach EC quorum — failing fast\n",
                    (unsigned long long)ino, chunk_index, live,
                    (unsigned)EFS_NUM_FRAGMENTS);
            fflush(stderr);
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
                *unreachable_mask |= (failed[i] == 1 && !acked[i]) ? 1u << i : 0u;
            return EFS_ERR_NO_QUORUM;
        }
        /* K171: four attempts, and in a wait scope none after the PUT's own wait: each may take 30 s. */
        const int give_up = hard_attempts >= 4 || (scoped && own_wait_expired(own));
        fprintf(stderr,
                "put_fragments ino=%llu chunk=%u nodes=%u,%u,%u "
                "attempt %d failed: %s (efs_rc=%d)%s\n",
                (unsigned long long)ino, chunk_index,
                (unsigned)nodes[0], (unsigned)nodes[1], (unsigned)nodes[2],
                attempt, efs_strerror(rc), rc,
                give_up ? " — giving up" : " — retrying");
        fflush(stderr);
        if (give_up) {
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
                *unreachable_mask |= (failed[i] == 1 && !acked[i]) ? 1u << i : 0u;
            return rc;
        }
        /* Exponential backoff + jitter instead of a fixed linear sleep. */
        if (hard_attempts < 4) {
            useconds_t base = 100000u << (hard_attempts - 1); /* 100,200,400ms */
            useconds_t jitter = (useconds_t)(rand() % 50000);
            int pause_rc = EFS_PUT_PHASE_VALUE(EFS_PP_PAUSE, report_retry_pause(base + jitter));
            if (pause_rc != EFS_OK) return pause_rc;
        }
    }
    /* Attempts ran out while completing a stripe: never an undeclared
     * two-fragment object. */
    return rc == EFS_OK ? EFS_ERR_BUSY : rc;
}

/* The one data PUT (K13). Placement is final before admission: an admitted
 * ticket names its nodes and the object name derives from its sequence. On
 * EFS_OK the ticket is admitted and every retry used it; the caller records
 * the object in its tables and then calls efs_client_put_release(seq, 1), or
 * (seq, 0) when it gives the object up. On error the ticket is released as
 * done here. An all-zero chunk is never stored: it only admits a ticket. */
static int put_fragments_parallel_body(efs_ino_t ino, uint32_t chunk_index,
                                       efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                                       const uint8_t *fragments[EFS_NUM_FRAGMENTS],
                                       uint32_t frag_len,
                                       const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                                       uint32_t delta_off, uint32_t delta_len,
                                       struct efs_put_ticket *ticket)
{
    if (!ticket) return EFS_ERR_INVAL;
    memset(ticket, 0, sizeof(*ticket));
    uint64_t previous = efs_client_rpc_deadline_ms();
    if (!previous && !efs_wait_current())
        efs_client_rpc_set_deadline_ms(report_clock_ms() + EFS_IO_TIMEOUT_MS);
    struct efs_wait own; /* K171: renewed by this PUT's acknowledgements only */
    efs_wait_begin(&own);
    const uint64_t snap_order = efs_put_snap_order; /* K122: every placement of these bytes carries it */
    efs_put_snap_order = 0;
    const uint64_t refusals = g_put_refusals; /* K176: did this PUT hear "full" */
    int rc = EFS_OK;
    if (efs_client_rpc_past_deadline()) rc = EFS_ERR_BUSY;
    /* Only an object that has never been sent can change placement. */
    if (rc == EFS_OK) reroute_untried_fragments(ino, chunk_index, nodes);
    /* 2+1 EC requires 3 distinct nodes. On a 1-2 node ring placement wraps and
     * two fragments land on one machine, so a "2-ack quorum" can be a single
     * disk — losing that node loses the chunk. Refuse rather than store
     * undurably. */
    if (rc == EFS_OK &&
        (nodes[0] == nodes[1] || nodes[1] == nodes[2] || nodes[0] == nodes[2])) {
        fprintf(stderr,
                "put_fragments ino=%llu chunk=%u: EC needs 3 distinct nodes "
                "(got %u,%u,%u) — refusing undurable write\n",
                (unsigned long long)ino, chunk_index,
                (unsigned)nodes[0], (unsigned)nodes[1], (unsigned)nodes[2]);
        fflush(stderr);
        rc = EFS_ERR_NO_QUORUM;
    }
    /* B5: a member that refuses as full is marked and the object is
     * placed again on a member that is not full (a new ticket, so a new
     * object; the refused one is given up and its acknowledged fragments
     * collected as an abandoned upload). With no such member left, QUOTA:
     * ENOSPC, never a two-fragment acknowledgement. */
    for (int placement = 0; rc == EFS_OK; placement++) {
        uint32_t quota_mask = 0, away_mask = 0;
        uint64_t ack_seq[EFS_NUM_FRAGMENTS], ack_epoch[EFS_NUM_FRAGMENTS],
            ack_pos[EFS_NUM_FRAGMENTS];
        efs_put_snap_order = snap_order;
        struct efs_put_phase_token admit_phase=efs_put_phase_begin(EFS_PP_ADMIT);
        rc = efs_client_put_admit(ino, chunk_index, nodes, checksums, frag_len,
                                  delta_off, delta_len, ticket);
        efs_put_phase_end(admit_phase,rc);
        if (rc != EFS_OK)
            break;
        struct efs_put_phase_token run_phase=efs_put_phase_begin(EFS_PP_RUN);
        rc = put_fragments_parallel_run(ticket, fragments, &quota_mask, ack_seq, ack_epoch,
                                        ack_pos, &away_mask, &own);
        efs_put_phase_end(run_phase,rc);
        /* K585: under two acknowledgements, from this run and not from a later step. */
        const int below = (rc == EFS_ERR_NET || rc == EFS_ERR_NO_QUORUM) && away_mask;
        int away_why = -2; /* unreachable: no re-place was tried (placement limit or deadline) */
        if (rc == EFS_OK && away_mask && placement < EFS_NUM_FRAGMENTS - 1 &&
            !efs_client_rpc_past_deadline()) {
            /* K35: a member failed hard and the stripe was acknowledged on
             * two fragments. Where an available member is left (four or
             * more), place the object again there rather than create
             * protection debt; the given-up fragments are collected as an
             * abandoned upload (D31), as for a full member below. */
            efs_node_id_t before[EFS_NUM_FRAGMENTS];
            memcpy(before, nodes, sizeof(before));
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
                if (away_mask & (1u << i))
                    node_note_away(nodes[i]);
            reroute_untried_fragments(ino, chunk_index, nodes);
            int moved = 1;
            for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
                if ((away_mask & (1u << i)) && nodes[i] == before[i])
                    moved = 0;
            if (moved) {
                efs_client_put_release(ticket->id.seq, 0);
                fprintf(stderr, "put_fragments ino=%llu chunk=%u: member(s) %u,%u,%u "
                        "unreachable (mask %x); placing again on %u,%u,%u\n",
                        (unsigned long long)ino, chunk_index, (unsigned)before[0],
                        (unsigned)before[1], (unsigned)before[2], away_mask,
                        (unsigned)nodes[0], (unsigned)nodes[1], (unsigned)nodes[2]);
                fflush(stderr);
                memset(ticket, 0, sizeof(*ticket));
                continue;
            }
            away_why = -1; /* no spare: the re-place found none */
            memcpy(nodes, before, sizeof(before));
        }
        if (rc == EFS_OK && away_mask) /* stays on two fragments */
            rc = degraded_record(ino, chunk_index, ticket->object, ticket->nodes, away_mask, away_why);
        if (rc == EFS_OK) {
            /* K35: fsync proves this object from its acknowledgements. */
            struct efs_put_phase_token stripe_phase=efs_put_phase_begin(EFS_PP_STRIPE);
            rc = efs_client_stripe_note(ticket, ack_seq, ack_epoch, ack_pos);
            efs_put_phase_end(stripe_phase,rc);
            if (rc == EFS_OK) {
                put_full_stored(); /* K176 */
                break;
            }
            efs_client_degraded_drop(ino, chunk_index, ticket->object);
        }
        efs_client_put_release(ticket->id.seq, 0);
        /* K585: members that failed hard are placed around as a full one is, inside this PUT's own wait. */
        const int gone = below && !(efs_wait_current() && own_wait_expired(&own));
        if ((!gone && (rc != EFS_ERR_QUOTA || !quota_mask)) || placement >= EFS_NUM_FRAGMENTS - 1 ||
            efs_client_rpc_past_deadline())
            break;
        const uint32_t mask = gone ? away_mask : quota_mask;
        efs_node_id_t before[EFS_NUM_FRAGMENTS];
        memcpy(before, nodes, sizeof(before));
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
            if (mask & (1u << i)) {
                if (gone)
                    node_note_away(nodes[i]);
                else
                    node_note_full(nodes[i]);
            }
        reroute_untried_fragments(ino, chunk_index, nodes);
        int usable = 0;
        for (int i = 0; i < EFS_NUM_FRAGMENTS; i++)
            usable += !(mask & (1u << i)) ||
                      (nodes[i] != before[i] && !(gone && (node_is_away(nodes[i]) || efs_client_node_is_down(nodes[i]))));
        /* A full member must be left out entirely (no degraded acknowledgement: ENOSPC); for hard failures two
         * slots that may answer are enough. */
        /* The same three members again is no new placement (no spare for the one that failed). */
        if (usable < (gone ? 2 : EFS_NUM_FRAGMENTS) || (gone && !memcmp(nodes, before, sizeof(before)))) {
            memcpy(nodes, before, sizeof(before));
            break;
        }
        if (gone)
            fprintf(stderr, "put_fragments ino=%llu chunk=%u: member(s) %u,%u,%u "
                    "unreachable (mask %x); placing again on %u,%u,%u\n",
                    (unsigned long long)ino, chunk_index, (unsigned)before[0],
                    (unsigned)before[1], (unsigned)before[2], mask,
                    (unsigned)nodes[0], (unsigned)nodes[1], (unsigned)nodes[2]);
        else
            fprintf(stderr, "put_fragments ino=%llu chunk=%u: full member(s) %u,%u,%u "
                    "refused (mask %x); placing again on %u,%u,%u\n",
                    (unsigned long long)ino, chunk_index, (unsigned)before[0],
                    (unsigned)before[1], (unsigned)before[2], mask,
                    (unsigned)nodes[0], (unsigned)nodes[1], (unsigned)nodes[2]);
        fflush(stderr);
        memset(ticket, 0, sizeof(*ticket));
        rc = EFS_OK;
    }
    /* K176: a PUT that ran out of time after it was refused as full, or one
     * (sent or not) under a final verdict, while no stripe can be placed failed
     * because the store is full: ENOSPC, not a retry. */
    if (rc == EFS_ERR_BUSY && put_full_cluster(g_put_refusals != refusals))
        rc = EFS_ERR_QUOTA;
    if (rc != EFS_OK && getenv("EFS_PUT_TICKET_DBG"))
        fprintf(stderr, "put ino=%llu ci=%u seq=%llu rc=%d\n", (unsigned long long)ino,
                chunk_index, (unsigned long long)ticket->id.seq, rc);
    efs_wait_end(&own, NULL);
    efs_client_rpc_set_deadline_ms(previous);
    return rc;
}

/* K106: the silent-declaration mark (efs_client_op_silent) lives for exactly one call: cleared on
 * entry, so a mark left by a dial outside any PUT never reaches this one, and on every return. */
int efs_client_put_fragments_parallel(efs_ino_t ino, uint32_t chunk_index,
                                      efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                                      const uint8_t *fragments[EFS_NUM_FRAGMENTS],
                                      uint32_t frag_len,
                                      const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                                      uint32_t delta_off, uint32_t delta_len,
                                      struct efs_put_ticket *ticket)
{
    struct efs_put_phase_token body_phase=efs_put_phase_begin(EFS_PP_BODY);
    efs_client_op_silent_clear();
    int rc = put_fragments_parallel_body(ino, chunk_index, nodes, fragments, frag_len, checksums,
                                         delta_off, delta_len, ticket);
    efs_client_op_silent_clear();
    efs_put_phase_end(body_phase,rc);
    return rc;
}

/* Hash fragments; when from_zero and a half was not written, reuse the cached
 * zero-fragment digest and skip hashing the identical parity copy. */
static void hash_write_fragments(const uint8_t *fragments[EFS_NUM_FRAGMENTS],
                                 uint32_t frag_len, uint32_t chunk_size,
                                 int from_zero, uint64_t chunk_start,
                                 uint64_t wr_start, uint64_t wr_end,
                                 uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE])
{
    uint32_t half = chunk_size / 2;
    int frag0_zero = 0, frag1_zero = 0;
    if (from_zero) {
        frag0_zero = (wr_start >= chunk_start + half);
        frag1_zero = (wr_end <= chunk_start + half);
    }

    /* Full-chunk zero write: both data halves and parity are zero. */
    if (from_zero && wr_start <= chunk_start &&
        wr_end >= chunk_start + chunk_size) {
        efs_hash_zero_fragment_len(frag_len, checksums[0]);
        efs_hash_zero_fragment_len(frag_len, checksums[1]);
        efs_hash_zero_fragment_len(frag_len, checksums[2]);
        return;
    }

    if (frag0_zero)
        efs_hash_zero_fragment_len(frag_len, checksums[0]);
    else
        efs_sum(fragments[0], frag_len, checksums[0]);

    if (frag1_zero)
        efs_hash_zero_fragment_len(frag_len, checksums[1]);
    else
        efs_sum(fragments[1], frag_len, checksums[1]);

    if (frag0_zero && !frag1_zero)
        memcpy(checksums[2], checksums[1], EFS_SUM_SIZE);
    else if (frag1_zero && !frag0_zero)
        memcpy(checksums[2], checksums[0], EFS_SUM_SIZE);
    else if (frag0_zero && frag1_zero)
        efs_hash_zero_fragment_len(frag_len, checksums[2]);
    else
        efs_sum(fragments[2], frag_len, checksums[2]);
}

/* Per-owner completion tracker. Lives on the stack of put_pool_run's caller or in
 * its flush_pipe; the owner waits until every job it enqueued has completed before
 * that frame ends, so the tracker outlives all pool-thread access. This is what
 * makes the pool reentrant — concurrent writers each wait on their own tracker
 * instead of racing on one shared batch slot. */
struct put_batch {
    pthread_mutex_t mu;
    pthread_cond_t cv;
    int remaining;
    int each; /* wake the owner at every completion (a rolling flush), not only the last */
    struct efs_put_admit_cohort cohort; /* K32: one ADMIT_BATCH per group */
};

struct chunk_put_job {
    efs_ino_t ino;
    uint32_t ci;
    uint64_t deadline;
    uint64_t offset;
    const char *buf;
    uint64_t end;
    int rc;
    int deferred;
    uint64_t object_gen;
    int pressure_alloc; /* submitting pressure scope, restored after worker job */
    struct buf_credit *credit; /* K474: a write-back job's writer's reservation */
    int flush_put; /* 1: dcache_put_now(flush_buf) — W3 fsync pipeline */
    int reclaim_take; /* 1: steal ino/ci here, then PUT it (dcache reclaim) */
    int take_rc;      /* of that steal: 1 taken, 0 another took it, <0 error */
    const uint8_t *flush_buf;
    uint32_t flush_len;
    uint64_t flush_base_gen;
    uint64_t flush_seq;
    uint32_t flush_end; /* the snapshot's written end, for the landing */
    uint32_t flush_delta_off;
    uint32_t flush_delta_len;
    int flush_have_obs;
    struct efs_chunk_entry flush_obs; /* row the merge fetched (or unused) */
    struct put_batch *bp;
    int completed; /* under bp->mu; the worker's last access to the job precedes it */
    struct efs_progress *rec; /* the submitter's, NULL without a scope */
    uint64_t absolute_ms;     /* the end of the submitter's scope; 0 none */
    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
    struct efs_put_ticket ticket; /* admitted ticket of object_gen (K13) */
};

static void *chunk_put_worker(void *arg);
static int put_pool_run(struct chunk_put_job *jobs, uint32_t batch);
static int dcache_put_now(efs_ino_t ino, uint32_t ci, const uint8_t *chunk,
                          uint32_t chunk_size, uint64_t base_gen,
                          uint64_t snap_seq, uint32_t snap_end,
                          uint32_t delta_off, uint32_t delta_len,
                          const struct efs_chunk_entry *obs);

/* Dirty assembled-chunk cache. Partial writes (4k randwrite) used to GET+encode
 * +PUT a full 128 KiB chunk on every FUSE write. Hold the assembled chunk and
 * PUT once on flush / unmount. 65536 × 128 KiB ≈ 8 GiB if every slot is live;
 * buffers are allocated on first store. Collision does not evict (that
 * serialized PUTs on one mutex and tanked 4k IOPS) — the caller PUTs now. */
#define DCACHE_SLOTS  65536
#define DCACHE_SHARDS 64
/* K474: the bytes of an entry's data[] this client wrote, one bit a byte, so that no pattern of small writes ever
 * collapses the record. A flush merges them onto a fresh base. The record is charged to the pool (its hard bound) and not
 * to the dirty bytes: counted there it made reclaim start an eighth of the data earlier. */
/* The record is two maps: `own`, then `since` (K501): the own bytes written since a snapshot taken with nothing
 * outstanding. A "stored" answer keeps only those.
 * shortcut: one `since` per entry, not one per snapshot: with a second object outstanding throughout, a STALE replay
 * can lay bytes an earlier answer stored; a set per snapshot closes it (1.2). */
#define DCACHE_OWN_WORDS (EFS_CHUNK_SIZE / 64)
#define DCACHE_OWN_BYTES (2 * 8 * DCACHE_OWN_WORDS)
#define DCACHE_OWN_SINCE(own) ((own) + DCACHE_OWN_WORDS)
/* A flush, a snapshot and a replay copy the record onto their stack (none of the three is entered under another). */
_Static_assert(8 * DCACHE_OWN_WORDS <= 16 * 1024, "a larger chunk needs the record copies off the thread stacks");
struct dcache_ent {
    /* Optional D25 state; legacy entries leave this NULL. Slot lock owns it. */
    struct efs_writer_state *writer;
    efs_ino_t ino;
    uint32_t ci;
    uint8_t *data;
    uint32_t len;
    int dirty;
    int have_base; /* 1 = data[] is a complete chunk; 0 = sparse patches */
    /* K274: have_base=0 and ONE range, stored without reading the old chunk because the piece was most of it; it
     * becomes have_base=1 when the ranges cover the chunk, and the base is read when something else needs it. */
    uint8_t lazy;
    /* 1 = this slot holds a pin on its ino in g_dcache_pins (set at the
     * clean→dirty transition, cleared when the slot's data is published
     * or dropped). Guards against double-count on re-dirty. */
    int pin_held;
    /* DCACHE_OWN_BYTES from the first piece; NULL: none recorded (a whole-chunk image, or no body). */
    uint64_t *own;
    /* Committed generation the slot's dirty ranges were patched onto.
     * EFS_CHUNK_BASE_UNCOND = aligned last-writer-wins (no RMW). */
    /* K500: the row or object whose bytes the body holds besides this mount's own, 0 none. Set only where the body's
     * bytes are set; base_gen moves ahead of the body (a flush's fetch) and object_gen before the image is installed. */
    uint64_t body_gen;
    uint64_t body_base; /* the row that image was merged from: the body is current for it until the object is the row */
    uint64_t base_gen;
    /* D25: inode content epoch the slot's image was formed at (a whole-chunk
     * write, or a base fetched from a view). An UNCOND full image carries it
     * as its captured epoch, so the server refuses an image built before a
     * peer's truncate; the replay then overlays only this client's ranges. */
    uint64_t image_epoch;
    /* Object name + placement of the NEWEST-SNAPSHOT successful PUT. REPORT
     * must send these, not a GETCHUNKS-adopted stub (zero checksums + a KV
     * gen that was never written as `{ci}.{fi}.{gen}`). Two flushes of one
     * slot can be in flight (W3 pipeline / concurrent closes); each takes
     * snap_seq at its copy, and dcache_put_now records an object only if its
     * seq >= object_seq — an older image whose PUT lands last must not
     * become "the" object, or the report publishes it, the newer image's
     * STALE round reads committed==ours and drops it, and the later bytes
     * are never republished (concurrent_appends 190/200). */
    uint64_t object_gen;
    uint64_t committed_object;
    uint64_t committed_seq; /* local PUT snapshot whose REPORT was accepted */
    /* K225: nonzero while the body holds a whole write() that no accepted REPORT covers: the first snapshot sequence
     * that includes it. Until then every byte of the chunk is this client's, also after a patch. */
    uint8_t stop_told; /* K508: the stop has named this part */
    uint64_t whole_seq;
    uint64_t sent_whole; /* K225: this client's object that the next whole image rests on; 0: it goes UNCOND */
    /* K225: the oldest such image sent in a REPORT with no accepted answer since (object, snapshot, PUT sequence;
     * object 0: none). Its ticket is not settled until a replay has read its verdict; every later one rests on it. */
    uint64_t unheard, unheard_seq, unheard_put;
    uint64_t snap_seq;
    uint32_t snapshots; /* detached copies keep the order watermark alive through ACK */
    uint64_t object_seq;
    uint64_t object_span_base_gen;
    /* snap_seq of the image currently installed in e->data by a completed
     * flush (dcache_install_image). Same race as object_seq, other side:
     * close A snapshots (dirty=0), a write patches + re-dirties, close B
     * snapshots (dirty=0, its copy has the write), PUT B installs, then
     * the slower PUT A installs — with dirty==0 there is no overlay, so
     * A's image (without the write) replaces B's in e->data. The write is
     * gone from the only unpublished copy and every later PUT of the slot
     * carries the hole (concurrent_appends 196–199/200, 2-byte NUL holes
     * at the same offsets warm and cold, Sep 20). An install older than
     * img_seq is skipped. */
    uint64_t img_seq;
    efs_node_id_t object_nodes[EFS_NUM_FRAGMENTS];
    uint8_t object_cks[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
    /* Span identity of that PUT. putid is direct-mapped and can lose a
     * chunk; REPORT's fallback is this slot. delta_len 0 is a full image.
     * Leaving these unset made a collided span report as a full-chunk CAS
     * of a zero-padded buffer, which replaced the trailer and dropped the
     * other ranks' bytes (IOR-hard, first ~200 chunks). */
    uint32_t object_delta_off;
    uint32_t object_delta_len;
    uint32_t object_delta_base_n;
    uint64_t object_delta_base_seq;
    uint64_t mutation;
    struct efs_wb_cycle_state recovery;
    struct efs_wb_cycle_state pending_cycle;
    uint64_t pending_seq;
    int pending_sent;
    uint32_t recovery_cycles;
    uint8_t stalled;
    uint8_t room_noted; /* K171: this body's first acknowledged PUT has renewed the cache room queue */
    unsigned char taken_back; /* K236: a failed shared-mode write() discarded the chunk while a PUT of it ran: it goes at that PUT's end */
    uint8_t base_unread; /* K490: a flush could not read the old chunk under this body; a truncate steps past it */
    /* K485: the body does not hold every byte of this mount's image (dcache_cut_at_lost() zeroed some): never serve it
     * whole over another mount's span or cut. Cleared where a whole new or a fetched body goes in. */
    unsigned char cut;
    uint64_t given_up_seq; /* K217: object_seq of a given-up copy that goes when the last PUT of the chunk ends */
    uint64_t object_file_generation;
    uint64_t object_publish_epoch;
    uint32_t object_publish_flags;
    uint32_t object_put_fragment_len; /* ticket of object_gen (K13) */
    uint64_t object_delegation_grant;
    uint64_t object_put_seq;
    uint32_t object_put_member_mask;
    struct dcache_ent *next;
    /* W18: per-shard dirty list. on_dirty is 1 while linked. Every dirty
     * entry is on its list (dirty ⟹ on_dirty): the close path reads the
     * lists as the index of an inode's dirty chunks. A reclaim thread
     * that picked an entry sets reclaim_claimed instead of unlinking it,
     * so the other threads skip it and the index stays complete; the
     * claim clears with the next link/unlink. */
    struct dcache_ent *dirty_next;
    struct dcache_ent *dirty_prev;
    int on_dirty;
    uint8_t reclaim_claimed;
    /* 1 = present_extra on the inode counts this slot (not in the table). */
    uint8_t present_extra;
    /* K272: the bytes up to wend grew the file past the size this mount knew without an append reservation, so the
     * member does not know that size until a REPORT applies them: no reservation is sent before. */
    uint8_t unreserved;
    /* K188: end, within the chunk, of this client's own written bytes that no
     * applied REPORT has covered; 0 none. */
    uint32_t wend;
    uint32_t stored_end; /* K201: wend as the snapshot behind object_gen copied it; each PUT carries its own */
    uint64_t table_seq; /* K171: newest snapshot whose upload changed the export table; set under idx_mu */
};

/* The only reader of an own record's words: the next run of set bytes in [from, end), 0 when there is none. */
static int dcache_run(const uint64_t *own, uint32_t end, uint32_t from, uint32_t *off, uint32_t *n)
{
    if (!own || from >= end)
        return 0;
    uint32_t w = from >> 6;
    uint64_t bits = own[w] & (~0ull << (from & 63));
    while (!bits) {
        if ((++w << 6) >= end)
            return 0;
        bits = own[w];
    }
    uint32_t a = (w << 6) + (uint32_t)__builtin_ctzll(bits);
    if (a >= end)
        return 0;
    bits = ~own[w] & (~0ull << (a & 63));
    while (!bits && (++w << 6) < end)
        bits = ~own[w];
    uint32_t b = bits ? (w << 6) + (uint32_t)__builtin_ctzll(bits) : end;
    *off = a;
    *n = (b < end ? b : end) - a;
    return 1;
}

static void dcache_own_mark(uint64_t *own, uint32_t off, uint32_t len, int set)
{
    for (uint32_t a = off, end = off + len; a < end; ) {
        uint32_t k = 64 - (a & 63);
        if (k > end - a)
            k = end - a;
        uint64_t m = (k == 64 ? ~0ull : (1ull << k) - 1) << (a & 63);
        if (set)
            own[a >> 6] |= m;
        else
            own[a >> 6] &= ~m;
        a += k;
    }
}

/* 1: exactly one run below `end`. */
static int dcache_one_run(const uint64_t *own, uint32_t end, uint32_t *off, uint32_t *n)
{
    uint32_t o, m;
    return dcache_run(own, end, 0, off, n) && !dcache_run(own, end, *off + *n, &o, &m);
}

/* Lay this client's bytes of src over dst. */
static void dcache_overlay_own(uint8_t *dst, const uint8_t *src, const uint64_t *own, uint32_t len)
{
    uint32_t off, n;
    for (uint32_t pos = 0; dcache_run(own, len, pos, &off, &n); pos = off + n)
        memcpy(dst + off, src + off, n);
}

_Static_assert(sizeof(struct dcache_ent) <= EFS_DCACHE_ENTRY_BUDGET,
               "update request metadata reservation for enlarged dcache entries");

static uint32_t dcache_slot(efs_ino_t ino, uint32_t ci);
static pthread_mutex_t *dcache_mu(uint32_t slot);
static struct dcache_ent *dcache_find(uint32_t s, efs_ino_t ino, uint32_t ci);
static struct dcache_ent *dcache_find_meta(uint32_t s, efs_ino_t ino, uint32_t ci);

/* Snapshot sequence: ONE monotonic counter for the whole dcache, not a
 * per-entry one. snap_seq / object_seq / img_seq and the putid seq are all
 * compared per (ino,ci), but the slot for an (ino,ci) is dropped and
 * recreated (adopt shrink, truncate, reclaim) while PUTs of the old
 * incarnation are still in flight or already recorded in putid. A per-entry
 * counter restarted at 1 in the new incarnation, so putid_note saw
 * seq 1 < 58 and SKIPPED every PUT of the new slot for the next 57
 * closes: the REPORT kept publishing the old incarnation's last object and
 * the file's tail was never on the server (concurrent_appends cold read:
 * 8/40 files NUL tail, warm read fine, Sep 20). */
static uint64_t g_dcache_seq;

uint64_t efs_client_seq_next(void)
{
    return __atomic_add_fetch(&g_dcache_seq, 1, __ATOMIC_RELAXED);
}

/* K501: nothing of an earlier snapshot is still to be answered, so `since` begins at the next one. */
static void dcache_since_reset(struct dcache_ent *e)
{
    if (e->own && !e->unheard && !e->snapshots && e->object_gen == e->committed_object)
        memset(DCACHE_OWN_SINCE(e->own), 0, 8 * DCACHE_OWN_WORDS);
}

static uint64_t dcache_seq_next(struct dcache_ent *e)
{
    uint64_t s = efs_client_seq_next();

    dcache_since_reset(e);
    e->snap_seq = s;
    return s;
}

static uint64_t dcache_seq_now(void)
{
    return __atomic_load_n(&g_dcache_seq, __ATOMIC_RELAXED);
}

/* EFS_DCACHE_TRACE=1: one stderr line per slot state transition (snapshot,
 * PUT record, replay, install, take). Off by default. */
static int dcache_trace_on(void)
{
    static int on_s = -1; /* any thread may be first: atomic, local copy (TSan) */
    int on = __atomic_load_n(&on_s, __ATOMIC_ACQUIRE);
    if (on < 0) {
        on = getenv("EFS_DCACHE_TRACE") != NULL;
        __atomic_store_n(&on_s, on, __ATOMIC_RELEASE);
    }
    return on;
}

int efs_dcache_trace_on(void)
{
    return dcache_trace_on();
}

static void dcache_trace_ranges(const struct dcache_ent *e, char *buf, size_t n)
{
    size_t k = 0;

    buf[0] = 0;
    uint32_t off, len;
    for (uint32_t pos = 0; k + 24 < n && dcache_run(e->own, e->len, pos, &off, &len); pos = off + len)
        k += (size_t)snprintf(buf + k, n - k, "%s[%u,%u)", pos ? "," : "", off, off + len);
}

#define DTRACE(e, fmt, ...)                                                    \
    do {                                                                       \
        if (dcache_trace_on() && (e)) {                                        \
            char rb_[256];                                                     \
            dcache_trace_ranges((e), rb_, sizeof(rb_));                        \
            fprintf(stderr,                                                    \
                    "dcache ino=%llu ci=%u " fmt                               \
                    " | dirty=%d hb=%d bg=%llx obj=%llx oseq=%llu sseq=%llu"  \
                    " r=%s\n",                                                 \
                    (unsigned long long)(e)->ino, (e)->ci, ##__VA_ARGS__,      \
                    (e)->dirty, (e)->have_base,                                \
                    (unsigned long long)(e)->base_gen,                         \
                    (unsigned long long)(e)->object_gen,                       \
                    (unsigned long long)(e)->object_seq,                       \
                    (unsigned long long)(e)->snap_seq, rb_);                   \
        }                                                                      \
    } while (0)

/* Per-ino count of dcache slots holding unreported data — the "unreported
 * data" eviction pin (client-cache design Part A, pin rule 1's dcache
 * half). A slot pins from its clean→dirty transition until its PUT lands
 * (dcache_put_now then marks the ino dirty, so the dirty-set pin takes
 * over until the REPORT) or the slot is dropped. Without this, a same-size
 * overwrite (dirty dcache data, ino NOT in the dirty set) left the staged
 * row evictable: the row's loss then lost the flush's set_chunk/size
 * update and mis-truncated efs_dcache_flush_ino to ci=0.
 * Open-addressing, power-of-two, 0 = empty, backward-shift delete.
 * ALL table accesses hold g_dcache_pin_mu; add/release are called with
 * the slot's dcache_mu already held (lock order: dcache_mu → pin_mu;
 * nothing takes them in reverse). */
static uint64_t *g_dcache_pin_keys;   /* ino */
static uint32_t *g_dcache_pin_counts; /* live slots */
static uint64_t g_dcache_pin_mask;
static uint64_t g_dcache_pin_count;
static pthread_mutex_t g_dcache_pin_mu = PTHREAD_MUTEX_INITIALIZER;

static int dcache_pin_ensure(uint64_t need)
{
    if (g_dcache_pin_keys && need * 2 <= g_dcache_pin_mask + 1)
        return 0;
    uint64_t old_mask = g_dcache_pin_mask;
    uint64_t *old_keys = g_dcache_pin_keys;
    uint32_t *old_counts = g_dcache_pin_counts;
    uint64_t cap = g_dcache_pin_mask ? g_dcache_pin_mask + 1 : 1024;
    while (cap < need * 4)
        cap *= 2;
    uint64_t *nk = calloc(cap, sizeof(*nk));
    uint32_t *nc = calloc(cap, sizeof(*nc));
    if (!nk || !nc) {
        free(nk);
        free(nc);
        return -1;
    }
    g_dcache_pin_keys = nk;
    g_dcache_pin_counts = nc;
    g_dcache_pin_mask = cap - 1;
    if (old_keys) {
        for (uint64_t i = 0; i <= old_mask; i++) {
            uint64_t k = old_keys[i];
            if (!k)
                continue;
            uint64_t j = k & g_dcache_pin_mask;
            while (g_dcache_pin_keys[j])
                j = (j + 1) & g_dcache_pin_mask;
            g_dcache_pin_keys[j] = k;
            g_dcache_pin_counts[j] = old_counts[i];
        }
        free(old_keys);
        free(old_counts);
    }
    return 0;
}

/* Caller holds the slot's dcache_mu; takes pin_mu internally. Best-effort:
 * a failed grow drops the pin (the row may then be evicted under a dirty
 * dcache slot — a bounded-cache miss, never corruption of data already on
 * the servers). */
static void dcache_pin_add(struct dcache_ent *e)
{
    if (e->pin_held || !e->ino)
        return;
    pthread_mutex_lock(&g_dcache_pin_mu);
    if (dcache_pin_ensure(g_dcache_pin_count + 1) == 0) {
        uint64_t i = (uint64_t)e->ino & g_dcache_pin_mask;
        while (g_dcache_pin_keys[i] && g_dcache_pin_keys[i] != (uint64_t)e->ino)
            i = (i + 1) & g_dcache_pin_mask;
        if (!g_dcache_pin_keys[i]) {
            g_dcache_pin_keys[i] = (uint64_t)e->ino;
            g_dcache_pin_count++;
        }
        g_dcache_pin_counts[i]++;
        e->pin_held = 1;
    }
    pthread_mutex_unlock(&g_dcache_pin_mu);
}

/* Caller holds the slot's dcache_mu; takes pin_mu internally. */
static void dcache_pin_release(struct dcache_ent *e)
{
    if (!e->pin_held || e->stalled || e->snapshots)
        return;
    e->pin_held = 0;
    pthread_mutex_lock(&g_dcache_pin_mu);
    if (!g_dcache_pin_keys)
        goto out;
    uint64_t i = (uint64_t)e->ino & g_dcache_pin_mask;
    for (uint64_t n = 0; n <= g_dcache_pin_mask; n++) {
        uint64_t k = g_dcache_pin_keys[i];
        if (!k)
            goto out;
        if (k != (uint64_t)e->ino) {
            i = (i + 1) & g_dcache_pin_mask;
            continue;
        }
        if (--g_dcache_pin_counts[i] == 0) {
            /* Backward-shift delete: clear slot i, then rehome any key in
             * the following run whose ideal slot is not in (i, j]. */
            g_dcache_pin_keys[i] = 0;
            g_dcache_pin_count--;
            uint64_t j = (i + 1) & g_dcache_pin_mask;
            while (g_dcache_pin_keys[j]) {
                uint64_t h = g_dcache_pin_keys[j] & g_dcache_pin_mask;
                /* h is in the cyclic interval (i, j] iff moving j's key
                 * into i would cross its home — then it must stay. */
                int in_gap = (i < j) ? (h > i && h <= j)
                                     : (h > i || h <= j);
                if (!in_gap) {
                    g_dcache_pin_keys[i] = g_dcache_pin_keys[j];
                    g_dcache_pin_counts[i] = g_dcache_pin_counts[j];
                    g_dcache_pin_keys[j] = 0;
                    i = j;
                }
                j = (j + 1) & g_dcache_pin_mask;
            }
        }
        goto out;
    }
out:
    pthread_mutex_unlock(&g_dcache_pin_mu);
    /* Bodyless committed entries can now release their metadata charge. */
    efs_buf_pressure_progress();
}

/* Caller holds the cache mutex. A newer ACK may already have freed its body,
 * but its sequence cannot be evicted while an older copy can still land.
 * 1: that was the last copy and the entry still names the given-up object: the caller runs dcache_given_up_drop, which
 * looks for newer bytes, once it holds no cache lock. 2 (K236): the last copy of a chunk taken back: the caller runs
 * shared_take_back_chunk instead. */
static int dcache_snapshot_done_locked(struct dcache_ent *e)
{
    if (!e || !e->snapshots)
        return 0;
    --e->snapshots;
    if (!e->dirty && e->object_gen &&
        e->committed_object == e->object_gen &&
        e->committed_seq == e->object_seq)
        dcache_pin_release(e);
    if (e->snapshots)
        return 0;
    if (e->taken_back) { /* K236: whatever the PUT did, nothing of the chunk is published; the mark goes with the entry */
        e->given_up_seq = 0;
        return 2;
    }
    uint64_t seq = e->given_up_seq;
    e->given_up_seq = 0;
    return seq && seq == e->object_seq && e->object_gen;
}

static void dcache_snapshot_done(efs_ino_t ino, uint32_t ci)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    int drop = dcache_snapshot_done_locked(e);
    uint64_t gen = drop ? e->object_gen : 0, seq = drop ? e->object_seq : 0;
    pthread_mutex_unlock(dcache_mu(s));
    if (drop == 2)
        (void)shared_take_back_chunk(ino, ci);
    else if (drop)
        dcache_given_up_drop(ino, ci, gen, seq);
}

/* May be called with the export/table lock held (the report path already
 * follows table -> cache). No I/O and no cache mutex held by the caller. */
static int dcache_snapshot_superseded(efs_ino_t ino, uint32_t ci, uint64_t seq)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    int newer = seq && e && e->snap_seq > seq;
    pthread_mutex_unlock(dcache_mu(s));
    return newer;
}

/* K171 rule B: the table is changed under idx_mu and the object recorded later under the slot's mutex, so an older
 * owned copy that asked the record alone could replace a newer object in the table between the two. Both callers hold
 * idx_mu (table -> cache). */
static void dcache_table_stamp(efs_ino_t ino, uint32_t ci, uint64_t seq)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    if (e && seq > e->table_seq)
        e->table_seq = seq;
    pthread_mutex_unlock(dcache_mu(s));
}

/* The newest snapshot of (ino, ci) in the export table or recorded; 0 none. */
static uint64_t dcache_newest_stored(efs_ino_t ino, uint32_t ci)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    uint64_t q = !e ? 0 : e->table_seq > e->object_seq ? e->table_seq : e->object_seq;
    pthread_mutex_unlock(dcache_mu(s));
    return q;
}

/* A completed newer publication covers this older copy's accepted bytes.
 * Merely having a newer dirty snapshot is insufficient to suppress an error. */
static int dcache_snapshot_committed_after(efs_ino_t ino, uint32_t ci, uint64_t seq)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    int committed = seq && e && e->committed_object && e->committed_seq > seq;
    pthread_mutex_unlock(dcache_mu(s));
    return committed;
}

/* Evictor query: 1 if any dcache slot pins this ino. */
int efs_dcache_ino_pinned(efs_ino_t ino)
{
    if (!ino)
        return 0;
    pthread_mutex_lock(&g_dcache_pin_mu);
    int pinned = 0;
    if (g_dcache_pin_keys) {
        uint64_t i = (uint64_t)ino & g_dcache_pin_mask;
        for (uint64_t n = 0; n <= g_dcache_pin_mask; n++) {
            uint64_t k = g_dcache_pin_keys[i];
            if (!k)
                break;
            if (k == (uint64_t)ino) {
                pinned = g_dcache_pin_counts[i] > 0;
                break;
            }
            i = (i + 1) & g_dcache_pin_mask;
        }
    }
    pthread_mutex_unlock(&g_dcache_pin_mu);
    return pinned;
}
static struct {
    pthread_mutex_t shard[DCACHE_SHARDS];
    /* Serializes the network base-read + PUT phase of a flush per shard.
     * dcache_mu is dropped before that I/O (to avoid holding it over the
     * network), so two concurrent flushes of the same chunk could otherwise
     * both read a stale pre-PUT base and the last PUT would wipe the other's
     * just-written ranges (concurrent-append data loss). */
    pthread_mutex_t shard_io[DCACHE_SHARDS];
    struct dcache_ent e[DCACHE_SLOTS];
    struct dcache_ent *dirty_head[DCACHE_SHARDS];
    /* Conservative slot indexes, owned by the slot's shard lock. Set before
     * dirty/PUT publication or chain insertion; clear only after revalidation.
     * Stale bits are harmless. No allocation or entry pointers escape locks. */
    uint64_t pressure_slots[DCACHE_SHARDS][DCACHE_SLOTS / DCACHE_SHARDS / 64];
    uint64_t chain_slots[DCACHE_SHARDS][DCACHE_SLOTS / DCACHE_SHARDS / 64];
    int inited;
    uint64_t dirty_bytes;
} g_dcache;
static pthread_once_t g_dcache_once = PTHREAD_ONCE_INIT;

static void dcache_note_dirty_bytes(int64_t delta)
{
    if (delta > 0)
        __atomic_add_fetch(&g_dcache.dirty_bytes, (uint64_t)delta,
                           __ATOMIC_RELAXED);
    else if (delta < 0) {
        uint64_t sub = (uint64_t)(-delta);
        uint64_t cur = __atomic_load_n(&g_dcache.dirty_bytes, __ATOMIC_RELAXED);
        while (cur) {
            uint64_t next = cur > sub ? cur - sub : 0;
            if (__atomic_compare_exchange_n(&g_dcache.dirty_bytes, &cur, next,
                                            0, __ATOMIC_RELAXED,
                                            __ATOMIC_RELAXED))
                break;
        }
    }
}

/* A record is charged to the pool while it exists, and counted with the dirty bytes while its entry is on a dirty
 * list (dcache_dirty_link/unlink). It is allocated outside the slot mutex; give and drop are under it. */
/* len: the entry's. The record has one bit per byte of an EFS_CHUNK_SIZE chunk, so a longer entry gets none: its
 * write is refused before anything changes, never marked past the record. */
static uint64_t *dcache_own_new(uint32_t len)
{
    if (len > EFS_CHUNK_SIZE) {
        static int said;
        if (!__atomic_exchange_n(&said, 1, __ATOMIC_RELAXED))
            fprintf(stderr, "dcache-record refused len=%u max=%u\n", len, (unsigned)EFS_CHUNK_SIZE);
        return NULL;
    }
    return efs_buf_record_alloc(DCACHE_OWN_BYTES);
}

static void dcache_own_unused(uint64_t **own)
{
    if (*own)
        efs_buf_record_free(*own, DCACHE_OWN_BYTES);
}

static void dcache_own_drop(struct dcache_ent *e)
{
    if (!e->own)
        return;
    efs_buf_record_free(e->own, DCACHE_OWN_BYTES);
    e->own = NULL;
}

static void dcache_own_give(struct dcache_ent *e, uint64_t **spare)
{
    if (e->own || !*spare)
        return;
    e->own = *spare;
    *spare = NULL;
}



static void dcache_init(void)
{
    if (efs_sparse_metadata_pages(&g_dcache, sizeof(g_dcache)) != 0)
        fprintf(stderr, "client: sparse metadata small-page hint unavailable errno=%d\n", errno);
    for (int i = 0; i < DCACHE_SHARDS; i++) {
        pthread_mutex_init(&g_dcache.shard[i], NULL);
        pthread_mutex_init(&g_dcache.shard_io[i], NULL);
    }
    __atomic_store_n(&g_dcache.inited, 1, __ATOMIC_RELEASE);
}

static void dcache_ensure(void)
{
    if (__atomic_load_n(&g_dcache.inited, __ATOMIC_ACQUIRE))
        return;
    pthread_once(&g_dcache_once, dcache_init);
}

void efs_dcache_init(void)
{
    dcache_ensure();
}

static uint32_t dcache_slot(efs_ino_t ino, uint32_t ci)
{
    /* Low inode bits name a metadata shard. Masking a product preserved
     * those bits: files allocated 4096 apart used only 16 cache buckets
     * and the same I/O mutex for each chunk index, across network I/O.
     * Mix the allocation counter before selecting either bucket or lock. */
    uint64_t key = (uint64_t)ino ^ ((uint64_t)ci * UINT64_C(0xBF58476D1CE4E5B9));
    return efs_ino_lock_slot(key, DCACHE_SLOTS);
}

static pthread_mutex_t *dcache_mu(uint32_t slot)
{
    dcache_ensure();
    return &g_dcache.shard[slot & (DCACHE_SHARDS - 1)];
}

static pthread_mutex_t *dcache_io_mu(uint32_t slot)
{
    dcache_ensure();
    return &g_dcache.shard_io[slot & (DCACHE_SHARDS - 1)];
}

/* Caller holds the slot shard. Each shard owns independent bitmap words. */
static void dcache_index_set(uint64_t index[DCACHE_SHARDS][DCACHE_SLOTS / DCACHE_SHARDS / 64],
                             uint32_t slot)
{
    uint32_t bit = slot / DCACHE_SHARDS;
    index[slot % DCACHE_SHARDS][bit / 64] |= UINT64_C(1) << (bit % 64);
}

/* Caller holds the shard mutex for `slot`. */
static void dcache_dirty_link(struct dcache_ent *e, uint32_t slot)
{
    uint32_t sh;

    if (!e || e->on_dirty)
        return;
    sh = slot & (DCACHE_SHARDS - 1);
    e->dirty_prev = NULL;
    e->dirty_next = g_dcache.dirty_head[sh];
    if (e->dirty_next)
        e->dirty_next->dirty_prev = e;
    g_dcache.dirty_head[sh] = e;
    e->on_dirty = 1;
    e->reclaim_claimed = 0;
}

static void dcache_dirty_unlink(struct dcache_ent *e, uint32_t slot)
{
    uint32_t sh;

    if (!e || !e->on_dirty)
        return;
    sh = slot & (DCACHE_SHARDS - 1);
    if (e->dirty_prev)
        e->dirty_prev->dirty_next = e->dirty_next;
    else
        g_dcache.dirty_head[sh] = e->dirty_next;
    if (e->dirty_next)
        e->dirty_next->dirty_prev = e->dirty_prev;
    e->dirty_next = NULL;
    e->dirty_prev = NULL;
    e->on_dirty = 0;
    e->reclaim_claimed = 0;
}

static void dcache_set_dirty(struct dcache_ent *e, uint32_t slot)
{
    dcache_index_set(g_dcache.pressure_slots, slot);
    e->dirty = 1;
    e->base_unread = 0; /* K490: only the flush that last failed says */
    dcache_dirty_link(e, slot);
}

/* snap_seq: the slot's dcache_ent.snap_seq taken when `chunk` was copied
 * out (0 = not a dcache snapshot; always recorded).
 * delta_len > 0 publishes [delta_off, +len) as an immutable span. The
 * object itself is a full chunk image (fragment files are the export
 * size); readers copy only that range. The base mapping is not
 * replaced. delta_len == 0 is the full-chunk CAS object. */
/* obs: the chunk row the image was merged from (fetch_published_chunk_obs),
 * or NULL when the image was not merged (fresh chunk, full overwrite, a
 * span). A fold names obs's list; reading the table here instead named
 * whatever a neighbour's GETCHUNKS window installed since the fetch. */
static int chunk_obs_has_live_spans(const struct efs_chunk_entry *obs)
{
    if (!obs)
        return 0;
    if (obs->ndelta > EFS_CHUNK_DELTA_MAX)
        return 1;
    for (uint32_t i = 0; i < obs->ndelta; ++i)
        if (obs->deltas[i].len)
            return 1;
    return 0;
}

/* D25: a logical truncate keeps the row and its generation but masks its
 * bytes. A view that masks any part means "the committed object is ours"
 * no longer implies "our buffer is the current image". */
static int chunk_obs_masked(const struct efs_chunk_entry *obs)
{
    const struct efs_fence_view *v;
    if (!obs || !obs->read_view.count)
        return 0;
    v = &obs->read_view;
    if (obs->generation && v->parts[0].len < v->chunk_size)
        return 1;
    for (uint32_t i = 0; i < obs->ndelta && i + 1 < v->count; ++i)
        if (v->parts[i + 1].len < obs->deltas[i].len)
            return 1;
    return 0;
}

/* K171/D64: a PUT of this entry's body was acknowledged. 1 for the body's first,
 * which is progress toward cache room; a re-upload after a failed REPORT is not.
 * Slot lock held. */
static int dcache_body_first_put(struct dcache_ent *e)
{
    int first = !e->room_noted;
    e->room_noted = 1;
    return first;
}

static int dcache_put_now_budgeted(efs_ino_t ino, uint32_t ci, const uint8_t *chunk,
                          uint32_t chunk_size, uint64_t base_gen,
                          uint64_t snap_seq, uint32_t snap_end,
                          uint32_t delta_off, uint32_t delta_len,
                          const struct efs_chunk_entry *obs)
{
    uint32_t stripe = chunk_size;
    uint32_t frag_len;
    uint8_t *parity;
    /* The span is a distinct generation of a full chunk image. Fragment
     * files are the export size (O_DIRECT). Readers copy only
     * [delta_off, delta_len); the rest of this object is not the base. */
    int span = delta_len > 0 && (uint64_t)delta_off + delta_len <= chunk_size &&
               delta_len < chunk_size;
    /* CAS expected stays on e->base_gen; this is the object write only. */
    frag_len = stripe / 2;
    int alloc_rc;
    parity = efs_buf_alloc_result(frag_len, &alloc_rc);
    if (!parity)
        return alloc_rc;

    uint8_t *frags[EFS_NUM_FRAGMENTS];
    frags[0] = (uint8_t *)(uintptr_t)chunk;
    frags[1] = (uint8_t *)(uintptr_t)(chunk + frag_len);
    frags[2] = parity;
    efs_encode_chunk(chunk, chunk_size, stripe, frags);

    const uint8_t *cfrags[EFS_NUM_FRAGMENTS] = {frags[0], frags[1], frags[2]};
    uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];
    int from_zero = efs_bytes_are_zero(chunk, chunk_size);
    hash_write_fragments(cfrags, frag_len, stripe, from_zero, 0, 0,
                         stripe, checksums);

    efs_node_id_t nodes[EFS_NUM_FRAGMENTS];
    efs_place_fragments(g_client.nodes, g_client.node_count, ino, ci, nodes);
    struct efs_put_ticket ticket;
#if EFS_FAULTS
    /* K250: a slot PUT held before any fragment is stored (U1 phase "slot-put-pre"); released with L it is refused, storing nothing. */
    if (t_slot_put && u1_fault_hold("slot-put-pre", ino, ci) == EFS_ERR_IO) {
        efs_buf_free(parity, frag_len);
        return EFS_ERR_IO;
    }
#endif
    efs_put_snap_order = snap_seq; /* K122: the order of these bytes, for the apply's same-session guard */
    int rc = efs_client_put_fragments_parallel(ino, ci, nodes, cfrags, frag_len,
                                               checksums, span ? delta_off : 0,
                                               span ? delta_len : 0, &ticket);
    efs_buf_free(parity, frag_len);
    if (rc != EFS_OK)
        return rc;
#if EFS_FAULTS
    /* K249 mounted case: the slot flush's upload, its fragments stored, held; released with L, its reply is lost. */
    if (t_slot_put && u1_fault_hold("slot-put", ino, ci) == EFS_ERR_IO) {
        efs_client_put_release(ticket.id.seq, 0);
        return EFS_ERR_IO;
    }
    /* test-only (K236): any upload of the chunk, its fragments stored; released with L, it fails. */
    if (u1_fault_hold("put", ino, ci) == EFS_ERR_IO) {
        efs_client_put_release(ticket.id.seq, 0);
        return EFS_ERR_IO;
    }
#endif
    uint64_t object_gen = ticket.object;

    /* The servers now hold newer data than any cached copy. A have_base=0
     * flush reads the OLD published chunk as its merge base, which populates
     * the rdcache with stale bytes; without invalidating, a later read serves
     * that stale rdcache entry and loses the just-written update. */
    efs_rdcache_invalidate(ino, ci);

    int grow = 0;
    if (!export_chunk_exists(ino, ci, &grow)) {
        int room = efs_client_ensure_meta_room(0, 1);
        if (room != EFS_OK) {
            efs_client_put_release(ticket.id.seq, 0);
            return room;
        }
        pthread_mutex_lock(&g_client.idx_mu); /* K224: the test reads the chunk count, capacity and index of the table */
        grow = efs_export_needs_chunk_grow(&g_client.export);
        pthread_mutex_unlock(&g_client.idx_mu);
    }
    if (grow)
        export_reserve_chunks_locked(4096);
    uint32_t obs_n = 0;
    uint64_t obs_seq = 0;
    /* D25: an UNCOND whole image without a fetched view is tagged with the
     * epoch its slot image was formed at (see dcache_ent.image_epoch). */
    struct efs_chunk_entry tagobs;
    const struct efs_chunk_entry *tag = obs;
    if (!obs && !span && base_gen == EFS_CHUNK_BASE_UNCOND) {
        uint32_t ts = dcache_slot(ino, ci);
        struct dcache_ent *te;
        memset(&tagobs, 0, sizeof(tagobs));
        tagobs.read_view.count = 1;
        pthread_mutex_lock(dcache_mu(ts));
        te = dcache_find_meta(ts, ino, ci);
        tagobs.read_view.fence_epoch = te ? te->image_epoch : efs_client_epoch_get(ino);
        pthread_mutex_unlock(dcache_mu(ts));
        tag = &tagobs;
    }
    {
        struct efs_chunk_entry ce;
        uint64_t obj = object_gen;
        int have = export_chunk_copy(ino, ci, &ce) == 0;

        if (have) {
            obs_n = ce.ndelta;
            obs_seq = ce.delta_seq;
        }
        if (!span) {
            if (obs) {
                obs_n = obs->ndelta;
                obs_seq = obs->delta_seq;
            } else if (base_gen != EFS_CHUNK_BASE_UNCOND) {
                /* W38: a metadata-only observation is not proof that
                 * this body contains those spans. Name the empty list;
                 * a live server list STALEs and replay fetches its bytes.
                 * A true whole-chunk overwrite owns every byte and may
                 * intentionally replace the current list without merging. */
                obs_n = 0;
                obs_seq = 0;
            }
        }
        /* K171 rule B: a close()'s own copy is not overtaken by a later take, or a rewriter keeps every one out.
         * K531: nor is a full image once its ticket stream is at the flush's places: with nothing recorded the stream
         * stays behind the last recorded one and admits nothing again. A span keeps today's rule, and so does a chunk
         * a failed shared write() took back (D128): its record would mark the chunk for a REPORT again. */
        int owned = put_win_is_owned(ino, ci, snap_seq) || (!span && !efs_dcache_taken_back_pending(ino, ci, ci + 1) &&
                                                            efs_client_put_stream_crowded(ino, ci));
        efs_client_lock_dir(ino);
        pthread_mutex_lock(&g_client.idx_mu);
        if (owned ? dcache_newest_stored(ino, ci) > snap_seq : dcache_snapshot_superseded(ino, ci, snap_seq)) {
            pthread_mutex_unlock(&g_client.idx_mu);
            efs_client_unlock_dir(ino);
            efs_client_put_release(ticket.id.seq, 0);
            return EFS_OK; /* newer retained owner carries these bytes */
        }
        if (span) {
            struct efs_chunk_delta d;
            efs_node_id_t znodes[EFS_NUM_FRAGMENTS];
            uint8_t zck[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE];

            /* A span must not replace the base image. The first span
             * on an empty chunk plants a generation-0 row to hang off. */
            if (!have) {
                memset(znodes, 0, sizeof(znodes));
                memset(zck, 0, sizeof(zck));
                efs_client_set_chunk(&g_client.export, ino, ci, znodes, zck);
                (void)efs_export_set_chunk_gen(&g_client.export, ino, ci, 0);
            }
            memset(&d, 0, sizeof(d));
            d.off = delta_off;
            d.len = delta_len;
            d.generation = obj;
            d.seq = obs_seq + 1;
            memcpy(d.nodes, nodes, sizeof(d.nodes));
            memcpy(d.checksums, checksums, sizeof(d.checksums));
            if (efs_export_add_chunk_delta(&g_client.export, ino, ci, &d) !=
                EFS_OK) {
                /* Chain growth can race the span decision. Without a
                 * byte-backed observation, converting this object to a
                 * full image could tombstone bytes it never loaded. Keep
                 * the old table/PUT identity and let the caller retain
                 * its dirty body for a fresh merge on retry. */
                pthread_mutex_unlock(&g_client.idx_mu);
                efs_client_unlock_dir(ino);
                efs_client_put_release(ticket.id.seq, 0);
                if (!obs)
                    return EFS_ERR_STALE;
                /* K13: the admitted ticket names this object as a span.
                 * The byte-backed observation lets the same body publish as
                 * a full image, but only under its own full-image ticket. */
                return dcache_put_now_budgeted(ino, ci, chunk, chunk_size, base_gen,
                                               snap_seq, snap_end, 0, 0, obs);
            }
        } else {
            efs_client_set_chunk(&g_client.export, ino, ci, nodes, checksums);
            /* Table gen is the object name (candidate), not the CAS base.
             * GET reads this; report still uses dcache.base_gen.
             * set_chunk_gen drops the span list this image folds. */
            (void)efs_export_set_chunk_gen(
                &g_client.export, ino, ci,
                object_gen);
        }
        dcache_table_stamp(ino, ci, snap_seq);
        pthread_mutex_unlock(&g_client.idx_mu);
        efs_client_unlock_dir(ino);
        putid_note(ino, ci, obj, snap_seq, nodes, checksums,
                   span ? delta_off : 0, span ? delta_len : 0, obs_n, obs_seq, tag, base_gen,
                   &ticket);
    }
    {
        uint64_t obj = object_gen, superseded = 0;
        int first = 0;
        uint32_t sl = dcache_slot(ino, ci);
        struct dcache_ent *de;
        pthread_mutex_lock(dcache_mu(sl));
        de = dcache_find_meta(sl, ino, ci);
        if (de && (!snap_seq || snap_seq >= de->object_seq)) {
            dcache_index_set(g_dcache.pressure_slots, sl);
            first = dcache_body_first_put(de);
            if (de->object_gen != obj) superseded = de->object_gen;
            de->object_gen = obj;
            de->object_seq = snap_seq;
            de->stored_end = snap_end;
            unit_wake(); /* K237: a held unit may be whole now */
            de->object_span_base_gen = base_gen;
            memcpy(de->object_nodes, nodes, sizeof(de->object_nodes));
            memcpy(de->object_cks, checksums, sizeof(de->object_cks));
            de->object_delta_off = span ? delta_off : 0;
            de->object_delta_len = span ? delta_len : 0;
            de->object_delta_base_n = obs_n;
            de->object_delta_base_seq = obs_seq;
            de->object_file_generation = ticket.inode_gen;
            de->object_delegation_grant = ticket.delegation_grant;
            de->object_put_seq = ticket.id.seq;
            de->object_put_fragment_len = ticket.fragment_len;
            de->object_put_member_mask = ticket.member_mask;
            de->object_publish_epoch = tag ? tag->read_view.fence_epoch : 0;
            de->object_publish_flags = EFS_CHUNK_REC_F_FRESH_OBJECT |
                (tag && tag->read_view.count ? EFS_CHUNK_REC_F_CAPTURED_EPOCH : 0);
            DTRACE(de, "put-record obj=%llx seq=%llu",
                   (unsigned long long)obj, (unsigned long long)snap_seq);
        } else {
            DTRACE(de, "put-SKIP-old obj=%llx seq=%llu",
                   (unsigned long long)obj, (unsigned long long)snap_seq);
        }
        pthread_mutex_unlock(dcache_mu(sl));
        if (first)
            efs_buf_pressure_renew(); /* K171/D64: this body's bytes reached the members */
        efs_client_put_done(ino, ci, superseded);
    }
    efs_client_put_release(ticket.id.seq, 1);
    efs_client_mark_chunk_dirty(ino, ci);
    report_landed_note(ino);
    /* Mark the ino too so the next report carries its size/mtime irec. The
     * append path reflects the reserved size before the patch, so
     * dcache_note_size sees no growth and skips its mark — and the
     * server-side append barrier releases only when a REPORT grows the
     * table size past the reservation, i.e. only after this PUT landed. */
    efs_client_mark_ino_dirty(ino);
    return EFS_OK;
}

static int dcache_put_now(efs_ino_t ino, uint32_t ci, const uint8_t *chunk,
                          uint32_t chunk_size, uint64_t base_gen,
                          uint64_t snap_seq, uint32_t snap_end,
                          uint32_t delta_off, uint32_t delta_len,
                          const struct efs_chunk_entry *obs)
{
    int rc;
    efs_buf_drain_enter();
    rc = dcache_put_now_budgeted(ino, ci, chunk, chunk_size, base_gen,
                                  snap_seq, snap_end, delta_off, delta_len, obs);
    efs_buf_drain_leave();
    if (rc == EFS_OK) /* K249: its record, if it made one, is marked (7031): a stored chunk's wait ends here */
        put_win_marked(ino, ci, snap_seq);
    return rc;
}

static struct dcache_ent *dcache_find(uint32_t s, efs_ino_t ino, uint32_t ci)
{
    for (struct dcache_ent *e = &g_dcache.e[s]; e; e = e->next) {
        if (e->data && e->ino == ino && e->ci == ci)
            return e;
    }
    return NULL;
}

/* A chained node whose chunk was reclaimed (ino and body cleared by the
 * reclaim flush, dcache_flush_slot_inner) stays linked; until Sep 30 2026
 * nothing reused or unlinked it, so every reclaimed chunk left a dead node
 * behind and dcache_find walked all of them for the rest of the mount
 * (efs_dcache_yield_extra — one find — was 6.6 % of a 62 min ecopy
 * profile, dcache_steal_dirty 36.9 % of its last slice). Return such a
 * node reset to the calloc state with its chain link kept, or NULL. A
 * body-less node may also be reused after its own snapshot's REPORT has
 * committed; pending publication identities are never reused. Caller holds
 * the slot's dcache_mu; unlocked work re-finds by identity and sequence. */
static int dcache_metadata_idle(const struct dcache_ent *e)
{
    return !efs_writer_state_owned(e->writer) && !e->stalled && !e->snapshots && !e->dirty && !e->data && !e->pin_held && !e->on_dirty &&
            !e->reclaim_claimed && !e->present_extra && (!e->ino || !e->object_gen ||
             (e->committed_object == e->object_gen &&
              e->committed_seq == e->object_seq));
}

static struct dcache_ent *dcache_chain_reuse(uint32_t s)
{
    for (struct dcache_ent *e = g_dcache.e[s].next; e; e = e->next) {
        if (dcache_metadata_idle(e)) {
            struct dcache_ent *nx = e->next;

            efs_writer_state_free(e->writer);
            dcache_own_drop(e);
            memset(e, 0, sizeof(*e));
            e->next = nx;
            return e;
        }
    }
    return NULL;
}

/* Pressure-only reclamation: fixed heads cost no heap metadata. Linked
 * nodes are removable under their shard lock using the same ownership
 * predicate as reuse. Never discard a pending REPORT or recovery pin. */
void efs_dcache_trim_metadata(void)
{
    dcache_ensure();
    for (uint32_t sh = 0; sh < DCACHE_SHARDS; ++sh) {
        pthread_mutex_lock(&g_dcache.shard[sh]);
        for (uint32_t w = 0; w < DCACHE_SLOTS / DCACHE_SHARDS / 64; ++w) {
            uint64_t bits = g_dcache.chain_slots[sh][w];
            while (bits) {
                unsigned bit = (unsigned)__builtin_ctzll(bits);
                uint32_t s = (w * 64 + bit) * DCACHE_SHARDS + sh;
                struct dcache_ent *prev = &g_dcache.e[s];
                while (prev->next) {
                    struct dcache_ent *e = prev->next;
                    if (dcache_metadata_idle(e)) {
                        prev->next = e->next;
                        efs_writer_state_free(e->writer);
                        dcache_own_drop(e);
                        efs_buf_metadata_free(e, sizeof(*e));
                    } else {
                        prev = e;
                    }
                }
                if (!g_dcache.e[s].next)
                    g_dcache.chain_slots[sh][w] &= ~(UINT64_C(1) << bit);
                bits &= bits - 1;
            }
        }
        pthread_mutex_unlock(&g_dcache.shard[sh]);
    }
}

/* Same identity match as dcache_find, including a slot whose 128 KiB body
 * was dropped after a full-chunk PUT. Report and CAS base still live on
 * the entry. */
static struct dcache_ent *dcache_find_meta(uint32_t s, efs_ino_t ino, uint32_t ci)
{
    for (struct dcache_ent *e = &g_dcache.e[s]; e; e = e->next) {
        if (e->ino == ino && e->ci == ci)
            return e;
    }
    return NULL;
}

/* Sequential full-chunk overwrite. Append and partial writes keep ranges
 * and must retain the body so a later close does not rebuild from a short
 * published size and zero the prefix. */
static int dcache_full_overwrite(int have_base, uint64_t bg, const uint64_t *own)
{
    return have_base && !own && bg == EFS_CHUNK_BASE_UNCOND;
}

/* Hand the slot body to the PUT. No second buffer: a sequential writer
 * fills the next chunk, not this one, while the send is in flight. */

int efs_dcache_has(efs_ino_t ino, uint32_t ci)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(s);
    pthread_mutex_lock(mu);
    int has = dcache_find(s, ino, ci) != NULL;
    pthread_mutex_unlock(mu);
    return has;
}

int efs_dcache_get(efs_ino_t ino, uint32_t ci, uint8_t *dst, uint32_t len)
{
    return efs_dcache_copy(ino, ci, 0, dst, len);
}

static int dcache_range_covered(const struct dcache_ent *e, uint32_t off,
                                uint32_t len)
{
    if (!e || !len || off>UINT32_MAX-len)
        return 0;
    if (e->writer) {
        const struct efs_dirty_ranges *owned=&e->writer->ranges.bytes;
        uint32_t need=off,end=off+len;
        for (uint32_t i=0;i<owned->count && need<end;i++) {
            const struct efs_fence_part *part=&owned->ranges[i];
            if (part->off>need) return 0;
            uint32_t stop=part->off+part->len;
            if (stop>need) need=stop;
        }
        return need>=end;
    }
    uint32_t a, n;
    return off + len <= e->len && dcache_run(e->own, off + len, off, &a, &n) && a == off && n == len;
}

/* Slot data this client has written but not yet published: the flush
 * clears `dirty` when it snapshots and holds the pin until the PUT lands. */
static int dcache_unpublished(const struct dcache_ent *e)
{
    return e->dirty || e->pin_held ||
           (e->object_gen && (e->committed_object != e->object_gen ||
                              e->committed_seq != e->object_seq));
}

/* 1 = e->data is byte-for-byte the chunk the local chunk map names (gen
 * tg), so the WHOLE image may be served. A have_base image is the base
 * this client fetched at RMW time plus its own ranges; on a shared file
 * peers publish after that fetch, and only the chunk map says whether
 * anyone did. Current iff the map still names our base (nothing landed
 * since; our unpublished ranges are newer than anything remote) or names
 * our own committed object (image == that object). A full-overwrite
 * (UNCOND) slot is entirely ours: current while still on its way to the row, whatever the
 * map's spans or cut say (K485, K482), and otherwise by the map as above. Serving a stale image whole was
 * the IO-500 hard `-W` mismatch: 5053/36000 warm, 0 after a cold remount
 * of the same bytes. */
static int dcache_image_current(const struct dcache_ent *e, const struct efs_chunk_entry *m)
{
    if (!e->have_base || efs_writer_state_owned(e->writer))
        return 0;
    /* This mount's whole image still on its way to the row replaces the chunk, so the row's spans or cut are its older
     * state: dirty, a PUT out of a newer image, or an object not reported yet. committed_seq is the newest number that
     * is published or given up. Not an image with a lost byte in its written part: cut already, or the next PUT cuts. */
    if (e->base_gen == EFS_CHUNK_BASE_UNCOND && !e->cut &&
        (e->dirty || (e->snapshots && !e->taken_back && e->snap_seq > e->committed_seq) ||
         (e->object_gen && (e->committed_object != e->object_gen || e->committed_seq != e->object_seq))) &&
        !(efs_client_any_lost() &&
          efs_client_lost_byte(e->ino) < (uint64_t)e->ci * data_chunk_size() + e->wend))
        return 1;
    /* A span hangs off the row without changing its generation: a peer's span is not in this body, whatever row or
     * base it is labelled with. Here, not at the callers, so that no caller can leave it out. */
    if (m && (m->ndelta > 0 || (m->read_view.count && m->read_view.parts[0].len < m->read_view.chunk_size)))
        return 0;
    uint64_t tg = m ? m->generation : 0;
    /* tg == 0: the map names nothing (hole, or truncate range-deleted it). A clean body of an absent row is then the
     * pre-truncate chunk: never current (posix trunc_zero_then_high_pwrite read OLDPREFIX). */
    return (tg && (tg == e->body_gen || tg == e->body_base)) ||
           (e->base_gen == EFS_CHUNK_BASE_UNCOND && dcache_unpublished(e)); /* a cut image over a plain row */
}

static int dcache_look(efs_ino_t ino, uint32_t ci, uint32_t off,
                       uint8_t *dst, uint32_t len, uint64_t *mark)
{
    if (!len)
        return -1;
    struct efs_chunk_entry ce;
    int mapped = export_chunk_copy(ino, ci, &ce) == 0;
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(s);
    pthread_mutex_lock(mu);
    struct dcache_ent *e = dcache_find(s, ino, ci);
    /* Whole image only when it is the committed chunk (above). Otherwise
     * only this client's unpublished ranges are authoritative — same-fd
     * read-your-writes after a first 4k on a new file land here; refusing
     * them sent the reader to GET/rdcache zeros (POSIX basic_rdwr_no_reopen).
     * A clean image the map no longer names is skipped: the caller fetches
     * the published chunk (a peer moved it). */
    if (e && !e->writer && (uint64_t)off + len <= e->len &&
        (dcache_image_current(e, mapped ? &ce : NULL) ||
         (dcache_unpublished(e) && dcache_range_covered(e, off, len)))) {
        if (dst)
            memcpy(dst, e->data + off, len);
        pthread_mutex_unlock(mu);
        return 0;
    }
    if (mark) /* under the slot lock, as a steal opens its window: none slips between the miss and the mark */
        *mark = put_win_mark();
    pthread_mutex_unlock(mu);
    return -1;
}

int efs_dcache_copy(efs_ino_t ino, uint32_t ci, uint32_t off,
                    uint8_t *dst, uint32_t len)
{
    return dst ? dcache_look(ino, ci, off, dst, len, NULL) : -1;
}

/* K473: would efs_dcache_copy serve [off, off+len)? 0 yes; -1 no, and *mark covers the windows open at the miss. */
int efs_dcache_probe_mark(efs_ino_t ino, uint32_t ci, uint32_t off,
                          uint32_t len, uint64_t *mark)
{
    return dcache_look(ino, ci, off, NULL, len, mark);
}

int efs_dcache_copy_kept(efs_ino_t ino, uint32_t ci, uint32_t off,
                         uint8_t *dst, uint32_t len)
{
    uint32_t s;
    struct dcache_ent *e;

    if (!dst || !len)
        return -1;
    s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    e = dcache_find(s, ino, ci);
    if (e && !e->writer && e->data && e->have_base && (uint64_t)off + len <= e->len) {
        memcpy(dst, e->data + off, len);
        pthread_mutex_unlock(dcache_mu(s));
        return 0;
    }
    pthread_mutex_unlock(dcache_mu(s));
    return -1;
}

int efs_dcache_copy_unpub(efs_ino_t ino, uint32_t ci, uint32_t off,
                          uint8_t *dst, uint32_t len)
{
    if (!dst || !len)
        return -1;
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(s);
    pthread_mutex_lock(mu);
    struct dcache_ent *e = dcache_find(s, ino, ci);
    if (e && !e->writer && e->data && !e->have_base &&
        (uint64_t)off + len <= e->len &&
        dcache_range_covered(e, off, len)) {
        memcpy(dst, e->data + off, len);
        pthread_mutex_unlock(mu);
        return 0;
    }
    pthread_mutex_unlock(mu);
    return -1;
}

/* K485: the bytes of len, then their bitmap. *aside NULL: none are unpublished here. */
int efs_dcache_own_aside(efs_ino_t ino, uint32_t ci, uint32_t len, uint8_t **aside)
{
    uint32_t s = dcache_slot(ino, ci);
    int rc = EFS_OK;

    *aside = NULL;
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find(s, ino, ci);
    if (e && !e->writer && e->data && e->own && dcache_unpublished(e)) {
        uint8_t *a = calloc(1, (size_t)len + DCACHE_OWN_BYTES);
        if (!a) {
            rc = EFS_ERR_NOMEM;
        } else {
            uint32_t from, n, end = len < e->len ? len : e->len;
            for (uint32_t pos = 0; dcache_run(e->own, end, pos, &from, &n); pos = from + n)
                memcpy(a + from, e->data + from, n);
            memcpy(a + len, e->own, DCACHE_OWN_BYTES);
            *aside = a;
        }
    }
    pthread_mutex_unlock(dcache_mu(s));
    return rc;
}

void efs_dcache_aside_paint(const uint8_t *aside, uint8_t *dst, uint32_t len)
{
    uint32_t from, n;

    if (!aside)
        return;
    for (uint32_t pos = 0; dcache_run((const uint64_t *)(aside + len), len, pos, &from, &n); pos = from + n)
        memcpy(dst + from, aside + from, n);
}

/* dst holds the freshly decoded published chunk (or zeros when there is no
 * mapping). Lay this client's newer bytes over it: the whole image when it
 * is the committed chunk, else ONLY the unpublished ranges. A clean slot
 * the map no longer names contributes nothing — its bytes are either
 * already in dst or superseded by a peer. The old code memcpy'd every
 * have_base image over the fetch, so a real GET still returned the base
 * peers had long since overwritten. */
int efs_dcache_overlay(efs_ino_t ino, uint32_t ci, uint8_t *dst, uint32_t len)
{
    int copied = 0;

    if (!dst || !len)
        return 0;
    struct efs_chunk_entry ce;
    int mapped = export_chunk_copy(ino, ci, &ce) == 0;
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(s);
    pthread_mutex_lock(mu);
    struct dcache_ent *e = dcache_find(s, ino, ci);
    if (!e || e->writer || !e->data) {
        pthread_mutex_unlock(mu);
        return 0;
    }
    if (dcache_image_current(e, mapped ? &ce : NULL) && len <= e->len) {
        memcpy(dst, e->data, len);
        pthread_mutex_unlock(mu);
        return 1;
    }
    if (dcache_unpublished(e)) {
        uint32_t a, n, end = len < e->len ? len : e->len;
        for (uint32_t pos = 0; dcache_run(e->own, end, pos, &a, &n); pos = a + n) {
            memcpy(dst + a, e->data + a, n);
            copied = 1;
        }
    }
    pthread_mutex_unlock(mu);
    return copied;
}

/* A typed overlay requires fresh FileID, lane authority and a matching decoded
 * base. Never borrow the legacy cached image's generation as read authority.
 * This also works while a publication is unresolved: reading changes no token. */
int efs_dcache_overlay_lane(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *view,
    const struct efs_msg_inode_getchunks_reply *base, uint8_t *dst, uint32_t len)
{
    if (!view || !base || !dst || !ino || !generation || len!=view->chunk_size)
        return EFS_ERR_INVAL;
    struct efs_msg_lane_writer_view request={ino,generation,ci,len};
    int rc=efs_lane_writer_view_reply_valid(&request,view);
    if (rc!=EFS_OK) return rc;
    dcache_ensure();uint32_t slot=dcache_slot(ino,ci);
    pthread_mutex_t *mu=dcache_mu(slot);pthread_mutex_lock(mu);
    struct dcache_ent *e=dcache_find_meta(slot,ino,ci);
    if (!e || !e->writer || !e->data) { rc=EFS_ERR_NOT_FOUND;goto done; }
    if (efs_writer_buffers_overlap(dst,len,e,sizeof(*e)) ||
        efs_writer_buffers_overlap(dst,len,e->writer,sizeof(*e->writer)) ||
        efs_writer_buffers_overlap(dst,len,e->data,e->len)) {
        rc=EFS_ERR_INVAL;goto done;
    }
    struct efs_writer_plan plan;
    rc=efs_writer_ranges_plan_base(&e->writer->ranges,&view->view,base,&plan);
    if (rc==EFS_OK && (e->len!=len || e->writer->ranges.bytes.chunk_size!=len))
        rc=EFS_ERR_INVAL;
    if (rc==EFS_OK) rc=efs_dirty_ranges_overlay(&plan.surviving,dst,len,e->data);
done:
    pthread_mutex_unlock(mu);return rc;
}

/* A complete fresh fence may prove all accepted bytes obsolete. An unresolved
 * publication still owns its identity and must be reconciled before release. */
int efs_dcache_retire_clipped(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *view,
    const struct efs_msg_inode_getchunks_reply *base)
{
    if (!view || !base || !ino || !generation) return EFS_ERR_INVAL;
    struct efs_msg_lane_writer_view request={ino,generation,ci,view->chunk_size};
    int rc=efs_lane_writer_view_reply_valid(&request,view);
    if (rc!=EFS_OK) return rc;
    dcache_ensure();uint32_t slot=dcache_slot(ino,ci);
    pthread_mutex_t *mu=dcache_mu(slot);pthread_mutex_lock(mu);
    struct dcache_ent *e=dcache_find_meta(slot,ino,ci);
    if (!e || !e->writer || e->writer->ranges.generation!=generation) rc=EFS_ERR_STALE;
    else rc=efs_writer_state_retire_clipped(e->writer,view,base);
    if (rc==EFS_OK) {
        if (e->dirty) dcache_note_dirty_bytes(-(int64_t)e->len);
        dcache_dirty_unlink(e,slot);e->dirty=0;dcache_pin_release(e);
        if (e->data) efs_buf_free(e->data,e->len);
        e->data=NULL;e->len=0;e->have_base=0;dcache_own_drop(e);
    }
    pthread_mutex_unlock(mu);return rc;
}

/* "Clean" for drop_if_clean means nothing of ours is at risk: not dirty,
 * AND the last object we PUT is the committed base (its REPORT landed).
 * A slot that is dirty==0 but whose object_gen != base_gen has bytes that
 * exist only in that object and in e->data; the REPORT carrying it is
 * still in flight. Dropping it made the next append rebuild the slot from
 * the COMMITTED map gen — one PUT behind — so the rebuilt image lacked the
 * previous close's bytes and every later PUT of the slot published that
 * hole (concurrent_appends: 2-byte NUL at the offset right before each
 * adopt-shrink rebuild, cold and warm; Sep 20 trace ino 14870 off 270).
 * The adopt path hits this on every O_APPEND close: the owner's row
 * (size after the last REPORT) is smaller than the local row (size after
 * the next reservation), so "shrink" fires on our own echo. */
static int dcache_keep_on_drop(const struct dcache_ent *e)
{
    if (efs_writer_state_owned(e->writer) || e->dirty || e->stalled || e->snapshots)
        return 1;
    return e->pin_held || (e->object_gen &&
                          (e->committed_object != e->object_gen ||
                           e->committed_seq != e->object_seq));
}

static int efs_dcache_bind_writer_run(efs_ino_t ino, uint64_t generation, uint32_t ci,
                           const struct efs_msg_inode_writer_view_reply *view)
{
    if (!ino || !generation || !view || view->status != EFS_INODE_RPC_OK)
        return EFS_ERR_INVAL;
    struct efs_msg_inode_writer_view request = {ino, generation, ci, 0};
    int rc = efs_writer_view_reply_valid(&request, view);
    if (rc != EFS_OK)
        return rc;
    dcache_ensure();
    uint32_t slot = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(slot);
    pthread_mutex_lock(mu);
    struct dcache_ent *e = dcache_find(slot, ino, ci);
    if (!e || !efs_chunk_size_valid(e->len) || dcache_keep_on_drop(e)) {
        pthread_mutex_unlock(mu);
        return EFS_ERR_BUSY;
    }
    if (e->writer && e->writer->ranges.bytes.chunk_size != e->len) {
        pthread_mutex_unlock(mu);
        return EFS_ERR_INVAL;
    }
    struct efs_writer_ranges next = e->writer ? e->writer->ranges :
        (struct efs_writer_ranges){.bytes.chunk_size = e->len};
    rc = efs_writer_ranges_authority(&next, view);
    if (rc == EFS_OK && !e->writer) {
        e->writer = efs_writer_state_alloc(e->len);
        if (!e->writer)
            rc = EFS_ERR_NOMEM;
    }
    if (rc == EFS_OK) {
        next.ino = ino;
        next.generation = generation;
        next.chunk_index = ci;
        next.observed_epoch = view->authority_epoch;
        e->writer->ranges = next;
    }
    pthread_mutex_unlock(mu);
    return rc;
}

int efs_dcache_bind_writer(efs_ino_t ino, uint64_t generation, uint32_t ci,
                           const struct efs_msg_inode_writer_view_reply *view)
{
    int slot = write_accept_begin(ino);
    if (slot < 0) return EFS_ERR_BUSY;
    int rc = efs_dcache_bind_writer_run(ino, generation, ci, view);
    write_accept_end(slot);
    return rc;
}

/* Staged typed admission: no RPC under the slot lock and no adoption of
 * previously accepted legacy bytes. Caller obtains lane authority first. */
static int dcache_typed_admission_idle(const struct dcache_ent *e,
    efs_ino_t ino,uint64_t generation,uint32_t ci)
{
    if (!e || dcache_metadata_idle(e)) return 1;
    if (!e->writer || e->writer->ranges.ino!=ino ||
        e->writer->ranges.generation!=generation ||
        e->writer->ranges.chunk_index!=ci) return 0;
    /* Exact terminal consumption can leave extra-presence accounting until
     * the mapping joins the client table. Reuse this same idle slot with its
     * count intact; never reuse it for another FileID or drop the count here. */
    struct dcache_ent same=*e;
    same.present_extra=0;
    return dcache_metadata_idle(&same);
}

static int efs_dcache_write_lane_run(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *view,
    uint32_t off, const uint8_t *src, uint32_t len)
{
    if (!ino || !generation || !view || !src)
        return EFS_ERR_INVAL;
    struct efs_msg_lane_writer_view req = {ino, generation, ci, view->chunk_size};
    int rc = efs_lane_writer_view_reply_valid(&req, view);
    if (rc != EFS_OK)
        return rc;
    dcache_ensure();
    uint32_t slot = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(slot);
    pthread_mutex_lock(mu);
    struct dcache_ent *e = dcache_find(slot, ino, ci);
    if (!e || !e->data || e->stalled ||
        (!efs_writer_state_owned(e->writer) && dcache_keep_on_drop(e))) {
        pthread_mutex_unlock(mu);
        return EFS_ERR_BUSY;
    }
    int was_dirty = e->dirty;
    rc = efs_writer_state_write_lane(&e->writer, view, e->data, e->len, off, src, len);
    if (rc == EFS_OK) {
        ++e->mutation;
        dcache_set_dirty(e, slot);
        dcache_pin_add(e);
        if (!was_dirty)
            dcache_note_dirty_bytes((int64_t)e->len);
    }
    pthread_mutex_unlock(mu);
    return rc;
}

int efs_dcache_write_lane(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *view,
    uint32_t off, const uint8_t *src, uint32_t len)
{
    int slot = write_accept_begin(ino);
    if (slot < 0) return EFS_ERR_BUSY;
    int rc = efs_dcache_write_lane_run(ino, generation, ci, view, off, src, len);
    write_accept_end(slot);
    return rc;
}

/* Capture ownership and its bytes together; caller reserves output memory
 * before acquiring this lock. Typed publication is still separately gated. */
static int dcache_snapshot_lane(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *view,
    const struct efs_msg_inode_getchunks_reply *base,
    struct efs_writer_plan *plan, uint8_t *body, uint32_t len, int publication)
{
    if (!ino || !generation || !view || !plan || !body)
        return EFS_ERR_INVAL;
    struct efs_msg_lane_writer_view req = {ino, generation, ci, len};
    int rc = efs_lane_writer_view_reply_valid(&req, view);
    if (rc != EFS_OK)
        return rc;
    dcache_ensure();
    uint32_t slot = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(slot);
    pthread_mutex_lock(mu);
    struct dcache_ent *e = dcache_find(slot, ino, ci);
    if (!e || !e->data || !e->writer || e->len != len || e->stalled)
        rc = EFS_ERR_BUSY;
    else
        rc = efs_writer_state_snapshot_lane(e->writer, view, base, e->data,
                                            len, plan, body);
    if (rc == EFS_OK && publication)
        plan->cache_sequence = dcache_seq_next(e);
    pthread_mutex_unlock(mu);
    return rc;
}
int efs_dcache_snapshot_lane(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *view,
    const struct efs_msg_inode_getchunks_reply *base,
    struct efs_writer_plan *plan, uint8_t *body, uint32_t len)
{
    return dcache_snapshot_lane(ino,generation,ci,view,base,plan,body,len,0);
}
int efs_dcache_snapshot_publication(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *view,
    const struct efs_msg_inode_getchunks_reply *base,
    struct efs_writer_plan *plan, uint8_t *body, uint32_t len)
{
    return dcache_snapshot_lane(ino,generation,ci,view,base,plan,body,len,1);
}
int efs_dcache_begin_publication(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_writer_plan *plan, uint64_t object)
{
    if (!plan || plan->ino!=ino || plan->generation!=generation || plan->chunk_index!=ci ||
        !plan->cache_sequence) return EFS_ERR_INVAL;
    dcache_ensure();uint32_t slot=dcache_slot(ino,ci);
    pthread_mutex_t *mu=dcache_mu(slot);pthread_mutex_lock(mu);
    struct dcache_ent *e=dcache_find(slot,ino,ci);
    int rc=(!e || !e->writer || e->snap_seq!=plan->cache_sequence) ? EFS_ERR_STALE :
        efs_writer_state_begin_put(e->writer,plan,object,plan->cache_sequence);
    pthread_mutex_unlock(mu);return rc;
}
int efs_dcache_finish_publication(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, int verdict, const struct efs_chunk_rec *put)
{
    dcache_ensure();uint32_t slot=dcache_slot(ino,ci);
    pthread_mutex_t *mu=dcache_mu(slot);pthread_mutex_lock(mu);
    struct dcache_ent *e=dcache_find_meta(slot,ino,ci);
    int rc=EFS_ERR_STALE;struct efs_chunk_rec report;
    if (!e || !e->writer || e->writer->ranges.generation!=generation ||
        !e->writer->has_publication) goto done;
    if (verdict==EFS_OK) {
        if (!put || put->chunk_generation!=object) { rc=EFS_ERR_INVAL;goto done; }
        rc=efs_writer_plan_report(&e->writer->publication.plan,put,&report);
        if (rc!=EFS_OK) goto done;
    }
    rc=efs_writer_state_finish_put(e->writer,object,sequence,verdict);
    if (rc==EFS_OK) {
        e->writer->publication.put_result=report;
        e->object_gen=object;e->object_seq=sequence;
        memcpy(e->object_nodes,report.nodes,sizeof(e->object_nodes));
        memcpy(e->object_cks,report.checksums,sizeof(e->object_cks));
        e->object_delta_off=e->object_delta_len=0;
        e->object_span_base_gen=report.base_gen;
        e->object_delta_base_n=report.delta_base_n;e->object_delta_base_seq=report.delta_base_seq;
        e->object_file_generation=report.file_generation;
        e->object_publish_epoch=report.publish_epoch;e->object_publish_flags=report.publish_flags;
    }
done:
    pthread_mutex_unlock(mu);return rc;
}
int efs_dcache_publication_report(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, struct efs_chunk_rec *out)
{
    if (!out) return EFS_ERR_INVAL;
    dcache_ensure();uint32_t slot=dcache_slot(ino,ci);
    pthread_mutex_t *mu=dcache_mu(slot);pthread_mutex_lock(mu);
    struct dcache_ent *e=dcache_find_meta(slot,ino,ci);
    int rc=EFS_ERR_STALE;
    if (!e || !e->writer || e->writer->ranges.generation!=generation ||
        !e->writer->has_publication || e->object_gen!=object || e->object_seq!=sequence)
        goto done;
    if (!e->writer->publication_ready) { rc=EFS_ERR_BUSY;goto done; }
    if (efs_writer_buffers_overlap(out,sizeof(*out),e,sizeof(*e)) ||
        efs_writer_buffers_overlap(out,sizeof(*out),e->writer,sizeof(*e->writer)) ||
        (e->data && efs_writer_buffers_overlap(out,sizeof(*out),e->data,e->len))) {
        rc=EFS_ERR_INVAL;goto done;
    }
    rc=efs_writer_plan_report(&e->writer->publication.plan,
                             &e->writer->publication.put_result,out);
done:
    pthread_mutex_unlock(mu);return rc;
}
/* Only an exact successful REPORT may release accepted ownership. An
 * aggregate STALE or transport failure keeps publication/bytes pinned. */
int efs_dcache_complete_publication(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, int verdict)
{
    dcache_ensure();uint32_t slot=dcache_slot(ino,ci);
    pthread_mutex_t *mu=dcache_mu(slot);pthread_mutex_lock(mu);
    struct dcache_ent *e=dcache_find_meta(slot,ino,ci);int rc=EFS_ERR_STALE;
    if (!e || !e->writer || e->writer->ranges.generation!=generation ||
        !e->writer->has_publication ||
        e->writer->publication.object_generation!=object ||
        e->writer->publication.snapshot_sequence!=sequence) goto done;
    rc=efs_writer_state_report(e->writer,object,sequence,verdict);
    if (verdict==EFS_OK && !e->writer->has_publication && (rc==EFS_OK || rc==EFS_ERR_STALE)) {
        e->committed_object=object;e->committed_seq=sequence;
        if (!efs_writer_state_owned(e->writer)) {
            if (e->dirty) dcache_note_dirty_bytes(-(int64_t)e->len);
            dcache_dirty_unlink(e,slot);e->dirty=0;dcache_pin_release(e);
            /* Cached input is an owned overlay, not the newly materialized
             * peer image. Re-read committed data rather than promoting it. */
            if (e->data) efs_buf_free(e->data,e->len);
            e->data=NULL;e->len=0;e->have_base=0;dcache_own_drop(e);
        }
    }
done:
    pthread_mutex_unlock(mu);return rc;
}

/* Bind the wire size and digest once BEFORE any send. A retry must use this
 * request even if the inode grew or shrank while the reply was missing. */
int efs_dcache_publication_request_ticketed(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, uint64_t size,
    const struct efs_put_ticket *ticket, struct efs_msg_publication *out)
{
    if (!out) return EFS_ERR_INVAL;
    struct efs_chunk_rec rec;
    int rc = efs_dcache_publication_report(ino,generation,ci,object,sequence,&rec);
    if (rc != EFS_OK) return rc;
    dcache_ensure();uint32_t slot=dcache_slot(ino,ci);
    pthread_mutex_t *mu=dcache_mu(slot);pthread_mutex_lock(mu);
    struct dcache_ent *e=dcache_find_meta(slot,ino,ci);
    if (!e || !e->writer || !e->writer->has_publication ||
        e->writer->publication.object_generation!=object ||
        e->writer->publication.snapshot_sequence!=sequence) { rc=EFS_ERR_STALE;goto done; }
    if (efs_writer_buffers_overlap(out,sizeof(*out),e,sizeof(*e)) ||
        efs_writer_buffers_overlap(out,sizeof(*out),e->writer,sizeof(*e->writer)) ||
        (e->data && efs_writer_buffers_overlap(out,sizeof(*out),e->data,e->len))) {
        rc=EFS_ERR_INVAL;goto done;
    }
    struct efs_writer_publication *token=&e->writer->publication;
    struct efs_meta_pub p;uint8_t digest[EFS_HASH_SIZE];
    struct efs_opid identity;
    if (token->result_bound) { size=token->result_size;identity=token->result_id; }
    else {
        rc=efs_client_publication_id(sequence,&identity);
        if (rc!=EFS_OK) goto done;
    }
    struct efs_msg_publication request={.rec=rec,.size=size,.id=identity};
    if (ticket) {
        request.rec.delegation_grant=ticket->delegation_grant;
        request.ticketed=1;request.put_id=ticket->id;
        request.put_fragment_len=ticket->fragment_len;request.put_member_mask=ticket->member_mask;
    }
    rc=efs_publication_from_request(&request,&p);
    if (rc==EFS_OK && ticket) {
        struct efs_put_ticket expected;
        uint8_t got[EFS_PUT_TICKET_WIRE_LEN],want[EFS_PUT_TICKET_WIRE_LEN];
        rc=efs_put_ticket_from_pub(&p,&expected);
        if (rc==EFS_OK)rc=efs_put_ticket_encode(&expected,want);
        if (rc==EFS_OK)rc=efs_put_ticket_encode(ticket,got);
        if (rc==EFS_OK && memcmp(want,got,sizeof(got)))rc=EFS_ERR_STALE;
    }
    if (rc==EFS_OK)rc=efs_publication_digest(&p,digest);
    if (rc!=EFS_OK)goto done;
    if (token->result_bound && memcmp(token->result_digest,digest,sizeof(digest))) {
        rc=EFS_ERR_STALE;goto done;
    }
    token->result_id=identity;token->result_size=size;memcpy(token->result_digest,digest,sizeof(digest));token->result_bound=1;
    *out=request;
done:
    pthread_mutex_unlock(mu);return rc;
}
int efs_dcache_publication_request(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, uint64_t size, struct efs_msg_publication *out)
{
    return efs_dcache_publication_request_ticketed(ino,generation,ci,object,sequence,size,NULL,out);
}
/* Only durable, matching terminal evidence releases the pending identity.
 * Rejection retains every accepted byte; caller must fetch a fresh view before
 * planning another publication. Unknown/transport failure changes nothing. */
int efs_dcache_consume_publication(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, const struct efs_msg_publication_reply *reply, int *consumed)
{
    if (!consumed) return EFS_ERR_INVAL;
    *consumed=0;
    if (!reply || reply->rpc.status!=EFS_INODE_RPC_OK ||
        (reply->state!=EFS_PUBLICATION_COMMITTED && reply->state!=EFS_PUBLICATION_REJECTED) ||
        (reply->state==EFS_PUBLICATION_COMMITTED && reply->verdict!=EFS_OK) ||
        (reply->state==EFS_PUBLICATION_REJECTED && reply->verdict!=EFS_ERR_STALE && reply->verdict!=EFS_ERR_INVAL &&
         reply->verdict!=EFS_ERR_FENCED && reply->verdict!=EFS_ERR_UNREGISTERED && reply->verdict!=EFS_ERR_DELEGATION))
        return EFS_ERR_BUSY;
    dcache_ensure();uint32_t slot=dcache_slot(ino,ci);
    pthread_mutex_t *mu=dcache_mu(slot);pthread_mutex_lock(mu);
    struct dcache_ent *e=dcache_find_meta(slot,ino,ci);int rc=EFS_ERR_STALE;
    if (!e || !e->writer || !e->writer->has_publication ||
        e->writer->ranges.generation!=generation || !e->writer->publication_ready)goto done;
    struct efs_writer_publication *token=&e->writer->publication;
    if (token->object_generation!=object || token->snapshot_sequence!=sequence ||
        !token->result_bound || memcmp(token->result_digest,reply->digest,EFS_HASH_SIZE))goto done;
    if (reply->state==EFS_PUBLICATION_REJECTED && reply->verdict==EFS_ERR_DELEGATION) {
        /* Preserve this bound identity and the live owner's bytes. Rebase
         * would turn an old cache grant into a new unconditional write. */
        rc=EFS_ERR_DELEGATION;
        goto done;
    }
    if (reply->state==EFS_PUBLICATION_REJECTED) {
        e->writer->has_publication=0;e->writer->publication_ready=0;
        memset(token,0,sizeof(*token));
        memset(&e->writer->after_publication,0,sizeof(e->writer->after_publication));
        e->object_gen=0;e->object_seq=0;
        rc=reply->verdict;*consumed=1;
    } else {
        /* Validate and consume under one slot lock. A concurrent newer write
         * may remain owned, but cannot replace the terminal identity here. */
        rc=efs_writer_state_report(e->writer,object,sequence,EFS_OK);
        if (!e->writer->has_publication && (rc==EFS_OK || rc==EFS_ERR_STALE)) {
            *consumed=1;e->committed_object=object;e->committed_seq=sequence;
            if (!efs_writer_state_owned(e->writer)) {
                if (e->dirty) dcache_note_dirty_bytes(-(int64_t)e->len);
                dcache_dirty_unlink(e,slot);e->dirty=0;dcache_pin_release(e);
                if (e->data) efs_buf_free(e->data,e->len);
                e->data=NULL;e->len=0;e->have_base=0;dcache_own_drop(e);
            }
        }
    }
done:
    pthread_mutex_unlock(mu);
    return rc;
}
int efs_dcache_publication_result(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, const struct efs_msg_publication_reply *reply)
{
    int consumed;
    return efs_dcache_consume_publication(ino,generation,ci,object,sequence,reply,&consumed);
}


static int dcache_pending_of(efs_ino_t ino, uint32_t ci)
{
    int pending;
    dcache_ensure();
    uint32_t slot = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(slot));
    struct dcache_ent *e = dcache_find_meta(slot, ino, ci);
    /* K201: a settled object pinned only by its cached body has nothing to publish, and no event would end a mark. */
    int body_only = e && !e->dirty && !e->stalled && !e->snapshots && !efs_writer_state_owned(e->writer) &&
                    e->object_gen && e->committed_object == e->object_gen && e->committed_seq == e->object_seq;
    pending = e && !body_only && dcache_keep_on_drop(e);
    pthread_mutex_unlock(dcache_mu(slot));
    return pending;
}

/* K224: the count is on a table row, and finding and changing it needs idx_mu. A per-file REPORT that gives a chunk up
 * under report_snapshot_lock already holds it (t_report_idx). Any other caller must not hold it: the lock below would
 * wait for itself, so a check build aborts there instead of hanging. */
#ifdef EFS_TABLE_CHECK
#include <sys/syscall.h>
/* shortcut: reads glibc's mutex owner, as efs_fuse/main.c does; a musl build does not compile with the check on. */
static void idx_mu_not_mine(void)
{
    if (__atomic_load_n(&g_client.idx_mu.__data.__owner, __ATOMIC_RELAXED) == (int)syscall(SYS_gettid)) {
        fprintf(stderr, "efs: dcache_uncount_extra called under idx_mu held outside report_snapshot_lock\n");
        abort();
    }
}
#else
#define idx_mu_not_mine() ((void)0)
#endif

static void dcache_uncount_extra(efs_ino_t ino)
{
    if (!t_report_idx) {
        idx_mu_not_mine();
        pthread_mutex_lock(&g_client.idx_mu);
    }
    efs_export_present_add(&g_client.export, ino, 1, -1);
    if (!t_report_idx)
        pthread_mutex_unlock(&g_client.idx_mu);
}

/* The caller holds the slot lock. 1: an extra was counted for the entry; dcache_uncount_extra() once unlocked. */
static int dcache_drop_held(efs_ino_t ino, uint32_t ci, int skip_dirty)
{
    uint32_t s = dcache_slot(ino, ci);
    int extra = 0;
    struct dcache_ent *head = &g_dcache.e[s];
    if (head->ino == ino && head->ci == ci) {
        if (efs_writer_state_owned(head->writer) || head->stalled ||
            (skip_dirty >= 0 && head->snapshots) || (skip_dirty > 0 && dcache_keep_on_drop(head))) {
            DTRACE(head, "drop-KEEP unreported");
            return 0;
        }
        DTRACE(head, "drop skip_dirty=%d", skip_dirty);
        if (head->dirty && head->len)
            dcache_note_dirty_bytes(-(int64_t)head->len);
        if (head->present_extra) {
            extra = 1;
            head->present_extra = 0;
        }
        if (skip_dirty < 0)
            head->snapshots = 0; /* confirmed removed inode: no copy may publish */
        dcache_pin_release(head);
        dcache_dirty_unlink(head, s);
        efs_writer_state_free(head->writer);
        dcache_own_drop(head);
        efs_buf_free(head->data, head->len);
        if (head->next) {
#if EFS_FAULTS
            /* K250 witness: the head is dropped and the node behind it moves into the slot head. */
            fprintf(stderr, "k250-head-move ino=%llu ci=%u\n", (unsigned long long)ino, (unsigned)ci);
#endif
            struct dcache_ent *n = head->next;
            /* n's pin (if any) travels with the copy into the head slot;
             * head's own pin was released above. The copy must not
             * inherit n's dirty-list links. */
            dcache_dirty_unlink(n, s);
            *head = *n;
            head->on_dirty = 0;
            head->dirty_next = NULL;
            head->dirty_prev = NULL;
            if (head->dirty)
                dcache_dirty_link(head, s);
            efs_buf_metadata_free(n, sizeof(*n));
        } else {
            memset(head, 0, sizeof(*head));
        }
        return extra;
    }
    struct dcache_ent *prev = head;
    for (struct dcache_ent *e = head->next; e; prev = e, e = e->next) {
        if (e->ino == ino && e->ci == ci) {
            if (efs_writer_state_owned(e->writer) || e->stalled ||
                (skip_dirty >= 0 && e->snapshots) || (skip_dirty > 0 && dcache_keep_on_drop(e))) {
                DTRACE(e, "drop-KEEP unreported");
                break;
            }
            DTRACE(e, "drop skip_dirty=%d", skip_dirty);
            if (e->dirty && e->len)
                dcache_note_dirty_bytes(-(int64_t)e->len);
            if (e->present_extra) {
                extra = 1;
                e->present_extra = 0;
            }
            if (skip_dirty < 0)
                e->snapshots = 0;
            dcache_pin_release(e);
            dcache_dirty_unlink(e, s);
            prev->next = e->next;
            efs_writer_state_free(e->writer);
            dcache_own_drop(e);
            efs_buf_free(e->data, e->len);
            efs_buf_metadata_free(e, sizeof(*e));
            break;
        }
    }
    return extra;
}

static void dcache_drop_locked(efs_ino_t ino, uint32_t ci, int skip_dirty)
{
    pthread_mutex_t *mu = dcache_mu(dcache_slot(ino, ci));
    pthread_mutex_lock(mu);
    int extra = dcache_drop_held(ino, ci, skip_dirty);
    pthread_mutex_unlock(mu);
    if (extra)
        dcache_uncount_extra(ino);
}

void efs_dcache_drop_if_clean(efs_ino_t ino, uint32_t ci)
{
    dcache_drop_locked(ino, ci, 1);
}

/* Slot state a store installs together with the buffer, under the same
 * lock. dcache_take marks the slot dirty; a flusher that took the slot
 * between that and a second locked section saw `dirty=1` and no ranges, PUT
 * the buffer as a full image, and the merge overlay (which walks the record)
 * then dropped this write's bytes (IOR hard shared chunks, Sep 30:
 * `snap-inner | dirty=1 hb=1 bg=0 obj=0 r=` on a first partial write). */
struct dcache_init {
    int have_base;
    uint64_t base_gen; /* ignored when full */
    int full;          /* whole-chunk image: no record, UNCOND */
    uint32_t off, len; /* the range this write owns (partial) */
    int lazy;          /* K274: no base was read; the first of the pieces that may cover the chunk */
    uint64_t **own;    /* K474: a partial write's record, allocated before the lock; taken if the entry has none */
};
/* Caller holds the slot mutex through ownership lookup and installation. */
static int dcache_store_owned_locked(efs_ino_t ino, uint32_t ci, uint8_t *chunk,
                              uint32_t chunk_size,
                              const struct dcache_init *in);
static int dcache_merge_owned(efs_ino_t ino, uint32_t ci, uint32_t off,
                              const uint8_t *src, uint32_t len,
                              uint8_t *chunk, uint32_t cs,
                              const struct dcache_init *in);

static void dcache_add_range(struct dcache_ent *e, uint32_t off, uint32_t len)
{
    if (!e || !len)
        return;
    ++e->mutation;
    e->recovery_cycles = 0;
    e->pending_seq = 0;
    e->pending_sent = 0;
    efs_wb_cycle_reset(&e->recovery);
    uint32_t end = off + len;
    if (end > e->wend)
        e->wend = end;
    if (e->own) { /* a partial write took the record first */
        dcache_own_mark(e->own, off, len, 1);
        dcache_own_mark(DCACHE_OWN_SINCE(e->own), off, len, 1);
    }
}

/* K274: a lazy entry holds zeros outside its one range. A piece that touches or overlaps that range keeps it one
 * range, and a range of the whole chunk makes the entry the whole chunk's bytes: have_base=1, as after a load.
 * Any other piece would add a second range over gaps that are not the chunk's bytes, so it is refused here and the base
 * is read for it. Caller holds the slot mutex. */
static int dcache_lazy_open(const struct dcache_ent *e)
{
    return e->lazy && !e->have_base;
}

static int dcache_lazy_takes(const struct dcache_ent *e, uint32_t off, uint32_t len)
{
    uint32_t a, n;
    return dcache_one_run(e->own, e->len, &a, &n) && off <= a + n && a <= off + len;
}

static void dcache_lazy_settle(struct dcache_ent *e)
{
    uint32_t a, n;
    if (dcache_lazy_open(e) && dcache_one_run(e->own, e->len, &a, &n) && !a && n == e->len) {
        e->have_base = 1;
        e->lazy = 0;
        DTRACE(e, "lazy-settle");
    }
}

/* Atomic full overwrite fast path: preserve the admission budget by using
 * the existing body instead of allocating another chunk on a cache hit. */
static int dcache_patch_full(efs_ino_t ino, uint32_t ci, const uint8_t *src,
                              uint32_t cs)
{
    uint32_t slot = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(slot);
    pthread_mutex_lock(mu);
    struct dcache_ent *e = dcache_find(slot, ino, ci);
    if (!e || !e->data || e->len != cs || e->writer) {
        pthread_mutex_unlock(mu);
        return -1;
    }
    if (!e->dirty) {
        dcache_set_dirty(e, slot);
        dcache_pin_add(e);
        dcache_note_dirty_bytes((int64_t)cs);
    }
    memcpy(e->data, src, cs);
    dcache_add_range(e, 0, cs);
    e->have_base = 1;
    e->lazy = 0;
    e->cut = 0;
    dcache_own_drop(e);
    e->base_gen = EFS_CHUNK_BASE_UNCOND; /* UNCOND-OK: src is the whole chunk */
    e->body_gen = e->body_base = 0;
    e->image_epoch = efs_client_epoch_get(ino);
    e->img_seq = dcache_seq_now();
    e->whole_seq = e->img_seq + 1;
    e->sent_whole = e->unheard = 0;
    pthread_mutex_unlock(mu);
    efs_rdcache_invalidate(ino, ci);
    return 0;
}

static int dcache_patch(efs_ino_t ino, uint32_t ci, uint32_t off, const uint8_t *src,
                        uint32_t len)
{
    if (!src || !len)
        return -1;
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(s);
    __attribute__((cleanup(dcache_own_unused))) uint64_t *own = NULL;
    struct dcache_ent *e;
again:
    pthread_mutex_lock(mu);
    e = dcache_find(s, ino, ci);
    if (e && e->data && off + len <= e->len && dcache_lazy_open(e) && !dcache_lazy_takes(e, off, len)) {
        pthread_mutex_unlock(mu);
        return -1; /* K274: the load reads the base and folds this piece in */
    }
    if (e && e->data && off + len <= e->len) {
        if (!e->own && !own) { /* before anything changes */
            uint32_t elen = e->len;
            pthread_mutex_unlock(mu);
            if (!(own = dcache_own_new(elen)))
                return -ENOMEM;
            goto again;
        }
        dcache_own_give(e, &own);
        memcpy(e->data + off, src, len);
        if (!e->dirty) {
            /* The entry is mid-flush: its snapshot was taken and dirty cleared,
             * but e->data is not freed until the flush's post-PUT "!e->dirty"
             * check. Patch it and re-dirty so this write is not lost — that
             * check then leaves the entry in place and a later flush writes it
             * back. Without this, a write landing during another thread's flush
             * falls through to load_and_patch, sees the not-yet-published chunk
             * (the in-flight PUT has not set the mapping), and builds a zeroed
             * have_base=1 entry that overwrites the in-flight data. */
            dcache_set_dirty(e, s);
            dcache_pin_add(e); /* already held mid-flush; keeps dirty ⟹ pinned */
            dcache_note_dirty_bytes((int64_t)e->len);
        }
        dcache_add_range(e, off, len);
        dcache_lazy_settle(e);
        DTRACE(e, "patch off=%u len=%u", off, len);
        pthread_mutex_unlock(mu);
        efs_rdcache_invalidate(ino, ci);
        return 0;
    }
    pthread_mutex_unlock(mu);
    return -1;
}

/* Bounded caller-controlled pressure walk: identities, never entry pointers.
 * Also select clean PUT-complete bodies whose REPORT has not committed. */
efs_ino_t efs_dcache_pressure_ino(efs_ino_t after)
{
    efs_ino_t found = 0;
    dcache_ensure();
    for (uint32_t sh = 0; sh < DCACHE_SHARDS; sh++) {
        pthread_mutex_lock(&g_dcache.shard[sh]);
        for (uint32_t w = 0; w < DCACHE_SLOTS / DCACHE_SHARDS / 64; ++w) {
            uint64_t bits = g_dcache.pressure_slots[sh][w];
            while (bits) {
                unsigned bit = (unsigned)__builtin_ctzll(bits);
                uint32_t s = (w * 64 + bit) * DCACHE_SHARDS + sh;
                int retained = 0;
                for (struct dcache_ent *e = &g_dcache.e[s]; e; e = e->next) {
                    if ((e->data || e->object_gen) && dcache_keep_on_drop(e)) {
                        retained = 1;
                        if (e->ino > after && (!found || e->ino < found))
                            found = e->ino;
                    }
                }
                /* Never clear just because this inode is before the cursor. */
                if (!retained)
                    g_dcache.pressure_slots[sh][w] &= ~(UINT64_C(1) << bit);
                bits &= bits - 1;
            }
        }
        pthread_mutex_unlock(&g_dcache.shard[sh]);
    }
    return found;
}

/* First 4k to a chunk: load the published base NOW (one GET), patch the 4k,
 * and cache the full chunk with have_base=1. The old path zero-filled and
 * set have_base=0 for a published chunk, so EVERY flush of that chunk did a
 * 128 KiB GET+merge+PUT (read-modify-write). With a working set over the
 * dcache limit (random 4k on >= 512 MiB) reclaim runs constantly and the
 * writer thread flushes inline (dirty > 2x cap), so pwrite blocked on the
 * GET+PUT — that is what capped fio rw-4k at ~100 MiB/s. Reading the base
 * once here turns later 4k patches into pure memcpy and the flush into a
 * PUT-only. */
/* K171: read.c's own waits know only the thread deadline (with none: 30 s then
 * ENOMEM, or an untimed wait). A writer in a wait scope that has none runs each
 * read of an old chunk as one step ending B from here, cut by the scope's end.
 * The step's end renews nothing: a replay that keeps reading is not progress. */
struct base_step { uint64_t previous; struct efs_step step; };

static void base_step_begin(struct base_step *b)
{
    const struct efs_wait_scope *sc = efs_wait_current();
    b->previous = efs_client_rpc_deadline_ms();
    b->step.rec = NULL;
    if (!sc || b->previous)
        return;
    uint64_t end = efs_wait_now_ms() + EFS_WAIT_B_MS;
    if (sc->absolute_ms && sc->absolute_ms < end)
        end = sc->absolute_ms;
    efs_client_rpc_set_deadline_ms(end);
    efs_step_begin(&b->step, EFS_WAIT_B_MS);
}

static void base_step_end(struct base_step *b)
{
    efs_step_end(&b->step);
    efs_client_rpc_set_deadline_ms(b->previous);
}

#define BASE_STEP(rc, call) do { struct base_step bs_; base_step_begin(&bs_); \
    (rc) = (call); base_step_end(&bs_); } while (0)

static int dcache_load_and_patch(efs_ino_t ino, uint32_t ci, uint32_t off,
                                 const uint8_t *src, uint32_t len, uint32_t cs)
{
    int prc = dcache_patch(ino, ci, off, src, len);
    if (prc == 0 || prc == -ENOMEM)
        return prc;

    uint8_t *chunk = efs_buf_alloc(cs);
    if (!chunk)
        return -1;
    __attribute__((cleanup(dcache_own_unused))) uint64_t *own = NULL;
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *held = dcache_find_meta(s, ino, ci);
    int recorded = held && held->own;
    pthread_mutex_unlock(dcache_mu(s));
    if (!recorded && !(own = dcache_own_new(cs))) { /* before anything changes */
        efs_buf_free(chunk, cs);
        return -ENOMEM;
    }

    int have_base = 0, lazy = 0, lazy_refused = 0;
    uint64_t bg = 0;
    struct efs_chunk_entry ce;
    if (export_chunk_copy(ino, ci, &ce) == 0)
        bg = ce.generation;
again:
    if (efs_rdcache_get(ino, ci, chunk, cs) == 0) {
        have_base = 1;
    } else {
        /* K274: most of the chunk, from one end: the rest is likely the next piece of the same write(), and a flush
         * reads the base itself whatever is loaded here. Nothing is read until the ranges cover the chunk, or
         * something needs the rest. */
        if (bg && !lazy_refused && (uint64_t)len * 2 >= cs && (!off || off + len == cs))
            lazy = 1;
        else if (bg) {
            int frc;
            BASE_STEP(frc, efs_client_fetch_published_chunk(ino, ci, chunk, cs));
            have_base = frc == EFS_OK;
        }
        if (!have_base)
            memset(chunk, 0, cs);
    }
    memcpy(chunk + off, src, len);
    {
        struct dcache_init in = { have_base, bg, 0, off, len, lazy, &own };
        int folded = dcache_merge_owned(ino, ci, off, src, len, chunk, cs,
                                        &in);

        if (folded == 2) { /* K274: the entry refused a second range without a base */
            lazy = 0;
            lazy_refused = 1;
            goto again;
        }
        if (folded == -ENOMEM && !own && (own = dcache_own_new(cs))) {
            have_base = lazy = 0; /* the entry's record left meanwhile */
            goto again;
        }
        if (folded < 0) {
            efs_buf_free(chunk, cs);
            return folded == -ENOMEM ? folded : -1;
        }
    }
    return 0;
}

/* K272: the file grew to `end` by cached bytes that no reservation covers. */
static void dcache_note_unreserved(efs_ino_t ino, uint64_t end)
{
    uint32_t ci = (uint32_t)((end - 1) / data_chunk_size()), s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    if (e && e->wend)
        e->unreserved = 1;
    pthread_mutex_unlock(dcache_mu(s));
}

static void dcache_note_size(efs_ino_t ino, uint64_t end)
{
    int grew = 0;
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    struct efs_inode cur;
    if (efs_export_get_inode(&g_client.export, ino, &cur) == 0) {
        if (cur.size < end) {
            /* Size grow bumps mtime itself. */
            efs_export_set_size_norollup(&g_client.export, ino, end);
            efs_client_mark_ino_dirty(ino);
            grew = 1;
        } else if (cur.size > 0) {
            /* Overwrite at the same size must still advance the local
             * mtime: reports are newer-only, so a frozen mtime leaves the
             * server at the first writer's mtime and peers never get an
             * adopt trigger to re-pull the layout (mc_stress rwfile
             * identical-content rerun). Field update only — the dirty mark
             * still happens once per flush in dcache_put_now, so rw-4k does
             * not reflood the report path (that flood capped rw-4k before). */
            uint64_t sec;
            uint32_t nsec;
            now_ns(&sec, &nsec);
            if (!efs_client_mtime_is_pinned(ino) &&
                (sec > cur.mtime ||
                 (sec == cur.mtime && nsec > cur.mtime_nsec)))
                efs_export_set_mtime_ns_norollup(&g_client.export, ino,
                                                 sec, nsec);
        }
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);
    if (grew)
        dcache_note_unreserved(ino, end);
}

static void dcache_kick_complete(void);

static int dcache_store_full_chunk(efs_ino_t ino, uint32_t ci,
                                   const uint8_t *src, uint32_t cs)
{
    if (dcache_patch_full(ino, ci, src, cs) != 0) {
        uint8_t *chunk = efs_buf_alloc(cs);
        if (!chunk)
            return -1;
        memcpy(chunk, src, cs);
        struct dcache_init in = { 1, 0, 1, 0, 0, 0, NULL };
        if (dcache_merge_owned(ino, ci, 0, src, cs, chunk, cs, &in) < 0) {
            efs_buf_free(chunk, cs);
            return -1;
        }
    }
    dcache_kick_complete();
    return 0;
}

/* Whole-chunk body. `chunk` is a pool buffer. Stolen on success.
 * libfuse's request buffer does not outlive the write reply, so the
 * caller copies into `chunk` once and hands that pointer here. */
static int dcache_store_full_owned_run(efs_ino_t ino, uint32_t ci, uint8_t *chunk,
                                uint32_t cs)
{
    if (!chunk || !cs)
        return -1;
    if (dcache_patch_full(ino, ci, chunk, cs) == 0) {
        efs_buf_free(chunk, cs);
    } else {
        struct dcache_init in = { 1, 0, 1, 0, 0, 0, NULL };

        if (dcache_merge_owned(ino, ci, 0, chunk, cs, chunk, cs, &in) < 0)
            return -1;
    }
    dcache_note_size(ino, ((uint64_t)ci + 1) * cs);
    dcache_kick_complete();
    return 0;
}

int efs_dcache_store_full_owned(efs_ino_t ino, uint32_t ci, uint8_t *chunk,
                                uint32_t cs)
{
    int slot = write_accept_begin(ino);
    if (slot < 0)
        return slot;
    int rc = dcache_store_full_owned_run(ino, ci, chunk, cs);
    write_accept_end(slot);
    return rc;
}

static int dcache_try_patch_run(efs_ino_t ino, uint64_t offset, uint32_t len,
                         const uint8_t *src)
{
    if (!src || !len)
        return -1;
    uint32_t cs = data_chunk_size();
    if (efs_write_extent_valid(offset, len, cs) != EFS_OK)
        return -1;
    uint64_t remaining = len;
    uint64_t pos = offset;
    const uint8_t *p = src;
    while (remaining) {
        uint32_t ci = (uint32_t)(pos / cs);
        uint32_t off = (uint32_t)(pos % cs);
        uint32_t n = cs - off;
        if ((uint64_t)n > remaining)
            n = (uint32_t)remaining;
        int rc;
#if EFS_FAULTS
        if (u1_fault_patch_refused(ino, ci))
            return -1;
#endif
        if (off == 0 && n == cs)
            rc = dcache_store_full_chunk(ino, ci, p, cs);
        else if (dcache_patch(ino, ci, off, p, n) == 0)
            rc = 0;
        else
            rc = dcache_load_and_patch(ino, ci, off, p, n, cs);
        if (rc == -ENOMEM) /* no write-back fallback; the chunks before it are stored: the short count */
            return pos > offset ? (int)(pos - offset) : rc;
        if (rc != 0)
            return -1;
        dcache_note_size(ino, pos + n);
        pos += n;
        p += n;
        remaining -= n;
    }
    return 0;
}

int efs_dcache_try_patch(efs_ino_t ino, uint64_t offset, uint32_t len,
                         const uint8_t *src)
{
    int slot = write_accept_begin(ino);
    if (slot < 0)
        return slot;
    int rc = dcache_try_patch_run(ino, offset, len, src);
    write_accept_end(slot);
    return rc;
}

static int dcache_patch_sparse(efs_ino_t ino, uint32_t ci, uint32_t off,
                               const uint8_t *src, uint32_t len)
{
    if (!src || !len)
        return -1;
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(s);
    __attribute__((cleanup(dcache_own_unused))) uint64_t *own = NULL;
    struct dcache_ent *e;
again:
    pthread_mutex_lock(mu);
    e = dcache_find(s, ino, ci);
    if (e && e->data && off + len <= e->len) {
        if (!e->own && !own) {
            uint32_t elen = e->len;
            pthread_mutex_unlock(mu);
            if (!(own = dcache_own_new(elen)))
                return -ENOMEM;
            goto again;
        }
        dcache_own_give(e, &own);
        memcpy(e->data + off, src, len);
        if (!e->dirty) {
            dcache_set_dirty(e, s);
            dcache_pin_add(e);
            dcache_note_dirty_bytes((int64_t)e->len);
        }
        /* A published cached chunk stays have_base=1 so the next close
         * PUTs it without GET. Ranges stay even then — STALE retry
         * overlays them onto a fresh base. */
        dcache_add_range(e, off, len);
        DTRACE(e, "patch-sparse off=%u len=%u", off, len);
        pthread_mutex_unlock(mu);
        efs_rdcache_invalidate(ino, ci);
        return 0;
    }
    pthread_mutex_unlock(mu);
    return -1;
}

/* Take ownership of a pool-allocated assemble buffer. Caller must not free
 * `chunk` after success. */
static int dcache_take(struct dcache_ent *e, efs_ino_t ino, uint32_t ci,
                       uint8_t *chunk, uint32_t chunk_size)
{
    if (efs_writer_state_owned(e->writer))
        return EFS_ERR_BUSY;
    efs_writer_state_free(e->writer);
    e->writer = NULL;
    int was_dirty = e->dirty && e->data;
    if (e->data)
        DTRACE(e, "take-REPLACE was_dirty=%d", was_dirty);
    if (!e->data)
        e->room_noted = 0; /* a new body; a replaced one keeps what it was */
    if (e->data && e->data != chunk)
        efs_buf_free(e->data, e->len);
    e->data = chunk;
    e->body_gen = e->body_base = 0; /* K500: dcache_apply_init() labels it */
    e->cut = 0;
    e->len = chunk_size;
    if (e->ino != ino || e->ci != ci) {
        e->wend = 0;
        e->unreserved = 0;
    }
    e->ino = ino;
    e->ci = ci;
    dcache_set_dirty(e, dcache_slot(ino, ci));
    e->have_base = 1;
    e->lazy = 0;
    dcache_own_drop(e);
    e->whole_seq = 0;
    e->sent_whole = e->unheard = 0;
    e->object_gen = 0;
    e->stored_end = 0;
    e->object_delta_off = 0;
    e->object_delta_len = 0;
    e->object_delta_base_n = 0;
    e->object_delta_base_seq = 0;
    ++e->mutation;
    e->recovery_cycles = 0;
    e->pending_seq = 0;
    e->pending_sent = 0;
    efs_wb_cycle_reset(&e->recovery);
    e->img_seq = dcache_seq_now(); /* accepted bytes supersede earlier installs */
    dcache_pin_add(e);
    if (!was_dirty)
        dcache_note_dirty_bytes((int64_t)chunk_size);
    return 0;
}

/* Count a dirty slot that is not in the chunk table yet. Called with no
 * dcache mutex held. idx then dcache is the order the flush path uses. */
static void dcache_account_extra(efs_ino_t ino, uint32_t ci)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(s);

    /* K224: idx_mu is held until the row is counted; the lookup walks the table. */
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    if (efs_export_get_chunk(&g_client.export, ino, ci, NULL) != 0) {
        pthread_mutex_lock(mu);
        struct dcache_ent *e = dcache_find(s, ino, ci);
        int count = e && !e->present_extra && e->dirty;
        if (count)
            e->present_extra = 1;
        pthread_mutex_unlock(mu);
        if (count)
            efs_export_present_add(&g_client.export, ino, 1, 1);
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);
}

/* The chunk is about to be inserted in the table. Drop the extra count
 * so set_chunk's +1 does not double it. */
void efs_dcache_yield_extra(efs_ino_t ino, uint32_t ci)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(s);
    int had = 0;
    struct dcache_ent *e;

    pthread_mutex_lock(mu);
    e = dcache_find(s, ino, ci);
    if (e && e->present_extra) {
        e->present_extra = 0;
        had = 1;
    }
    pthread_mutex_unlock(mu);
    if (had)
        efs_export_present_add(&g_client.export, ino, 1, -1);
}


/* Like dcache_store, but `chunk` is stolen on success (not copied). */
static void dcache_apply_init(struct dcache_ent *e,
                              const struct dcache_init *in)
{
    if (!in)
        return;
    if (in->full) {
        e->wend = e->len;
        e->have_base = 1;
        e->lazy = 0;
        e->cut = 0;
        dcache_own_drop(e);
        e->base_gen = EFS_CHUNK_BASE_UNCOND; /* UNCOND-OK: a whole-chunk write */
        e->body_gen = e->body_base = 0;
        e->image_epoch = efs_client_epoch_get(e->ino);
        e->whole_seq = dcache_seq_now() + 1;
        e->sent_whole = e->unheard = 0;
        return;
    }
    e->have_base = in->have_base;
    e->lazy = !in->have_base && in->lazy;
    /* UNCOND publishes the slot's image as the whole chunk with no CAS and
     * no merge-base fetch. A slot keeps it after its full-chunk body was
     * published and dropped (D23); a partial load onto that slot must
     * never inherit it, with or without a base. Without a base (evicted
     * map) the image is zeros + range (closure C1: 57% of 2,000 evicted
     * files lost a chunk). With a base, the base came from the local chunk
     * entry, which the write path never refreshes: a stale entry (a peer's
     * newer object, or a GETCHUNKS that reinstalled the fence-masked
     * pre-truncate row) loads old bytes or zeros, and UNCOND published them
     * over the committed chunk (W148/K8, 2026-10-22: every bad chunk was
     * zeros + one overwrite's bytes after a truncate(0) rewrite). The base
     * generation makes the flush pull the row, fetch it and overlay only
     * this write's ranges, under a CAS on what it fetched. */
    e->base_gen = in->have_base ? in->base_gen : 0;
    e->body_gen = e->base_gen;
    e->body_base = 0;
    dcache_own_drop(e);
    dcache_own_give(e, in->own);
    dcache_add_range(e, in->off, in->len);
    if (e->lazy)
        DTRACE(e, "lazy-store off=%u len=%u", in->off, in->len);
}

static int dcache_store_owned_locked(efs_ino_t ino, uint32_t ci, uint8_t *chunk,
                              uint32_t chunk_size,
                              const struct dcache_init *in)
{
    if (!chunk || !chunk_size)
        return EFS_ERR_INVAL;
    if (in && !in->full && !(in->own && *in->own))
        return -ENOMEM; /* before the entry changes */
    uint32_t s = dcache_slot(ino, ci);
    struct dcache_ent *e = dcache_find_meta(s, ino, ci); /* see dcache_store */
    if (e) {
        int rc = dcache_take(e, ino, ci, chunk, chunk_size);
        if (rc == 0)
            dcache_apply_init(e, in);
        return rc;
    }
    struct dcache_ent *head = &g_dcache.e[s];
    if (!head->ino && !head->dirty && !head->data) {
        int rc = dcache_take(head, ino, ci, chunk, chunk_size);
        if (rc == 0)
            dcache_apply_init(head, in);
        return rc;
    }
    int reused = 0;
    struct dcache_ent *n = dcache_chain_reuse(s);
    if (n)
        reused = 1;
    else
        n = efs_buf_metadata_alloc(sizeof(*n));
    if (!n) {
        return EFS_ERR_NOMEM;
    }
    int rc = dcache_take(n, ino, ci, chunk, chunk_size);
    if (rc != 0) {
        if (!reused)
            efs_buf_metadata_free(n, sizeof(*n));
        return rc;
    }
    dcache_apply_init(n, in);
    if (!reused) {
        n->next = head->next;
        head->next = n;
        dcache_index_set(g_dcache.chain_slots, s);
    }
    return 0;
}

/* A private candidate is not accepted until body and sidecar install together.
 * Existing legacy dirty bytes cannot be retroactively assigned new authority. */
static int efs_dcache_admit_lane_write_run(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *view, uint32_t off,
    const uint8_t *src, uint32_t len)
{
    if (!view || !ino || !generation || !src || !len ||
        off>=view->chunk_size || len>view->chunk_size-off) return EFS_ERR_INVAL;
    struct efs_msg_lane_writer_view request={ino,generation,ci,view->chunk_size};
    int rc=efs_lane_writer_view_reply_valid(&request,view);
    if (rc!=EFS_OK) return rc;
    rc=efs_dcache_write_lane_run(ino,generation,ci,view,off,src,len);
    if (rc!=EFS_ERR_BUSY) return rc;
    uint32_t slot=dcache_slot(ino,ci);pthread_mutex_t *mu=dcache_mu(slot);
    pthread_mutex_lock(mu);
    struct dcache_ent *e=dcache_find_meta(slot,ino,ci);
    int available=dcache_typed_admission_idle(e,ino,generation,ci);
    pthread_mutex_unlock(mu);
    if (!available) return EFS_ERR_BUSY;
    uint8_t *body=efs_buf_alloc(view->chunk_size);
    if (!body) return EFS_ERR_NOMEM;
    memset(body,0,view->chunk_size);
    struct efs_writer_state *writer=NULL;
    rc=efs_writer_state_write_lane(&writer,view,body,view->chunk_size,off,src,len);
    if (rc==EFS_OK) {
        pthread_mutex_lock(mu);
        e=dcache_find_meta(slot,ino,ci);
        if (!dcache_typed_admission_idle(e,ino,generation,ci)) rc=EFS_ERR_BUSY;
        else rc=dcache_store_owned_locked(ino,ci,body,view->chunk_size,NULL);
        if (rc==EFS_OK) {
            e=dcache_find_meta(slot,ino,ci);e->writer=writer;
            e->have_base=0;dcache_own_drop(e);
            writer=NULL;body=NULL;
        }
        pthread_mutex_unlock(mu);
    }
    if (writer) {
        /* Aborted private candidate: no application write was accepted. */
        writer->ranges.bytes.count=0;
        (void)efs_writer_state_free(writer);
    }
    if (body) efs_buf_free(body,view->chunk_size);
    if (rc==EFS_OK) dcache_account_extra(ino,ci);
    return rc;
}

int efs_dcache_admit_lane_write(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *view, uint32_t off,
    const uint8_t *src, uint32_t len)
{
    int slot = write_accept_begin(ino);
    if (slot < 0) return EFS_ERR_BUSY;
    int rc = efs_dcache_admit_lane_write_run(ino, generation, ci, view, off, src, len);
    write_accept_end(slot);
    return rc;
}

/* Install a freshly loaded+patched chunk, or fold just [off,len) into a
 * chunk another writer dirtied while we were fetching. 0 = new slot
 * (chunk stolen), 1 = folded (chunk freed, existing ranges kept),
 * <0 = error (caller frees chunk). */
static int dcache_merge_owned(efs_ino_t ino, uint32_t ci, uint32_t off,
                              const uint8_t *src, uint32_t len,
                              uint8_t *chunk, uint32_t cs,
                              const struct dcache_init *in)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(s);
    pthread_mutex_lock(mu);
    struct dcache_ent *e = dcache_find(s, ino, ci);
    if (e && dcache_keep_on_drop(e) && e->len >= cs && off + len <= e->len) {
        if (!(in && in->full)) {
            if (in && in->own)
                dcache_own_give(e, in->own);
            if (!e->own) {
                pthread_mutex_unlock(mu);
                return -ENOMEM; /* before the entry changes */
            }
        }
        if (dcache_lazy_open(e) && !(in && in->full) && !dcache_lazy_takes(e, off, len)) {
            /* K274: a second range on an entry whose gaps are zeros. */
            if (in && in->lazy) {
                pthread_mutex_unlock(mu);
                return 2; /* refused: the caller reads the base */
            }
            if (in && in->have_base) {
                /* The base as read, our earlier range over it, this piece over both: what a load would have made. */
                dcache_overlay_own(chunk, e->data, e->own, cs);
                memcpy(chunk + off, src, len);
                memcpy(e->data, chunk, cs);
                e->have_base = 1;
                e->base_gen = e->body_gen = in->base_gen;
                e->body_base = 0;
            }
            e->lazy = 0; /* no base was read (a failed load): sparse, as before */
        }
        if (!e->dirty) {
            dcache_set_dirty(e, s);
            dcache_pin_add(e);
            dcache_note_dirty_bytes((int64_t)e->len);
        }
        memcpy(e->data + off, src, len);
        dcache_add_range(e, off, len);
        dcache_lazy_settle(e);
        if (in && in->full) {
            /* Full bytes and ownership become visible in the same lock hold.
             * Older in-flight images cannot replace this accepted overwrite. */
            dcache_apply_init(e, in);
            e->img_seq = dcache_seq_now();
        }
        DTRACE(e, "merge-fold off=%u len=%u", off, len);
        pthread_mutex_unlock(mu);
        efs_buf_free(chunk, cs);
        efs_rdcache_invalidate(ino, ci);
        return 1;
    }
    /* Keep lookup and installation in one critical section. A second
     * writer may otherwise create ownership between the two lock holds. */
    int rc = dcache_store_owned_locked(ino, ci, chunk, cs, in);
    pthread_mutex_unlock(mu);
    if (rc != 0)
        return rc;
    dcache_account_extra(ino, ci);
    efs_rdcache_invalidate(ino, ci);
    return 0;
}

/* have_base=0 flush must GET a published mapping even when slot base_gen
 * is still 0 (O_APPEND rebuilds a sparse slot after adopt drops the
 * cached chunk). First write of a new chunk has no mapping — stay zeros
 * (W1 leftover GET). Full-chunk overwrite is UNCOND and never merges. */
/* Install the image this flush/replay just PUT (`img` = base + our ranges
 * as of the snapshot) as the slot's have_base image, dcache_mu held. If
 * writes landed since the snapshot (e->dirty), their bytes live only in
 * e->data and are already in e->own; lay every byte of it
 * over img so the result is committed-base + ALL our bytes. Storing img
 * whole here zeroed those late bytes under their own ranges — the next
 * flush then published the zeros (concurrent_appends: 190/200 lines, 20
 * NULs, identical on a peer). Keeping e->data untouched instead left a
 * sparse zeros+ranges image flagged have_base=1. */
static void dcache_install_image(struct dcache_ent *e, uint8_t *img,
                                 uint32_t len, uint64_t seq)
{
    if (!e || !e->data || e->len < len)
        return;
    if (seq && seq <= e->img_seq) {
        /* An older snapshot's PUT finished after a newer one's install
         * (see img_seq). e->data already holds the newer image. */
        DTRACE(e, "install-SKIP-old len=%u seq=%llu img_seq=%llu", len,
               (unsigned long long)seq, (unsigned long long)e->img_seq);
        return;
    }
    DTRACE(e, "install len=%u seq=%llu", len, (unsigned long long)seq);
    if (seq)
        e->img_seq = seq;
    /* A newer snapshot already cleared dirty: bytes patched after this
     * image's copy are in the body and its ranges (kept until commit), not
     * in img. Replacing them left the body without them until the newer
     * PUT installed, and a STALE replay that copied the body in between
     * published the chunk without them (K38 loopback test, Oct 25: a whole
     * 47008-byte record read back as zeros). */
    if (e->dirty || (seq && e->snap_seq > seq)) {
        dcache_overlay_own(img, e->data, e->own, len);
    }
    memcpy(e->data, img, len);
    e->have_base = 1;
    e->lazy = 0;
    /* K500: the image this PUT stored. A failed PUT's image carries 0: the next reader fetches the row. */
    int noted = seq && seq == e->object_seq; /* a span's object is never the row's generation: the base is */
    e->body_gen = noted ? e->object_gen : 0;
    e->body_base = noted && e->object_span_base_gen != EFS_CHUNK_BASE_UNCOND ? e->object_span_base_gen : 0;
}

/* D23 (decided Oct 2 2026): a clean body whose publish has COMMITTED is
 * not kept in the dcache — clean bodies have no budget and no evictor
 * there, so a long append/partial-write stream made RSS track the bytes
 * written. The committed image goes to the rdcache (budgeted, LRU)
 * instead; the slot keeps its body-less node, which names the object
 * for the next snapshot. A later partial write finds the image through
 * dcache_load_and_patch's rdcache probe, else one GET (the table names
 * the committed gen, so the fetch and the CAS base are right).
 *
 * Commit time, not PUT-landed time: between PUT and REPORT the body and
 * e->own are the only record of which bytes are THIS client's, and a
 * STALE on the REPORT (a peer's fold landed in between) is replayed by
 * re-merging exactly those ranges over the committed base. Handing the
 * body over at PUT time left nothing to replay (peer_shared_pwrite ci=1,
 * Oct 2 2026 12:57Z: 30 identical stale-class rounds, no snap-replay).
 * A span-only row has table gen 0 and the rdcache cannot key it
 * (rdcache_map_gen == 0 → refused); a span commit does not move the
 * base (gen 0 here), so span chunks keep their body as before.
 *
 * Returns 1 when the caller must hand `*img` (now detached from the
 * slot) to the rdcache AFTER releasing the slot mutex:
 * efs_rdcache_put_owned takes g_client.idx_mu for the map generation,
 * and efs_client_set_chunk takes a slot mutex under that lock through
 * efs_dcache_yield_extra — putting under the slot lock deadlocked the
 * Oct 2 2026 06:08Z D24 wedge gate (7 FUSE requests waiting, every
 * thread in __lll_lock_wait). Caller holds the slot mutex. */
static int dcache_body_to_rdcache(struct dcache_ent *e, uint8_t **img,
                                  uint32_t *len)
{
    *img = NULL;
    *len = 0;
    if (!e || e->dirty || !e->data || !e->have_base ||
        e->base_gen == EFS_CHUNK_BASE_UNCOND)
        return 0;
    *img = e->data;
    *len = e->len;
    e->data = NULL;
    e->len = 0;
    dcache_own_drop(e);
    DTRACE(e, "to-rdcache len=%u", *len);
    return 1;
}

/* The unlocked half of dcache_body_to_rdcache: the rdcache takes `img`
 * or the caller frees it (a refused put — table gen 0, or a pending
 * way — leaves a body-less node; the next write of the chunk does one
 * GET). */
static void dcache_img_to_rdcache(efs_ino_t ino, uint32_t ci, uint8_t *img,
                                  uint32_t len)
{
    if (img && !efs_rdcache_put_owned(ino, ci, img, len))
        efs_buf_free(img, len);
}

/* Every partial image is rebuilt under fresh lane read authority. Object
 * generation alone cannot validate bytes: a fence can mask the same object
 * without changing its identity. Failures must preserve the local snapshot.
 * base NULL (K274): the snapshot's own range covers the chunk, so no old byte would survive the overlay. The row is
 * still pulled and observed, and no data is read. */
static int dcache_fetch_merge_base(efs_ino_t ino, uint32_t ci, uint8_t *base,
                                    uint32_t len, struct efs_chunk_entry *obs,
                                    int *have_obs)
{
    uint8_t absent = 0;
    uint64_t hint = cbase_hint(ino, ci, 0); /* read first: a commit noted during the pull stays */
    int rc = efs_client_pull_chunks_range_absent(ino, ci, ci + 1, &absent);
    if (rc != EFS_OK)
        return rc;
    if (absent & 1) {
        /* An absent server row can leave our own unreported PUT in the
         * staging table. It is not a committed merge base. */
        (void)cbase_hint(ino, ci, hint); /* K190: sent as this image's base it would be refused */
        if (base)
            memset(base, 0, len);
        memset(obs, 0, sizeof(*obs));
        *have_obs = 0;
        return EFS_OK;
    }
    if (!base) {
        memset(obs, 0, sizeof(*obs)); /* as fetch_published_once: one read of the row */
        *have_obs = export_chunk_copy(ino, ci, obs) == 0;
        if (dcache_trace_on())
            fprintf(stderr, "dcache ino=%llu ci=%u base-skip gen=%llx\n", (unsigned long long)ino, ci,
                    (unsigned long long)obs->generation);
        return EFS_OK;
    }
    BASE_STEP(rc, efs_client_fetch_published_chunk_obs(ino, ci, base, len, obs,
                                                       have_obs));
    return rc;
}

/* One disjoint owned range can append a span. Any overlap with a committed
 * span needs a full CAS fold of the freshly fetched image: trimming a covered
 * prefix drops application overwrites in that prefix. */
static void span_of(efs_ino_t ino, uint32_t ci, uint64_t bg, const uint64_t *own,
                    uint32_t len,
                    uint32_t *off, uint32_t *sp)
{
    struct efs_chunk_entry ce;
    *off = 0;
    *sp = 0;
    uint32_t a = 0, n = 0;
    if (bg == EFS_CHUNK_BASE_UNCOND || !dcache_one_run(own, len, &a, &n) || n >= len)
        return;
    if (efs_client_put_stream_crowded(ino, ci))
        return; /* K531: a full image, which can be recorded; a span cannot */
    memset(&ce, 0, sizeof(ce));
    if (export_chunk_copy(ino, ci, &ce) == 0) {
        struct efs_chunk_rec mine = {0};
        uint64_t mine_gen = 0;
        if (ce.ndelta >= EFS_CHUNK_DELTA_MAX)
            return;
        /* W125: a write that takes a packed file past the packing threshold
         * is folded, not spanned: the full CAS fold fetches the packed base,
         * writes an ordinary per-file chunk and its publication releases the
         * packed record. A span would leave the file a hybrid for good (a
         * packed base under per-file spans), since a file above the
         * threshold is never repacked (closure C3, 2026-10-21). */
        if (ci == 0 && ce.packed.segment_id &&
            (uint64_t)a + n > EFS_PACK_THRESHOLD)
            return;
        /* Our unreported local span is not committed coverage. The next
         * snapshot must still include every application byte it owns. */
        if (putid_fill(ino, ci, &mine, NULL) && mine.delta_len)
            mine_gen = mine.chunk_generation;
        for (uint32_t i = 0; i < ce.ndelta; ++i) {
            const struct efs_chunk_delta *d = &ce.deltas[i];
            if (mine_gen && d->generation == mine_gen)
                continue;
            if (d->len && d->off < a + n &&
                a < d->off + d->len)
                return;
        }
    }
    *off = a;
    *sp = n;
}

/* D71/K217: a re-dirtied copy of the chunk that holds the lost byte would store given-up bytes above the size. Zeroes
 * this client's bytes from that byte on and ends its ranges there; a partial body is stored as before, a whole image
 * stops being one (K508, below). 0: nothing of this client's is left below
 * the byte, and the entry is left clean, to be discarded. Every PUT of a cached body asks this before it copies. Caller
 * holds the slot's mutex. */
static int dcache_cut_at_lost(struct dcache_ent *e, uint32_t s)
{
    uint64_t base = (uint64_t)e->ci * data_chunk_size(), lost = efs_client_lost_byte(e->ino);
    /* No byte, one past this entry's end, or the whole chunk past it (a REPORT holds that one). */
    if (lost <= base || lost - base >= e->wend || efs_writer_state_owned(e->writer))
        return 1;
    uint32_t cut = (uint32_t)(lost - base);
    int left = 0;
    if (e->base_gen != EFS_CHUNK_BASE_UNCOND && !e->own) {
        memset(e->data + cut, 0, e->len - cut);
        e->have_base &= e->object_gen != 0; /* K508: with no object either, the cut body is not the chunk's bytes */
        left = 1;
    } else if (e->base_gen == EFS_CHUNK_BASE_UNCOND) {
        /* K508: cut, a whole image is no longer one. Stored with no condition it put zeros over what the store holds
         * past the cut; so only [0, cut) is this mount's from here, and the rest comes from the fetched base. */
        /* With a record and no whole write() pending, the record already says which bytes are this mount's. */
        int all = !e->own || e->whole_seq;
        memset(e->data + cut, 0, e->len - cut);
        e->base_gen = 0;
        e->have_base = 0;
        e->whole_seq = 0;
        if (e->own || (e->own = dcache_own_new(e->len))) {
            if (all)
                dcache_own_mark(e->own, 0, cut, 1), dcache_own_mark(DCACHE_OWN_SINCE(e->own), 0, cut, 1);
        } else { /* no record says which part is this mount's: none of it is stored */
            efs_client_lost_note(e->ino, base, base + cut);
            wb_error_record_lost(e->ino);
        }
    }
    if (e->own) {
        uint32_t a, n;
        for (uint32_t pos = cut; dcache_run(e->own, e->len, pos, &a, &n); pos = a + n)
            memset(e->data + a, 0, n);
        dcache_own_mark(e->own, cut, e->len - cut, 0);
        dcache_own_mark(DCACHE_OWN_SINCE(e->own), cut, e->len - cut, 0);
        left |= dcache_run(e->own, e->len, 0, &a, &n);
    }
    e->wend = cut;
    e->body_gen = e->body_base = 0; /* K500: bytes were zeroed under the label */
    e->cut = 1;
    ++e->mutation;
    if (left)
        return 1;
    e->committed_object = e->object_gen;
    e->committed_seq = e->object_seq;
    if (e->dirty) {
        e->dirty = 0;
        dcache_dirty_unlink(e, s);
        dcache_note_dirty_bytes(-(int64_t)e->len);
    }
    dcache_pin_release(e);
    return 0;
}

/* K508: the cause of the stop's discard; NULL before it. From then on no failed upload is put back as unsaved. */
static const char *g_stop_discarded;

/* Caller holds the slot mutex. The whole part is given up: named, claimed no further, body dropped. Put back, a newer
 * body was cut at the lost byte and stored as a whole image with no condition: zeros over another mount's bytes. */
static void dcache_give_up_at_stop(struct dcache_ent *e, const char *cause)
{
    uint64_t base = (uint64_t)e->ci * data_chunk_size();
    uint32_t wend = e->wend ? e->wend : e->len, stored = e->stored_end < e->wend ? e->stored_end : e->wend;
    if (!e->stop_told) { /* once per part, though several uploads of it may fail */
        e->stop_told = 1;
        fprintf(stderr, "force-discard ino=%llu ci=%u off=0 len=%u cause=%s\n", (unsigned long long)e->ino, e->ci, wend,
                cause);
        if (e->wend) /* K201: no later REPORT claims past what is given up here */
            efs_client_lost_note(e->ino, base + (e->object_gen ? stored : 0), base + e->wend);
    }
    if (e->data && !efs_writer_state_owned(e->writer)) {
        dcache_own_drop(e);
        efs_buf_free(e->data, e->len);
        e->data = NULL;
        e->len = 0;
        e->have_base = 0;
    }
}

static int dcache_stop_refuses(struct dcache_ent *e)
{
    const char *cause = __atomic_load_n(&g_stop_discarded, __ATOMIC_ACQUIRE);
    if (!cause)
        return 0;
    DTRACE(e, "stop-refused");
    if (e->data || e->wend) /* a body evicted meanwhile still has unsaved bytes to name */
        dcache_give_up_at_stop(e, cause);
    return 1;
}

/* W3: steal one dirty (ino,ci) so the PUT can run on the write pipeline
 * (hash+EC+PUT of chunk N+1 while N is in flight). Same dirty-clear and
 * unpublished-base merge as dcache_flush_slot_inner. Returns 1 if *copy_out
 * is set, 0 if that ci is clean, <0 on error. */
static int dcache_steal_dirty_budgeted(efs_ino_t ino, uint32_t ci, uint8_t **copy_out,
                              uint32_t *len_out, uint64_t *bg_out,
                              uint64_t *seq_out, uint32_t *end_out,
                              uint32_t *doff, uint32_t *dlen,
                              struct efs_chunk_entry *obs_out,
                              int *have_obs_out)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_t *io = dcache_io_mu(s);
    pthread_mutex_t *mu = dcache_mu(s);
    struct dcache_ent *e;
    uint8_t *copy;
    uint32_t len;
    int have_base;
    uint64_t bg;

    *copy_out = NULL;
    if (doff)
        *doff = 0;
    if (dlen)
        *dlen = 0;
    if (have_obs_out)
        *have_obs_out = 0;
#if EFS_FAULTS
    (void)u1_fault_hold("take", ino, ci); /* test-only (K225): the body is not yet copied */
#endif
    pthread_mutex_lock(io);
    pthread_mutex_lock(mu);
    for (e = &g_dcache.e[s]; e; e = e->next) {
        if (e->dirty && e->data && e->ino == ino && e->ci == ci)
            break;
    }
    if (!e) {
        pthread_mutex_unlock(mu);
        pthread_mutex_unlock(io);
        return 0;
    }
    if (efs_writer_state_owned(e->writer)) {
        pthread_mutex_unlock(mu);
        pthread_mutex_unlock(io);
        return EFS_ERR_BUSY;
    }
    if (!dcache_cut_at_lost(e, s)) {
        pthread_mutex_unlock(mu);
        pthread_mutex_unlock(io);
        return 0;
    }
    len = e->len;
    have_base = e->have_base;
    bg = e->base_gen;
    uint64_t own_copy[DCACHE_OWN_WORDS];
    const uint64_t *own = NULL;
    if (e->own) {
        memcpy(own_copy, e->own, sizeof(own_copy));
        own = own_copy;
    }
    *seq_out = dcache_seq_next(e);
    *end_out = e->wend;
    /* Keep the authoritative local bytes until REPORT, including full
     * overwrites. The allocator hard bound covers these retained bodies. */
    /* The pool tells a drain copy from a parity fragment by length (bufpool.c BUF_PARITY_RESERVE):
     * a copy is always charged, and sized for the reserve, as a whole chunk. */
    int alloc_rc;
    copy = efs_buf_alloc_result(len > EFS_CHUNK_SIZE / 2 ? len : EFS_CHUNK_SIZE, &alloc_rc);
    if (!copy) {
        pthread_mutex_unlock(mu);
        pthread_mutex_unlock(io);
        return alloc_rc;
    }
    /* Window open before the entry turns clean: until flush_pipe_drain /
     * flush_pipe_add after the PUT, the chunk may be in no dirty set. */
    int window_rc = put_win_open(ino, ci, *seq_out);
    if (window_rc != EFS_OK) {
        efs_buf_free(copy, len > EFS_CHUNK_SIZE / 2 ? len : EFS_CHUNK_SIZE);
        pthread_mutex_unlock(mu);
        pthread_mutex_unlock(io);
        return window_rc;
    }
    memcpy(copy, e->data, len);
    DTRACE(e, "snap-copy");
    e->dirty = 0;
    dcache_dirty_unlink(e, s);
    dcache_note_dirty_bytes(-(int64_t)len);
    ++e->snapshots;
    pthread_mutex_unlock(mu);
    pthread_mutex_unlock(io);
    int merged = 0;
    if (bg != EFS_CHUNK_BASE_UNCOND) {
        merged = 1;
        uint32_t a, n;
        int covered = dcache_one_run(own, len, &a, &n) && !a && n == len; /* K274 */
        uint8_t *base = covered ? NULL : efs_buf_alloc_result(len, &alloc_rc);

        if (!covered && !base) {
            efs_buf_free(copy, len);
            pthread_mutex_lock(mu);
            e = dcache_find(s, ino, ci);
            if (e && e->ino == ino && e->ci == ci && !e->dirty && !dcache_stop_refuses(e) && e->data) {
                dcache_set_dirty(e, s);
                dcache_note_dirty_bytes((int64_t)len);
            }
            put_win_failed(ino, ci); /* K249: before the close, the chunk dirty again or mu held until it is */
            pthread_mutex_unlock(mu);
            dcache_snapshot_done(ino, ci);
            put_win_close(ino, ci);
            report_idle_ask(ino);
            return alloc_rc;
        }
        struct efs_chunk_entry obs;
        int have_obs = 0;

        int fetch_rc = dcache_fetch_merge_base(ino, ci, base, len, &obs,
                                                &have_obs);
        if (fetch_rc != EFS_OK) {
            /* Do not PUT a zero base over a chunk we failed to read. */
            efs_buf_free(base, len);
            efs_buf_free(copy, len);
            pthread_mutex_lock(mu);
            e = dcache_find(s, ino, ci);
            if (e && e->ino == ino && e->ci == ci && !e->dirty && !dcache_stop_refuses(e) && e->data) {
                dcache_set_dirty(e, s);
                dcache_note_dirty_bytes((int64_t)len);
            }
            if (e) /* K490: this failure's verdict, after set_dirty cleared the last one */
                e->base_unread = fetch_rc != EFS_ERR_BUSY && fetch_rc != EFS_ERR_NOMEM;
            put_win_failed(ino, ci); /* K249: before the close, the chunk dirty again or mu held until it is */
            pthread_mutex_unlock(mu);
            dcache_snapshot_done(ino, ci);
            put_win_close(ino, ci);
            report_idle_ask(ino);
            return fetch_rc;
        }
        if (base) {
            dcache_overlay_own(base, copy, own, len);
            memcpy(copy, base, len);
            efs_buf_free(base, len);
        }
        /* The base this image extends is the row the fetch decoded. */
        bg = have_obs ? obs.generation : 0;
        /* No local row = the image was built on zeros. Publish that as
         * an EMPTY observation (n=0, seq=0), never as "no observation":
         * with NULL the PUT read the table again, a window pulled in
         * between named the peer's spans, FOLD_LIST passed and the fold
         * tombstoned a span whose bytes are not in this image (IO-500
         * hard-read, Sep 30: the client-boundary piece of a chunk read
         * as zeros, the rest intact). The server STALEs an empty
         * observation against a row with spans and the replay refetches
         * with the row. */
        if (obs_out && have_obs_out) {
            uint32_t a0 = 0, n0 = 0;
            efs_chunk_own_run(&obs, own && dcache_one_run(own, len, &a0, &n0), &a0, &n0, len);
            *obs_out = obs;
            *have_obs_out = 1;
        }
    }
    if (merged) {
        pthread_mutex_lock(mu);
        e = dcache_find(s, ino, ci);
        if (e && e->ino == ino && e->ci == ci &&
            e->base_gen != EFS_CHUNK_BASE_UNCOND)
            e->base_gen = bg;
        pthread_mutex_unlock(mu);
    }
    *copy_out = copy;
    *len_out = len;
    *bg_out = bg;
    /* D1: a sub-range is a span even with have_base. A full overwrite
     * (span_of returns 0, or dcache_full_overwrite) replaces the chain. */
    if (!dcache_full_overwrite(have_base, bg, own) && doff && dlen)
        span_of(ino, ci, bg, own, len, doff, dlen);
#if EFS_FAULTS
    int held = u1_fault_hold("detached", ino, ci);
    if (held != EFS_OK) {
        pthread_mutex_lock(mu);
        e = dcache_find(s, ino, ci);
        if (e && !e->dirty && !dcache_stop_refuses(e) && e->data) {
            dcache_set_dirty(e, s);
            dcache_note_dirty_bytes((int64_t)len);
        }
        put_win_failed(ino, ci); /* K249: before the close, the chunk dirty again or mu held until it is */
        pthread_mutex_unlock(mu);
        efs_buf_free(copy, len);
        *copy_out = NULL;
        dcache_snapshot_done(ino, ci);
        put_win_close(ino, ci);
        report_idle_ask(ino);
        return held;
    }
#endif
    return 1;
}

static int dcache_steal_dirty(efs_ino_t ino, uint32_t ci, uint8_t **copy_out,
                              uint32_t *len_out, uint64_t *bg_out,
                              uint64_t *seq_out, uint32_t *end_out,
                              uint32_t *doff, uint32_t *dlen,
                              struct efs_chunk_entry *obs_out,
                              int *have_obs_out)
{
    int rc;
    efs_buf_drain_enter();
    rc = dcache_steal_dirty_budgeted(ino, ci, copy_out, len_out, bg_out,
                                      seq_out, end_out, doff, dlen,
                                      obs_out, have_obs_out);
    efs_buf_drain_leave();
    return rc;
}

/* After a pipelined dcache_put_now: keep published bytes as have_base=1
 * (same as flush_slot_inner — dropping the slot made concurrent_appends
 * read zeros). Re-dirty on PUT failure. */
/* 1: the failed PUT is superseded by a newer REPORT seen under the lock; nothing was changed. */
static int dcache_flush_keep(efs_ino_t ino, uint32_t ci, uint8_t *copy,
                             uint32_t len, int put_ok, uint64_t seq)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_t *mu = dcache_mu(s);
    struct dcache_ent *e;

    pthread_mutex_lock(mu);
    e = dcache_find(s, ino, ci);
    if (!put_ok) {
        /* The caller's committed test runs without the lock: a newer REPORT that landed since covers this failure too
         * (as the slot flush's test under its relock). */
        struct dcache_ent *m = dcache_find_meta(s, ino, ci);
        if (seq && m && m->committed_object && m->committed_seq > seq) {
            pthread_mutex_unlock(mu);
            return 1;
        }
        if (e && e->ino == ino && e->ci == ci && !e->dirty && !dcache_stop_refuses(e) && e->data) {
            dcache_set_dirty(e, s);
            dcache_note_dirty_bytes((int64_t)len);
            DTRACE(e, "keep-putfail");
        }
        put_win_failed(ino, ci); /* K249: before the close, the chunk dirty again or mu held until it is */
        pthread_mutex_unlock(mu);
        return 0;
    }
    /* Every snapshot keeps its local body through REPORT. */
    if (e && e->ino == ino && e->ci == ci)
        dcache_install_image(e, copy, len, seq);
    /* PUT is not publication: retain the row pin while the immutable
     * object still needs REPORT. Otherwise an evictor can remove its
     * recovery metadata after the dirty snapshot detaches its marks.
     * dcache_note_committed releases the pin after the matching ACK. */
    pthread_mutex_unlock(mu);
    return 0;
}

/* K102: a flush of (ino, ci) failed with rc. NOT_FOUND (the chunk's merge-base
 * fetch) and STALE (the PUT ticket of a removed FileID is not admitted) are
 * the two answers a removed inode gives; a full member refuses its PUT with
 * QUOTA before it can say so (K176). When a fresh getattr confirms the
 * inode itself is gone (the same rc from a session or ticket lookup is not
 * that), the chunk can never be published: retire its cache entry instead of
 * re-dirtying it for every later pass, and report the loss once through the
 * writeback error that fsync/close return. Any other rc, and a STALE or
 * NOT_FOUND for an inode that still exists, keep the existing retry handling.
 * Returns 1 when retired. Takes no cache locks. */
static int dcache_retire_gone(efs_ino_t ino, uint32_t ci, int rc)
{
    struct efs_inode ri;

    if ((rc != EFS_ERR_NOT_FOUND && rc != EFS_ERR_STALE && rc != EFS_ERR_QUOTA) ||
        efs_client_rpc_getattr(g_client.export_id, ino, &ri) != EFS_ERR_NOT_FOUND)
        return 0;
    dcache_drop_locked(ino, ci, -1);
    if (!efs_wb_inode_stalled(ino))
        (void)wb_error_record_add(ino);
    fprintf(stderr, "dcache-inode-gone ino=%llu ci=%u: removed on the server; its "
            "unpublished bytes are dropped, writeback error recorded\n",
            (unsigned long long)ino, ci);
    return 1;
}

static uint64_t g_puts_done;
uint64_t efs_dcache_puts_done(void)
{
    return __atomic_load_n(&g_puts_done, __ATOMIC_RELAXED);
}

/* Complete one submitted pipeline snapshot. Retirement reports through the
 * inode writeback error; ordinary failure restores retry eligibility. Both
 * paths release the copy before closing the window. Neither publishes REPORT. */
static int dcache_flush_complete(struct chunk_put_job *job, uint8_t **copy,
                                 uint32_t len)
{
    int rc = job->rc;

    if (rc != EFS_OK && dcache_snapshot_committed_after(job->ino, job->ci,
                                                       job->flush_seq))
        rc = EFS_OK; /* a newer ACK, not a dirty body, superseded this failure */
    if (rc != EFS_OK && dcache_retire_gone(job->ino, job->ci, rc))
        rc = EFS_OK;
    else if (dcache_flush_keep(job->ino, job->ci, *copy, len, rc == EFS_OK, job->flush_seq))
        rc = EFS_OK; /* a newer ACK seen under the lock superseded it */
    if (rc == EFS_OK)
        __atomic_add_fetch(&g_puts_done, 1, __ATOMIC_RELAXED);
    efs_buf_free(*copy, len);
    *copy = NULL;
    dcache_snapshot_done(job->ino, job->ci);
    put_win_close(job->ino, job->ci);
    report_idle_ask(job->ino);
    return rc;
}

struct flush_pipe {
    struct chunk_put_job jobs[EFS_WRITE_PIPELINE];
    uint8_t *copies[EFS_WRITE_PIPELINE];
    uint32_t lens[EFS_WRITE_PIPELINE];
    uint32_t n;
    uint32_t ok; /* chunks with nothing left to send: stored, superseded or gone */
    int rc;
    uint32_t added, rc_order;             /* rc is the job added first among the failed */
    uint32_t order[EFS_WRITE_PIPELINE];
    /* K257, once a flush has more than the pipe holds (live): a job is retired as its PUT
     * completes and freed slots are refilled while others still upload. used: the
     * slots a job occupies; ready: those added and not yet queued. */
    int live;
    int put_failed; /* an upload failed: nothing further is queued */
    uint64_t used, ready;
    struct put_batch bp;
};
_Static_assert(EFS_WRITE_PIPELINE <= 64, "flush_pipe.used is a 64-bit slot map");
/* Refills are queued this many at a time: jobs that start together share one
 * ADMIT_BATCH (K32), one by one each costs its own admission entry. */
#define FLUSH_REFILL (EFS_WRITE_PIPELINE / 2)

static int put_pool_ensure(void);
static void put_pool_start(struct chunk_put_job *job, struct put_batch *bp);
static uint64_t put_pool_done(const struct chunk_put_job *jobs, uint64_t used,
                              struct put_batch *bp, int wait);

static void flush_pipe_init(struct flush_pipe *p)
{
    memset(p, 0, sizeof(*p));
}

/* A snapshot that is not sent. Taking it cleared the dirty state: restore retry
 * eligibility, even with a retained body, and close its window. */
static void flush_pipe_unsent(efs_ino_t ino, uint32_t ci, uint8_t *copy,
                              uint32_t len, uint64_t seq)
{
    (void)dcache_flush_keep(ino, ci, copy, len, 0, seq);
    efs_buf_free(copy, len);
    dcache_snapshot_done(ino, ci);
    put_win_close(ino, ci);
    report_idle_ask(ino);
}

static void flush_pipe_retire(struct flush_pipe *p, uint32_t i)
{
    int rc = dcache_flush_complete(&p->jobs[i], &p->copies[i], p->lens[i]);

    p->ok += rc == EFS_OK;
    if (rc == EFS_OK)
        return;
    p->put_failed = 1;
    /* Jobs complete in any order; the result is that of the job added first (rc_order 0: the caller's own error,
     * kept). A real error from another job must not be hidden by a budget cut. */
    int cut = rc == EFS_ERR_DRAIN_BUDGET, had_cut = p->rc == EFS_ERR_DRAIN_BUDGET;
    if (p->rc == EFS_OK || (had_cut && !cut) || (had_cut == cut && p->order[i] < p->rc_order)) {
        p->rc = rc;
        p->rc_order = p->order[i];
    }
}

/* Queue every job not yet queued. The first call (jobs in slots 0..n-1) makes
 * the pipe live; the caller has had put_pool_ensure() succeed. */
static void flush_pipe_start(struct flush_pipe *p)
{
    if (!p->live) {
        pthread_mutex_init(&p->bp.mu, NULL);
        pthread_cond_init(&p->bp.cv, NULL);
        p->bp.remaining = 0;
        p->bp.each = 1;
        memset(&p->bp.cohort, 0, sizeof(p->bp.cohort));
        p->live = 1;
        p->used = p->ready = ~0ull >> (64 - p->n); /* n is 1..64 */
    }
    for (uint32_t i = 0; i < EFS_WRITE_PIPELINE; i++)
        if (p->ready & (1ull << i))
            put_pool_start(&p->jobs[i], &p->bp);
    p->ready = 0;
}

/* Retire every completed job; wait: block until there is at least one. */
static void flush_pipe_reap(struct flush_pipe *p, int wait)
{
    uint64_t done = put_pool_done(p->jobs, p->used & ~p->ready, &p->bp, wait);

    for (uint32_t i = 0; i < EFS_WRITE_PIPELINE; i++) {
        if (!(done & (1ull << i)))
            continue;
        flush_pipe_retire(p, i);
        p->used &= ~(1ull << i);
        p->n--;
    }
}

/* Every job added is retired on return, and no worker holds the pipe. */
static int flush_pipe_drain(struct flush_pipe *p)
{
    if (p->live) {
        for (uint32_t i = 0; p->put_failed && i < EFS_WRITE_PIPELINE; i++) {
            if (!(p->ready & (1ull << i)))
                continue;
            flush_pipe_unsent(p->jobs[i].ino, p->jobs[i].ci, p->copies[i], p->lens[i],
                              p->jobs[i].flush_seq);
            p->ready &= ~(1ull << i);
            p->used &= ~(1ull << i);
            p->n--;
        }
        flush_pipe_start(p);
        while (p->n)
            flush_pipe_reap(p, 1);
        pthread_cond_destroy(&p->bp.cv);
        pthread_mutex_destroy(&p->bp.mu);
        p->live = 0;
    } else if (p->n) { /* never filled the pipe, or no pool: one batch */
        put_pool_run(p->jobs, p->n);
        for (uint32_t i = 0; i < p->n; i++)
            flush_pipe_retire(p, i);
        p->n = 0;
    }
    return p->rc;
}

static int flush_pipe_add(struct flush_pipe *p, efs_ino_t ino, uint32_t ci,
                          uint8_t *copy, uint32_t len, uint64_t bg,
                          uint64_t seq, uint32_t end, uint32_t doff, uint32_t dlen,
                          const struct efs_chunk_entry *obs)
{
    struct chunk_put_job *j;
    uint32_t slot;

    int refuse = 0;
    if (p->n == EFS_WRITE_PIPELINE) { /* another snapshot and no free slot */
        if (!p->live && put_pool_ensure() == 0)
            flush_pipe_start(p);
        if (p->live) {
            while (p->n > EFS_WRITE_PIPELINE - FLUSH_REFILL && p->rc == EFS_OK)
                flush_pipe_reap(p, 1);
            refuse = p->rc != EFS_OK;
        } else { /* no pool: one batch */
            refuse = flush_pipe_drain(p) != EFS_OK;
        }
    } else if (p->live) {
        flush_pipe_reap(p, 0);
        refuse = p->rc != EFS_OK;
    }
    if (refuse) { /* an earlier job failed */
        flush_pipe_unsent(ino, ci, copy, len, seq);
        return p->rc;
    }
    if (p->live)
        for (slot = 0; p->used & (1ull << slot); slot++)
            ;
    else
        slot = p->n;
    j = &p->jobs[slot];
    memset(j, 0, sizeof(*j));
    j->ino = ino;
    j->ci = ci;
    j->flush_put = 1;
    j->flush_buf = copy;
    j->flush_len = len;
    j->flush_base_gen = bg;
    j->flush_seq = seq;
    j->flush_end = end;
    j->flush_delta_off = doff;
    j->flush_delta_len = dlen;
    j->flush_have_obs = obs != NULL;
    if (obs)
        j->flush_obs = *obs;
    j->rc = EFS_ERR_IO;
    p->copies[slot] = copy;
    p->lens[slot] = len;
    p->order[slot] = ++p->added;
    p->n++;
    if (p->live) {
        p->used |= 1ull << slot;
        p->ready |= 1ull << slot;
    }
    if (p->live && p->n == EFS_WRITE_PIPELINE)
        flush_pipe_start(p); /* the refill group is complete */
    return EFS_OK;
}

/* Stop diagnostics: count every unacknowledged body/object, not only
 * entries whose dirty bit survived the PUT snapshot. No I/O under locks. */
static void dcache_log_discard(const struct dcache_ent *e, const char *cause)
{
    uint32_t off = e->object_delta_off;
    uint32_t len = e->object_delta_len ? e->object_delta_len : data_chunk_size();
    uint32_t pos = 0, k = 0;
    int own = dcache_run(e->own, e->len, 0, &off, &len);
    do { /* 32 lines at most: the log stays bounded, and the last one says how many ranges it leaves out */
        uint32_t more = 0;
        char rest[32] = "";
        if (own && k == 31)
            for (uint32_t p = off + len, a, n; dcache_run(e->own, e->len, p, &a, &n); p = a + n)
                more++;
        if (more)
            snprintf(rest, sizeof(rest), " and %u more", more);
        fprintf(stderr, "force-discard ino=%llu ci=%u off=%u len=%u cause=%s%s\n",
                (unsigned long long)e->ino, e->ci, off, len, cause, rest);
        pos = off + len;
    } while (own && ++k < 32 && dcache_run(e->own, e->len, pos, &off, &len));
}

uint64_t efs_dcache_pending_records(const char *discard_cause)
{
    uint64_t n = 0;
    dcache_ensure();
    for (uint32_t s = 0; s < DCACHE_SLOTS; ++s) {
        pthread_mutex_lock(dcache_mu(s));
        for (struct dcache_ent *e = &g_dcache.e[s]; e; e = e->next) {
            if (!e->ino || !dcache_keep_on_drop(e))
                continue;
            ++n;
            if (!discard_cause)
                continue;
            dcache_log_discard(e, discard_cause);
        }
        pthread_mutex_unlock(dcache_mu(s));
    }
    return n;
}

static int dcache_flush_slot_inner_budgeted(uint32_t s, efs_ino_t only_ino, int have_only)
{
    pthread_mutex_t *io = dcache_io_mu(s);
    pthread_mutex_t *mu = dcache_mu(s);
    int rc = EFS_OK;
    /* shard_io -> dcache_mu. Both drop before a fragment GET or PUT:
     * fsync of another file on this shard must not sit out a 30 s
     * recv. The entry is clean (body stolen or dirty cleared) before
     * the drop, so a second flush does not read the same merge base. */
    pthread_mutex_lock(io);
    pthread_mutex_lock(mu);
    struct dcache_ent *e = &g_dcache.e[s];
    while (e) {
        if (!e->dirty || !e->data || (have_only && e->ino != only_ino)) {
            e = e->next;
            continue;
        }
        /* Legacy flush cannot publish an epoch-owned snapshot. */
        if (efs_writer_state_owned(e->writer)) {
            rc = EFS_ERR_BUSY;
            break;
        }
        if (!dcache_cut_at_lost(e, s)) {
            e = e->next;
            continue;
        }
        /* Reclaim (have_only=0) must not GET+PUT an unpublished sparse
         * append chunk. Two such flushes read the same zero base and the
         * last PUT drops the other's ranges (concurrent_appends NULs).
         * Close/fsync pass have_only=1. */
        if (!have_only && !e->have_base) {
            e = e->next;
            continue;
        }
        efs_ino_t ino = e->ino;
        uint32_t ci = e->ci;
        uint32_t len = e->len;
        int have_base = e->have_base;
        uint64_t slot_bg = e->base_gen;
        uint32_t doff = 0, dlen = 0;
        uint64_t own_copy[DCACHE_OWN_WORDS];
        const uint64_t *own = NULL;
        if (e->own) {
            memcpy(own_copy, e->own, sizeof(own_copy));
            own = own_copy;
        }
        uint64_t seq = dcache_seq_next(e);
        uint32_t send = e->wend;
        int full = dcache_full_overwrite(have_base, slot_bg, own);
        uint8_t *copy;
        copy = efs_buf_alloc(len > EFS_CHUNK_SIZE / 2 ? len : EFS_CHUNK_SIZE);
        if (!copy) {
            pthread_mutex_unlock(mu);
            pthread_mutex_unlock(io);
            return EFS_ERR_NOMEM;
        }
        if (put_win_open(ino, ci, seq) != EFS_OK) {
            efs_buf_free(copy, len > EFS_CHUNK_SIZE / 2 ? len : EFS_CHUNK_SIZE);
            pthread_mutex_unlock(mu);
            pthread_mutex_unlock(io);
            return EFS_ERR_NOMEM;
        }
        memcpy(copy, e->data, len);
        DTRACE(e, "snap-inner");
        e->dirty = 0;
        dcache_dirty_unlink(e, s);
        dcache_note_dirty_bytes(-(int64_t)len);
        ++e->snapshots;
        pthread_mutex_unlock(mu);
        pthread_mutex_unlock(io);
        struct efs_chunk_entry merge_obs;
        int merge_have_obs = 0;

        memset(&merge_obs, 0, sizeof(merge_obs));
        if (slot_bg != EFS_CHUNK_BASE_UNCOND) {
            uint32_t a, n;
            int covered = dcache_one_run(own, len, &a, &n) && !a && n == len; /* K274 */
            uint8_t *base = covered ? NULL : efs_buf_alloc(len);
            if (!covered && !base) {
                efs_buf_free(copy, len);
                pthread_mutex_lock(io);
                pthread_mutex_lock(mu);
                e = dcache_find(s, ino, ci);
                if (e && !e->dirty && !dcache_stop_refuses(e)) {
                    dcache_set_dirty(e, s);
                    dcache_note_dirty_bytes((int64_t)len);
                }
                put_win_failed(ino, ci); /* K249: before the close, the chunk dirty again or mu held until it is */
                pthread_mutex_unlock(mu);
                pthread_mutex_unlock(io);
                dcache_snapshot_done(ino, ci);
                put_win_close(ino, ci);
                report_idle_ask(ino);
                return EFS_ERR_NOMEM;
            }
            int rrc = dcache_fetch_merge_base(ino, ci, base, len,
                                               &merge_obs, &merge_have_obs);
            if (rrc != EFS_OK) {
                int retired = dcache_retire_gone(ino, ci, rrc);
                efs_buf_free(base, len);
                efs_buf_free(copy, len);
                pthread_mutex_lock(io);
                pthread_mutex_lock(mu);
                if (retired) { /* K102: nothing left to re-dirty; walk on from the head */
                    (void)dcache_snapshot_done_locked(dcache_find_meta(s, ino, ci)); /* the entry went with the inode */
                    put_win_close(ino, ci);
                    e = &g_dcache.e[s];
                    continue;
                }
                e = dcache_find(s, ino, ci);
                if (e && !e->dirty && !dcache_stop_refuses(e)) {
                    dcache_set_dirty(e, s);
                    dcache_note_dirty_bytes((int64_t)len);
                }
                if (e) /* K490: this failure's verdict, after set_dirty cleared the last one */
                    e->base_unread = rrc != EFS_ERR_BUSY && rrc != EFS_ERR_NOMEM;
                put_win_failed(ino, ci); /* K249: before the close, the chunk dirty again or mu held until it is */
                pthread_mutex_unlock(mu);
                pthread_mutex_unlock(io);
                dcache_snapshot_done(ino, ci);
                put_win_close(ino, ci);
                report_idle_ask(ino);
                return rrc;
            }
            if (base) {
                dcache_overlay_own(base, copy, own, len);
                memcpy(copy, base, len);
                efs_buf_free(base, len);
            }
            slot_bg = merge_have_obs ? merge_obs.generation : 0;
            /* Zero base (no local row) is an empty observation, not
             * none — see dcache_steal_dirty. */
            merge_have_obs = 1;
        }
        uint32_t a0 = 0, n0 = 0;
        efs_chunk_own_run(&merge_obs, own && dcache_one_run(own, len, &a0, &n0), &a0, &n0, len);
        /* D1: a partial write is a span even when this client holds the
         * whole chunk. A full overwrite (UNCOND, no ranges) folds. */
        if (full)
            doff = dlen = 0;
        else
            span_of(ino, ci, slot_bg, own, len, &doff, &dlen);
#if EFS_FAULTS
        t_slot_put = 1;
#endif
#if EFS_FAULTS
        /* K251: the slot PUT held before it is sent (U1 phase "slot-stale"); released with L it answers a retryable STALE and stores nothing. */
        int prc = u1_fault_hold("slot-stale", ino, ci) == EFS_ERR_IO ? EFS_ERR_STALE
                  : dcache_put_now(ino, ci, copy, len, slot_bg, seq, send, doff, dlen,
                                   merge_have_obs ? &merge_obs : NULL);
        t_slot_put = 0;
#else
        int prc = dcache_put_now(ino, ci, copy, len, slot_bg, seq, send, doff,
                                 dlen, merge_have_obs ? &merge_obs : NULL);
#endif
        if (prc != EFS_OK && dcache_snapshot_committed_after(ino, ci, seq))
            prc = EFS_OK;
        int retired = prc != EFS_OK && dcache_retire_gone(ino, ci, prc);
        pthread_mutex_lock(io);
        pthread_mutex_lock(mu);
        /* The put-record (or the re-dirty below on failure) is what the
         * next snapshot reads; either way the window is closed once we
         * hold the locks again. A failed PUT re-dirties under these
         * locks before any snapshot can run. */
        struct dcache_ent *held = dcache_find_meta(s, ino, ci);
        /* K250: this flush's entry is the one of (ino, ci) that still holds its snapshot reference. A drop of the
         * slot's head moves the node behind it into the head and frees it (dcache_drop_locked), so e may be freed
         * memory now, and a node allocated since may sit at its address, also for (ino, ci). Only a removed
         * inode's drop (skip_dirty < 0) frees an entry whose snapshot is outstanding; then held is NULL or a later
         * entry with no snapshot of its own. */
        int ours = held && held->snapshots;
        /* A newer REPORT that landed after the unlocked test above supersedes this failure too: its commit may have
         * freed the body (dcache_note_committed's owns_body does not count snapshots), and the older copy must not
         * come back over the confirmed write as a whole image below. */
        if (prc != EFS_OK && ours && seq && held->committed_object && held->committed_seq > seq)
            prc = EFS_OK;
        /* A failed PUT of newer bytes is re-dirtied only below: no drop then. */
        int drop = dcache_snapshot_done_locked(held);
        if (drop != 2) /* K236: a chunk taken back goes whether its PUT landed or not */
            drop = drop && prc == EFS_OK;
        uint64_t drop_gen = drop ? held->object_gen : 0, drop_seq = drop ? held->object_seq : 0;
        if (prc != EFS_OK && !retired) /* K249: the window closes before the re-mark below, both under io and mu */
            put_win_failed(ino, ci);
        put_win_close(ino, ci);
        /* As report_idle_ask, but under the cache locks: leaf mutexes only, so
         * not meta_flush_enqueue, which takes dirty_mu without a pool. */
        if (g_client.meta_flush_started && !put_win_busy(ino))
            meta_flush_queue(ino, 10);
        if (prc != EFS_OK && !retired) /* under io and mu, so before the re-mark below */
            DTRACE(held, "slot-putfail rc=%d (window closed; marked unsent next)", prc);
        if (retired) { /* K102: the inode is gone; nothing to re-dirty */
            efs_buf_free(copy, len);
            e = &g_dcache.e[s];
            continue;
        }
        if (drop) { /* K217: it takes the slot's mutex itself, and the entry may go: walk on from the head */
            pthread_mutex_unlock(mu);
            pthread_mutex_unlock(io);
            efs_buf_free(copy, len);
            if (drop == 2)
                (void)shared_take_back_chunk(ino, ci);
            else
                dcache_given_up_drop(ino, ci, drop_gen, drop_seq);
            pthread_mutex_lock(io);
            pthread_mutex_lock(mu);
            e = &g_dcache.e[s];
            continue;
        }
        if (!ours) {
            /* K250: dropped (a removed inode, the only drop that frees an entry in upload): no byte comes back. A
             * later entry of (ino, ci), even at e's old address, is not this flush's and keeps what it holds; e is
             * not read, it may be freed. The walk restarts from the head, where every flushed entry is clean. */
            if (prc != EFS_OK && rc == EFS_OK)
                rc = prc;
            efs_buf_free(copy, len);
            if (prc != EFS_OK)
                break; /* a later flush retries, not this walk */
            e = &g_dcache.e[s];
            continue;
        }
        /* K250: held is this flush's entry. It may have moved (a drop of the slot's head copies the node behind it
         * there and frees the old node): it is the same chunk with the same body and snapshot, so it gets what the
         * unmoved node gets below, and the walk goes on after it. */
        e = held;
        if (prc != EFS_OK) {
            if (rc == EFS_OK)
                rc = prc;
            if (full) {
                struct dcache_ent *back = dcache_find_meta(s, ino, ci);
                if (!back || dcache_stop_refuses(back)) {
                    /* K508 */
                } else if (!back->data) {
                    back->data = copy;
                    back->len = len;
                    dcache_set_dirty(back, s);
                    back->have_base = 1;
                    dcache_own_drop(back);
                    back->base_gen = EFS_CHUNK_BASE_UNCOND; /* UNCOND-OK: the failed whole-chunk snapshot */
                    back->whole_seq = dcache_seq_now() + 1;
                    dcache_pin_add(back);
                    dcache_note_dirty_bytes((int64_t)len);
                    copy = NULL;
                } else if (!back->dirty) {
                    /* The full snapshot keeps its body; a refused PUT must
                     * still make it retryable. Never replace bytes a
                     * concurrent writer may own. */
                    dcache_set_dirty(back, s);
                    dcache_note_dirty_bytes((int64_t)back->len);
                }
            } else if (e->ino == ino && e->ci == ci && !e->dirty && !dcache_stop_refuses(e) &&
                       e->data) {
                /* PUT failed: this slot is the only copy. Keep it dirty. */
                dcache_set_dirty(e, s);
                dcache_note_dirty_bytes((int64_t)len);
            }
            efs_buf_free(copy, len);
            e = e->next;
            continue;
        }
        if (e->ino == ino && e->ci == ci && e->data && e->len >= len &&
            (!seq || e->snap_seq <= seq)) {
            /* Keep every snapshot for recovery until matching REPORT.
             * Concurrent dirty ranges remain overlaid on the image. */
            if (e->base_gen != EFS_CHUNK_BASE_UNCOND)
                e->base_gen = slot_bg;
            dcache_install_image(e, copy, len, seq);
        }
        /* A body-less node can be the newer acknowledged watermark. Keep
         * its identity until normal bounded metadata reclamation. Unreported
         * bodies keep their pin; snapshot_done releases only an ACKed owner. */
        efs_buf_free(copy, len);
        e = e->next;
    }
    pthread_mutex_unlock(mu);
    pthread_mutex_unlock(io);
    return rc;
}

static int dcache_flush_slot_inner(uint32_t s, efs_ino_t only_ino, int have_only)
{
    int rc;
    efs_buf_drain_enter();
    rc = dcache_flush_slot_inner_budgeted(s, only_ino, have_only);
    efs_buf_drain_leave();
    return rc;
}

/* The shard lock is taken inside the flush and dropped before the
 * fragment GET and the PUT. Holding it across that GET wedged ll_fsync
 * of every other file on the shard for the recv timeout (12:36Z). */
static int dcache_flush_slot(uint32_t s, efs_ino_t only_ino, int have_only)
{
    return dcache_flush_slot_inner(s, only_ino, have_only);
}

/* Reclaim-all / shutdown: every slot, every inode. The per-inode flush
 * (close, fsync, truncate) is dcache_flush_ino_pass below. */
static int dcache_flush_all_slots(void)
{
    int rc = EFS_OK;
    uint32_t i;

    dcache_ensure();
    /* Reclaim (have_only=0) skips unpublished have_base=0 slots. It
     * takes shard_io only to snapshot a dirty entry, then drops it
     * before the fragment GET. */
    for (i = 0; i < DCACHE_SLOTS; i++) {
        int prc = dcache_flush_slot(i, 0, 0);

        if (prc == EFS_ERR_QUOTA) /* K90: as efs_dcache_drain_pending */
            return prc;
        if (prc != EFS_OK && rc == EFS_OK)
            rc = prc;
    }
    return rc;
}

static int cmp_u32(const void *a, const void *b)
{
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;

    return x < y ? -1 : x > y;
}

/* The dirty chunk indexes of one inode, read from the per-shard dirty
 * lists (W18's index). Every dirty entry is on its list (the reclaim pop
 * claims instead of unlinking), so this is exact at collection time; a
 * write landing after it is the caller's race, as before. Sorted so the
 * PUTs go out in chunk order. Returns the count, or <0 on NOMEM. */
static int dcache_dirty_cis_of(efs_ino_t ino, uint32_t **out)
{
    uint32_t *cis = NULL, n = 0, cap = 0;
    int sh;

    for (sh = 0; sh < DCACHE_SHARDS; sh++) {
        struct dcache_ent *e;

        pthread_mutex_lock(&g_dcache.shard[sh]);
        for (e = g_dcache.dirty_head[sh]; e; e = e->dirty_next) {
            if (e->ino != ino || !e->dirty || !e->data)
                continue;
            if (n == cap) {
                uint32_t ncap = cap ? cap * 2 : 64;
                uint32_t *grown = realloc(cis, (size_t)ncap * sizeof(*cis));

                if (!grown) {
                    pthread_mutex_unlock(&g_dcache.shard[sh]);
                    free(cis);
                    return EFS_ERR_NOMEM;
                }
                cis = grown;
                cap = ncap;
            }
            cis[n++] = e->ci;
        }
        pthread_mutex_unlock(&g_dcache.shard[sh]);
    }
    if (n > 1)
        qsort(cis, n, sizeof(*cis), cmp_u32);
    *out = cis;
    return (int)n;
}

/* K490: set around the flush a truncate runs first: a chunk whose old data cannot be read does not fail it. */
static __thread int t_truncating;

/* The file now ends at `size`: of a body no flush could store, the bytes at and past it are dropped. Those below stay
 * dirty. Caller holds the slot mutex. */
static void dcache_truncate_unread_ent(struct dcache_ent *e, uint32_t s, uint64_t size)
{
    uint64_t base = (uint64_t)e->ci * data_chunk_size();
    uint32_t cut = size > base && size - base < e->len ? (uint32_t)(size - base) : size > base ? e->len : 0;
    if (cut >= e->wend)
        return;
    uint32_t a, n;
    memset(e->data + cut, 0, e->len - cut);
    if (e->own) {
        dcache_own_mark(e->own, cut, e->len - cut, 0);
        dcache_own_mark(DCACHE_OWN_SINCE(e->own), cut, e->len - cut, 0);
    }
    e->wend = cut;
    e->body_gen = e->body_base = 0; /* K500: bytes were zeroed under the label */
    e->cut = 1;
    ++e->mutation;
    if (cut && (!e->own || dcache_run(e->own, e->len, 0, &a, &n)))
        return;
    e->dirty = 0;
    dcache_dirty_unlink(e, s);
    dcache_note_dirty_bytes(-(int64_t)e->len);
    dcache_pin_release(e);
}

static int dcache_truncate_skips(efs_ino_t ino, uint32_t ci)
{
    if (!t_truncating)
        return 0;
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find(s, ino, ci);
    int unread = e && e->dirty && e->data && e->base_unread && !efs_writer_state_owned(e->writer);
    pthread_mutex_unlock(dcache_mu(s));
    return unread;
}

void efs_dcache_truncate_scope(int on)
{
    t_truncating = on;
}

/* K490: after the cut, never before: a refused truncate drops nothing. */
void efs_dcache_truncate_unread(efs_ino_t ino, uint64_t size)
{
    uint32_t *cis = NULL;
    int n = dcache_dirty_cis_of(ino, &cis);
    for (int i = 0; i < n; i++) {
        uint32_t ci = cis[i], s = dcache_slot(ino, ci);
        pthread_mutex_lock(dcache_mu(s));
        struct dcache_ent *e = dcache_find(s, ino, ci);
        if (e && e->dirty && e->data && e->base_unread && !efs_writer_state_owned(e->writer))
            dcache_truncate_unread_ent(e, s, size);
        pthread_mutex_unlock(dcache_mu(s));
        efs_dcache_drop_if_clean(ino, ci);
    }
    free(cis);
}

/* Until Oct 1 2026 this walked ci = 0 .. size/128 KiB from the staged
 * row (one chain walk under two mutexes per chunk, dirty or not) and
 * every slot once the file was 8 GiB; it was 36.9 % of the client's
 * cycles during an ecopy --verify. Now it costs the inode's dirty
 * entries, which at close are the few the writeback did not take. */
static int dcache_flush_ino_pass(efs_ino_t ino, uint32_t max_chunks)
{
    struct flush_pipe pipe;
    uint32_t *cis = NULL;
    int ncis, i;

    dcache_ensure();
    ncis = dcache_dirty_cis_of(ino, &cis);
    if (ncis < 0)
        return ncis;
    if (ncis == 0)
        return EFS_OK;
    flush_pipe_init(&pipe);
    for (i = 0; i < ncis && (!max_chunks || (uint32_t)i < max_chunks) && pipe.rc == EFS_OK; i++) {
        uint32_t ci = cis[i];

        if (efs_client_rpc_deadline_ms() &&
            efs_client_rpc_past_deadline()) {
            pipe.rc = EFS_ERR_BUSY;
            break;
        }
        uint8_t *copy = NULL;
        uint32_t len = 0;
        uint64_t bg = 0, seq = 0;
        uint32_t end = 0, doff = 0, dlen = 0;
        struct efs_chunk_entry obs;
        int have_obs = 0;
        int st = dcache_steal_dirty(ino, ci, &copy, &len, &bg, &seq, &end, &doff,
                                    &dlen, &obs, &have_obs);

        if (st < 0 && dcache_retire_gone(ino, ci, st))
            continue;
        if (st < 0 && dcache_truncate_skips(ino, ci)) /* K490: left dirty; the truncate drops what it cuts */
            continue;
        if (st < 0)
            pipe.rc = st;
        else if (st > 0 &&
                 flush_pipe_add(&pipe, ino, ci, copy, len, bg, seq, end, doff,
                                dlen, have_obs ? &obs : NULL) != EFS_OK)
            break;
    }
    (void)flush_pipe_drain(&pipe);
    free(cis);
    return pipe.rc;
}

/* Pressure publishes a bounded cohort while later writers keep running.
 * Reuse the same snapshot/PUT ownership path and existing pipeline size. Do
 * not wait for unrelated/future PUT windows: REPORT snapshots only completed
 * records; in-flight and failed entries remain charged and indexed. */
int efs_dcache_flush_pressure_ino(efs_ino_t ino)
{
    int previous = efs_buf_pressure_alloc_scope(1);
    int rc = dcache_flush_ino_pass(ino, EFS_WRITE_PIPELINE);
    efs_buf_pressure_alloc_scope(previous);
    return rc;
}

/* Devel's flush of one inode, the first round of efs_dcache_flush_ino. */
static int dcache_flush_ino_devel(efs_ino_t ino)
{
    int rc = dcache_flush_ino_pass(ino, 0);
    int w;

    if (rc != EFS_OK) {
        if (rc != EFS_ERR_DRAIN_BUDGET) /* the writer waits and retries (K170) */
            fprintf(stderr, "dcache-flush-fail ino=%llu stage=put rc=%d\n",
                    (unsigned long long)ino, rc);
        return rc;
    }
    /* Another flusher (reclaim, a second close) may hold this inode's
     * chunks in a PUT window: entry clean, chunk not yet in the dirty
     * set. Wait for those windows; a failed PUT re-dirties the entry, so
     * one more pass picks it up. Then the caller's REPORT snapshot sees
     * every chunk this inode has written. */
    w = put_win_wait(ino, 8000u);
    if (w < 0) {
        fprintf(stderr, "dcache-flush-fail ino=%llu stage=put-window rc=%d\n",
                (unsigned long long)ino, w);
        return w;
    }
    if (w == 1)
        rc = dcache_flush_ino_pass(ino, 0);
    return rc;
}

/* The newest snapshot of (ino, ci) whose PUT is recorded (its object_seq); 0 none. */
static uint64_t dcache_landed_seq(efs_ino_t ino, uint32_t ci)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    uint64_t q = e ? e->object_seq : 0;
    pthread_mutex_unlock(dcache_mu(s));
    return q;
}

/* K249: the entry set. A chunk is dirty or in a window at every instant from its take (the window opens before dirty
 * clears, under the shard mutex) to its PUT's end (a failure counts and re-dirties before its window closes, or under
 * the shard mutex after it). So: the inode's windows, each shard's dirty chunks of the inode under that shard's mutex,
 * the windows again; a failure while capturing adds its chunk (put_win_failed). */
static int dcache_flush_capture(efs_ino_t ino, struct put_win_flush *r)
{
    put_win_flush_add_windows(r);
    for (uint32_t sh = 0; sh < DCACHE_SHARDS; sh++) {
        pthread_mutex_lock(&g_dcache.shard[sh]);
        for (struct dcache_ent *e = g_dcache.dirty_head[sh]; e; e = e->dirty_next)
            if (e->ino == ino && e->dirty && e->data)
                put_win_flush_add(r, e->ci);
        pthread_mutex_unlock(&g_dcache.shard[sh]);
    }
    put_win_flush_add_windows(r);
    return put_win_flush_captured(r);
}

/* K171 rule B: what the owned flush owes chunk ci. 0: nothing (a snapshot taken after the call began, or `need`, is
 * recorded, or nothing is left to copy). 1: unsent, take it. 2: clean, its newest snapshot *w is not recorded: another
 * flusher's upload holds the bytes. force (after that upload was waited for and did not record): mark the body unsent
 * again, as a failed upload does, and answer 1. */
static int dcache_own_look(efs_ino_t ino, uint32_t ci, uint64_t seq0, uint64_t need, int force, uint64_t *w)
{
    uint32_t s = dcache_slot(ino, ci);
    int st = 0;
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    if (!e || e->object_seq > seq0 || (need && e->object_seq >= need)) {
        st = 0;
    } else if (e->dirty && e->data) {
        st = 1;
    } else if (e->data && e->pin_held && e->snap_seq > e->object_seq && !e->taken_back && !e->given_up_seq &&
               !e->stalled && !efs_writer_state_owned(e->writer)) {
        st = 2;
        *w = e->snap_seq;
        if (force) {
            dcache_set_dirty(e, s);
            dcache_note_dirty_bytes((int64_t)e->len);
            DTRACE(e, "own-copy");
            st = 1;
        }
    }
    pthread_mutex_unlock(dcache_mu(s));
    return st;
}

/* K171 rule B (D80): the first round of close()'s and fsync()'s flush, over the entry set only. An unsent chunk is taken
 * as an owned copy; a chunk in another flusher's upload is waited for at that snapshot alone (a later one neither holds
 * nor renews the wait) and copied only when it did not record; then each stored chunk's mark. No wait here covers the
 * file's later uploads, which a rewriter never lets end. */
static int dcache_flush_owned_pass(efs_ino_t ino, struct put_win_flush *r, uint64_t seq0)
{
    struct flush_pipe pipe;
    uint32_t *cis = NULL;
    const char *stage = "put";

    dcache_ensure();
    int n = put_win_flush_keys(r, &cis);
    if (n < 0)
        return n;
    if (n > 1)
        qsort(cis, (size_t)n, sizeof(*cis), cmp_u32);
    flush_pipe_init(&pipe);
    for (int i = 0; i < n && pipe.rc == EFS_OK; i++) {
        uint32_t ci = cis[i];
        uint64_t w = 0;

        if (efs_client_rpc_deadline_ms() && efs_client_rpc_past_deadline()) {
            pipe.rc = EFS_ERR_BUSY;
            break;
        }
        int st = dcache_own_look(ino, ci, seq0, 0, 0, &w);
        if (st == 2) {
            if (flush_pipe_drain(&pipe) != EFS_OK) /* the wait holds no copy of ours */
                break;
            int wr = put_win_wait_marked(ino, ci, w);
            if (wr < 0) {
                stage = "put-window";
                pipe.rc = wr;
                break;
            }
            st = dcache_own_look(ino, ci, seq0, w, 1, &w);
        }
        if (st != 1)
            continue;
        uint8_t *copy = NULL;
        uint32_t len = 0, end = 0, doff = 0, dlen = 0;
        uint64_t bg = 0, seq = 0;
        struct efs_chunk_entry obs;
        int have_obs = 0;

        st = dcache_steal_dirty(ino, ci, &copy, &len, &bg, &seq, &end, &doff, &dlen, &obs, &have_obs);
        if (st < 0 && !dcache_retire_gone(ino, ci, st))
            pipe.rc = st;
        else if (st > 0)
            (void)flush_pipe_add(&pipe, ino, ci, copy, len, bg, seq, end, doff, dlen, have_obs ? &obs : NULL);
        else if (st == 0) /* another flusher took it first: the further rounds look at it, under their bound */
            put_win_flush_again(r, ci);
    }
    (void)flush_pipe_drain(&pipe);
    /* As the further rounds (K249): no error for a chunk set that is stored all the same, e.g. our extra copy failed
     * after the upload it doubled had recorded. */
    if (pipe.rc != EFS_OK && pipe.rc != EFS_ERR_DRAIN_BUDGET) {
        int owed = 0;
        uint64_t w = 0;
        for (int i = 0; i < n && !owed; i++)
            owed = dcache_own_look(ino, cis[i], seq0, 0, 0, &w);
        if (!owed)
            pipe.rc = EFS_OK;
    }
    for (int i = 0; i < n && pipe.rc == EFS_OK; i++) {
        /* a newer upload may be in the table and not yet recorded: no RPC lies between that and its mark */
        uint64_t q = dcache_newest_stored(ino, cis[i]);
        int wr = q ? put_win_wait_marked(ino, cis[i], q) : 0;
        if (wr < 0) {
            stage = "put-window";
            pipe.rc = wr;
        }
    }
    free(cis);
    if (pipe.rc != EFS_OK && pipe.rc != EFS_ERR_DRAIN_BUDGET) /* the writer waits and retries (K170) */
        fprintf(stderr, "dcache-flush-fail ino=%llu stage=%s rc=%d\n", (unsigned long long)ino, stage, pipe.rc);
    return pipe.rc;
}

/* K249: send one chunk again, as one step of dcache_flush_ino_pass. *took: this flush took it; *seq_out: its
 * snapshot. */
static int dcache_flush_ci(efs_ino_t ino, uint32_t ci, int *took, uint64_t *seq_out)
{
    struct flush_pipe pipe;
    uint8_t *copy = NULL;
    uint32_t len = 0, end = 0, doff = 0, dlen = 0;
    uint64_t bg = 0, seq = 0;
    struct efs_chunk_entry obs;
    int have_obs = 0;
    uint64_t w = 0;
    if (put_win_owning()) /* K171 rule B: copy it rather than wait behind a rewriter's uploads */
        (void)dcache_own_look(ino, ci, UINT64_MAX, 0, 1, &w);
    int st = dcache_steal_dirty(ino, ci, &copy, &len, &bg, &seq, &end, &doff, &dlen, &obs, &have_obs);

    *took = st > 0;
    *seq_out = seq;
    if (st < 0)
        return dcache_retire_gone(ino, ci, st) ? EFS_OK : st;
    if (st == 0)
        return EFS_OK;
    flush_pipe_init(&pipe);
    (void)flush_pipe_add(&pipe, ino, ci, copy, len, bg, seq, end, doff, dlen, have_obs ? &obs : NULL);
    (void)flush_pipe_drain(&pipe);
    return pipe.rc;
}

#ifndef EFS_FLUSH_ROUNDS_MS
#define EFS_FLUSH_ROUNDS_MS 8000u /* without a wait scope: no further round starts later than this after round 1 */
#endif

/* The flush of fsync()/close() (K249). Round 1 is the owned pass for close() and fsync() (K171 rule B); for every other
 * caller a pass, the wait for the inode's windows, a pass. Then each
 * chunk of the entry set (dirty or in a window when the call began) whose PUT failed since it was last sent, by any
 * flusher, is sent again by this flush, or waited for in the window of the flusher that took it and looked at again.
 * A chunk leaves the set once a snapshot taken since the call began is stored (object_seq > seq0): it holds the bytes
 * written before the call (writes patch the body in place). That test comes before every error of a further round.
 * Bound before each further round: efs_wait_over (in a scope; or the thread's deadline), and without a scope no further
 * round starts EFS_FLUSH_ROUNDS_MS after round 1. A stored chunk waits only for the PUT that stored it to mark it
 * (put_win_wait_marked): no RPC lies between its record and its mark. NOMEM fails closed. */
int efs_dcache_flush_ino(efs_ino_t ino)
{
    EFS_METRIC_SCOPE(EM_FLUSH);
    struct put_win_flush r;
    const uint64_t seq0 = dcache_seq_now(); /* every snapshot after it holds the bytes written before the call */
    put_win_flush_begin(&r, ino);
    int rc = dcache_flush_capture(ino, &r);
    if (rc == EFS_OK)
        rc = put_win_owning() ? dcache_flush_owned_pass(ino, &r, seq0) : dcache_flush_ino_devel(ino);
    struct efs_wait loop;
    efs_wait_begin(&loop);
    const uint64_t end = efs_wait_now_ms() + EFS_FLUSH_ROUNDS_MS;
    while (rc == EFS_OK) {
        uint32_t ci;
        uint64_t seq;
        int took = 0, w;
        rc = put_win_flush_next(&r, &ci);
        if (rc <= 0)
            break; /* none failed since it was last sent, or NOMEM */
        rc = EFS_OK;
        uint64_t landed = dcache_landed_seq(ino, ci);
        if (landed > seq0) {
            put_win_flush_done(&r, ci);
            /* The PUT that stored it marks it for the REPORT after its record (D2), with no RPC between: wait for
             * that PUT only, not for a later taker's window. */
            w = put_win_wait_marked(ino, ci, landed);
            if (w < 0)
                rc = w;
            continue;
        }
        uint64_t now = efs_wait_now_ms();
        if (efs_wait_over(&loop) || (!efs_wait_current() && now >= end)) {
            fprintf(stderr, "dcache-flush-fail ino=%llu stage=put-retry ci=%u rc=%d\n",
                    (unsigned long long)ino, ci, EFS_ERR_BUSY);
            rc = EFS_ERR_BUSY;
            break;
        }
        rc = dcache_flush_ci(ino, ci, &took, &seq);
        if (rc != EFS_OK && dcache_truncate_skips(ino, ci)) { /* K490: the pass stepped past it; so do the rounds */
            put_win_flush_done(&r, ci);
            rc = EFS_OK;
            continue;
        }
        if (rc == EFS_OK && took && dcache_landed_seq(ino, ci) >= seq) {
            put_win_flush_done(&r, ci);
            continue;
        }
        if (rc == EFS_OK) {
            /* Not taken: clean, so in another flusher's window when the take looked, or stored. Wait for the windows
             * open now; a failure puts the chunk back on the list, and after a wait it is looked at again (a)/(b). */
            now = efs_wait_now_ms(); /* after the take: the wait ends by end */
            w = put_win_wait_ci(ino, ci, now < end ? (unsigned)(end - now) : 0u);
            if (w == 1)
                put_win_flush_again(&r, ci);
            else if (w < 0)
                rc = w;
        }
        if (rc != EFS_OK && dcache_landed_seq(ino, ci) > seq0) {
            rc = EFS_OK; /* stored meanwhile by another flusher: no error for it */
            put_win_flush_again(&r, ci);
        }
    }
    efs_wait_end(&loop, NULL);
    put_win_flush_end(&r);
    return rc;
}

static int cmp_ino(const void *a, const void *b)
{
    efs_ino_t x = *(const efs_ino_t *)a, y = *(const efs_ino_t *)b;

    return x < y ? -1 : x > y;
}

/* Explicit stop is different from pressure reclaim: it must flush new
 * partial chunks too. Reuse the per-inode close/fsync path, which owns merge
 * observations and waits for in-flight PUT windows. One pass over every
 * inode dirty now, without holding cache locks during network I/O; mutations
 * are already quiesced, so a failed PUT's re-dirty is for the next pass.
 * K90: QUOTA ends the pass: no placement is left (put_fragments already
 * placed around every full member it could), so the next inode's PUT would
 * only wait out the same refusal. */
int efs_dcache_drain_pending(void)
{
    efs_ino_t *inodes=NULL;size_t count=0,cap=0;
    dcache_ensure();
    for(uint32_t slot=0;slot<DCACHE_SLOTS;++slot) {
        pthread_mutex_lock(dcache_mu(slot));
        for(struct dcache_ent *e=&g_dcache.e[slot];e;e=e->next) {
            if(!e->ino || !e->dirty || !e->data)continue;
            if(count==cap) {
                size_t ncap=cap?cap*2:64;
                efs_ino_t *grown=realloc(inodes,ncap*sizeof(*inodes));
                if(!grown) {
                    pthread_mutex_unlock(dcache_mu(slot));
                    free(inodes);
                    return EFS_ERR_NOMEM;
                }
                inodes=grown;cap=ncap;
            }
            inodes[count++]=e->ino;
        }
        pthread_mutex_unlock(dcache_mu(slot));
    }
    if(count>1)qsort(inodes,count,sizeof(*inodes),cmp_ino);
    int rc=EFS_OK;
    for(size_t i=0;i<count;++i) {
        if(i && inodes[i]==inodes[i-1])continue;
        if(efs_client_rpc_past_deadline()) {
            rc=EFS_ERR_BUSY;
            break;
        }
        int one=efs_dcache_flush_ino(inodes[i]);
        if(one==EFS_ERR_QUOTA) {
            rc=one;
            break;
        }
        if(rc==EFS_OK && one!=EFS_OK)rc=one;
    }
    free(inodes);
    return rc;
}

/* K90: the stop drain decided these chunks cannot land. Name each one and
 * stop retrying it, so the REPORTs and the flush still ahead of the unmount
 * spend no more PUT waits on them. The application saw the refusal at its
 * fsync or close; this is the mount's own record of it. */
void efs_dcache_discard_dirty(const char *cause)
{
    dcache_ensure();
    __atomic_store_n(&g_stop_discarded, cause, __ATOMIC_RELEASE);
    for (uint32_t s = 0; s < DCACHE_SLOTS; ++s) {
        for (;;) { /* one entry per hold of the unit lock, which comes before the slot's: no REPORT shapes in between */
            struct dcache_ent *e;
            pthread_mutex_lock(&g_unit_mu);
            pthread_mutex_lock(dcache_mu(s));
            for (e = &g_dcache.e[s]; e && !(e->ino && e->dirty); e = e->next)
                ;
            if (!e) {
                pthread_mutex_unlock(dcache_mu(s));
                pthread_mutex_unlock(&g_unit_mu);
                break;
            }
            efs_ino_t ino = e->ino;
            uint32_t ci = e->ci;
            uint64_t at = 0, end = e->wend ? (uint64_t)ci * data_chunk_size() + e->wend : 0;
            dcache_note_dirty_bytes(-(int64_t)e->len);
            dcache_dirty_unlink(e, s);
            e->dirty = 0;
            dcache_pin_release(e);
            dcache_give_up_at_stop(e, cause);
            pthread_mutex_unlock(dcache_mu(s));
            if (unit_kill(ino, ci, &at, &end) && end) /* and a unit goes from its first byte */
                efs_client_lost_note(ino, at, end);
            pthread_mutex_unlock(&g_unit_mu);
        }
    }
}

int efs_dcache_flush_all(void)
{
    return dcache_flush_all_slots();
}

static uint64_t dcache_base_gen_of(efs_ino_t ino, uint32_t ci, uint64_t fallback)
{
    uint32_t s;
    uint64_t g;
    struct dcache_ent *e;

    if (!ino)
        return fallback;
    dcache_ensure();
    s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    e = dcache_find_meta(s, ino, ci);
    g = e ? e->base_gen : fallback;
    pthread_mutex_unlock(dcache_mu(s));
    return g;
}

/* 1 = slot has a PUT object; fills rec nodes/checksums/chunk_generation. */
static int dcache_object_of(efs_ino_t ino, uint32_t ci, struct efs_chunk_rec *rec,
                             uint64_t *seq)
{
    uint32_t s;
    struct dcache_ent *e;
    int hit = 0;

    if (!ino || !rec)
        return 0;
    dcache_ensure();
    s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    e = dcache_find_meta(s, ino, ci);
    /* K201: a published or given-up object is never named again, whatever pins the entry; newer bytes of the chunk
     * wait for their own PUT. */
    if (e && e->object_gen &&
        (e->committed_object != e->object_gen || e->committed_seq != e->object_seq)) {
        memcpy(rec->nodes, e->object_nodes, sizeof(rec->nodes));
        memcpy(rec->checksums, e->object_cks, sizeof(rec->checksums));
        rec->chunk_generation = e->object_gen;
        if (seq) *seq = e->object_seq;
        rec->delta_off = e->object_delta_off;
        rec->delta_len = e->object_delta_len;
        rec->base_gen = e->object_span_base_gen; /* K500: as putid_fill() */
        rec->delta_base_n = e->object_delta_base_n;
        rec->delta_base_seq = e->object_delta_base_seq;
        rec->publish_epoch = e->object_publish_epoch;
        rec->publish_flags = e->object_publish_flags;
        rec->delegation_grant = e->object_delegation_grant;
        rec_ticket(rec, e->object_put_seq, e->object_file_generation,
                   e->object_put_fragment_len, e->object_put_member_mask);
        hit = 1;
    }
    pthread_mutex_unlock(dcache_mu(s));
    return hit;
}

/* K201: the lowest byte of the cached chunk at or past `from` that was accepted and that a REPORT with these records
 * does not publish; UINT64_MAX none. A landed object this REPORT does not carry publishes nothing of its chunk; bytes
 * newer than the landed object begin at its written end. A chunk with neither was published or abandoned.
 * shortcut: a write into a gap below that end, inside one chunk, counts from the end. */
static uint64_t dcache_unpublished_at(const struct dcache_ent *e, uint64_t cs, uint64_t from,
                                      const struct cut_carried *car, uint32_t n)
{
    uint64_t at = (uint64_t)e->ci * cs;
    if (!e->wend || at + e->wend <= from || efs_writer_state_owned(e->writer))
        return UINT64_MAX;
    int newer = e->dirty || (e->snapshots && e->object_seq < e->snap_seq);
    int landed = e->object_gen &&
                 (e->committed_object != e->object_gen || e->committed_seq != e->object_seq);
    int carried = 0;
    if (landed && n) {
        struct cut_carried key = {e->ino, 0, e->ci};
        const struct cut_carried *c = bsearch(&key, car, n, sizeof(*car), cut_carried_cmp);
        carried = c && c->gen == e->object_gen;
    }
    if (!landed || carried) {
        if (!newer)
            return UINT64_MAX;
        if (e->object_gen)
            at += e->stored_end < e->wend ? e->stored_end : e->wend;
    }
    return at > from ? at : from;
}

/* The lowest such byte of ino in [from, upto); car: the file's records in this REPORT, by chunk. Looked up chunk by
 * chunk upward; a longer span with nothing in its first 64 chunks walks the table once. */
static uint64_t dcache_unpublished_from(efs_ino_t ino, uint64_t from, uint64_t upto, const struct cut_carried *car,
                                        uint32_t n)
{
    uint64_t cs = data_chunk_size(), low = UINT64_MAX;
    if (upto <= from)
        return low;
    dcache_ensure();
    uint64_t ci = from / cs, last = (upto - 1) / cs;
    for (unsigned k = 0; k < DCACHE_SHARDS && ci <= last && low == UINT64_MAX; ++k, ++ci) {
        uint32_t s = dcache_slot(ino, (uint32_t)ci);
        pthread_mutex_lock(dcache_mu(s));
        struct dcache_ent *e = dcache_find_meta(s, ino, (uint32_t)ci);
        if (e)
            low = dcache_unpublished_at(e, cs, from, car, n);
        pthread_mutex_unlock(dcache_mu(s));
    }
    int walk = low == UINT64_MAX && ci <= last;
    for (uint32_t sh = 0; walk && sh < DCACHE_SHARDS; ++sh) {
        pthread_mutex_lock(&g_dcache.shard[sh]);
        for (uint32_t w = 0; w < DCACHE_SLOTS / DCACHE_SHARDS / 64; ++w) {
            for (uint64_t bits = g_dcache.pressure_slots[sh][w]; bits; bits &= bits - 1) {
                uint32_t s = (w * 64 + (unsigned)__builtin_ctzll(bits)) * DCACHE_SHARDS + sh;
                for (struct dcache_ent *e = &g_dcache.e[s]; e; e = e->next) {
                    if (e->ino != ino || (uint64_t)e->ci * cs >= low)
                        continue;
                    uint64_t at = dcache_unpublished_at(e, cs, from, car, n);
                    if (at < low)
                        low = at;
                }
            }
        }
        pthread_mutex_unlock(&g_dcache.shard[sh]);
    }
    return low;
}

/* K188: this client's own written end in (ino, ci) as a file offset; 0 none. */
static uint64_t dcache_written_end(efs_ino_t ino, uint32_t ci)
{
    dcache_ensure();
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    uint64_t end = e && e->wend ? (uint64_t)ci * data_chunk_size() + e->wend : 0;
    pthread_mutex_unlock(dcache_mu(s));
    return end;
}

/* K188: the largest such end that no REPORT has applied and that lies in (above, upto]; the caller ignores an
 * end at or below above. Looked up chunk by chunk from upto down, so a stat() beside a streaming write takes one
 * or a few slot locks. A span of more than 64 chunks with nothing in the top 64 walks the table once.
 * shortcut: a file kept that far past the server's size with only low chunks unpublished (cut by another client)
 * pays 64 lookups and the walk per stat until its cached size follows. */
uint64_t efs_client_ino_written_end(efs_ino_t ino, uint64_t above, uint64_t upto)
{
    uint64_t end = 0, cs = data_chunk_size();
    if (upto <= above)
        return 0;
    dcache_ensure();
    uint64_t low = above / cs, ci = (upto - 1) / cs;
    for (unsigned n = 0; n < DCACHE_SHARDS; ++n, --ci) {
        uint32_t s = dcache_slot(ino, (uint32_t)ci);
        pthread_mutex_lock(dcache_mu(s));
        struct dcache_ent *e = dcache_find_meta(s, ino, (uint32_t)ci);
        if (e && e->wend && dcache_keep_on_drop(e))
            end = ci * cs + e->wend;
        pthread_mutex_unlock(dcache_mu(s));
        if (end || ci == low)
            return end;
    }
    for (uint32_t sh = 0; sh < DCACHE_SHARDS; ++sh) {
        pthread_mutex_lock(&g_dcache.shard[sh]);
        for (uint32_t w = 0; w < DCACHE_SLOTS / DCACHE_SHARDS / 64; ++w) {
            for (uint64_t bits = g_dcache.pressure_slots[sh][w]; bits; bits &= bits - 1) {
                uint32_t s = (w * 64 + (unsigned)__builtin_ctzll(bits)) * DCACHE_SHARDS + sh;
                for (struct dcache_ent *e = &g_dcache.e[s]; e; e = e->next)
                    if (e->ino == ino && e->wend && dcache_keep_on_drop(e) &&
                        e->ci * cs + e->wend > end)
                        end = e->ci * cs + e->wend;
            }
        }
        pthread_mutex_unlock(&g_dcache.shard[sh]);
    }
    return end;
}

/* Newest snapshot of the chunk whose PUT landed in its slot or whose REPORT
 * committed; 0 = no slot. */
static uint64_t dcache_object_seq_of(efs_ino_t ino, uint32_t ci)
{
    uint32_t s;
    struct dcache_ent *e;
    uint64_t seq = 0;

    if (!ino)
        return 0;
    dcache_ensure();
    s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    e = dcache_find_meta(s, ino, ci);
    if (e)
        seq = e->object_seq > e->committed_seq ? e->object_seq : e->committed_seq;
    pthread_mutex_unlock(dcache_mu(s));
    return seq;
}

/* K13 ledger sweep: 1 while putid or the dcache slot still names object, so
 * a REPORT may still carry its ticket. Takes the table locks itself. */
int efs_client_put_referenced(efs_ino_t ino, uint32_t ci, uint64_t object)
{
    int hit = 0;
    if (!ino || !object)
        return 0;
    pthread_mutex_lock(&g_putid_mu);
    struct put_id *p = putid_find(ino, ci);
    hit = p && p->gen == object;
    pthread_mutex_unlock(&g_putid_mu);
    if (hit)
        return 1;
    dcache_ensure();
    uint32_t sl = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(sl));
    struct dcache_ent *e = dcache_find_meta(sl, ino, ci);
    hit = e && (e->object_gen == object || e->unheard == object);
    pthread_mutex_unlock(dcache_mu(sl));
    return hit;
}

/* An unanswered whole write remains the exact immutable image in both the
 * cache and the ticket ledger. Dirty/replaced bytes never take this path. */
int efs_client_shared_snapshot_matches(const struct efs_unknown_report *r)
{
    if (!r->object || !r->cache_seq || !r->put_sequence || r->grant)
        return 0;
    uint32_t slot = dcache_slot(r->ino, r->ci);
    pthread_mutex_lock(dcache_mu(slot));
    struct dcache_ent *e = dcache_find_meta(slot, r->ino, r->ci);
    int same = e && !e->dirty && !e->snapshots && !e->stalled && !e->given_up_seq &&
               !efs_writer_state_owned(e->writer) &&
               !e->object_delta_len && e->object_gen == r->object && e->object_seq == r->cache_seq &&
               e->unheard == r->object && e->unheard_put == r->put_sequence && e->unheard_seq == r->cache_seq;
    pthread_mutex_unlock(dcache_mu(slot));
    return same;
}

/* K225: 1 while the chunk still waits for object's verdict: its ticket is not settled, even once given up. */
int efs_client_put_held(efs_ino_t ino, uint32_t ci, uint64_t object)
{
    dcache_ensure();
    uint32_t sl = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(sl));
    struct dcache_ent *e = dcache_find_meta(sl, ino, ci);
    int held = object && e && e->unheard == object;
    pthread_mutex_unlock(dcache_mu(sl));
    return held;
}

/* ---- W77 · atomic publication units (client_internal.h) -------------------
 *
 * A unit is a closed interval of chunk indices of one inode: the chunks of
 * one multi-chunk write request, merged with every unpublished unit they
 * share a chunk with (a write that rewrote a chunk of an older unit must
 * become visible with it). `writers` counts requests still copying into it;
 * `version` changes on every merge, so a REPORT retires only the unit it
 * actually published. Lock order: g_unit_mu, then putid / dcache locks. */
#define UNIT_BUCKETS 256u
struct unit_span {
    uint32_t lo, hi, writers;
    uint64_t version;
    uint32_t dead; /* K201: a chunk of it was given up: no REPORT carries it, every member is discarded */
    uint32_t cut; /* a REPORT has listed its members to discard: they were counted then */
};
struct unit_ino {
    struct unit_ino *next;
    efs_ino_t ino;
    uint32_t n, cap;
    unsigned append_prepared, prepared_refs;
    struct unit_span *span;
};
static struct unit_ino *g_units[UNIT_BUCKETS];
/* K201: dead units, so that a one-chunk write looks for one only while there is one. Written under g_unit_mu. */
static unsigned g_unit_dead;
static pthread_mutex_t g_unit_mu = PTHREAD_MUTEX_INITIALIZER;
/* K171: the REPORTs waiting for writers and the writers waiting at a gate,
 * all under g_unit_mu. */
static struct efs_cv g_unit_cv = EFS_CV_INIT;
static unsigned g_unit_sleepers;
static uint64_t g_unit_gen; /* K237: bumped by whatever may make a held unit whole; see unit_wait_change */
static struct efs_unit_writer *g_unit_writers;
static uint64_t g_unit_writer_seq;
static struct unit_gate *g_unit_gates;
static uint64_t g_unit_version;

/* Caller holds g_unit_mu. */
static struct unit_ino *unit_find(efs_ino_t ino, int create)
{
    struct unit_ino **b = &g_units[(ino * 0x9E3779B97F4A7C15ull) >> 56], *u;

    for (u = *b; u; u = u->next)
        if (u->ino == ino)
            return u;
    if (!create)
        return NULL;
    u = calloc(1, sizeof(*u));
    if (!u)
        return NULL;
    u->ino = ino;
    u->next = *b;
    *b = u;
    return u;
}

static int unit_range(uint64_t offset, uint64_t len, uint32_t *lo, uint32_t *hi)
{
    uint32_t cs = data_chunk_size();

    if (!cs || !len || len > UINT64_MAX - offset)
        return 0;
    *lo = (uint32_t)(offset / cs);
    *hi = (uint32_t)((offset + len - 1) / cs);
    /* One chunk is atomic by its own CAS; past the unit cap is above the
     * atomicity boundary (max_write) and claims nothing. */
    return *hi > *lo && *hi - *lo + 1 <= EFS_PUB_UNIT_MAX;
}

/* Caller holds g_unit_mu. A unit write of a gated file could merge with a
 * held unit; any other write only if it touches one, or ends past the floor of
 * a cut gate. */
static int unit_gated(efs_ino_t ino, uint64_t offset, uint64_t len)
{
    struct unit_gate *up = NULL;

    /* Two REPORTs of one file each have a gate: any cut one refuses. */
    for (struct unit_gate *g = g_unit_gates; g; g = g->next) {
        if (g->ino != ino || (t_gate_seen && g->raised > t_gate_seen))
            continue;
        if (g->cut && len && (offset >= g->floor || len > g->floor - offset))
            return 1;
        up = g;
    }
    if (!up)
        return 0;
    uint32_t lo, hi, cs = data_chunk_size();
    if (unit_range(offset, len, &lo, &hi))
        return 1;
    struct unit_ino *u = unit_find(ino, 0);
    for (uint32_t k = 0; u && cs && len && k < u->n; k++)
        if (u->span[k].lo <= (offset + len - 1) / cs &&
            u->span[k].hi >= offset / cs)
            return 1;
    return 0;
}

/* May run without g_unit_mu (the PUT landing holds dcache_mu). A waiter raises g_unit_sleepers before it reads g_unit_gen
 * (both seq_cst): either it sees this bump, or this sees it asleep (or about to be) and broadcasts, and the condition's own
 * generation (efs_wait_cond) keeps a broadcast between the waiter's look and its sleep from being lost. */
static void unit_wake(void)
{
    __atomic_add_fetch(&g_unit_gen, 1, __ATOMIC_SEQ_CST);
    if (__atomic_load_n(&g_unit_sleepers, __ATOMIC_SEQ_CST))
        efs_cv_broadcast(&g_unit_cv);
}

static void unit_gate_raise(struct unit_gate *g, efs_ino_t ino)
{
    pthread_mutex_lock(&g_unit_mu);
    g->ino = ino;
    g->raised = ++g_unit_raised;
    efs_watch_set(&g->watch, efs_wait_record(), &g_unit_cv);
    g->next = g_unit_gates;
    __atomic_store_n(&g_unit_gates, g, __ATOMIC_RELEASE);
    g->up = 1;
    pthread_mutex_unlock(&g_unit_mu);
}

/* A run of this thread's per-file REPORT holds records behind bytes at or past
 * floor that are not stored (K201). Until that REPORT ends, no new write of the
 * file that ends past floor begins, so that its rounds do not chase them. It
 * only flags the gate: the held loop raises it, for a caller in a wait scope.
 * The lowest floor of the REPORT stands. Call it from the run, with no cache,
 * epoch or buffer mutex held (the table lock may be).
 * shortcut: a single-chunk write already past unit_begin is not waited for and
 * can leave one more round held; register such writers if that uses up rounds. */
static void unit_gate_cut(uint64_t floor)
{
    struct unit_gate *g = t_unit_gate;

    if (!g)
        return;
    pthread_mutex_lock(&g_unit_mu);
    if (!g->cut || floor < g->floor)
        g->floor = floor;
    g->cut = 1;
    pthread_mutex_unlock(&g_unit_mu);
}

/* Caller holds g_unit_mu. */
static void unit_gate_drop_locked(struct unit_gate *g)
{
    struct unit_gate **at = &g_unit_gates;

    if (!g->up)
        return;
    while (*at != g)
        at = &(*at)->next;
    __atomic_store_n(at, g->next, __ATOMIC_RELEASE);
    efs_watch_drop(&g->watch);
    g->up = 0;
    unit_wake();
}

static void unit_gate_drop(struct unit_gate *g)
{
    pthread_mutex_lock(&g_unit_mu);
    unit_gate_drop_locked(g);
    pthread_mutex_unlock(&g_unit_mu);
}

int efs_client_unit_gate_wait(efs_ino_t ino, uint64_t offset, uint64_t len,
                              struct efs_wait *w)
{
    int rc = EFS_OK;

    pthread_mutex_lock(&g_unit_mu);
    while (rc == EFS_OK) {
        if (!unit_gated(ino, offset, len)) {
            /* K439: both write paths dropped their admission credits. Look
             * again under the unit lock, as the discard may already be over.
             * A writer's exit wakes g_unit_cv. A PUT's close wakes its own
             * window, including on failure. Never wait for it under this lock. */
            uint32_t lo = UINT32_MAX, hi = 0;
            int writers = 0;
            (void)unit_range(offset, len, &lo, &hi);
            struct unit_ino *u = unit_find(ino, 0);
            for (uint32_t k = 0; u && k < u->n; k++) {
                const struct unit_span *sp = &u->span[k];
                if (!sp->dead || sp->lo > hi || sp->hi < lo)
                    continue;
                if (sp->writers) {
                    writers = 1;
                    break;
                }
                /* A later upload must not extend this wait. */
                uint64_t mark = put_win_mark();
                for (uint64_t c = sp->lo; c <= sp->hi; c++) {
                    uint32_t ci = (uint32_t)c;
                    if (!put_win_open_in(ino, ci, ci))
                        continue;
                    pthread_mutex_unlock(&g_unit_mu);
                    rc = put_win_wait_ci_mark(ino, ci, mark, EFS_WAIT_B_MS);
                    return rc < 0 ? rc : EFS_OK; /* retry admission from scratch */
                }
            }
            if (!writers)
                break;
        }
        if (!w->since_ms) {
            efs_wait_begin(w);
            t_gate_seen = g_unit_raised;
        }
        struct efs_progress reports;
        efs_progress_set(&reports, &g_unit_cv);
        for (struct unit_gate *g = g_unit_gates; g; g = g->next)
            if (g->ino == ino && g->raised <= t_gate_seen && g->watch.rec)
                efs_progress_merge(&reports, g->watch.rec, &g_unit_cv);
        __atomic_add_fetch(&g_unit_sleepers, 1, __ATOMIC_SEQ_CST);
        rc = efs_wait_cond(w, &g_unit_cv, &g_unit_mu, &reports, 0);
        __atomic_sub_fetch(&g_unit_sleepers, 1, __ATOMIC_SEQ_CST);
    }
    pthread_mutex_unlock(&g_unit_mu);
    return rc;
}

void efs_client_unit_gate_end(struct efs_wait *w)
{
    if (w->since_ms)
        efs_wait_end(w, NULL);
    t_gate_seen = 0;
}

static int unit_chunk_state(efs_ino_t ino, uint32_t ci, uint64_t *object);

/* A unit with no writer whose every chunk is settled with nothing left to publish. Caller holds g_unit_mu. */
static int unit_empty(efs_ino_t ino, const struct unit_span *sp)
{
    int empty = !sp->writers;
    for (uint32_t ci = sp->lo; empty && ci <= sp->hi; ci++) {
        uint64_t object = 0;
        empty = unit_chunk_state(ino, ci, &object) && !object;
    }
    return empty;
}

int efs_client_unit_begin(efs_ino_t ino, uint64_t offset, uint64_t len,
                          struct efs_unit_writer *writer)
{
    uint32_t lo = UINT32_MAX, hi = 0, writers = 1, k; /* empty: overlaps nothing, unless unit_range sets it */
    struct unit_ino *u;
    int grew = 1;
    int unit = unit_range(offset, len, &lo, &hi);

    /* A single-chunk write takes the lock only while some file is gated or a
     * unit is dead. One that misses a gate just raised is held by the next
     * shape, and that gate stays up. */
    if (!unit && !__atomic_load_n(&g_unit_gates, __ATOMIC_ACQUIRE) &&
        !__atomic_load_n(&g_unit_dead, __ATOMIC_ACQUIRE))
        return EFS_OK;
    pthread_mutex_lock(&g_unit_mu);
    if (unit_gated(ino, offset, len)) {
        pthread_mutex_unlock(&g_unit_mu);
        return EFS_ERR_BUSY;
    }
    u = unit_find(ino, unit);
    if (!u) {
        pthread_mutex_unlock(&g_unit_mu);
        return unit ? EFS_ERR_NOMEM : EFS_OK;
    }
    if (unit && u->append_prepared) {
        pthread_mutex_unlock(&g_unit_mu);
        return EFS_ERR_AGAIN;
    }
    /* K201: no write joins a dead unit, which would be discarded with it: publish first, until its members are gone. */
    for (k = 0; k < u->n; ) {
        if (!u->span[k].dead || u->span[k].lo > hi || u->span[k].hi < lo) {
            k++;
        } else if (u->span[k].writers || put_win_open_in(ino, u->span[k].lo, u->span[k].hi)) {
            /* A REPORT cannot finish an in-flight PUT or writer. Hand off
             * to the gate wait before touching any of the new bytes. */
            pthread_mutex_unlock(&g_unit_mu);
            return EFS_ERR_BUSY;
        } else if (unit_empty(ino, &u->span[k])) {
            __atomic_sub_fetch(&g_unit_dead, 1, __ATOMIC_RELEASE);
            u->span[k] = u->span[--u->n];
        } else {
            pthread_mutex_unlock(&g_unit_mu);
            return EFS_ERR_AGAIN;
        }
    }
    if (!unit) {
        pthread_mutex_unlock(&g_unit_mu);
        return EFS_OK;
    }
    while (grew) { /* a widened interval can reach one more unit */
        grew = 0;
        for (k = 0; k < u->n; k++)
            if (u->span[k].lo <= hi && u->span[k].hi >= lo &&
                (u->span[k].lo < lo || u->span[k].hi > hi)) {
                lo = u->span[k].lo < lo ? u->span[k].lo : lo;
                hi = u->span[k].hi > hi ? u->span[k].hi : hi;
                grew = 1;
            }
    }
    if (hi - lo + 1 > EFS_PUB_UNIT_MAX) {
        pthread_mutex_unlock(&g_unit_mu);
        return EFS_ERR_AGAIN;
    }
    for (k = 0; k < u->n; ) {
        if (u->span[k].lo >= lo && u->span[k].hi <= hi) {
            writers += u->span[k].writers;
            u->span[k] = u->span[--u->n];
            continue;
        }
        k++;
    }
    if (u->n == u->cap) {
        uint32_t nc = u->cap ? u->cap * 2 : 4;
        struct unit_span *ns = realloc(u->span, nc * sizeof(*ns));
        if (!ns) {
            pthread_mutex_unlock(&g_unit_mu);
            return EFS_ERR_NOMEM; /* the merged units were dropped: refuse */
        }
        u->span = ns;
        u->cap = nc;
    }
    u->span[u->n++] = (struct unit_span){lo, hi, writers, ++g_unit_version, 0, 0};
    writer->ino = ino;
    writer->seq = ++g_unit_writer_seq;
    writer->rec = efs_wait_record();
    writer->next = g_unit_writers;
    g_unit_writers = writer;
    pthread_mutex_unlock(&g_unit_mu);
    return EFS_OK;
}

void efs_client_unit_end(efs_ino_t ino, uint64_t offset, uint64_t len,
                         struct efs_unit_writer *writer)
{
    uint32_t lo, hi, k;
    struct unit_ino *u;

    if (!unit_range(offset, len, &lo, &hi))
        return;
    pthread_mutex_lock(&g_unit_mu);
    u = unit_find(ino, 0);
    for (k = 0; u && k < u->n; k++)
        if (u->span[k].lo <= lo && u->span[k].hi >= hi && u->span[k].writers) {
            if (--u->span[k].writers == 0)
                efs_buf_pressure_progress();
            break;
        }
    struct efs_unit_writer **at = &g_unit_writers;
    while (*at && *at != writer)
        at = &(*at)->next;
    if (*at) {
        *at = writer->next;
        efs_watch_drop(&writer->watch);
        unit_wake();
    }
    pthread_mutex_unlock(&g_unit_mu);
}

/* A sync REPORT that held a unit back waits for the writers its file (0: any
 * file) has now: a fixed set, so later ones cannot keep it. It follows their
 * records; each one that leaves moves it, and is progress of this operation,
 * which the writes at its gate follow. Without a wait scope it ends at the
 * thread's deadline, and never without one. */
static int unit_wait_idle(efs_ino_t ino)
{
    struct efs_wait w = {0};
    uint32_t had = UINT32_MAX;
    int rc = EFS_OK;

    pthread_mutex_lock(&g_unit_mu);
    uint64_t last = g_unit_writer_seq;
    for (;;) {
        struct efs_progress writers;
        uint32_t left = 0;
        efs_progress_set(&writers, &g_unit_cv);
        for (struct efs_unit_writer *x = g_unit_writers; x; x = x->next) {
            if (x->seq > last || (ino && x->ino != ino))
                continue;
            left++;
            if (!x->rec)
                continue;
            if (!x->watch.rec)
                efs_watch_set(&x->watch, x->rec, &g_unit_cv);
            efs_progress_merge(&writers, x->rec, &g_unit_cv);
        }
        if (!left)
            break;
        if (!w.since_ms) {
            efs_wait_begin(&w);
        } else if (left < had) {
            efs_wait_moved(&w, efs_wait_now_ms());
            efs_wait_event();
        }
        had = left;
        __atomic_add_fetch(&g_unit_sleepers, 1, __ATOMIC_SEQ_CST);
        rc = efs_wait_cond(&w, &g_unit_cv, &g_unit_mu, &writers, 0);
        __atomic_sub_fetch(&g_unit_sleepers, 1, __ATOMIC_SEQ_CST);
        if (rc != EFS_OK)
            break;
    }
    if (w.since_ms)
        efs_wait_end(&w, NULL);
    if (had != UINT32_MAX && rc == EFS_OK)
        efs_wait_event(); /* the last of the set left */
    pthread_mutex_unlock(&g_unit_mu);
    return rc;
}

static uint64_t unit_change_gen(void)
{
    return __atomic_load_n(&g_unit_gen, __ATOMIC_SEQ_CST);
}

/* K237: the held-unit round of a sync REPORT that applied nothing waits here, with no fixed pause: until something that
 * can make a unit whole has happened since `seen` (read before that round's run): a writer ended, a chunk's object
 * landed, a REPORT published a unit, a gate dropped. Returns EFS_OK at once when one already has; EFS_ERR_BUSY only when
 * the wait's own budget is over (the scope's no-progress end, or the thread's deadline): a round that neither waited nor
 * changed anything is not a way out. *w is the caller's, ended by it. */
static int unit_wait_change(uint64_t seen, struct efs_wait *w, int *slept)
{
    int rc = EFS_OK;

    *slept = 0;
    struct efs_progress none;

    pthread_mutex_lock(&g_unit_mu);
    __atomic_add_fetch(&g_unit_sleepers, 1, __ATOMIC_SEQ_CST); /* before the look at g_unit_gen: see unit_wake */
    while (rc == EFS_OK && unit_change_gen() == seen) {
        if (!w->since_ms)
            efs_wait_begin(w);
        efs_progress_set(&none, &g_unit_cv);
        rc = efs_wait_cond(w, &g_unit_cv, &g_unit_mu, &none, 0);
        *slept = 1;
    }
    __atomic_sub_fetch(&g_unit_sleepers, 1, __ATOMIC_SEQ_CST);
    if (rc == EFS_OK && w->since_ms)
        efs_wait_moved(w, efs_wait_now_ms()); /* a change is progress: the no-progress budget starts again */
    pthread_mutex_unlock(&g_unit_mu);
    return rc;
}

int efs_client_unit_wait_writers(efs_ino_t ino)
{
    return unit_wait_idle(ino);
}

/* 1 when (ino, ci) has nothing in motion: no unflushed bytes and no PUT in
 * flight. *object names the newest landed object no REPORT published yet
 * (0: nothing to publish), in report_fill_owned's order. */
static int unit_chunk_state(efs_ino_t ino, uint32_t ci, uint64_t *object)
{
    struct put_id *p;
    struct dcache_ent *e;
    uint64_t gen = 0;
    uint32_t s;
    int settled = 1;

    pthread_mutex_lock(&g_putid_mu);
    p = putid_find(ino, ci);
    if (p && p->gen)
        gen = p->gen;
    pthread_mutex_unlock(&g_putid_mu);
    dcache_ensure();
    s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    e = dcache_find_meta(s, ino, ci);
    if (e) {
        if (e->dirty || e->stalled || e->snap_seq > e->object_seq)
            settled = 0;
        if (!gen && e->object_gen &&
            (e->committed_object != e->object_gen || e->committed_seq != e->object_seq))
            gen = e->object_gen;
    }
    pthread_mutex_unlock(dcache_mu(s));
    *object = gen;
    return settled;
}

static __thread const struct efs_chunk_rec *unit_sort_recs;

static int unit_ord_cmp(const void *a, const void *b)
{
    const struct efs_chunk_rec *x = &unit_sort_recs[*(const uint32_t *)a];
    const struct efs_chunk_rec *y = &unit_sort_recs[*(const uint32_t *)b];
    if (x->ino != y->ino)
        return x->ino < y->ino ? -1 : 1;
    return x->chunk_index < y->chunk_index ? -1 : x->chunk_index > y->chunk_index;
}

/* Sorted position of (ino run [a, b), ci), or -1. */
static int64_t unit_rec_find(const struct efs_chunk_rec *crecs, const uint32_t *ord,
                             uint32_t a, uint32_t b, uint32_t ci)
{
    while (a < b) {
        uint32_t m = a + (b - a) / 2;
        uint32_t c = crecs[ord[m]].chunk_index;
        if (c == ci)
            return m;
        if (c < ci)
            a = m + 1;
        else
            b = m;
    }
    return -1;
}

/* Shape a built REPORT into units: a unit whose chunks are all settled and
 * whose records name each chunk's newest landed object goes as adjacent
 * records joined by EFS_CHUNK_REC_F_UNIT_NEXT; any other unit is held back
 * whole (appended to *held, for the caller to re-mark) and a later REPORT
 * carries it. Records outside units keep their order. *sent lists the
 * units carried. NOMEM leaves the REPORT untouched and fails it. */

static int report_units_shape(struct efs_chunk_rec *crecs, uint64_t *cseq, uint32_t *pcn,
                              struct unit_sent **sent, uint32_t *nsent,
                              struct report_held **held, uint32_t *nheld)
{
    /* K190 piece C (K230): a REPORT carries the records of whole files up to this many, and the files after them wait
     * for the next REPORT (a file always goes whole, the first even above it). A unit's sets are decided within 5 s of
     * the REPORT's mint (K219): 768 records took 3.1 to 4.2 s on intel2, which costs 4 to 5 ms a record (fcstor009
     * 0.6 ms); the send budget is 8 s. Unbounded, a drain of 1,024 or 1,300 files took 8 to 20 s in one REPORT. */
    enum { REPORT_UNIT_RECORDS_MAX = 768 };
    uint32_t cn = *pcn, *ord, *tag, nunits = 0, out = 0, i, nrecs = 0;
    struct efs_chunk_rec *rec_out = NULL;
    uint64_t *seq_out = NULL;
    int rc = EFS_OK;

    *nsent = 0;
    if (!cn)
        return EFS_OK;
    /* Linearize the no-unit decision with unit creation and gate release.
     * Empty prepared rows do not need shaping; unrelated inodes do not
     * either. Keep all rows with spans on the full path, even when none
     * overlaps a record: it also retires idle, already-published spans. */
    pthread_mutex_lock(&g_unit_mu);
    for (i = 0; i < cn; i++) {
        struct unit_ino *u = unit_find(crecs[i].ino, 0);
        if (u && u->n)
            break;
    }
    if (i == cn) {
        for (i = 0; i < cn; i++)
            crecs[i].publish_flags &= ~EFS_CHUNK_REC_F_UNIT_NEXT;
        if (t_unit_gate && !t_unit_gate->cut)
            unit_gate_drop_locked(t_unit_gate);
        pthread_mutex_unlock(&g_unit_mu);
        return EFS_OK;
    }
    pthread_mutex_unlock(&g_unit_mu);
    ord = malloc((size_t)cn * sizeof(*ord));
    tag = calloc(cn, sizeof(*tag)); /* 0 outside, 1 held, 2+k unit k */
    if (!ord || !tag) {
        free(ord);
        free(tag);
        return EFS_ERR_NOMEM;
    }
    for (i = 0; i < cn; i++) {
        ord[i] = i;
        crecs[i].publish_flags &= ~EFS_CHUNK_REC_F_UNIT_NEXT;
    }
    unit_sort_recs = crecs;
    qsort(ord, cn, sizeof(*ord), unit_ord_cmp);
    pthread_mutex_lock(&g_unit_mu);
    int gate_held = 0; /* a unit of the gated file is held back */
    for (uint32_t a = 0, b; a < cn && rc == EFS_OK; a = b) {
        efs_ino_t ino = crecs[ord[a]].ino;
        struct unit_ino *u = unit_find(ino, 0);
        for (b = a + 1; b < cn && crecs[ord[b]].ino == ino; b++)
            ;
        int counted = 0; /* this file's units are among the REPORT's */
        for (uint32_t k = 0; u && k < u->n && rc == EFS_OK; ) {
            struct unit_span *sp = &u->span[k];
            int whole = sp->writers == 0 && !sp->dead, any = 0;
            uint32_t t = 1;
            for (uint32_t ci = sp->lo; ci <= sp->hi; ci++) {
                int64_t j = unit_rec_find(crecs, ord, a, b, ci);
                uint64_t object = 0;
                any |= j >= 0;
                if (!unit_chunk_state(ino, ci, &object) ||
                    (j >= 0 ? crecs[ord[j]].chunk_generation != object : object != 0))
                    whole = 0;
            }
            if (!any) {
                if (whole) { /* published (or gone) and idle: retire it */
                    u->span[k] = u->span[--u->n];
                    continue;
                }
                k++;
                continue;
            }
            if (whole && !counted && nrecs && nrecs + (b - a) > REPORT_UNIT_RECORDS_MAX) {
                whole = 0;
                t_shape_capped = 1;
            }
            if (!whole && !sp->dead && t_unit_gate && ino == t_unit_gate->ino)
                gate_held = 1;
            if (whole) {
                if (!counted)
                    nrecs += b - a;
                counted = 1;
                struct unit_sent *ns = realloc(*sent, (*nsent + 1) * sizeof(*ns));
                if (!ns) {
                    rc = EFS_ERR_NOMEM;
                    break;
                }
                *sent = ns;
                ns[(*nsent)++] = (struct unit_sent){ino, sp->lo, sp->hi, sp->version};
                t = 2 + nunits++;
            }
            for (uint32_t ci = sp->lo; ci <= sp->hi; ci++) {
                int64_t j = unit_rec_find(crecs, ord, a, b, ci);
                if (j >= 0)
                    tag[ord[j]] = t;
            }
            k++;
        }
    }
    if (t_unit_gate && !t_unit_gate->cut && !gate_held && rc == EFS_OK)
        unit_gate_drop_locked(t_unit_gate); /* later writes: the next REPORT */
    pthread_mutex_unlock(&g_unit_mu);
    if (rc == EFS_OK) {
        rec_out = malloc((size_t)cn * sizeof(*rec_out));
        seq_out = malloc((size_t)cn * sizeof(*seq_out));
        if (!rec_out || !seq_out)
            rc = EFS_ERR_NOMEM;
    }
    for (i = 0; rc == EFS_OK && i < cn; i++) {
        if (tag[i] == 1) {
            struct report_held *nh = realloc(*held, (*nheld + 1) * sizeof(*nh));
            if (!nh) {
                rc = EFS_ERR_NOMEM;
                break;
            }
            *held = nh;
            nh[(*nheld)++] = (struct report_held){crecs[i].ino, crecs[i].chunk_index, 0, 0};
        }
    }
    if (rc != EFS_OK) {
        free(rec_out);
        free(seq_out);
        free(ord);
        free(tag);
        *nsent = 0;
        return rc;
    }
    for (i = 0; i < cn; i++)
        if (!tag[i]) {
            rec_out[out] = crecs[i];
            seq_out[out++] = cseq[i];
        }
    /* Units are disjoint intervals per inode: in (ino, ci) order each one
     * is one run of records. */
    for (i = 0; i < cn; i++) {
        uint32_t x = ord[i];
        if (tag[x] < 2)
            continue;
        rec_out[out] = crecs[x];
        seq_out[out] = cseq[x];
        if (i + 1 < cn && tag[ord[i + 1]] == tag[x])
            rec_out[out].publish_flags |= EFS_CHUNK_REC_F_UNIT_NEXT;
        out++;
    }
    memcpy(crecs, rec_out, (size_t)out * sizeof(*crecs));
    memcpy(cseq, seq_out, (size_t)out * sizeof(*cseq));
    free(rec_out);
    free(seq_out);
    free(ord);
    free(tag);
    *pcn = out;
    return EFS_OK;
}

/* After a successful REPORT: retire the units it carried, unless a write
 * merged into one since (that unit now also holds unpublished bytes). */
static void report_units_published(const struct unit_sent *sent, uint32_t nsent)
{
    pthread_mutex_lock(&g_unit_mu);
    unit_wake();
    for (uint32_t i = 0; i < nsent; i++) {
        struct unit_ino *u = unit_find(sent[i].ino, 0);
        for (uint32_t k = 0; u && k < u->n; k++)
            if (u->span[k].version == sent[i].version && !u->span[k].writers && !u->span[k].dead) {
                u->span[k] = u->span[--u->n];
                break;
            }
    }
    pthread_mutex_unlock(&g_unit_mu);
}

/* Held-back records go back to the dirty set, with their inode's size; those marked gone are discarded. Returns the
 * count marked again. Outside the snapshot lock, inside the REPORT's publication of the file. */
static uint32_t report_units_remark(const struct report_held *held, uint32_t nheld)
{
    uint32_t left = 0, chunks = 0, kept = 0;
    uint64_t bytes = 0;
    int past = 0;
    for (uint32_t i = 0; i < nheld; i++) {
        efs_ino_t ino = held[i].ino;
        past |= held[i].gone;
        if (!held[i].gone || !report_drop_chunk(ino, held[i].ci, (held[i].gone == 2) + held[i].first, &chunks, &bytes, &kept)) {
            efs_client_mark_chunk_dirty(ino, held[i].ci);
            efs_client_mark_ino_dirty(ino);
            left++;
        }
        if (i + 1 < nheld && held[i + 1].ino == ino)
            continue;
        if (past) {
            report_drop_rest(ino, &chunks, &bytes, &kept);
            efs_client_map_opened(ino); /* the rows forgotten above are asked for again, cached entry or not */
        }
        if (chunks || kept) {
            fprintf(stderr, "report-drop ino=%llu lost=%lld chunks=%u bytes=%llu kept=%u: of a given-up write, "
                    "discarded; writeback error\n", (unsigned long long)ino,
                    (long long)efs_client_lost_byte(ino), chunks, (unsigned long long)bytes, kept);
        }
        chunks = kept = 0;
        bytes = 0;
        past = 0;
    }
    return left;
}

/* Append admission has no fallible operation after the owner grants an
 * offset. Reserve bodies and sidecars for the worst alignment, exclude body
 * writers and REPORT only during each reserve attempt, and install sparse
 * ranges without fetching a base. Flush/read merge those ranges with the
 * authoritative base, exactly as other have_base=0 cache entries do. */
struct efs_append_stage {
    efs_ino_t ino;
    size_t size;
    uint32_t cs, count;
    int slot;
    struct unit_ino *unit;
    uint8_t **body;
    struct dcache_ent **node;
    uint64_t **own; /* K474: taken before the reservation, as the bodies are */
};

void efs_client_append_stage_leave(struct efs_append_stage *p)
{
    if (!p || p->slot < 0) return;
    pthread_mutex_lock(&g_unit_mu);
    p->unit->append_prepared = 0;
    pthread_mutex_unlock(&g_unit_mu);
    pub_release(p->slot);
    p->slot = -1;
}

void efs_client_append_stage_free(struct efs_append_stage *p)
{
    if (!p) return;
    efs_client_append_stage_leave(p);
    pthread_mutex_lock(&g_unit_mu);
    if (p->unit && --p->unit->prepared_refs == 0 && !p->unit->n &&
        !p->unit->append_prepared) {
        /* Other prepared stages retain pointers across unlocks. Empty rows
         * can be reclaimed only after their last preparation is released. */
        struct unit_ino **link = &g_units[(p->ino * 0x9E3779B97F4A7C15ull) >> 56];
        while (*link != p->unit) link = &(*link)->next;
        *link = p->unit->next;
        free(p->unit->span);
        free(p->unit);
    }
    pthread_mutex_unlock(&g_unit_mu);
    for (uint32_t i = 0; i < p->count; ++i) {
        if (p->body && p->body[i]) efs_buf_free(p->body[i], p->cs);
        if (p->node && p->node[i]) efs_buf_metadata_free(p->node[i], sizeof(*p->node[i]));
        if (p->own && p->own[i]) efs_buf_record_free(p->own[i], DCACHE_OWN_BYTES);
    }
    free(p->body); free(p->node); free(p->own); free(p);
}

int efs_client_append_stage_alloc(efs_ino_t ino, size_t size, struct efs_append_stage **out)
{
    if (!out) return EFS_ERR_INVAL;
    *out = NULL;
    uint32_t cs = data_chunk_size();
    if (!ino || !size || !efs_chunk_size_valid(cs) || size > INT_MAX)
        return EFS_ERR_INVAL;
    struct efs_append_stage *p = calloc(1, sizeof(*p));
    if (!p) return EFS_ERR_NOMEM;
    p->ino = ino; p->size = size; p->cs = cs; p->slot = -1;
    p->count = (uint32_t)((size + cs - 1) / cs) + 1;
    p->body = calloc(p->count, sizeof(*p->body));
    p->node = calloc(p->count, sizeof(*p->node));
    p->own = calloc(p->count, sizeof(*p->own));
    if (!p->body || !p->node || !p->own) goto nomem;
    for (uint32_t i = 0; i < p->count; ++i) {
        p->body[i] = efs_buf_alloc(cs);
        p->node[i] = efs_buf_metadata_alloc(sizeof(*p->node[i]));
        p->own[i] = dcache_own_new(cs);
        if (!p->body[i] || !p->node[i] || !p->own[i]) goto nomem;
        memset(p->node[i], 0, sizeof(*p->node[i]));
    }
    /* Allocate an empty unit slot before any reservation, without changing
     * existing members. No request writer is registered by preparation. */
    pthread_mutex_lock(&g_unit_mu);
    p->unit = unit_find(ino, 1);
    if (p->unit) ++p->unit->prepared_refs;
    if (p->unit && !p->unit->cap) {
        p->unit->span = calloc(1, sizeof(*p->unit->span));
        if (p->unit->span) p->unit->cap = 1;
    }
    int ready = p->unit && p->unit->cap;
    pthread_mutex_unlock(&g_unit_mu);
    if (!ready) goto nomem;
    *out = p;
    return EFS_OK;
nomem:
    efs_client_append_stage_free(p);
    return EFS_ERR_NOMEM;
}

int efs_client_append_stage_enter(struct efs_append_stage *p)
{
    if (!p || p->slot >= 0) return EFS_ERR_INVAL;
    uint64_t end = pub_wait_end_ms();
    pthread_mutex_lock(&g_client.dirty_mu);
    /* K171: queued for the file as a REPORT is: it passes nobody, and no later
     * write passes it. No holder of a slot takes an append stripe. */
    int slot = pub_get_locked(p->ino, 1, end);
    if (slot >= 0) {
        p->slot = slot;
        pub_slots[slot].acceptors = 1;
        pub_slots[slot].exclusive = 1;
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
    if (slot < 0) return EFS_ERR_BUSY;
    pthread_mutex_lock(&g_unit_mu);
    /* A refused earlier write may have left an idle unit with no bytes.
     * REPORT has no chunk records with which to visit it. Retire only units
     * whose every chunk proves settled and has no unpublished object. */
    for (uint32_t k = 0; k < p->unit->n; ) {
        if (unit_empty(p->ino, &p->unit->span[k])) {
            if (p->unit->span[k].dead) __atomic_sub_fetch(&g_unit_dead, 1, __ATOMIC_RELEASE);
            p->unit->span[k] = p->unit->span[--p->unit->n];
        } else ++k;
    }
    int occupied = p->unit->n != 0 || p->unit->append_prepared;
    if (!occupied) p->unit->append_prepared = 1;
    pthread_mutex_unlock(&g_unit_mu);
    if (occupied) {
        pub_release(p->slot); p->slot = -1;
        return EFS_ERR_AGAIN;
    }
    /* Offset is not known yet. Refuse unsupported typed ownership or sparse
     * range overflow anywhere on this inode before the RPC. Body admissions
     * share the exclusive publication slot, so none can appear after this
     * scan. Background snapshots may settle existing bytes but cannot add
     * application ranges or typed ownership. */
    dcache_ensure();
    for (uint32_t sh = 0; sh < DCACHE_SHARDS; ++sh) {
        int conflict = 0;
        pthread_mutex_lock(&g_dcache.shard[sh]);
        for (uint32_t w = 0; w < DCACHE_SLOTS / DCACHE_SHARDS / 64 && !conflict; ++w) {
            uint64_t bits = g_dcache.pressure_slots[sh][w];
            while (bits && !conflict) {
                unsigned bit = (unsigned)__builtin_ctzll(bits);
                uint32_t s = (w * 64 + bit) * DCACHE_SHARDS + sh;
                bits &= bits - 1;
                for (struct dcache_ent *e = &g_dcache.e[s]; e; e = e->next) {
                    if (e->ino == p->ino && (efs_writer_state_owned(e->writer) || e->taken_back ||
                        (e->data && e->len != p->cs) || (e->unreserved && e->wend))) {
                        conflict = 1; break;
                    }
                }
            }
        }
        pthread_mutex_unlock(&g_dcache.shard[sh]);
        if (conflict) { /* a publication of the file resolves it */
            efs_client_append_stage_leave(p);
            return EFS_ERR_AGAIN;
        }
    }
    return EFS_OK;
}

/* K273: the member refuses every publication whose size claim passes an open reservation, the one carrying the
 * append's own bytes too, so once a write() has grown the file past an unpublished append neither can be published.
 * Such a write() publishes first (fuse_unit_begin). The kernel runs one extending write of a file at a time, so no
 * append of this mount is staged between that look and the write. The last chunk of the last append is enough to look
 * at: a REPORT that applies it claims its end, and the member then completes every reservation of this mount up to
 * that size (K194, efs_meta_apply_append_catchup), whatever earlier chunks still wait. */
void efs_client_append_staged(efs_ino_t ino, uint64_t end)
{
    pthread_mutex_lock(&g_size_owed_mu);
    struct size_owed *o = *report_owed_find(ino);
    if (o)
        o->granted = end;
    pthread_mutex_unlock(&g_size_owed_mu);
}

/* A REPORT of this mount applied a size: an append that ends at or below it is stored (K625 reads `granted`). */
void efs_client_append_stored(efs_ino_t ino, uint64_t size)
{
    if (!__atomic_load_n(&g_size_owed_n, __ATOMIC_RELAXED))
        return;
    pthread_mutex_lock(&g_size_owed_mu);
    struct size_owed *o = *report_owed_find(ino);
    if (o && size >= o->granted)
        o->granted = 0;
    pthread_mutex_unlock(&g_size_owed_mu);
}

/* End of the last append staged here and not yet seen published; 0 none. */
uint64_t efs_client_append_granted(efs_ino_t ino)
{
    pthread_mutex_lock(&g_size_owed_mu);
    struct size_owed *o = *report_owed_find(ino);
    uint64_t end = o ? o->granted : 0;
    pthread_mutex_unlock(&g_size_owed_mu);
    return end;
}

/* 1: a write() ending at `end` must publish the file first. */
int efs_client_append_ahead(efs_ino_t ino, uint64_t end)
{
    if (!__atomic_load_n(&g_size_owed_n, __ATOMIC_RELAXED))
        return 0;
    pthread_mutex_lock(&g_size_owed_mu);
    struct size_owed *o = *report_owed_find(ino);
    uint64_t granted = o ? o->granted : 0, object = 0;
    pthread_mutex_unlock(&g_size_owed_mu);
    if (!granted || end <= granted)
        return 0;
    if (!unit_chunk_state(ino, (uint32_t)((granted - 1) / data_chunk_size()), &object) || object)
        return 1;
    pthread_mutex_lock(&g_size_owed_mu);
    o = *report_owed_find(ino);
    if (o && o->granted == granted)
        o->granted = 0; /* published: later writes to its chunk do not count */
    pthread_mutex_unlock(&g_size_owed_mu);
    return 0;
}

void efs_client_append_stage_commit(struct efs_append_stage *p, uint64_t offset, const void *bytes)
{
    /* Owner validates geometry before granting; these are programming and
     * wire-contract invariants, never post-reservation admission checks. */
    if (!p || p->slot < 0 || !bytes ||
        efs_write_extent_valid(offset, p->size, p->cs) != EFS_OK) abort();
    const uint8_t *src = bytes;
    uint64_t pos = offset;
    size_t left = p->size;
    for (uint32_t i = 0; left; ++i) {
        uint32_t ci = (uint32_t)(pos / p->cs), off = (uint32_t)(pos % p->cs);
        uint32_t n = left < p->cs - off ? (uint32_t)left : p->cs - off;
        /* A peer can change EOF up to the successful reserve. Discard clean
         * bytes at the granted offset before adopting the staged range.
         * Preserve unpublished data. Partial publication reads its merge
         * base under fresh lane authority in dcache_fetch_merge_base. */
        efs_dcache_drop_if_clean(p->ino, ci);
        uint32_t s = dcache_slot(p->ino, ci);
        pthread_mutex_t *mu = dcache_mu(s);
        pthread_mutex_lock(mu);
        struct dcache_ent *e = dcache_find_meta(s, p->ino, ci);
        if (!e) {
            e = p->node[i]; p->node[i] = NULL;
            e->next = g_dcache.e[s].next; g_dcache.e[s].next = e;
            dcache_index_set(g_dcache.chain_slots, s);
        }
        if (efs_writer_state_owned(e->writer) || (e->data && e->len != p->cs)) abort();
        if (!e->data) {
            /* K603: the pool's body holds old bytes. Most appends find a body here and never touch the staged one;
             * one that is used is made whole (zeros and the append's bytes) before the cache can see it. */
            memset(p->body[i], 0, off);
            memcpy(p->body[i] + off, src, n);
            memset(p->body[i] + off + n, 0, p->cs - off - n);
            if (dcache_take(e, p->ino, ci, p->body[i], p->cs) != EFS_OK) abort();
            p->body[i] = NULL;
            /* Never claim zeros outside our range are a published base. */
            struct dcache_init in = {0, 0, 0, off, n, 0, &p->own[i]};
            dcache_apply_init(e, &in);
        } else {
            if (!e->dirty) {
                dcache_set_dirty(e, s); dcache_pin_add(e);
                dcache_note_dirty_bytes((int64_t)e->len);
            }
            dcache_own_give(e, &p->own[i]);
            dcache_add_range(e, off, n);
            memcpy(e->data + off, src, n);
        }
        pthread_mutex_unlock(mu);
        efs_rdcache_invalidate(p->ino, ci);
        dcache_account_extra(p->ino, ci);
        src += n; pos += n; left -= n;
    }
    pthread_mutex_lock(&g_unit_mu);
    uint32_t lo, hi;
    if (p->unit->n || !p->unit->append_prepared) abort();
    if (unit_range(offset, p->size, &lo, &hi))
        p->unit->span[p->unit->n++] = (struct unit_span){lo, hi, 0, ++g_unit_version, 0, 0};
    pthread_mutex_unlock(&g_unit_mu);
    efs_client_append_staged(p->ino, offset + p->size);
    /* Reflect the authoritative reservation, including a peer truncate.
     * Do not dirty metadata before PUT: that could release the owner's
     * append barrier while only our local cache holds the bytes. */
    efs_client_lock_dir(p->ino);
    pthread_mutex_lock(&g_client.idx_mu);
    struct efs_inode cur;
    if (efs_export_get_inode(&g_client.export, p->ino, &cur) == EFS_OK)
        efs_export_set_size(&g_client.export, p->ino, offset + p->size);
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(p->ino);
    efs_client_append_stage_leave(p);
#if EFS_FAULTS
    /* Stop with a live reservation, before a shared write can publish it.
     * Consume the marker once; the controller resumes the process. */
    const char *stop = getenv("EFS_FAULT_APPEND_RESERVED_STOP");
    if (stop && unlink(stop) == 0) {
        fprintf(stderr, "append-reserved-stop ino=%llu\n", (unsigned long long)p->ino);
        raise(SIGSTOP);
    }
#endif
}

/* The host committed OUR object `gen` for (ino,ci): the slot's CAS base is
 * now that gen. Without this the next publish of the chunk (a later write,
 * or the same rec re-sent after a partial-commit STALE) CASes on the
 * pre-publish base and loses to itself. UNCOND slots keep UNCOND (full
 * overwrite semantics are independent of the committed gen). Returns 1
 * when the slot still holds that object.
 *
 * The entry's base advances even when the slot's object is already a NEWER
 * one of ours (two closes of one file overlapped). It is the base of the NEXT
 * PUT only: a record carries the base its own object was built on (K500), so
 * an object PUT before the older one's answer is refused once and replayed. */
static int dcache_note_committed(efs_ino_t ino, uint32_t ci, uint64_t gen,
                                  uint64_t object_gen, uint64_t object_seq)
{
    uint32_t s;
    struct dcache_ent *e;
    int hit = 0, returned = 0;
    uint8_t *rd_img = NULL;
    uint32_t rd_len = 0;

    if (!ino)
        return 0;
    /* K485: before the body can go. With or without an entry here: the row is what a read uses next. */
    efs_client_row_committed(ino, ci);
    dcache_ensure();
    s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    e = dcache_find_meta(s, ino, ci);
    if (e) {
        /* Typed ownership is acknowledged by its immutable publication,
         * including an older successful REPORT racing a newer cache PUT. */
        if (e->writer && e->writer->has_publication)
            (void)efs_writer_state_report(e->writer, object_gen, object_seq, EFS_OK);
        /* A span publish does not move the base generation (pass 0).
         * A full image does: later CAS expects that object. */
        if (gen && e->base_gen != EFS_CHUNK_BASE_UNCOND)
            e->base_gen = gen;
        hit = object_gen && e->object_gen == object_gen &&
              e->object_seq == object_seq;
        if (hit) {
            if (e->stalled) {
                e->stalled = 0;
                wb_error_record_resolve(ino);
            }
            e->pending_seq = 0;
            e->pending_sent = 0;
            e->recovery_cycles = 0;
            efs_wb_cycle_reset(&e->recovery);
            e->committed_object = object_gen;
            e->committed_seq = object_seq;
        }
        /* K501: the answered object holds what was written before its snapshot: only the later bytes stay own. */
        int answered = hit || (object_gen && e->unheard == object_gen);
        /* K225: an accepted image at or after the unheard one rests on it, so it needs no verdict of its own. */
        if (e->unheard && (object_gen == e->unheard ||
                           (gen && gen == object_gen && object_seq >= e->unheard_seq)))
            e->unheard = 0;
        /* K225: the whole write() is stored; what waits after it owns only its own ranges. */
        int whole_ended = e->whole_seq && object_seq >= e->whole_seq;
        if (whole_ended)
            e->whole_seq = 0;
        if (answered && e->own && !e->whole_seq)
            memcpy(e->own, DCACHE_OWN_SINCE(e->own), 8 * DCACHE_OWN_WORDS);
        /* This object's ranges are committed. A later pwrite must record
         * only its own bytes: keeping the previous span made a STALE
         * replay paint the old image over a peer's exclusive range
         * (peer_overlap_pwrite_partial / chunk_straddle). A write that
         * re-dirtied the slot during the report still needs its ranges. */
        /* Snapshotting clears dirty before PUT completes. A later snapshot
         * can therefore own this body while object_seq still names the old
         * PUT whose REPORT just committed. Keep its ranges and pin until
         * that newer snapshot's own publication has a verdict. */
        int owns_body = hit && e->snap_seq <= object_seq && !e->dirty &&
                        !efs_writer_state_owned(e->writer);
        /* K225: a later image of what still waits rests on the newest object known stored; with nothing waiting the
         * chain ends. */
        if ((whole_ended || e->sent_whole) && !e->whole_seq) {
            if (owns_body)
                e->sent_whole = 0;
            else if (gen && gen == object_gen) /* a span's answer names its base, maybe another mount's */
                e->sent_whole = gen;
        }
        if (owns_body) {
            returned = e->data != NULL; /* freed below, or reclaimable in the rdcache */
            dcache_own_drop(e);
            e->wend = e->stored_end = 0;
            e->unreserved = 0;
            dcache_pin_release(e);
        }
        /* D23: the committed full image is the slot's whole content now
         * (base = this object, no ranges of ours outstanding); it moves
         * to the budgeted rdcache and the body is dropped. */
        if (owns_body) {
            if (e->object_delta_len || e->base_gen == EFS_CHUNK_BASE_UNCOND) {
                /* A committed span or full overwrite's local image is not a read-cache base.
                 * It is reconstructible from the published span chain;
                 * release only after THIS object's REPORT verdict. */
                efs_buf_free(e->data, e->len);
                e->data = NULL;
                e->len = 0;
                e->have_base = 0;
            } else {
                (void)dcache_body_to_rdcache(e, &rd_img, &rd_len);
            }
        }
    }
    pthread_mutex_unlock(dcache_mu(s));
    dcache_img_to_rdcache(ino, ci, rd_img, rd_len);
    /* A committed bodyless entry can release its metadata charge now. */
    if (returned)
        efs_buf_pressure_renew();
    else if (hit)
        efs_buf_pressure_progress();
    return hit;
}

/* The record as it is about to be sent, its base the one its PUT was given. K225: of an UNCOND entry only the first object of a
 * whole write() goes UNCOND. A later image is a compare-and-swap on an object of this client, learned of or not, and
 * claims no span: if that object was never stored, or another mount stored anything since, the STALE answer replays. A
 * replay's object goes on the base it was built on, with the spans it read. One REPORT of a file at a time: an answer,
 * if one came, was handled before this send. */
static void dcache_cycle_sent(struct efs_chunk_rec *r, uint64_t seq)
{
    uint32_t s = dcache_slot(r->ino, r->chunk_index);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, r->ino, r->chunk_index);
    if (e && seq && e->pending_seq == seq && e->object_seq == seq)
        e->pending_sent = 1;
    if (e && seq && !r->delta_len && (e->base_gen == EFS_CHUNK_BASE_UNCOND || r->base_gen == EFS_CHUNK_BASE_UNCOND) &&
        (e->whole_seq ? seq >= e->whole_seq : e->sent_whole != 0)) {
        if (!e->unheard)
            e->unheard = r->chunk_generation, e->unheard_seq = seq, e->unheard_put = r->put_seq;
        uint64_t on = r->base_gen; /* what this object was built on: its PUT's (K500) */
        if (on == EFS_CHUNK_BASE_UNCOND && e->sent_whole && e->sent_whole != r->chunk_generation) {
            r->base_gen = e->sent_whole;
            r->delta_base_n = 0, r->delta_base_seq = 0;
        } else {
            r->base_gen = on;
            e->sent_whole = r->chunk_generation;
        }
    }
    pthread_mutex_unlock(dcache_mu(s));
}

/* K208: the file epoch a publish cycle is judged under. A row with no generation shows epoch 0, so the newest epoch any
 * reply showed counts: a truncate between the rebase and the refusal is movement, not an unchanged cycle. */
static uint64_t dcache_cycle_epoch(efs_ino_t ino, uint64_t observed)
{
    uint64_t seen;
    return efs_client_epoch_seen(ino, &seen) == EFS_OK && seen > observed ? seen : observed;
}

/* A successful rebase/PUT becomes a completed failed publish cycle only
 * after a REPORT was sent and a successful authoritative repull proves
 * that exact snapshot did not land. Failed pulls never call this function. */
static int dcache_cycle_verdict(efs_ino_t ino, uint32_t ci,
                                const struct efs_chunk_entry *ce,
                                uint64_t object_seq)
{
    uint32_t s = dcache_slot(ino, ci);
    int stalled = 0;
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    if (e && e->pending_sent && e->pending_seq && e->pending_seq == object_seq &&
        e->object_seq == object_seq &&
        e->pending_cycle.operation == e->mutation) {
        struct efs_wb_cycle_state *p = &e->pending_cycle;
        uint64_t epoch = dcache_cycle_epoch(ino, ce->read_view.fence_epoch);
        if (++e->recovery_cycles % 256 == 0)
            fprintf(stderr, "publish-contention ino=%llu ci=%u cycles=%u gen=%llu epoch=%llu spans=%u\n",
                    (unsigned long long)ino, ci, e->recovery_cycles,
                    (unsigned long long)ce->generation,
                    (unsigned long long)ce->read_view.fence_epoch, ce->ndelta);
        /* Movement since the rebase is ordinary contention. Count the
         * current observation only when it is still the one we fetched. */
        if (p->generation != ce->generation || p->epoch != epoch || p->spans != ce->ndelta) {
            efs_wb_cycle_reset(&e->recovery);
        } else if (efs_wb_cycle_complete(&e->recovery, p->operation,
                                         p->generation, p->epoch, p->spans)) {
            if (!e->stalled && wb_error_record_add(ino)) {
                e->stalled = 1;
                dcache_pin_add(e);
                fprintf(stderr, "publish-stalled ino=%llu ci=%u gen=%llu epoch=%llu spans=%u cycles=%u "
                        "base=%llx span_base=%llx span=%u+%u pub_epoch=%llu pub_flags=%u\n",
                        (unsigned long long)ino, ci,
                        (unsigned long long)p->generation,
                        (unsigned long long)p->epoch, p->spans,
                        e->recovery.unchanged,
                        (unsigned long long)e->base_gen,
                        (unsigned long long)e->object_span_base_gen,
                        e->object_delta_off, e->object_delta_len,
                        (unsigned long long)e->object_publish_epoch,
                        e->object_publish_flags);
            }
            stalled = 1; /* allocation failure still fails this sync */
        }
        e->pending_seq = 0;
        e->pending_sent = 0;
    }
    pthread_mutex_unlock(dcache_mu(s));
    return stalled;
}

static int report_replay_stale(efs_ino_t ino)
{
    /* Per-ci replay happens from the STALE report's dirty snapshot.
     * A whole-file GETCHUNKS here restamped ftruncate stubs into the
     * staging table and the next REPORT republished never-PUT gens. */
    (void)ino;
    return EFS_OK;
}

/* The host has no row for this chunk (the repull said so): the table's
 * generation and span list are this client's own unreported PUT. Drop
 * them so the fetch below starts from an empty row; the nodes stay (the
 * rec builder needs them). */
static void export_forget_unreported(efs_ino_t ino, uint32_t ci)
{
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    (void)efs_export_set_chunk_gen(&g_client.export, ino, ci, 0);
    (void)efs_export_set_chunk_deltas(&g_client.export, ino, ci, NULL, 0, 0);
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);
}

/* K217: bytes this mount discarded may sit in a cached chunk image. The count moves first, so a fetch that laid them
 * over its image and stores it after the invalidate sees it moved (chunk_get_worker). */
static uint64_t g_dcache_discards;

uint64_t efs_dcache_discards(void)
{
    return __atomic_load_n(&g_dcache_discards, __ATOMIC_ACQUIRE);
}

static void dcache_forget_images(efs_ino_t ino, uint32_t ci)
{
    __atomic_add_fetch(&g_dcache_discards, 1, __ATOMIC_RELEASE);
    efs_rdcache_invalidate(ino, ci);
}

/* K217: a chunk given up with no lost byte for K201 to discard from loses its cached copies here, or read() on this
 * mount keeps showing bytes nobody publishes: the body, the read cache's image and the row naming the given-up object.
 * Nothing happens once newer bytes wait. With a PUT of the chunk in flight the entry is marked, and the PUT's end comes
 * back. Caller holds no cache lock. */
static void dcache_given_up_drop(efs_ino_t ino, uint32_t ci, uint64_t gen, uint64_t seq)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    if (e) {
        int newer = e->object_gen != gen || e->object_seq != seq || e->dirty || efs_writer_state_owned(e->writer);
        if (!newer && e->snapshots)
            e->given_up_seq = seq;
        if (newer || e->snapshots) {
            pthread_mutex_unlock(dcache_mu(s));
            return;
        }
        if (e->stalled) { /* its pending error ends with the entry; the caller recorded the loss */
            e->stalled = 0;
            wb_error_record_resolve(ino);
        }
        dcache_pin_release(e);
    }
    pthread_mutex_unlock(dcache_mu(s));
    putid_drop_snapshot(ino, ci, gen, seq); /* first: a pull keeps a row an identity still owns */
    dcache_drop_locked(ino, ci, 1);         /* keeps it if a write() got in meanwhile */
    dcache_forget_images(ino, ci);
    efs_client_map_opened(ino);             /* the next read() asks for the row again */
}

/* A span that failed closed has its verdict: the slot stops naming it as
 * unpublished (no pin, no REPORT fallback, its unit can settle). The
 * inode's writeback error carries the loss. */
/* Returns noted: 1 when a lost byte past the published size now stands for the give-up (a truncate settles it). */
static int dcache_identity_abandon(efs_ino_t ino, uint32_t ci, uint64_t gen,
                                   uint64_t seq)
{
    uint32_t s = dcache_slot(ino, ci);
    uint64_t base = (uint64_t)ci * data_chunk_size(), at = 0, end = 0; /* end 0: nothing is given up */
    struct dcache_ent *e;
    int noted = 0, dead = 0;

    pthread_mutex_lock(&g_unit_mu);
    pthread_mutex_lock(dcache_mu(s));
    e = dcache_find_meta(s, ino, ci);
    if (!e) /* nothing says how far its bytes reached: the whole chunk */
        end = base + data_chunk_size();
    if (e && e->object_gen == gen && e->object_seq == seq) {
        /* K201: given up. Unless newer bytes of the chunk will publish it, no claim passes it until the byte ends. */
        if (e->wend && !e->dirty && !(e->snapshots && e->snap_seq > seq))
            end = base + e->wend;
        e->committed_object = gen;
        e->committed_seq = seq;
        if (!e->dirty && !e->data && e->pin_held)
            dcache_pin_release(e);
    }
    if (end)
        noted = efs_client_lost_note(ino, base, end);
    pthread_mutex_unlock(dcache_mu(s));
    if (end && (dead = unit_kill(ino, ci, &at, &end))) /* and a unit goes from its first byte */
        noted |= efs_client_lost_note(ino, at, end);
    pthread_mutex_unlock(&g_unit_mu);
    if (noted)
        wb_error_given_up(ino);
    if (!noted && !dead) /* K201 discards a dead unit whole, at the next claim */
        dcache_given_up_drop(ino, ci, gen, seq);
    return noted;
}

/* K201: a write() is seen whole or not at all, so a unit with a given-up chunk is dead: every member is discarded.
 * Marks the unit of (ino, ci) dead. 1: *at is its first byte and *end is raised to its members' written end.
 * Caller holds g_unit_mu. */
static int unit_kill(efs_ino_t ino, uint32_t ci, uint64_t *at, uint64_t *end)
{
    uint32_t lo = 0, hi = 0;
    int found = 0;
    struct unit_ino *u = unit_find(ino, 0);
    for (uint32_t k = 0; u && !found && k < u->n; k++)
        if (u->span[k].lo <= ci && u->span[k].hi >= ci) {
            if (!u->span[k].dead)
                __atomic_add_fetch(&g_unit_dead, 1, __ATOMIC_RELEASE);
            u->span[k].dead = 1;
            found = 1;
            lo = u->span[k].lo;
            hi = u->span[k].hi;
        }
    if (!found)
        return 0;
    *at = (uint64_t)lo * data_chunk_size();
    for (uint32_t c = lo; c <= hi; c++) {
        uint64_t w = dcache_written_end(ino, c);
        if (w > *end)
            *end = w;
    }
    return 1;
}

/* A dead unit's records leave the REPORT and every member is marked to be discarded. A unit that holds the lost byte's
 * chunk is dead too (its write() was still copying when the byte was given up), and is lost from its first byte. */
static void report_cut_units(struct efs_chunk_rec *crecs, uint64_t *cseq, uint32_t *pcn,
                             const struct efs_ino_size_rec *irecs, uint32_t in,
                             struct report_held **held, uint32_t *nheld)
{
    pthread_mutex_lock(&g_unit_mu);
    for (uint32_t k = 0; k < in; k++) {
        efs_ino_t ino = irecs[k].ino;
        struct unit_ino *u = unit_find(ino, 0);
        if (!u || !u->n)
            continue;
        uint64_t lost = efs_client_lost_byte(ino), from = 0, end = 0;
        if (lost != UINT64_MAX && unit_kill(ino, (uint32_t)(lost / data_chunk_size()), &from, &end) && end)
            (void)efs_client_lost_note(ino, from, end); /* or a truncate below `lost` would end the error */
        for (uint32_t j = 0; j < u->n; j++) {
            struct unit_span *sp = &u->span[j];
            if (!sp->dead)
                continue;
            uint32_t out = 0, kept = 0;
            for (uint32_t c = 0; c < *pcn; c++) {
                if (crecs[c].ino == ino && crecs[c].chunk_index >= sp->lo && crecs[c].chunk_index <= sp->hi)
                    continue;
                crecs[out] = crecs[c];
                cseq[out++] = cseq[c];
            }
            *pcn = out;
            struct report_held *grown = realloc(*held, ((size_t)*nheld + sp->hi - sp->lo + 1) * sizeof(*grown));
            if (!grown)
                continue; /* held entries stay, to be marked again; the unit stays dead */
            *held = grown;
            int first = !sp->cut; /* a rebuild of this REPORT keeps what its earlier build said */
            sp->cut = 1;
            for (uint32_t h = 0; h < *nheld; h++)
                if (grown[h].ino != ino || grown[h].ci < sp->lo || grown[h].ci > sp->hi)
                    grown[kept++] = grown[h];
                else
                    first |= grown[h].first;
            *nheld = kept;
            for (uint32_t ci = sp->lo; ci <= sp->hi; ci++)
                grown[(*nheld)++] = (struct report_held){ino, ci, 2, first};
        }
    }
    pthread_mutex_unlock(&g_unit_mu);
}

/* Retire the dead units of ino with nothing left to discard. */
static void unit_retire_dead(efs_ino_t ino)
{
    pthread_mutex_lock(&g_unit_mu);
    struct unit_ino *u = unit_find(ino, 0);
    for (uint32_t k = 0; u && k < u->n; ) {
        if (u->span[k].dead && unit_empty(ino, &u->span[k])) {
            __atomic_sub_fetch(&g_unit_dead, 1, __ATOMIC_RELEASE);
            u->span[k] = u->span[--u->n];
        } else
            k++;
    }
    pthread_mutex_unlock(&g_unit_mu);
}

/* Only after the exact FileID was deleted, its last description closed,
 * and the retained ticket was positively rejected. A newer snapshot or
 * another writer keeps its cache entry and its ordinary REPORT obligation. */
static int dcache_retire_rejected(efs_ino_t ino, uint32_t ci, uint64_t object, uint64_t seq)
{
    uint32_t slot = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(slot));
    struct dcache_ent *e = dcache_find_meta(slot, ino, ci);
    int exact = e && e->object_gen == object && e->object_seq == seq && !e->dirty &&
                !e->snapshots && !efs_writer_state_owned(e->writer);
    pthread_mutex_unlock(dcache_mu(slot));
    if (!exact)
        return 0;
    (void)dcache_identity_abandon(ino, ci, object, seq); /* a deleted file: nothing to tell */
    /* A normal give-up with a lost byte leaves the body pinned until the
     * next size claim. There is no subsequent size claim for this FileID. */
    dcache_given_up_drop(ino, ci, object, seq);
    unit_retire_dead(ino);
    pthread_mutex_lock(dcache_mu(slot));
    int removed = dcache_find_meta(slot, ino, ci) == NULL;
    pthread_mutex_unlock(dcache_mu(slot));
    return removed;
}

/* K201: discard what is cached of a chunk marked gone: all of it from the lost byte on, and all of a dead unit's
 * member; of the chunk that holds the byte in its middle only a copy with nothing left to publish. A read then takes the
 * servers' row. 0: left as it is, to be marked again (neither holds any more, an append owns the entry, a PUT of it
 * is in flight, or it lies below the byte with something left to publish). *chunks,
 * *bytes: entries discarded and their written extent; *kept: entries still cached afterwards. dead 2 (a unit member at
 * its first cut) counts the chunk though it had no entry. */
static int report_drop_chunk(efs_ino_t ino, uint32_t ci, int dead, uint32_t *chunks, uint64_t *bytes, uint32_t *kept)
{
    uint64_t lost = efs_client_lost_byte(ino), cs = data_chunk_size();
    if (!dead && lost == UINT64_MAX)
        return 0;
    int past = dead || (uint64_t)ci * cs >= lost;
    uint32_t s = dcache_slot(ino, ci), wend = 0;
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    int had = e != NULL, held = e && (efs_writer_state_owned(e->writer) || e->snapshots);
    /* K201: a given-up chunk with the byte inside it is not past the byte. Its cached body keeps it pinned, or it was
     * stalled, with nothing left to publish (nothing newer, its object committed or given up): discarded here too. */
    int settled = e && !e->dirty && e->object_gen && e->committed_object == e->object_gen &&
                  e->committed_seq == e->object_seq;
    int busy = e && !settled && (e->dirty || e->stalled || dcache_unpublished(e));
    uint32_t a, n;
    /* K625: the give-back's cut left this chunk only bytes below the lost one: kept, and uploaded again from the cut
     * body. An object uploaded before the cut has the dropped bytes and must not be reported. */
    if (ino == t_give_back_drop && e && !past && !held && !settled && e->wend <= lost - (uint64_t)ci * cs &&
        (busy || (e->own && dcache_run(e->own, e->len, 0, &a, &n)))) {
        e->object_gen = e->object_seq = 0;
        ++e->mutation;
        if (!e->dirty) {
            dcache_set_dirty(e, s);
            dcache_pin_add(e);
            dcache_note_dirty_bytes((int64_t)e->len);
        }
        pthread_mutex_unlock(dcache_mu(s));
        putid_drop(ino, ci, 0);
        export_forget_unreported(ino, ci);
        dcache_forget_images(ino, ci);
        return 1;
    }
    if (e && (past || settled) && !held) {
        wend = e->wend;
        if (e->stalled) { /* its pending error ends here: the loss is recorded by the caller */
            e->stalled = 0;
            wb_error_record_resolve(ino);
        }
    }
    int stays = (past && held) || (!past && (!had || held || busy));
    int extra = 0;
    if (!stays) {
        if (wend && settled) /* the given-up copy itself */
            wb_error_record_dropped(ino);
        else if (wend) /* told before they go: no fsync() in between answers success */
            wb_error_record_lost(ino);
        if (had) /* K491: in the hold that judged it, or a write() in between is dropped with it */
            extra = dcache_drop_held(ino, ci, 0);
    }
    pthread_mutex_unlock(dcache_mu(s));
    if (past && held)
        return 0;
    if (stays)
        return !(held || busy); /* bytes below the lost one wait for their own REPORT */
    if (extra)
        dcache_uncount_extra(ino);
    putid_drop(ino, ci, 0);
    export_forget_unreported(ino, ci);
    dcache_forget_images(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    int still = dcache_find_meta(s, ino, ci) != NULL;
    pthread_mutex_unlock(dcache_mu(s));
    *chunks += (had || dead == 2) && !still;
    *bytes += had && !still ? wend : 0;
    *kept += still;
    return 1;
}

/* K236: one chunk of efs_dcache_take_back: body, uploaded object's identity (and its ticket), row and read image go. No
 * lost byte and no writeback error. 0: a PUT of it is in flight or an append owns it; marked, a PUT's end comes back.
 * Caller holds no cache lock. */
static int shared_take_back_chunk(efs_ino_t ino, uint32_t ci)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    int held = e && (efs_writer_state_owned(e->writer) || e->snapshots);
    if (e && e->snapshots && !e->taken_back) {
        e->taken_back = 1;
        __atomic_add_fetch(&g_taken_back, 1, __ATOMIC_RELEASE);
    }
    if (e && !held && e->taken_back) {
        e->taken_back = 0;
        __atomic_sub_fetch(&g_taken_back, 1, __ATOMIC_RELEASE);
    }
    if (e && !held && e->stalled) { /* its pending error ends with the bytes: the write() returned it */
        e->stalled = 0;
        wb_error_record_resolve(ino);
    }
    int extra = 0;
    if (e && !held) /* K491: in the hold that cleared the mark; the next write() is let in once it is */
        extra = dcache_drop_held(ino, ci, 0);
    pthread_mutex_unlock(dcache_mu(s));
    if (held)
        return 0;
    if (extra)
        dcache_uncount_extra(ino);
    putid_drop(ino, ci, 0);
    export_forget_unreported(ino, ci);
    dcache_forget_images(ino, ci);
    efs_client_map_opened(ino); /* the next read() asks for the row again */
    return 1;
}

/* K236: 1 while a chunk of [first, end) still holds the bytes of a failed write() whose upload runs. A write() staged
 * into it would carry them, or lose its own with them at that upload's end: the caller refuses it. */
int efs_dcache_taken_back_pending(efs_ino_t ino, uint32_t first, uint32_t end)
{
    int pending = 0;
    if (!__atomic_load_n(&g_taken_back, __ATOMIC_ACQUIRE))
        return 0;
    for (uint32_t ci = first; ci < end && !pending; ci++) {
        uint32_t s = dcache_slot(ino, ci);
        pthread_mutex_lock(dcache_mu(s));
        struct dcache_ent *e = dcache_find_meta(s, ino, ci);
        pending = e && e->taken_back;
        pthread_mutex_unlock(dcache_mu(s));
    }
    return pending;
}

/* K236 (D53, D74): a shared-mode write() of ino returns -1, and nothing it staged may be published after that return:
 * another mount's later write() orders after this call. The chunks [first, end) it wrote are discarded and the file's
 * REPORT marks dropped, under the file's REPORT slot: a REPORT in flight ends first, and none follows with them. In
 * shared mode every write() publishes before it returns, the mount runs one shared write() of a file at a time
 * (efs_delegation_write_begin), and the caller published what an earlier call left before it staged (shared_write_refresh),
 * so nothing else of the file is unpublished. The same write() may succeed next: no lost byte, no writeback error. */
void efs_dcache_take_back(efs_ino_t ino, uint32_t first, uint32_t end)
{
    uint32_t *indices = NULL;
    uint64_t marked = 0;
    uint32_t left = 0;

    pthread_mutex_lock(&g_client.dirty_mu);
    int pub = pub_get_locked(ino, 1, 0);
    pthread_mutex_unlock(&g_client.dirty_mu);
    report_snapshot_lock(ino);
    pthread_mutex_lock(&g_client.dirty_mu);
    /* Use the per-inode REPORT ownership rule, but never allocate to
     * discard. D86 needs the original indices after dropping both locks. */
    struct ino_dirty *r = idirty_find(ino);
    if (r && (t_shared_call == ino || !shared_call_locked(ino))) {
        marked = r->chunk_count;
        if (first >= end) {
            indices = r->chunk_idxs;
            r->chunk_idxs = NULL;
        }
        idirty_free(r);
    }
    pthread_mutex_unlock(&g_client.dirty_mu);
    report_snapshot_unlock(ino);
    for (uint32_t ci = first; ci < end; ci++)
        left += !shared_take_back_chunk(ino, ci);
    if (first >= end) /* D86: every chunk the file had a mark for */
        for (uint64_t i = 0; i < marked; i++)
            left += !shared_take_back_chunk(ino, indices[i]);
    fprintf(stderr, "shared-take-back ino=%llu chunks=[%u,%u) marked=%llu in_upload=%u slot=%d: of a failed write(), "
            "discarded\n", (unsigned long long)ino, first, end, (unsigned long long)marked, left, pub);
    if (pub >= 0)
        pub_release(pub);
    free(indices);
}

/* The entries past the byte that this REPORT never carried (not put yet): listed by a walk of the cache, then each
 * discarded as above. One with a PUT in flight goes with the REPORT its landing asks for. Without memory for the list
 * they stay until the file's next REPORT. Then the dead units with nothing left are retired. */
static uint32_t report_drop_rest(efs_ino_t ino, uint32_t *chunks, uint64_t *bytes, uint32_t *kept)
{
    uint64_t lost = efs_client_lost_byte(ino), cs = data_chunk_size();
    uint32_t *ci = NULL, n = 0, room = 0, left = 0, was_kept = *kept;
    for (uint32_t sh = 0; lost != UINT64_MAX && sh < DCACHE_SHARDS; ++sh) {
        pthread_mutex_lock(&g_dcache.shard[sh]);
        /* Every slot: pressure_slots drops a clean entry whose pin was released, and its body must go too. */
        for (uint32_t s = sh; s < DCACHE_SLOTS; s += DCACHE_SHARDS) {
            for (struct dcache_ent *e = &g_dcache.e[s]; e; e = e->next) {
                /* From the chunk that holds the byte on. */
                if (e->ino != ino || ((uint64_t)e->ci + 1) * cs <= lost)
                    continue;
                if (e->snapshots) {
                    left++;
                    continue;
                }
                if (!e->wend && !e->dirty)
                    continue;
                if (n == room) {
                    uint32_t *grown = realloc(ci, (size_t)(room + 64) * 2 * sizeof(*ci));
                    if (!grown) {
                        left++;
                        continue;
                    }
                    ci = grown;
                    room = (room + 64) * 2;
                }
                ci[n++] = e->ci;
            }
        }
        pthread_mutex_unlock(&g_dcache.shard[sh]);
    }
    for (uint32_t k = 0; k < n; k++) {
        /* K625: the give-back drops the old identity, by chunk, after the slot lock. Every PUT of a dirty entry is
         * started under the slot's io lock, so holding it keeps a new identity out until the old one is gone. */
        pthread_mutex_t *io = ino == t_give_back_drop ? dcache_io_mu(dcache_slot(ino, ci[k])) : NULL;
        if (io)
            pthread_mutex_lock(io);
        left += !report_drop_chunk(ino, ci[k], 0, chunks, bytes, kept);
        if (io)
            pthread_mutex_unlock(io);
    }
    free(ci);
    unit_retire_dead(ino);
    return left + (*kept - was_kept);
}

/* K459: 1 while a write() is inside an accept slot of ino (a whole-set REPORT does not wait for those). */
static int pub_accepting(efs_ino_t ino)
{
    int inside = 0;
    pthread_mutex_lock(&g_client.dirty_mu);
    for (int i = 0; i < PUB_SLOTS && !inside; i++)
        inside = pub_slots[i].used && pub_slots[i].ino == ino && pub_slots[i].acceptors;
    pthread_mutex_unlock(&g_client.dirty_mu);
    return inside;
}

/* K459: the file ends at `size` at the latest here; never raised. */
static void report_size_cut(efs_ino_t ino, uint64_t size)
{
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    struct efs_inode cur;
    if (efs_export_get_inode(&g_client.export, ino, &cur) == 0 && cur.size > size)
        efs_export_set_size_norollup(&g_client.export, ino, size);
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);
}

int (*efs_client_size_cut_hook)(efs_ino_t, uint64_t);

/* K459: the lost byte of ino ends once nothing this mount holds can carry the refused bytes: no write() of the file
 * running, and the walk left nothing past the byte. Called inside the REPORT's publication of the file; when it
 * cannot end here, the next REPORT of the file tries again. The EIO each description is owed was recorded at the
 * give-up, before anything here. */
static void report_lost_end(efs_ino_t ino)
{
    uint64_t lost = efs_client_lost_byte(ino);
    if (lost == UINT64_MAX || efs_rw_writing(ino) || pub_accepting(ino))
        return;
    uint32_t chunks = 0, kept = 0;
    uint64_t bytes = 0;
    if (report_drop_rest(ino, &chunks, &bytes, &kept))
        return;
    uint64_t again, size = efs_client_published(ino, &again);
    if (lost > size)
        size = lost;
    report_size_cut(ino, size);
    if (efs_client_size_cut_hook && efs_client_size_cut_hook(ino, size))
        return;
    if (efs_client_lost_clear_if(ino, lost))
        wb_loss_ended(ino);
}

/* K625: a give-back that was due and did not happen; the CLOSE is plain and the bytes stay, as before. */
void efs_client_give_back_kept(efs_ino_t ino, const char *reason, int rc)
{
    fprintf(stderr, "give-back-kept ino=%llu reason=%s rc=%d\n", (unsigned long long)ino, reason, rc);
}

/* The file's publication slot, without waiting; < 0: a REPORT or a write() of it holds one. Held over the drop, so
 * that no REPORT of the file starts or runs beside it. */
int efs_client_give_back_claim(efs_ino_t ino)
{
    pthread_mutex_lock(&g_client.dirty_mu);
    int slot = pub_try_report_locked(ino);
    pthread_mutex_unlock(&g_client.dirty_mu);
    return slot < 0 ? -1 : slot;
}

void efs_client_give_back_unclaim(int slot)
{
    pub_release(slot);
}

/* The chunk that holds `from` keeps its bytes below it. A whole image needs a record of this mount's own bytes to be
 * cut; without one the cut would give up the whole chunk, so it is made before anything is noted. 0: no memory. */
static int give_back_prepare(efs_ino_t ino, uint64_t from)
{
    uint64_t cs = data_chunk_size();
    uint32_t ci = (uint32_t)(from / cs), s = dcache_slot(ino, ci);
    int ok = 1;
    if (!(from % cs))
        return 1;
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find(s, ino, ci);
    if (e && e->base_gen == EFS_CHUNK_BASE_UNCOND && !e->own) {
        if ((e->own = dcache_own_new(e->len)) != NULL) {
            dcache_own_mark(e->own, 0, e->len, 1);
            dcache_own_mark(DCACHE_OWN_SINCE(e->own), 0, e->len, 1);
        } else {
            ok = 0;
        }
    }
    pthread_mutex_unlock(dcache_mu(s));
    return ok;
}

/* K625: before the CLOSE that gives the reservations back is begun: what is not stored starts at *from (the published
 * size: no append of this mount that is not stored starts below it), and no REPORT of it can store it afterwards.
 * 1: drop from *from; 0: every append is stored; -1: not now, the release goes again. Caller holds the open-edge and
 * append stripes and the file's publication slot. */
int efs_client_give_back_reject(efs_ino_t ino, uint64_t *from)
{
    struct efs_inode row;
    uint64_t lost = UINT64_MAX, again;
    uint32_t rejected = 0;
    int rc = efs_client_stat_refresh(ino, &row);
    if (rc == EFS_OK) {
        *from = efs_client_published(ino, &lost);
        if (efs_client_append_granted(ino) <= *from)
            return 0;
        rc = efs_client_put_reject_from(ino, (uint32_t)(*from / data_chunk_size()), &rejected);
    }
    if (rc == EFS_OK)
        rc = efs_client_stat_refresh(ino, &row);
    /* A copy applied just before its rejection stored bytes: decide again from the start. */
    if (rc == EFS_OK && efs_client_published(ino, &again) != *from)
        rc = EFS_ERR_STALE;
#if EFS_FAULTS
    /* K625 test hook: while the named file exists the pass ends here, tickets rejected and no CLOSE sent */
    const char *end = getenv("EFS_FAULT_GIVE_BACK_REJECTED_FILE");
    if (rc == EFS_OK && end && !access(end, F_OK)) {
        fprintf(stderr, "test-give-back-rejected ino=%llu rejected=%u\n", (unsigned long long)ino, rejected);
        return -1;
    }
#endif
    if (rc == EFS_OK)
        return 1;
    fprintf(stderr, "give-back-again ino=%llu rc=%d\n", (unsigned long long)ino, rc);
    return -1;
}

/* D256: the last release of ino on this mount, its flush just refused for room. Drops what is not stored from
 * `from` on (efs_client_give_back_reject).
 * 1: dropped, the caller's CLOSE gives the reservations back. Caller holds the open-edge and append stripes and the
 * file's publication slot. */
/* K625: 1 when the lost mark could not end after the cut; a later REPORT would then discard the bytes kept below it. A
 * write() or PUT still under way from the chunk of `from` on, a writer's own ranges there (the cut leaves them), or no
 * way to tell the kernel of the new end. */
static int give_back_blocked(efs_ino_t ino, uint64_t from)
{
    uint32_t first = (uint32_t)(from / data_chunk_size());
    /* A byte given up earlier and still standing lies at or below `from`: the walk would start there. */
    int blocked = efs_rw_writing(ino) || pub_accepting(ino) || efs_client_lost_byte(ino) != UINT64_MAX;
    for (uint32_t sh = 0; !blocked && sh < DCACHE_SHARDS; ++sh) {
        pthread_mutex_lock(&g_dcache.shard[sh]);
        for (uint32_t s = sh; s < DCACHE_SLOTS; s += DCACHE_SHARDS)
            for (struct dcache_ent *e = &g_dcache.e[s]; e; e = e->next)
                blocked |= e->ino == ino && e->ci >= first && (e->snapshots || efs_writer_state_owned(e->writer));
        pthread_mutex_unlock(&g_dcache.shard[sh]);
    }
    return blocked || (efs_client_size_cut_hook && efs_client_size_cut_hook(ino, from));
}

int efs_client_give_back_drop(efs_ino_t ino, uint64_t from)
{
    uint64_t end = efs_client_append_granted(ino);
    if (give_back_blocked(ino, from)) {
        efs_client_give_back_kept(ino, "held", EFS_ERR_BUSY);
        return 0;
    }
    if (!give_back_prepare(ino, from)) {
        efs_client_give_back_kept(ino, "record", EFS_ERR_NOMEM);
        return 0;
    }
    if (!efs_client_lost_note(ino, 0, end)) {
        efs_client_give_back_kept(ino, "note", EFS_ERR_NOMEM);
        return 0;
    }
    t_give_back_drop = ino;
    if (from % data_chunk_size()) {
        uint32_t ci = (uint32_t)(from / data_chunk_size()), s = dcache_slot(ino, ci);
        pthread_mutex_lock(dcache_mu(s));
        struct dcache_ent *e = dcache_find(s, ino, ci);
        if (e && e->data)
            (void)dcache_cut_at_lost(e, s);
        pthread_mutex_unlock(dcache_mu(s));
    }
    report_lost_end(ino);
    t_give_back_drop = 0;
    /* No memory inside the drop, or a PUT or writer that started after give_back_blocked(): the next fsync() is told. */
    if (efs_client_lost_byte(ino) != UINT64_MAX) {
        efs_client_give_back_kept(ino, "mark", EFS_OK); /* which of them is not known here */
        wb_error_tell_next(ino);
    }
    fprintf(stderr, "give-back ino=%llu from=%llu bytes=%llu\n", (unsigned long long)ino, (unsigned long long)from,
            (unsigned long long)(end - from));
    return 1;
}

static void report_lost_ends(efs_ino_t only_ino, const struct dirty_snap *ds)
{
    if (!efs_client_any_lost())
        return;
    if (only_ino)
        report_lost_end(only_ino);
    else
        for (uint64_t i = 0; ds->held_keys && i <= ds->held_mask; i++)
            if (ds->held_keys[i])
                report_lost_end(ds->held_keys[i]);
}

/* K485: a replay's snapshot number names OLDER bytes. When it stores nothing under it, put `before` back: left
 * raised, snap_seq says newer bytes of the chunk are still out, so read() serves a given-up image and
 * dcache_identity_abandon() notes no lost byte (K511). Only while the number is still the replay's and no object
 * carries it. A write() since changes nothing: it set dirty, which every reader of the number tests first. */
static void replay_seq_undo(efs_ino_t ino, uint32_t ci, uint64_t taken, uint64_t before)
{
    uint32_t s = dcache_slot(ino, ci);
    pthread_mutex_lock(dcache_mu(s));
    struct dcache_ent *e = dcache_find_meta(s, ino, ci);
    if (e && e->snap_seq == taken && e->object_seq != taken)
        e->snap_seq = before;
    pthread_mutex_unlock(dcache_mu(s));
}

/* K38: STALE replay of a chunk whose dcache body is gone. Its putid can
 * still name a span PUT whose CAS base the host has moved past. Returning
 * OK without a change rebuilt that record unchanged every round, and its
 * K32 unit lost every other chunk with it until the REPORT budget ran out
 * (orcd-mini ior hard, Oct 25: 216 chunks replayed ~80 times, then EIO).
 * Never leave the putid naming the old base:
 *  - a newer snapshot of the chunk landed or committed: it carries this
 *    span's bytes; drop the older identity;
 *  - otherwise the span is the only publication of acknowledged bytes:
 *    rebuild it on the committed image from its own landed object;
 *  - that object is unreadable as named: fail closed (writeback error on
 *    the inode, write/fsync/close see EIO) and release the identity so
 *    the rest of the REPORT commits.
 * Transient failures are retained for the next round, like a body replay.
 * Caller holds the slot's io lock. */
static int replay_span_without_body(efs_ino_t ino, uint32_t ci, int absent)
{
    struct put_id p;
    struct dcache_ent *e;
    struct efs_chunk_entry obs;
    struct efs_chunk_delta d;
    uint32_t s = dcache_slot(ino, ci), len = data_chunk_size();
    uint64_t newer = 0, committed = 0, seq;
    uint8_t *img;
    int have = 0, have_obs = 0, rc;

    pthread_mutex_lock(&g_putid_mu);
    struct put_id *q = putid_find(ino, ci);
    if (q && q->gen) {
        p = *q;
        have = 1;
    }
    pthread_mutex_unlock(&g_putid_mu);
    if (!have || !p.delta_len)
        return EFS_OK; /* no span identity: nothing rests on a span base */
    pthread_mutex_lock(dcache_mu(s));
    e = dcache_find_meta(s, ino, ci);
    if (e)
        newer = e->object_seq > e->committed_seq ? e->object_seq : e->committed_seq;
    pthread_mutex_unlock(dcache_mu(s));
    if (p.seq && newer > p.seq) {
        fprintf(stderr, "report-replay ino=%llu ci=%u span=%llx+%u+%u base=%llx "
                "seq=%llu superseded by seq=%llu\n", (unsigned long long)ino, ci,
                (unsigned long long)p.gen, p.delta_off, p.delta_len,
                (unsigned long long)p.span_base_gen, (unsigned long long)p.seq,
                (unsigned long long)newer);
        putid_drop_snapshot(ino, ci, p.gen, p.seq);
        return EFS_OK;
    }
    int alloc_rc;
    img = efs_buf_alloc_result(len, &alloc_rc);
    if (!img)
        return alloc_rc;
    memset(&obs, 0, sizeof(obs));
    if (absent) {
        memset(img, 0, len);
        have_obs = 1;
        rc = EFS_OK;
    } else {
        BASE_STEP(rc, efs_client_fetch_published_chunk_obs(ino, ci, img, len, &obs,
                                                           &have_obs));
        committed = rc == EFS_OK && have_obs ? obs.generation : 0;
    }
    if (rc == EFS_OK) {
        memset(&d, 0, sizeof(d));
        d.off = p.delta_off;
        d.len = p.delta_len;
        d.generation = p.gen;
        memcpy(d.nodes, p.nodes, sizeof(d.nodes));
        memcpy(d.checksums, p.cks, sizeof(d.checksums));
        BASE_STEP(rc, efs_client_overlay_span(ino, ci, img, len, &d));
        if (rc == EFS_ERR_DECODE || rc == EFS_ERR_CHECKSUM ||
            rc == EFS_ERR_NOT_FOUND || rc == EFS_ERR_INVAL) {
            fprintf(stderr, "report-span-lost ino=%llu ci=%u span=%llx+%u+%u base=%llx "
                    "committed=%llx rc=%d: own object unreadable, writeback error\n",
                    (unsigned long long)ino, ci, (unsigned long long)p.gen,
                    p.delta_off, p.delta_len, (unsigned long long)p.span_base_gen,
                    (unsigned long long)committed, rc);
            uint64_t owed = wb_error_record_add(ino);
            if (!dcache_identity_abandon(ino, ci, p.gen, p.seq) && owed)
                wb_error_record_discarded(ino, owed);
            putid_drop_snapshot(ino, ci, p.gen, p.seq);
            efs_buf_free(img, len);
            return EFS_OK;
        }
    }
    if (rc != EFS_OK) {
        efs_buf_free(img, len);
        return rc;
    }
    seq = p.seq;
    uint32_t end = 0;
    uint64_t before = 0;
    pthread_mutex_lock(dcache_mu(s));
    e = dcache_find_meta(s, ino, ci);
    if (e) {
        before = e->snap_seq;
        seq = dcache_seq_next(e);
        end = e->stored_end; /* a replay rebuilds older bytes: it stores nothing new */
    }
    pthread_mutex_unlock(dcache_mu(s));
    if (dcache_trace_on())
        fprintf(stderr, "dcache ino=%llu ci=%u replay-span span=%llx+%u+%u base=%llx "
                "committed=%llx seq=%llu\n", (unsigned long long)ino, ci,
                (unsigned long long)p.gen, p.delta_off, p.delta_len,
                (unsigned long long)p.span_base_gen, (unsigned long long)committed,
                (unsigned long long)seq);
    rc = dcache_put_now(ino, ci, img, len, committed, seq, end, p.delta_off, p.delta_len,
                        have_obs ? &obs : NULL);
    if (rc != EFS_OK)
        replay_seq_undo(ino, ci, seq, before);
    efs_buf_free(img, len);
    return rc;
}

/* K225: the verdict of the entry's unheard image (the host rejects it first if it is still admitted, and a ticket
 * rejected stays readable). *stored 1: it was published, and is noted as committed; *left: the entry still lists
 * ranges after that. *stored 0: it never will be. Any error is no verdict: the caller stores nothing and the REPORT
 * returns it. The caller's snapshot (`taken`, over `before`) is undone for the commit: it would else keep the committed
 * bytes as this client's. */
static int replay_unheard(efs_ino_t ino, uint32_t ci, uint64_t object, uint64_t seq, uint64_t put_seq,
                          uint64_t taken, uint64_t before, int *stored, int *left)
{
    int v;
    BASE_STEP(v, efs_client_put_verdict(ino, ci, object, put_seq));
    if (v < 0)
        return v;
    *stored = v;
    uint32_t s = dcache_slot(ino, ci);
    struct dcache_ent *e;
    if (v) {
        replay_seq_undo(ino, ci, taken, before);
        (void)dcache_note_committed(ino, ci, object, object, seq);
        putid_drop_snapshot(ino, ci, object, seq);
    }
    pthread_mutex_lock(dcache_mu(s));
    e = dcache_find_meta(s, ino, ci);
    *left = e && e->own;
    if (!v && e && e->unheard == object)
        e->unheard = 0; /* the replayed image is the next to be waited for */
    pthread_mutex_unlock(dcache_mu(s));
    return EFS_OK;
}

/* K190: the one silent exit of a replay is a BUSY: name the step that answered it. A failed path only. */
static int replay_busy_step(efs_ino_t ino, uint32_t ci, const char *step, int rc)
{
    if (rc == EFS_ERR_BUSY)
        fprintf(stderr, "replay-busy ino=%llu ci=%u step=%s: the replay ended BUSY at this step\n",
                (unsigned long long)ino, ci, step);
    return rc;
}

/* absent=1: the STALE classifier's repull found no row on the host. The
 * committed image is then empty, whatever the table holds (our own PUT,
 * see stale_repull_replay). The slot's whole buffer is this client's
 * bytes: base + ranges for a partial write, the full image otherwise. */
static int dcache_replay_stale_ex_budgeted(efs_ino_t ino, uint32_t ci, int absent)
{
    uint32_t s, len;
    uint64_t bg, committed, seq, mutation;
    uint8_t *copy = NULL, *base = NULL;
    struct dcache_ent *e;
    struct efs_chunk_entry ce;
    int rc;
    int have_base = 0;
    uint64_t object_gen = 0;
    pthread_mutex_t *io;
    uint32_t span_off = 0, span_len = 0;
    struct efs_chunk_entry obs;
    int have_obs = 0;

    if (!ino)
        return EFS_OK;
    memset(&obs, 0, sizeof(obs));
    dcache_ensure();
    if (absent)
        export_forget_unreported(ino, ci);
    s = dcache_slot(ino, ci);
    io = dcache_io_mu(s);
    pthread_mutex_lock(io);
    pthread_mutex_lock(dcache_mu(s));
    e = dcache_find(s, ino, ci);
    if (!e || !e->data || !e->len) {
        pthread_mutex_unlock(dcache_mu(s));
        rc = replay_span_without_body(ino, ci, absent);
        pthread_mutex_unlock(io);
        return rc;
    }
    if (!dcache_cut_at_lost(e, s)) {
        pthread_mutex_unlock(dcache_mu(s));
        pthread_mutex_unlock(io);
        return EFS_OK;
    }
    bg = e->base_gen;
    len = e->len;
    have_base = e->have_base;
    int whole = e->whole_seq != 0;
    uint64_t unheard = e->unheard, unheard_seq = e->unheard_seq, unheard_put = e->unheard_put;
    object_gen = e->object_gen;
    const uint64_t body_gen = e->body_gen;
    span_off = e->object_delta_off;
    span_len = e->object_delta_len;
    uint64_t own_copy[DCACHE_OWN_WORDS];
    const uint64_t *own = NULL;
    if (e->own) {
        memcpy(own_copy, e->own, sizeof(own_copy));
        own = own_copy;
    }
    int alloc_rc;
    copy = efs_buf_alloc_result(len, &alloc_rc);
    if (!copy) {
        pthread_mutex_unlock(dcache_mu(s));
        pthread_mutex_unlock(io);
        return replay_busy_step(ino, ci, "alloc", alloc_rc);
    }
    memcpy(copy, e->data, len);
    mutation = e->mutation;
    uint64_t before = e->snap_seq;
    seq = dcache_seq_next(e);
    uint32_t end = e->wend;
    DTRACE(e, "snap-replay");
    pthread_mutex_unlock(dcache_mu(s));

    /* The host said expected != committed. Local table gen matching
     * our base_gen is a stale GETCHUNKS, not "already merged". Always
     * refetch and overlay this client's ranges. */
    committed = 0;
    if (export_chunk_copy(ino, ci, &ce) == 0)
        committed = ce.generation;

    base = efs_buf_alloc_result(len, &alloc_rc);
    if (!base) {
        efs_buf_free(copy, len);
        replay_seq_undo(ino, ci, seq, before);
        pthread_mutex_unlock(io);
        return replay_busy_step(ino, ci, "alloc", alloc_rc);
    }
    if (absent) {
        /* Empty row: zeros, empty observation, expected gen 0. The
         * table's nodes/checksums are our own object; a fetch through
         * them would read that object back as "committed". */
        memset(base, 0, len);
        committed = 0;
        have_obs = 1;
        rc = EFS_OK;
    } else {
        struct efs_chunk_entry fobs;
        int have_fobs = 0;

        BASE_STEP(rc, efs_client_fetch_published_chunk_obs(ino, ci, base, len, &fobs,
                                                           &have_fobs));
        /* The row the image was built on, not the pre-fetch table read.
         * No row = zero base = empty observation (dcache_steal_dirty). */
        if (rc == EFS_OK) {
            committed = have_fobs ? fobs.generation : 0;
            obs = fobs;
            have_obs = 1;
        }
    }
    if (dcache_trace_on())
        fprintf(stderr, "dcache ino=%llu ci=%u replay committed=%llx fetch_rc=%d own=%d absent=%d\n",
                (unsigned long long)ino, ci, (unsigned long long)committed, rc,
                own != NULL, absent);
    if (rc != EFS_OK) {
        /* A zero-checksum stub returns OK above. This is a span object
         * we could not read. Zero-filling and publishing that image
         * drops every earlier span (concurrent_appends: full size,
         * NUL records). Leave the chain in place. */
        efs_buf_free(base, len);
        efs_buf_free(copy, len);
        replay_seq_undo(ino, ci, seq, before);
        pthread_mutex_unlock(io);
        return replay_busy_step(ino, ci, "fetch", rc);
    }
    if (unheard) {
        /* K225: a whole body is stored only once the image sent before it is known not to have been. */
        int stored = 0, left = 0;
        rc = replay_unheard(ino, ci, unheard, unheard_seq, unheard_put, seq, before, &stored, &left);
        if (rc != EFS_OK || (stored && (!own || !left))) { /* no verdict, or nothing of ours is left to store */
            efs_buf_free(base, len);
            efs_buf_free(copy, len);
            replay_seq_undo(ino, ci, seq, before);
            pthread_mutex_unlock(io);
            return replay_busy_step(ino, ci, "verdict", rc);
        }
        if (stored)
            whole = 0;
    }
    /* K208: read before the PUT, so a truncate a reply first shows during it counts as movement after the rebase. */
    uint64_t rebased_at = dcache_cycle_epoch(ino, obs.read_view.fence_epoch);
    /* A matching base object does not make our body the complete current
     * image: newer spans can hang off that same base (W38). Preserve the
     * fetched span bytes and overlay only our owned ranges in that case.
     * With no live spans the local buffer still contains every byte this
     * client wrote, including ranges cleared after commit. A different
     * base generation is the peer's image (peer_shared_pwrite). */
    if (whole) {
        /* K225: no committed image holds this whole write(), so every byte of the chunk is its own, whatever a later
         * patch or an older span object lists. A STALE fold may reveal an older span on a different base, or no row:
         * that is the authority for the next CAS (0 on an empty row), not replacement data for this write. */
        memcpy(base, copy, len);
        bg = committed;
    } else if (absent) {
        /* Nothing published: every byte we hold is ours to publish —
         * the ranges of a partial write or the span.
         * CAS on the empty row (not UNCOND): a peer span that lands
         * first STALEs us into a normal round instead of being erased. */
        if (own) {
            dcache_overlay_own(base, copy, own, len);
        } else if (span_len && (uint64_t)span_off + span_len <= len) {
            memcpy(base + span_off, copy + span_off, span_len);
        } else {
            memcpy(base, copy, len);
        }
        bg = 0;
    } else if (have_base && object_gen && committed == object_gen &&
               (!own || body_gen == object_gen) && /* K500: a body cut or not installed since is merged, not copied */
               !chunk_obs_has_live_spans(&obs) && !chunk_obs_masked(&obs)) {
        memcpy(base, copy, len);
        bg = committed;
    } else if (!own) {
        /* A span publish drops the record once it commits. The bytes
         * outside that span are not this client's; copying the whole
         * image deletes a peer's exclusive range. A full-chunk image
         * (span_len == 0) is still a full overwrite. */
        if (span_len && (uint64_t)span_off + span_len <= len) {
            memcpy(base + span_off, copy + span_off, span_len);
            bg = committed;
        } else if (!have_base) {
            /* K474: no record and no base: the body is not the whole chunk's bytes. Never stored; the entry is kept,
             * and the round ends EIO for the REPORT's caller (fsync(), close()). No path is known that gets here. */
            fprintf(stderr, "replay ino=%llu ci=%u: a body with no record and no base is not stored\n",
                    (unsigned long long)ino, ci);
            efs_buf_free(base, len);
            efs_buf_free(copy, len);
            replay_seq_undo(ino, ci, seq, before);
            pthread_mutex_unlock(io);
            return EFS_ERR_IO;
        } else if (!(have_base && object_gen &&
                     (committed != object_gen ||
                      chunk_obs_has_live_spans(&obs)))) {
            memcpy(base, copy, len);
            bg = EFS_CHUNK_BASE_UNCOND; /* UNCOND-OK: have_base and no record: the whole chunk */
        } else {
            bg = committed;
        }
    } else {
        dcache_overlay_own(base, copy, own, len);
        bg = committed;
    }
    uint32_t a0 = 0, n0 = 0;
    efs_chunk_own_run(&obs, own && dcache_one_run(own, len, &a0, &n0), &a0, &n0, len);
    if (whole)
        obs.own_run = len; /* every byte is the program's (K225) */
    rc = dcache_put_now(ino, ci, base, len, bg, seq, end, 0, 0,
                        have_obs ? &obs : NULL);
    pthread_mutex_lock(dcache_mu(s));
    e = dcache_find(s, ino, ci);
    if (e && e->data && e->len >= len) {
        if (e->base_gen != EFS_CHUNK_BASE_UNCOND)
            e->base_gen = bg;
        /* The image now rests on the base just fetched (or on an absent row,
         * whose GETCHUNKS still carried the inode epoch). */
        e->image_epoch = have_obs && obs.read_view.count ? obs.read_view.fence_epoch :
                         efs_client_epoch_get(ino);
        dcache_install_image(e, base, len, seq);
        if (rc == EFS_OK && (absent || obs.read_view.count) &&
            e->mutation == mutation && e->object_seq == seq) {
            e->pending_cycle = (struct efs_wb_cycle_state){
                .operation = mutation, .generation = obs.generation,
                .epoch = rebased_at, .spans = obs.ndelta,
                .valid = 1};
            e->pending_seq = seq;
            e->pending_sent = 0;
        }
    }
    pthread_mutex_unlock(dcache_mu(s));
    if (rc != EFS_OK)
        replay_seq_undo(ino, ci, seq, before);
    efs_buf_free(base, len);
    efs_buf_free(copy, len);
    pthread_mutex_unlock(io);
    return replay_busy_step(ino, ci, "put", rc);
}

static int dcache_replay_stale_ex(efs_ino_t ino, uint32_t ci, int absent)
{
    int rc;
    efs_buf_drain_enter();
    rc = dcache_replay_stale_ex_budgeted(ino, ci, absent);
    efs_buf_drain_leave();
    return rc;
}

/* Background incremental reclaim. The old maybe_reclaim ran a full
 * efs_dcache_flush_all() on the WRITER thread once dirty_bytes crossed the
 * limit: a 65536-slot walk with a synchronous GET+PUT per dirty chunk. With
 * a working set at/over the limit (random 4k on >= 2 GiB files) that fired
 * constantly — flush_all was 41% of efs-fuse CPU and chunks were re-PUT ~4x
 * per test as writers re-dirtied slots mid-walk. Now writers just signal;
 * a small pool sweeps slots round-robin until dirty_bytes is back under the
 * low-water mark, so drain cost is spread and parallel instead of a stall. */
#define DCACHE_RECLAIM_THREADS 16
static struct {
    pthread_mutex_t mu;
    pthread_cond_t cv;
    uint32_t cursor;
    uint64_t lim;
    int shutdown;
    int active;
    /* Writer kicks (efs_dcache_maybe_reclaim) and the kick count the last
     * EMPTY sweep saw. Only have_base slots are reclaimable here; a fresh
     * file's chunks (no base) drain through the writer pipeline and close.
     * Under ecopy every dirty slot was such a chunk, dirty_bytes sat above
     * the limit, and 16 workers re-walked 64 dirty lists back to back:
     * dcache_reclaim_main was 39.8 % of efs-fuse (Sep 30 2026,
     * results/measure/20260930-051000-review2). A worker whose sweep
     * found nothing now parks until a writer kicks again, and no sooner
     * than RECLAIM_EMPTY_NAP_NS after the empty sweep. */
    uint64_t kicks;
    uint64_t empty_kicks;
    int64_t empty_until_ns;
    int put_stalled; /* under mu: leftover complete credits cannot retry a failed batch */
    uint64_t stalled_kicks; /* the failed walk's kick, independent of later empty walks */
    /* Full-chunk overwrites waiting to be PUT before close (W30). */
    uint64_t complete;
    /* dcache_kick_complete calls, never lowered: a walk that found nothing
     * empties `complete` only if this stood still since before it (K171). */
    uint64_t full_kicks;
    /* Whole chunks claimed and not stored (K171). Under `mu`. */
    uint64_t owed;
    /* K531: tickets retired, and whether a sweep parked with every upload refused at its stream's mark: only then
     * is a retirement a kick. A refused-as-full PUT's own ticket retires too and must not end that park (K176). */
    uint64_t retires;
    int at_mark;
    /* Dirty bytes all sweepers claimed and their batches have not finished
     * (atomic): each sweeper's cap check counts the others' claims too. */
    uint64_t planned;
    /* Workers inside cond_wait. A kick takes `mu` only when this is
     * non-zero (Oct 1 2026, fstor007 20 GiB dd: `dcache_kick_complete`
     * ran 8× per 1 MiB write and every finished sweep broadcast to the
     * other 15 workers — 52 000 futex calls/s on `mu`, 18 % of the
     * client's cycles in the kernel spinlock, the FUSE thread queued on
     * the same mutex). Dekker order: the worker increments `waiters`
     * before it re-reads `complete`/`kicks`; the kicker bumps those
     * before it reads `waiters`. Both sides are seq_cst, so one of them
     * sees the other's write and no wakeup is lost. */
    int waiters;
} g_reclaim = {
    .mu = PTHREAD_MUTEX_INITIALIZER,
    .cv = PTHREAD_COND_INITIALIZER,
};
static pthread_once_t g_reclaim_once = PTHREAD_ONCE_INIT;

static uint64_t dcache_reclaim_limit(void)
{
    /* Soft reclaim target; allocation admission is enforced in bufpool.c.
     * Dirty-byte accounting alone excludes snapshots and retained bodies. */
    uint64_t lim = 128ull << 20;
    const char *env = getenv("EFS_DCACHE_BYTES");
    if (env && *env) {
        char *end = NULL;
        unsigned long long v = strtoull(env, &end, 10);
        if (end != env && v >= (1ull << 20) && v <= (4ull << 30))
            lim = (uint64_t)v;
    }
    static int noted;
    if (!__atomic_exchange_n(&noted, 1, __ATOMIC_RELAXED))
        efs_setting_u64("EFS_DCACHE_BYTES", lim);
    return lim;
}

#define RECLAIM_EMPTY_NAP_NS (10ll * 1000 * 1000)

static int64_t reclaim_now_ns(void)
{
    struct timespec ts;

    clock_gettime(CLOCK_REALTIME, &ts);
    return (int64_t)ts.tv_sec * 1000000000ll + ts.tv_nsec;
}

static void *dcache_reclaim_main(void *arg)
{
    (void)arg;
    pthread_mutex_lock(&g_reclaim.mu);
    for (;;) {
        uint64_t kicks_seen;
        int npopped = 0;

        for (;;) {
            int64_t now;
            uint64_t kicks;

            if (g_reclaim.shutdown)
                break;
            /* Announce the wait before the checks (see `waiters`). */
            __atomic_add_fetch(&g_reclaim.waiters, 1, __ATOMIC_SEQ_CST);
            if (__atomic_load_n(&g_dcache.dirty_bytes, __ATOMIC_SEQ_CST) <=
                    g_reclaim.lim &&
                __atomic_load_n(&g_reclaim.complete, __ATOMIC_SEQ_CST) == 0) {
                pthread_cond_wait(&g_reclaim.cv, &g_reclaim.mu);
                __atomic_sub_fetch(&g_reclaim.waiters, 1, __ATOMIC_SEQ_CST);
                continue;
            }
            /* The last sweep found nothing and no writer has kicked
             * since: the dirty set is fresh-file chunks, not our work.
             * A complete-chunk kick is work even under the cap. */
            kicks = __atomic_load_n(&g_reclaim.kicks, __ATOMIC_SEQ_CST);
            if ((g_reclaim.put_stalled && kicks == g_reclaim.stalled_kicks) ||
                (kicks == g_reclaim.empty_kicks &&
                 __atomic_load_n(&g_reclaim.complete, __ATOMIC_SEQ_CST) == 0)) {
                pthread_cond_wait(&g_reclaim.cv, &g_reclaim.mu);
                __atomic_sub_fetch(&g_reclaim.waiters, 1, __ATOMIC_SEQ_CST);
                continue;
            }
            now = reclaim_now_ns();
            if (__atomic_load_n(&g_reclaim.complete, __ATOMIC_SEQ_CST) == 0 &&
                now < g_reclaim.empty_until_ns) {
                struct timespec ts;

                ts.tv_sec = (time_t)(g_reclaim.empty_until_ns / 1000000000ll);
                ts.tv_nsec = (long)(g_reclaim.empty_until_ns % 1000000000ll);
                (void)pthread_cond_timedwait(&g_reclaim.cv, &g_reclaim.mu,
                                             &ts);
                __atomic_sub_fetch(&g_reclaim.waiters, 1, __ATOMIC_SEQ_CST);
                continue;
            }
            __atomic_sub_fetch(&g_reclaim.waiters, 1, __ATOMIC_SEQ_CST);
            break;
        }
        if (g_reclaim.shutdown)
            break;
        kicks_seen = __atomic_load_n(&g_reclaim.kicks, __ATOMIC_SEQ_CST);
        uint64_t retires_seen = __atomic_load_n(&g_reclaim.retires, __ATOMIC_SEQ_CST);
        /* Before any PUT of this walk: if the store is full, their tickets' retirements must find no park to end. */
        int was_at_mark = __atomic_exchange_n(&g_reclaim.at_mark, 0, __ATOMIC_SEQ_CST);
        g_reclaim.active++;
        pthread_mutex_unlock(&g_reclaim.mu);

        uint64_t low = g_reclaim.lim - g_reclaim.lim / 8;
        int refused = 0;
        uint32_t claimed = 0, whole = 0, stored = 0;
        int crowded = 0, failed_rc = EFS_OK;
        efs_ino_t failed_ino = 0;
        uint32_t failed_ci = 0;
        /* Up to one pipeline of chunks claimed here, then each stolen and
         * PUT in its own pool worker: a steal that waits (a merge-base fetch,
         * a buffer under pressure, a fault hold) holds up only its own chunk,
         * never chunks claimed before it (k171_idle_kick: two stolen chunks
         * sat unsent behind a held third for 8 s). Full overwrites are taken
         * even under the dirty cap; partial have_base chunks only when over
         * it. Sparse appends stay for close/fsync. */
        {
            struct chunk_put_job jobs[EFS_WRITE_PIPELINE];
            int whole_of[EFS_WRITE_PIPELINE];
            uint64_t planned = 0; /* this sweep's share of g_reclaim.planned */
            uint32_t n = 0, i;
            int rc = EFS_OK, take_rc = EFS_OK;

            while (n < EFS_WRITE_PIPELINE) {
                uint64_t dirty = __atomic_load_n(&g_dcache.dirty_bytes,
                                                 __ATOMIC_RELAXED);
                uint64_t comp = __atomic_load_n(&g_reclaim.complete,
                                                __ATOMIC_RELAXED);
                efs_ino_t pino = 0;
                uint32_t pci = 0, plen = 0;
                int found = 0, pwhole = 0;
                int sh;
                uint64_t kicked;

                uint64_t others = __atomic_load_n(&g_reclaim.planned,
                                                  __ATOMIC_RELAXED);
                dirty = dirty > others ? dirty - others : 0;
                if (comp == 0 && dirty <= low)
                    break;
                kicked = __atomic_load_n(&g_reclaim.full_kicks,
                                         __ATOMIC_SEQ_CST);
                for (sh = 0; sh < DCACHE_SHARDS && !found; sh++) {
                    struct dcache_ent *e;

                    pthread_mutex_lock(&g_dcache.shard[sh]);
                    for (e = g_dcache.dirty_head[sh]; e; e = e->dirty_next) {
                        int is_full;

                        if (!e->dirty || !e->data || !e->have_base ||
                            e->reclaim_claimed)
                            continue;
                        is_full = dcache_full_overwrite(e->have_base,
                                                        e->base_gen,
                                                        e->own);
                        if (!is_full && dirty <= g_reclaim.lim)
                            continue;
                        e->reclaim_claimed = 1;
                        pwhole = is_full;
                        pino = e->ino;
                        pci = e->ci;
                        plen = e->len;
                        found = 1;
                        if (is_full) {
                            /* Spent under the shard lock, so a walk that
                             * skips this claim empties the count after it;
                             * never below zero. */
                            uint64_t c = __atomic_load_n(&g_reclaim.complete,
                                                         __ATOMIC_SEQ_CST);
                            while (c && !__atomic_compare_exchange_n(
                                            &g_reclaim.complete, &c, c - 1, 0,
                                            __ATOMIC_SEQ_CST,
                                            __ATOMIC_SEQ_CST))
                                ;
                        }
                        break;
                    }
                    pthread_mutex_unlock(&g_dcache.shard[sh]);
                }
                if (!found) {
                    /* A chunk filled behind the walk was counted after
                     * `kicked` was read: keep the count and walk again. */
                    uint64_t left = __atomic_exchange_n(&g_reclaim.complete, 0,
                                                        __ATOMIC_SEQ_CST);
                    if (__atomic_load_n(&g_reclaim.full_kicks,
                                        __ATOMIC_SEQ_CST) != kicked)
                        __atomic_add_fetch(&g_reclaim.complete, left,
                                           __ATOMIC_SEQ_CST);
                    break;
                }
                planned += plen;
                __atomic_add_fetch(&g_reclaim.planned, plen, __ATOMIC_RELAXED);
                memset(&jobs[n], 0, sizeof(jobs[n]));
                jobs[n].ino = pino;
                jobs[n].ci = pci;
                jobs[n].reclaim_take = 1;
                jobs[n].take_rc = EFS_ERR_BUSY; /* stays so if never run */
                jobs[n].rc = EFS_ERR_IO;
                whole_of[n] = pwhole;
                n++;
            }
            put_pool_run(jobs, n);
            __atomic_sub_fetch(&g_reclaim.planned, planned, __ATOMIC_RELAXED);
            for (i = 0; i < n; i++) {
                int st = jobs[i].take_rc, jrc;

                if (st <= 0) {
                    uint32_t s = dcache_slot(jobs[i].ino, jobs[i].ci);
                    pthread_mutex_t *mu = dcache_mu(s);
                    struct dcache_ent *e;

                    pthread_mutex_lock(mu);
                    for (e = &g_dcache.e[s]; e; e = e->next)
                        if (e->ino == jobs[i].ino && e->ci == jobs[i].ci &&
                            e->reclaim_claimed)
                            e->reclaim_claimed = 0;
                    pthread_mutex_unlock(mu);
                    if (st < 0 && dcache_retire_gone(jobs[i].ino, jobs[i].ci, st))
                        continue;
                    /* st 0: another thread took it, nothing is lost. */
                    if (st == 0)
                        continue;
                    claimed++;
                    whole += (uint32_t)whole_of[i];
                    if (take_rc == EFS_OK)
                        take_rc = st; /* as before: a failed take decides the sweep */
                    continue;
                }
                npopped++;
                jrc = jobs[i].rc;
                crowded += jrc == EFS_ERR_BUSY && efs_client_put_stream_crowded(jobs[i].ino, jobs[i].ci);
                stored += jrc == EFS_OK;
                if (failed_rc == EFS_OK && jrc != EFS_OK && jrc != EFS_ERR_BUSY &&
                    jrc != EFS_ERR_DRAIN_BUDGET) {
                    failed_rc = jrc;
                    failed_ino = jobs[i].ino;
                    failed_ci = jobs[i].ci;
                }
                claimed++;
                whole += (uint32_t)whole_of[i];
                /* A real error from another job must not be hidden by a budget cut. */
                if (rc == EFS_OK || (rc == EFS_ERR_DRAIN_BUDGET &&
                                     jrc != EFS_OK && jrc != EFS_ERR_DRAIN_BUDGET))
                    rc = jrc;
            }
            refused = (take_rc != EFS_OK ? take_rc : rc) == EFS_ERR_QUOTA;
        }
        pthread_mutex_lock(&g_reclaim.mu);
        g_reclaim.active--;
        /* K176: a sweep refused as full did no work: park until a writer kicks,
         * or the same chunks are sent again at once, for ever. */
        if (refused) /* leftover whole-chunk kicks would keep it running */
            __atomic_store_n(&g_reclaim.complete, 0, __ATOMIC_SEQ_CST);
        /* K171: a whole chunk whose take or PUT failed keeps its count. Nothing says
         * when the next may work except a chunk that gets done (stored, superseded or
         * gone): each of those gives one back, so a chunk is sent again at most once
         * per chunk done. */
        if (!refused) {
            g_reclaim.owed += claimed - stored < whole ? claimed - stored : whole;
            uint64_t back = g_reclaim.owed < stored ? g_reclaim.owed : stored;
            if (back) {
                g_reclaim.owed -= back;
                /* full_kicks first, as dcache_kick_complete. */
                __atomic_add_fetch(&g_reclaim.full_kicks, 1, __ATOMIC_SEQ_CST);
                __atomic_add_fetch(&g_reclaim.complete, back, __ATOMIC_SEQ_CST);
            }
        }
        /* K531: every upload refused at its stream's mark: no work was done. A retired ticket kicks
         * (reclaim_retired), also one that came during the sweep. A walk that sent nothing leaves an earlier
         * sweeper's park at the mark as it found it. No reclaim_kick() under `mu`. */
        int parked_at_mark = !refused && (npopped ? crowded == npopped : was_at_mark);
        if (parked_at_mark) {
            __atomic_store_n(&g_reclaim.at_mark, 1, __ATOMIC_SEQ_CST);
            if (__atomic_load_n(&g_reclaim.retires, __ATOMIC_SEQ_CST) != retires_seen)
                __atomic_add_fetch(&g_reclaim.kicks, 1, __ATOMIC_SEQ_CST);
        }
        /* K429: a failed PUT leaves the chunk dirty. Stop after one batch
         * without progress. Keep the whole-chunk credits for the next kick
         * and let a successful peer resume draining. BUSY and budget cuts
         * alone are transient, and quota and stream parks have their own rules. */
        int stalled = !refused && !stored && failed_rc != EFS_OK;
        int log_stall = stalled && !g_reclaim.put_stalled;
        if (stalled && (log_stall || (int64_t)(kicks_seen - g_reclaim.stalled_kicks) > 0))
            g_reclaim.stalled_kicks = kicks_seen;
        if (npopped)
            g_reclaim.put_stalled = stalled;
        if (npopped == 0 || refused || parked_at_mark || stalled) {
            /* Kicks that arrived during the sweep stay unconsumed:
             * kicks_seen was read before the walk. */
            if ((int64_t)(g_reclaim.empty_kicks - kicks_seen) < 0)
                g_reclaim.empty_kicks = kicks_seen;
            g_reclaim.empty_until_ns = reclaim_now_ns() + RECLAIM_EMPTY_NAP_NS;
        } else {
            /* There was work; this worker goes straight back in (the
             * loop head re-checks), and parked workers were already
             * signalled once per kick. Waking all 15 others here was
             * the herd. */
            g_reclaim.empty_kicks =
                __atomic_load_n(&g_reclaim.kicks, __ATOMIC_SEQ_CST) - 1;
        }
        if (log_stall) {
            pthread_mutex_unlock(&g_reclaim.mu);
            fprintf(stderr, "dcache reclaim parked ino=%llu chunk=%u rc=%d attempts=%d\n",
                    (unsigned long long)failed_ino, failed_ci, failed_rc, npopped);
            pthread_mutex_lock(&g_reclaim.mu);
        }
        if (g_reclaim.shutdown)
            pthread_cond_broadcast(&g_reclaim.cv); /* reclaim_stop waits */
    }
    pthread_mutex_unlock(&g_reclaim.mu);
    return NULL;
}

/* One kick: count it, wake one parked worker if there is one. Busy
 * workers re-read `kicks`/`complete` at their loop head and need no
 * signal; taking `mu` for them put the FUSE thread behind the pool. */
static void reclaim_kick(void)
{
    __atomic_add_fetch(&g_reclaim.kicks, 1, __ATOMIC_SEQ_CST);
    if (__atomic_load_n(&g_reclaim.waiters, __ATOMIC_SEQ_CST) == 0)
        return;
    pthread_mutex_lock(&g_reclaim.mu);
    pthread_cond_signal(&g_reclaim.cv);
    pthread_mutex_unlock(&g_reclaim.mu);
}

/* A settle retired a ticket. retires before at_mark, the parker in the other order: one of the two sees the other. */
static void reclaim_retired(void)
{
    __atomic_add_fetch(&g_reclaim.retires, 1, __ATOMIC_SEQ_CST);
    if (__atomic_exchange_n(&g_reclaim.at_mark, 0, __ATOMIC_SEQ_CST))
        reclaim_kick();
}

static void dcache_reclaim_start(void)
{
    __atomic_store_n(&efs_client_put_retired, reclaim_retired, __ATOMIC_RELEASE);
    g_reclaim.lim = dcache_reclaim_limit();
    for (int i = 0; i < DCACHE_RECLAIM_THREADS; i++) {
        pthread_t t;
        if (pthread_create(&t, NULL, dcache_reclaim_main, NULL) != 0) {
            g_reclaim.shutdown = 1;
            pthread_cond_broadcast(&g_reclaim.cv);
            return;
        }
        pthread_detach(t);
    }
}

static void dcache_kick_complete(void)
{
    pthread_once(&g_reclaim_once, dcache_reclaim_start);
    /* full_kicks first: a walk that takes this count away must see it. */
    __atomic_add_fetch(&g_reclaim.full_kicks, 1, __ATOMIC_SEQ_CST);
    __atomic_add_fetch(&g_reclaim.complete, 1, __ATOMIC_SEQ_CST);
    reclaim_kick();
}

void efs_dcache_maybe_reclaim(void)
{
    /* getenv per write walks environ on the hot path; the limit is fixed
     * for the process, so it is cached atomically (every thread computes
     * the same value). */
    static uint64_t lim_cache;
    uint64_t lim = __atomic_load_n(&lim_cache, __ATOMIC_RELAXED);
    if (!lim) {
        lim = dcache_reclaim_limit();
        __atomic_store_n(&lim_cache, lim, __ATOMIC_RELAXED);
    }
    uint64_t dirty =
        __atomic_load_n(&g_dcache.dirty_bytes, __ATOMIC_RELAXED);
    if (dirty <= lim)
        return;
    pthread_once(&g_reclaim_once, dcache_reclaim_start);
    reclaim_kick();
    /* Inline assistance at 2x the soft target: the background pool is
     * drain-limited (a partial-entry flush is a GET+PUT at disk latency).
     * Allocation admission is the hard bound; this only helps throughput.
     * A few slots inline is backpressure, not the old full-table stall. */
    if (dirty > lim * 2) {
        const int was = efs_put_background;
        efs_put_background = 1; /* K531: no call asked for these bytes to be stored */
        for (int i = 0; i < 8; i++) {
            uint32_t s = __atomic_fetch_add(&g_reclaim.cursor, 1,
                                            __ATOMIC_RELAXED) &
                         (DCACHE_SLOTS - 1);
            (void)dcache_flush_slot(s, 0, 0);
            if (__atomic_load_n(&g_dcache.dirty_bytes, __ATOMIC_RELAXED) <=
                lim * 2)
                break;
        }
        efs_put_background = was;
    }
}

/* Stop the reclaim pool before shutdown-time state (conns, export) goes
 * away; an in-flight flush would otherwise touch freed client state. Waits
 * until no worker is mid-flush. */
void efs_dcache_reclaim_stop(void)
{
    pthread_mutex_lock(&g_reclaim.mu);
    g_reclaim.shutdown = 1;
    pthread_cond_broadcast(&g_reclaim.cv);
    while (g_reclaim.active > 0)
        pthread_cond_wait(&g_reclaim.cv, &g_reclaim.mu);
    pthread_mutex_unlock(&g_reclaim.mu);
}

/* Persistent PUT workers draining a shared FIFO of chunk jobs. Reentrant:
 * each put_pool_run enqueues its jobs tagged with a per-batch tracker and
 * waits on that tracker, so concurrent writers (WB workers) all stay in flight
 * instead of racing on a single batch slot. Queue depth spans several batches
 * so enqueuers rarely block. */
#define PUT_POOL_QDEPTH 32
static struct {
    pthread_mutex_t mu;
    pthread_cond_t cv;     /* the worker's: a job arrived, or shutdown */
    struct efs_line room;  /* producers waiting for a slot, in order */
    struct efs_watch busy; /* of the record of the worker's job */
    struct chunk_put_job *q[PUT_POOL_QDEPTH];
    int head, tail, count;
    int idle; /* no job running and none queued; written under mu, read without */
} g_put_sh[EFS_WRITE_PIPELINE];
static struct {
    pthread_t tids[EFS_WRITE_PIPELINE];
    int nworkers;
    int ready;
    int shutdown;
    int rr;
} g_put_pool;

/* The worker does not touch the job after this: its owner may retire and reuse it. */
static void put_pool_complete(struct chunk_put_job *job)
{
    struct put_batch *bp = job->bp;

    pthread_mutex_lock(&bp->mu);
    job->completed = 1;
    if (--bp->remaining == 0 || bp->each)
        pthread_cond_signal(&bp->cv); /* one waiter, the owner */
    pthread_mutex_unlock(&bp->mu);
}

static void *put_pool_thread(void *arg)
{
    int si = (int)(intptr_t)arg;
    for (;;) {
        struct chunk_put_job *job;

        pthread_mutex_lock(&g_put_sh[si].mu);
        while (g_put_sh[si].count == 0 && !__atomic_load_n(&g_put_pool.shutdown, __ATOMIC_ACQUIRE))
            pthread_cond_wait(&g_put_sh[si].cv, &g_put_sh[si].mu);
        if (__atomic_load_n(&g_put_pool.shutdown, __ATOMIC_ACQUIRE) && g_put_sh[si].count == 0) {
            pthread_mutex_unlock(&g_put_sh[si].mu);
            return NULL;
        }
        job = g_put_sh[si].q[g_put_sh[si].head];
        g_put_sh[si].head = (g_put_sh[si].head + 1) % PUT_POOL_QDEPTH;
        g_put_sh[si].count--;
        __atomic_store_n(&g_put_sh[si].idle, 0, __ATOMIC_RELAXED);
        efs_line_busy(&g_put_sh[si].room, 0, job->rec);
        efs_line_wake(&g_put_sh[si].room);
        pthread_mutex_unlock(&g_put_sh[si].mu);
        /* The job's I/O is the submitter's progress. */
        assert(!efs_wait_current());
        struct efs_wait_scope joined;
        efs_wait_scope_join(&joined, job->rec, job->absolute_ms);

        uint64_t previous = efs_client_rpc_deadline_ms();
        efs_client_rpc_set_deadline_ms(job->deadline);
        /* K171: a job not started when its operation is cancelled stays so. */
        if (efs_client_rpc_past_deadline() || efs_progress_cancelled(job->rec)) {
            job->rc = EFS_ERR_BUSY;
        } else {
            efs_client_put_cohort_enter(&job->bp->cohort);
            int alloc_previous = efs_buf_pressure_alloc_scope(job->pressure_alloc);
            chunk_put_worker(job);
            efs_buf_pressure_alloc_scope(alloc_previous);
            efs_client_put_cohort_leave();
        }
        efs_client_rpc_set_deadline_ms(previous);
        efs_wait_scope_leave(&joined);
        pthread_mutex_lock(&g_put_sh[si].mu);
        efs_line_idle(&g_put_sh[si].room, 0);
        __atomic_store_n(&g_put_sh[si].idle, g_put_sh[si].count == 0, __ATOMIC_RELAXED);
        pthread_mutex_unlock(&g_put_sh[si].mu);

        put_pool_complete(job);
    }
}

static pthread_mutex_t g_put_init = PTHREAD_MUTEX_INITIALIZER;

static int put_pool_ensure(void)
{
    uint32_t i;
    if (__atomic_load_n(&g_put_pool.ready, __ATOMIC_ACQUIRE))
        return 0;
    pthread_mutex_lock(&g_put_init);
    if (!__atomic_load_n(&g_put_pool.ready, __ATOMIC_ACQUIRE)) {
        __atomic_store_n(&g_put_pool.shutdown, 0, __ATOMIC_RELEASE);
        uint32_t n = EFS_WRITE_PIPELINE;
        for (i = 0; i < n; i++) {
            pthread_mutex_init(&g_put_sh[i].mu, NULL);
            pthread_cond_init(&g_put_sh[i].cv, NULL);
            g_put_sh[i].room =
                (struct efs_line)EFS_LINE_INIT(&g_put_sh[i].busy, 1);
            g_put_sh[i].idle = 1;
        }
        for (i = 0; i < n; i++) {
            if (pthread_create(&g_put_pool.tids[i], NULL, put_pool_thread,
                               (void *)(intptr_t)i) != 0) {
                uint32_t s, j;
                __atomic_store_n(&g_put_pool.shutdown, 1, __ATOMIC_RELEASE);
                for (s = 0; s < n; s++) {
                    pthread_mutex_lock(&g_put_sh[s].mu);
                    pthread_cond_broadcast(&g_put_sh[s].cv);
                    efs_line_wake(&g_put_sh[s].room);
                    pthread_mutex_unlock(&g_put_sh[s].mu);
                }
                for (j = 0; j < i; j++)
                    pthread_join(g_put_pool.tids[j], NULL);
                g_put_pool.shutdown = 0;
                for (s = 0; s < n; s++) {
                    pthread_cond_destroy(&g_put_sh[s].cv);
                    pthread_mutex_destroy(&g_put_sh[s].mu);
                }
                pthread_mutex_unlock(&g_put_init);
                return -1;
            }
        }
        g_put_pool.nworkers = (int)n;
        __atomic_store_n(&g_put_pool.ready, 1, __ATOMIC_RELEASE);
    }
    pthread_mutex_unlock(&g_put_init);
    return 0;
}

static int put_shard_has_room(const void *shard)
{
    const __typeof__(g_put_sh[0]) *sh = shard;
    return sh->count < PUT_POOL_QDEPTH ||
           __atomic_load_n(&g_put_pool.shutdown, __ATOMIC_ACQUIRE);
}

/* An idle worker first, from the round-robin start: a job queued behind a
 * worker whose job waits (a slow PUT, a steal fetching its base, a fault
 * hold) waited with it while other workers sat idle (k171_idle_kick: one
 * chunk sat 8 s behind a held one). The flag is a hint; a race only
 * queues as before. */
static int put_pool_pick(int start, int *claimed)
{
    int n = g_put_pool.nworkers;
    for (int k = 0; k < n; k++) {
        int si = (int)(((unsigned)start + (unsigned)k) % (unsigned)n);
        int idle = 1;
        /* Claimed, not just read: two batches submitted at once otherwise
         * both pick one idle worker and one chunk waits behind the other's
         * (k171_idle_kick: chunk 2 behind held chunk 0 for 8 s). */
        if (__atomic_compare_exchange_n(&g_put_sh[si].idle, &idle, 0, 0,
                                        __ATOMIC_ACQ_REL, __ATOMIC_RELAXED)) {
            *claimed = 1;
            return si;
        }
    }
    *claimed = 0;
    return (int)((unsigned)start % (unsigned)n);
}

/* Queue one job that bp->remaining already counts; a refused one completes here. */
static void put_pool_submit(struct chunk_put_job *job, struct put_batch *bp,
                            uint64_t deadline, int start)
{
    const struct efs_wait_scope *scope = efs_wait_current();
    int claimed;
    int si = put_pool_pick(start, &claimed);

    job->completed = 0;
    job->bp = bp;
    job->deadline = deadline;
    job->rec = efs_wait_record();
    job->absolute_ms = scope ? scope->absolute_ms : 0;
    job->pressure_alloc = efs_buf_pressure_alloc_active();
    pthread_mutex_lock(&g_put_sh[si].mu);
    /* The thread deadline, the owner's, clips the wait; in a scope it
     * also ends B after the place in line last moved. */
    int room_rc = efs_line_wait(&g_put_sh[si].room, &g_put_sh[si].mu,
                                put_shard_has_room, &g_put_sh[si],
                                deadline);
    int shutdown = __atomic_load_n(&g_put_pool.shutdown, __ATOMIC_ACQUIRE);
    if (shutdown || room_rc != EFS_OK || efs_client_rpc_past_deadline() ||
        efs_wait_cancelled()) {
        /* Not queued: give the claim back. shortcut: a fallback job
         * already running there is not seen; costs only a wait in line. */
        if (claimed && g_put_sh[si].count == 0)
            __atomic_store_n(&g_put_sh[si].idle, 1, __ATOMIC_RELAXED);
        pthread_mutex_unlock(&g_put_sh[si].mu);
        job->rc = shutdown ? EFS_ERR_IO :
                  room_rc != EFS_OK ? room_rc : EFS_ERR_BUSY;
        put_pool_complete(job);
        job->bp = NULL; /* the owner's thread: nothing else holds the job */
        return;
    }
    g_put_sh[si].q[g_put_sh[si].tail] = job;
    g_put_sh[si].tail = (g_put_sh[si].tail + 1) % PUT_POOL_QDEPTH;
    g_put_sh[si].count++;
    __atomic_store_n(&g_put_sh[si].idle, 0, __ATOMIC_RELAXED);
    efs_line_served(&g_put_sh[si].room);
    /* Wake immediately: waiting for all dispatches can deadlock when
     * concurrent producers fill shards before any batch signals them. */
    pthread_cond_signal(&g_put_sh[si].cv);
    pthread_mutex_unlock(&g_put_sh[si].mu);
}

/* K257: one job of a rolling owner, under put_pool_run's deadline rule. The
 * caller has had put_pool_ensure() succeed. */
static void put_pool_start(struct chunk_put_job *job, struct put_batch *bp)
{
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint64_t deadline = previous || efs_wait_current() ? previous : report_clock_ms() + 30000;

    efs_client_rpc_set_deadline_ms(deadline);
    pthread_mutex_lock(&bp->mu);
    bp->remaining++;
    pthread_mutex_unlock(&bp->mu);
    put_pool_submit(job, bp, deadline, (int)__sync_fetch_and_add(&g_put_pool.rr, 1));
    efs_client_rpc_set_deadline_ms(previous);
}

/* The slots of `used` whose job completed; wait: at least one. */
static uint64_t put_pool_done(const struct chunk_put_job *jobs, uint64_t used,
                              struct put_batch *bp, int wait)
{
    uint64_t done = 0;

    pthread_mutex_lock(&bp->mu);
    for (;;) {
        for (uint32_t i = 0; i < EFS_WRITE_PIPELINE; i++)
            if ((used & (1ull << i)) && jobs[i].completed)
                done |= 1ull << i;
        if (done || !wait || !used)
            break;
        pthread_cond_wait(&bp->cv, &bp->mu);
    }
    pthread_mutex_unlock(&bp->mu);
    return done;
}

static int put_pool_run(struct chunk_put_job *jobs, uint32_t batch)
{
    struct put_batch bp;
    uint64_t previous = efs_client_rpc_deadline_ms();
    uint32_t i;
    if (!batch)
        return 0;
    /* In a scope the waits end by lack of progress, not by a total of 30 s. */
    const struct efs_wait_scope *scope = efs_wait_current();
    uint64_t deadline = previous || scope ? previous : report_clock_ms() + 30000;
    efs_client_rpc_set_deadline_ms(deadline);
    if (batch == 1 || put_pool_ensure() != 0) {
        for (i = 0; i < batch; i++) {
            if (efs_client_rpc_past_deadline() || efs_wait_cancelled())
                jobs[i].rc = EFS_ERR_BUSY;
            else
                chunk_put_worker(&jobs[i]);
        }
        efs_client_rpc_set_deadline_ms(previous);
        return 0;
    }
    pthread_mutex_init(&bp.mu, NULL);
    pthread_cond_init(&bp.cv, NULL);
    bp.remaining = (int)batch;
    bp.each = 0;
    memset(&bp.cohort, 0, sizeof(bp.cohort));
    int base = (int)__sync_fetch_and_add(&g_put_pool.rr, 1);
    for (i = 0; i < batch; i++)
        put_pool_submit(&jobs[i], &bp, deadline, base + (int)i);
    /* Accepted jobs own stack references until their exact completion. */
    pthread_mutex_lock(&bp.mu);
    while (bp.remaining > 0)
        pthread_cond_wait(&bp.cv, &bp.mu);
    pthread_mutex_unlock(&bp.mu);
    pthread_mutex_destroy(&bp.mu);
    pthread_cond_destroy(&bp.cv);
    efs_client_rpc_set_deadline_ms(previous);
    return 0;
}

/* Steal ino/ci from the cache and PUT the copy, in the calling worker: a steal
 * that waits (a merge-base fetch, a buffer under pressure) holds up only its own
 * chunk. Returns the steal's result; job->rc is the flush's when it is 1. */
static int steal_and_put(struct chunk_put_job *job)
{
    struct chunk_put_job snapshot = {0};
    uint8_t *copy = NULL;
    int have_obs = 0;
    snapshot.ino = job->ino;
    snapshot.ci = job->ci;
    int st = dcache_steal_dirty(job->ino, job->ci, &copy,
                               &snapshot.flush_len, &snapshot.flush_base_gen,
                               &snapshot.flush_seq, &snapshot.flush_end,
                               &snapshot.flush_delta_off,
                               &snapshot.flush_delta_len, &snapshot.flush_obs,
                               &have_obs);
    if (st <= 0)
        return st;
    const int was = efs_put_background;
    efs_put_background = 1; /* K531: a writeback or reclaim upload */
    snapshot.rc = dcache_put_now(job->ino, job->ci, copy,
                                  snapshot.flush_len, snapshot.flush_base_gen,
                                  snapshot.flush_seq, snapshot.flush_end,
                                  snapshot.flush_delta_off,
                                  snapshot.flush_delta_len,
                                  have_obs ? &snapshot.flush_obs : NULL);
    efs_put_background = was;
    job->rc = dcache_flush_complete(&snapshot, &copy, snapshot.flush_len);
    return st;
}

/* Every writeback job enters the same retained-body ownership path as a
 * cache flush. The former direct bypass carried order zero, dropped its body
 * after PUT, and could be overtaken by an older detached flush admitted later.
 * A successful PUT is not REPORT: dcache_flush_complete keeps the body and
 * matching identity for STALE rebuild, or re-dirties it on PUT failure. */
static void *chunk_put_worker(void *arg)
{
    struct chunk_put_job *job = arg;
    if (job->flush_put) {
        job->rc = dcache_put_now(job->ino, job->ci, job->flush_buf,
                                 job->flush_len, job->flush_base_gen,
                                 job->flush_seq, job->flush_end, job->flush_delta_off,
                                 job->flush_delta_len,
                                 job->flush_have_obs ? &job->flush_obs : NULL);
        return NULL;
    }
    if (job->reclaim_take) {
        job->take_rc = steal_and_put(job);
        return NULL;
    }
    uint32_t cs = data_chunk_size();
    uint64_t start = (uint64_t)job->ci * cs;
    uint64_t lo = job->offset > start ? job->offset : start;
    uint64_t hi = job->end < start + cs ? job->end : start + cs;
    job->deferred = 1; /* the cache owner, never this caller, records the PUT */
    struct buf_credit *had = efs_buf_credit_borrow(job->credit);
    int patched = dcache_try_patch_run(job->ino, lo, (uint32_t)(hi - lo),
                                       (const uint8_t *)job->buf + (lo - job->offset));
    efs_buf_credit_borrow(had);
    if (patched) {
        /* No unowned fragment fallback on a cache refusal, and the refused
         * range is not retained: write() fails and the inode records the loss
         * so that every open description's next fsync/close fails too,
         * whatever the single sticky writeback error holds for another inode.
         * EIO, not NOMEM: POSIX does not list ENOMEM for write(2). Ranges
         * already accepted stay dirty. A write() itself that cannot get its
         * entry's record does fail ENOMEM, as Linux does (K474), and is not
         * queued. Here the record comes out of the reservation the waiting
         * write() holds (job->credit), so a full pool does not end a job. */
        wb_error_record_lost(job->ino);
        job->rc = EFS_ERR_IO;
        return NULL;
    }
    /* K252: the patched piece is accepted, as on the direct copy, whatever the
     * upload does: an error here would report bytes as unwritten that a later
     * flush stores. A failed upload leaves the chunk dirty and a refused steal
     * leaves or puts it back dirty; another flusher can own it. The normal
     * flush publishes and reports its own failure. */
    (void)steal_and_put(job);
    job->rc = EFS_OK;
    return NULL;
}

static int write_chunks_no_replicate(efs_ino_t ino, uint64_t offset, size_t size,
                                     const char *buf);


static int client_write_run(efs_ino_t ino, uint64_t offset, size_t size, const char *buf)
{
    efs_client_mtime_unpin(ino);
    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    struct efs_inode inode;
    int found = efs_export_get_inode(&g_client.export, ino, &inode) == 0;
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);
    if (!found)
        return EFS_ERR_NOT_FOUND;
    int rc = write_chunks_no_replicate(ino, offset, size, buf);
    if (rc == EFS_OK)
        (void)efs_client_note_meta_change(0);
    return rc;
}

int efs_client_write(efs_ino_t ino, uint64_t offset, size_t size, const char *buf)
{
    EFS_METRIC_SCOPE(EM_WRITE);
    if (efs_wb_inode_stalled(ino))
        return EFS_ERR_IO;
    if (!size)
        return EFS_OK;
    uint64_t cs = data_chunk_size();
    if (size > UINT64_MAX - offset)
        return EFS_ERR_INVAL;
    int rc = efs_client_report_admit(2 * (size / cs + 2) + 1);
    if (rc != EFS_OK)
        return rc;
    int slot = write_accept_begin(ino);
    if (slot < 0) {
        efs_client_report_unreserve();
        return slot == -EIO ? EFS_ERR_IO : EFS_ERR_BUSY;
    }
    rc = client_write_run(ino, offset, size, buf);
    write_accept_end(slot);
    efs_client_report_unreserve();
    return rc;
}

int efs_client_write_no_replicate(efs_ino_t ino, uint64_t offset, size_t size, const char *buf)
{
    if (efs_wb_inode_stalled(ino))
        return EFS_ERR_IO;
    efs_client_mtime_unpin(ino);
    if (size == 0)
        return EFS_OK;
    if (size > UINT64_MAX - offset)
        return EFS_ERR_INVAL;

    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    struct efs_inode inode;
    if (efs_export_get_inode(&g_client.export, ino, &inode) != 0) {
        pthread_mutex_unlock(&g_client.idx_mu);
        efs_client_unlock_dir(ino);
        return EFS_ERR_NOT_FOUND;
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_unlock_dir(ino);

    /* No pack staging: the KV row has no pack fields and chunks cannot
     * publish under a directory ino, so small writes take the chunk path
     * like everything else. */
    int slot = write_accept_begin(ino);
    if (slot < 0)
        return slot == -EIO ? EFS_ERR_IO : EFS_ERR_BUSY;
    int rc = write_chunks_no_replicate(ino, offset, size, buf);
    write_accept_end(slot);
    return rc;
}

static int write_chunks_no_replicate(efs_ino_t ino, uint64_t offset, size_t size,
                                     const char *buf)
{

    uint64_t end = offset + size;
    uint32_t chunk_size = data_chunk_size();
    uint32_t first_ci = (uint32_t)(offset / chunk_size);
    uint32_t last_ci = (uint32_t)((end - 1) / chunk_size);
    uint32_t nchunks = last_ci - first_ci + 1;

    /* Pipeline independent chunk PUTs (each already fans out 3 fragments). */
    uint32_t pipe = EFS_WRITE_PIPELINE;
    if (pipe < 1)
        pipe = 1;
    if (pipe > nchunks)
        pipe = nchunks;

    for (uint32_t base = first_ci; base <= last_ci; ) {
        uint32_t batch = last_ci - base + 1;
        if (batch > pipe)
            batch = pipe;

        struct chunk_put_job jobs[EFS_WRITE_PIPELINE];

        for (uint32_t i = 0; i < batch; i++) {
            memset(&jobs[i], 0, sizeof(jobs[i]));
            jobs[i].ino = ino;
            jobs[i].ci = base + i;
            jobs[i].offset = offset;
            jobs[i].buf = buf;
            jobs[i].end = end;
            jobs[i].rc = EFS_ERR_IO;
            jobs[i].deferred = 0;
            jobs[i].credit = efs_buf_credit_self();
        }
        put_pool_run(jobs, batch);

        for (uint32_t i = 0; i < batch; i++)
            if (jobs[i].rc != EFS_OK)
                return jobs[i].rc;
        base += batch;
    }

    efs_client_lock_dir(ino);
    pthread_mutex_lock(&g_client.idx_mu);
    /* Grow the size based on the current value under the lock, not the stale
     * copy read before the (unlocked) write loop, so concurrent writes on
     * different FUSE worker threads cannot shrink or mis-set the size.
     * Size grow already bumps mtime — do not also call set_mtime (that was
     * a double sync_hardlink_attrs + rollup walk per write job). */
    struct efs_inode cur;
    int grew = efs_export_get_inode(&g_client.export, ino, &cur) == 0 && cur.size < end;
    if (grew) {
        efs_export_set_size_norollup(&g_client.export, ino, end);
    } else {
        uint64_t sec;
        uint32_t nsec;
        now_ns(&sec, &nsec);
        efs_export_set_mtime_ns_norollup(&g_client.export, ino, sec, nsec);
    }
    pthread_mutex_unlock(&g_client.idx_mu);
    efs_client_mark_ino_dirty(ino);
    efs_client_unlock_dir(ino);
    if (grew)
        dcache_note_unreserved(ino, end);

    return EFS_OK;
}

