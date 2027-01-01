# Consolidation review, round 2

## Source answers

### Q1 · K435

`sc_collect` (src/server/reclaim.c 1510–1538) removes the certificate, so after collection `storage_fence_read` and `storage_fence_begin` (put_fence.c 96–100, 160–169) return a zero floor and every check used to say BUSY, even for the exact ACTIVE epoch accepted by `server_raft_host_submit` (raft_host.c 19742–19764, `host_storage_fence_members` 19010–19068). The check in `server_raft_host_storage_session_fence` (20460–20476) now accepts an exact ACTIVE replay without a local rejection if a ReadIndex confirms the preceding epoch finished (20124–20141, `finish_fence` in src/meta/session.c 381–419). After three restarts and collection on every member, FINISH at 2 succeeded after one redirect, epoch 3 failed with −14 and the old upload was refused on all three members.

### Q2 · Shared directory

`ino_slot` and `ino_dirty` (src/kv/kv_lsm.c 1381–1401) share 4,096 counters, so a parent edit or slot collision can invalidate a saved row. CREATE exceeded 1% in both cohorts even though `rpc_send_recv_shard_once` (src/client/inode_rpc.c 1615–1727) recovered every call. In src/server/raft_host.c, `host_lookup_once` (22770–22786) and `host_create_ex` (23658–23675) now repeat the read through `efs_meta_apply_lookup_tx` when the revision changed, retaining the single read on a stable local parent.

| Clients | Request | BUSY replies per 100,000 calls | All replies incl. retries | BUSY per 100,000 replies | Program errors |
|---:|---|---:|---:|---:|---:|
| 16 | LOOKUP | 4 | 100,004 | 4.0 | 0 |
| 16 | CREATE | 2,549 | 103,840 | 2,454.7 | 0 |
| 64 | LOOKUP | 154 | 100,154 | 153.8 | 0 |
| 64 | CREATE | 6,873 | 110,754 | 6,205.6 | 0 |

One run before the change at `26bf711a5e9f`, three voters on fcstor012 over TCP, clients on fcstor003. The measurement build of efs-bench started independent clients behind a barrier, each calling `bench_create_empty` on disjoint names in the same new directory (1408 or 3869), then issuing an uncached inode LOOKUP and comparing the inode. Counts at reply decode include all BUSY causes, including after the directory split. They measure what a client saw and cannot isolate revision conflicts. Scripts and totals are in `26bf711a5e9f/q2bat.sh` and `q2bat.summary`.

### Q3 · Storage indexes

A single fcstor003 probe at `26bf711a5e9f` exercised the real note functions on 1,000,000 synthetic regular fragments (member 1, consecutive inodes from 2, chunk and fragment 0, generation 1, export 1). Each key stayed on its original four-path hash home when path five was added. A competing thread called the same note function on an existing entry as the grower acquired its write lock at 786,432 entries. Times cover that part of a PUT alone. See `26bf711a5e9f/resizes.sh` and `resizes.summary`.

| Table | Entries / allocated slots | Allocated bytes / stored fragment | Bytes / indexed key | Exclusive rehash | Competing PUT wait including note |
|---|---:|---:|---:|---:|---:|
| K391 | 1,000,000 / 2,097,152 | 83.89 | 83.89 | 48.590 ms | 48.600 ms |
| K505, four paths | 0 / 0 | 0 | — | — | — |
| K505, five paths | 799,818 / 2,097,152 | 83.89 | 104.88 | 40.452 ms | 40.460 ms |

**K391.** In src/server/store.c, `frag_idx_entry` (477–480) costs 40 bytes per slot, so doubling at 75% occupancy costs about 53–107 bytes per indexed key between grows, plus the old array during rehash. With inventory enabled, `fragment_write_note` and `up_note` (910–918, 702–741) take the read lock for a matching root and the write lock for new or changed entries, blocking other users throughout growth. Proposal only — cap the array, stop inserting new keys at the load limit, preserve duplicate tracking on hits and disable absence proofs on overflow so `up_lookup` (775–805) falls back to the ordinary scan on misses.

**K505.** `compute_dir_usage` (3923–3970) calls `frag_idx_note` (550–574), which skips home paths, uses a read lock for matching hints and takes its own write lock for insertions and changes, including `frag_idx_resize` (517–532) with the same slot cost and growth policy. The fifth path displaced 79.9818% into this table, consistent with only one in five hash homes staying put. Proposal only — cap the array, keep updating existing hints, skip new ones at 75% and let `read_fragment_verified` (3721–3778) use its existing home-first scan.
