# Alpha 1.1 design note: metadata rows (K362, K368, K352, K358), inputs to K360

Alpha 1.1 (D123). Paper only: no code, host or run. Verdict: **NOTRUN** (design input for fable). Read at devel `e9240f91c`; K363 row
sizes read at `claude/k363-hash64` `c6bc17b51` (not merged). Line numbers are devel's. Every size is derived from the
encoders unless it says "measured".

**Update, wave 624 (K377, fable):** the alpha 1.0 fix adds `explicit_at` to the inode row, 128 to 136 bytes, one format
bump with K374 and K376. Not on devel yet ([K377](../k/K377.md) is open). Row and per-file figures below are for the
136-byte row; figures marked "measured" were taken at 128.

A stored row costs `9 + key + value` bytes in a segment (`src/kv/kv_seg.c:235`) and in a snapshot image
(`src/kv/kv_lsm.c:2592`). A WAL record is `12 + sum(9 + key + value)` (`wal_encode`, `src/kv/kv_wal.c:163`).

## Findings to act on

1. K368: **no create write is a no-op.** All 7 rows change value, so "skip unchanged writes" saves 0 bytes. 3 of the 17
   reads are true repeats and can go with no format change. Byte savings need a format change.
2. K352: the code exports up to **4,294,967,295** rows and refuses the next; the row title says the limit is
   4,294,967,294. The snapshot image has no magic or version.
3. K363 (not merged): the comments beside `EFS_META_GC_VAL` and `EFS_META_DEGRADED_VAL` still say 112 and 120. The values
   are 40 and 48. For the K363 session; not edited here.
4. K358: more workers cannot beat the write rate of the one returned member. At 3 members there is no other target.
   Scaling rebuild time with member count needs re-placement, which needs a new row operation.

## 1. K362: row sizes after K363

POSIX: `open(O_CREAT)` adds inode and dentry rows, and `write()` + `fsync()` adds one chunk row per 128 KiB, on each
voter of the group. Nothing returns an error; the cost is disk, memory, merge and snapshot bytes.

### Per file and per chunk (lasting)

| row | key | value | fields of the value, in order (bytes) | encoder |
|---|---|---|---|---|
| inode (kind 2) | 11: shard 2, kind 1, ino 8 | **136** (128 before K377) | ino 8 (repeats key), generation 8, mode 4, nlink 4, parent 8, base_size 8, active_lanes 8, content_epoch 8, layout 1, pad 3, nents 4, layout_epoch 8, used_shards 8, uid 4, gid 4, mtime 8, atime 8, ctime 8, mtime_gen 8, parent_version 8, explicit_at 8 (K377) | `pack_inode`, `rows.c:307` |
| dentry (3) | 11 + name: parent 8 | 20 | ino 8, generation 8, type 4 | `pack_dentry`, `rows.c:489` |
| chunk (4) | 24: ino 8, gen 8, lane 1, index 4 | **108** (was 180) | object generation 8, coding profile 4, content_epoch 8, base_clip 4, 3 node ids 12, **3 sums 24** (was 96), stamp mark `CHK4` 4, image_stamp 8, writer uuid 16, epoch 4, seq 8, image_order 8 | `pack_chunk`, `rows.c:527` |
| chunk, packed | 24 | 204 | the above + 96-byte packed reference (record digest, unchanged by K363) | `packed_segment.h:14` |
| chunk, partial writes | 24 | +4 + 68n, n <= 8 | per delta: off 4, len 4, gen 8, epoch 8, seq 8, nodes 12, sums 24 (was 140 each) | `pack_delta_rec`, `rows.c:597` |
| lane (5) | 20: ino 8, gen 8, lane 1 | 96 | 12 x u64: max_end, max_mtime, max_ctime, seq, fenced_epoch, mtime_gen, append_bar, present, sweep_target, sweep_next_ci, swept_epoch, bar_gen | `pack_lane`, `rows.c:138` |
| lane authority (25) | 20 | 32 | format 4, chunk size 4, epoch 8, floor 8, lanes 4, pad 4 | `pack_lane_authority`, `rows.c:471` |
| content fence (24) | 20 | 24 + 24n | format, count, revision, complete_from, then (epoch, size, done) | `efs_meta_pack_fence_history` |

With entry headers: inode 156, dentry 55 (15-byte name), chunk **141** (was 213), lane 125 (at most 64 per file).

| file | before K363 | after |
|---|---|---|
| empty | 211 | 211 |
| one chunk (inode + dentry + lane + chunk) | 549 | **477** |
| one packed chunk | 645 | 573 |
| chunk rows per GiB of data, per voter | 1.75 MB | 1.16 MB |

Measured by K363 (`scripts/evidence/k363/row_bytes.c`, key + value only, 64 lane rows amortised over 1,024 chunks, no
9-byte header, in-memory KV, plain publish path): 211.2 to 139.2 bytes per chunk.

For chunk runs and the smaller inode (K362 candidates 1 and 4): 21 inode bytes are directory-only (layout, nents,
layout_epoch, used_shards). In a chunk value, coding profile, content_epoch, base_clip, stamp mark, writer uuid and epoch
(40 bytes) would normally be the same across one writer's run; this is inferred, not measured.

### Transient and bookkeeping rows

| row | key | value | note |
|---|---|---|---|
| op-id window (6) | 23 | 41 + 28n, n <= 16 | `efs_opid_window_pack`, `src/sim/opid.c:148` |
| alloc (1) / its version (7) | 3 / 4 | 8 / 8 | per shard |
| dseq (12) | 12 | 8 | per (directory, lane) |
| session-local (14) / lease (15) | 19 / 39 | 28 / 1 or 10 | |
| GC (21) | 24 | **40** (was 112) | nodes 12, ack 1 + 3, sums 24 |
| degraded (51) | 24 | **48** (was 120) | inode_gen 8, mask 1 + 3, nodes 12, sums 24 |
| PUT ticket (29) / orphan (53) | 51 / 53 | **124** (was 196) | `ticket_value`, `put_ticket.c:114` |
| PUT floor (30) | 23 | 12 | one per session stream |
| publication stage (52) | | **174** (was 246) | |
| publication receipt (26) / floor (27) | 51 / 43 | 40 or 64 / 12 | see below |

The FUSE `REPORT` path is ticketed, not durable (`unpack_report_ticket`, `raft_host.c`; `publish_ticketed`,
`publish.c:797`): it writes no receipt row, and retiring a ticket deletes it and advances one floor per stream. The
durable `PUBLICATION` command does write a floor **per (file, chunk, session)** that outlives the inode
(`publish.c:34`), but no product client sends it: `efs_client_publication_writeback` has callers only in tests
(`tests/test_publication_writeback.py`). So it adds nothing to the totals above. The server still accepts the request;
whoever wires it up adds about 64 lasting bytes per chunk.

Not sized: session record, xattr, lock, append and truncate receipts, transaction decision/guard/reduce, expiry,
delegation, symlink target, pack segment object.

**Format change.** None beyond K363's (`CHK4`, fragment record 3, identity 16, protocol 25). Further K362 candidates
(shared key prefixes, chunk runs, smaller inode) each need a new segment, image or row mark, refused on mismatch.

**For K360, WAL.** Each publish logs the chunk value in full, so K363 saves 72 value bytes per chunk in the WAL too.

**For K360, merge.** A create writes no chunk row, so K363 does not move the 100M create figures. It cuts data-file chunk bytes
by about a third, which changes byte totals, not the merge policy. Do not tune policy constants on a row size.

## 2. K368: one create in the apply path

POSIX: every `open(O_CREAT)` is one apply on each voter. No error; the cost is CPU per create and WAL bytes.

Counted by reading for the **bench path**: `efs_meta_apply_create_file_log_op` (`src/bench/kv_ops.c`), LOCAL parent,
no lease, `create_file_batch` in `src/meta/meta_apply/create.c`. It gives exactly 17 gets and 7 puts.

| # | get | at | verdict |
|---|---|---|---|
| 1 | parent inode | `create.c:149` | needed |
| 2 | session floor | `create.c:175`, `init.c:232` | needed |
| 3 | op-id window | `init.c:240` | needed (replay) |
| 4 | name intent | `create.c:191` | needed (K189) |
| 5 | parent inode again | `create.c:196` to `lookup_at` | **drop**: call `efs_meta_apply_lookup_row_tx(kv, &parent_row, ...)` (`lookup.c:245`) |
| 6 | dentry | same | needed (`EEXIST`) |
| 7 | alloc watermark | `create.c:223` (efsd: `:219`) | needed |
| 8, 9 | candidate inode row, its version | same | keep: log-path rows carry no version, so both checks find different collisions |
| 10, 11 | alloc intent, alloc version | `create.c:268` (`alloc_key_claim`) | mergeable, format change (below) |
| 12 | dseq | `create.c:343` | mergeable, format change (below) |
| 13 | session floor again | `init.c:274` | **drop**: pass the probe's floor to `opid_item` |
| 14 | op-id key intent | `init.c:282` | needed |
| 15 | op-id window again | `init.c:284` | **drop**: pass the probe's value to `opid_item` |
| 16, 17 | new-inode intent, parent intent | `create.c:392`, `rows.c:27` | needed (16 may be implied by 10; not proven) |

efsd's own path differs: a mounted create with a session adds a session get (`create.c:169`) and a lease put
(18 gets, 8 puts). That get reads the same session-local key as gets 2 and 13 when the lease uuid is the op-id's
(enforced for pending creates), so it is a fourth repeat that the same change drops. With a HASHED parent the parent put
becomes a 96-byte lane put (the parent is rewritten only for a new lane bit), the parent intent check is replaced by a
lane get (`create.c:290`) and a lane intent check (`rows.c:23`): 19 gets with a session.

| put | WAL bytes (17-byte name) | rewrites a key already there | needed |
|---|---|---|---|
| dentry | 57 | no | yes |
| new inode | 156 | no | yes |
| parent inode | 156 | yes (mtime, ctime, nents) | yes |
| op-id window | 101 | yes | yes |
| alloc | 20 | yes | yes |
| alloc version | 21 | yes | only as the log/transaction allocator's compare value |
| dseq | 29 | yes | only as `rmdir`'s emptiness witness |
| total + 12 | **552** | | |

At 128 bytes the total was 536, which matches K360's measured WAL bytes per create; 552 is derived, not measured (a
HASHED parent writes a lane row instead, so it gains 8, not 16). Keys plus values come to 477 (461 at 128, against
K368's measured 457), and the two new entries to 213, 195 without headers (205 and 187, against its 202). The small
differences are not explained here. So a create will submit about **473** bytes [derived: 457 + 16], 210 of them new.

**Smallest change (no format change):** drop gets 5, 13 and 15: 17 to 14. Function signatures only.

**Optional, no format change:** intent rows are written by a transaction's PREPARE and removed when it resolves or
aborts (removal paths not all traced). A per-group in-memory
count of intent rows would let gets 4, 10, 14, 16, 17 be skipped when it is 0. These are misses that Bloom filters
already answer, so the gain is CPU only. Measure before building.

**Format change (small gain: 2 puts, 2 gets, 50 WAL bytes, 9 %):**
- Alloc version: guard the watermark by value, as `dseq` already is (`txn.c:735`). Needs proof that the watermark
  never goes back; `init.c` defends against SNAP-lag rewinds today, so this is not given.
- Dseq: in a HASHED directory the lane row's `seq` rises in the same batch and could be the witness. A LOCAL directory
  needs a monotone 8-byte field in the inode row. `dir_txn_busy` (`readdir.c`) and the cross-group `REDUCE_ADD` key off
  dseq and must move with it. Needs a transaction review.
- Refusal gate: replicas must apply the same rows, so bump both the store identity and the protocol version.

**For K360, WAL and merge.** The 5 rewrites (327 of 540 item bytes) pay full price in the WAL. With few hot directories the memtable
keeps one version of each, so flush and merge see little of them; with random parents the parent inode and dseq rows do
reach merges. Changing rows also moves K360's 457-byte denominator, down when rows go and up with `explicit_at`. Fable pinned the
bar at **a fixed 4.57 KB of device bytes per create, WAL included** (wave 575), so K377 does not move it: it is about
9.7 times the 473 bytes a create will submit.

## 3. K352: the snapshot row limit

POSIX: no call fails at once. Past the limit a new or lagging member can never catch up, so the cluster runs with one
copy fewer, and losing another member can stop the group.

Source: the image is `u32 count`, then `count` records `[op 1][klen 4][vlen 4][key][value]`.
- `efs_kv_lsm_view_export`: `nitems` is `uint32_t` (`kv_lsm.c:2513`), refused at `0xffffffff` before writing one more
  (`:2588`), written over the 4 placeholder bytes at the end (`:2641`).
- Readers: `imp_rd.left` (`kv_snap.c:474`, `:538`), `efs_kv_import.n_in`/`n_loc` (`:484`) and `efs_kv_import_stat`.
- The follower exports its own image before the merge, so it hits the same limit even if the leader did not.
- `imp_scan` uses a `uint32_t i` as "not the first record" (`:613`); at 2^32 it skips one order check.
- The wire offset is already 64-bit (`prev_index`, `include/efs/raft.h`).

Chunk rows reach the limit at 512 TiB of file data per group. K363 does not change the row count.

**Format change.** Header `[8-byte magic and version][u64 count]`; `uint64_t` in the export, both readers and the stat.
Refusal gate: the magic (an old image is refused), plus a protocol bump, since the image travels between members.
`efs_kv_group_export`/`efs_kv_group_import` (the in-memory form, 32-bit length too) have callers only in tests: change
them with it or delete them. Not checked: 32-bit counts outside the snapshot path (segment, manifest, query catalog).

**For K360, WAL.** None: the image is not logged.

**For K360, merge.** Count and export length must be 64-bit in any new manifest or level metadata. If K360 ends with range or
level files that can be shipped as they are, catch-up could send files with a manifest instead of a re-serialised
image, and the count would disappear. Decide that before building the new header.

## 4. K358: rebuild one stripe at a time

POSIX: until a degraded stripe is rebuilt, losing a second member that holds it makes `read()` return -1 `EIO`.

Source:
- One GC thread per member runs `host_rebuild_pass` (`raft_host.c:14139`) for each group it leads, then
  `server_segment_rebuild_pass`. Two groups, so at most two members work.
- A pass takes up to 256 chunk marks (`:14138`) or 64 segment marks, within 1 s.
- `dg_one` (`:14037`) is fully serial: GET source a (`:14082`), GET source b (`:14084`), XOR, check, PUT to the returned
  member (`:14109`), then one Raft `CLEAR` command per mark (`:14128`, `dg_propose_clear:14027`), waited for (`host_bg_propose:11280`).
- Measured by K36: 16,384 stripes in 161 s, about 100 per second on one host. At that rate, 1 TB of 64 KiB fragments
  (about 15 million) takes about 42 hours (arithmetic).

The mark key names no target node, so work cannot be split by target without reading each value.

| step | change | what limits rebuild time then | format change |
|---|---|---|---|
| A | window of N stripes in flight in the leader, per-node caps; one `CLEAR` command carries many marks | leader's network (it moves 3 fragments per stripe) or the target's writes | batched clear command (protocol bump) |
| B | leader hands batches of marks to members (the target is the natural worker): pull 2, XOR, write; leader only clears | the target's writes | rebuild request/reply messages |
| C | **re-placement**: write the missing fragment to another member and change the chunk's node list | total write bandwidth of the survivors: scales with members, N >= 4 | a compare-and-set command that changes `nodes[i]` in a chunk row, delta record or pack segment object; a GC record for the old location |

A and B remove the serial cap. Only C meets the row's invariant. C must also settle: client chunk maps that still name
the old member, the old member returning with the stale fragment, and whether to re-place at once or after an absence
timeout. Measure 3 and 9 members (the row's owed test) after A, before designing C in detail.

**Refusal gate.** A and C add commands that sit in the Raft log, so bump the store identity as well as the protocol
version.

**For K360, WAL.** Serial `CLEAR`s mean one Raft entry, and most likely one single-batch KV WAL commit, per stripe on
every voter: the case K360 found dominated by fsync (whether efsd's apply hold ever groups them was not read). Step A's
batched clear fixes that too.

**For K360, merge.** Marks, GC records and tickets are queues: written once, deleted soon, scanned from a cursor. A rebuild of
a whole member writes and deletes millions of mark rows in one key range. Per-range fold triggers should count
tombstones, not only files, so a scan does not walk deleted marks. If K362 chunk runs are built, a run needs per-chunk
node ids or must split on re-placement; decide that before the run format is fixed.

## Questions for fable

1. K360 bar: absolute 4.57 KB per create, independent of K368?
2. K368: take the 3-get change alone, and defer the alloc-version and dseq changes (9 % of WAL, transaction review)?
3. K352: fixed header change now, or wait for K360's file-shipping decision?
4. K358: is re-placement (C) wanted in alpha 1.1?
