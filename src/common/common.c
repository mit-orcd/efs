#include "efs/common.h"
#include <stdio.h>
#include <stdlib.h>
#include <ctype.h>
#include <string.h>
#include <unistd.h>

int efs_chunk_size_valid(uint32_t chunk_size)
{
    if (chunk_size < EFS_MIN_CHUNK_SIZE || chunk_size > EFS_MAX_CHUNK_SIZE)
        return 0;
    return (chunk_size & (chunk_size - 1)) == 0;
}

void efs_ino_path_segments(efs_ino_t ino, char seg[EFS_INO_PATH_SEGS][5])
{
    /* Inline digits: 5×snprintf per call was measurable under PUT storms. */
    uint64_t v = (uint64_t)ino;
    for (int i = 0; i < EFS_INO_PATH_SEGS; i++) {
        uint64_t g = v % 10000ULL;
        v /= 10000ULL;
        seg[i][0] = (char)('0' + (g / 1000) % 10);
        seg[i][1] = (char)('0' + (g / 100) % 10);
        seg[i][2] = (char)('0' + (g / 10) % 10);
        seg[i][3] = (char)('0' + g % 10);
        seg[i][4] = '\0';
    }
}

const char *efs_strerror(int rc)
{
    switch (rc) {
    case EFS_OK:         return "success";
    case EFS_ERR_IO:     return "I/O error";
    case EFS_ERR_NOMEM:  return "out of memory";
    case EFS_ERR_NOT_FOUND: return "not found";
    case EFS_ERR_EXIST:  return "already exists";
    case EFS_ERR_INVAL:  return "invalid argument";
    case EFS_ERR_NET:    return "network error";
    case EFS_ERR_PROTO:  return "protocol error";
    case EFS_ERR_NO_QUORUM: return "no quorum";
    case EFS_ERR_DECODE: return "decode error";
    case EFS_ERR_CHECKSUM: return "checksum mismatch";
    case EFS_ERR_QUOTA:  return "quota exceeded";
    case EFS_ERR_NOT_EMPTY: return "directory not empty";
    case EFS_ERR_ISDIR:  return "is a directory";
    case EFS_ERR_NOTDIR: return "not a directory";
    case EFS_ERR_REPORT_ABORTED: return "report aborted: publish under a new id";
    case EFS_ERR_BUSY:   return "resource busy";
    case EFS_ERR_STALE:  return "stale generation";
    case EFS_ERR_ACCES:  return "permission denied";
    case EFS_ERR_NAMETOOLONG: return "name too long";
    case EFS_ERR_AGAIN:  return "try again";
    case EFS_ERR_OVERFLOW: return "query limit exceeded";
    case EFS_ERR_ILSEQ: return "unrepresentable name";
    case EFS_ERR_NODATA: return "attribute not found";
    case EFS_ERR_UNSUPPORTED: return "unsupported log encoding";
    case EFS_ERR_TXN_FULL: return "entry too large for one apply";
    case EFS_ERR_TXN_VALUE: return "transaction record value over bound";
    case EFS_ERR_STORE: return "local KV store block unreadable";
    case EFS_ERR_FRAG_FORMAT: return "unknown fragment format";
    case EFS_ERR_FRAG_IDENTITY: return "fragment identity mismatch";
    case EFS_ERR_FENCED: return "session fenced";
    case EFS_ERR_FOREIGN: return "member of another cluster";
    case EFS_ERR_FOREIGN_OPEN: return "file held open for append by another mount";
    case EFS_ERR_UNREGISTERED: return "session not registered on shard";
    case EFS_ERR_UNFORMED: return "cluster not formed (run efs-mgmt raft-mkfs)";
    default:             return "unknown error";
    }
}

uint64_t efs_parse_quota(const char *str)
{
    if (!str || !*str)
        return 0;

    char *end = NULL;
    double val = strtod(str, &end);
    if (val < 0 || end == str)
        return 0;

    uint64_t mult = 1;
    while (*end && isspace((unsigned char)*end))
        end++;

    if (*end) {
        switch (tolower((unsigned char)*end)) {
        case 'k': mult = 1024ULL; break;
        case 'm': mult = 1024ULL * 1024; break;
        case 'g': mult = 1024ULL * 1024 * 1024; break;
        case 't': mult = 1024ULL * 1024 * 1024 * 1024; break;
        default:  return 0;
        }
    }

    return (uint64_t)(val * (double)mult);
}

extern char **environ;

unsigned efs_faults_env_ignored(const char *prog)
{
    unsigned n = 0;

    for (char **e = environ; e && *e; e++) {
        if (strncmp(*e, "EFS_FAULT_", 10))
            continue;
        const char *eq = strchr(*e, '=');
        int len = eq ? (int)(eq - *e) : (int)strlen(*e);
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "%s: %.*s ignored: this build has no fault hooks "
                "(build with EFS_FAULTS=1 for fault tests)\n", prog, len, *e);
        n++;
    }
    return n;
}

/* A6/A10: settings removed from the product. A launch that still sets one
 * (even empty) stops naming it, never runs without it. The inventory
 * (docs/how-it-works/settings.md) lists every row; the
 * make test check (scripts/env_inventory.py) reads this table. */
static const struct { const char *name, *why; } removed_env[] = {
    { "EFS_MD_RAFT_N", "W153): the member count and the metadata voters come from the "
      "membership committed at formation (efs-mgmt raft-mkfs" },
    { "EFS_KV_COMPACT_DIE", "K24): the compaction crash hook is EFS_FAULT_COMPACT_DIE, "
      "in EFS_FAULTS builds only" },
    { "EFS_RDMA_SPIN_US", "dead-code audit, Oct 21): the RDMA receive path does not spin" },
    { "EFS_GC_DISABLE", "A6): test hook; EFS_FAULT_GC_DISABLE in EFS_FAULTS builds" },
    { "EFS_TEST_MEMBER_EXIT", "A6): test hook; EFS_FAULT_MEMBER_EXIT in EFS_FAULTS builds" },
    { "EFS_TEST_MEMBER_EXIT_ONCE", "A6): test hook; EFS_FAULT_MEMBER_EXIT_ONCE in EFS_FAULTS builds" },
    { "EFS_PACK_CRASH", "A6): test hook; EFS_FAULT_PACK_CRASH in EFS_FAULTS builds" },
    { "EFS_PACK_CRASH_NODE", "A6): test hook; EFS_FAULT_PACK_CRASH_NODE in EFS_FAULTS builds" },
    { "EFS_FEATURES_TTL_MS", "A6): the features cache keeps 2000 ms" },
    { "EFS_META_BATCH_OPS", "A6): FUSE metadata batches hold 4096 operations" },
    { "EFS_PACK_COMPACT_COLD_S", "A6): segments are cold after 86400 s" },
    { "EFS_PACK_COMPACT_DAILY_MIN", "A6): the daily compaction window is 120 min" },
    { "EFS_PACK_COMPACT_IDLE_MS", "A6): an idle compaction batch runs at most 10000 ms" },
    { "EFS_PUT_ORPHAN_PER_PASS", "A6): the orphan sweep takes 32 tickets per pass" },
    { "EFS_PUT_SYNC_BYTES", "A6): the PUT sync window is 256 MiB" },
    { "EFS_QUERY_CATALOG_MIB", "A6): the in-memory query catalog budget is 256 MiB" },
    { "EFS_RDMA_RNR_RETRY", "A6): the RNR retry count is 7 (retry forever)" },
    { "EFS_READ_FRAG_TIMEOUT_MS", "A6): a fragment attempt waits at most 2000 ms" },
    { "EFS_REPORT_RECEIPTS", "A6): the REPORT receipt table holds 4096 entries" },
    { "EFS_READ_VERIFY", "D42 GET-path audit): the client always re-hashes fragment "
      "payloads on GET receive" },
    /* A7 (D42): one supported behavior per selector. */
    { "EFS_METADATA_BALANCE", "D42): elections alone place metadata leaders; "
      "efs-mgmt status reports where they are" },
    { "EFS_RAFT_BATCH_NOOP", "D42): follower no-op batching is always on" },
    { "EFS_RAFT_BATCH_OVERLAP", "D42): follower overlap batching is always on" },
    { "EFS_QUERY_BACKEND", "D42): the query catalog is on disk only" },
    { "EFS_READ_PREFETCH", "D42): reads prefetch 16 chunks" },
    { "EFS_FUSE_SPLICE_READ", "D42): FUSE splice reads are off" },
    { "EFS_KV_BLOOM", "D42): every KV segment has a bloom filter" },
    { "EFS_UNMOUNT_REVOKE", "D42): a clean unmount always settles, then revokes its session" },
    { "EFS_COMMANDS", "D42): .efs follows the cluster commands-policy (efs-mgmt commands-policy)" },
    { "EFS_COMMANDS_SERVER", "D42): query workers always run; the cluster commands-policy "
      "is the only .efs authority" },
    { "EFS_EXPIRY", "D43): expiry follows the cluster expiry policy; turn it on or off "
      "at runtime with efs-mgmt expiry-policy NODE:PORT cluster set on|off VERSION" },
    { "EFS_FUSE_EXPORT", "D42): NFS re-export of a mount is not supported" },
    { "EFS_RDMA_FIRST", "D42): renamed EFS_RDMA_TRACE=1, diagnostics only" },
    /* A8 (D46 item 7): numeric tunables no test or launch sets. */
    { "EFS_PUT_AWAY_MARK_MS", "A8): a member that failed a PUT hard is a spare of last resort for 10000 ms" },
    { "EFS_READ_MAP_TTL_MS", "A8): a pulled chunk mapping is trusted for 200 ms" },
    { "EFS_RESOLVE_MS", "A8): a request whose reply was lost resolves for at most 8000 ms" },
    { "EFS_GC_BACKLOG_IDLE_MS", "A8): a GC pass that made progress reruns after 20 ms" },
    { "EFS_PUT_SYNC_MS", "A8): the PUT sync window is 200 ms" },
    { "EFS_REBUILD_PER_PASS", "A8): a rebuild pass takes at most 256 degraded stripes per group" },
    { "EFS_PACK_SEGMENTS_PER_PASS", "A8): the packer writes at most 8 segments per pass" },
    { "EFS_PACK_FILES_PER_S", "A8): the idle pack rate is 5000 files/s" },
    { "EFS_PACK_BUSY_FILES_PER_S", "A8): the busy pack rate is 50 files/s" },
    { "EFS_PACK_BUSY_COMMITS_PER_S", "A8): the cluster is busy above 100 commits/s" },
    { "EFS_PACK_UNPACKED_GIB", "A8): space pressure starts at 64 GiB unpacked per node" },
    { "EFS_PACK_SPACE_START_PCT", "A8): space pressure starts at 50 % quota use" },
    { "EFS_PACK_SPACE_FULL_PCT", "A8): space pressure is full at 80 % quota use" },
    { "EFS_PACK_COMPACT_IDLE_SEGS", "A8): an idle compaction batch takes 256 segments" },
    { "EFS_PACK_BACKFILL_SHARDS", "A8): a backfill pass scans 64 inode shards" },
    /* A8: test-only waits, EFS_FAULT_* in EFS_FAULTS builds. */
    { "EFS_PACK_MIN_AGE_MS", "A8): test hook; EFS_FAULT_PACK_MIN_AGE_MS in EFS_FAULTS builds" },
    { "EFS_PACK_INTERVAL_MS", "A8): test hook; EFS_FAULT_PACK_INTERVAL_MS in EFS_FAULTS builds" },
    { "EFS_PACK_FAIL_BACKOFF_MS", "A8): test hook; EFS_FAULT_PACK_FAIL_BACKOFF_MS in EFS_FAULTS builds" },
    { "EFS_PACK_COMPACT_IDLE_S", "A8): test hook; EFS_FAULT_PACK_COMPACT_IDLE_S in EFS_FAULTS builds" },
    { "EFS_PACK_COMPACT_DAILY_START_MIN", "A8): test hook; EFS_FAULT_PACK_COMPACT_DAILY_START_MIN "
      "in EFS_FAULTS builds" },
    { "EFS_DIR_SPREAD_MIN", "A8): test hook; EFS_FAULT_DIR_SPREAD_MIN in EFS_FAULTS builds" },
    /* A8: set only by unit tests, which now set the variable directly. */
    { "EFS_REPORT_MAX_RECORDS", "A8): a REPORT holds at most 8192 records" },
    { "EFS_REPORT_MAX_BYTES", "A8): a REPORT holds at most 16 MiB" },
    { "EFS_REPORT_ADMIT_MS", "A8): REPORT admission waits at most 8000 ms" },
    { "EFS_REPORT_RECEIPT_JOIN_MS", "A8): a REPORT receipt join waits at most 5000 ms" },
    { "EFS_CLIENT_VIEW_POLL_MS", "A8): the client polls the membership view every 1000 ms" },
    { "EFS_CLIENT_CONNS_PER_NODE", "A8): the client pools 64 connections per server" },
    { "EFS_RDMA_BUFS", "A8): each RDMA queue pair posts 6 receive buffers" },
};

/* D42: EFS_RDMA_TRACE=1 prints RDMA and connection diagnostics on stderr.
 * Off by default; it changes no protocol, transport or timing decision
 * (tests/test_rdma_trace.py checks every reader). Read once. */
int efs_rdma_trace_on(void)
{
    static int on = -1;
    int v = __atomic_load_n(&on, __ATOMIC_RELAXED);
    if (v < 0) {
        const char *e = getenv("EFS_RDMA_TRACE");
        v = e && !strcmp(e, "1");
        __atomic_store_n(&on, v, __ATOMIC_RELAXED);
    }
    return v;
}

unsigned efs_env_removed_refuse(const char *prog)
{
    unsigned n = 0;

    for (size_t i = 0; i < sizeof(removed_env) / sizeof(removed_env[0]); i++) {
        if (!getenv(removed_env[i].name))
            continue;
        /* sync: startup, before the reporter exists */
        fprintf(stderr, "%s: %s was removed (%s). Unset it and start again.\n",
                prog, removed_env[i].name, removed_env[i].why);
        n++;
    }
    return n;
}
