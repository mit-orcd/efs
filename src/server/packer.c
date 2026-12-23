#include "efs/telemetry.h"
/* W125 background packer.
 *
 * Runs on every daemon; works only for the metadata groups this node leads
 * (at most one packer per group). Each pass of a group:
 *   1. abandon: cancel ACTIVE segments with PENDING records, whoever
 *      admitted them: the sweep runs between this packer's segments, so none
 *      of them is still being copied (a crashed or deposed packer's, or this
 *      one's whose admission or cancel was reported failed); the retirement
 *      pass then reclaims them. Each pass examines a bounded window of the
 *      group's segment index from a per-group cursor (restarted on a term
 *      change), so a full sweep takes ceil(segments / PK_ABANDON_KEYS) passes
 *      (more when over 64 are pending); a failed cancel ends the pass's sweep,
 *      which resumes at that record once and then steps over it;
 *   2. select: walk the group's candidate index (creation epoch order) and
 *      re-validate each file on the local replica: same generation, linked,
 *      regular, at most EFS_PACK_THRESHOLD bytes, only chunk zero, a plain
 *      per-file base without spans, quiet for the minimum age (shrinking to 0 as quota usage
 *      passes space_start, K147), no lease.
 *      Files that can never qualify (gone, grown, already packed) are
 *      unindexed; files not yet quiet are left for a later pass;
 *   3. group: eligible files sorted by (epoch, parent directory, inode)
 *      fill segments up to the record and byte caps, so files that die
 *      together share a segment;
 *   4. copy: read each file's bytes (data fragment 0, or fragments 1 and 2
 *      XORed), build and encode the segment, ADMIT it, PUT its fragments to
 *      all members (each fsynced before acknowledging), then SWITCH the
 *      files with the exact-source CAS; a failed copy is CANCELLED;
 *   5. unindex the switched and the refused files.
 * The switch, not this code, is the authority: any file that changed after
 * selection is cancelled there and stays a candidate.
 *
 * Budget: each group has a token bucket of files. Tokens accrue at the idle
 * rate, or at the busy rate while the cluster's foreground commit rate
 * (commits of every hosted group not proposed by the packer) exceeds the
 * busy threshold: the groups share the same nodes, so foreground work in
 * either group makes packing in both yield. A segment is built only when
 * the bucket holds its file count, so segments stay full.
 *
 * While busy the packer yields at the busy floor and catches up when the
 * cluster is idle: packing at a saturating writer's pace costs that writer
 * about a third of its throughput (2026-10-20 A/B). It ramps up only under
 * space pressure, the larger of two signals, each 0 below its start and 1
 * at its full point: unpacked bytes per node (each unpacked small file
 * holds one EFS_FRAGMENT_SIZE fragment on each node; the group's candidate
 * index is counted every PK_COUNT_NS) from 64 GiB to twice that, and the
 * highest member quota usage from 50 % to 80 %. The busy rate is floor +
 * (idle - floor) * pressure.
 *
 * Built in (A8, D46 item 7): 8 segments per pass, 5000 files/s idle, 50
 * files/s busy above 100 commits/s, 64 inode shards scanned per backfill
 * pass, 256 segments per idle compaction batch. The remaining waits
 * (minimum age 60000 ms, shrinking with quota pressure, pass interval 1000 ms, failure backoff 30000 ms,
 * compaction idle 60 s, daily window at 03:00 UTC) are read at start only
 * by EFS_FAULTS builds, which the daemon tests use. */
#include "efs/settings.h"
#include "server_internal.h"
#include "pack_band.h"
#include "efs/placement.h"
#include "efs/fault_exit.h"
#include "efs/checksum.h"
#include "efs/erasure.h"
#include "efs/kv_key.h"
#include "efs/kv_lsm.h"
#include "efs/meta_cmd.h"
#include "efs/pack_mapping.h"
#include "efs/raft.h"
#include "efs/session.h"
#include "efs/store.h"
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define PK_SCAN_MAX 4096u
#define PK_CHUNK 1024u                 /* index keys read per KV page */
#define PK_SKIP_BUDGET (4u * PK_SCAN_MAX) /* keys examined per pass past the files it keeps */
#define PK_PROBES 2u                   /* epochs probed for a key's successor */
#define PK_FAIL_BACKOFF_NS pk.fail_backoff_ns /* after a failed admission or upload */
/* A fragment PUT refused with a transient authority code is sent again,
 * PK_PUT_RETRY_US apart, until PK_PUT_RETRY_NS after the first round (one
 * deadline for the segment's fragments, the client's per-fragment bound)
 * before it counts as missing. Four tries over 200 ms were too few: a
 * follower's ReadIndex refused for longer under a high rewrite rate. */
#define PK_PUT_RETRY_NS (2000ull * 1000000ull)
#define PK_PUT_RETRY_US 50000

/* The candidate index position a pass resumes at (inclusive); unset = the start. */
struct pk_cur { uint64_t epoch; efs_ino_t ino; int set; };
struct pk_lag { uint64_t wrap, prev; };
/* A segment compaction could take nothing from, passed over until `until`. */
struct pk_stuck { uint64_t id, until; };
static struct {
    struct efsd_server *s;
    pthread_t tid;
    int started, stop;
    uint64_t min_age_ns, interval_ms;
    uint32_t segments_per_pass;
    double idle_rate, busy_rate, busy_commits;
    uint64_t unpacked_start; /* bytes per node */
    uint64_t compact_idle_ns, compact_cold_ns, compact_batch_budget_ns;
    uint64_t fail_backoff_ns; /* per group after a failed or degraded upload (30 s; one pass
                               * interval when every refusal said "full", K255): leaves a member
                               * that just failed alone; tests that run with a member down shorten it */
    uint32_t compact_idle_segs, compact_daily_start, compact_daily_min; /* minutes, UTC */
    double space_start, space_full; /* quota fractions */
    uint32_t backfill_shards;
    struct {
        uint64_t last_commit, last_ns, own;
        uint64_t backoff_until_ns; /* after a failed copy: leave the members alone */
        uint64_t next_ns;          /* the group's next pass is due (0: at once), see pk_next_run */
        double tokens, fg_rate, rate;
        uint64_t lag_ns; /* oldest eligible candidate's wait beyond the minimum age */
        struct pk_lag lag; /* its running maximum over the current and the last complete wrap */
        uint64_t backlog, count_ns; /* candidate-index entries, when last counted */
        uint64_t fsum_ns;           /* last fragmentation summary */
        uint64_t idle_since_ns, compact_batch_ns; /* compaction schedule */
        uint32_t compact_req;                     /* efs-mgmt pack-compact: segments queued */
        uint64_t fs_segs, fs_live, fs_dead, fs_holes, fs_small; /* last summary */
        double pressure, used_frac;
        int busy;
        struct pk_cur cur;                    /* where the next candidate scan resumes (step 2) */
        struct efs_pack_abandon_scan abandon; /* resumable sweep (step 1) */
        uint64_t abandon_term, abandon_failed; /* the record whose cancel failed last */
        struct pk_stuck *stuck;                   /* sorted by segment id */
        uint32_t nstuck, stuck_cap;
    } g[2];
    struct efs_packer_status st;
    pthread_mutex_t mu;
} pk = {.mu = PTHREAD_MUTEX_INITIALIZER};

static uint64_t pk_now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}
#if EFS_FAULTS
static uint64_t env_u64(const char *name, uint64_t def, uint64_t min)
{
    const char *v = getenv(name);
    uint64_t r = def;
    char *end;
    unsigned long long x = v && *v ? strtoull(v, &end, 10) : 0;
    if (v && *v && !*end) r = x < min ? min : (uint64_t)x;
    return r;
}
#endif
static void wr64(uint8_t *p, uint64_t v) { for (int i = 7; i >= 0; i--) { p[i] = (uint8_t)v; v >>= 8; } }
static uint64_t rd64(const uint8_t *p) { uint64_t v = 0; for (int i = 0; i < 8; i++) v = (v << 8) | p[i]; return v; }
#define STAT_ADD(f, n) __atomic_fetch_add(&pk.st.f, (n), __ATOMIC_RELAXED)

/* Crash injection (EFS_FAULTS builds only; production has no such hook):
 * EFS_PACK_CRASH=<point> and EFS_PACK_CRASH_NODE=<id> make that daemon
 * exit as if killed the first time it reaches the point. Points:
 * admitted (before any PUT), uploaded (fragments durable, before the
 * switch), switched (before unindex), retire_accepted (segments in the
 * journals, before PACK_RETIRE), gc_accepted (superseded fragments in the
 * journals, before GC_ACK). */
void server_pack_crash_point(const char *point)
{
#if EFS_FAULTS
    static int fired;
    const char *want = getenv("EFS_FAULT_PACK_CRASH"), *node = getenv("EFS_FAULT_PACK_CRASH_NODE");
    if (fired || !want || strcmp(want, point) || !pk.s) return;
    if (node && (uint32_t)strtoul(node, NULL, 10) != pk.s->id) return;
    fired = 1;
    /* sync: test-only fault or debug hook */
    fprintf(stderr, "packer: injected crash at %s\n", point);
    fflush(stderr);
    efs_fault_exit(137);
#else
    (void)point;
#endif
}

void server_packer_status(struct efs_packer_status *out)
{
    /* STAT_ADD bumps the counters atomically outside pk.mu: read each one
     * the same way (the struct is uint64_t counters only; TSan, F1). */
    const uint64_t *src = (const uint64_t *)&pk.st;
    uint64_t *dst = (uint64_t *)out;
    for (size_t i = 0; i < sizeof(pk.st) / sizeof(uint64_t); i++)
        dst[i] = __atomic_load_n(&src[i], __ATOMIC_RELAXED);
}

/* The packer's owner identity for a group under a term. */
static void pk_owner(uint8_t group, uint64_t term, struct efs_opid *o)
{
    memset(o, 0, sizeof(*o));
    memcpy(o->client_uuid, "EFSPACK", 7);
    o->client_uuid[8] = group;
    o->client_uuid[9] = (uint8_t)(pk.s->id >> 8);
    o->client_uuid[10] = (uint8_t)pk.s->id;
    o->client_uuid[15] = 1;
    o->session_epoch = (uint32_t)(term ? term : 1);
    o->seq = 1;
}

/* ---- 1. abandon pending segments ---- */
/* Keys examined per pass: the scan resumes from a per-group cursor, so a
 * pass costs a window, not the group's whole segment index (it scanned and
 * decoded every object every pass). */
#define PK_ABANDON_KEYS 1024u
static int pk_gi(uint8_t group) { return group == EFS_RAFT_GROUP_SHARD ? 0 : 1; }
/* Packer proposals are excluded from the foreground commit rate. */
static int pk_propose(uint8_t group, const uint8_t *cmd, uint32_t len)
{
    __atomic_fetch_add(&pk.g[pk_gi(group)].own, 1, __ATOMIC_RELAXED);
    return server_raft_host_pack_propose(group, cmd, len);
}
static int pk_cancel(uint8_t group, uint64_t id, uint64_t gen)
{
    uint8_t cmd[18];
    cmd[0] = EFS_MD_CMD_PACK_CANCEL; cmd[1] = group;
    wr64(cmd + 2, id); wr64(cmd + 10, gen);
    return pk_propose(group, cmd, sizeof(cmd));
}
static void pk_abandon(struct efs_kv *kv, uint8_t group, uint64_t term)
{
    /* The scan spares `me`'s admissions; no ledger has an all-zero owner. This
     * thread's segments have all returned, so their pending records are dead
     * too: apply refuses a switch of a cancelled record. */
    struct efs_opid nobody = {0};
    uint64_t ids[64], gens[64];
    uint32_t n = 0;
    struct efs_pack_abandon_scan *sc = &pk.g[pk_gi(group)].abandon;
    /* A new term makes the previous term's own admissions foreign: start
     * the sweep over so they are found within one sweep of the change. */
    if (pk.g[pk_gi(group)].abandon_term != term) {
        sc->cursor_len = 0;
        pk.g[pk_gi(group)].abandon_term = term;
    }
    uint64_t scanned = sc->scanned, refused = sc->refused;
    if (efs_pack_abandon_scan(kv, group, &nobody, sc, PK_ABANDON_KEYS, ids, gens, 64, &n) != EFS_OK) return;
    STAT_ADD(abandon_scanned, sc->scanned - scanned);
    STAT_ADD(abandon_refused, sc->refused - refused);
    for (uint32_t i = 0; i < n; i++) {
        STAT_ADD(abandon_actionable, 1);
        if (pk_cancel(group, ids[i], gens[i]) == EFS_OK) { STAT_ADD(abandoned, 1); continue; }
        /* A failed cancel may have waited out the apply cap on the thread both
         * groups share: stop here. The next sweep resumes at this record (a start
         * one byte short of its key); one that fails twice running is stepped
         * over, so it cannot hold back the records behind it. */
        int again = pk.g[pk_gi(group)].abandon_failed == ids[i];
        pk.g[pk_gi(group)].abandon_failed = ids[i];
        if (efs_pack_object_key(group, ids[i], gens[i], sc->cursor) == EFS_OK)
            sc->cursor_len = EFS_PACK_OBJECT_KEY_BYTES - !again;
        break; /* the sweep ends here */
    }
}

/* ---- 2. select ---- */
/* gen and stamp: the candidate value as read, which UNINDEX compares. */
struct pk_entry { uint64_t epoch; efs_ino_t ino; uint64_t gen, stamp; };
struct pk_chunk { struct pk_entry *e; uint32_t n, max; int bad; uint32_t bad_vl; int over; };
static int pk_scan_cb(void *u, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    struct pk_chunk *sc = u;
    if (kl != EFS_PACK_CANDIDATE_KEY_BYTES || k[2] != EFS_KV_KIND_PACK_CANDIDATE) return 0;
    if (rd64(k + 3) == EFS_PACK_CURSOR_EPOCH) return 0; /* backfill cursor */
    if (vl != EFS_PACK_CANDIDATE_VAL_BYTES) { sc->bad = 1; sc->bad_vl = vl; return 1; } /* unknown encoding */
    /* The server's KV is always the LSM, whose scan_work stops at max keys; a store that scans on
     * past max would lose the keys beyond it, so it is refused rather than read as the index end. */
    if (sc->n >= sc->max) { sc->over = 1; return 1; }
    sc->e[sc->n++] = (struct pk_entry){rd64(k + 3), rd64(k + 11), rd64(v), rd64(v + 8)};
    return 0;
}
/* BEGIN pk_select (tests/test_pack_select.py compiles this block against a model of the index) */
/* K151: a pass takes the files it can pack from wherever they are in the index. The old pass
 * took the first PK_SCAN_MAX keys and then dropped the young ones, so enough young or
 * superseded keys in front (a 60 s epoch holds ~66k at the D4 rate, and every republish of a
 * hot file adds one) kept every eligible file behind them out of reach. Here young keys are
 * skipped, never counted against the files wanted, and the pass reads on until it holds `need`
 * eligible files, the index ends, or `budget` keys were examined; the cursor remembers where it
 * stopped, so the next pass goes on from there and the scan wraps at the end: no key starves,
 * and a pass costs what it keeps plus a bounded skip budget. It keeps no more than `need` files or
 * `maxbytes` of segment space, which is all a pass can pack: reading further only re-examines young
 * keys the next pass would meet again. Keys of epoch `tail` and later are
 * young whatever their file says: a publication stamps the file's mtime with the time the key's
 * epoch is taken from, so mtime >= the epoch's start, and `tail` is the first epoch whose start is
 * within min_age of now. The index ends there for this pass and those keys are not read. */
enum { PK_KEEP, PK_YOUNG, PK_OPEN, PK_NEVER, PK_SKIP };
struct pk_sel {
    /* The next up to `max` index entries from `from` (inclusive), in key order; *last is the last
     * key consumed, *end is set when the index ends. Negative on a failure. */
    int (*chunk)(void *u, const struct pk_cur *from, struct pk_entry *e, uint32_t max, uint32_t *n,
                 struct pk_cur *last, int *end);
    /* The file behind an entry; PK_KEEP leaves it in slot `slot` of the caller's file table. */
    int (*verdict)(void *u, const struct pk_entry *e, uint32_t slot);
    /* A young or open entry whose file a later publication left a newer key for. */
    int (*superseded)(void *u, const struct pk_entry *e, uint32_t slot);
    /* The bytes a kept file takes in a segment (record and content). */
    uint64_t (*weight)(void *u, uint32_t slot);
    void *u;
};
/* end: the scan reached the index end (the lag and backlog signals); exhausted: and the pass did not
 * stop on a bound after wrapping, so nothing is left to read until the index changes. */
struct pk_selres { uint32_t examined, young, open, never, superseded, skipped, chunks; int end, exhausted, tail, from_start, err; };
static int pk_entry_cmp_cur(const struct pk_entry *e, const struct pk_cur *c)
{
    if (e->epoch != c->epoch) return e->epoch < c->epoch ? -1 : 1;
    return e->ino < c->ino ? -1 : e->ino > c->ino;
}
static void pk_cur_after(struct pk_cur *c, uint64_t epoch, efs_ino_t ino)
{
    c->set = 1;
    if (ino == UINT64_MAX) { c->epoch = epoch + 1; c->ino = 0; }
    else { c->epoch = epoch; c->ino = ino + 1; }
}
static void pk_select(const struct pk_sel *s, struct pk_cur *cur, uint32_t need, uint64_t maxbytes, uint32_t budget,
                      uint64_t tail, struct pk_entry *keep, uint32_t *nkeep, struct pk_entry *drop, uint32_t dropmax,
                      uint32_t *ndrop, struct pk_selres *r)
{
    struct pk_entry chunk[PK_CHUNK];
    struct pk_cur start = *cur;
    int wrapped = 0;
    uint64_t bytes = 0;
    memset(r, 0, sizeof(*r));
    r->from_start = !cur->set;
    *nkeep = *ndrop = 0;
    /* A chunk reads at most PK_CHUNK merged keys, deleted ones included, so the chunk count bounds
     * the keys read from the LSM even where live entries are rare. */
    while (*nkeep < need && bytes < maxbytes && r->examined < budget && *ndrop < dropmax && r->chunks < budget / PK_CHUNK) {
        struct pk_cur last = {0, 0, 0};
        uint32_t n = 0;
        int end = 0;
        r->chunks++;
        if (s->chunk(s->u, cur, chunk, PK_CHUNK, &n, &last, &end) < 0) { r->err = 1; return; }
        for (uint32_t i = 0; i < n; i++) {
            const struct pk_entry *e = &chunk[i];
            if (e->epoch >= tail) { end = 1; r->tail = 1; break; } /* certainly young: an epoch's keys are young until it ends + min_age */
            if (wrapped && pk_entry_cmp_cur(e, &start) >= 0) { r->exhausted = 1; return; } /* back where this pass began */
            r->examined++;
            int v = s->verdict(s->u, e, *nkeep);
            if (v == PK_KEEP) { bytes += s->weight(s->u, *nkeep); keep[(*nkeep)++] = *e; }
            else if (v == PK_NEVER) { drop[(*ndrop)++] = *e; r->never++; }
            else if (v == PK_SKIP) r->skipped++;
            else {
                if (v == PK_YOUNG) r->young++; else r->open++;
                if (s->superseded(s->u, e, *nkeep)) { drop[(*ndrop)++] = *e; r->superseded++; }
            }
            pk_cur_after(cur, e->epoch, e->ino);
            if (*nkeep >= need || bytes >= maxbytes || r->examined >= budget || *ndrop >= dropmax) return;
        }
        if (end) {
            cur->set = 0;
            r->end = 1;
            if (!start.set || wrapped) { r->exhausted = 1; return; }
            wrapped = 1; /* began mid-index: read on from the start up to there */
        } else if (!n && last.set) {
            *cur = last;
        }
    }
}
/* A key a later publication of the same file superseded: the file was written after the key's
 * epoch (mtime epoch > key epoch), and a key of that file at its mtime epoch (or the one before,
 * for clock skew) carries the same inode generation and a newer stamp, or stamp 0: a backfill INDEX
 * overwrote the publication's stamp, and the key at the file's own epoch still makes it a candidate. That newest key is never
 * removed, so the file stays a candidate; the removal is UNINDEX, which deletes only when the
 * stored value is still exactly (generation, stamp), in apply. */
typedef int (*pk_probe_fn)(void *u, uint64_t epoch, efs_ino_t ino, uint64_t *gen, uint64_t *stamp);
static int pk_key_superseded(pk_probe_fn probe, void *u, const struct pk_entry *e, uint64_t mtime_epoch)
{
    for (uint64_t ep = mtime_epoch; ep > e->epoch && mtime_epoch - ep < PK_PROBES; ep--) {
        uint64_t gen, stamp;
        if (probe(u, ep, e->ino, &gen, &stamp) == EFS_OK && gen == e->gen && (stamp > e->stamp || !stamp)) return 1;
    }
    return 0;
}
/* The lag signal does not depend on where a pass started: the wait of the oldest eligible file a
 * pass kept, as a running maximum over the current wrap of the index and the last complete one (a
 * wrap completes when a pass reaches the index end). */
static uint64_t pk_lag_note(struct pk_lag *l, uint64_t pass, int end)
{
    if (pass > l->wrap) l->wrap = pass;
    uint64_t v = l->wrap > l->prev ? l->wrap : l->prev;
    if (end) { l->prev = l->wrap; l->wrap = 0; }
    return v;
}
/* After a pass the cursor goes back to the first kept key that was never attempted (the segment or
 * bucket cap ended the pass before it). A key whose pack was tried and failed is not rewound to:
 * it stays behind the cursor until the next wrap, so failing files cannot pin the cursor. */
static void pk_resume(struct pk_cur *cur, const struct pk_entry *first_unattempted)
{
    cur->set = 1;
    cur->epoch = first_unattempted->epoch;
    cur->ino = first_unattempted->ino;
}
/* END pk_select */
#define PK_COUNT_NS (30ull * 1000000000ull)
static int pk_count_cb(void *u, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    (void)v; (void)vl;
    if (kl == EFS_PACK_CANDIDATE_KEY_BYTES && k[2] == EFS_KV_KIND_PACK_CANDIDATE &&
        rd64(k + 3) != EFS_PACK_CURSOR_EPOCH)
        (*(uint64_t *)u)++;
    return 0;
}
struct pk_file {
    struct efs_pack_candidate c;
    uint64_t epoch, stamp;
    uint32_t order; /* position among the pass's kept keys */
    uint8_t *data;
    int base_read, base_rc; /* packed base already read (pk_read_bases) */
};
/* BEGIN pk_dedupe (tests/test_pack_select.py compiles this block) */
static int pk_file_cmp(const void *a, const void *b)
{
    const struct pk_file *x = a, *y = b;
    if (x->epoch != y->epoch) return x->epoch < y->epoch ? -1 : 1;
    if (x->c.parent != y->c.parent) return x->c.parent < y->c.parent ? -1 : 1;
    return x->c.ino < y->c.ino ? -1 : x->c.ino > y->c.ino;
}
static int pk_file_ino_cmp(const void *a, const void *b)
{
    const struct pk_file *x = a, *y = b;
    if (x->c.ino != y->c.ino) return x->c.ino < y->c.ino ? -1 : 1;
    return x->epoch < y->epoch ? -1 : x->epoch > y->epoch;
}
/* One entry per file, its oldest key. A file republished in a later epoch before it packed
 * can have a key per epoch, all eligible (minimum age 0 under quota pressure, K147, or a file
 * whose mtime epoch is more than one past an older key); a segment cannot hold one inode twice
 * (efs_pack_build refuses it), so the extra keys wait: once the file is packed they are
 * unindexed. */
static uint32_t pk_dedupe(struct pk_file *files, uint32_t n)
{
    qsort(files, n, sizeof(*files), pk_file_ino_cmp);
    uint32_t u = 0;
    for (uint32_t x = 0; x < n; x++)
        if (!u || files[x].c.ino != files[u - 1].c.ino) files[u++] = files[x];
    return u;
}
static int pk_order_cmp(const void *a, const void *b)
{
    const struct pk_file *x = a, *y = b;
    return x->order < y->order ? -1 : x->order > y->order;
}
/* References retain cursor-order positions while sorting only pointers, not candidate rows. */
static int pk_file_ref_cmp(const void *a, const void *b)
{
    const struct pk_file *const *x = a, *const *y = b;
    return pk_file_cmp(*x, *y);
}
/* Count the layout of the original prefix, skipping references outside that prefix. */
static uint32_t pk_segcount(const struct pk_file *const *refs, uint32_t n,
                            const struct pk_file *files, uint32_t prefix)
{
    uint32_t segs = 0, records = 0, used = EFS_PACK_HEADER_BYTES + EFS_HASH_SIZE;
    for (uint32_t i = 0; i < n; i++) {
        const struct pk_file *f = refs[i];
        if ((size_t)(f - files) >= prefix) continue;
        if (!records || records == EFS_PACK_MAX_RECORDS ||
            used + EFS_PACK_RECORD_BYTES + f->c.size > EFS_SEGMENT_MAX_SIZE) {
            segs++;
            records = 0;
            used = EFS_PACK_HEADER_BYTES + EFS_HASH_SIZE;
        }
        used += EFS_PACK_RECORD_BYTES + (uint32_t)f->c.size;
        records++;
    }
    return segs;
}
/* The files a pass attempts are a prefix of the kept files in key (cursor) order, so the files it
 * leaves are a suffix and the cursor can go back to the first of them without passing an attempted
 * file that failed (a file that cannot be read or packed stays behind the cursor until the wrap,
 * it never pins the pass). Segments are filled in pk_file_cmp order (epoch, parent, inode), which
 * differs from key order, so the prefix is the largest one whose own sorted layout fits `maxsegs`
 * segments. `files` is in key order on entry (pk_order_cmp); the prefix is left sorted by pk_file_cmp.
 * Returns its length; `tmp` holds n files; *after is the order of the first file beyond it, or
 * UINT32_MAX when it holds them all. */
static uint32_t pk_attempt(struct pk_file *files, uint32_t n, uint32_t maxsegs, struct pk_file *tmp, uint32_t *after)
{
    if (!n) { *after = UINT32_MAX; return 0; }
    /* n <= PK_SCAN_MAX at the caller: bounded 32 KiB pointer workspace, no allocation
     * failure after selection. tmp is the caller's existing checked row allocation. */
    const struct pk_file *refs[PK_SCAN_MAX];
    for (uint32_t i = 0; i < n; i++) refs[i] = &files[i];
    qsort(refs, n, sizeof(*refs), pk_file_ref_cmp);
    uint32_t lo = 0, hi = n, mid = n;
    while (lo < hi) {
        if (pk_segcount(refs, n, files, mid) <= maxsegs) lo = mid; else hi = mid - 1;
        mid = lo + (hi - lo + 1) / 2;
    }
    *after = lo < n ? files[lo].order : UINT32_MAX;
    uint32_t kept = 0;
    for (uint32_t i = 0; i < n; i++)
        if ((size_t)(refs[i] - files) < lo) tmp[kept++] = *refs[i];
    if (lo) memcpy(files, tmp, (size_t)lo * sizeof(*files));
    return lo;
}
/* The key a pass goes on from: the first key never attempted. files[i..n) are the files of the
 * prefix the pass did not get to (i is 0 or n: the bucket holds `need` <= floor(tokens) files, so
 * it stops a pass only before its first segment), else it is the first key beyond the prefix. */
static uint32_t pk_resume_at(const struct pk_file *files, uint32_t i, uint32_t n, uint32_t after)
{
    for (uint32_t x = i; x < n; x++) if (files[x].order < after) after = files[x].order;
    return after;
}
/* Whether the group goes straight on to another pass. It must: the pass stopped on a work bound
 * (the index not exhausted) or left kept files unattempted (`resumed`), it packed something or had
 * nothing to attempt (the cursor moved on through young or skipped keys), and the bucket holds a
 * segment's worth. It must not: every attempted file failed (the next pass would read the same
 * failing files), or the pass read the index end and packed nothing (the end rule: such a pass
 * ends the lap, the group waits its interval). A ring of young, leased or deleted keys larger than
 * one pass's bounds therefore costs back-to-back passes up to the one that reads the end, then one
 * interval; a pass that packed something and read the end goes on, since its bucket may hold more. */
static int pk_more(int exhausted, int end, uint32_t nattempted, uint32_t packed, int resumed, int tokens_ok)
{
    return (!exhausted || resumed) && (packed || !nattempted) && (packed || !end) && tokens_ok;
}
/* The backlog is the entries a pass examined only when it read the index from its start to its real
 * end; a stop at the young tail leaves the young keys uncounted, so it is left to the periodic count. */
static int pk_backlog_known(const struct pk_selres *r)
{
    return r->from_start && r->end && !r->tail;
}
/* A chunk that read no key, did not reach the index end and gave no key to go on from cannot move
 * the cursor: the next read would be the same one (a spin), so the read fails closed. */
static int pk_chunk_stuck(uint32_t n, int end, const struct pk_cur *last)
{
    return !n && !end && !last->set;
}
/* When a group may run again: a group whose pass says more runs at once; one that does not waits its
 * interval before its next pass, whatever the other group does (the loop runs both groups). */
static uint64_t pk_next_run(int more, uint64_t now, uint64_t interval_ns)
{
    return more ? 0 : now + interval_ns;
}
/* END pk_dedupe */

/* ---- 4. copy ---- */
static const struct efs_node *pk_node(const struct efs_node *nodes, uint32_t count, uint32_t id)
{
    for (uint32_t i = 0; i < count; i++) if (nodes[i].id == id) return &nodes[i];
    return NULL;
}
/* One fragment of a per-file chunk, checksum-verified: local store or a
 * GET_CHUNK to its node. */
struct pk_object { const efs_node_id_t *nodes; const uint8_t (*sums)[EFS_SUM_SIZE]; uint64_t gen; };
/* Preserve the cause before the caller's coarse EIO result. Bounded numeric
 * diagnostics only: a missing body, refused proof and bad checksum must not
 * become indistinguishable when investigating a retained packer failure. */
static void pk_fragment_failure(const char *where,const struct efs_pack_candidate *c,
                                const struct pk_object *obj,uint32_t fi,int rc,
                                uint32_t want,uint32_t got,int status,int verified,int reply_type)
{
    static uint64_t noted;
    uint64_t n=__atomic_add_fetch(&noted,1,__ATOMIC_RELAXED);
    if(n<=256 || !(n%1024))
        efs_telemetry_log(0,"packer: fragment-read source=%s ino=%016llx generation=%llx fi=%u node=%u rc=%d want=%u got=%u status=%d verified=%d reply_type=%d failure=%llu\n",
            where,(unsigned long long)c->ino,(unsigned long long)obj->gen,fi,obj->nodes[fi],
            rc,want,got,status,verified,reply_type,(unsigned long long)n);
}
static int pk_get_fragment(const struct efs_node *nodes, uint32_t count, const struct efs_pack_candidate *c,
                           const struct pk_object *obj, uint32_t fi, uint8_t *out, uint32_t len)
{
    uint32_t id = obj->nodes[fi];
    uint8_t sum[EFS_SUM_SIZE];
    if (id == pk.s->id) {
        pthread_mutex_lock(&pk.s->lock);
        struct efs_export *ex = server_export_acquire_or_create_locked(pk.s, 1);
        pthread_mutex_unlock(&pk.s->lock);
        if (!ex) return EFS_ERR_IO;
        struct efs_store st;
        struct efs_nvme_store nctx;
        struct efs_frag_id fid = {.export_id = ex->id, .ino = c->ino, .chunk_index = 0,
                                  .fragment_index = fi, .chunk_generation = obj->gen};
        uint32_t got = len;
        int sum_ok = 0;
        efs_store_nvme_bind(&st, &nctx, pk.s, ex);
        int rc = efs_store_get(&st, &fid, out, &got, sum, &sum_ok);
        server_export_put(pk.s, ex);
        if (rc || got != len || !sum_ok) {
            pk_fragment_failure("local",c,obj,fi,rc,len,got,-1,sum_ok,-1);
            return EFS_ERR_IO;
        }
    } else {
        const struct efs_node *n = pk_node(nodes, count, id);
        if (!n) return EFS_ERR_IO;
        struct efs_conn *pc = server_peer_conn_get(n->addr, n->port);
        if (!pc) return EFS_ERR_NET;
        struct efs_msg_get_chunk req = {.export_id = 1, .ino = c->ino, .chunk_index = 0,
                                        .fragment_index = fi, .chunk_generation = obj->gen};
        uint8_t type;
        void *reply = NULL;
        uint32_t rlen = 0;
        if (efs_conn_send_msg(pc, EFS_MSG_GET_CHUNK, &req, sizeof(req)) ||
            efs_conn_recv_msg(pc, &type, &reply, &rlen)) {
            server_peer_conn_drop(n->addr, n->port, pc);
            free(reply);
            return EFS_ERR_NET;
        }
        server_peer_conn_release(n->addr, n->port, pc);
        const uint8_t *r = reply;
        int ok = type == EFS_MSG_GET_CHUNK_REPLY && rlen == 1 + EFS_SUM_SIZE + len && r[0] == EFS_GET_CHUNK_OK;
        if (ok) { memcpy(sum, r + 1, EFS_SUM_SIZE); memcpy(out, r + 1 + EFS_SUM_SIZE, len); }
        if (!ok) pk_fragment_failure("remote",c,obj,fi,EFS_ERR_IO,len,rlen,
                                     rlen ? r[0] : -1,0,type);
        free(reply);
        if (!ok) return EFS_ERR_IO;
    }
    uint8_t h[EFS_SUM_SIZE];
    efs_sum(out, len, h);
    if(memcmp(h,obj->sums[fi],EFS_SUM_SIZE)) {
        pk_fragment_failure("checksum",c,obj,fi,EFS_ERR_CHECKSUM,len,len,-1,0,-1);
        return EFS_ERR_CHECKSUM;
    }
    return EFS_OK;
}
/* Data fragment 0 (the chunk's first half) of one chunk generation, or
 * fragments 1 and 2 XORed. */
static int pk_get_d1(const struct efs_node *nodes, uint32_t count, const struct efs_pack_candidate *c,
                     const struct pk_object *obj, uint8_t *a, uint8_t *b, uint32_t flen)
{
    if (pk_get_fragment(nodes, count, c, obj, 0, a, flen) == EFS_OK) return EFS_OK;
    int rc = pk_get_fragment(nodes, count, c, obj, 1, a, flen);
    if (rc == EFS_OK) rc = pk_get_fragment(nodes, count, c, obj, 2, b, flen);
    if (rc == EFS_OK) for (uint32_t i = 0; i < flen; i++) a[i] ^= b[i];
    return rc;
}
/* A segment read's working memory: the decoded image, then room for its
 * three fragments. One allocation above efsd's fixed 256 KiB mmap
 * threshold (efsd.c), so it is its own mapping and returns on free: as
 * separate 128 KiB images and 192 KiB fragment buffers, and with one image
 * per source segment held through a compaction pass, these transient
 * blocks came from the arenas, and the leader's arena RSS stepped up as
 * compaction work grew late in a long rewrite load (F1 plateau). */
#define PK_SEG_WORK ((size_t)EFS_SEGMENT_MAX_SIZE + (size_t)EFS_NUM_FRAGMENTS * (EFS_SEGMENT_MAX_SIZE / 2))
static int pk_read_segment(const struct efs_node *nodes, uint32_t count, const struct efs_pack_object *o,
                           uint8_t *work, struct efs_pack_view *view);
/* Packed bases, a segment at a time: every file of the pass whose base is a
 * record of one segment is read from one fetch and one validation of that
 * segment (it was a fetch and a whole-image validation per file). */
struct pk_base_key { uint32_t group; uint64_t id, gen; uint32_t x; };
static int pk_base_cmp(const void *a, const void *b)
{
    const struct pk_base_key *p = a, *q = b;
    if (p->group != q->group) return p->group < q->group ? -1 : 1;
    if (p->id != q->id) return p->id < q->id ? -1 : 1;
    if (p->gen != q->gen) return p->gen < q->gen ? -1 : 1;
    return p->x < q->x ? -1 : p->x > q->x;
}
struct pk_bases {
    const struct efs_node *nodes;
    uint32_t count, nruns, next;
    struct pk_file *files;
    const struct pk_base_key *keys;
    const uint32_t *runs; /* nruns + 1 boundaries into keys */
};
static void pk_base_run(struct pk_bases *b, uint32_t run)
{
    struct efs_kv *kv = server_raft_host_kv();
    const struct pk_base_key *k = &b->keys[b->runs[run]];
    uint32_t n = b->runs[run + 1] - b->runs[run];
    struct efs_pack_object *o = malloc(sizeof(*o));
    uint8_t *image = malloc(PK_SEG_WORK);
    struct efs_pack_view view;
    int rc = kv && o && image ? EFS_OK : EFS_ERR_NOMEM;
    if (rc == EFS_OK) rc = efs_pack_object_get(kv, k->group, k->id, k->gen, o);
    if (rc == EFS_OK) rc = pk_read_segment(b->nodes, b->count, o, image, &view);
    for (uint32_t i = 0; i < n; i++) {
        struct pk_file *f = &b->files[k[i].x];
        const uint8_t *data;
        uint32_t len;
        int frc = rc;
        f->data = calloc(1, f->c.size);
        if (frc == EFS_OK && !f->data) frc = EFS_ERR_NOMEM;
        if (frc == EFS_OK) frc = efs_pack_view_read(&view, &f->c.base.packed, &data, &len);
        if (frc == EFS_OK) memcpy(f->data, data, len < f->c.size ? len : f->c.size);
        f->base_rc = frc;
        f->base_read = 1;
    }
    free(o);
    free(image);
}
static void *pk_bases_run(void *arg)
{
    struct pk_bases *b = arg;
    for (;;) {
        uint32_t r = __atomic_fetch_add(&b->next, 1, __ATOMIC_RELAXED);
        if (r >= b->nruns) return NULL;
        pk_base_run(b, r);
    }
}
/* A small file lies wholly in data fragment 0. Its bytes are the base
 * image (absent when the base generation is 0) overlaid by each span's
 * published range, in order, exactly as a client read assembles them. */
static int pk_read_file(const struct efs_node *nodes, uint32_t count, struct pk_file *f, uint32_t flen)
{
    uint8_t *a = malloc(flen), *b = malloc(flen);
    int rc = a && b ? EFS_OK : EFS_ERR_NOMEM;
    if (rc == EFS_OK && f->c.size > flen) rc = EFS_ERR_INVAL;
    if (rc == EFS_OK && !f->base_read) {
        f->data = calloc(1, f->c.size);
        if (!f->data) rc = EFS_ERR_NOMEM;
    }
    if (rc == EFS_OK && f->c.base.coding_profile_id == EFS_META_PROFILE_PACK) {
        /* Read by pk_read_bases; a base it did not read is refused. */
        rc = f->base_read ? f->base_rc : EFS_ERR_INVAL;
        /* D25: only the base's visible bytes; the rest stays zero. */
        if (rc == EFS_OK && f->c.base_visible < f->c.size)
            memset(f->data + f->c.base_visible, 0, f->c.size - f->c.base_visible);
    } else if (rc == EFS_OK && f->c.base.generation) {
        struct pk_object o = {f->c.base.nodes, (const uint8_t (*)[EFS_SUM_SIZE])f->c.base.checksums,
                              f->c.base.generation};
        rc = pk_get_d1(nodes, count, &f->c, &o, a, b, flen);
        if (rc == EFS_OK)
            memcpy(f->data, a, f->c.base_visible < f->c.size ? f->c.base_visible : f->c.size);
    }
    for (uint32_t i = 0; rc == EFS_OK && i < f->c.ndelta; i++) {
        const struct efs_meta_delta *d = &f->c.deltas[i];
        if (!d->len || !d->generation) continue;
        if (d->off >= f->c.size) continue;
        struct pk_object o = {d->nodes, (const uint8_t (*)[EFS_SUM_SIZE])d->checksums, d->generation};
        rc = pk_get_d1(nodes, count, &f->c, &o, a, b, flen);
        uint64_t end = (uint64_t)d->off + d->len;
        if (end > f->c.size) end = f->c.size;
        if (rc == EFS_OK) memcpy(f->data + d->off, a + d->off, (size_t)(end - d->off));
    }
    free(a);
    free(b);
    return rc;
}
/* Reading a segment's files one after another cost about a third of a
 * millisecond each (a fragment GET per file) and capped the packer near
 * 1,000 files/s: read them on PK_READ_THREADS threads. rcs[x] gets each
 * file's result. */
#define PK_READ_THREADS 16u
struct pk_reader {
    const struct efs_node *nodes;
    uint32_t count, flen, n, next;
    struct pk_file *files;
    int *rcs;
};
static void *pk_reader_run(void *arg)
{
    struct pk_reader *r = arg;
    for (;;) {
        uint32_t x = __atomic_fetch_add(&r->next, 1, __ATOMIC_RELAXED);
        if (x >= r->n) return NULL;
        r->rcs[x] = pk_read_file(r->nodes, r->count, &r->files[x], r->flen);
    }
}
static void pk_read_bases(const struct efs_node *nodes, uint32_t count, struct pk_file *files,
                          uint32_t n, uint32_t flen)
{
    struct pk_base_key *keys = malloc((size_t)n * sizeof(*keys));
    uint32_t *runs = malloc(((size_t)n + 1) * sizeof(*runs)), nk = 0, nruns = 0;
    if (!keys || !runs) goto out; /* the bases stay unread: those files fail */
    for (uint32_t x = 0; x < n; x++) {
        const struct pk_file *f = &files[x];
        if (f->c.base.coding_profile_id != EFS_META_PROFILE_PACK || f->c.size > flen) continue;
        const struct efs_pack_ref *r = &f->c.base.packed;
        keys[nk++] = (struct pk_base_key){r->publication_group, r->segment_id, r->segment_generation, x};
    }
    if (!nk) goto out;
    qsort(keys, nk, sizeof(*keys), pk_base_cmp);
    for (uint32_t i = 0; i < nk; i++)
        if (!i || keys[i].group != keys[i - 1].group || keys[i].id != keys[i - 1].id ||
            keys[i].gen != keys[i - 1].gen)
            runs[nruns++] = i;
    runs[nruns] = nk;
    STAT_ADD(base_segments, nruns);
    STAT_ADD(base_files, nk);
    struct pk_bases b = {nodes, count, nruns, 0, files, keys, runs};
    pthread_t t[PK_READ_THREADS];
    uint32_t started = 0, want = nruns < PK_READ_THREADS ? nruns : PK_READ_THREADS;
    for (uint32_t i = 1; i < want; i++)
        if (pthread_create(&t[started], NULL, pk_bases_run, &b) == 0) started++;
    pk_bases_run(&b);
    for (uint32_t i = 0; i < started; i++) pthread_join(t[i], NULL);
out:
    free(keys);
    free(runs);
}
static void pk_read_files(const struct efs_node *nodes, uint32_t count, struct pk_file *files,
                          uint32_t n, uint32_t flen, int *rcs)
{
    pk_read_bases(nodes, count, files, n, flen);
    struct pk_reader r = {nodes, count, flen, n, 0, files, rcs};
    pthread_t t[PK_READ_THREADS];
    uint32_t started = 0, want = n < PK_READ_THREADS ? n : PK_READ_THREADS;
    for (uint32_t i = 1; i < want; i++)
        if (pthread_create(&t[started], NULL, pk_reader_run, &r) == 0) started++;
    pk_reader_run(&r); /* this thread reads too; a failed create only slows it */
    for (uint32_t i = 0; i < started; i++) pthread_join(t[i], NULL);
}
/* K38 tests: EFS_FAULT_SEGMENT_PUT_STALE=<dir>: while <dir>/stale-<node id>
 * exists, the packer's next pooled connection to that node fails as one
 * kept across the node's restart does (the flag is consumed). */
static int pk_stale_fault(uint32_t id)
{
#if EFS_FAULTS
    const char *d = getenv("EFS_FAULT_SEGMENT_PUT_STALE");
    char flag[EFS_MAX_PATH];
    if (!d || !*d) return 0;
    snprintf(flag, sizeof(flag), "%s/stale-%u", d, id);
    if (unlink(flag)) return 0;
    /* sync: test-only fault or debug hook */
    fprintf(stderr, "fault: EFS_FAULT_SEGMENT_PUT_STALE: pooled connection to node %u fails once\n", id);
    return 1;
#else
    (void)id;
    return 0;
#endif
}
/* K38: a NET failure on the pooled connection (or none from the pool) is
 * tried once more on a new connection before the fragment counts as
 * missing. The pool keeps connections across a member's restart (dropped
 * only when used) and refuses a peer for its connect cooldown until a
 * heartbeat answers, so 0.3 s after node 3 returned the packer wrote a
 * segment degraded on nodes 4 and 5 (rc=-6); node 4 stopped next and the
 * segment's files read EIO (tests/test_k33_payload.py step 5). A member
 * that is down fails the new connection too: one connect per segment, and
 * the packer backs off after a degraded or failed upload. */
static int pk_put_fragment(const struct efs_node *nodes, uint32_t count, uint32_t id,
                           const uint8_t *body, uint32_t len)
{
    if (id == pk.s->id) return server_segment_put(pk.s, body, len);
    const struct efs_node *n = pk_node(nodes, count, id);
    if (!n) return EFS_ERR_IO;
    for (int fresh = 0; fresh < 2; fresh++) {
        struct efs_conn *pc = fresh ? server_peer_conn_new(n->addr, n->port)
                                    : server_peer_conn_get(n->addr, n->port);
        if (!pc) continue;
        uint8_t type = 0;
        void *reply = NULL;
        uint32_t rlen = 0;
        if ((!fresh && pk_stale_fault(id)) ||
            efs_conn_send_msg(pc, EFS_MSG_PUT_SEGMENT, body, len) ||
            efs_conn_recv_msg(pc, &type, &reply, &rlen)) {
            if (fresh) efs_conn_destroy(pc);
            else server_peer_conn_drop(n->addr, n->port, pc);
            free(reply);
            continue;
        }
        if (fresh) efs_conn_destroy(pc);
        else server_peer_conn_release(n->addr, n->port, pc);
        int rc = type == EFS_MSG_PUT_SEGMENT_REPLY && rlen == sizeof(struct efs_msg_segment_put_reply)
                 ? ((struct efs_msg_segment_put_reply *)reply)->rc : EFS_ERR_PROTO;
        free(reply);
        if (fresh)
            efs_telemetry_log(0, "packer: segment fragment for node %u sent on a new connection after "
                    "the pooled one failed: rc=%d\n", id, rc);
        return rc;
    }
    return EFS_ERR_NET;
}
static int pk_put_transient(int rc)
{
    return rc == EFS_ERR_BUSY || rc == EFS_ERR_NOT_PRIMARY || rc == EFS_ERR_AGAIN;
}
struct pk_put {
    const struct efs_node *nodes;
    uint32_t count, id;
    const uint8_t *body;
    uint32_t len;
    int rc;
};
static void *pk_put_run(void *arg)
{
    struct pk_put *p = arg;
    p->rc = pk_put_fragment(p->nodes, p->count, p->id, p->body, p->len);
    return NULL;
}
/* K41: before a segment is admitted each destination answers a heartbeat
 * on a new connection within PK_PROBE_MS, as K35's spare_reprobe probes a
 * client PUT spare. A member that fails is replaced by the next live ring
 * member (efs_pack_spare); a fragment the packer could still not place
 * stays on its first member only when no live member is left, and its
 * PUT then fails into K37's degraded write. Found by the wave-9 gate
 * (K41): the group-0 leader placed fragment 0 on a member stopped 27 s
 * earlier, wrote the segment degraded, and the loss of its second holder
 * left one fragment. */
#define PK_PROBE_MS 1000u
#define PK_PLACE_ATTEMPTS 3u
static uint64_t pk_mono_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000ull + (uint64_t)ts.tv_nsec / 1000000ull;
}
static int pk_probe(const struct efs_node *nodes, uint32_t count, uint32_t id)
{
    if (id == pk.s->id) return 1;
    const struct efs_node *n = pk_node(nodes, count, id);
    if (!n) return 0;
    uint64_t prev = efs_net_deadline_ms(), dl = pk_mono_ms() + PK_PROBE_MS;
    if (!prev || prev > dl) efs_net_set_deadline_ms(dl);
    struct efs_conn *c = server_peer_conn_new(n->addr, n->port);
    int ok = 0;
    if (c) {
        uint8_t type = 0;
        void *reply = NULL;
        uint32_t rlen = 0;
        ok = !efs_conn_send_msg(c, EFS_MSG_HEARTBEAT, NULL, 0) &&
             !efs_conn_recv_msg(c, &type, &reply, &rlen) && type == EFS_MSG_HEARTBEAT_ACK;
        free(reply);
        efs_conn_destroy(c);
    }
    efs_net_set_deadline_ms(prev);
    return ok;
}
/* Destinations for segment id over the live ring without *skip, each
 * probed. Returns 0 when all three answered, 1 when a fragment stays on a
 * member that failed (no live spare: the K37 last resort), -1 with fewer
 * than three members to place on. Failed members join *skip. */
static int pk_place(const struct efs_node *nodes, uint32_t count, uint8_t group, uint64_t id,
                    uint32_t *skip, efs_node_id_t dest[EFS_NUM_FRAGMENTS])
{
    int last_resort = 0;
    if (efs_pack_destinations_skip(nodes, count, pk.s->id, id, *skip, dest) != EFS_OK) return -1;
    for (uint32_t i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        efs_node_id_t first = dest[i];
        while (!pk_probe(nodes, count, dest[i])) {
            efs_node_id_t bad = dest[i], spare;
            *skip |= 1u << (bad - 1);
            spare = efs_pack_spare(nodes, count, pk.s->id, bad, *skip, dest);
            efs_telemetry_log(0, "packer: segment g%u id=%016llx fragment %u: node %u failed the placement "
                    "probe; %s %u\n", group, (unsigned long long)id, i, bad,
                    spare ? "placed on spare node" : "no live spare, stays on node",
                    spare ? spare : first);
            if (!spare) {
                dest[i] = first;
                last_resort = 1;
                break;
            }
            dest[i] = spare;
            STAT_ADD(spares, 1);
        }
    }
    return last_resort;
}
static void pk_unindex(uint8_t group, const struct pk_entry *e, uint32_t n)
{
    while (n) {
        uint32_t m = n < EFS_PACK_UNINDEX_MAX ? n : EFS_PACK_UNINDEX_MAX;
        uint8_t *cmd = malloc(4u + EFS_PACK_UNINDEX_ITEM_BYTES * m);
        if (!cmd) return;
        cmd[0] = EFS_MD_CMD_PACK_UNINDEX; cmd[1] = group;
        cmd[2] = (uint8_t)(m >> 8); cmd[3] = (uint8_t)m;
        for (uint32_t i = 0; i < m; i++) {
            uint8_t *q = cmd + 4 + EFS_PACK_UNINDEX_ITEM_BYTES * i;
            wr64(q, e[i].epoch); wr64(q + 8, e[i].ino); wr64(q + 16, e[i].gen); wr64(q + 24, e[i].stamp);
        }
        if (pk_propose(group, cmd, 4u + EFS_PACK_UNINDEX_ITEM_BYTES * m) == EFS_OK) STAT_ADD(unindexed, m);
        free(cmd);
        e += m;
        n -= m;
    }
}

/* A pass's segment jobs run side by side: a short pause does not cut a long one. */
static void pk_back_off(uint8_t group, uint64_t pause)
{
    uint64_t *u = &pk.g[pk_gi(group)].backoff_until_ns;
    uint64_t want = pk_now_ns() + pause, old = __atomic_load_n(u, __ATOMIC_RELAXED);
    while (want > old && !__atomic_compare_exchange_n(u, &old, want, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED))
        ;
}
static uint64_t pk_backoff_until(uint8_t group)
{
    return __atomic_load_n(&pk.g[pk_gi(group)].backoff_until_ns, __ATOMIC_RELAXED);
}
/* Pack files[0..n) (already read) into one segment. Returns the number of
 * files switched; *done receives the index entries to drop. */
/* Segment ids: time-ordered and node-tagged as before, now also unique
 * across the concurrent segment jobs of one pass. */
static uint64_t pk_segment_id(void)
{
    static uint64_t last;
    uint64_t want = pk_now_ns() << 8, prev = __atomic_load_n(&last, __ATOMIC_RELAXED);
    for (;;) {
        uint64_t next = want > prev ? want : prev + 256;
        if (__atomic_compare_exchange_n(&last, &prev, next, 0, __ATOMIC_RELAXED, __ATOMIC_RELAXED))
            return next | (pk.s->id & 0xff);
    }
}
static uint32_t pk_segment(uint8_t group, uint64_t term, const struct efs_node *nodes, uint32_t count,
                           struct pk_file *files, uint32_t n, struct pk_entry *done, uint32_t *ndone,
                           uint32_t flags)
{
    uint32_t live_total = 0;
    struct efs_pack_record *rec = calloc(n, sizeof(*rec));
    struct efs_pack_ref *refs = calloc(n, sizeof(*refs));
    uint8_t *image = malloc(EFS_SEGMENT_MAX_SIZE);
    struct efs_pack_object *o = calloc(1, sizeof(*o));
    uint8_t *frag = malloc(EFS_SEGMENT_MAX_SIZE / 2 * 3);
    uint8_t *body = malloc((size_t)EFS_NUM_FRAGMENTS * (EFS_SEGMENT_PUT_HEADER + EFS_SEGMENT_MAX_SIZE / 2));
    uint8_t *cmd = malloc(2u + EFS_PACK_OBJECT_MAX_BYTES);
    struct efs_pack_switch *sw = calloc(1, sizeof(*sw));
    uint8_t *swire = malloc(1u + 19u + EFS_PACK_SWITCH_MAX * EFS_MD_PACK_SWITCH_MEMBER_BYTES);
    if (!rec || !refs || !image || !o || !frag || !body || !cmd || !sw || !swire) goto out;
    uint64_t id = 0, gen = 1;
    uint32_t skip = 0;
    int put_ok = 0;
    /* K255: the group's pause after a failed or degraded upload. When every
     * refusal said "full" it is one pass interval: packing is what makes that
     * member's room, and writers wait for it. */
    uint64_t pause = pk.interval_ms * 1000000ull;
    if (pause > PK_FAIL_BACKOFF_NS) pause = PK_FAIL_BACKOFF_NS;
    for (uint32_t attempt = 0;; attempt++) {
        id = pk_segment_id();
        memset(o, 0, sizeof(*o));
        for (uint32_t i = 0; i < n; i++)
            rec[i] = (struct efs_pack_record){.ino = files[i].c.ino, .inode_generation = files[i].c.inode_generation,
                .content_epoch = files[i].c.content_epoch,
                .record_generation = id ^ ((uint64_t)(i + 1) << 56) ^ files[i].c.ino,
                .len = (uint32_t)files[i].c.size, .data = files[i].data};
        size_t geometry;
        int brc = efs_pack_build(id, gen, group, rec, n, image, EFS_SEGMENT_MAX_SIZE, &geometry, refs);
        if (brc != EFS_OK) {
            efs_telemetry_log(0, "packer: segment g%u of %u files not built (rc=%d)\n", group, n, brc);
            goto out;
        }
        uint32_t flen = (uint32_t)geometry / 2;
        uint8_t *f[EFS_NUM_FRAGMENTS] = {frag, frag + flen, frag + 2 * flen};
        if (efs_encode_segment(image, geometry, geometry, f) != EFS_OK) goto out;
        struct efs_opid owner;
        pk_owner(group, term, &owner);
        owner.seq = id;
        uint32_t members = 0;
        efs_node_id_t dest[EFS_NUM_FRAGMENTS];
        if (pk_place(nodes, count, group, id, &skip, dest) < 0) {
            pk_back_off(group, PK_FAIL_BACKOFF_NS);
            goto out;
        }
        for (uint32_t i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            o->nodes[i] = dest[i];
            members |= 1u << (dest[i] - 1);
            efs_sum(f[i], flen, o->checksums[i]);
        }
        if (efs_pack_ledger_init(image, geometry, refs, n, &owner, members, flags, &o->ledger) != EFS_OK) goto out;
        size_t olen;
        cmd[0] = EFS_MD_CMD_PACK_ADMIT; cmd[1] = group;
        if (efs_pack_object_encode(o, cmd + 2, EFS_PACK_OBJECT_MAX_BYTES, &olen) != EFS_OK ||
            pk_propose(group, cmd, (uint32_t)(2 + olen)) != EFS_OK) {
            STAT_ADD(admit_errors, 1);
            pk_back_off(group, PK_FAIL_BACKOFF_NS);
            goto out;
        }
        server_pack_crash_point("admitted");
        /* The three fragments go out in parallel; all must be durable. */
        struct pk_put puts[EFS_NUM_FRAGMENTS];
        pthread_t pt[EFS_NUM_FRAGMENTS];
        int pstarted[EFS_NUM_FRAGMENTS] = {0};
        put_ok = 1;
        for (uint32_t i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            uint8_t *b = body + (size_t)i * (EFS_SEGMENT_PUT_HEADER + EFS_SEGMENT_MAX_SIZE / 2);
            memset(b, 0, EFS_SEGMENT_PUT_HEADER);
            b[0] = group; b[1] = (uint8_t)i;
            b[4] = (uint8_t)(geometry >> 24); b[5] = (uint8_t)(geometry >> 16);
            b[6] = (uint8_t)(geometry >> 8); b[7] = (uint8_t)geometry;
            wr64(b + 8, id); wr64(b + 16, gen);
            memcpy(b + 24, o->checksums[i], EFS_SUM_SIZE);
            memcpy(b + EFS_SEGMENT_PUT_HEADER, f[i], flen);
            puts[i] = (struct pk_put){nodes, count, o->nodes[i], b, EFS_SEGMENT_PUT_HEADER + flen, EFS_ERR_IO};
            pstarted[i] = i > 0 && pthread_create(&pt[i], NULL, pk_put_run, &puts[i]) == 0;
        }
        for (uint32_t i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            if (!pstarted[i]) pk_put_run(&puts[i]);
            else pthread_join(pt[i], NULL);
        }
        /* K34 for the packer: a live member's transient refusal (BUSY,
         * NOT_PRIMARY or AGAIN from its linearizable read of the object
         * admitted a moment ago, under load) is not a missing fragment. The
         * fragment is sent again before the segment is written degraded.
         * Found by tests/test_d4_progress.py under the parallel gate: one
         * NOT_PRIMARY from a follower wrote a degraded segment (put_errors=1)
         * and a rebuild of it a second later. */
        uint64_t put_deadline = pk_now_ns() + PK_PUT_RETRY_NS;
        for (uint32_t i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            int first = puts[i].rc;
            uint32_t tries = 0;
            uint64_t t_first = pk_now_ns();
            while (pk_put_transient(puts[i].rc) && pk_now_ns() < put_deadline) {
                usleep(PK_PUT_RETRY_US);
                puts[i].rc = pk_put_fragment(nodes, count, o->nodes[i], puts[i].body, puts[i].len);
                tries++;
            }
            if (tries)
                efs_telemetry_log(0, "packer: segment g%u id=%016llx gen=%llx fragment %u for node %u resent "
                        "after rc=%d: rc=%d tries=%u ms=%llu\n", group, (unsigned long long)id,
                        (unsigned long long)gen, i, o->nodes[i], first, puts[i].rc, tries,
                        (unsigned long long)((pk_now_ns() - t_first) / 1000000ull));
        }
        uint32_t nok = 0, missing = 0, refused = skip;
        for (uint32_t i = 0; i < EFS_NUM_FRAGMENTS; i++) {
            if (puts[i].rc != EFS_OK) { put_ok = 0; missing = i; refused |= 1u << (o->nodes[i] - 1); }
            else nok++;
            if (puts[i].rc != EFS_OK && puts[i].rc != EFS_ERR_QUOTA) pause = PK_FAIL_BACKOFF_NS;
        }
        /* K41: a destination that refused at write time is replaced by a live
         * spare: this admission is cancelled (its fragments are reclaimed as
         * any cancelled segment's) and the files are placed again, under a new
         * segment id, without the members that failed. */
        efs_node_id_t again[EFS_NUM_FRAGMENTS];
        if (!put_ok && efs_pack_destinations_skip(nodes, count, pk.s->id, id, refused, again) == EFS_OK) {
            for (uint32_t i = 0; i < EFS_NUM_FRAGMENTS; i++)
                if (puts[i].rc != EFS_OK)
                    efs_telemetry_log(0, "packer: segment g%u id=%016llx gen=%llx fragment %u for node %u not "
                            "acknowledged (rc=%d); %s\n", group, (unsigned long long)id,
                            (unsigned long long)gen, i, o->nodes[i], puts[i].rc,
                            attempt + 1 < PK_PLACE_ATTEMPTS ? "cancelled, placed again on live spares"
                                                            : "cancelled, attempts used up");
            pk_cancel(group, id, gen);
            if (attempt + 1 < PK_PLACE_ATTEMPTS) {
                STAT_ADD(spares, EFS_NUM_FRAGMENTS - nok);
                skip = refused;
                continue;
            }
            STAT_ADD(put_errors, 1);
            pk_back_off(group, pause);
            goto out;
        }
        /* K37: two fragments durable (each fsynced before its acknowledgement)
         * and the third not: the segment may hold files only once its degraded
         * mark is committed, so the rebuild on return restores the third. One
         * durable fragment, or no mark, cancels as before. */
        if (!put_ok && nok == EFS_NUM_FRAGMENTS - 1 &&
            server_segment_mark(group, id, gen, missing, EFS_PACK_DEGRADED_R_WRITE) == EFS_OK) {
            efs_telemetry_log(0, "packer: segment g%u id=%016llx gen=%llx written degraded: fragment %u "
                    "for node %u not acknowledged (rc=%d); marked for rebuild on return\n", group,
                    (unsigned long long)id, (unsigned long long)gen, missing, o->nodes[missing],
                    puts[missing].rc);
            STAT_ADD(put_errors, 1);
            STAT_ADD(degraded, 1);
            pk_back_off(group, pause);
            put_ok = 1;
        }
        break;
    }
    if (!put_ok) {
        STAT_ADD(put_errors, 1);
        /* A member is unreachable (possibly down before the heartbeat
         * says so). Retrying every pass would keep failing and push
         * this node's peer-connection cooldown for that member past its
         * return, starving foreground traffic to it: back off. */
        pk_back_off(group, pause);
        pk_cancel(group, id, gen);
        goto out;
    }
    STAT_ADD(segments, 1);
    server_pack_crash_point("uploaded");
    for (uint32_t off = 0; off < n; off += EFS_PACK_SWITCH_MAX) {
        uint32_t m = n - off < EFS_PACK_SWITCH_MAX ? n - off : EFS_PACK_SWITCH_MAX;
        sw->group = group; sw->segment_id = id; sw->segment_generation = gen; sw->count = m;
        for (uint32_t i = 0; i < m; i++) {
            sw->members[i].ino = files[off + i].c.ino;
            sw->members[i].inode_generation = files[off + i].c.inode_generation;
            memcpy(sw->members[i].source_digest, files[off + i].c.source_digest, EFS_HASH_SIZE);
            sw->members[i].ref = refs[off + i];
        }
        size_t wl;
        swire[0] = EFS_MD_CMD_PACK_SWITCH;
        if (efs_pack_switch_encode(sw, swire + 1, 19u + EFS_PACK_SWITCH_MAX * EFS_MD_PACK_SWITCH_MEMBER_BYTES, &wl) != EFS_OK)
            break;
        (void)pk_propose(group, swire, (uint32_t)(1 + wl));
    }
    server_pack_crash_point("switched");
    /* Whatever did not switch stays a candidate; the rest are done. The
     * ledger, not the proposal verdict, says which members became live. */
    struct efs_pack_object *cur = calloc(1, sizeof(*cur));
    struct efs_kv *kv = server_raft_host_kv();
    if (cur && kv && efs_pack_object_get(kv, group, id, gen, cur) == EFS_OK) {
        for (uint32_t i = 0; i < n; i++) {
            unsigned at;
            if (efs_pack_ledger_slot(&cur->ledger, &refs[i], &at) == EFS_OK &&
                cur->ledger.state[at] == EFS_PACK_LIVE) {
                if (done) done[(*ndone)++] = (struct pk_entry){files[i].epoch, files[i].c.ino,
                                                               files[i].c.inode_generation, files[i].stamp};
                live_total++;
            }
        }
    }
    free(cur);
    /* Members that could not switch are pending until cancelled. */
    if (live_total < n) pk_cancel(group, id, gen);
    STAT_ADD(files_packed, live_total);
    STAT_ADD(files_cancelled, n - live_total);
out:
    free(rec); free(refs); free(image); free(o); free(frag); free(body); free(cmd); free(sw); free(swire);
    return live_total;
}

/* ---- compaction: copy survivors of mostly-dead segments forward ---- */
#define PK_COMPACT_MAX 64u
#define PK_SMALL_BYTES (8u * 1024u)   /* underfilled: merged with other small ones */
struct pk_seg {
    struct efs_pack_object o;
    double score;
    int holes;
};
/* Compaction priority, higher first: favour tiny holes (a high live
 * fraction) and cold segments (compacted output, or older than the cold
 * age; segment ids carry their creation time, modulo 2^56 ns). A cluster
 * left idle long enough compacts every holed segment in this order. */
static double pk_compact_priority(uint64_t live_bytes, uint64_t total_bytes, uint64_t age_ns, int cold_flag)
{
    double live = total_bytes ? (double)live_bytes / (double)total_bytes : 0;
    double cold = cold_flag || !pk.compact_cold_ns ? 1.0 : (double)age_ns / (double)pk.compact_cold_ns;
    if (cold > 1.0) cold = 1.0;
    return 0.5 * live + 0.5 * cold;
}
static uint64_t pk_segment_age_ns(uint64_t segment_id, uint64_t now_ns)
{
    const uint64_t m = (1ull << 56) - 1;
    return ((now_ns & m) - (segment_id >> 8)) & m;
}
/* A segment with a record that cannot move (its file open or changed), one
 * that cannot be read, or a lone underfilled one with nothing to merge with is
 * passed over for PK_STUCK_PERIODS idle periods, so the candidates ranked below
 * it get their turn; then it is tried again. This is a reclaim schedule: while
 * the cluster stays idle, such a segment is reclaimed up to that long, plus the
 * wait for the next batch, after its file closes. */
#define PK_STUCK_PERIODS 10u
static int pk_stuck_cmp(const void *a, const void *b)
{
    const struct pk_stuck *x = a, *y = b;
    return x->id < y->id ? -1 : x->id > y->id;
}
static void pk_stuck_add(uint8_t group, const uint64_t *ids, uint32_t n, uint64_t now)
{
    uint32_t gi = pk_gi(group), sorted = pk.g[gi].nstuck;
    uint64_t until = now + PK_STUCK_PERIODS * pk.compact_idle_ns;
    for (uint32_t i = 0; i < n; i++) {
        struct pk_stuck key = {ids[i], until}, *v = pk.g[gi].stuck;
        struct pk_stuck *at = sorted ? bsearch(&key, v, sorted, sizeof(key), pk_stuck_cmp) : NULL;
        if (at) { at->until = until; continue; }
        if (pk.g[gi].nstuck == pk.g[gi].stuck_cap) {
            uint32_t cap = pk.g[gi].stuck_cap ? 2 * pk.g[gi].stuck_cap : 2 * PK_COMPACT_MAX;
            v = realloc(v, (size_t)cap * sizeof(*v));
            if (!v) break; /* the rest are looked at again next pass */
            pk.g[gi].stuck = v;
            pk.g[gi].stuck_cap = cap;
        }
        v[pk.g[gi].nstuck++] = key;
    }
    /* Expired entries leave here, so retired segments do not accumulate. */
    uint32_t kept = 0;
    for (uint32_t i = 0; i < pk.g[gi].nstuck; i++)
        if (pk.g[gi].stuck[i].until > now) pk.g[gi].stuck[kept++] = pk.g[gi].stuck[i];
    pk.g[gi].nstuck = kept;
    if (kept) qsort(pk.g[gi].stuck, kept, sizeof(pk.g[gi].stuck[0]), pk_stuck_cmp);
}
/* The whole index is scanned; the PK_COMPACT_MAX best candidates are kept:
 * every segment with a hole, and underfilled ones (merged together). */
struct pk_cscan { struct pk_seg *s; uint32_t n, small; uint64_t now; const struct pk_stuck *stuck; uint32_t nstuck;
                  struct efs_pack_object tmp; };
static int pk_cscan_cb(void *u, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    struct pk_cscan *c = u;
    if (kl != EFS_PACK_OBJECT_KEY_BYTES || k[2] != EFS_KV_KIND_PACK_SEGMENT) return 0;
    if (efs_pack_object_decode(v, vl, &c->tmp) != EFS_OK || c->tmp.ledger.phase != EFS_PACK_ACTIVE) return 0;
    struct efs_pack_ledger_usage u2;
    efs_pack_ledger_usage(&c->tmp.ledger, &u2);
    if (u2.pending || !u2.live) return 0;
    int holes = u2.dead_bytes > 0;
    int small = u2.live_bytes < PK_SMALL_BYTES;
    if (!holes && !small) return 0;
    struct pk_stuck key = {c->tmp.ledger.segment_id, 0};
    const struct pk_stuck *st = c->nstuck ? bsearch(&key, c->stuck, c->nstuck, sizeof(key), pk_stuck_cmp) : NULL;
    if (st && st->until > c->now) return 0;
    double score = pk_compact_priority(u2.live_bytes, u2.total_bytes,
                                       pk_segment_age_ns(c->tmp.ledger.segment_id, c->now),
                                       (c->tmp.ledger.flags & EFS_PACK_LEDGER_F_COLD) != 0);
    uint32_t at = c->n;
    if (c->n == PK_COMPACT_MAX) { /* replace the weakest kept candidate */
        at = 0;
        for (uint32_t i = 1; i < c->n; i++) if (c->s[i].score < c->s[at].score) at = i;
        if (c->s[at].score >= score) return 0;
        c->small -= !c->s[at].holes;
    } else {
        c->n++;
    }
    c->s[at].o = c->tmp;
    c->s[at].score = score;
    c->s[at].holes = holes;
    c->small += !holes;
    return 0;
}
/* Fragmentation summary over a group's active segments, logged with the
 * backlog count: how much of the packed bytes are dead, and how many
 * segments compaction would take (holes) or merge (small). */
struct pk_fsum { uint64_t segs, live, dead, total, holes, small; struct efs_pack_object tmp; };
static int pk_fsum_cb(void *u, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    struct pk_fsum *f = u;
    if (kl != EFS_PACK_OBJECT_KEY_BYTES || k[2] != EFS_KV_KIND_PACK_SEGMENT) return 0;
    if (efs_pack_object_decode(v, vl, &f->tmp) != EFS_OK || f->tmp.ledger.phase != EFS_PACK_ACTIVE) return 0;
    struct efs_pack_ledger_usage u2;
    efs_pack_ledger_usage(&f->tmp.ledger, &u2);
    f->segs++;
    f->live += u2.live_bytes;
    f->dead += u2.dead_bytes;
    f->total += u2.total_bytes;
    if (u2.live && u2.dead_bytes) f->holes++;
    else if (u2.live && u2.live_bytes < PK_SMALL_BYTES) f->small++;
    return 0;
}
static int pk_seg_cmp(const void *a, const void *b)
{
    const struct pk_seg *x = a, *y = b;
    return x->score < y->score ? 1 : x->score > y->score ? -1 : 0;
}
static int pk_get_segfrag(const struct efs_node *nodes, uint32_t count, const struct efs_pack_object *o,
                          uint32_t fi, uint8_t *out, uint32_t len)
{
    uint32_t id = o->nodes[fi], group = o->ledger.publication_group;
    uint8_t sum[EFS_SUM_SIZE];
    int rc;
    if (id == pk.s->id) {
        rc = server_segment_read(pk.s, group, o->ledger.segment_id, o->ledger.segment_generation,
                                 fi, len, out, sum);
    } else {
        const struct efs_node *n = pk_node(nodes, count, id);
        if (!n) return EFS_ERR_IO;
        struct efs_conn *pc = server_peer_conn_get(n->addr, n->port);
        if (!pc) return EFS_ERR_NET;
        uint8_t req[EFS_SEGMENT_GET_HEADER] = {0};
        req[0] = (uint8_t)group; req[1] = (uint8_t)fi;
        uint32_t g = o->ledger.geometry;
        req[4] = (uint8_t)(g >> 24); req[5] = (uint8_t)(g >> 16); req[6] = (uint8_t)(g >> 8); req[7] = (uint8_t)g;
        wr64(req + 8, o->ledger.segment_id); wr64(req + 16, o->ledger.segment_generation);
        uint8_t type;
        void *reply = NULL;
        uint32_t rlen = 0;
        if (efs_conn_send_msg(pc, EFS_MSG_GET_SEGMENT, req, sizeof(req)) ||
            efs_conn_recv_msg(pc, &type, &reply, &rlen)) {
            server_peer_conn_drop(n->addr, n->port, pc);
            free(reply);
            return EFS_ERR_NET;
        }
        server_peer_conn_release(n->addr, n->port, pc);
        const uint8_t *r = reply;
        rc = type == EFS_MSG_GET_SEGMENT_REPLY && rlen == EFS_SEGMENT_GET_REPLY + len &&
             !r[0] && !r[1] && !r[2] && !r[3] ? EFS_OK : EFS_ERR_IO;
        if (rc == EFS_OK) { memcpy(sum, r + 8, EFS_SUM_SIZE); memcpy(out, r + EFS_SEGMENT_GET_REPLY, len); }
        free(reply);
    }
    if (rc != EFS_OK) return rc;
    uint8_t h[EFS_SUM_SIZE];
    efs_sum(out, len, h);
    return memcmp(h, o->checksums[fi], EFS_SUM_SIZE) || memcmp(sum, o->checksums[fi], EFS_SUM_SIZE)
           ? EFS_ERR_CHECKSUM : EFS_OK;
}
/* Any two of the three fragments; the image is validated once, into *view.
 * work: PK_SEG_WORK bytes; the image is its first EFS_SEGMENT_MAX_SIZE. */
static int pk_read_segment(const struct efs_node *nodes, uint32_t count, const struct efs_pack_object *o,
                           uint8_t *work, struct efs_pack_view *view)
{
    uint32_t g = o->ledger.geometry, flen = g / 2;
    if (g > EFS_SEGMENT_MAX_SIZE) return EFS_ERR_DECODE;
    uint8_t *image = work, *buf = work + EFS_SEGMENT_MAX_SIZE;
    uint8_t *f[EFS_NUM_FRAGMENTS] = {buf, buf + flen, buf + 2 * flen};
    int have[EFS_NUM_FRAGMENTS] = {0}, n = 0;
    for (uint32_t fi = 0; fi < EFS_NUM_FRAGMENTS && n < 2; fi++)
        if (pk_get_segfrag(nodes, count, o, fi, f[fi], flen) == EFS_OK) { have[fi] = 1; n++; }
    int a = -1, b = -1, missing = -1;
    for (int i = 0; i < EFS_NUM_FRAGMENTS; i++) {
        if (!have[i]) { if (missing < 0) missing = i; }
        else if (a < 0) a = i; else if (b < 0) b = i;
    }
    int rc = n == 2 && missing >= 0 ? efs_decode_segment(f, g, a, b, missing, image, g) : EFS_ERR_DECODE;
    if (rc == EFS_OK) rc = efs_pack_view_open(image, g, view);
    return rc;
}
/* A counted source read failure must be diagnosable after the fixture is
 * stopped. Keep the counter unchanged; bound text even during an outage. */
static void pk_read_failure(const char *kind, uint8_t group, uint64_t object,
                             uint64_t generation, int rc)
{
    static uint64_t noted;
    uint64_t n = __atomic_add_fetch(&noted, 1, __ATOMIC_RELAXED);
    if (n <= 256 || !(n % 1024))
        efs_telemetry_log(0, "packer: %s-read g%u object=%016llx generation=%llx rc=%d failure=%llu\n",
                kind, group, (unsigned long long)object, (unsigned long long)generation,
                rc, (unsigned long long)n);
}

/* K105: a candidate whose fragments cannot be read is no read error when the
 * file was unlinked or republished after the pass read its metadata: reclaim
 * removes the fragments of a dead inode or a superseded generation. The
 * metadata is checked after the failed read (death precedes reclaim), so a
 * file still live and unchanged keeps counting. The candidate key stays; the
 * next scan drops it. */
static int pk_candidate_gone(struct efs_kv *kv, const struct efs_pack_candidate *c, int rc)
{
    static uint64_t noted;
    if (efs_meta_pack_candidate_alive(kv, c) != EFS_ERR_STALE) return 0;
    uint64_t n = __atomic_add_fetch(&noted, 1, __ATOMIC_RELAXED);
    if (n <= 256 || !(n % 1024))
        efs_telemetry_log(0, "packer: candidate-gone ino=%016llx read_rc=%d gone=%llu\n",
                (unsigned long long)c->ino, rc, (unsigned long long)n);
    return 1;
}

/* One output segment. Returns the records moved; *passed counts the
 * candidates newly passed over, which is progress too: the next pass ranks
 * others in their place. */
static uint32_t pk_compact(struct efs_kv *kv, uint8_t group, uint64_t term,
                           const struct efs_node *nodes, uint32_t count, uint32_t *passed)
{
    uint32_t moved = 0, npassed = 0;
    uint64_t pass_over[PK_COMPACT_MAX];
    *passed = 0;
    struct pk_cscan sc;
    memset(&sc, 0, sizeof(sc));
    sc.now = pk_now_ns();
    sc.stuck = pk.g[pk_gi(group)].stuck;
    sc.nstuck = pk.g[pk_gi(group)].nstuck;
    sc.s = calloc(PK_COMPACT_MAX, sizeof(struct pk_seg));
    struct pk_file *files = calloc(EFS_PACK_MAX_RECORDS, sizeof(*files));
    /* One source image at a time (its live records are copied out before
     * the next is read), and the copies, which the output segment bounds,
     * in one block after it: see PK_SEG_WORK. */
    uint8_t *work = malloc(PK_SEG_WORK + EFS_SEGMENT_MAX_SIZE), *data;
    uint32_t nfiles = 0, used = EFS_PACK_HEADER_BYTES + EFS_HASH_SIZE, data_used = 0;
    if (!sc.s || !files || !work) goto out;
    data = work + PK_SEG_WORK;
    uint32_t anchor = efs_pack_group_anchor(group);
    uint8_t prefix[3] = {(uint8_t)(anchor >> 8), (uint8_t)anchor, EFS_KV_KIND_PACK_SEGMENT};
    if (efs_kv_lsm_scan_yield(kv, prefix, 3, 128, pk_cscan_cb, &sc) < 0 || !sc.n) goto out;
    /* A lone underfilled segment has nothing to merge with. */
    if (sc.n == 1 && sc.small == 1) goto out;
    qsort(sc.s, sc.n, sizeof(sc.s[0]), pk_seg_cmp);
    struct efs_pack_candidate *c = calloc(1, sizeof(*c));
    if (!c) goto out;
    uint32_t used_segs = 0, last_used = 0;
    for (uint32_t si = 0; si < sc.n && nfiles < EFS_PACK_MAX_RECORDS; si++) {
        const struct efs_pack_object *o = &sc.s[si].o;
        /* Whole or not at all: a source copied in part frees nothing until
         * its last record has moved, and one that cannot fit is not read. */
        struct efs_pack_ledger_usage use;
        efs_pack_ledger_usage(&o->ledger, &use);
        if (nfiles + use.live > EFS_PACK_MAX_RECORDS ||
            used + use.live * EFS_PACK_RECORD_BYTES + use.live_bytes > EFS_SEGMENT_MAX_SIZE) continue;
        struct efs_pack_view view;
        int read_rc = pk_read_segment(nodes, count, o, work, &view);
        if (read_rc != EFS_OK) {
            pk_read_failure("segment", group, o->ledger.segment_id,
                            o->ledger.segment_generation, read_rc);
            STAT_ADD(read_errors, 1);
            pass_over[npassed++] = o->ledger.segment_id;
            continue;
        }
        uint32_t before = nfiles, used_before = used, data_before = data_used;
        /* Validated once by pk_read_segment; each record is checked against it. */
        for (uint32_t r = 0; r < view.count && nfiles < EFS_PACK_MAX_RECORDS; r++) {
            struct efs_pack_ref ref;
            unsigned at;
            if (efs_pack_view_record_at(&view, r, &ref) != EFS_OK ||
                efs_pack_ledger_slot(&o->ledger, &ref, &at) != EFS_OK ||
                o->ledger.state[at] != EFS_PACK_LIVE) continue;
            /* The file must still point at exactly this record. */
            uint8_t x[EFS_PACK_REF_BYTES], y[EFS_PACK_REF_BYTES];
            if (efs_meta_pack_candidate(kv, ref.ino, ref.inode_generation, c) != EFS_OK ||
                c->base.coding_profile_id != EFS_META_PROFILE_PACK || c->ndelta || !c->nlink ||
                efs_pack_ref_encode(&c->base.packed, x) != EFS_OK ||
                efs_pack_ref_encode(&ref, y) != EFS_OK || memcmp(x, y, sizeof(x)) ||
                efs_lease_any(kv, ref.ino, ref.inode_generation) != 0) continue;
            struct pk_file *f = &files[nfiles];
            f->c = *c;
            f->c.size = ref.len;
            f->data = data + data_used; /* used bounds data_used + ref.len below the segment size */
            data_used += ref.len;
            memcpy(f->data, work + ref.offset, ref.len);
            /* D25: copy the record's visible bytes only; a clipped or
             * fenced tail is zero in the compacted record. */
            if (c->base_visible < ref.len)
                memset(f->data + c->base_visible, 0, ref.len - c->base_visible);
            used += EFS_PACK_RECORD_BYTES + ref.len;
            nfiles++;
        }
        /* Every live record or none: one that cannot move (open, changed, gone
         * since the scan) keeps the segment, so copying the others would only add
         * dead bytes. */
        if (nfiles - before == use.live) { used_segs++; last_used = si; }
        else {
            nfiles = before; used = used_before; data_used = data_before;
            pass_over[npassed++] = o->ledger.segment_id;
        }
    }
    free(c);
    /* Worth a copy: it frees a segment with holes, or merges at least two
     * underfilled ones. Scheduled maintenance: no packing tokens. */
    int worth = used_segs >= 2 || (used_segs == 1 && sc.s[last_used].holes);
    if (!worth && used_segs == 1) pass_over[npassed++] = sc.s[last_used].o.ledger.segment_id;
    if (nfiles && worth) {
        qsort(files, nfiles, sizeof(*files), pk_file_cmp);
        moved = pk_segment(group, term, nodes, count, files, nfiles, NULL, NULL, EFS_PACK_LEDGER_F_COLD);
        STAT_ADD(compacted, moved);
        efs_telemetry_log(0, "packer: compact group=%u sources=%u moved=%u/%u\n", group, used_segs, moved, nfiles);
    }
out:
    if (npassed) pk_stuck_add(group, pass_over, npassed, sc.now);
    *passed = npassed;
    free(work); /* every files[].data points into it */
    free(files);
    free(sc.s);
    return moved;
}
/* One batch: up to `want` passes while they move records or pass candidates
 * over, bounded in time. Returns the passes that did. A batch also stops after
 * compact_batch_budget_ns of work, so a large idle batch spends at most that
 * much of each idle period. */
static uint32_t pk_compact_batch(struct efs_kv *kv, uint8_t group, uint64_t term, const struct efs_node *nodes,
                                 uint32_t count, uint32_t want, uint32_t req)
{
    uint32_t built = 0, passed;
    uint64_t batch_start = pk_now_ns();
    for (; built < want && !__atomic_load_n(&pk.stop, __ATOMIC_ACQUIRE); built++) {
        if (built && pk_now_ns() - batch_start > pk.compact_batch_budget_ns) break;
        /* A failed or degraded segment write, in this pass's packing or in this
         * batch, backs the group off: no further segment until then. */
        if (pk_now_ns() < pk_backoff_until(group)) break;
        if (!pk_compact(kv, group, term, nodes, count, &passed) && !passed) {
            if (req && pk_now_ns() >= pk_backoff_until(group))
                __atomic_store_n(&pk.g[pk_gi(group)].compact_req, 0, __ATOMIC_RELEASE);
            break;
        }
    }
    return built;
}

/* ---- backfill: index small files written before the packer ---- */
struct pk_inos { efs_ino_t *v; uint32_t n, cap; };
static int pk_inos_cb(void *u, const uint8_t *k, uint32_t kl, const uint8_t *v, uint32_t vl)
{
    struct pk_inos *a = u;
    (void)v; (void)vl;
    if (kl != 11 || k[2] != EFS_KV_KIND_INODE) return 0;
    if (a->n == a->cap) {
        uint32_t cap = a->cap ? a->cap * 2 : 1024;
        efs_ino_t *nv = realloc(a->v, cap * sizeof(*nv));
        if (!nv) return 1;
        a->v = nv; a->cap = cap;
    }
    a->v[a->n++] = rd64(k + 3);
    return 0;
}
static int pk_index_flush(uint8_t group, struct efs_pack_index_item *items, uint32_t n,
                          uint32_t next_shard, int done)
{
    uint8_t *cmd = malloc(9u + 24u * n);
    if (!cmd) return EFS_ERR_NOMEM;
    cmd[0] = EFS_MD_CMD_PACK_INDEX; cmd[1] = group;
    cmd[2] = (uint8_t)(n >> 8); cmd[3] = (uint8_t)n;
    cmd[4] = (uint8_t)(next_shard >> 24); cmd[5] = (uint8_t)(next_shard >> 16);
    cmd[6] = (uint8_t)(next_shard >> 8); cmd[7] = (uint8_t)next_shard; cmd[8] = done ? 1 : 0;
    for (uint32_t i = 0; i < n; i++) {
        wr64(cmd + 9 + 24 * i, items[i].epoch); wr64(cmd + 17 + 24 * i, items[i].ino);
        wr64(cmd + 25 + 24 * i, items[i].inode_generation);
    }
    int rc = pk_propose(group, cmd, 9u + 24u * n);
    free(cmd);
    if (rc == EFS_OK) STAT_ADD(backfilled, n);
    return rc;
}
static void pk_backfill(struct efs_kv *kv, uint8_t group)
{
    uint32_t next = 0;
    int done = 0;
    if (efs_meta_pack_backfill_cursor(kv, group, &next, &done) != EFS_OK || done) return;
    struct efs_pack_index_item *items = calloc(EFS_PACK_INDEX_MAX, sizeof(*items));
    struct efs_pack_candidate *c = calloc(1, sizeof(*c));
    struct pk_inos a = {0};
    uint32_t n = 0, end = next + pk.backfill_shards;
    if (end > EFS_KV_SHARD_MASK + 1u) end = EFS_KV_SHARD_MASK + 1u;
    if (!items || !c) goto out;
    for (uint32_t s = next; s < end; s++) {
        if (efs_raft_shard_group(s) != group) continue;
        uint8_t prefix[3] = {(uint8_t)(s >> 8), (uint8_t)s, EFS_KV_KIND_INODE};
        a.n = 0;
        if (efs_kv_lsm_scan_yield(kv, prefix, 3, 4096, pk_inos_cb, &a) < 0) goto out;
        for (uint32_t i = 0; i < a.n; i++) {
            struct efs_meta_row row;
            if (efs_meta_apply_get_inode(kv, a.v[i], &row) != EFS_OK || !S_ISREG(row.mode)) continue;
            if (efs_meta_pack_candidate(kv, a.v[i], row.generation, c) != EFS_OK) continue;
            if (!c->nlink || !c->size || c->size > EFS_PACK_THRESHOLD || (c->active_lanes & ~1ull) ||
                c->base.coding_profile_id != EFS_META_PROFILE_K2F1) continue;
            items[n++] = (struct efs_pack_index_item){c->mtime / 1000000000ull / efs_pack_epoch_s(),
                                                      c->ino, c->inode_generation};
            if (n == EFS_PACK_INDEX_MAX) {
                /* The cursor stays at this shard until its last batch. */
                if (pk_index_flush(group, items, n, s, 0) != EFS_OK) goto out;
                n = 0;
            }
        }
    }
    (void)pk_index_flush(group, items, n, end, end > EFS_KV_SHARD_MASK);
    if (end > EFS_KV_SHARD_MASK)
        efs_telemetry_log(0, "packer: backfill group=%u complete, %llu files indexed\n", group,
                (unsigned long long)__atomic_load_n(&pk.st.backfilled, __ATOMIC_RELAXED));
out:
    free(a.v);
    free(items);
    free(c);
}

#define PK_SEGMENTS_MAX 32u
struct pk_job {
    uint32_t start, end, n, ndone;
    uint8_t group;
    uint64_t term;
    const struct efs_node *nodes;
    uint32_t count;
    struct pk_file *files;
    struct pk_entry *done;
};
static void *pk_job_run(void *arg)
{
    struct pk_job *j = arg;
    j->ndone = 0;
    (void)pk_segment(j->group, j->term, j->nodes, j->count, j->files, j->n, j->done, &j->ndone, 0);
    return NULL;
}

/* Compaction schedule: output segments to build in this pass.
 * - Idle: once the cluster has not been busy for compact_idle_ns, a batch
 *   of compact_idle_segs (at most compact_batch_budget_ns of work) every
 *   compact_idle_ns while it stays idle (reads
 *   are not commits, so a read-only cluster counts as idle).
 * - Daily: inside [compact_daily_start, +compact_daily_min) UTC, a larger
 *   batch every pass, but only while the cluster is not busy.
 * Busy: nothing; the idle clock restarts. */
static uint32_t pk_compact_due(int busy, uint64_t now, uint64_t *idle_since, uint64_t *last_batch,
                               uint32_t minute_of_day)
{
    if (busy) { *idle_since = 0; return 0; }
    if (!*idle_since) *idle_since = now;
    uint32_t end = pk.compact_daily_start + pk.compact_daily_min;
    int daily = pk.compact_daily_min &&
                (minute_of_day >= pk.compact_daily_start ? minute_of_day < end : minute_of_day + 1440 < end);
    if (daily) return pk.segments_per_pass;
    if (now - *idle_since >= pk.compact_idle_ns && now - *last_batch >= pk.compact_idle_ns) {
        *last_batch = now;
        return pk.compact_idle_segs;
    }
    return 0;
}
static uint32_t pk_minute_of_day(void)
{
    time_t t = time(NULL);
    struct tm tm;
    gmtime_r(&t, &tm);
    return (uint32_t)(tm.tm_hour * 60 + tm.tm_min);
}

struct pk_ctx {
    struct efs_kv *kv;
    uint8_t group;
    uint32_t anchor;
    uint8_t prefix[3];
    uint64_t now, min_age;
    struct pk_file *files;
    int bad;
    uint32_t bad_vl;
};
static int pk_op_chunk(void *u, const struct pk_cur *from, struct pk_entry *e, uint32_t max, uint32_t *n,
                       struct pk_cur *last, int *end)
{
    struct pk_ctx *c = u;
    struct pk_chunk ch = {e, 0, max, 0, 0, 0};
    uint8_t start[EFS_PACK_CANDIDATE_KEY_BYTES], resume[EFS_KV_KEY_MAX];
    uint32_t slen = 0, rl = 0;
    if (from->set) {
        if (efs_pack_candidate_key(c->anchor, from->epoch, from->ino, start) != EFS_OK) return -1;
        slen = sizeof(start);
    }
    int rc = efs_kv_lsm_scan_work(c->kv, c->prefix, 3, slen ? start : NULL, slen, max, pk_scan_cb, &ch, resume, &rl);
    *n = ch.n;
    *end = 0;
    last->set = 0;
    if (ch.bad) { c->bad = 1; c->bad_vl = ch.bad_vl; return -1; }
    if (ch.over) return -1;
    if (rc < 0) return -1;
    if (rc == 0) *end = 1;
    else if (rl == EFS_PACK_CANDIDATE_KEY_BYTES && resume[2] == EFS_KV_KIND_PACK_CANDIDATE) {
        if (rd64(resume + 3) == EFS_PACK_CURSOR_EPOCH) *end = 1;
        else pk_cur_after(last, rd64(resume + 3), rd64(resume + 11));
    }
    return pk_chunk_stuck(*n, *end, last) ? -1 : 0;
}
static int pk_op_verdict(void *u, const struct pk_entry *e, uint32_t slot)
{
    struct pk_ctx *c = u;
    struct pk_file *f = &c->files[slot];
    int rc = efs_meta_pack_candidate(c->kv, e->ino, e->gen, &f->c);
    int never = rc == EFS_ERR_STALE || (rc == EFS_OK &&
        (!S_ISREG(f->c.mode) || !f->c.nlink || !f->c.size || f->c.size > EFS_PACK_THRESHOLD ||
         (f->c.base.coding_profile_id != EFS_META_PROFILE_K2F1 &&
          !(f->c.base.coding_profile_id == EFS_META_PROFILE_PACK && f->c.ndelta)) ||
         (f->c.active_lanes & ~1ull) ||
         efs_raft_shard_group(efs_kv_lane_shard(f->c.ino, 0)) != c->group));
    if (never) {
        if (getenv("EFS_PACK_DBG"))
            efs_telemetry_log(0, "packer: drop ino=%llu rc=%d mode=%o nlink=%u size=%llu profile=%u ndelta=%u lanes=%llx\n",
                    (unsigned long long)e->ino, rc, f->c.mode, f->c.nlink,
                    (unsigned long long)f->c.size, f->c.base.coding_profile_id, f->c.ndelta,
                    (unsigned long long)f->c.active_lanes);
        return PK_NEVER;
    }
    if (rc != EFS_OK) return PK_SKIP;
    if (f->c.mtime + c->min_age > c->now) return PK_YOUNG;
    if (efs_lease_any(c->kv, f->c.ino, f->c.inode_generation) != 0) return PK_OPEN;
    f->epoch = e->epoch;
    f->stamp = e->stamp;
    f->order = slot;
    return PK_KEEP;
}
static int pk_op_probe(void *u, uint64_t epoch, efs_ino_t ino, uint64_t *gen, uint64_t *stamp)
{
    struct pk_ctx *c = u;
    uint8_t key[EFS_PACK_CANDIDATE_KEY_BYTES], val[EFS_PACK_CANDIDATE_VAL_BYTES];
    uint32_t vl = sizeof(val);
    if (efs_pack_candidate_key(c->anchor, epoch, ino, key) != EFS_OK) return EFS_ERR_INVAL;
    int rc = efs_kv_get(c->kv, key, sizeof(key), val, &vl);
    if (rc != EFS_OK) return rc;
    if (vl != EFS_PACK_CANDIDATE_VAL_BYTES) return EFS_ERR_INVAL;
    *gen = rd64(val);
    *stamp = rd64(val + 8);
    return EFS_OK;
}
static uint64_t pk_op_weight(void *u, uint32_t slot)
{
    struct pk_ctx *c = u;
    return EFS_PACK_RECORD_BYTES + c->files[slot].c.size;
}
static int pk_op_superseded(void *u, const struct pk_entry *e, uint32_t slot)
{
    struct pk_ctx *c = u;
    return pk_key_superseded(pk_op_probe, c, e, c->files[slot].c.mtime / 1000000000ull / efs_pack_epoch_s());
}
/* K147: a file is a candidate only after min_age of quiet, so create rate x min_age x ~41 KiB per
 * member (each tiny file holds a 68 KiB fragment on three members) cannot be packed and filled a
 * 4 G quota (D4: 1000 creates/s, 60 s). Past space_start the age shrinks linearly to 0 at
 * space_full; open files stay out through the lease check. */
static uint64_t pk_min_age(double used_frac)
{
    if (used_frac <= pk.space_start) return pk.min_age_ns;
    if (used_frac >= pk.space_full) return 0;
    return (uint64_t)((double)pk.min_age_ns * (pk.space_full - used_frac) / (pk.space_full - pk.space_start));
}
/* One pass over a group. Returns 1 (pk_more) when the pass stopped on a work bound or left kept
 * files unattempted, packed something and the bucket holds a segment's worth, so the group runs
 * again at once. It returns 0, and the group waits its interval (pk_next_run), when every file it
 * attempted failed, or when it read the index end and packed nothing (the end rule: that pass
 * closes the lap). One pass reads at most PK_SKIP_BUDGET (16,384) keys, in at most 16 chunks of
 * 1,024 (deleted keys count), a few times the 4,096 the old pass scanned but no more than a lap
 * can ask of it; its cost grows with the keys it reads, not with the index. */
static int pk_group(uint8_t group, uint64_t term)
{
    if (pk_now_ns() < pk_backoff_until(group)) return 0;
    struct efs_kv *kv = server_raft_host_kv();
    if (!kv) return 0;
    EFS_NODE_TABLE(nodes);
    uint32_t count;
    if (!nodes) return 0;
    pthread_mutex_lock(&pk.s->lock);
    count = pk.s->node_count;
    memcpy(nodes, pk.s->nodes, count * sizeof(nodes[0]));
    pthread_mutex_unlock(&pk.s->lock);
    /* K41: every liveness signal this leader has, not the heartbeat's
     * mark alone: the peer pool's connect cooldown, and the group's voters
     * that stopped acknowledging this leader's AppendEntries. Each counts
     * a member as down for this pass; pk_place then probes the rest. */
    {
        uint32_t quiet = server_raft_host_unresponsive_voters(group);
        for (uint32_t i = 0; i < count; i++) {
            efs_node_id_t id = nodes[i].id;
            if (!id || id > EFS_MAX_NODES || id == pk.s->id || nodes[i].down_until_ms) continue;
            if ((quiet & (1u << (id - 1))) || server_peer_is_down(nodes[i].addr, nodes[i].port))
                nodes[i].down_until_ms = 1;
        }
    }
#if EFS_FAULTS
    /* K37 tests: EFS_FAULT_PACK_PLACE_DOWN=<node id> places segments on
     * that node even while the heartbeat marks it down, as in the window
     * before a stopped member is detected: its PUT fails and the segment
     * is written with two fragments. */
    {
        const char *pd = getenv("EFS_FAULT_PACK_PLACE_DOWN");
        uint32_t want = pd ? (uint32_t)strtoul(pd, NULL, 10) : 0;
        for (uint32_t i = 0; want && i < count; i++)
            if (nodes[i].id == want) nodes[i].down_until_ms = 0;
    }
#endif
    /* K28/W151 (D38): segments are data and live on the data ring, three
     * distinct live members per segment (efs_pack_destinations, keyed by
     * the segment id in pk_segment), not on the group's voters. A member
     * that hosts no replica checks PUT and reclaim with a remote
     * linearizable read (server_raft_host_pack_object). */
    {
        efs_node_id_t probe[EFS_NUM_FRAGMENTS];
        if (efs_pack_destinations(nodes, count, pk.s->id, 0, probe) != EFS_OK) {
            pk_abandon(kv, group, term);
            return 0; /* not enough live members to place a segment */
        }
    }
    pk_abandon(kv, group, term);
    pk_backfill(kv, group);

    struct pk_file *files = calloc(PK_SCAN_MAX, sizeof(*files));
    struct pk_entry *keep = calloc(PK_SCAN_MAX, sizeof(*keep));
    /* drop: unindex list, then per-segment done lists for the jobs. */
    struct pk_entry *drop = calloc(PK_SCAN_MAX + (size_t)PK_SEGMENTS_MAX * EFS_PACK_MAX_RECORDS, sizeof(*drop));
    uint32_t nfiles = 0, ndrop = 0, nkeep = 0;
    int more = 0;
    uint64_t oldest = 0, t_scan = pk_now_ns();
    struct pk_selres sr;
    struct pk_cur saved = pk.g[pk_gi(group)].cur; /* restored when the pass fails before it can use its keys */
    memset(&sr, 0, sizeof(sr));
    if (!files || !keep || !drop) goto out;
    uint32_t anchor = efs_pack_group_anchor(group);
    uint8_t prefix[3] = {(uint8_t)(anchor >> 8), (uint8_t)anchor, EFS_KV_KIND_PACK_CANDIDATE};
    uint64_t now = pk_now_ns(), min_age = pk_min_age(pk.g[pk_gi(group)].used_frac);
    struct pk_ctx ctx = {.kv = kv, .group = group, .anchor = anchor, .prefix = {prefix[0], prefix[1], prefix[2]},
                         .now = now, .min_age = min_age, .files = files};
    const struct pk_sel sel = {pk_op_chunk, pk_op_verdict, pk_op_superseded, pk_op_weight, &ctx};
    {
        /* Files wanted: what the bucket can pay for now, at most one scan window. */
        double tk = pk.g[pk_gi(group)].tokens;
        uint32_t need = tk >= (double)PK_SCAN_MAX ? PK_SCAN_MAX : tk >= 1.0 ? (uint32_t)tk : 1u;
        uint64_t cap = (uint64_t)pk.segments_per_pass * (EFS_SEGMENT_MAX_SIZE - EFS_PACK_HEADER_BYTES - EFS_HASH_SIZE);
        uint64_t es = (uint64_t)efs_pack_epoch_s() * 1000000000ull;
        uint64_t tail = now > min_age ? (now - min_age) / es + 1 : 0; /* first epoch certainly young */
        pk_select(&sel, &pk.g[pk_gi(group)].cur, need, cap, PK_SKIP_BUDGET, tail, keep, &nkeep, drop, PK_SCAN_MAX / 2, &ndrop, &sr);
    }
    if (ctx.bad) {
        efs_telemetry_log(0, "packer: group=%u candidate value of %u bytes is not this format; packing stopped\n",
                group, ctx.bad_vl);
        pk.g[pk_gi(group)].cur = saved;
        goto out;
    }
    if (sr.err) {
        /* A failed read or a chunk that cannot go on: the cursor stays, the group waits its interval (more=0) and reads again. */
        efs_telemetry_log(0, "packer: group=%u index read failed or stuck; pass abandoned, retried next interval\n", group);
        pk.g[pk_gi(group)].cur = saved;
        goto out;
    }
    /* The whole index, for the unpacked-bytes signal: the entries examined when the pass read it
     * from its start to its end, else the periodic count. */
    if (pk_backlog_known(&sr)) { /* the real end: a tail stop leaves the young keys uncounted */
        __atomic_store_n(&pk.g[pk_gi(group)].backlog, sr.examined, __ATOMIC_RELAXED);
        __atomic_store_n(&pk.g[pk_gi(group)].count_ns, pk_now_ns(), __ATOMIC_RELAXED);
    } else if (pk_now_ns() >= pk.g[pk_gi(group)].count_ns + PK_COUNT_NS) {
        uint64_t n = 0;
        if (efs_kv_lsm_scan_yield(kv, prefix, 3, 4096, pk_count_cb, &n) >= 0) __atomic_store_n(&pk.g[pk_gi(group)].backlog, n, __ATOMIC_RELAXED);
        __atomic_store_n(&pk.g[pk_gi(group)].count_ns, pk_now_ns(), __ATOMIC_RELAXED);
    }
    if (pk_now_ns() >= pk.g[pk_gi(group)].fsum_ns + PK_COUNT_NS) {
        struct pk_fsum *fs = calloc(1, sizeof(*fs));
        uint8_t sp[3] = {(uint8_t)(anchor >> 8), (uint8_t)anchor, EFS_KV_KIND_PACK_SEGMENT};
        if (fs && efs_kv_lsm_scan_yield(kv, sp, 3, 128, pk_fsum_cb, fs) >= 0) {
            struct pk_fsum *o = fs;
            pthread_mutex_lock(&pk.mu);
            pk.g[pk_gi(group)].fs_segs = o->segs; pk.g[pk_gi(group)].fs_live = o->live;
            pk.g[pk_gi(group)].fs_dead = o->dead; pk.g[pk_gi(group)].fs_holes = o->holes;
            pk.g[pk_gi(group)].fs_small = o->small;
            pthread_mutex_unlock(&pk.mu);
            efs_telemetry_log(0, "packer: segments group=%u active=%llu total_kib=%llu live_kib=%llu dead_kib=%llu "
                    "holes=%llu small=%llu backlog=%llu compacted_total=%llu\n", group,
                    (unsigned long long)fs->segs, (unsigned long long)(fs->total >> 10),
                    (unsigned long long)(fs->live >> 10), (unsigned long long)(fs->dead >> 10),
                    (unsigned long long)fs->holes, (unsigned long long)fs->small,
                    (unsigned long long)pk.g[pk_gi(group)].backlog,
                    (unsigned long long)__atomic_load_n(&pk.st.compacted, __ATOMIC_RELAXED));
        }
        free(fs);
        pk.g[pk_gi(group)].fsum_ns = pk_now_ns();
    }
    STAT_ADD(candidates, sr.examined);
    nfiles = nkeep;
    for (uint32_t i = 0; i < nfiles; i++)
        if (!oldest || files[i].c.mtime < oldest) oldest = files[i].c.mtime;
    __atomic_store_n(&pk.g[pk_gi(group)].lag_ns,
                     pk_lag_note(&pk.g[pk_gi(group)].lag, oldest && now > oldest + min_age ? now - oldest - min_age : 0, sr.end),
                     __ATOMIC_RELAXED);
    nfiles = pk_dedupe(files, nfiles);
    qsort(files, nfiles, sizeof(*files), pk_order_cmp);
    uint32_t after;
    {
        struct pk_file *tmp = nfiles ? malloc((size_t)nfiles * sizeof(*tmp)) : NULL;
        uint32_t maxsegs = pk.segments_per_pass < PK_SEGMENTS_MAX ? pk.segments_per_pass : PK_SEGMENTS_MAX;
        if (nfiles && !tmp) { pk.g[pk_gi(group)].cur = saved; goto out; }
        nfiles = pk_attempt(files, nfiles, maxsegs, tmp, &after); /* files beyond it stay a suffix of key order */
        free(tmp);
    }
    uint32_t flen = EFS_FRAGMENT_SIZE;
    uint32_t segs = 0, i = 0, npacked = 0;
    uint64_t t_read = 0, t_seg = 0, t_pass = pk_now_ns();
    /* Choose this pass's segments (record and byte caps, budget), read all
     * their files in one parallel batch, then build, upload and switch the
     * segments concurrently: one after another they cost ~90 ms each. */
    struct pk_job jobs[PK_SEGMENTS_MAX];
    uint32_t njobs = 0;
    uint64_t t;
    if (server_raft_host_pack_leader(group, &t, NULL) && t == term) {
        while (i < nfiles && njobs < pk.segments_per_pass && njobs < PK_SEGMENTS_MAX) {
            uint32_t j = i, used = EFS_PACK_HEADER_BYTES + EFS_HASH_SIZE;
            while (j < nfiles && j - i < EFS_PACK_MAX_RECORDS &&
                   used + EFS_PACK_RECORD_BYTES + files[j].c.size <= EFS_SEGMENT_MAX_SIZE) {
                used += EFS_PACK_RECORD_BYTES + (uint32_t)files[j].c.size;
                j++;
            }
            /* Budget: build the segment only when the bucket holds its files. */
            if (pk.g[pk_gi(group)].tokens < (double)(j - i)) { STAT_ADD(budget_waits, 1); break; }
            pk.g[pk_gi(group)].tokens -= (double)(j - i);
            jobs[njobs++] = (struct pk_job){.start = i, .end = j};
            i = j;
        }
    }
    if (njobs) {
        uint32_t first = jobs[0].start, span = jobs[njobs - 1].end - first;
        int *rcs = malloc(span * sizeof(*rcs));
        uint64_t t0 = pk_now_ns();
        if (rcs) pk_read_files(nodes, count, files + first, span, flen, rcs);
        /* A file that cannot be read stays a candidate. */
        for (uint32_t q = 0; q < njobs; q++) {
            uint32_t k = jobs[q].start;
            for (uint32_t x = jobs[q].start; x < jobs[q].end; x++) {
                if (!rcs || rcs[x - first] != EFS_OK) {
                    int frc = rcs ? rcs[x - first] : EFS_ERR_NOMEM;
                    if (frc == EFS_ERR_NOMEM || !pk_candidate_gone(kv, &files[x].c, frc)) {
                        pk_read_failure("candidate", group, files[x].c.ino,
                                        files[x].c.base.generation, frc);
                        STAT_ADD(read_errors, 1);
                    }
                    free(files[x].data);
                    files[x].data = NULL;
                    continue;
                }
                if (k != x) { struct pk_file tmp = files[k]; files[k] = files[x]; files[x] = tmp; }
                k++;
            }
            jobs[q].n = k - jobs[q].start;
        }
        free(rcs);
        uint64_t t1 = pk_now_ns();
        t_read = t1 - t0;
        pthread_t th[PK_SEGMENTS_MAX];
        int started[PK_SEGMENTS_MAX] = {0};
        for (uint32_t q = 0; q < njobs; q++) {
            jobs[q] = (struct pk_job){.start = jobs[q].start, .end = jobs[q].end, .n = jobs[q].n,
                .group = group, .term = term, .nodes = nodes, .count = count, .files = files + jobs[q].start,
                .done = drop + PK_SCAN_MAX + (size_t)q * EFS_PACK_MAX_RECORDS};
            if (!jobs[q].n) continue;
            started[q] = q > 0 && pthread_create(&th[q], NULL, pk_job_run, &jobs[q]) == 0;
            if (q > 0 && !started[q]) pk_job_run(&jobs[q]);
        }
        if (jobs[0].n) pk_job_run(&jobs[0]);
        for (uint32_t q = 0; q < njobs; q++) {
            if (started[q]) pthread_join(th[q], NULL);
            if (!jobs[q].n) continue;
            segs++;
            npacked += jobs[q].ndone;
            for (uint32_t d = 0; d < jobs[q].ndone && ndrop < PK_SCAN_MAX; d++) drop[ndrop++] = jobs[q].done[d];
        }
        t_seg = pk_now_ns() - t1;
    }
    uint32_t resume = pk_resume_at(files, i, nfiles, after);
    if (resume != UINT32_MAX) pk_resume(&pk.g[pk_gi(group)].cur, &keep[resume]);
    more = pk_more(sr.exhausted, sr.end, nfiles, npacked, resume != UINT32_MAX,
                   pk.g[pk_gi(group)].tokens >= (double)EFS_PACK_MAX_RECORDS / 4);
    pk_unindex(group, drop, ndrop);
    /* Compaction is scheduled maintenance, decoupled from foreground I/O. */
    {
        uint32_t want = pk_compact_due(pk.g[pk_gi(group)].busy, pk_now_ns(), &pk.g[pk_gi(group)].idle_since_ns,
                                       &pk.g[pk_gi(group)].compact_batch_ns, pk_minute_of_day());
        /* An operator request (efs-mgmt pack-compact) runs even while busy,
         * segments_per_pass at a time until it is used up or nothing is left. */
        uint32_t req = __atomic_load_n(&pk.g[pk_gi(group)].compact_req, __ATOMIC_ACQUIRE);
        uint32_t manual = req < pk.segments_per_pass ? req : pk.segments_per_pass;
        if (manual > want) want = manual;
        uint32_t built = pk_compact_batch(kv, group, term, nodes, count, want, req);
        if (req && built) {
            uint32_t cur = __atomic_load_n(&pk.g[pk_gi(group)].compact_req, __ATOMIC_ACQUIRE);
            __atomic_store_n(&pk.g[pk_gi(group)].compact_req, cur > built ? cur - built : 0, __ATOMIC_RELEASE);
        }
    }
    if (segs || ndrop)
        efs_telemetry_log(0, "packer: group=%u term=%llu busy=%d fg_commits_per_s=%.0f lag_s=%.0f rate=%.0f pressure=%.2f unpacked_gib=%.1f used_pct=%.1f candidates=%u young=%u open=%u superseded=%u eligible=%u segments=%u unindexed=%u packed_total=%llu scan_ms=%llu read_ms=%llu seg_ms=%llu pass_ms=%llu\n",
                group, (unsigned long long)term, pk.g[pk_gi(group)].busy, pk.g[pk_gi(group)].fg_rate,
                (double)pk.g[pk_gi(group)].lag_ns / 1e9, pk.g[pk_gi(group)].rate, pk.g[pk_gi(group)].pressure,
                (double)(pk.g[pk_gi(group)].backlog * (uint64_t)EFS_FRAGMENT_SIZE) / (double)(1ull << 30),
                pk.g[pk_gi(group)].used_frac * 100.0,
                sr.examined, sr.young, sr.open, sr.superseded, nfiles, segs, ndrop,
                (unsigned long long)__atomic_load_n(&pk.st.files_packed, __ATOMIC_RELAXED),
                (unsigned long long)((t_pass - t_scan) / 1000000ull),
                (unsigned long long)(t_read / 1000000ull), (unsigned long long)(t_seg / 1000000ull),
                (unsigned long long)((pk_now_ns() - t_pass) / 1000000ull));
out:
    if (files) for (uint32_t x = 0; x < PK_SCAN_MAX; x++) free(files[x].data);
    free(files);
    free(keep);
    free(drop);
    return more;
}

/* Space pressure in [0, 1]: the larger of the unpacked-bytes and quota
 * signals, each linear from its start to its full point. */
static double pk_pressure(uint64_t unpacked_bytes, double used_frac)
{
    double pb = 0, ps = 0;
    if (pk.unpacked_start && unpacked_bytes > pk.unpacked_start)
        pb = (double)(unpacked_bytes - pk.unpacked_start) / (double)pk.unpacked_start;
    if (pk.space_full > pk.space_start && used_frac > pk.space_start)
        ps = (used_frac - pk.space_start) / (pk.space_full - pk.space_start);
    else if (pk.space_full <= pk.space_start && used_frac >= pk.space_full)
        ps = 1;
    double p = pb > ps ? pb : ps;
    return p > 1 ? 1 : p < 0 ? 0 : p;
}
static double pk_busy_rate(double pressure)
{
    if (pk.busy_rate >= pk.idle_rate) return pk.busy_rate;
    return pk.busy_rate + (pk.idle_rate - pk.busy_rate) * pressure;
}
/* Highest quota usage among the members (the local row is exact, peers'
 * rows come from membership gossip). K28/W151 (D38): segments of every
 * group land on the whole data ring, so every member's usage counts. */
static double pk_used_frac(uint8_t group)
{
    (void)group;
    double m = 0;
    pthread_mutex_lock(&pk.s->lock);
    for (uint32_t i = 0; i < pk.s->node_count; i++) {
        const struct efs_node *n = &pk.s->nodes[i];
        if (!n->id || n->id > EFS_MAX_NODES || !n->quota) continue;
        double f = (double)n->used / (double)n->quota;
        if (f > m) m = f;
    }
    pthread_mutex_unlock(&pk.s->lock);
    return m;
}

static void *pk_main(void *arg)
{
    (void)arg;
    (void)pthread_setname_np(pthread_self(), "efs-packer"); /* CPU accounting by thread (K151) */
    while (!__atomic_load_n(&pk.stop, __ATOMIC_ACQUIRE)) {
        static const uint8_t groups[2] = {EFS_RAFT_GROUP_SHARD, EFS_RAFT_GROUP_SHARD2};
        /* Foreground load over all hosted groups: commits in the last
         * interval that were not the packer's own proposals. */
        uint64_t now = pk_now_ns();
        /* Commit rates over windows of at least a second: passes can run
         * back to back, and a rate over a few milliseconds is noise. */
        static double fg_total;
        static int measured;
        for (int g = 0; g < 2; g++) {
            uint64_t commit = server_raft_host_group_commit(groups[g]);
            if (pk.g[g].last_ns && now < pk.g[g].last_ns + 1000000000ull && commit >= pk.g[g].last_commit)
                continue;
            uint64_t own = __atomic_exchange_n(&pk.g[g].own, 0, __ATOMIC_RELAXED);
            if (pk.g[g].last_ns && now > pk.g[g].last_ns && commit >= pk.g[g].last_commit) {
                double w = (double)(now - pk.g[g].last_ns) / 1e9;
                double fg = (double)(commit - pk.g[g].last_commit) - (double)own;
                pk.g[g].fg_rate = fg > 0 ? fg / w : 0;
                measured = 1;
            }
            pk.g[g].last_ns = commit ? now : 0;
            pk.g[g].last_commit = commit;
        }
        fg_total = pk.g[0].fg_rate + pk.g[1].fg_rate;
        double dt = 0;
        static uint64_t last_acc;
        if (last_acc && now > last_acc) dt = (double)(now - last_acc) / 1e9;
        last_acc = now;
        int busy = fg_total > pk.busy_commits, more = 0;
        if (measured && busy) STAT_ADD(busy_passes, 1);
        for (int g = 0; g < 2; g++) {
            uint64_t term = 0;
            pk.g[g].busy = busy;
            if (!server_raft_host_pack_leader(groups[g], &term, NULL)) {
                __atomic_store_n(&pk.g[g].backlog, 0, __ATOMIC_RELAXED); /* counted by that group's leader */
                __atomic_store_n(&pk.g[g].count_ns, 0, __ATOMIC_RELAXED);
                /* A later leadership starts from the index start, with no lag carried over. */
                memset(&pk.g[g].cur, 0, sizeof(pk.g[g].cur));
                memset(&pk.g[g].lag, 0, sizeof(pk.g[g].lag));
                __atomic_store_n(&pk.g[g].lag_ns, 0, __ATOMIC_RELAXED);
                continue;
            }
            if (measured) {
                pk.g[g].used_frac = pk_used_frac(groups[g]);
                /* Both groups' unpacked files occupy the same nodes. */
                pk.g[g].pressure = pk_pressure((pk.g[0].backlog + pk.g[1].backlog) * (uint64_t)EFS_FRAGMENT_SIZE,
                                               pk.g[g].used_frac);
                double rate = busy ? pk_busy_rate(pk.g[g].pressure) : pk.idle_rate;
                pk.g[g].rate = rate;
                double cap = rate * 2.0 > 2.0 * EFS_PACK_MAX_RECORDS ? rate * 2.0 : 2.0 * EFS_PACK_MAX_RECORDS;
                pk.g[g].tokens += rate * dt;
                if (pk.g[g].tokens > cap) pk.g[g].tokens = cap;
            }
            if (pk_now_ns() < pk.g[g].next_ns) continue; /* this group's lap ended; the other one's passes do not re-scan it */
            int gm = pk_group(groups[g], term);
            pk.g[g].next_ns = pk_next_run(gm, pk_now_ns(), pk.interval_ms * 1000000ull);
            more |= gm;
        }
        STAT_ADD(passes, 1);
        /* Backlog and budget left: go straight into the next pass. */
        for (uint64_t w = 0; !more && w < pk.interval_ms && !__atomic_load_n(&pk.stop, __ATOMIC_ACQUIRE); w += 50)
            usleep(50000);
    }
    server_shutdown_fault_park("packer"); /* EFS_FAULTS builds only */
    return NULL;
}

int server_packer_start(struct efsd_server *s)
{
    if (!s) return -1;
    pk.s = s;
    uint64_t min_age_ms = 60000, backoff_ms = 30000, idle_s = 60, daily_min = 180;
    pk.interval_ms = 1000;
#if EFS_FAULTS
    /* A8: daemon tests shorten the packer's waits; product builds keep the
     * values above. */
    min_age_ms = env_u64("EFS_FAULT_PACK_MIN_AGE_MS", min_age_ms, 0);
    pk.interval_ms = env_u64("EFS_FAULT_PACK_INTERVAL_MS", pk.interval_ms, 1);
    backoff_ms = env_u64("EFS_FAULT_PACK_FAIL_BACKOFF_MS", backoff_ms, 0);
    idle_s = env_u64("EFS_FAULT_PACK_COMPACT_IDLE_S", idle_s, 1);
    daily_min = env_u64("EFS_FAULT_PACK_COMPACT_DAILY_START_MIN", daily_min, 0) % 1440;
#endif
    pk.min_age_ns = min_age_ms * 1000000ull;
    pk.fail_backoff_ns = backoff_ms * 1000000ull;
    pk.segments_per_pass = 8;
    pk.idle_rate = 5000;
    pk.busy_rate = 50;
    pk.busy_commits = 100;
    pk.unpacked_start = 64ull << 30;
    pk.space_start = EFS_PACK_SPACE_START_PCT / 100.0;
    pk.space_full = EFS_PACK_SPACE_FULL_PCT / 100.0;
    pk.compact_idle_ns = idle_s * 1000000000ull;
    /* An output segment is at most 128 KiB (often only ~15 files of
     * ~8 KiB): 8 per idle minute left thousands of holed segments after an
     * hour of churn (closure C5, 2026-10-21). 256 per batch, capped at
     * 10 s of work per batch. */
    pk.compact_idle_segs = 256;
    pk.compact_batch_budget_ns = 10000ull * 1000000ull;
    pk.compact_daily_start = (uint32_t)daily_min;
    pk.compact_daily_min = 120;
    pk.compact_cold_ns = 86400ull * 1000000000ull;
    pk.backfill_shards = 64;
    if (pthread_create(&pk.tid, NULL, pk_main, NULL)) return -1;
    pk.started = 1;
    efs_telemetry_log(0, "packer: started min_age_ms=%llu interval_ms=%llu segments_per_pass=%u "
            "files_per_s=%.0f busy_files_per_s=%.0f busy_commits_per_s=%.0f unpacked_gib=%llu space_pct=%.0f-%.0f "
            "compact_idle_s=%llu compact_idle_segs=%u compact_idle_ms=%llu compact_daily=%02u:%02u+%umin compact_cold_s=%llu\n",
            (unsigned long long)(pk.min_age_ns / 1000000ull), (unsigned long long)pk.interval_ms,
            pk.segments_per_pass, pk.idle_rate, pk.busy_rate, pk.busy_commits,
            (unsigned long long)(pk.unpacked_start >> 30), pk.space_start * 100, pk.space_full * 100,
            (unsigned long long)(pk.compact_idle_ns / 1000000000ull), pk.compact_idle_segs,
            (unsigned long long)(pk.compact_batch_budget_ns / 1000000ull),
            pk.compact_daily_start / 60, pk.compact_daily_start % 60, pk.compact_daily_min,
            (unsigned long long)(pk.compact_cold_ns / 1000000000ull));
    return 0;
}

void server_packer_compact_request(const struct efs_msg_pack_compact *req, struct efs_msg_pack_compact_reply *out)
{
    static const uint8_t groups[2] = {EFS_RAFT_GROUP_SHARD, EFS_RAFT_GROUP_SHARD2};
    memset(out, 0, sizeof(*out));
    out->rc = EFS_OK;
    out->compacted_total = __atomic_load_n(&pk.st.compacted, __ATOMIC_RELAXED);
    server_packer_status(&out->packer);
    for (int g = 0; g < 2; g++) {
        uint64_t term = 0;
        if (!pk.started || !server_raft_host_pack_leader(groups[g], &term, NULL)) continue;
        out->led_groups |= 1u << g;
        if (req->segments) __atomic_store_n(&pk.g[g].compact_req, req->segments, __ATOMIC_RELEASE);
        pthread_mutex_lock(&pk.mu);
        out->segments += pk.g[g].fs_segs; out->live_bytes += pk.g[g].fs_live;
        out->dead_bytes += pk.g[g].fs_dead; out->holes += pk.g[g].fs_holes; out->small += pk.g[g].fs_small;
        pthread_mutex_unlock(&pk.mu);
        uint64_t now = pk_now_ns(), counted = __atomic_load_n(&pk.g[g].count_ns, __ATOMIC_RELAXED);
        out->backlog[g] = __atomic_load_n(&pk.g[g].backlog, __ATOMIC_RELAXED);
        out->lag_ms[g] = __atomic_load_n(&pk.g[g].lag_ns, __ATOMIC_RELAXED) / 1000000ull;
        out->backlog_age_ms[g] = counted && now > counted ? (now - counted) / 1000000ull : 0;
    }
}

void server_packer_stop(void)
{
    if (!pk.started) return;
    __atomic_store_n(&pk.stop, 1, __ATOMIC_RELEASE);
    pthread_join(pk.tid, NULL);
    for (int g = 0; g < 2; g++) { free(pk.g[g].stuck); pk.g[g].stuck = NULL; pk.g[g].nstuck = pk.g[g].stuck_cap = 0; }
    pk.started = 0;
}
