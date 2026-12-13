# K363 inventory: every user of a 32-byte hash, and which are fragment sums

Read at devel `a5bbfa5ed`, before any code change. Method: `grep` of `EFS_HASH_SIZE`,
of every `efs_hash*` call (classified by what it hashes), of literal sizes and
offsets derived from 32, and of every comparison of a digest.

**Rule used:** a *fragment sum* is the hash of one fragment's payload (a chunk
fragment, a pack-segment fragment, or the constant hash of an all-zero
fragment), stored or sent so that the fragment can be checked. Fragment sums
become `EFS_SUM_SIZE` (8 bytes: the first 8 bytes of the same BLAKE3). Every
other hash keeps `EFS_HASH_SIZE` (32).

## Fragment sums (shrink to 8 bytes)

| Where | Use |
|---|---|
| `metadata.h`, `meta_apply.h`, `pack_mapping.h`, `protocol.h`, `put_ticket.h` | `checksums[3][…]` in the chunk entry, delta, apply structs, GC and degraded values, pack object, `efs_chunk_rec`, PUT ticket |
| `meta_cmd.h`, `protocol.h`, `raft_host.c` `HOST_PUBLISH_LEN`, `sim_raft.c` | publication command and rebuild-mark lengths |
| `rows.c`, `apply_internal.h` | chunk row (`CHUNK_VAL` 180 to 108), delta record (`DELTA_REC` 140 to 68) |
| `gc.c`, `sweep.c`, `pub_stage.c`, `metadata.c` | GC, sweep, stage and cache copies of the sums |
| `put_ticket.c` | the `checksums` part of the ticket wire form (224 to 152) and value (196 to 124) |
| `publication.c` | the sums as input to the publication digest (the digest itself stays 32) |
| `frag_record.[ch]` | the payload digest at record offset 56 |
| `checksum.[ch]` | the zero-fragment constant |
| `store.c`, `store.h`, `store_mem.c`, `store_nvme.c`, `writer.c` | store put/get/verify/delete-if-sum, prove, write path |
| `handler.c`, `put_upload.c` | GET_CHUNK reply, upload check, GC_FRAG item (56 to 32) |
| `packer.c`, `segment_rebuild.c`, `segment_store.c` | segment fragment sums: SEGMENT_PUT header (56 to 32), SEGMENT_GET reply (40 to 16), audit item (56 to 32) |
| `recovery.c`, `raft_host.c` recovery pages | segment recovery record |
| `reclaim.c` | `r->sum` in the reclaim journal record (superseded fragment) |
| `client/read.c`, `write.c`, `ops.c`, `put_ticket_owner.c`, `client_internal.h` | computing, checking and carrying sums |
| `common/packed_reader.c`, `packed_reader.h` | the fragment check against the reply and the mapping |
| `client/efs_bench.c`, `bench/bench_local.c`, `sim/sim.c`, `mgmt/efs_mgmt.c` | bench, simulator and test-record sums |

## Other hashes (stay 32 bytes)

| Where | What is hashed |
|---|---|
| `packed_segment.[ch]` `digest`, `seal`, header and image trailers | a packed **record** (a file's logical bytes) and the segment image |
| `EFS_PACK_REF_BYTES` (96), `reference.digest` | the packed reference carries that record digest, not a fragment sum: **unchanged** |
| `pack_ledger.[ch]` `body_digest`, `reference_digest`, trailer | segment image, encoded reference, ledger |
| `pack_mapping.c` object trailer, `source_digest`; `pack.c` | object image; a chunk row value |
| `publication.c`, `publication_ack.c`, publish receipts, `result_digest` | publication identity |
| `put_ticket.c` `body_digest` | the publication body of a ticket |
| `frag_record.c` offset 88 | the record header itself |
| `reclaim.c` `h`/`hh`, state, segment header | the journal's own integrity |
| `store.c` death page, `put_fence.c`, `member_store.c`, `storage_roots.c` | their own pages |
| `session.c`, `pins.c`, `query_disk.c`, `kv_lsm.c` | identities and manifests |
| `bench/io_bench.c`, `bench/storage_principles.c` | standalone hash and I/O benches, no EFS format |

The task named the packed reference as reached by the change. It holds no
fragment sum, so it keeps 96 bytes. A packed chunk's **row** still shrinks,
because the sums in front of the reference are fragment sums.

## Safety check: comparisons other than a fragment against its own stored sum

| Site | What is compared | Same fragment name? |
|---|---|---|
| `store.c` `delete_fragment_if_sum` | stored sum of (ino, chunk, fragment) with the superseded sum | yes |
| `store.c` prove | file under (ino, chunk, fragment) with the ticket's sum | yes |
| `rows.c` `chunk_aliases` | two rows of one chunk (nodes and sums) | yes |
| `gc.c` degraded set/clear, `raft_host.c` `host_degraded_check` | degraded mark with the row of the same ino, chunk, generation | yes |
| `raft_host.c` REPORT precheck | current row of (ino, chunk) with the record's sums | yes |
| `client/ops.c`, `write.c` retry checks | cached entry or PUT snapshot of the same (ino, chunk) | yes |
| `pack_mapping.c` `slot` | a packed row's sums with its own segment object (looked up by segment id and generation) | yes |
| `raft_host.c` `host_pub_candidate_gen` | not a comparison: nodes, sums and chunk index feed a 64-bit generation name, last resort only | one chunk |
| `metadata.c` read key | 64-bit cache key over one chunk entry, including ino and chunk index | yes |
| `writer.c:197`, `client/read.c` zero-hole tests | a sum with the constant sum of an all-zero fragment | constant, see below |
| `pack_ledger.c` slot lookup and duplicate check | `reference_digest` (32 bytes, unchanged) across records | not a fragment sum |
| `packed_segment.c` lookup | record offset first, then ino, generations and record digest (32) | not a fragment sum |

**Result: no comparison of fragment sums across different names.** No dedup, no
lookup keyed by a sum. No stop.

**Zero fragment, in POSIX terms.** A `write()` of non-zero bytes whose fragment
sum equals the sum of an all-zero fragment would be treated as a hole: a later
`read()` returns zero bytes where the file holds data. The server writer tests
one fragment; the client read path requires all three. Accidental chance 2^-64
per fragment. A user who constructs such content (about 2^64 work, a preimage,
not a collision) can only do it to their own file.

## Refusing old data

| Store or peer | Existing check | Change |
|---|---|---|
| member store (identity, KV rows, raft log) | `IDENT_VERSION` 15, refused at start | 16 |
| fragment record | `EFS_FRAG_RECORD_VERSION` 2 | 3 |
| chunk row | `CHUNK_STAMP_MARK` "CHK3" | "CHK4" |
| reclaim journal | `RJ_VERSION` 2 (also reads 1) | 3; version 2 refused; the version 1 reader stays (its records hold no sums) |
| pack object | magic "EFSPMAP2" | "EFSPMAP3" |
| client and peer connections | `EFS_PROTOCOL_VERSION` 24, exact match in HELLO | 25 |

Lengths alone do not refuse: an old 180-byte chunk row is as long as a new row
with one delta, so the mark has to change.
