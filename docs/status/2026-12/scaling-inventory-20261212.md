# Where cost grows: members, stores, objects, metadata groups (Dec 12 2026)

**Verdict: NOTRUN.** A paper inventory, read from the source at devel `d33205964` (rows K352 to K354 from `d51ca75f9`, same source). No build, no host, no run.
Purpose: the user's question whether EFS scales with more members and more stores. Linked: [W66](../archive/metadata-scaling.md),
[D113](../decisions.md#d113--more-drives-must-never-make-an-operation-slower-software-uses-every-store-in-parallel-user-dec-11),
[D48](../decisions.md#d48--alpha-10-cluster-sizes-3-6-and-9-ior-throughput-must-rise-with-the-member-count-user-nov-10).
To reproduce: read the named functions at that commit.

**Short answer.** Data placement spreads over members, but metadata does not: two Raft groups on at most four
members, whatever the cluster size: members 5 to 16 add data capacity only. Several background jobs run in one thread per group leader. On the store axis,
four paths still walk every root (one of them only after a restart), and one guard uses one store at a time.

Read the columns so: **order** is what the code shows, not a measurement. **Evidence** "read" means nothing measured
it. "D113" applies to stores per member only, so tables (a) and (d) are n/a for it; for members the governing rule is
D48 (throughput rises with members). "Cap" means not slower with more stores, but the extra stores are not used.
Hard caps in the code: 16 members (`EFS_MAX_NODES`), 24 roots per member (`EFS_MAX_STORAGE_PATHS`), 2 metadata groups.
**For the coordinator:** the [architecture](../../how-it-works/architecture.md) section 1 says 3 to 64 nodes; the code
caps a cluster at 16 members.

## (a) Member count

| Where | What grows | Who pays | Order | Evidence | D48 / note |
| --- | --- | --- | --- | --- | --- |
| `efs_md_group_voters()` (`include/efs/raft.h`) | Nothing: from 4 members on, group 0 is on members 1-3 and group 2 on 2-4. Members 5 to 16 hold no metadata | every metadata call: `open(O_CREAT)`, `stat()`, `rename()`, `fsync()` | **flat capacity**: no more leaders, no more metadata disk | read; [W66](../archive/metadata-scaling.md) | Breaks D36's "scale" wording; open as W66 |
| `broadcast_ae()`, `try_commit()` (`src/raft/raft.c`) | AppendEntries and heartbeat go to the group's voters only | every commit | constant (2 or 3 followers) | read | Fine |
| `server` heartbeat thread (`src/server/cluster.c`) | every member probes every other every 2 s, one thread per peer per beat | idle and always | linear per member, quadratic per cluster (240 probes per 2 s at 16) | read | Small at the cap |
| HELLO and membership (`handler.c`, `cluster.c`) | member table sent and merged | member start and join | linear | [K91](../k/K091.md) (relay storm, fixed) | |
| `host_storage_fence_members()` (`raft_host.c`) | one thread and RPC per member, waits for a majority | session revoke: `umount`, dead client | linear, in parallel | [K109](../k/K109.md) (stall case) | |
| `statfs_refresh_usage()` (`src/client/efs_fuse/namespace.c`) | STATUS to each member **one after another**, at most every 5 s | `statvfs()`, `df` | linear; one slow member delays the call | read | |
| status probes (`src/mgmt/efs_mgmt.c`) | one member at a time, 2 s bound each | `efs-mgmt status` | linear; +2 s per silent member | read | Operator only |
| GC frag batch (`raft_host.c`, `EFS_MSG_GC_FRAG_BATCH`) | one RPC per member, sent before any reply is read | reclaim | linear, pipelined | read | |
| `efs_place_fragments()` (`src/common/placement.c`) | sorts at most 16 ids per chunk | `write()` | constant in practice | read | |
| `src/client/node_cache.c` | per member: up to 256 connections, down/probe state; each connection is a member handler thread | every mount | linear | read | |
| no rebalance, no removal | old data stays where written; a lost member's stripes stay two-of-three | adding a member; losing one | new members relieve no full member | [guide](../../using/alpha-1.0-guide.md), [product gaps](../../backlog/product-gaps.md) (W132) | Documented limit, after alpha 1.0 |
| whole data path | client sends 2+1 fragments per chunk to 3 members | `write()`, `read()` | constant per operation | **measured:** [P1 baseline](../2026-11/ior-scaling-baseline-20261124.md): ior did not rise clearly from 3 to 9 members, but on one host and without showing the 3-member cluster was the limit | D48 **open, not refuted**: T4 must redo it on distinct hosts |
| client fan-out (`inode_rpc.c`, `data_commit.c`) | chunk map and report go to metadata voters only, fragments to 3 members per chunk; COMMIT goes to **every member holding a pending fragment**, one thread each | `fsync()` of a large file | linear in members, in parallel | read | waits for the slowest member |

## (b) Store count per member

| Where | What grows | Who pays | Order | Evidence | D113 |
| --- | --- | --- | --- | --- | --- |
| `server_find_fragment_root()` (`store.c`) from `writer.c` | one `access()` per root per fragment | `write()` + `fsync()` | linear; skipped only when `fresh_roots` (roots formatted by **this** start). After any restart of a member with data the walk is back | **measured** before the fix: [K340](../k/K340.md), 0.680 to 0.520 GiB/s from 4 to 14 stores. The after-restart case: unit only | **Yes**, after a restart |
| metadata placement (`efsd.c`, `server_raft_host_start()`) | the key store, Raft log and snapshots (`mdraft/`) are on the first root, or on the one `--meta-storage` path; PUT session state and the reclaim journal on the first root | every metadata call, `fsync()` | one device whatever the root count | read; [guide](../../using/alpha-1.0-guide.md) "Metadata root" | **Cap** (24 roots, metadata on one) |
| `read_fragment_verified()` (`store.c`) | cached root, then hashed home, then every root | `read()` | constant on a hit; linear on a miss or an absent fragment (degraded read, hole). The cache is 65,536 entries, and the writer picks the least loaded root, not always the home | read | **Yes** on a miss; miss rate unknown |
| `server_delete_fragment_if_sum()` (`store.c`) | `open()` on every root, also after the file was found | reclaim after overwrite or `ftruncate()` | linear per fragment; the loop does not stop at the copy it removes. Reclaim passes `durable` 0, so directory syncs are deferred; the non-deferred form (store vtable delete) syncs one per root without the file | read | **Yes** |
| `server_gc_inode_delete()` (`store.c`) | directory walk on every root | reclaim after `unlink()` | linear per inode | read | **Yes** (background) |
| `server_store_prove()` (`store.c`) | reads the fragment from each root in turn until it verifies | `fsync()` after an uncertain commit (`EFS_MSG_DATA_PROVE`) | linear, rare path | read | **Yes**, small |
| per-session store guard (member PUT path) | one mount's fragments stored one at a time | many writers on one mount; one large `write()` | roots beyond one stay idle | **measured:** [K331](../k/K331.md) OPEN | **Yes** |
| `server_default_writer_threads()` (`writer.c`) | pool sized by CPU count (up to 64), not by roots | PUT | with more roots than writers, the extra roots add nothing | read | Not slower; not "every store in parallel" |
| put-sync syncers (`store.c`, `put_sync_thread`) | one `syncfs` thread per root; COMMIT waits for every root touched | `fsync()` | parallel wait ([K241](../k/K241.md)); more barriers | **measured** on stock devel: final `fsync()` 23 to 226 ms from 4 to 14 roots. With K340's and K331's patches (combined, not landed) the 14-store penalty was gone at 1 and 4 writers, 5 % left at 8, and 14 gave no gain over 4 | Not located, not re-measured |
| `pick_write_path()`, `server_phys_admit_locked()` (under `s->lock`), STATUS capacity, `statvfs()` per root | loops over roots | PUT, status | linear | read; counters in [K317](../k/K317.md) | Not measured |

## (c) Stored objects and fragments

| Where | What grows | Who pays | Order | Evidence | Note | D113 |
| --- | --- | --- | --- | --- | --- | --- |
| verified recovery (`recovery.c`) | every fragment read **twice** on one thread | `fsync()` returns `EIO` after an unclean stop of two members, until one has recovered | linear in fragment bytes | **measured:** [K36](../k/K036.md): 69 s at 4.7 GiB per member, 870 s at 58 GiB | Owed: one pass | **Cap**: one thread for all roots |
| reclaim deleters (`RJ_DELETERS`, `reclaim.c`) | 4 delete threads per member, whatever the root count or backlog | space after `unlink()` and overwrite | rate cap per member | read | **Cap** |
| rebuild (`dg_one()` in `raft_host.c`, `sr_one()` in `segment_rebuild.c`) | one degraded chunk or segment at a time, in the group leader's single GC thread | time to full protection after a member returns | linear, **not faster with more members** (2 leaders at most) | **measured:** K36, 16,384 stripes in 161 s (about 100 per second, my division; one host) | No K row for the limit; rebuild on return is W154's design | **Cap**: one at a time |
| usage inventory at start (`server_compute_roots_usage()`) | walks every fragment file, 4 threads | member start | linear | read; logs `storage-inventory: elapsed_ms` | | **Cap**: 4 threads for up to 24 roots |
| fragment files on one XFS store | one new file per fragment | `write()` | allocator CPU grows with live fragments on a striped store | **measured:** [K350](../k/K350.md) (cause partly located), [K351](../k/K351.md) | | **Yes** by K350 and K351 |
| metadata store (`src/kv/`) | every voter holds its whole group; block index and bloom per segment in memory, compaction | all metadata calls; member memory | memory linear in keys | read; **no measurement at scale** (the 4-billion-object test session is running) | Capacity is one member's disk and memory | n/a |
| compaction write amplification (`kv_compact.c`) | a merge rewrites every L1 file of the chosen key range, about 1/16 of the store once large | `open(O_CREAT)`, `mkdir()`, every `fsync()` that publishes chunks | **create cost linear in store size** | **unmeasured**: the KV scale session's estimate, about 10-20x at 100 million files, 100-200x at 1 billion, 400-800x at 4 billion | n/a |
| chunk rows (`meta_apply/chunk.c`) | one row per 128 KiB of file data: rows grow with stored bytes, not only with objects. 1 PiB is about 8.6e9 rows | `write()` + `fsync()`, `read()` | linear in bytes; packing (files up to 16 KiB) rewrites a file's row, it does not remove it | read | n/a |
| snapshot export and import (`host_snap_export_pass()`, `host_snap_import_pass()`) | whole group image | a member behind the retained log (about one 512 MiB window) or resyncing, or a new voter | linear in keys, in the GC thread | **measured:** [K108](../k/K108.md) (memory, now bounded; 20-31 million keys took about 26 min to catch up on the old code) | | n/a |
| periodic export (`host_maybe_snapshot()` to `host_snap_export_pass()`) | **each voter writes its whole group to a file every 512 MiB of Raft commands** (`EFS_RAFT_SNAP_BYTES`), follower behind or not | background, in the GC thread | per byte of log, linear in store size | **measured** outside a cluster: [K354](../k/K354.md), 3.5 s and 1.01 GB per group at 10 million files; rebuild, reclaim and packing wait meanwhile | n/a |
| snapshot export row count (`efs_kv_lsm_view_export`) | a 32-bit count of a group's live rows | a new or lagging member never catches up | **hard ceiling** near 4.29e9 rows per group (about 512 TiB of file data in chunk rows) | read: [K352](../k/K352.md) | n/a |
| segment descriptors (`kv_seg_open`) | one open file per 64 MiB segment; `EMFILE` reported as not found | member start, then all metadata writes | linear in store size | read: [K353](../k/K353.md) | n/a |
| packer (`packer.c`) | candidate count every 30 s; 64 inode shards per backfill pass; rate caps 5,000 files/s idle, 50 busy | small files after `close()` | count linear in unpacked files; **rate fixed per leader**, not per member | [K151](../k/K151.md) (about 50 s behind) | | n/a |
| segment rebuild and degraded or GC watermarks | count all marks each pass; one full prefix scan per start | background | linear in marks | read | | n/a |
| STATUS on a member (`handler.c`) | waits on the server lock or a key-store scan | `efs-mgmt status` | up to linear | [K255](../k/K255.md) (27 to 30 s unanswered) | | n/a |

## (d) Metadata group count (two today)

| Where | What grows | Who pays | Order | Evidence |
| --- | --- | --- | --- | --- |
| parity map (`efs_raft_shard_group()`), `g_group_leader[2]` (`inode_rpc.c`), fixed voters | nothing can grow: at most 2 leaders cluster-wide for 4,096 logical shards | all metadata writes | **hard ceiling** | read; [W66](../archive/metadata-scaling.md). One member leading both halved creates: **measured** [K256](../k/K256.md), its fix at VERIFY |
| one pump, one GC thread per member (`host_pump`, `host_gc_thread`) | every hosted group shares them; a follower's `fsync()` of one group delays the other's read round | `stat()`, lookup | worse with more groups per member | **measured:** [K341](../k/K341.md), fix at VERIFY |
| `host_bootstrap_lane()` in the report path (`raft_host.c`) | one commit per cross-group lane, **one after another**, up to 32 | `fsync()`, `close()` of a new large file | linear in cross-group lanes; with N groups the cross-group share tends to 1 | **measured:** [K342](../k/K342.md), 87 to 91 % of reports of 10 s or more; fix not landed |
| cross-group transactions and rights changes | extra sequential commits | `rename()`, `close()`, `stat()` beside a writer | more groups make cross-group the common case | **measured:** [round counts](metadata-rounds-20261210.md) (rename 3 to 8 commits), [K334](../k/K334.md), [K345](../k/K345.md) |
| `raft_dual_voter_conn()` (`inode_rpc.c`), REPORT | a report needs a member that hosts **both** groups | `fsync()` | does not generalise to N groups | read; [W66](../archive/metadata-scaling.md) item 4 |

## The five most likely to stop EFS scaling

1. **Two metadata groups on at most four members (W66).** Decide with: create, stat and rename rate at 3, 6 and 9
   members on separate hosts, load fixed and large enough to saturate 3, with each group leader's disk and CPU
   recorded. Control, in the K256 shape: the same load with both leaders on one member and on two, to separate "two
   leaders" from "one disk". Flat rate with leaders busy and members 5 and up idle confirms the limit.
2. **Metadata store cost grows with its size.** Each voter holds its whole group on one root; the predicted mechanism
   is compaction rewriting about 1/16 of the store per merge, so bytes written per byte inserted grow with the store
   (unmeasured), and a whole-group export runs every 512 MiB of log ([K354](../k/K354.md)). Decide with: write amplification per 1 % of the
   10 and 100 million rungs of the running KV scale test, then a real-create sample on the bulk-built 1 and 4 billion
   stores (the bulk build has no insert figure of its own), with export time and bytes per step.
   [K352](../k/K352.md) is already a hard ceiling below 4 billion files' worth of chunk rows.
3. **Data throughput not shown to rise with members (D48).** Decide with: T4 on 3, 6 and 9 distinct hosts, client
   load shown to saturate the 3-member cluster, all four ior categories.
4. **Heal and recovery are serial (one rebuild thread per leader, two-pass single-thread recovery).** Decide with:
   seconds from a member's return to zero degraded chunks at a fixed data size per member, at 3 and at 9 members.
   The same time at both means it does not scale.
5. **Per-member store paths that walk or serialise (K340 after restart, deletes, K331).** Decide with: write,
   `fsync()`, overwrite and unlink-reclaim rate at 4 and 14 stores per member, **after a restart of the members**,
   leaders and mount member fixed. This is D113's standing check, which is proposed and not built. The one run near
   it (K340, wave 443, unlanded patches, fresh stores) showed no gain from 14 stores over 4.

## Proposed rows (for the coordinator; none created)

Searched first: the register bodies, the decisions page, known errors, the guide and the POSIX limits page.

| Proposed title | One line |
| --- | --- |
| A member deletes a fragment by opening it on every store root | Overwrite and truncate reclaim cost grows with the store count (D113); K325 names the counters only, K340 the PUT walk |
| Reclaim deletes on four threads per member whatever the store count | Space after `unlink()` cannot use more drives (D113) |
| Degraded stripes are rebuilt one at a time by the group leader | Until a stripe is rebuilt, loss of a second member holding it makes `read()` return `EIO`; the window grows with data per member and does not fall with more members |
| All of a member's metadata sits on one store root | 24 drives, metadata on one (D113) |
| `statvfs()` asks every member one at a time | `df` costs the sum of the members' replies; one slow member stalls it |

**Pointer for K340, not a new row:** its fix proves a first write only when `fresh_roots` is set, which needs every
root new at this start (`storage_roots.c`). On any restarted member the walk returns, so K340's invariant does not
hold there while the row is at VERIFY. A member with data that restarts is the normal production state and
`fresh_roots` the exception: recommended to the coordinator that K340 does not close on fresh stores only, and that its
gate includes a run after restarting the members. Its owed line names a retry test, not this.

Not proposed: metadata placement (W66), the metadata store limits (K352, K353), the periodic whole-group export (K354), rebalancing and removal
(documented limit, W132), the read-path miss (first measure the miss rate).

## Limits of this page

Loops were found by name search for member, root, key-scan and group identifiers; a cost hidden under another name
is missed. **Client and mount count is a fifth axis, not covered.** Known sites: up to 256 connections per member per mount, each
with a member handler thread; session rows and receipt windows per shard; heartbeat and revoke fan-out. Lock
contention with thread count is not covered either (see the
[shared-state inventory](global-atomics-inventory-20261211.md)). K-row figures are quoted from the rows, not rechecked.
