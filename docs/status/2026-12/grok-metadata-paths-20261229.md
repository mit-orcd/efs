# Repeated work on the metadata paths: Grok's ten points, checked in the source

Dec 29, 2026. Grok read the metadata server and the client's metadata cache for work done more often than needed and named
ten points. Fable had each point read in the source at devel `21d19c70ef` (three readers, each told to refute it) and
checked four of them again by hand (`raft_host.c` 20642 and 21570, `meta_apply/readdir.c` 210 and 250-253,
`metadata.c` 1744, `meta_apply/append.c` 792-796). **Nothing was built, run or measured.** Every count below is a count of
calls in the code on the path without a pending intent; none is a time.

Paths: `append.c`, `attr.c`, `create.c`, `lookup.c`, `publish.c`, `pub_stage.c`, `readdir.c` and `rows.c` are in
`src/meta/meta_apply/`; `metadata.c` is `src/meta/metadata.c`, used by the client (`ops.c` 2377, 2500).

## Verdicts and rows

| # | Point | Verdict | Goes to |
|---|---|---|---|
| 1 | each applied command has its own store batch under the store's writer lock and its own item array | partly | [K616](../k/K616.md), new lines |
| 2 | LOOKUP does not use the stat cache; a cache miss reads each active lane twice | holds | new row [K634](../k/K634.md) |
| 3 | server readdir reads every scanned name again and clears 128 KiB per scan | holds | new row [K635](../k/K635.md) |
| 4 | append capture reads each lane twice; the busy gate builds a whole plan | partly | [K627](../k/K627.md), new lines |
| 5 | publishing a write reads the same ticket many times and hashes the record three times | holds, counts higher | new row [K636](../k/K636.md) |
| 6 | readdir and append ask the leader again where LOOKUP and GETATTR skip it | partly | rows [K635](../k/K635.md) and K627, one line each |
| 7 | removing a cached entry in the client rescans all children and all ancestors | holds | new row [K637](../k/K637.md) |
| 8 | append release scans staged publications on all 64 lanes | holds; the proposed repair is not safe as it stands | K627, one line |
| 9 | LOOKUP reads the parent several times; create reads parent and receipt twice | holds | new row [K638](../k/K638.md) |
| 10 | a batch rechecks the same intent and session for every item | partly | new row [K638](../k/K638.md) |

## What the source shows

**1, apply (K616).** One log entry is one staged scope and one store batch with its own log append and memtable merge
(`raft.c` `apply_committed` from 640; `raft_host.c` 4396, 4414, 4503). The store's writer lock covers decode, prepare
and commit (`kv_lsm.c` `efs_kv_lsm_apply_begin`); `h->mu` is held for the whole pump cycle (`raft_host.c` 10551-10710),
which is K616. `items` is allocated per command (`kv_lsm.c` 2125). Not as claimed: there is no sync per command; the pump
holds the store log's sync across all applies of a cycle and releases it once (`raft_host.c` 10601, 10726).

**2, LOOKUP and GETATTR ([K634](../k/K634.md)).** GETATTR calls `efs_meta_apply_getattr_cached` (`raft_host.c` 20642); LOOKUP calls
`efs_meta_apply_getattr_rev` (21570) and so never uses the cache, except where it is forwarded as GETATTR. The cache holds
regular files only. On a miss, per active lane: 2 gets and one prefix scan, then 2 gets again; the inode row is read
twice. The second pass is a deliberate sequence check, so a repair replaces it by a check against the inode revision, it
does not just drop it. A cache hit still costs 3 row gets first (`host_read_inode_lanes_mask`).

**3, readdir on the server ([K635](../k/K635.md)).** `dir_scan_one_tx` reads each name the scan already decoded again with
`dent_get_tx` (`readdir.c` 250, 253): 2 gets per name, 4 only in a splitting directory for a name outside lane 0 that is
not found under its hashed shard. The scan callback decodes each value and discards it. `calloc(2, sizeof(struct
dir_names))` (210) is 2 x 256 x 256 bytes, about 128 KiB, once per source scanned, whatever the directory's size. Beside
[K602](../k/K602.md) (the client fetches the whole directory first), not the same.

**4, append (K627).** `efs_meta_capture_append` reads each active lane with `resize_lane_read` (`append.c` 796) and
again with `efs_txn_reduce_read_ex` (`txn.c` 2161, 2181); the result `red` (792) is never read. The second call is not
dead: it adds undecided reductions to `pending` (rechecked at `append.c` 897) and can return BUSY. A repair keeps both.
The gate returns at once when nobody waits (`raft_host.c` 24838); it builds a whole plan (24820) only with waiters queued
and the caller not first, to test one code; the probe (24789) builds and discards another.

**5, publish ([K636](../k/K636.md)).** REPORT apply of one full image, not durable, `publish_ticketed`: the ticket key is read 7 times
and the floor key 6 times on a first write, 11 and 8 times on an overwrite (`publish.c` 807, 202-206, 558, 728, 831;
`put_ticket.c` 191-229). The publication is hashed 3 times on a first write, 4 on an overwrite (`put_ticket.c` 183, 188
from `publish.c` 804, 202, 557, 726). The leader's own ticket reads (`raft_host.c` 31359, 31500) are not in these counts.
Not [K261](../k/K261.md), which is the member's ticket admission.

**6, leader confirmation.** All four handlers start each request with a fresh confirmation. The difference is narrower
than claimed: when a read meets an intent, LOOKUP and GETATTR pass `host_txn_read_coord`, which skips groups already
confirmed in this request (`raft_host.c` 8868, 8877); readdir (35092) and append capture (24756, 24789, 24820) pass
`host_txn_coord`, which asks every time (8826).

**7, client cache ([K637](../k/K637.md)).** `rollup_sub_under` ends with `recompute_times_up` without a condition (`metadata.c` 1744),
which rescans all children of the parent and of each ancestor, up to 128 levels (1654-1692). It runs on unlink, on a
rename into another directory (3495) and on a rename over an existing name (3466); a plain rename inside one directory
does not (3524). So `unlink()` costs time in proportion to the entries of its directory. Seen while reading, not tested:
on those paths the rescan runs before `child_idx_del`, so it still counts the removed entry.

**8, append release.** `efs_meta_pub_staged_past` scans all 64 lanes (`pub_stage.c` 390-399), from `append.c` 1309 and
`append_plan.c` 351. Limiting it to active lanes is not safe as it stands: a PREPARE can stage a row on a lane whose bit
is not yet set (`rows.c` 80; `raft_host.c` 33606 covers only lanes of another group).

**9 and 10, repeated reads in one request ([K638](../k/K638.md)).** LOOKUP reads the parent row at `raft_host.c` 21398 (1 get), 21473
(2) and in `lookup.c` 236 (2), although `efs_meta_apply_lookup_row_tx` accepts a row already read. Create apply reads the
parent at `create.c` 153 and again through the lookup at 200, and the receipt at 179 and 361. In a batch,
`meta_write_batch_as` reads one intent per item and `apply_report_publish_cmd` (`raft_host.c` 3926) checks the session
per record; the reads are identical only where items share an inode, lane or shard.

## The five rows

All five: State OPEN, Kind performance by reading, not measured, Blocks alpha no. Track: [K634](../k/K634.md), [K635](../k/K635.md), [K636](../k/K636.md) and [K638](../k/K638.md) metadata track, beside
K615 to K623 ([D240](../decisions.md) names those only); [K637](../k/K637.md) client. The release of each is not decided, Mike's. Each owes a measurement before
a repair: counts of store reads per operation from a build with the existing counters, on a physical host.

| Row | Title | Invariant |
|---|---|---|
| [K634](../k/K634.md) | LOOKUP does not use the stat cache, and a getattr that misses it reads every active lane twice | one consistent read of a file's rows per `stat()` or lookup |
| [K635](../k/K635.md) | readdir on a member reads every name twice from the store and clears 128 KiB per scan | a name the scan returned is not read again unless an intent is pending; memory by need |
| [K636](../k/K636.md) | publishing a write reads the same ticket 7 to 11 times and hashes the record 3 to 4 times | one read of the ticket and one hash per publication |
| [K637](../k/K637.md) | `unlink()` and rename into another directory make the client rescan every entry of the directory and of each ancestor | the cost of removing one entry does not grow with the directory |
| [K638](../k/K638.md) | LOOKUP, create and batch apply read the same parent, receipt, intent and session rows several times in one request | a row read once in a request is reused |

[K637](../k/K637.md) also carries the order seen at 3466 and 3495 as an open question with a test owed. [K635](../k/K635.md) and [K637](../k/K637.md) are candidates for
[K633](../k/K633.md) (create rate falling as a directory grows) only after a measurement; nothing here shows it.
