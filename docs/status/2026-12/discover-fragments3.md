# D8. Three-fragment assumptions

Source baseline: `devel` at `afbb48a296717debd61ba6f6e005c867a8570e9e`.
This was a static review for alpha 2.0 placement. The inventory covers tracked
`src/` and the related public headers in `include/efs/`. No EFS run was performed.

Graphify explain was tried first with `EFS_NUM_FRAGMENTS`. The existing graph
had no node for that spelling. The related-node query surfaced the codec,
client read/write, packed segments and rebuild. Line references below are to
the pinned source. Searches followed the count, profile, codec calls, fragment
sizing, literal slot indices, missing bits, proof thresholds and placement
minimums. The source index records the search coverage and includes supporting
call sites. Static review can miss implicit dependencies expressed through
unrelated identifiers. Generated and vendored code, tests, runtime behavior
and stored samples are outside this review.

## Encoding and reconstruction

| File:line | Function or struct | Assumption | Class |
|---|---|---|---|
| `include/efs/common.h:33–34,43–45,47,224–226` | Fragment size constants, `efs_frag_size` | Three slots. Default and maximum data fragment sizes are half the respective chunk sizes. The independently sized metadata page also uses a half-page fragment. | constant |
| `src/data/erasure.c:54,63,95,100–137` | Encode and decode | Ordered roles D0, D1, XOR parity. Zero-pad two equal data halves. Decode takes two surviving indices and one missing index and branches on that index. | rule |
| `include/efs/erasure.h:25,34` | `efs_rebuild_fragment`, segment geometry | Rebuild produces one XOR output from two inputs. Segment alignment makes both halves multiples of 4 KiB. | rule |
| `src/client/read.c:579–724,1272–1308` | Chunk and delta reads | Target the two data halves first, read parity on failure, and require two verified fragments. Delta reads also stop at two. | rule |
| `src/common/packed_reader.c:5–9,20–65` | Packed read scratch and decode | Three node and digest slots, three half-size fragment buffers and a full decoded image. Fetch any two of three. | rule |
| `src/server/packer.c:991–1046,1350–1367` | Packed segment encode and decode | Explicit three-half scratch allocation. Segment reads collect two surviving fragments and pass one missing index. | rule |

## Placement and durability

| File:line | Function or struct | Assumption | Class |
|---|---|---|---|
| `include/efs/membership.h:29–30`, `src/common/membership.c:29,100,224–230` | Formation validation and decoding | Storage formation floor is three, encoded in the rules for membership records and initial distinct IDs. | rule |
| `src/common/placement.c:273,307` | Capacity calculation | For a candidate count of stripe units, require three placements per stripe and credit two logical units. | rule |
| `src/client/write.c:5386,5567–5890,6369–6435` | PUT scheduling and placement | Two acknowledgements satisfy the data write path. Placement must supply three distinct members. Replace unavailable destinations where possible or retain one missing slot with degraded protection. | rule |
| `src/client/data_commit.c:230,748–808` | Commit proof and unresolved writes | Two durable slots suffice subject to resolving open PUTs or recording the missing slot. Retry branches and diagnostics name the three slot states. | rule |
| `src/common/publication.c:121`, `src/common/pack_ledger.c:15` | Publication and pack ledger validation | Member-ID bitmaps must cover at least three targets. These fields are indexed by member ID. | rule |
| `src/server/packer.c:1092–1136` | Pack PUT completion | Prefer full durability, retry with spares, or accept exactly one missing fragment with a committed degraded marker. | rule |

## Literal slot dependencies

| File:line | Function or struct | Assumption | Class |
|---|---|---|---|
| `src/client/write.c:6156,6163` | `put_fragments_parallel_run` | Sums acknowledgements for slots 0, 1 and 2 before and after a PUT batch to detect progress. | rule |
| `src/client/write.c:6374` | PUT placement validation | Pairwise compares the three named destinations to enforce distinct members. | rule |
| `src/client/write.c:6513–6546` | `hash_write_fragments` | Digests 0 and 1 describe the data halves, digest 2 describes XOR parity. If one half is zero, parity reuses the other half's digest. A wholly zero chunk initializes all three named slots. | rule |
| `src/client/write.c:7333–7345` | `dcache_put_now_budgeted` | Pointers 0 and 1 alias the two input halves. Slot 2 points to a separate parity buffer. The outgoing vector explicitly lists all three. | layout |
| `src/client/read.c:564–566,592–594,853–864` | Chunk read and span fast path | Zero-data shortcuts inspect all three named digests. The read maps two fragment buffers into the output halves and uses scratch for slot 2. | rule |
| `src/client/read.c:449–457` | `packed_short` | Three-entry status buffer, three explicit member/status pairs and a diagnostic that reports two required out of three. The fill uses the macro while the buffer stays width three. | layout |
| `src/client/data_commit.c:474–476,807–808` | `stripe_log` and COMMIT failure reporting | Formats three node IDs and fragment states. Explicitly checks each of three slots for loss when selecting the failure reason. | rule |
| `src/client/write.c:862,5316,6323,6379,6427,6468` | Write and placement diagnostics | Output enumerates exactly three destination IDs. | rule |
| `src/client/bufpool.c:67–87,611–612` | Drain reserve and allocation | Uses half the default chunk size as a length threshold for protecting parity room from drain copies. Budgets a copy and parity for forward progress. | rule |
| `src/common/packed_reader.c:41–52` | `efs_packed_read_base_scratch` | Scans three slots for two good indices and derives the missing index as 3 minus both indices, using 0 + 1 + 2 = 3. | rule |
| `src/server/packer.c:991,1019–1020` | Packed segment PUT | Allocates three half-sized fragment slices. Initializes slots at offsets zero, one fragment and two fragments. | layout |
| `src/meta/meta_apply/pack.c:337–340`, `src/server/segment_rebuild.c:640,650` | Packed degraded row validation | Literal bound 7 limits the stored mask to three bits. Clear requires a singleton mask. | rule |
| `src/sim/sim.c:1091,1097` | Simulator fragment fault path | Rejects ordinals at or above three and declares a three-entry placement array. | layout |

The literal pass checked slot subscripts, fixed arrays, thresholds, capacity
arithmetic, XOR and parity handling, mask bounds and named geometry. Shard
parity, group-indexed two-entry arrays, three-byte metadata key prefixes and
ordinary wire byte offsets were excluded. This was a search-led source
review, without exhaustive proof of every implicit dependency.

## Wire and disk formats

| File:line | Function or struct | Assumption | Class |
|---|---|---|---|
| `include/efs/protocol.h:1766–1792,1946–1996` | `efs_chunk_rec` and pack/unpack | Wire header and delta stride depend on the three location/digest slots through C layout. Missing bits are indexed by slot and only zero or one missing bit is valid. | layout |
| `include/efs/protocol.h:399–401`, `src/common/record_decode.c:118–119` | Rebuild mark and recovery probe | Rebuild mark carries a full stripe location and digest vector. Recovery probe fragment ordinal validation uses the stripe width. | layout |
| `include/efs/meta_cmd.h:149,229`, `include/efs/meta_apply.h:1178`, `src/server/raft_host.c:128,147,2972,2992` | Publication commands and staged publication | Encoded lengths depend on the placement and digest vectors. Host publication flags reserve a contiguous missing-slot field. | layout |
| `src/meta/meta_apply/apply_internal.h:39–52`, `src/meta/meta_apply/rows.c:536–563,596–625` | Chunk value and delta records | Disk encoders and decoders use consecutive location and digest vectors. The delta stride is 68 bytes at width three. | layout |
| `include/efs/meta_apply.h:1407–1415`, `src/meta/meta_apply/gc.c:8–35,360–394` | GC and degraded rows | Disk rows contain the full three-slot location and digest vectors. Row lengths and field offsets depend on stripe width. | layout |
| `include/efs/frag_record.h:36–46`, `src/common/frag_record.c:14–16`, `src/server/segment_store.c:156,245,418,528`, `src/server/store.c:790` | Fragment record identity and payload | Profile 1 denotes K2F1 for chunk and segment fragment tails. A segment stores one half-geometry payload per fragment. The tail identifies one slot. | layout |
| `include/efs/protocol.h:528`, `src/client/read.c:374`, `src/common/record_decode.c:106–112`, `src/meta/put_ticket.c:55–57` | Segment and upload payload geometry | Segment PUT carries geometry/2 bytes. Ticketed upload validates a half-chunk fragment and the K2F1 profile. | layout |
| `include/efs/pack_mapping.h:134`, `src/server/segment_rebuild.c:640,650` | Packed degraded row | Four-byte row. Reader limits first-byte masks to 1…7. The mark can record multiple absent slots, while successful repair and clear require a singleton. | layout |

## Recovery and reclamation

| File:line | Function or struct | Assumption | Class |
|---|---|---|---|
| `src/server/recovery.c:536,723`, `src/meta/meta_apply/gc.c:628` | Recovery scan and degraded mark | A second missing slot makes an existing degraded stripe unrecoverable. Persist one missing slot per object. | rule |
| `src/server/raft_host.c:14361,14500–14546` | Chunk repair | Identify a singleton missing slot and take the next two indices modulo three as the rebuild inputs. | rule |
| `src/server/segment_rebuild.c:417,468,551–593` | Segment repair | Same two surviving indices and one output. All three buffers represent half-geometry fragment lengths. | rule |
| `src/server/raft_host.c:12626–12647,13166` | GC acknowledgement aggregation | Batch size scales with one acknowledgement slot per fragment. | rule |

The D38 three-voter metadata Raft arrangement is a consensus rule. Data
fragment durability and Raft majority must be reviewed independently.
Formation uses `EFS_FORMATION_MIN` in both membership and bootstrap
(`src/server/raft_host.c:16371,17108,17257,17307,17621`), so that shared
constant deserves separate attention. Likewise the writer uses slot-indexed
missing masks while pack and publication ledgers also track member-ID masks.

## Source index

Repeated references within one source scope are grouped. Layout covers both
in-memory shapes and serialized records, as specified in the tables above.
The index includes geometry consumers, validation and instrumentation.

The index lists 659 source lines across 64 files.

| File:line | Function or struct | Assumption or dependency | Class |
|---|---|---|---|
| `include/efs/common.h:33` | `EFS_FRAGMENT_SIZE` | Fixed stripe width, half geometry, formation minimum or K2F1 profile ID | constant |
| `include/efs/common.h:34` | `EFS_MAX_FRAGMENT_SIZE` | Fixed stripe width, half geometry, formation minimum or K2F1 profile ID | constant |
| `include/efs/common.h:45` | `EFS_META_FRAGMENT_SIZE` | Fixed stripe width, half geometry, formation minimum or K2F1 profile ID | constant |
| `include/efs/common.h:47` | `EFS_NUM_FRAGMENTS` | Fixed stripe width, half geometry, formation minimum or K2F1 profile ID | constant |
| `include/efs/common.h:56` | `Declaration` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `include/efs/common.h:224, 226` | `efs_frag_size` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `include/efs/erasure.h:15, 21, 41, 42` | `Declaration` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/frag_record.h:46` | `EFS_FRAG_PROFILE_K2F1` | Fixed stripe width, half geometry, formation minimum or K2F1 profile ID | constant |
| `include/efs/membership.h:30` | `EFS_FORMATION_MIN` | Fixed stripe width, half geometry, formation minimum or K2F1 profile ID | constant |
| `include/efs/meta_apply.h:322` | `EFS_META_PROFILE_K2F1` | Fixed stripe width, half geometry, formation minimum or K2F1 profile ID | constant |
| `include/efs/meta_apply.h:328` | `EFS_META_PROFILE_RESERVED` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `include/efs/meta_apply.h:400, 401` | `efs_meta_chunk` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/meta_apply.h:486, 487` | `efs_meta_delta` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/meta_apply.h:1178` | `EFS_PUB_STAGE_LEN` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/meta_apply.h:1407` | `EFS_META_GC_VAL` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/meta_apply.h:1408` | `Declaration` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `include/efs/meta_apply.h:1414` | `EFS_META_DEGRADED_VAL` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/meta_apply.h:1415` | `efs_meta_degraded` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `include/efs/meta_apply.h:1423, 1424` | `efs_meta_degraded` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/meta_apply.h:1483, 1485, 1487, 1489` | `Declaration` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/meta_cmd.h:149, 229` | `Declaration` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `include/efs/metadata.h:32, 33` | `efs_chunk_delta` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/metadata.h:39, 40` | `efs_chunk_entry` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/metadata.h:65, 76` | `efs_chunk_read_key` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `include/efs/metadata.h:514, 515` | `Declaration` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/pack_mapping.h:30, 31` | `efs_pack_object` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/packed_reader.h:27, 28, 31, 32` | `Declaration` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/placement.h:18, 25, 36, 41, 49, 55, 68` | `Declaration` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/protocol.h:400` | `Declaration` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `include/efs/protocol.h:1770` | `EFS_CHUNK_REC_F_MISSING_MASK` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/protocol.h:1778` | `efs_chunk_missing_valid` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `include/efs/protocol.h:1791, 1792` | `Declaration` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/put_ticket.h:37, 38` | `efs_put_ticket` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `include/efs/put_ticket.h:83` | `EFS_PUT_ORPHAN_ALL` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `include/efs/put_upload.h:20` | `efs_put_upload_header` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `include/efs/sim.h:37` | `Declaration` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `include/efs/writer_ranges.h:300` | `efs_writer_plan_report` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/bench/bench_local.c:290, 292, 304, 305, 307, 322, 323, 325` | `ceil_raw` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/bench/bench_local.c:421` | `slot_put` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/bench/bench_local.c:446` | `slot_get` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/bench/kv_ops.c:173` | `publish` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/bench/kv_ops.c:176` | `publish` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/bufpool.c:71` | `BUF_PARITY_RESERVE` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/bufpool.c:73` | `Declaration` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/bufpool.c:81` | `parity_reserve_locked` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/bufpool.c:87` | `scratch_room_locked` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/bufpool.c:611, 612` | `buf_alloc` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/client_internal.h:521, 522, 815, 831, 1172, 1173, 1175, 1198, 1199, 1200` | `Declaration` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/client_internal.h:816` | `efs_client_frag_size` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/client_internal.h:828` | `Declaration` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/client_internal.h:833` | `Declaration` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/data_commit.c:44, 45, 46` | `stripe` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/data_commit.c:180, 181, 182` | `stripe_note_locked` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/data_commit.c:188, 205` | `stripe_note_locked` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/data_commit.c:218, 219, 220` | `efs_client_stripe_note` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/data_commit.c:225` | `efs_client_stripe_note` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/data_commit.c:230` | `efs_client_stripe_note` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/data_commit.c:474, 475` | `stripe_log` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/data_commit.c:582, 648, 738` | `stripe_prove` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/data_commit.c:618` | `prove_todo` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/data_commit.c:784` | `stripe_prove` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/efs_bench.c:83` | `ensure_tls_reqs` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/efs_bench.c:106, 121, 122, 123, 124, 224, 225` | `put_chunk_fanout` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/efs_bench.c:116` | `put_chunk_fanout` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/efs_bench.c:126, 133, 200, 227, 317` | `put_chunk_fanout` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/efs_bench.c:386` | `worker_main` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/efs_bench.c:393` | `worker_main` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/efs_bench.c:1377, 1384` | `main` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/inode_rpc.c:3442` | `efs_client_rpc_degraded_mark` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/node_cache.c:592` | `Declaration` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/node_cache.c:1382, 1383` | `efs_client_nodes_wait_answer` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/node_cache.c:1384, 1385` | `efs_client_nodes_wait_answer` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/ops.c:202, 203` | `efs_client_set_chunk` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/put_ticket_owner.c:245, 246` | `ledger_add` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/put_ticket_owner.c:250` | `ledger_add` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/put_ticket_owner.c:266` | `ledger_add` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/client/put_ticket_owner.c:566, 567` | `efs_client_put_admit` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/read.c:33` | `frag_ptrs` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/read.c:337` | `packed_fetch_ctx` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/read.c:374` | `packed_fetch_run` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/read.c:416` | `packed_fetch` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/read.c:438, 450` | `packed_short` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/read.c:449, 451, 452, 453, 454, 455, 456, 457` | `packed_short` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/read.c:469` | `read_reprobe_down` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/read.c:472, 476` | `read_reprobe_down` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/read.c:490, 492, 530, 599, 618, 628` | `efs_client_decode_placed_chunk_attempts` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/read.c:533, 545, 588, 601, 700, 711, 726` | `efs_client_decode_placed_chunk_attempts` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/read.c:564, 565, 566, 592, 593, 594` | `efs_client_decode_placed_chunk_attempts` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/read.c:853, 854, 855, 856, 857, 858, 862, 863, 864` | `fetch_mapping` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/read.c:1265, 1266` | `overlay_one_delta_ex` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/read.c:1274, 1281, 1287, 1313` | `overlay_one_delta_ex` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/read.c:1308` | `overlay_one_delta_ex` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/read_peer_order.h:29, 30, 32` | `efs_read_peer_prefer` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/read_peer_order.h:33, 39` | `efs_read_peer_prefer` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/write.c:562, 563` | `put_id` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:675, 676` | `putid_note` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:846` | `putid_miss_note` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:862` | `putid_miss_note` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/write.c:870` | `report_fill_owned` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:4909` | `put_full_lines` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:4969` | `put_full_slots_final` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:4976` | `put_full_slots_final` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/write.c:5007` | `put_full_no_stripe` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/write.c:5292` | `degraded_ack_log` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:5316` | `degraded_ack_log` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/write.c:5325, 5326, 5327` | `put_drain_verdict` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:5379` | `put_attempt_futile` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:5383` | `put_attempt_futile` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/write.c:5404, 5405, 5406, 5407, 5408, 5409, 5410, 5416, 5417, 5418, 5451` | `put_fragments_parallel_once` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:5432, 5436, 5452, 5458, 5511, 5565, 5572, 5619, 5663, 5664, 5666, 5733, 5809, 5810, 5812, 5869` | `put_fragments_parallel_once` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/write.c:5567, 5606, 5654, 5717, 5799, 5876, 5890` | `put_fragments_parallel_once` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/write.c:5992` | `reroute_untried_fragments` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:5998, 6028` | `reroute_untried_fragments` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/write.c:6072` | `degraded_record` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:6093` | `put_quota_has_spares` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:6103` | `put_quota_has_spares` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/write.c:6127, 6129, 6130, 6131, 6140, 6143, 6144` | `put_fragments_parallel_run` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:6148, 6165, 6182, 6287, 6295, 6304, 6313` | `put_fragments_parallel_run` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/write.c:6156, 6163, 6323` | `put_fragments_parallel_run` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/write.c:6348, 6349, 6351, 6390, 6391, 6411, 6452` | `put_fragments_parallel_body` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:6374, 6379, 6427, 6468` | `put_fragments_parallel_body` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/write.c:6404, 6413, 6418, 6449, 6454, 6459` | `put_fragments_parallel_body` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/client/write.c:6489, 6490, 6492` | `efs_client_put_fragments_parallel` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:6507, 6511` | `hash_write_fragments` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:6523, 6524, 6525, 6530, 6532, 6535, 6537, 6540, 6542, 6544, 6546` | `hash_write_fragments` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/client/write.c:6590, 6591` | `chunk_put_job` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:6677, 6678` | `Declaration` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:7339, 7345, 7346, 7351, 7453, 7454` | `dcache_put_now_budgeted` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/client/write.c:7340, 7341, 7342` | `dcache_put_now_budgeted` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/common/checksum.c:73, 74` | `efs_zero_frag_digest_init` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/common/checksum.c:83, 88` | `efs_hash_zero_fragment_len` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/common/checksum.c:103` | `efs_hash_zero_fragment` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/common/checksum.c:114, 116, 117, 122, 123, 125, 126` | `efs_bytes_are_zero` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/common/frag_record.c:11` | `ident_valid` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/frag_record.c:14, 16` | `ident_valid` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/common/membership.c:29` | `efs_membership_valid` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/membership.c:100` | `efs_membership_decode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/membership.c:224, 228, 230` | `efs_membership_from_nodes` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/pack_ledger.c:15` | `valid` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/packed_reader.c:9` | `efs_packed_read_scratch_size` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/common/packed_reader.c:20, 39` | `efs_packed_read_base_scratch` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/packed_reader.c:34, 41, 51, 52` | `efs_packed_read_base_scratch` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/common/packed_reader.c:61` | `efs_packed_read_base_scratch` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/packed_reader.c:64` | `efs_packed_read_base` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/placement.c:40` | `efs_fragment_nodes_valid` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/placement.c:44` | `efs_fragment_nodes_valid` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/placement.c:57` | `place_consecutive` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/placement.c:60` | `place_consecutive` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/placement.c:67` | `place_wide` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/placement.c:73, 79` | `place_wide` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/placement.c:92` | `efs_get_placement` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/placement.c:107, 109` | `efs_place_fragments` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/placement.c:134` | `efs_place_fragments` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/placement.c:178` | `efs_pack_destinations` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/placement.c:185, 187` | `efs_pack_destinations_skip` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/placement.c:190, 191, 194` | `efs_pack_destinations_skip` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/placement.c:201` | `efs_pack_spare` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/placement.c:214` | `efs_pack_spare` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/placement.c:224` | `efs_place_spare` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/placement.c:229, 234` | `efs_place_spare` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/placement.c:273` | `cap_fits` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/common/placement.c:288, 297` | `efs_capacity_logical` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/placement.c:307` | `efs_capacity_logical` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/common/publication.c:30` | `efs_publication_digest` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/common/publication.c:37, 65` | `efs_publication_digest` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/publication.c:96` | `efs_publication_from_rec` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/common/publication.c:121, 125` | `efs_publication_from_request` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/record_decode.c:61` | `efs_degraded_mark_decode` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/record_decode.c:62` | `efs_degraded_mark_decode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/record_decode.c:87` | `efs_segment_audit_request_decode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/common/record_decode.c:110` | `efs_put_upload_header_decode` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/common/record_decode.c:119` | `efs_degraded_command_decode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/data/erasure.c:52` | `encode` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/data/erasure.c:54, 67, 68, 72, 78, 80, 82, 87, 88, 90, 92, 95` | `encode` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/data/erasure.c:100` | `decode` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/data/erasure.c:104, 126, 127, 128, 129, 131, 132, 133, 135, 136, 137` | `decode` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/data/erasure.c:112, 114, 116` | `decode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/data/erasure.c:145` | `efs_encode_chunk` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/data/erasure.c:149` | `efs_decode_chunk` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/data/erasure.c:170` | `efs_encode_segment` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/data/erasure.c:176` | `efs_decode_segment` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/meta/meta_apply/apply_internal.h:44` | `CHUNK_BODY` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/meta/meta_apply/apply_internal.h:45` | `Declaration` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/apply_internal.h:50` | `DELTA_REC` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/meta/meta_apply/gc.c:8, 10` | `efs_meta_pack_gc` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/meta/meta_apply/gc.c:14, 16, 17, 18, 19` | `efs_meta_pack_gc` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/gc.c:23, 25` | `efs_meta_unpack_gc` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/meta/meta_apply/gc.c:31, 34, 35` | `efs_meta_unpack_gc` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/gc.c:359, 361, 362` | `efs_meta_pack_degraded` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/gc.c:382, 384, 385, 393` | `efs_meta_unpack_degraded` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/gc.c:485, 486` | `efs_meta_apply_degraded_clear` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/meta/meta_apply/gc.c:507` | `efs_meta_apply_degraded_clear` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/gc.c:543, 571` | `efs_meta_apply_degraded_mark` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/gc.c:646, 647` | `chunk_ref_emit` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/meta/meta_apply/gc.c:650` | `chunk_ref_emit` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/gc.c:768` | `evidence_ok` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/meta/meta_apply/gc.c:769` | `evidence_ok` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/pack.c:337, 340, 361` | `efs_meta_apply_pack_degraded` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/meta/meta_apply/pub_stage.c:18` | `PUB_STAGE_F_MISSING_MASK` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/meta/meta_apply/pub_stage.c:56, 58` | `efs_meta_pub_stage_encode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/pub_stage.c:102, 104` | `efs_meta_pub_stage_decode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/publish.c:737` | `efs_kv_item` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/meta/meta_apply/rows.c:535, 537, 538` | `pack_chunk` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/rows.c:560, 562, 563` | `unpack_chunk` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/rows.c:606, 608, 609` | `pack_delta_rec` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/rows.c:622, 624, 625` | `unpack_delta_rec` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/sweep.c:625, 626` | `gc_ack_apply` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/meta/meta_apply/sweep.c:632, 655, 680` | `gc_ack_apply` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/meta_apply/tsweep.c:180` | `efs_meta_apply_trunc_sweep` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/meta/metadata.c:3531, 3532` | `efs_export_set_chunk` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/meta/metadata.c:3547, 3549, 3571, 3572` | `efs_export_set_chunk` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/pack_mapping.c:42` | `efs_pack_degraded_get` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/meta/pack_mapping.c:50` | `placement_valid` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/pack_mapping.c:70` | `efs_pack_object_encode` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/meta/pack_mapping.c:90` | `efs_pack_object_decode` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/meta/put_orphan.c:28, 29, 34, 47` | `efs_put_orphan_collect` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/put_ticket.c:56, 59` | `ticket_key` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/put_ticket.c:57` | `ticket_key` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/meta/put_ticket.c:93` | `efs_put_ticket_encode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/put_ticket.c:106` | `efs_put_ticket_decode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/put_ticket.c:121` | `ticket_value` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/put_ticket.c:628` | `efs_put_ticket_orphan_decode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/put_ticket.c:708` | `efs_put_ticket_row_decode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/put_ticket.c:730` | `stream_head_ticket` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/meta/query_disk_incremental.h:103` | `dirty_sift` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/mgmt/efs_mgmt.c:275, 279` | `status_protection` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/mgmt/efs_mgmt.c:583` | `cmd_status` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/mgmt/efs_mgmt.c:597, 600, 608, 611` | `cmd_status` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/mgmt/efs_mgmt.c:3840` | `cmd_raft_publish` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/efsd.c:981` | `join_as_new` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/packer.c:631` | `PK_SEG_WORK` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/packer.c:912` | `pk_place` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/server/packer.c:916` | `pk_place` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/packer.c:991, 1019, 1092` | `pk_segment` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/packer.c:992, 1031, 1051, 1063, 1075, 1091, 1102, 1111, 1123` | `pk_segment` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/packer.c:1020, 1026, 1047, 1048, 1049, 1100` | `pk_segment` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/server/packer.c:1358, 1359, 1798` | `Declaration` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/server/packer.c:1360, 1363` | `Declaration` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/packer.c:1367, 1893, 1989` | `Declaration` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/packer.c:1584` | `efs_pack_index_item` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/server/packer.c:1695` | `pk_op_verdict` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/server/packer.c:2090` | `pk_main` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/put_orphan.c:31` | `put_orphan_check` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/put_upload.c:200` | `server_degraded_mark_encode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/put_upload.c:289` | `server_data_prove` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:128` | `HOST_PUBLISH_LEN` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/server/raft_host.c:147` | `HOST_PUB_F_MISSING_MASK` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/server/raft_host.c:2972` | `degraded_clear_decode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:2992` | `degraded_clear_encode` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:3814` | `unpack_publication` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:8489` | `pack_publish_cmd` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:11660` | `pack_retire_cb` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:12635, 12647` | `host_gc_records` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:12643, 12644` | `host_gc_records` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/server/raft_host.c:13166` | `host_gc_frag_pass` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:14361` | `dg_put_fragment` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:14500` | `dg_one` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/server/raft_host.c:14503, 14504, 14537, 14538, 14539, 14546, 14547` | `dg_one` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:14628` | `dg_restart` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/server/raft_host.c:14685` | `host_rebuild_pass` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/server/raft_host.c:14712, 14775` | `host_rebuild_pass` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:16371` | `server_raft_host_start` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:17108, 17112` | `host_seed_propose` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:17257, 17259` | `server_raft_host_mkfs` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:17307` | `host_member_add_forward` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:17621` | `host_member_thread` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:18130` | `host_storage_fence_members` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:19836` | `recovery_segment_cb` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:19888` | `recovery_ticket_cb` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:31047` | `host_pub_pack_inner` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/raft_host.c:31287` | `host_pub_pack_inner` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/server/raft_host.c:31330` | `host_report_ticket` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/server/reclaim.c:327` | `rec_valid` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/recovery.c:536` | `rv_mark` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/recovery.c:692` | `rv_segment_ref` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/recovery.c:721` | `rv_ticket_mark` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/segment_rebuild.c:276` | `sr_collect_cb` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/segment_rebuild.c:417` | `sr_get_fragment` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/segment_rebuild.c:468` | `sr_put_rebuilt` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/segment_rebuild.c:509` | `sr_one` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/server/segment_rebuild.c:550, 551` | `sr_one` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/segment_rebuild.c:580` | `sr_one` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/segment_rebuild.c:640` | `Declaration` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/segment_rebuild.c:650` | `sr_count` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/segment_rebuild.c:722` | `server_segment_rebuild_pass` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/server/segment_rebuild.c:725, 767` | `server_segment_rebuild_pass` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/segment_store.c:156` | `sg_ident` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/server/segment_store.c:245` | `server_segment_put` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/segment_store.c:248` | `server_segment_put` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/segment_store.c:418` | `server_segment_check` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/segment_store.c:476` | `server_segment_audit` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/segment_store.c:523` | `server_segment_get` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/segment_store.c:528` | `server_segment_get` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/segment_store.c:544` | `server_segment_payload` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/segment_store.c:567` | `server_segment_delete` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/segment_store.c:615` | `server_segment_scan` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/segment_store.c:698` | `server_segment_recovery_scan` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/server_internal.h:262, 265` | `Declaration` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/store.c:790` | `fragment_ident` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/server/store.c:1096` | `recovery_frag_name` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/store.c:1424` | `server_gc_superseded_delete` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/store.c:1787` | `Declaration` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/store.c:1814` | `put_sync_record_put` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/server/store.c:2665` | `server_recovery_fragment_check` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/server/store.c:2711` | `recovery_walk_dir` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/sim/sim.c:64` | `fill_frag` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/sim/sim.c:150` | `place_rank` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/sim/sim.c:160` | `frag_ok` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/sim/sim.c:168` | `frag_ok` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/sim/sim.c:189, 190` | `durable_count` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/sim/sim.c:201` | `durable_count` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/sim/sim.c:254` | `apply_put` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/sim/sim.c:292, 293` | `apply_publish` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/sim/sim.c:322, 333` | `apply_publish` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/sim/sim.c:332` | `apply_publish` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/sim/sim.c:735` | `efs_sim_put_stripe_as` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/sim/sim.c:754, 757, 766` | `efs_sim_put_stripe_as` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/sim/sim.c:897, 898` | `efs_sim_read_chunk` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/sim/sim.c:912, 919, 930` | `efs_sim_read_chunk` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/sim/sim.c:962` | `efs_sim_frag_present` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/sim/sim.c:968` | `efs_sim_frag_present` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/sim/sim.c:1014` | `efs_sim_corrupt` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/sim/sim.c:1033` | `efs_sim_drop_sum` | Fixed-width stripe storage, offset, bit field or vector | layout |
| `src/sim/sim.c:1091, 1097, 1106` | `efs_sim_repair_role` | Uses fixed geometry, slot, acknowledgement threshold or codec contract | rule |
| `src/sim/sim.c:1094` | `efs_sim_repair_role` | Selects, validates or reports the fixed 2+1 profile | rule |
| `src/sim/sim_raft.c:155, 168` | `pack_publish` | Stripe-width bound, iteration, member minimum or accounting | rule |
| `src/sim/sim_raft.c:290, 300` | `apply_publish_cmd` | Stripe-width bound, iteration, member minimum or accounting | rule |
