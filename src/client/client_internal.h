#ifndef EFS_CLIENT_INTERNAL_H
#define EFS_CLIENT_INTERNAL_H

#include "efs/common.h"
#include "efs/erasure.h"
#include "efs/wb_recovery.h"
#include "efs/metadata.h"
#include "efs/network.h"
#include "efs/protocol.h"
#include "efs/opid.h"
#include "efs/lock.h"
#include <pthread.h>
#include <sys/types.h>
#include "progress.h"

/* Chunk-buffer pool (bufpool.c): recycles <=EFS_CHUNK_SIZE buffers so the
 * dcache/rdcache/flush churn stays out of malloc (arena bloat added ~17 GB
 * of RSS across 200+ threads). Free with the SAME len passed at alloc. */
void *efs_buf_alloc(uint32_t len);
void *efs_buf_alloc_prefetch(uint32_t len);
/* Demand-read buffers (chunk staging, packed-read scratch): may use a read
 * headroom above the write budget, so pending writes cannot starve reads. */
void *efs_buf_alloc_read(uint32_t len);
void efs_buf_free(void *p, uint32_t len);
#define EFS_DCACHE_ENTRY_BUDGET 1024u
/* Local capacity contention returns BUSY; QUOTA is reserved for backend verdicts. */
int efs_buf_reserve(uint64_t bytes);
int efs_buf_reserve_request(uint64_t bytes, uint64_t metadata);
/* One stack waiter per admission; no cache/append lock across wait. Waiters are
 * queued in order of registration; the first with a request the budget can hold
 * is the head. While there is one, others reserve only what fits beside the
 * head's request in both budgets (K333), and no prefetch allocates (demand
 * reads and drains do). The pool mutex protects
 * registration, interests and notification predicates.
 * Stripe interests are installed BEFORE trylock; unlock publishes afterward.
 * Capacity notifications exclude their own thread (drain scratch is not
 * progress); PUT-window completion includes it (another cohort may be due). */
struct efs_buf_pressure_waiter {
    struct efs_buf_pressure_waiter *next;
    struct efs_qlock *stripes[16]; /* append locks it found taken */
    uint64_t bytes, metadata; /* the request, once efs_buf_pressure_need ran */
    struct efs_wait wait;     /* one for the whole admission */
    uint64_t moved_ms;        /* head: a new low of `best`; else one ahead reserved */
    uint64_t best;            /* as head, the least its request has been short of */
    int changed, need_set, registered, scratch, foreign, idle;
    int owed, spent;          /* K396: a granted wait awaits its buffer; stamped since the last publish */
    const void *rec;          /* K396: the call's wait record, what its pool and replay threads join */
};
void efs_buf_pressure_begin(struct efs_buf_pressure_waiter *w);
void efs_buf_pressure_end(void *w);
void efs_buf_pressure_reset(void);
/* The request this waiter needs room for: a capacity release wakes it only when
 * that room exists. Without it every release wakes it. */
void efs_buf_pressure_need(uint64_t bytes, uint64_t metadata);
/* This thread's pressure waiter; and name the waiter a helper thread works for. */
struct efs_buf_pressure_waiter *efs_buf_pressure_self(void);
struct efs_buf_pressure_waiter *efs_buf_pressure_behalf(struct efs_buf_pressure_waiter *w);
/* A drain pass was refused scratch by the budget: wake on scratch room too. */
void efs_buf_pressure_scratch_arm(void);
void efs_buf_pressure_scratch(int published);
/* Local-only result of a budget refusal inside the allocation scope (pressure
 * flush and REPORT; the flush a write() runs itself), never a wire/storage
 * status. Outside the scope a budget refusal remains NOMEM. */
#define EFS_ERR_DRAIN_BUDGET (-1000)
void *efs_buf_alloc_result(uint32_t len, int *rc);
void *efs_buf_record_alloc(uint32_t len);
void efs_buf_record_free(void *p, uint32_t len);
/* A write() waits for its write-back job holding its reservation: the thread that stores the job's bytes spends it
 * (K474), so a full pool cannot refuse them. borrow() returns what the thread had, to be borrowed back. */
struct buf_credit;
struct buf_credit *efs_buf_credit_self(void);
struct buf_credit *efs_buf_credit_borrow(struct buf_credit *credit);
int efs_buf_pressure_alloc_active(void);
int efs_buf_pressure_alloc_scope(int active); /* returns previous thread scope */
void efs_buf_pressure_watch(struct efs_qlock *stripe, int watch);
void efs_buf_pressure_unlock(struct efs_qlock *stripe);
void efs_buf_pressure_progress(void);
void efs_buf_pressure_renew(void); /* a body's first PUT was acknowledged, or its room came back */
/* In a wait scope: has the wait below ended? Asked without sleeping, between the drains a write() runs. */
int efs_buf_pressure_overdue(void);
/* Sleep until this waiter's notification. EFS_ERR_BUSY: at end_ms (0 none) or
 * the thread deadline, or, in a wait scope, B after the registration or the last
 * movement of moved_ms. Not a cancellation point. */
int efs_buf_pressure_wait(uint64_t end_ms);
void efs_buf_unreserve(void);
int efs_buf_should_drain(void);
void efs_buf_drain_enter(void);
void efs_buf_drain_leave(void);
void efs_buf_budget_stats(uint64_t *live, uint64_t *reserved,
                           uint64_t *backing, uint64_t *limit);
struct efs_publication_ack_queue;
struct efs_publication_ack_queue *efs_client_publication_ack_alloc(void);
int efs_client_publication_ack_free(struct efs_publication_ack_queue *);
/* Staged typed writeback: caller owns/serializes a budgeted queue per stream.
 * Admit every intent before send. No cache lock may be held across these RPCs.
 * Progress never consumes bytes; writeback consumes exact terminal evidence.
 * Retirement survives cache-entry destruction and lost retirement ACKs. */
/* Reserve the recovery queue before accepting any application bytes. A full
 * receipt window must drain first; caller owns this queue through retirement. */
int efs_client_publication_admit_write(struct efs_publication_ack_queue **,
    efs_ino_t, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *, uint32_t off,
    const uint8_t *src, uint32_t len);
int efs_client_publication_progress(struct efs_publication_ack_queue *, uint64_t,
    struct efs_msg_publication_reply *);
int efs_client_publication_writeback(struct efs_publication_ack_queue *,
    efs_ino_t, uint64_t generation, uint32_t ci, uint64_t object,
    uint64_t sequence, uint64_t size);
int efs_client_publication_retire(struct efs_publication_ack_queue *);
/* First typed write reserves body and range ownership before accepting bytes;
 * never adopts an existing legacy dirty body. No network I/O here. */
int efs_dcache_admit_lane_write(efs_ino_t, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *, uint32_t off,
    const uint8_t *src, uint32_t len);
/* dst is the decoded image at base's authoritative lane view. Resolve owned
 * ranges against that same complete fence history before changing any byte. */
int efs_dcache_retire_clipped(efs_ino_t, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *,
    const struct efs_msg_inode_getchunks_reply *);
int efs_dcache_overlay_lane(efs_ino_t, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *,
    const struct efs_msg_inode_getchunks_reply *, uint8_t *dst, uint32_t len);
int efs_dcache_consume_publication(efs_ino_t, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, const struct efs_msg_publication_reply *,
    int *consumed);
void *efs_buf_metadata_alloc(size_t size);
void efs_buf_metadata_free(void *p, size_t size);
void efs_rdcache_trim(void);
void efs_dcache_trim_metadata(void);
void efs_buf_metadata_stats(uint64_t *live, uint64_t *reserved, uint64_t *limit);
efs_ino_t efs_dcache_pressure_ino(efs_ino_t after);

struct efs_client {
    int (*delegation_grant)(efs_ino_t, uint64_t, uint64_t *grant); /* an error: no admission */
    struct efs_node nodes[EFS_MAX_NODES];
    uint32_t node_count;
    efs_node_id_t local_node_id;

    efs_export_id_t export_id;
    char export_name[EFS_MAX_NAME];
    struct efs_export export;
    pthread_mutex_t lock;
    /* Per-parent-directory stripes: create/unlink/chmod in different dirs
     * overlap. g_client.lock stays the rare table lock (realloc / snapshot). */
#define EFS_DIR_LOCKS 64
/* W41: REPORT flush pool size and its inode queue depth (internal
 * constants, not knobs). */
#define EFS_META_FLUSH_POOL 4
#define EFS_META_FLUSH_QLEN 64
    pthread_mutex_t dir_lock[EFS_DIR_LOCKS];
    pthread_mutex_t dirty_mu; /* dirty-set growth + dirty-ops counter */
    pthread_mutex_t idx_mu;   /* inode/name/chunk index mutations */
    int dir_locks_ready;

    /* Per-mount token for cluster flock / open-hold (not a POSIX lock owner). */
    uint64_t flock_token;
    /* I16 namespace/append op-id (§7.9): per-mount identity, one monotonic seq
     * space, and the in-flight set that yields the contiguous ack the
     * server windows reclaim by. A slot is held from the first send of an
     * RPC to its final return; every retry inside reuses the same seq. */
/* Admission already limits next - oldest to the smallest receipt window.
     * No more than that many positions can be live. Scanning 512 slots on
     * every blocked cleanup attempt adds work under the shared opid mutex
     * without admitting any additional request. */
#define EFS_OPID_INFLIGHT EFS_OPID_REPLY_CACHE
    uint8_t opid_uuid[EFS_OPID_UUID_LEN]; /* guarded by inode_rpc.c opid_mu */
    uint32_t opid_epoch;
    uint64_t opid_next;                        /* next seq; 0 = unseeded */
    /* PUT tickets share a stream across all files on each lane shard. A
     * per-cache snapshot counter is insufficient. Separate from namespace
     * ACKs; only explicit ticket retirement may advance its server floor. */
    uint64_t put_next; /* opid_mu; zero initializes fresh mount stream */
    uint64_t opid_inflight[EFS_OPID_INFLIGHT]; /* 0 = free slot */
    /* Blocking WAITs: their own seq space, in-flight set and ack (the server
     * keeps a separate window for them), so a parked WAIT pins nothing else.
     * Slot numbers EFS_OPID_INFLIGHT.. address this set. Guarded by opid_mu. */
    uint64_t opid_changes; /* bumped under opid_mu when an identity ends or a lock-wait slot frees */
    uint64_t wait_next; /* 0 = unseeded */
    uint64_t wait_inflight[EFS_OPID_INFLIGHT];
    /* Successful append session registration, per immutable mount identity.
     * Protected by opid_mu; permission is still checked by the server. */
    uint8_t append_session_uuid[EFS_OPID_UUID_LEN];
    uint32_t append_session_epoch;
    uint8_t append_session_shards[512];
    /* Mount session lifecycle (K5, I23). started: the session was created on
     * its owner shard with this mount's uuid/epoch. fenced: an authority
     * refused the epoch; every later mutation fails EFS_ERR_FENCED locally
     * and nothing is resent under the old epoch. Every access to either
     * flag is a __atomic builtin (release store / acquire load, exchange
     * for the first fence); never a plain read or write, never opid_mu. */
    int session_started;
    int session_fenced;

    /* Persistent connection pool to each server. The server's accept
     * loop handles multiple requests per connection; a pool of conns lets
     * FUSE workers and parallel fragment PUTs proceed without serializing
     * on a single fd. Each conn is TCP or TCP+RDMA (struct efs_conn).
     * Checkout waits if all slots are busy. */
    struct efs_conn *conn[EFS_MAX_NODES][EFS_CLIENT_CONNS_PER_NODE];
    int conn_busy[EFS_MAX_NODES][EFS_CLIENT_CONNS_PER_NODE];
    /* Bumped when the slot's conn is destroyed. Checkout compares it. */
    uint64_t conn_gen[EFS_MAX_NODES][EFS_CLIENT_CONNS_PER_NODE];
    pthread_mutex_t conn_lock[EFS_MAX_NODES];
    pthread_cond_t conn_cv[EFS_MAX_NODES];
    int conn_pool_size; /* 64 (A8: built in); a test may lower it after efs_client_conn_init */

    /* Soft down-mark: after consecutive failures, skip connect attempts for a
     * cooldown so one dead peer cannot stall every chunk PUT (2+1 quorum). */
    int node_fail_streak[EFS_MAX_NODES];
    int64_t node_down_until_ms[EFS_MAX_NODES]; /* CLOCK_MONOTONIC ms; 0 = up */
    int64_t node_probe_after_ms[EFS_MAX_NODES]; /* next background reprobe while down */
    int node_probe_inflight[EFS_MAX_NODES];
    int node_probe_fd[EFS_MAX_NODES]; /* the running probe's socket, -1 none: shutdown cuts it short */
    int node_probe_stop; /* shutdown began: no probe starts or re-arms (atomic) */
    int node_mute[EFS_MAX_NODES]; /* last contact: TCP accepted, declaration unanswered */
    /* K106: a hello went unanswered while the member's replies on other conns kept arriving (a server out of file
     * descriptors): checkouts take or queue for the conns held and open none, until a hello is answered. */
    int node_noconn[EFS_MAX_NODES]; /* K550, atomic: 0, or the number of the connect mark */
    int node_noaccept[EFS_MAX_NODES];
    /* K387: the current full state: when it began, when it was last said, closed probes since */
    int64_t node_full_since_ms[EFS_MAX_NODES], node_full_said_ms[EFS_MAX_NODES];
    uint32_t node_full_probes[EFS_MAX_NODES];
    int64_t node_reply_ms[EFS_MAX_NODES]; /* when a reply from the member was last accepted (atomic) */
/* A hello silent since `since` while a reply was accepted since then says the member takes no new connection, not that
 * it is gone. A reply still unread does not count: it may be older than the hello. */
#define NODE_ANSWERED_SINCE(i, since) (__atomic_load_n(&g_client.node_reply_ms[i], __ATOMIC_RELAXED) >= (since))
    /* K106 (a): conns whose owner waits for a replay-safe reply (a verdict may
     * cut them), the one waiter running the exchange, and when the last ended. */
#define CONN_WAIT_CUT 2 /* conn_wait: 0 no wait, 1 an owner waits for a reply, 2 a verdict shut the socket */
    int conn_wait[EFS_MAX_NODES][EFS_CLIENT_CONNS_PER_NODE];
    /* K538: a wait on this slot ended uncut; the release after it (the reply was read) notes the member. */
    uint8_t conn_awaited[EFS_MAX_NODES][EFS_CLIENT_CONNS_PER_NODE];
    int conn_dial_fd[EFS_MAX_NODES][EFS_CLIENT_CONNS_PER_NODE]; /* fd + 1 of a dial inside its declaration, 0 none */
    int node_exch_busy[EFS_MAX_NODES];
    int64_t node_exch_end_ms[EFS_MAX_NODES];

    /* When non-zero, metadata replication is coalesced: changes only mark
     * dirty and flush every meta_batch_ops operations (or when forced on
     * unmount). Flushes pack the full export into 2+1 pages and push a tiny
     * EFSR root (≥2 acks). C tests leave this at 0 for immediate sync. */
    int meta_batch;
    uint32_t meta_batch_ops; /* flush threshold; 0 → default */
    uint32_t meta_dirty_ops;
    int meta_dirty;

    /* Dirty tracking for batched meta flushes (meta_batch only) lives in
     * write.c as per-inode records (W41, Oct 2 2026): a REPORT detaches
     * one inode's marks, not the process's. These two are the live totals
     * (records with a dirty inode row / dirty chunk entries), under
     * dirty_mu. */
    uint64_t dirty_ino_count;
    uint64_t dirty_chunk_count;

    /* Metadata-flush pool (W41): batched threshold flushes and D24's
     * landed-PUT kicks run here so the REPORT build never executes on a
     * FUSE worker thread. note_meta_change() enqueues ino 0 (whole set);
     * report_landed_note enqueues the inode that crossed the threshold. */
    pthread_t meta_flush_tids[EFS_META_FLUSH_POOL];
    int meta_flush_n;
    pthread_mutex_t meta_flush_mu;
    pthread_cond_t meta_flush_cv;
    efs_ino_t meta_flush_q[EFS_META_FLUSH_QLEN];
    unsigned meta_flush_qh, meta_flush_qn;
    struct timespec meta_flush_ready; /* the queued kicks' coalescing boundary */
    unsigned meta_flush_delay_ms; /* of the kick that set it */
    int meta_flush_stop;
    int meta_flush_started;
    int last_err;          /* EFS_ERR_* from the last mutating client op */
    int write_readonly;    /* mount is read-only (no write path enabled) */
};

struct efs_report_pressure {
    uint64_t pending_records, inflight_records, reserved_records;
    uint64_t pending_bytes, oldest_ms, admission_waits, admission_timeouts;
};
/* Before mutation, without table/directory/append locks. Reservation lasts
 * through synchronous writeback completion and conversion to dirty marks. */
int efs_client_report_admit(uint64_t records);
void efs_client_report_unreserve(void);
void efs_client_report_pressure_stats(struct efs_report_pressure *out);

/* Mark inode/chunk dirty for the next batched metadata delta flush.
 * No-ops when meta_batch is disabled. Takes dirty_mu internally. */
void efs_client_mark_ino_dirty(efs_ino_t ino);
int efs_client_ino_is_dirty(efs_ino_t ino);
int efs_client_ino_has_unpublished_data(efs_ino_t ino);
/* K188: largest end in (above, upto] of this client's own written bytes that no REPORT has applied; a result at
 * or below above means none. */
uint64_t efs_client_ino_written_end(efs_ino_t ino, uint64_t above, uint64_t upto);
/* Explicit utimens: data-path mtime bumps and REPORT echoes must not
 * put "now" back over a user-set (possibly older) mtime. */
void efs_client_mtime_pin(efs_ino_t ino);
void efs_client_mtime_unpin(efs_ino_t ino);
int efs_client_mtime_is_pinned(efs_ino_t ino);
/* EFS_DCACHE_TRACE=1 set (dcache/report/utimens stderr trace). */
int efs_dcache_trace_on(void);
void efs_client_mark_chunk_dirty(efs_ino_t ino, uint32_t chunk_index);
int efs_client_ensure_meta_room(uint64_t extra_inodes, uint64_t extra_chunks);

/* Staging-table eviction (client-cache design Part A): the evictor thread
 * bounds g_client.export to EFS_CLIENT_META_MB (default 256) by dropping
 * clean, closed, unreported rows + chunk recs (LRU by last touch). */
void efs_client_stage_evict_start(void);
void efs_client_stage_evict_stop(void);
/* Register the FUSE-layer pin providers (open fd, byte-range lock) before
 * the evictor thread starts. stage_evict.c is linked into non-FUSE binaries,
 * so it must not reference efs_fuse.c symbols directly. */
void efs_client_stage_set_pin_hooks(int (*is_open)(efs_ino_t),
                                    int (*has_plock)(efs_ino_t));
void efs_client_stage_evict_kick(void);
/* In-flight op pin (design rule 3, and a live append reservation).
 * Balanced pin/unpin around the op. Takes only its own leaf lock. */
void efs_client_stage_pin(efs_ino_t ino);
void efs_client_stage_unpin(efs_ino_t ino);
/* K188 (write.c): the host granted this client an append of ino at that content epoch. */
void efs_client_append_reserved(efs_ino_t ino, uint64_t content_epoch);
/* K188 (write.c): this client's last release of ino; the caller holds the inode's open stripe. */
void efs_client_append_closed(efs_ino_t ino);
/* K625/D256 (write.c): the give-back at the last release on a full store. */
uint64_t efs_client_append_granted(efs_ino_t ino);
void efs_client_append_stored(efs_ino_t ino, uint64_t size);
int efs_client_give_back_claim(efs_ino_t ino);
void efs_client_give_back_unclaim(int slot);
int efs_client_give_back_reject(efs_ino_t ino, uint64_t *from);
int efs_client_give_back_drop(efs_ino_t ino, uint64_t from);
void efs_client_give_back_kept(efs_ino_t ino, const char *reason, int rc);
/* K273: note a staged append's end; whether a write ending at `end` must publish the file first. */
void efs_client_append_staged(efs_ino_t ino, uint64_t end);
int efs_client_append_ahead(efs_ino_t ino, uint64_t end);
/* Targeted drop of one ino (ghost reclaim at last close). Takes the table
 * locks itself; safe to call from any FUSE handler. */
void efs_client_stage_evict_ino(efs_ino_t ino);
/* LRU touch — takes the leaf LRU lock internally (safe under the table
 * locks). Call when a row is staged or used. */
void efs_client_stage_touch(efs_ino_t ino);
/* Pin queries used by the evictor (also usable elsewhere). */
int efs_client_ino_is_dirty_locked(efs_ino_t ino); /* caller holds dirty_mu */
void efs_client_dirty_sets_free(void); /* teardown: drop every dirty record */
int efs_client_ino_is_open(efs_ino_t ino);
int efs_client_ino_has_plock(efs_ino_t ino);
int efs_dcache_ino_pinned(efs_ino_t ino);
int efs_client_rpc_lookup(efs_export_id_t export_id, efs_ino_t parent,
                          const char *name, struct efs_inode *out);
/* Fresh same-request parent attributes; caller authorizes before child adoption. */
/* K236: the last LOOKUP/GETATTR row of this thread was read while no mount held cache rights on the file. */
extern __thread int efs_client_row_uncached;
int efs_client_rpc_lookup_parent(efs_export_id_t export_id, efs_ino_t parent,
    const char *name, struct efs_inode *out, struct efs_inode *parent_out);
void efs_client_lookup_note(const struct efs_inode *row);

int efs_client_rpc_lookup_path(efs_export_id_t export_id, efs_ino_t start,
                               const char *path, uint32_t flags,
                               struct efs_msg_inode_lookup_path_reply *out);
int efs_client_rpc_create(efs_export_id_t export_id, efs_ino_t parent,
                          const char *name, uint32_t mode, uid_t uid, gid_t gid,
                          uint32_t flags, efs_ino_t *out_ino,
                          struct efs_inode *out);
int efs_client_rpc_symlink(efs_export_id_t export_id, efs_ino_t parent,
                           const char *name, const uint8_t *target,
                           uint32_t target_len, uid_t uid, gid_t gid,
                           struct efs_inode *out);
int efs_client_rpc_getattr(efs_export_id_t export_id, efs_ino_t ino,
                           struct efs_inode *out);
/* Read authority for DAC only; no content-epoch or victim-hint adoption. */
int efs_client_rpc_getattr_permissions(efs_export_id_t export_id, efs_ino_t ino,
                                     struct efs_inode *out);
int efs_client_rpc_readlink(efs_export_id_t export_id, efs_ino_t ino,
                            uint8_t *target, uint32_t *length);
/* Local-first getattr (open fd). RPC only on a table miss. */
int efs_client_stat_ino(efs_ino_t ino, struct efs_inode *out);
/* Open fd: local size, server nlink. A peer unlink is invisible in the
 * local row; copying the whole GETATTR row would replace an unflushed
 * size. RPC failure keeps the local ghost. */
int efs_client_data_view(efs_ino_t ino, struct efs_inode *out);
/* K263: GETATTR in two halves, around the caller's GETCHUNKS. */
struct efs_conn *efs_client_rpc_getattr_send(efs_ino_t ino, efs_node_id_t *nid);
int efs_client_rpc_getattr_recv(efs_ino_t ino, efs_node_id_t nid, struct efs_conn *conn,
                                struct efs_inode *out);
int efs_client_stat_open(efs_ino_t ino, struct efs_inode *out);
/* Path getattr: GETATTR RPC + adopt + overlay. Peer size/nlink growth. */
int efs_client_stat_refresh(efs_ino_t ino, struct efs_inode *out);
int efs_client_size_catch_up(efs_ino_t ino, uint64_t at, int *grew); /* K187 */
int efs_client_size_unpublished(efs_ino_t ino, struct efs_inode *row); /* K195 */
/* Local table only — no RPC. For parent-dir checks on a known nodeid. */
int efs_client_stat_local(efs_ino_t ino, struct efs_inode *out);
/* Adopt a LOOKUP/GETATTR reply and overlay this client's unflushed size. */
void efs_client_adopt_lookup(const struct efs_inode *rpc, struct efs_inode *out);
/* Readdir with the server's (src, name) resume cookie. */
int efs_client_rpc_readdir_cur(efs_export_id_t export_id, efs_ino_t parent,
                               struct efs_inode *ents, uint32_t *inout_count,
                               uint32_t *src_io, char *name_io,
                               uint32_t *done_out);
struct efs_msg_inode_writer_view_reply;
struct efs_msg_lane_writer_view_reply;
int efs_client_rpc_writer_admission_view(efs_export_id_t export_id, efs_ino_t ino,
                                          uint64_t generation, uint32_t ci,
                                          uint32_t chunk_size,
                                          struct efs_msg_lane_writer_view_reply *out);
int efs_client_rpc_lane_bootstrap(efs_export_id_t export_id, efs_ino_t ino,
                                   uint64_t generation, uint32_t ci, uint32_t chunk_size,
                                   struct efs_msg_lane_writer_view_reply *out);
int efs_client_publication_id(uint64_t sequence, struct efs_opid *);
/* Explicit pre-write session admission; never call to reinterpret old bytes. */
/* Retain identity/generation/body until known=1 or proven session revocation.
 * ACK may advance only below the oldest unresolved shared operation.
 * Requires explicit session establishment; probing has no admission effects. */
int efs_client_rpc_lease_edge(efs_ino_t,uint64_t,const struct efs_opid_req *,
    unsigned flags,uint64_t pending_token,int probe,uint64_t *known);
#if EFS_FAULTS
int efs_fault_delegation_hold(const char *phase, efs_ino_t ino);
void efs_fault_write_hold(efs_ino_t ino, uint32_t mib);
#endif

struct efs_delegation_view {
    uint64_t revision, grant;
    uint32_t published;
    int phase, owner, barrier, error, owner_fenced, barrier_fenced, has_quota_attrs, reclaimed;
};
int efs_client_delegation_view(efs_ino_t, uint64_t, const struct efs_opid *, struct efs_delegation_view *);
int efs_client_delegation_view_retry(efs_ino_t, uint64_t, const struct efs_opid *, struct efs_delegation_view *);
int efs_client_delegation_read_attrs(efs_ino_t, uint64_t, const struct efs_opid *, struct efs_inode *);
int efs_client_delegation_report_quota(efs_ino_t, uint64_t, const struct efs_opid *, uint64_t,
                                       const struct efs_inode *);
int efs_client_delegation_next(uint32_t, const struct efs_opid *, efs_ino_t *, uint64_t *, int *unparked);
/* K387: may this poll park on a conn to the member; 1 owes the give */
int efs_client_conn_park_take(efs_node_id_t nid);
void efs_client_conn_park_give(efs_node_id_t nid);
void efs_client_delegation_unpark(const struct efs_opid *);
int efs_client_delegation_apply(efs_ino_t, uint64_t, const struct efs_opid *, unsigned,
                                uint64_t expected, uint64_t detail);
int efs_client_rpc_publication_session(uint32_t shard,const struct efs_opid *);
/* Established-floor scheduling cache; never continuing mutation permission. */
int efs_client_session_admit(uint32_t shard,const struct efs_opid *);
/* Set around an admission its caller may give up (a signal): asked between tries, nonzero ends it with BUSY. */
extern __thread int (*efs_client_session_stop)(void);
/* Mount session lifecycle (K5). start: create this mount's session on its
 * owner shard; called at mount, and lazily before the first mutation of a
 * library user that never mounted. check: EFS_ERR_FENCED once fenced, else
 * starts the session if needed. forget: drop one cached shard admission
 * after an UNREGISTERED refusal. fence: latch the mount fenced. */
int efs_client_session_start(void);
int efs_client_session_check(void);
void efs_client_session_forget(uint32_t shard);
void efs_client_session_fence(int rc);
/* The standard retry pause (busy pace, ends at the rpc deadline) for retry loops outside inode_rpc.c. */
int efs_client_retry_pause(unsigned attempt);
int efs_client_session_fenced(void);
/* K398: `foreign` of the view's `members` answer as another cluster (a re-format): the session is fenced and every
 * call on the file system answers EIO, for good. */
void efs_client_cluster_replaced(uint32_t foreign, uint32_t members);
int efs_client_other_cluster(void);
/* D92: EFS_OK while this mount may use a cache right; asks the session's owner group when the
 * last proof is age_ms old or older. */
int efs_client_session_usable(uint64_t age_ms);
/* D31: revoke this mount's own session at clean unmount (inode_rpc.c). */
int efs_client_session_end(void);
/* K150: collect the receipt windows of every touched shard once idle; one thread, every pass. */
void efs_client_receipt_collector_start(void);
void efs_client_receipt_collector_stop(void);
/* Why the revoke last failed ("revoke rc=-6 phase=cleanup shard=12"), or "". */
const char *efs_client_session_end_reason(void);
/* ReadIndex of global owner: ACTIVE newer epoch proves completed revocation.
 * Missing owner/fencing state/transport failure never proves revocation. */
int efs_client_rpc_identity_revoked(const struct efs_opid *,int *);
/* Caller serializes this object and must retain it while active. A completed
 * object returns its stored verdict without retransmission; reset cannot drop
 * ambiguous ownership. The shared ACK slot bounds concurrent retained edges. */
struct efs_client_lease_request {
    struct efs_opid_req q;
    efs_ino_t ino;
    uint64_t generation, pending_token;
    unsigned flags;
    int slot, active, admitted, attempted, complete, result, revoked;
    int granted; /* D83: the create's open step gave this mount the file's cache rights */
};
/* Retained WAIT ownership primitive. Caller serializes and owns the object
 * across unknown outcomes; a transport callback must prove an exact terminal
 * receipt or completed revocation before setting known=1. */
struct efs_client_wait_request {
    struct efs_opid_req q;
    efs_export_id_t export_id;
    efs_ino_t ino;
    uint64_t generation,owner,start,end;
    uint32_t op;
    struct efs_lock_order order; /* K226: the order of the mount's lock requests (zero: none) */
    int slot,active,attempted,cancel_requested,complete,result;
};
typedef int (*efs_client_wait_submit_fn)(void *,const struct efs_client_wait_request *,
                                        int cancel,int *known);
int efs_client_wait_begin(struct efs_client_wait_request *,efs_export_id_t,
                           efs_ino_t,uint64_t,uint32_t,uint64_t,uint64_t,uint64_t);
int efs_client_wait_resume(struct efs_client_wait_request *,efs_client_wait_submit_fn,void *);
int efs_client_wait_cancel(struct efs_client_wait_request *,efs_client_wait_submit_fn,void *);
int efs_client_wait_reset(struct efs_client_wait_request *);
int efs_client_wait_submit_rpc(void *,const struct efs_client_wait_request *,int,int *);
/* K228: cancel a blocking WAIT at its member from another thread than the one blocked in its SUBMIT (a signal). */
int efs_client_wait_interrupt(const struct efs_client_wait_request *);
/* Retained namespace identity and immutable pending-CREATE body. Discovery
 * and result probes do not admit sessions or mutate namespace state. */
struct efs_client_create_request {
    struct efs_msg_create_retained wire;
    struct efs_inode inode;
    uint64_t generation;
    int slot,active,attempted,admitted,complete,result,revoked;
    int abandon; /* K372 (b): the abandon exchange has started; the identity is never submitted again */
    uint64_t dead_voters; /* K372: voters (bit n-1 = node n) that did not answer this identity's abandon; carried across attempts */
};
/* Wait until an identity ends or max_ms passes (admission retry pacing). */
void efs_client_opid_wait(unsigned max_ms);
void efs_client_busy_retry_note(void);
int efs_client_busy_retry_take(void);
uint64_t efs_client_opid_sig(void);
void efs_client_opid_notify(void);
void efs_client_opid_wait_changed(uint64_t sig,unsigned max_ms);
/* K171: one append's place among those asleep for an identity; zero it before its first sleep. */
struct efs_append_turn { struct efs_append_turn *next; uint64_t order; };
int efs_client_append_turn_wait(struct efs_append_turn *me, unsigned max_ms);
int efs_client_create_begin(struct efs_client_create_request *,efs_ino_t,
                             const char *,uint32_t,uid_t,gid_t);
int efs_client_create_resume(struct efs_client_create_request *,int probe_only);
int efs_client_create_reset(struct efs_client_create_request *);
int efs_client_create_cancel(struct efs_client_create_request *);
int efs_client_create_abandon(struct efs_client_create_request *,uint64_t end_ms);
void efs_client_create_drop(struct efs_client_create_request *);
int efs_client_create_stage_open_result(const struct efs_client_create_request *);
int efs_client_stage_is_open(efs_ino_t);
/* Local capacity refusal is nonblocking and leaves the request inactive:
 * callers must release their inode stripe before retrying admission. */
int efs_client_lease_begin(struct efs_client_lease_request *,efs_ino_t,
                           uint64_t,unsigned,uint64_t);
int efs_client_lease_resume(struct efs_client_lease_request *,int probe_only);
int efs_client_lease_reset(struct efs_client_lease_request *);

struct efs_put_ticket;
struct efs_meta_pub;
int efs_client_put_id(struct efs_opid *);
/* K13 mount ticket ledger (put_ticket_owner.c). Admit the immutable ticket
 * of one PUT body before any fragment is sent; it stays in the ledger,
 * "putting", until efs_client_put_release. landed=1: the object is in the
 * client tables and REPORT will carry it; landed=0: given up. */
extern __thread const struct efs_chunk_rec *efs_replay_source;
extern __thread uint64_t efs_put_snap_order; /* K122: see put_ticket_owner.c */
int efs_client_put_admit(efs_ino_t ino, uint32_t ci,
                         const efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                         const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                         uint32_t frag_len, uint32_t delta_off, uint32_t delta_len,
                         struct efs_put_ticket *out);
void efs_client_put_release(uint64_t seq, int landed);
int efs_client_put_stream_crowded(efs_ino_t ino, uint32_t ci);
extern void (*efs_client_put_retired)(void); /* K531: called after a settle retired a ticket */
/* K531: set round an upload whose failure leaves the chunk dirty for a flush: it keeps off the flush's places. */
extern __thread int efs_put_background;
/* K32: admissions group-commit per Raft group (one ADMIT_BATCH entry for
 * every ticket queued while the previous one is in flight). A cohort is a
 * set of concurrently running PUT jobs (one put_pool_run): the thread that
 * sends waits, at most EFS_PUT_ADMIT_LINGER_US, until every running member
 * of its own cohort has queued its ticket or finished without one. The
 * enter/leave calls bracket one job on its worker thread. The linger is a
 * bound, not a promise: a member that reaches admission after it (a
 * descheduled thread, a slow session admit) takes the single ADMIT, one
 * extra entry. Tests that count entries exactly set a longer linger. */
#ifndef EFS_PUT_ADMIT_LINGER_US
#define EFS_PUT_ADMIT_LINGER_US 1000u
#endif
struct efs_put_admit_cohort {
    unsigned running; /* entered, not yet queued or left (under the admit lock) */
};
/* Reuse a server-confirmed immutable FileID; does not authorize a PUT. */
void efs_client_put_fileid_note(efs_ino_t ino, uint64_t generation);
void efs_client_put_cohort_enter(struct efs_put_admit_cohort *);
void efs_client_put_cohort_leave(void);
/* No REPORT will carry this object again (confirmed or superseded). */
void efs_client_put_done(efs_ino_t ino, uint32_t ci, uint64_t object);
/* 1 while a client table still names the object (write.c). */
int efs_client_put_referenced(efs_ino_t ino, uint32_t ci, uint64_t object);
/* 1: exact owned ticket is freshly ADMITTED; 0: no longer reusable;
 * negative: authority unavailable, keep the body rather than abandon it. */
int efs_client_put_retry_admitted(efs_ino_t ino,uint32_t ci,uint64_t object,uint64_t seq);
int efs_client_put_verdict(efs_ino_t ino, uint32_t ci, uint64_t object, uint64_t seq);
int efs_client_put_reject_from(efs_ino_t ino, uint32_t ci, uint32_t *rejected); /* K625 */
int efs_client_put_published(efs_ino_t ino, uint32_t ci, uint64_t object, uint64_t seq);
int efs_client_put_held(efs_ino_t ino, uint32_t ci, uint64_t object);
/* One settle pass: retire PUBLISHED, abandon unreported tickets, in
 * per-stream sequence order. Background thread: kick after a REPORT. */
int efs_client_put_settle(void);
void efs_client_put_settle_kick(void);
int efs_client_put_stream_full(const struct efs_put_ticket *t);
void efs_client_put_settle_stop(void);
uint32_t efs_client_put_outstanding(void);
/* STATUS does not establish a session; state is not a PUT permit. */
int efs_client_rpc_put_ticket(const struct efs_put_ticket *,int probe_only,uint32_t *state);
int efs_client_rpc_put_ticket_reject(const struct efs_put_ticket *ticket);
int efs_client_rpc_put_ticket_settle(const struct efs_put_ticket *,uint32_t n,uint32_t *retired);
/* K32: ADMIT_BATCH (settle 0) or SETTLE_BATCH (settle 1) of 2..
 * EFS_PUT_TICKET_BATCH_MAX tickets on one Raft group; *mask bit i set when
 * ticket i is ADMITTED / retired. A clear bit says nothing about why. */
int efs_client_rpc_put_ticket_batch(const struct efs_put_ticket *,uint32_t n,int settle,
                                    uint32_t *mask);
int efs_client_rpc_publication(const struct efs_msg_publication *, int query_only, /* 0 submit, 1 status, 2 exact retirement */
                               struct efs_msg_publication_reply *);
int efs_client_rpc_lane_writer_view(efs_ino_t ino, uint64_t generation,
                                     uint32_t ci, uint32_t chunk_size,
                                     struct efs_msg_lane_writer_view_reply *out);
int efs_client_rpc_writer_view(efs_ino_t ino, uint64_t generation, uint32_t ci,
                                struct efs_msg_inode_writer_view_reply *out);
struct efs_chunk_rec;
int efs_client_rpc_getchunks(efs_export_id_t export_id, efs_ino_t ino,
                             uint32_t start, struct efs_chunk_rec *recs,
                             uint32_t *inout_count);
int efs_client_rpc_getchunks_fileid(efs_export_id_t export_id, efs_ino_t ino,
                                    uint64_t generation, uint32_t start,
                                    struct efs_chunk_rec *recs,
                                    uint32_t *inout_count,
                                    uint64_t *resolved_generation);
/* Returns EFS_OK only if every GETCHUNKS in the range succeeded; on an
 * error the local table may be PARTIAL for the range. */
int efs_client_pull_chunks_range(efs_ino_t ino, uint32_t start_ci,
                                 uint32_t end_ci);
/* Same, plus bit (ci - start_ci) in `absent` for every chunk the host
 * has no row for (caller zeroes (end - start + 7) / 8 bytes). */
int efs_client_pull_chunks_range_absent(efs_ino_t ino, uint32_t start_ci,
                                        uint32_t end_ci, uint8_t *absent);
/* K126: `victim` is what the caller observed of the inode the request would
 * destroy (NULL or zeros = none seen); the server refuses with EFS_ERR_STALE
 * when it moved. */
int efs_client_rpc_unlink(efs_export_id_t export_id, efs_ino_t parent,
                          const char *name, int is_dir,
                          const struct efs_victim *victim);
int efs_client_rpc_rename_at(efs_export_id_t export_id, efs_ino_t old_parent,
                             const char *old_name, efs_ino_t new_parent,
                             const char *new_name,
                             const struct efs_victim *victim,
                             struct efs_inode *out);
/* K126: the victim tuple of (parent, name) without a round trip when this
 * client knows it (regular != 0: its revision must be known too). */
int efs_client_victim_known(efs_ino_t ino, int regular, struct efs_victim *v);
/* Same from the server (one LOOKUP); zeros when the name is absent. */
int efs_client_victim_lookup(efs_ino_t parent, const char *name,
                             struct efs_victim *v);
int efs_client_rpc_setattr(efs_export_id_t export_id, efs_ino_t ino,
                           uint32_t mask, uint32_t mode, uid_t uid, gid_t gid,
                           uint64_t size, uint64_t mtime, uint32_t mtime_nsec,
                           uint64_t atime, uint32_t atime_nsec,
                           const uint64_t *expect, /* SIZE: revision, epoch, size */
                           struct efs_inode *out);
/* op is EFS_XATTR_GET/SET/REMOVE/LIST. out_len is the buffer size in and
 * the byte count out. SET/REMOVE may pass out NULL. */
int efs_client_rpc_xattr(efs_export_id_t export_id, efs_ino_t ino, uint8_t op,
                         uint32_t flags, const void *name, uint16_t nlen,
                         const void *val, uint32_t vlen, void *out,
                         uint32_t *out_len);
int efs_client_rpc_link(efs_export_id_t export_id, efs_ino_t src_ino,
                        efs_ino_t new_parent, const char *new_name,
                        struct efs_inode *out);
/* Cross-client O_APPEND reservation. end = reserved+len (reply size);
 * start is reply atime when the host stamped this reservation. */
int efs_client_append_try_begin(struct efs_opid_req *);
void efs_client_append_end(int slot);
/* K15/W64: abandon identity q (same len) whose reserve outcome stayed
 * unknown. *retired = 1 when an OPEN reservation was retired as a hole. */
int efs_client_rpc_append_abandon(efs_export_id_t export_id, efs_ino_t ino,
                                  uint64_t len, const struct efs_opid_req *q,
                                  int *retired);
/* K155: the sessions with OPEN append rows on ino (read-only). */
int efs_client_rpc_append_holders(efs_export_id_t export_id, efs_ino_t ino,
                                  struct efs_msg_append_holders_reply *out);
/* K137 fence of a refused reserve: *retired = 2 = an applied copy was kept
 * (replay the identity), 1 = it was retired as a hole. */
int efs_client_rpc_append_fence(efs_export_id_t export_id, efs_ino_t ino,
                                uint64_t len, const struct efs_opid_req *q,
                                int *retired);
int efs_client_rpc_append_probe(efs_export_id_t export_id, efs_ino_t ino,
                               uint64_t len, const struct efs_opid_req *q);
int efs_client_rpc_append_reserve(efs_export_id_t export_id, efs_ino_t ino,
                                  uint64_t len, const struct efs_opid_req *q,
                                  uint64_t *new_size_out, uint64_t *start_out,
                                  uint64_t *epoch_out);
int efs_client_rpc_hold(efs_export_id_t export_id, efs_ino_t ino, int open,
                        uint64_t owner);
int efs_client_rpc_flock(efs_export_id_t export_id, efs_ino_t ino, uint32_t op,
                         uint64_t owner);
/* Byte-range fcntl (EFS_FLOCK_FCNTL). start/end are half-open. reply_out
 * is filled for GETLK (nlink=type, size=start, ctime=end). */
int efs_client_rpc_flock_range(efs_export_id_t export_id, efs_ino_t ino,
                               uint32_t op, uint64_t owner, uint64_t start,
                               uint64_t end, struct efs_msg_inode_reply *reply_out);
/* The same, carrying the mount's order of lock requests (K226); NULL = none. */
int efs_client_rpc_flock_ordered(efs_export_id_t export_id, efs_ino_t ino,
                                 uint32_t op, uint64_t owner, uint64_t start,
                                 uint64_t end, const struct efs_lock_order *order,
                                 struct efs_msg_inode_reply *reply_out);
/* Report dirty metadata (chunk mappings + inode size/mtime) as ONE batch
 * to a voter of ALL groups (a "dual-host"). A batch's recs span inode
 * groups and lane groups, and only a node voting in every group can apply
 * the whole batch locally. sync=1 is the fsync durability barrier. */
struct efs_chunk_rec;
struct efs_ino_size_rec;
/* W17.1: monotonic ms. 0 clears. rpc_send_recv_dual stops before the
 * next attempt once this passes. One in-flight recv still finishes. */
void efs_client_rpc_set_deadline_ms(uint64_t mono_ms);
uint64_t efs_client_rpc_deadline_ms(void);
int efs_client_rpc_past_deadline(void);
/* NULL, or called when the noted leader of a metadata group changes, from the
 * thread that read the reply: it must not block. */
extern void (*efs_client_leader_moved)(void);
/* K191: nonzero when the thread's deadline leaves less than one answer time
 * (never without a deadline). A request that changes the cluster is then not
 * sent: its answer would be cut, and what it did could not be told from
 * nothing. *left_ms is the time left. */
#define EFS_RPC_ANSWER_MS 1000u
int efs_client_rpc_too_late(uint64_t *left_ms);
int efs_client_rpc_report_dirty_raft(efs_export_id_t export_id,
                                     const struct efs_chunk_rec *recs,
                                     uint32_t count,
                                     const struct efs_ino_size_rec *irecs,
                                     uint32_t ino_count, int sync);
/* As above, with the REPORT's publication id (W77; NULL: none). A REPORT
 * carrying an atomic unit must name one. */
int efs_client_rpc_report_dirty_pub(efs_export_id_t export_id,
                                    const struct efs_chunk_rec *recs,
                                    uint32_t count,
                                    const struct efs_ino_size_rec *irecs,
                                    uint32_t ino_count, int sync,
                                    const struct efs_report_pubid *pubid);
/* W155: bounded same-identity resolution of a sync REPORT whose outcome is
 * not known (reply lost, or the budget ran out after a send). sent: the
 * nodes the REPORT reached (bit nid-1). EFS_OK when a receipt or a re-send
 * proves it applied; a definite verdict (e.g. STALE) as answered;
 * EFS_ERR_IO when the outcome is still unknown after 8000 ms (rpc_resolve_ms). */
/* Only a synchronous one-file REPORT whose final receipt is unknown fills
 * this thread-local observation. A FLUSH caller clears it before draining. */
struct efs_unknown_report {
    efs_ino_t ino;
    uint64_t generation, grant;
    struct efs_opid session;
    struct efs_report_pubid publication;
    uint64_t object, put_sequence;
    uint32_t ci;
    uint64_t cache_seq; /* exact shared whole-object snapshot of an unknown synchronous write */
};
int efs_client_shared_snapshot_matches(const struct efs_unknown_report *);
extern __thread const struct efs_unknown_report *efs_reclaimed_report;
int efs_client_put_rejected(const struct efs_unknown_report *report);
extern __thread struct efs_unknown_report efs_last_unknown_report;
extern __thread int efs_capture_shared_report;
uint64_t efs_client_last_report_sequence(void);
int efs_client_rpc_report_resolve(efs_export_id_t export_id,
                                  const struct efs_chunk_rec *recs, uint32_t count,
                                  const struct efs_ino_size_rec *irecs,
                                  uint32_t ino_count, int sync,
                                  const struct efs_report_pubid *pubid, uint64_t sent,
                                  int rc, efs_ino_t ino);
/* Existing receipt-resolution allowance, shared by one sync publication. */
uint64_t efs_client_rpc_resolve_budget_ms(void);
/* Nodes the calling thread's last metadata RPC was sent to (bit nid-1). */
uint64_t efs_client_rpc_last_sent(void);
void efs_client_rpc_last_answer(uint32_t *nid, uint32_t *status);
/* Prepared append owns enough bodies/metadata for every possible alignment.
 * Allocation and enter may refuse; commit after a granted reservation cannot.
 * enter waits for the file's publication slot behind those queued for it
 * (K171; EFS_ERR_BUSY: gave up) and returns AGAIN, holding nothing, when the
 * file's units or cached bytes must be published first. The caller may hold an
 * append stripe. Leave before any publication wait/retry. Only commit
 * transfers bytes. */
struct efs_append_stage;
int efs_client_append_stage_alloc(efs_ino_t ino, size_t size, struct efs_append_stage **out);
int efs_client_append_stage_enter(struct efs_append_stage *stage);
void efs_client_append_stage_leave(struct efs_append_stage *stage);
void efs_client_append_stage_commit(struct efs_append_stage *stage, uint64_t offset, const void *bytes);
void efs_client_append_stage_free(struct efs_append_stage *stage);

/* W77 · atomic publication units (write.c). A write request touching two
 * or more chunks is one unit: begin links its chunks with every unpublished
 * unit they overlap and holds it open until end. A REPORT publishes a unit
 * whole, only when no write holds it and each chunk's newest image has
 * landed; a sync REPORT waits for that. EFS_ERR_AGAIN from begin: the
 * merged unit would exceed EFS_PUB_UNIT_MAX, so publish the file first.
 *
 * EFS_ERR_BUSY from begin: a sync REPORT in a wait scope is waiting for this
 * file's units, and this write would keep one from becoming whole. The caller
 * gives back what it holds (buffer and report credits), calls
 * efs_client_unit_gate_wait and starts again (K171).
 *
 * The writer node is the caller's: zeroed or ended before begin, and passed to
 * end after an EFS_OK begin, on the same thread, inside the same wait scope. */
struct efs_unit_writer {
    struct efs_unit_writer *next;
    efs_ino_t ino;
    uint64_t seq; /* order of registration */
    struct efs_progress *rec; /* NULL: the writer has no wait scope */
    struct efs_watch watch;   /* set while a REPORT follows this writer */
};
int efs_client_unit_begin(efs_ino_t ino, uint64_t offset, uint64_t len,
                          struct efs_unit_writer *writer);
void efs_client_unit_end(efs_ino_t ino, uint64_t offset, uint64_t len,
                         struct efs_unit_writer *writer);
/* Wait for the writes now registered on ino, following them (K171). A write
 * begun later is not waited for. EFS_ERR_BUSY: gave up. */
int efs_client_unit_wait_writers(efs_ino_t ino);
/* Wait until begin would accept this write, following the REPORTs it waits
 * for. w is zeroed before the first call; one write keeps it across its
 * retries. From its first wait only the gates raised by then hold it, in begin
 * too. EFS_ERR_BUSY: gave up. */
int efs_client_unit_gate_wait(efs_ino_t ino, uint64_t offset, uint64_t len,
                              struct efs_wait *w);
/* The write is over, waited or not: on its thread, after its last pass. */
void efs_client_unit_gate_end(struct efs_wait *w);
/* Phase 2b: snapshot the dirty set and report it to the primary (the flush
 * mechanism that replaces the blob flush). sync=1 = fsync barrier. */
int efs_client_report_dirty(int sync);
int efs_client_report_dirty_ino(efs_ino_t only_ino, int sync);
extern __thread void (*efs_client_recall_progress)(efs_ino_t);
struct efs_drain_wait { int started; uint64_t last_ms, min_files, min_data, files; };
int efs_client_drain_wait(struct efs_drain_wait *st, uint64_t data_left, int failed, uint64_t budget_ms,
                          uint64_t retry_ms);
uint64_t efs_client_shutdown_unstored(void);
int efs_client_shutdown_meta_unstored(void);
int efs_client_report_pressure_ino(efs_ino_t ino);
/* Read-miss resolution: a chunk row missing from the local table inside
 * the file size is a HOLE only if the owner says so. Pulls the mappings
 * for [ci0, ci1) and returns EFS_OK when the range is now authoritative
 * (whatever is still missing is a real hole); any error means the caller
 * must NOT zero-fill (return the error instead — I9, never substitute
 * absent for unavailable). A successful pull covering the same range is
 * reused for 1 s so repeated hole reads cost one GETCHUNKS, not one per
 * read. */
int efs_client_pull_layout_miss(efs_ino_t ino, uint32_t ci0, uint32_t ci1);

void efs_client_ensure_dir_locks(void);
void efs_client_lock_dir(efs_ino_t parent);
void efs_client_unlock_dir(efs_ino_t parent);
void efs_client_lock_dirs2(efs_ino_t a, efs_ino_t b);
void efs_client_unlock_dirs2(efs_ino_t a, efs_ino_t b);
void efs_client_lock_all_dirs(void);
void efs_client_unlock_all_dirs(void);
/* Table lock + every dir stripe: realloc / export-wide snapshot. */
void efs_client_table_lock(void);
int efs_client_set_chunk(struct efs_export *ex, efs_ino_t ino,
                         uint32_t chunk_index,
                         const efs_node_id_t fragment_nodes[EFS_NUM_FRAGMENTS],
                         const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE]);
void efs_client_table_unlock(void);

extern struct efs_client g_client;

static inline uint32_t efs_client_chunk_size(void)
{
    uint32_t cs = g_client.export.chunk_size;
    return efs_chunk_size_valid(cs) ? cs : EFS_DEFAULT_CHUNK_SIZE;
}
static inline uint32_t efs_client_frag_size(void)
{
    return efs_frag_size(efs_client_chunk_size());
}
static inline void efs_client_frag_ptrs(uint8_t *buf, uint32_t frag_len,
                                        uint8_t *frags[EFS_NUM_FRAGMENTS])
{
    for (int i=0; i<EFS_NUM_FRAGMENTS; i++)
        frags[i]=buf+(size_t)i*frag_len;
}


/* Resolve a path to an inode number. Returns 0 on success. */
int efs_client_lookup(const char *path, struct efs_inode *out);

/* Set atime and mtime in one SETATTR RPC. */
int efs_client_utimens_both(efs_ino_t ino, uint64_t mtime, uint32_t mtime_nsec,
                            uint64_t atime, uint32_t atime_nsec);

/* Per-mount flock/open-hold token (the server allocates inode numbers). */
void efs_client_setup_mount_token(void);

/* Record a local metadata mutation. With meta_batch==0 this replicates
 * immediately (test / C-API behaviour). With meta_batch!=0 it coalesces
 * until meta_batch_ops changes accumulate (or force!=0). */
int efs_client_note_meta_change(int force);
/* Wake the background reporter; do not wait. Close-time size publish
 * used to block every FUSE flush on REPORT_CHUNKS (unlink-storm create
 * ran at ~4 files/s). posix2 still sees the report: B starts only after
 * A's SSH step returns, which is far longer than one async REPORT. */
void efs_client_stop_meta_flush(void);

/* Decoded-chunk cache for sub-chunk reads and RMW. */
int efs_rdcache_get(efs_ino_t ino, uint32_t ci, uint8_t *dst, uint32_t len);
/* Copy [off, off+len) from a cached chunk. 0 = hit. Avoids a 128 KiB malloc
 * on the 4k random-read path. */
int efs_rdcache_copy(efs_ino_t ino, uint32_t ci, uint32_t off,
                     uint8_t *dst, uint32_t len);
/* Ownership transfer of a pool buffer (1 = taken). */
int efs_rdcache_put_owned(efs_ino_t ino, uint32_t ci, uint8_t *buf,
                          uint32_t len);
void efs_rdcache_invalidate(efs_ino_t ino, uint32_t ci);
/* D25: the last inode content epoch a server reply showed for ino (0 when
 * unknown). A leaf lock only; safe under any other client lock. */
void efs_client_epoch_note(efs_ino_t ino, uint64_t epoch);
/* K185: the newest epoch noted for ino while it was cached or open (0: none
 * above 0); EFS_ERR_NOMEM once one could not be stored. Leaf lock only. */
int efs_client_epoch_seen(efs_ino_t ino, uint64_t *epoch);
/* K185: drop the seen epochs of inodes no longer cached or open (staging evictor). */
void efs_client_epoch_sweep(void);
/* K201: the published size and the lowest given-up byte past it, per file (ops.c). */
void efs_client_published_note(efs_ino_t ino, uint64_t epoch, uint64_t size);
void efs_client_published_round(void);
void efs_client_published_raise(efs_ino_t ino, uint64_t size);
void efs_client_published_cut(efs_ino_t ino, uint64_t size);
int efs_client_lost_note(efs_ino_t ino, uint64_t at, uint64_t end);
uint64_t efs_client_lost_byte(efs_ino_t ino);
void efs_wb_loss_cleared(efs_ino_t ino);
/* K459: ends the lost byte `lost` of ino unless a lower one was noted since; 1 cleared. */
int efs_client_lost_clear_if(efs_ino_t ino, uint64_t lost);
/* 0 while no lost byte has ever been noted by this client: then no file needs asking. */
int efs_client_any_lost(void);
/* K459: the file now ends at or below `size`: the kernel's view is to be cut there. Set by efs-fuse; NULL without a
 * kernel. Nonzero: not queued, and the lost byte stays. */
extern int (*efs_client_size_cut_hook)(efs_ino_t ino, uint64_t size);
void efs_wb_error_forget(efs_ino_t ino); /* K403: the file is deleted */
uint64_t efs_client_published(efs_ino_t ino, uint64_t *lost);
/* This client's own unreported PUT is the staging entry for (ino, ci). */
int efs_client_putid_owns(efs_ino_t ino, uint32_t ci, uint64_t gen);
/* W154: EFS_CHUNK_REC_F_MISSING bits for a PUT object two of three nodes
 * acknowledged (0 for a full stripe); drop once a REPORT or publication
 * carrying it succeeded. pending counts objects not yet published. */
uint32_t efs_client_degraded_flags(efs_ino_t ino, uint32_t ci, uint64_t gen);
void efs_client_degraded_drop(efs_ino_t ino, uint32_t ci, uint64_t gen);
uint64_t efs_client_degraded_pending(void);
uint64_t efs_client_epoch_get(efs_ino_t ino);

/* Dirty assembled chunks: combine partial writes and PUT on flush/evict. */
int efs_dcache_has(efs_ino_t ino, uint32_t ci);
int efs_dcache_get(efs_ino_t ino, uint32_t ci, uint8_t *dst, uint32_t len);
int efs_dcache_copy(efs_ino_t ino, uint32_t ci, uint32_t off,
                    uint8_t *dst, uint32_t len);
/* Same, but only unpublished dirty ranges (not have_base=1). Unlink-open
 * ghosts and size-0 stubs use this so a published cached chunk cannot
 * outrun inode.size under FOPEN_DIRECT_IO. */
/* K473: efs_dcache_copy's test without the copy: 0 it would serve; -1, and *mark = put_win_mark() at the miss. */
int efs_dcache_probe_mark(efs_ino_t ino, uint32_t ci, uint32_t off,
                          uint32_t len, uint64_t *mark);
int efs_dcache_copy_unpub(efs_ino_t ino, uint32_t ci, uint32_t off,
                          uint8_t *dst, uint32_t len);
/* have_base image with no generation check. Only for an inode row that
 * is already gone (unlink-open): a span leaves base gen 0, so
 * efs_dcache_copy refuses the image, and the bytes live only here. */
int efs_dcache_copy_kept(efs_ino_t ino, uint32_t ci, uint32_t off,
                         uint8_t *dst, uint32_t len);
/* Fill buf with the published chunk (fragment GET). Does not consult
 * inode.size. Unpublished → zeros + EFS_OK. */
int efs_client_fetch_published_chunk(efs_ino_t ino, uint32_t ci,
                                     uint8_t *buf, uint32_t len);
int efs_client_fetch_published_chunk_obs(efs_ino_t ino, uint32_t ci,
                                         uint8_t *buf, uint32_t len,
                                         struct efs_chunk_entry *obs,
                                         int *have_obs);
/* K38: paint span d from its own object onto buf (STALE replay of a span
 * whose dcache body is gone). EFS_ERR_NET: a fragment was unreachable. */
int efs_client_overlay_span(efs_ino_t ino, uint32_t ci, uint8_t *buf,
                            uint32_t len, const struct efs_chunk_delta *d);
/* Overlay dirty dcache bytes onto a fetched/zero chunk (have_base=0 ranges). 1 = a byte of buf was replaced. */
int efs_dcache_overlay(efs_ino_t ino, uint32_t ci, uint8_t *dst, uint32_t len);
/* K217: moves whenever cached bytes are discarded; read it before an overlay whose image will be cached. */
uint64_t efs_dcache_discards(void);
int efs_dcache_flush_all(void);
int efs_dcache_drain_pending(void);
int efs_dcache_flush_pressure_ino(efs_ino_t ino);
uint64_t efs_dcache_puts_done(void); /* snapshots whose PUT succeeded, process-wide */
int efs_dcache_flush_ino(efs_ino_t ino);
/* K490: a truncate's flush steps past a chunk whose old data cannot be read (scope), and after the cut drops the
 * unflushed bytes of it at and past `size`. */
void efs_dcache_truncate_scope(int on);
void efs_dcache_truncate_unread(efs_ino_t ino, uint64_t size);
void efs_dcache_reclaim_stop(void);
/* Drop a cached chunk only if it is not dirty (peer layout change). */
void efs_dcache_drop_if_clean(efs_ino_t ino, uint32_t ci);
/* K236: a shared-mode write() in progress, and the discard of what a failed one staged (write.c). */
int efs_dcache_shared_write_begin(efs_ino_t ino);
void efs_dcache_shared_write_end(int cell);
void efs_dcache_take_back(efs_ino_t ino, uint32_t first, uint32_t end);
int efs_dcache_taken_back_pending(efs_ino_t ino, uint32_t first, uint32_t end);
/* Patch a cached chunk, loading it (rdcache / servers / zeros) on miss.
 * 0 = cached (size updated if the write grew the file), -1 = cannot cache.
 * -EAGAIN = acceptance gate expired before any byte was accepted. -ENOMEM = no memory for the first chunk's record,
 * nothing changed; a positive count = no memory for a later chunk's, that many bytes are stored. */
int efs_dcache_try_patch(efs_ino_t ino, uint64_t offset, uint32_t len,
                         const uint8_t *src);
/* Staged D25 binding: only a clean existing body may acquire a FileID/epoch.
 * BUSY requires legacy bytes to drain first; no FUSE caller is enabled yet. */
int efs_dcache_bind_writer(efs_ino_t ino, uint64_t generation, uint32_t ci,
                           const struct efs_msg_inode_writer_view_reply *view);
struct efs_writer_plan;
int efs_dcache_write_lane(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *view,
    uint32_t off, const uint8_t *src, uint32_t len);
int efs_dcache_snapshot_lane(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *view,
    const struct efs_msg_inode_getchunks_reply *base,
    struct efs_writer_plan *plan, uint8_t *body, uint32_t len);
/* Staged immutable typed publication lifecycle; no legacy fallback. */
int efs_dcache_snapshot_publication(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_msg_lane_writer_view_reply *view,
    const struct efs_msg_inode_getchunks_reply *base,
    struct efs_writer_plan *plan, uint8_t *body, uint32_t len);
int efs_dcache_begin_publication(efs_ino_t ino, uint64_t generation, uint32_t ci,
    const struct efs_writer_plan *plan, uint64_t object);
int efs_dcache_finish_publication(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, int verdict, const struct efs_chunk_rec *put);
int efs_dcache_publication_report(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, struct efs_chunk_rec *out);
int efs_dcache_publication_request(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, uint64_t size, struct efs_msg_publication *);
/* Bind exact admitted pre-PUT manifest before first publication send. A
 * changed ticket or stripping ticket ownership cannot reuse a bound token. */
int efs_dcache_publication_request_ticketed(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, uint64_t size,
    const struct efs_put_ticket *, struct efs_msg_publication *);
int efs_dcache_publication_result(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, const struct efs_msg_publication_reply *);
int efs_dcache_complete_publication(efs_ino_t ino, uint64_t generation, uint32_t ci,
    uint64_t object, uint64_t sequence, int verdict);
/* Whole 128 KiB chunk. `chunk` is efs_buf_alloc'd; stolen on success.
 * -EAGAIN = acceptance gate expired; caller still owns the entire buffer. */
int efs_dcache_store_full_owned(efs_ino_t ino, uint32_t ci, uint8_t *chunk,
                                uint32_t cs);
/* Clear a dcache present_extra count before the chunk enters the table. */
void efs_dcache_yield_extra(efs_ino_t ino, uint32_t ci);
/* If dirty assembled chunks exceed the cap, PUT them now. */
void efs_dcache_init(void);
void efs_dcache_maybe_reclaim(void);

/* Enable coalesced metadata replication for the FUSE client. */
void efs_client_enable_meta_batch(uint32_t every_n_ops);

/* Fetch a fragment from a node. data must hold at least expected_frag_len bytes.
 * Returns 0 on success. */
int efs_client_get_fragment(efs_node_id_t node_id, efs_ino_t ino, uint32_t chunk_index,
                            uint32_t fragment_index, uint32_t expected_frag_len,
                            uint8_t *data, uint32_t *data_len,
                            uint8_t checksum[EFS_SUM_SIZE],
                            uint64_t chunk_generation);

/* Store a fragment on a node. Returns 0 on success. */
/* Read bytes from a file. Returns 0 on success. */
/* K559: set by the FUSE read handler on its thread; nonzero (a pending SIGKILL) ends a wait for unreached fragments. */
extern __thread int (*efs_client_read_killed)(void);
/* K684: when the read() in hand began (0: none): its 30 s wait counts from there. Cleared once an extent is read. */
extern __thread uint64_t efs_client_read_began;
int efs_client_rpc_ended_by_time(void); /* the thread's last RPC ended by time */
int efs_client_read(efs_ino_t ino, uint64_t offset, size_t size, char *buf, size_t *out_len);
int efs_client_read_open(efs_ino_t ino, uint64_t offset, size_t size, char *buf, size_t *out_len);
/* K401: where the sequential readers of one open file stand. Zero but for mu. */
#define EFS_READ_SEQ_CURSORS 8 /* streams in turn that keep their read-ahead */
struct efs_read_seq {
    pthread_mutex_t mu;
    efs_ino_t ino;
    uint64_t tick;
    struct {
        uint64_t end, used; /* used 0: free */
        uint64_t gap; /* from the nearest cursor end below the read that made it: a stride's distance */
        uint32_t last, seen; /* last request's size; reads that met the gap */
        int confirmed;
    } c[EFS_READ_SEQ_CURSORS];
};
/* Begin a request on an open file's cursors; NULL ends it, and serves callers with no open file. */
void efs_read_seq_request(struct efs_read_seq *q);
/* Zero-copy read: pinned rdcache images for a chunk-aligned range. */
struct efs_read_ref {
    const uint8_t *data;
    uint32_t len;
    void *pin;
};
int efs_client_read_refs(efs_ino_t ino, uint64_t offset, size_t size,
                         struct efs_read_ref *refs, int max_refs);
void *efs_rdcache_pin(efs_ino_t ino, uint32_t ci, uint32_t len,
                      const uint8_t **data);
void efs_rdcache_unpin(void *handle);
void efs_client_read_pools_stop(void);

/* Write bytes to a file and replicate metadata. Returns 0 on success. */
/* D27 open-description error cursor; registry is retained while unresolved. */
struct efs_wb_description;
struct efs_wb_description *efs_wb_description_open(efs_ino_t ino);
void efs_wb_description_close(struct efs_wb_description *d);
int efs_wb_description_sync(struct efs_wb_description *d, int recovered_here);
int efs_wb_inode_stalled(efs_ino_t ino);
uint64_t efs_dcache_pending_records(const char *discard_cause);
void efs_dcache_discard_dirty(const char *cause);

int efs_client_write(efs_ino_t ino, uint64_t offset, size_t size, const char *buf);

/* Write bytes without replicating metadata. The caller must replicate later
   (e.g. on FUSE release). */
int efs_client_write_no_replicate(efs_ino_t ino, uint64_t offset, size_t size, const char *buf);

/* Create a file or directory. Returns the inode number or 0 on error.
 * flags: EFS_CREATE_F_HOLD to increment the server open-hold in the
 * same CREATE RPC (FUSE create+open). */
efs_ino_t efs_client_create(efs_ino_t parent, const char *name, uint32_t mode,
                            uid_t uid, gid_t gid);
efs_ino_t efs_client_create_ex(efs_ino_t parent, const char *name, uint32_t mode,
                               uid_t uid, gid_t gid, uint32_t flags);

/* Request-local result: returns EFS_ERR_* directly, clears *ino on failure.
 * Concurrent mutations cannot overwrite the caller's error. */
int efs_client_create_result(efs_ino_t parent, const char *name, uint32_t mode,
                              uid_t uid, gid_t gid, uint32_t flags, efs_ino_t *ino);
/* Optional request-local committed CREATE reply, cleared on failure.
 * It is valid for this mutation's reply, never a cache for subsequent stat. */
int efs_client_create_result_inode(efs_ino_t parent, const char *name, uint32_t mode,
                                   uid_t uid, gid_t gid, uint32_t flags,
                                   efs_ino_t *ino, struct efs_inode *created);

int efs_client_symlink_result(efs_ino_t parent, const char *name,
                               const uint8_t *target, uint32_t target_len,
                               uid_t uid, gid_t gid, efs_ino_t *ino);

/* Remove a file or directory. */
int efs_client_unlink(efs_ino_t parent, const char *name, bool is_dir);

/* Add a hard link to an existing inode under new_parent/new_name. */
int efs_client_link(efs_ino_t src_ino, efs_ino_t new_parent, const char *new_name);

/* Set mode bits. */
int efs_client_chmod(efs_ino_t ino, uint32_t mode);

/* Set owner/group. */
int efs_client_chown(efs_ino_t ino, uid_t uid, gid_t gid);

/* Set modification time (seconds; nsec cleared). */
/* Set modification time with nanoseconds (for utimensat / rsync). */
int efs_client_utimens(efs_ino_t ino, uint64_t mtime, uint32_t mtime_nsec);

/* Set access time (seconds; never bumped on read). */
int efs_client_set_atime(efs_ino_t ino, uint64_t atime, uint32_t atime_nsec);

/* Truncate or extend a file to the given size. */
int efs_client_truncate(efs_ino_t ino, uint64_t size);
int efs_client_extend(efs_ino_t ino, uint64_t size);

/* Rename/move an inode to a new parent and name. */
int efs_client_rename_at(efs_ino_t ino, efs_ino_t old_parent, const char *old_name,
                         efs_ino_t new_parent, const char *new_name);

/* Initialize node cache from the list of nodes. */
void efs_client_init_nodes(struct efs_client *c, const char *node_list[EFS_MAX_NODES],
                           uint32_t node_count);

/* Discover the full cluster membership by asking one server. Returns 0 on success. */
int efs_client_discover_nodes(struct efs_client *c, const char *host, uint16_t port);
/* K33 live client view (efs/member_view.h). view_mount reads the committed
 * record from a member before the mount serves, checks the node table
 * against it and adds members the table lacks (fail: refuse the mount);
 * view_start runs the refresh thread in the serving process; view_stop ends
 * it. view_revision is the installed revision (0 none). */
int efs_client_view_mount(void);
int efs_client_view_start(void);
void efs_client_view_stop(void);
uint32_t efs_client_view_revision(void);
void efs_client_view_counters(uint64_t *installs, uint64_t *refusals);

/* Borrow a live conn for node_id (1-based). Blocks until a pool slot is
 * free. Caller must efs_client_conn_release(node_id, conn) or _drop(...). */
struct efs_conn *efs_client_conn_get(efs_node_id_t node_id);
/* node_noaccept: the member takes no new conn. SILENT (K106): a dial or exchange stayed unanswered while the member
 * answered elsewhere. FULL (K387): it closed or reset a dial before a reply byte, as a member at its connection cap
 * does; never a down mark, never a count. An answered hello ends both; refused or silent ends FULL. */
#define NOACCEPT_SILENT 1
#define NOACCEPT_FULL 2

/* Return a healthy connection to the pool. */
void efs_client_conn_release(efs_node_id_t node_id, struct efs_conn *conn);
/* Before a replay-safe reply wait on a TCP conn: returns when the reply is
 * readable, the thread's deadline is out, or the conn was cut (K106 a). */
void efs_client_conn_await_reply(efs_node_id_t node_id, struct efs_conn *conn);
/* 1 when a wait verdict shut this busy conn down (ask before efs_client_conn_drop). */
int efs_client_conn_was_cut(efs_node_id_t node_id, struct efs_conn *conn);

/* Close a broken connection and free its pool slot. Also closes other
 * idle pooled conns to the same node (they are often stale after an
 * efsd restart). */
void efs_client_conn_drop(efs_node_id_t node_id, struct efs_conn *conn);
void efs_client_conn_drop_one(efs_node_id_t node_id, struct efs_conn *conn);

/* Close all idle pooled sockets to node_id so the next checkout reconnects.
 * In-flight (busy) sockets are left alone until their owners drop/release. */
void efs_client_conn_invalidate_node(efs_node_id_t node_id);

/* Track peer liveness for the down-mark (connect / I/O success or failure). */
void efs_client_node_note_ok(efs_node_id_t node_id);
void efs_client_node_note_fail(efs_node_id_t node_id);
/* K106: a reply arrived, whatever its verdict (BUSY, quota): proof of life that clears no down mark. */
void efs_client_node_note_reply(efs_node_id_t node_id);
/* K550: the connect mark. A probe's connect ran out its bound and no reply came for the admission time. Not the down
 * mark: metadata asks another member, a PUT gives the member up only after that time without its own reply. Reading
 * it starts a probe, so it ends at the first probe or call answered. */
int efs_client_node_noconn(efs_node_id_t node_id);
int efs_client_node_avoid(efs_node_id_t node_id); /* down, or marked: for a metadata target */
/* A PUT's own wait on member i (acks in hand, pending[] still asked): 1 = give it up, never a second one. */
int efs_client_put_give_up(const efs_node_id_t *nodes, const int *pending, int n, int i, int acks, uint64_t waited_ms);
void efs_client_conn_await_commit(efs_node_id_t node_id, struct efs_conn *conn); /* as await_reply, never cut by the connect mark */
/* True while the peer is in the short connect-skip cooldown. */
int efs_client_node_is_down(efs_node_id_t node_id);
int efs_client_node_full_unheld(efs_node_id_t node_id);
efs_node_id_t efs_client_hold_members(uint64_t end_ms);
void efs_client_node_mark_mute(efs_node_id_t node_id);
/* K106: per-operation (thread-local) mark of a member whose declaration was silent for the whole bound. */
void efs_client_op_silent_mark(efs_node_id_t node_id);
int efs_client_op_silent(efs_node_id_t node_id);
void efs_client_op_silent_clear(void);
/* Peer in cooldown: try one plain TCP connect now and end the cooldown if it
 * succeeds. Returns 1 when the next checkout may connect. For callers that
 * must reach every node (COMMIT) and cannot wait for the background probe. */
int efs_client_node_reprobe(efs_node_id_t node_id);
struct efs_wait;
int efs_client_nodes_wait_answer(const efs_node_id_t *nodes, int n, struct efs_wait *w);
/* Clear every down-mark so the next checkout re-probes. Call when fail-fast
 * would otherwise spin forever without ever calling conn_get. */
void efs_client_nodes_force_reprobe(void);

/* Initialize the connection pool (call once after node_count is known). */
void efs_client_conn_init(void);

/* Close pooled sockets, free dirty-tracking / export memory, destroy locks.
 * Safe to call once from FUSE destroy / process exit. */
/* Clean unmount: flush, settle, revoke the session. EFS_OK, or the first
 * failure (also logged); repeated calls return the same result. */
int efs_client_shutdown(void);
/* The failure efs_client_shutdown returned, as text; "" when clean. */
const char *efs_client_shutdown_reason(void);
/* Unmount progress (A11 finding 1). The thread that installs an observer
 * owns the stop; efs_client_stop_phase reports to it from any thread
 * (revoke workers too). A stop phase is a name and a step that grows while
 * the phase makes progress; the stop tooling waits while it advances. */
void efs_client_set_stop_observer(void (*fn)(const char *phase, uint64_t step,
                                             uint64_t total));
void efs_client_stop_phase(const char *phase, uint64_t step, uint64_t total);
int efs_client_stop_owner(void);

/* Admit the object's ticket, then PUT all three fragments concurrently
 * (send-all / recv-all on three pooled sockets). Returns EFS_OK if quorum
 * (>=2) acks; the caller then releases the ticket (write.c). */
int efs_client_put_fragments_parallel(efs_ino_t ino, uint32_t chunk_index,
                                      efs_node_id_t nodes[EFS_NUM_FRAGMENTS],
                                      const uint8_t *fragments[EFS_NUM_FRAGMENTS],
                                      uint32_t frag_len,
                                      const uint8_t checksums[EFS_NUM_FRAGMENTS][EFS_SUM_SIZE],
                                      uint32_t delta_off, uint32_t delta_len,
                                      struct efs_put_ticket *ticket);

/* Immutable server-owned query bytes. Caller frees *text; errno remains an
 * EFS status here. All retries use negotiated connections and dual voters. */
int efs_client_rpc_query_snapshot(const struct efs_msg_query_snapshot *req,
                                    struct efs_msg_query_snapshot_reply *reply,char **text);


int efs_client_rpc_query_snapshot_v4_at(const struct efs_msg_query_snapshot_v4 *req,
                                       efs_node_id_t preferred,
                                       struct efs_msg_query_snapshot_reply *reply,char **text);
/* Async server durability, K35 (data_commit.c). commit_note counts one
 * acknowledged PUT on node and returns its sequence; stripe_note records
 * the acknowledged fragments of an object before publication (seq[i] 0:
 * not acknowledged; publication must carry its degraded mark). A successful
 * REPORT or APPLIED receipt calls stripes_published; data_commit proves ino:
 * at least two fragments durable by COMMIT, a third that is not covered
 * by a durable degraded mark (proposed here when needed). */
struct efs_put_ticket;
uint64_t efs_client_commit_note(efs_node_id_t node);
int efs_client_stripe_note(const struct efs_put_ticket *t,
                           const uint64_t seq[EFS_NUM_FRAGMENTS],
                           const uint64_t epoch[EFS_NUM_FRAGMENTS],
                           const uint64_t ack[EFS_NUM_FRAGMENTS]);
void efs_client_stripes_published(const struct efs_chunk_rec *recs, uint32_t count);
/* Terminal ticket proof must precede a fresh absence check; never drops bytes. */
void efs_client_stripe_closed(const struct efs_put_ticket *ticket);
int efs_client_put_terminal(efs_ino_t ino, uint64_t generation, uint32_t ci,
                            uint64_t object);
int efs_client_data_commit(efs_ino_t ino);
/* Read-only, FileID-bound GETCHUNKS: OK and *live=0 proves absence only
 * after the caller has fenced any later publication. Errors prove nothing. */
int efs_client_rpc_object_live(efs_ino_t ino, uint64_t generation, uint32_t ci,
                               uint64_t object, int *live);
/* EFS_MD_CMD_DEGRADED_MARK on the lane shard's group: OK marked (or
 * already), NOT_FOUND the object is not live (not published yet OR retired),
 * else the failure. */
int efs_client_rpc_degraded_mark(efs_ino_t ino, uint64_t inode_gen, uint64_t object,
                                 uint32_t ci, uint32_t fi, efs_node_id_t node);

/* Read-mapping freshness (ops.c, 200 ms). */
extern __thread efs_ino_t efs_client_strict_ino;
extern __thread int efs_client_read_right; /* K668: ll_read holds the exclusive right; 2: this round used the kept view */
extern __thread uint64_t efs_client_metadata_seq;
int efs_client_map_fresh(efs_ino_t ino, uint32_t ci0, uint32_t ci1);
void efs_client_map_opened(efs_ino_t ino);
/* Changes on every efs_client_map_opened() of the file. */
/* K263 (c): what a pull's mappings are tagged with (read.c). */
struct efs_map_tag {
    efs_ino_t ino;
    uint64_t snap, opened, generation, epoch, revision, size;
};
void efs_client_read_tag(efs_ino_t ino, struct efs_map_tag *tag);
void efs_client_read_tagged(const struct efs_map_tag *tag, uint64_t snap);
void efs_client_map_held(efs_ino_t ino, uint32_t ci0, uint32_t ci1, uint64_t us);
uint64_t efs_client_map_open_stamp(efs_ino_t ino);
uint64_t efs_client_map_clock(void);
uint64_t efs_client_boot_ms(void);
/* K485: one rising number for row requests, commits and removals. */
uint64_t efs_client_seq_next(void);
void efs_client_row_floor_raise(efs_ino_t ino); /* idx_mu held */
void efs_client_row_floor_raise_all(void);      /* idx_mu held */
void efs_client_row_committed(efs_ino_t ino, uint32_t ci);
int efs_client_row_refresh(efs_ino_t ino, uint32_t ci, struct efs_chunk_entry *mine);
int efs_client_pull_chunks_range_mine(efs_ino_t ino, uint32_t start_ci, uint32_t end_ci, uint32_t base,
                                      uint32_t count, struct efs_chunk_entry *mine, uint64_t *hits);
/* K485: this mount's unpublished bytes of a chunk, set aside before a read looks at its row, and laid over after. */
int efs_dcache_own_aside(efs_ino_t ino, uint32_t ci, uint32_t len, uint8_t **aside);
void efs_dcache_aside_paint(const uint8_t *aside, uint8_t *dst, uint32_t len);
void efs_client_map_install(efs_ino_t ino, const struct efs_chunk_rec *recs,
                            uint32_t n, uint64_t pulled_us, uint64_t asked);
void efs_client_prefetch_open(efs_ino_t ino, uint64_t size);
/* W77 (I24, observation): make [ci0, ci1) (at most EFS_PUB_UNIT_MAX
 * chunks) one server snapshot in the local map and return each chunk's
 * read key (0 = hole). A pull's error is returned as it is; EFS_MAP_CHANGING when every try saw another map. A
 * multi-chunk read rechecks with _same after its fetches and retries on a
 * change: it never returns chunks of two different snapshots. */
#define EFS_MAP_CHANGING 1
int efs_client_map_snapshot(efs_ino_t ino, uint32_t ci0, uint32_t ci1, uint64_t *keys);
int efs_client_map_snapshot_same(efs_ino_t ino, uint32_t ci0, uint32_t ci1,
                                 const uint64_t *keys);

/* Test hook (A8, node_cache.c): the membership view poll, 1000 ms built in. */
extern unsigned efs_client_view_poll_ms;

#endif
