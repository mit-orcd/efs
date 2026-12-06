# Compact span payloads: existing EFS flow and proposed change

2026-12-06. **Source investigation complete; implementation and runtime gates NOTRUN.**
This is a proposed design, not a change to the filesystem or its durability contract.
It follows the [I/O amplification proposal](io-amplification-proposal.md) and
the existing D1/W17 span design. No product code, database settings, test hosts,
stored fixtures or failure evidence were changed for this investigation.

Inspected source: `e25da8d36aed59a4dda7c6bb8a5ac35810b954a2`.
Documentation correction commit: `69b129c0c` (same product source).
Claims below are based on named source functions, not a fresh runtime profile.
The graph routed the inspection but has unresolved edges and parser gaps; graph
links are not proof of runtime execution or test coverage.

## The sysadmin view

An application overwrites 16 KiB somewhere inside a 128 KiB chunk and calls
`fsync()`. EFS already knows that only that range changed. It can publish an
immutable **span**: a new version of those bytes, attached to the old base chunk.
Readers combine the base and its published spans. A bounded fold later replaces
them with a consolidated base when the existing rules require it.

Today, that small span is physically stored as a full chunk image. The proposal
is to store only the span's bytes, encoded with the same 2+1 protection. Keep the
128 KiB logical chunk, existing stores and existing publication/commit machinery.
Do not add a client disk cache, a new server data log or in-place parity updates.

![Current and proposed compact span flow](compact-span-now-then.svg)

The picture shows an eligible, non-overlapping span. It does not show all retry
branches. Whole-image writes, overlaps, full span chains and packed-file
transitions continue through the existing full-image/fold path in the first
candidate. No benefit is assumed for operations that take that fallback.

## What already exists, and what prevents compact storage

| Layer and source entry point | Existing behavior confirmed by reading | Proposed change, not implemented |
| --- | --- | --- |
| [Client dirty cache](../../src/client/write.c): `dcache_steal_dirty_budgeted`, `dcache_flush_slot_inner_budgeted`, `span_of` | Tracks dirty ranges. Span eligibility requires one nonempty proper subrange, no prohibited overlap, available chain slots and no packed-file transition requiring a fold. Partial-image preparation can fetch/merge the old chunk before span selection. | First keep these decisions and merge behavior; slice only the span for encoding. Separately investigate deciding span eligibility before the base GET to avoid that read safely. |
| [Client encoder](../../src/client/write.c): `dcache_put_now_budgeted` | Explicit full-chunk image per span; `frag_len = chunk_size / 2`; span offset/length accompanies a full encoded image. | Encode a compact buffer whose byte zero is the start of the span; keep its file-relative offset separately. Full bases remain unchanged. |
| [Coding primitive](../../src/data/erasure.c): `efs_encode_chunk`, `efs_decode_chunk` | 2+1 XOR already accepts buffer lengths internally, but chunk wrappers enforce the 128 KiB minimum from `common.h`. | Add an explicitly bounded compact-object geometry path. Do not lower the global logical chunk minimum to bypass this check. |
| [PUT identity](../../include/efs/put_ticket.h), [ticket validation](../../src/meta/put_ticket.c): `ticket_key` | Tickets already bind object, inode generation, span range, coding profile, fragment length, nodes and checksums. Validation currently requires `delta_off + delta_len <= 2 * fragment_len`. | Validate logical offset against logical chunk size, and physical payload against its own geometry. Bind both dimensions to the immutable ticket/digest. |
| [Server upload](../../src/server/put_upload.c) | An admitted first PUT can initialize export chunk size from `ticket.fragment_len * 2`; upload and rebuild then demand the export's fixed fragment length. | Compact object length must never redefine export geometry. Admit the descriptor under existing authority and validate the object's own length for upload and rebuild. |
| [Server storage](../../src/server/store.c): `server_write_fragment_to_path`, `read_fragment_impl`, `read_fragment_verified` | Writes pad shorter input to `server_frag_len(ex, ino)`. GET and integrity expectations also derive that fixed length. Payload has 4 KiB alignment and a separate 4 KiB integrity-tail page. | Write/read the validated object's compact length, retain alignment and integrity tail, locate the tail correctly and refuse conflicting/short records. Merely shortening the network message would not save stored bytes today. |
| [Metadata and wire](../../include/efs/metadata.h), [protocol](../../include/efs/protocol.h), [row codecs](../../src/meta/meta_apply/rows.c) | `efs_chunk_delta` holds offset, visible length, generation, sequence, nodes and hashes; it has no independent physical geometry. The protocol describes a full-chunk object behind each span. | Carry immutable compact-object geometry through publish, GETCHUNKS, authoritative read views, codecs/snapshots, replay and repair. Validate every consumed representation. |
| [Client reader](../../src/client/read.c): `overlay_one_delta_ex` | Fetches two checksum-valid full-size fragments, decodes the full image and copies `decoded + d->off` for `d->len`. | Fetch/decode the smaller object, then place the visible part at its logical offset. Logical offset is not an offset into the compact payload. |
| [fsync](../../src/client/efs_fuse/write.c): `fuse_fsync_run`; [durability tracking](../../src/client/data_commit.c) | Flush/report is followed by per-object fragment COMMIT proof. Recorded member incarnation, sequence and root/barrier positions matter. | Preserve this path and proof. Smaller data does not authorize fewer barriers, early success or weaker degraded-mode requirements. |
| [Repair](../../src/server/raft_host.c): `dg_one`; [repair admission](../../src/server/put_upload.c) | Rebuilds from two matching-length fragments, verifies the rebuilt hash and retains the degraded mark until durability is established. Admission/storage still assume export-sized fragments. | Retain exact-object liveness, hash and durability checks; provide authoritative compact geometry end to end. Do not infer legitimacy only from a file's current size. |
| [Truncate sweep](../../src/meta/meta_apply/tsweep.c), fold/publication and orphan reclamation | Sweep can shorten a span's visible `len` or make it a tombstone. Folds require the exact observed base/spans; live published objects cannot be deleted as orphans. | Preserve immutable original payload geometry separately from clipped visibility; retain reference/liveness and durable retirement rules. |

These are the inspected change surfaces, not a claim of an exhaustive call-graph
audit. Metadata serialization, snapshot/restart, server recovery scanning,
packed-file transitions and simulator equivalents require an implementation-time
inventory before coding is considered complete.

## Concrete candidate representation

For the first candidate, one eligible span remains one immutable 2+1 object.
Do not split a multi-range write into several new publication records yet: that
would change atomicity, retries and pressure on the eight-entry span chain.

Separate the following facts, with illustrative field names rather than an ABI:

- Logical chunk size/index and original span offset: where the write belongs.
- Original payload length: how many application bytes were encoded.
- Padded encoded length and fragment length: how many bytes to fetch/check/decode.
- Encoding kind/version/profile: distinguish a base image from a compact span.
- Existing file incarnation, object generation, PUT identity, membership and hashes.
- The current visible subrange and content-epoch/fence view: what a reader may expose.

The original payload descriptor is immutable. If a later truncate clips a 16 KiB
span to 3 KiB, the on-disk object is still the original 16 KiB encoding until
replaced/reclaimed; readers must not derive its checksum or tail position from
the new 3 KiB visible length. An offset of 96 KiB inside a chunk must remain valid
even though the compact payload contains only 16 KiB. The current ticket check
conflates those two coordinate systems and would reject that example.

A proposed starting geometry is `F = round_up(ceil(L / 2), 4096)` bytes per
fragment for a payload of `L` bytes. Encode into `2 * F` bytes, with deterministic
zero padding that is checksummed but never exposed beyond the true payload.
Keep one existing 4 KiB integrity-tail page per fragment. This is a design
candidate using the present store alignment; acceptance still requires bounds,
overflow, direct-I/O and device checks. Do not derive physical geometry from
untrusted input without matching admitted/committed identity.

| Span payload | Current fragment payload writes | Proposed fragment payload writes | Current vs proposed payload + integrity tails |
| --- | --- | --- | --- |
| 4 KiB | 192 KiB | 12 KiB | 204 KiB vs 24 KiB |
| 16 KiB | 192 KiB | 24 KiB | 204 KiB vs 36 KiB |
| 64 KiB | 192 KiB | 96 KiB | 204 KiB vs 108 KiB |

Arithmetic assumes three fragments, default 128 KiB chunks and the existing
integrity-tail layout. The 16 KiB example is an 8x payload-byte reduction, or
about 5.7x including those tails. These are **not measured SSD writes or speedups**:
filesystem journals, metadata/Raft, allocation, retries, folds, GC, flush count
and device-internal wear are excluded. A 1-byte write would still have the
candidate's 24 KiB three-fragment floor. There is no claim that device write
amplification disappears.

## Preserve the actual POSIX durability boundary

The current production path may acknowledge a fragment before its root's next
durability barrier (`finish_fragment_put`, `sync_root` branch). `O_DIRECT` and
successful PUT/REPORT alone are not fsync completion. The design must retain:

1. Exact admitted ownership before PUT and immutable object identity/checksums.
2. Existing REPORT publication/retry/fencing and atomic-visibility rules.
3. `efs_client_data_commit` proof for each relevant object before successful
   `fsync()`: matching member incarnation and acknowledgment/barrier position.
4. The existing degraded rule: at least two proven durable fragments plus a
   durable mark for a non-durable/missing third; inability to prove the required
   state remains an error. This is existing source behavior, not a new policy.
5. Error retention, read integrity and ownership cleanup. A missing/corrupt
   published span must fail the read; never silently reinterpret it as a hole.

The diagram is a simplified fsync path, not a promise that every `write()` waits
for durable storage. Close/flush and `O_SYNC` retain their existing contracts;
do not replace a database's fsync with close, or conflate normal write return
with durable acknowledgment. No server-only durable log or client-SSD authority
is introduced by this proposal.

## What happens on read, fold and failure

**Read:** obtain the authoritative base/span/fence view, read valid base data (or
zero-fill an actual absent base), decode required compact spans from verified
fragments and overlay only their visible ranges in publication order. Keep own
pending-write overlays and current cache validation. A span's compact payload
starts at zero; the destination is its logical file range. Epoch masks apply to
each part independently, not to an entire chunk based on one newest epoch.

**Fold:** combine the exact live base and spans under existing rules, write a
protected full base and publish it with the proper observed list/version proof.
Retirement remains governed by durable metadata/ownership and existing reader
lifetime rules. Do not delete old objects just because the new PUT completed.
The eight-span limit and overlap fallback remain unchanged initially.

**Failure:** preserve pending/error states and exact retry identity. An upload
without successful publication is not live file data; it follows existing
ticket/orphan rules. A published object cannot be collected on age alone.
Leader changes, rebooted members and one-member recovery must use the same
protection proof as full images. Format changes use a fresh cluster and reject
unsupported encodings; no legacy migration or mixed-version support is proposed.

## Expected scope of benefit and important limits

Stage A changes physical span encoding/storage/readback while retaining current
merge/base-fetch and eligibility behavior. This isolates byte savings from
coherence changes. Stage B, only after Stage A is correct, investigates avoiding
old-base reads for already eligible spans. A race, overlap or full chain must
retain bytes and take the established fold/retry path with a byte-backed view;
metadata-only observations cannot authorize a destructive fold.

Repeated updates to the same database page may overlap an existing span and
therefore fold. Several dirty ranges can also fall back to a full image. Compact
spans alone do not solve those cases. This is the most important unanswered
performance question: **what fraction of the real MariaDB writes take the
eligible-span path, and how often do they trigger full-image work?**
No new run was performed to answer it. Existing aggregate counters cannot supply
that fraction. Existing client RAM caches can avoid some reads, but cannot defer
required fsync durability. Disk IOPS and metadata costs may remain after bytes fall.

## Owed validation before any implementation acceptance

- Codec round trips for offset zero/nonzero, 1/4095/4096/4097 bytes, 16 KiB,
  near-end ranges, all fragment pairs, corrupt padding, bad lengths and overflow.
- Actual upload/GET/rebuild authorization with exact compact descriptor; wrong
  file/object/profile/length/checksum refused. Compact PUT must not change export size.
- Non-overlap, overlapping writers, whole-image-plus-patch, lost PUT/REPORT reply,
  duplicate replay, superseded generation, full chain and packed-file transition.
- Sparse base, interior zeros, shrink/extend, clipped span, tombstone and two-client
  read-after-fsync; lost or corrupt live objects never become fabricated holes.
- K35/K110 durability, node reboot between PUT and COMMIT, one/two unavailable
  members, leader change, crash around fold publication, and safe orphan/GC cleanup.
- Store reopen, snapshots/codecs and recovery/repair with variable physical lengths;
  honest quota/physical-byte accounting, bounded memory and ENOSPC under pressure.
- Matched baseline/candidate workloads with unchanged durability: count eligible
  spans, fallbacks/folds, base GET bytes, fragment payload/tail bytes, metadata and
  block-device writes, flushes and latency. Include sustained runs and post-run drain.

All implementation/performance gates above are NOTRUN. The investigation changes
the proposed direction; it does not qualify current EFS, resolve earlier failures
or authorize a product implementation/rerun.
