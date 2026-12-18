# K351: packed fragment containers, the design

Pointer (Dec 18, wave 1111): the user confirmed packed containers ([D162](../decisions.md)); the explanation he supported and his candidate of alternating the two table copies are on [K351](../k/K351.md) (Dec 18 entry).

Alpha 1.1. Paper only: no code, host or run. Verdict: **NOTRUN** (for fable before any code, [D123](../decisions.md)).
[D124](../decisions.md): the user chose packed containers, provided the measurements pass; payload-only files are the
fallback. Source read at devel `a1abfe470`
(`src` and `include` unchanged from `2c78fd72a`). Measured figures and why packed:
[layout note](k351-layout-note-20261213.md). Row: [K351](../k/K351.md).

Marks: **[m]** measured, with whose; **[s]** read from source; **[d]** arithmetic; **[?]** proposal, assumption or unknown.

## Expected gain, at member concurrency

Round 4 ([K351](../k/K351.md), standalone probe; all figures codex-1's [m], not verified). Durable fragments/s:

| host | writers on one volume | today | payload-only | packed (shared) | packed over today / payload-only [d] |
|---|---|---|---|---|---|
| node9900 | 1 / 4 / 16 | 2,341 / 9,493 / 20,475 | 3,588 / 12,400 / 43,170 | 34,540 / 94,076 / 98,957 | 16 writers: 4.8x / 2.3x; 4 writers: 9.9x / 7.6x |
| node9901 | 1 / 4 / 16 | 11,804 / 37,772 / 82,212 | 13,070 / 40,682 / 88,289 | 27,343 / 79,915 / 90,715 | 16 writers: 1.1x / 1.0x; 4 writers: 2.1x / 2.0x |

- **The one-writer ratios are not the expected gain.** At 16 writers the gain over payload-only is 1.0x to 2.3x.
- Which writer count a member sees depends on its stores: efsd has one writer pool per member, `CPUs - 4`, at most 64,
  shared by all stores (`server_default_writer_threads`) [s]. A member with one volume can reach 16 or more per store;
  one with 14 stores has at most 4 or 5. The gain there may be larger, as on
  the 4-writer row, but the probe ran 4 writers on one idle volume, not 14, and the CPU count of such a host is not
  stated here [?].
- The hosts differ (node9900: LVM over two NVMe, sunit 32 KiB; node9901: one volume, largeio) and the cause of the
  difference is not isolated [m]. Which of the two a storage host resembles is unknown [?].

### The ceiling

Packed flattens at about 90,000 to 99,000/s from 4 writers on: **6.3 to 6.9 GB/s of 68 KiB slots** [d]. On node9901 at
16 writers all three layouts are within 10 % in bytes (5.7, 5.8, 6.3 GB/s) [d], which points at a limit common to them,
not at the layout. Shared and chain-per-writer containers measure the same, so the one shared container is not it [m].
Flat from 4 to 16 writers means more queue depth does not help. Device bandwidth and the probe itself are both open [?];
`fdatasync()` rate is not it if the probe syncs by the product rule (about 25 barriers/s at these rates [d]), which
round 5 should state. To tell them apart:
0. **First, run longer:** 60 s, or ten times the fragments. If round 4 kept round 3's 100,000 fragments, a run at
   95,000/s lasted about 1 s, and a fixed setup cost (104 new containers) flattens a curve the same way [?]. A ceiling
   that moves is the probe. Round 5 should state the run length of each arm.
1. Same run at 32, 68 and 128 KiB: constant GB/s means bandwidth, constant fragments/s means a per-operation cost.
2. `fio` `O_DIRECT` 68 KiB writes into preallocated files on the same volume at 1, 4 and 16 jobs, same sync cadence:
   the same ceiling means device or filesystem, a higher one means the probe.
3. During the probe: `iostat -x` (MB/s, queue size, utilisation) and per-thread CPU; one thread at 100 % is the probe.
4. Two probe processes at once: a higher sum means the probe.

## Payload-only or packed (to re-read with round 5)

D124 chose packed "provided the measurements pass"; fable re-reads it when round 5 is in. Payload-only is the 64 KiB
file with its record outside the data (name or extended attribute; not designed here).

| criterion | payload-only | packed | round 5 |
|---|---|---|---|
| durable/s at 16 writers, node9900 / 9901 [m] | 43,170 / 88,289 | 98,957 / 90,715 | the ceiling tests |
| barrier p95 after 256 fragments [m] | 464 / 509 us, `syncfs` of the filesystem | 172 / 141 us, `fdatasync` of containers | |
| read p50, p95 [m] | 93-99, 98-105 us | the same | |
| delete | `unlink`, 25,000-31,000/s [m], sync rule not stated [?] | durable free not measured (the probe's was a RAM mark) | **both arms under one sync rule** |
| refill after deletes [m] | 11,100-14,200/s | 34,878 / 27,525/s by slot reuse | churn |
| index RAM, 107.5 TB member | none | up to 74 GB [?] | index memory |
| clean start | the usage walk over 14.4 M files per TB (`compute_dir_usage`) [s], not measured | tables, about 17 s at 112 TB [d][?], opens and map build extra | start-up scan |
| unclean start (K36) | 14.4 M `open()` and read per TB [s], not measured | the same bytes in 14,900 large reads per TB [d], not measured | recovery rate |
| space | 28 KiB stranded extent gone [m] | free slots held until reused or compacted | preallocation, near-full ENOSPC |
| new code [s] | path and record read/write, delete-if-sum, recovery | container module, index, admission, crash rules, compaction | |
| crash behaviour | the filesystem's, plus keeping record and data one unit [?] | the ten rules below | power loss |

One catch for payload-only: GET carries no checksum [s], so a name that holds the sum cannot be opened by exact name.

## Terms and shape

- **Container:** one preallocated 64 MiB file `data/containers/<id>` on one store root. **Slot:** room for one fragment.
  **Table block:** a container's list of which identity is in which slot. **Compaction** here means moving live slots
  out of a container; it is not W125 segment compaction. "Packed segments" (W125) stay files and are unchanged.
- A 4 KiB header (magic, layout version, slot size), written once at creation and never rewritten. 963 slots of
  `frag_len + 4096` (payload, today's 128-byte record, `efs/frag_record.h`), one `pwritev()` per PUT [s for the iovecs].
  48 KiB tail, holding the table block [d]. Chunk fragments of one export all have one length [s].
- A container is not tied to an export: the record's `space` field names it [s]. Today there is one export [s].
- Chunk fragments only. Segment and metadata-table fragments stay files with their own barriers [s].
- A fragment's location never leaves the member (fable). No chunk row, ticket or wire message changes.

## Where writes go

Per root and slot size, **at most two containers accept writes**: one being appended, one sealed container reopened to
refill its free slots. The bound covers every **new** slot,
compaction copies included. It sets four things:
- **Barrier:** two `fdatasync()` and the epoch record's per root and epoch: about 0.75 ms at the 258 us
  `pwrite()`+`fdatasync()` median [m, KCD6 drive, `fsync-data-commit` page] [d]; today one `syncfs()` of the filesystem.
  codex-1's packed barrier p95 after 256 fragments was 172 and 141 us [m]. A retry rewrite or a prove can dirty a third
  container; frees are synced by their own path (Delete).
- **Unclean start:** only those two can hold acknowledged slots their table does not list. A free that tore a table
  page of a sealed container adds that container to the scan (rule 5).
- **Runs:** a root's writes arrive in one container in order (index variant R below).
- **Compaction** is not needed to reuse space: a free slot takes any new fragment of that size.

A free slot is allocated under a per-root lock; writes then run concurrently at their own offsets. The refill container
is the sealed one with the most free slots, taken only if it has at least 64 [?]; otherwise append.

## Index

The record in the slot is the authority; RAM finds the slot; table blocks rebuild RAM. Device bytes added per PUT: the
table block, 32 KiB per 963 fragments, 34 bytes each [d]. Key: inode, chunk, fragment, plus the object generation, which
is a hash and can't be derived (`efs_meta_candidate_gen`) [s]; a 4-byte tag of it is enough, the record decides.

| variant | RAM per TB (14.4 M), many fragments per inode | one per inode | lookup, update | 107.5 TB member |
|---|---|---|---|---|
| **F (proposed first):** one hash entry per fragment, about 48 B [?] | 0.69 GB | the same | one probe; insert, delete O(1) | 74 GB |
| R: per inode, runs of consecutive slots: 12 B per run + 6 B per fragment [?] | 0.09 to 0.26 GB | about F | search runs by chunk; delete leaves a hole, new run is an insert | 9 to 74 GB |
| S: per inode, sorted blocks of {chunk 4, location 4, tag 4, fragment 1} = 13 B | 0.19 to 0.27 GB (full to 70 % full blocks) | about F (entry inline in the inode node) | O(log n); B-tree insert, delete | 20 to 74 GB |
| T: RAM holds only ranges of (inode, chunk) per container; tables read on demand | 0.4 MB to 0.34 GB | about F | + one 32 KiB read per uncached container; misses may read too | under 1 to 74 GB |

- A file of one chunk has at most one fragment on a member, so a member full of small files costs every variant about
  what F does. **RAM must be sized for F's figure whichever is built.**
- **This corrects the layout note's "9 to 49 GB".** Besides small files, the writer picks the root by load and a hash of
  inode, chunk and fragment (`pick_write_path`) [s] and concurrent writers share the open container, so R's runs may be
  one long (28 GB of 6 B entries and 12 B runs) [d].
- **F first:** its cost does not depend on the workload, and it has no tree or run logic. The index is RAM only, rebuilt
  from the tables, so S can replace it later with no reformat, if large-file members need the 54 GB back.
- T saves nothing for a large working set: keeping every table is 0.48 GB per TB, more than S [d].
- "Location" is 4 bytes: a member-wide container number (1.67 M at 112 TB, 21 bits) and a slot (10 bits) [d].

## PUT, read, delete

**PUT.** Under the fragment mutex (as today): look up; a present identity rewrites its own slot with the same bytes (a
retry, no new charge); else take a slot, write, mark the container dirty in the root's open epoch, insert, ACK unstable.
A failed write returns the slot. **Prove** (K344): today `put_sync_note(root, 0)` relies on `syncfs` covering everything
[s]; here it must mark the proven slot's container dirty.

**Read.** Look up, pin the slot, `pread()` 68 KiB on a cached descriptor, verify format, identity and sum as
`efs_frag_verify` does now [s]. A tag candidate that fails identity is tried past; none left is NOT_FOUND; a sum failure
is the same integrity refusal as today. Descriptors: a bounded cache (the layout note has the arithmetic).

**Delete.** A free writes a zero record page over the slot's record and updates its table page. Rules by path [s]:
- delete-if-sum reads the record page, verifies identity, compares the sum; a different sum is `EFS_ERR_EXIST`, a record
  that does not verify is refused and kept, as now (I25);
- dead inode: every entry of the inode in the index, no read needed (today the directory is removed);
- **GC ACK is unchanged:** journaled reclaim ACKs after the journal `fsync()` and replays by identity, never by slot.
- **Durable free**, before `retire_some` drops the journal segment and before the put-orphan reply: per batch and root,
  write the zero record pages and table pages, then ask that root's barrier thread, which owns the epoch record, and wait,
  as `DATA_COMMIT` does (`put_sync_commit_ask`) [s]. The free joins the open epoch without marking a container dirty, so
  the barrier runs even with no PUT pending. The barrier ends with the record's `fdatasync()`, which issues the drive
  flush that covers an overwrite changing no metadata; today's barrier already relies on that (`store.c`, barrier
  comment) [s]. A bare `syncfs()` is not enough.
  - **Cost** [d]: at most 8 KiB written per free (record page 4 KiB, table page 4 KiB, shared by frees near each other)
    and one barrier per root per batch (258 us `pwrite()`+`fdatasync()` median [m, KCD6] plus `syncfs`). Not measured [?].
  - **If that reliance is refused** for containers: `fdatasync()` each touched container, worst case one per free on a
    large member (random deletes over 14,900 containers per TB), about 3,900 frees/s serial [d], far below `unlink`.
- **Reuse** waits until no reader pins the slot. It need not wait for the free to be durable: a replayed free goes by
  identity, and the direct path has not replied yet.

**Scrub.** There is none today [s]. In containers: read a container whole (64 MiB), check every listed slot's record and
64-bit sum, report a bad one the way the segment audit does, at a bounded rate. 8 TB at an assumed 100 MiB/s [?] is 21 h per drive [d].
Whether 1.1 builds a background pass is a question below; reads, prove and recovery check sums without it.

## Start-up

A container is **sealed** when every 4 KiB page of its table block has a good checksum (8 pages of 127 32-byte entries [?]);
anything else is open and its records are scanned. A clean stop writes the tables of open containers.

| clean start | per TB [d] | 112 TB [d] |
|---|---|---|
| table reads (14,900 per TB, 32 KiB) at 100,000 reads/s (tech lead's assumed rate) [?] | 0.15 s | 17 s |
| the same bytes (489 MB per TB) at 7,319 MiB/s [m, fstor007 fio, ior baseline] | 0.06 s | 7 s |
| 14,900 `open()` per TB, and inserting 14.4 M entries | not measured [?] | not measured |

Roots load in parallel. PUT and GET wait for the tables; the usage count comes from them, replacing the start-up
directory walk (`compute_dir_usage`) [s].

**Unclean start.** First the same, plus a record scan of at most two containers per root (27,000 reads for 14 roots,
under 1 s at 100,000/s [d]), and journal replay, which needs the index. Then K36 as now: every local fragment is read
whole and proven, and COMMIT stays refused until the end [s]. In containers that is one large read per 963 fragments
instead of 14.4 million `open()`s per TB; the bytes are the same: 130 s per TB, 4 h for 112 TB at one stream of
7,319 MiB/s, BLAKE3 CPU not counted [d]. Per-drive parallel rate is not measured [?].

## Space and a full disk

- **Quota** is charged per payload as today [s]; the rebuilt count is live slots plus segment files. A slot's 68 KiB is
  what today's file takes, so the start-up budget's 7/8 factor still holds [d].
- **Startup budget** (`efs_storage_quota_budget`: total, available, used; 20 % reserve) [s] must get *available plus
  free-slot bytes*, or the quota shrinks at every restart.
- **A PUT is admitted** if (1) the quota allows it, then (2) some root of this slot size has a free slot, with no disk
  charge; else (3) some filesystem has room for a new container, charged 64 MiB; else (4) `SERVER_ERR_DISK_FULL`.
  `pick_write_path` must see free slots and room, or a member refuses `write()` while another root can take it.
- **Room for a new container** [?]: `statvfs` free above the floor (5 % or 1 GiB, plus 256 MiB of journal [s]) after
  keeping one spare container for compaction and the segment reserve (up to 256 MiB). Segment PUTs may pass the quota so
  that packing can free a full member [s]; they are files and need real blocks, which containers must not hoard.
- **K176 answers stay truthful:** `reclaimed` counts a slot when it becomes allocatable, and a PUT that takes a free slot
  subtracts it as a segment PUT does now (`server_disk_freed` with a negative) [s]; `wait` is set while journaled deletes
  are pending or slots were freed since the last sample.
- **D98** is client behaviour (`open()`, `read()`, `stat()` beside refused bytes). It is unchanged as long as the member
  returns the same two refusals with a truthful `wait`.
- `fallocate()` failing `ENOSPC` (another writer on the filesystem): remove the partial file, refuse as (4).

## Crash rules

1. **New container:** preallocate, write the header, `fsync()` the file, then its directory (and a new directory's
   parent), before the first ACK from it. An `fdatasync()` barrier does not commit names; `syncfs` did.
2. **Barrier:** `fdatasync()` each container dirty in the epoch makes durable every slot write (payload and record) that
   returned before it. **Then** the epoch record is rewritten and `fdatasync()`ed: it names only barriers whose containers
   are durable, and its flush still covers an `O_DIRECT` overwrite that changes no metadata, which a reused slot is [s].
   A failure is sticky as now (K110); a container stays open from its first write to its barrier.
3. **Gate item, believed, not tested** [?]: `fdatasync()` commits the extent-state change of a first write into
   `fallocate()`d blocks. If not, containers are zero-filled at creation (64 MiB written and synced each), to be measured.
4. **Torn slot:** only one no barrier covered. It fails the record or the sum and is never served.
5. **Torn table page:** bad checksum, the container counts as open, its records are scanned. Before the first write into a
   sealed container: invalidate table page 0 and `fdatasync()`.
6. **Stale table after a free** (either direction): the free was meant. A listed but zeroed slot fails the record check
   and is returned to the free list; an unlisted record is overwritten on reuse, and a journaled free replays by identity.
7. **Bad header** (media fault: it is never rewritten): set the container aside, count it; recovery finds its fragments
   missing and they are rebuilt from the other two members.
8. **Start-up scan:** a good record is indexed; all zero is free; anything else is counted and not reused until recovery ends.
9. **Metadata is the truth:** recovery asks the index for each fragment the rows name; a missing or bad one is degraded
   and rebuilt. The orphan directory walk becomes a walk over index entries that no row or ticket names.
10. **Two copies of one identity** (crash during compaction or retry): keep one, zero the other before serving deletes.

## Compaction

It only gives blocks back to the filesystem: for segments, the journal, metadata on the same volume, another slot size.
- **Empty containers** beyond one spare per root are unlinked at once; nothing is copied.
- **Trigger** [?]: a filesystem's free space above the floor falls under 1 GiB and it holds at least one container's
  worth of free slots; stop at 2 GiB. No trigger from fragmentation alone.
- **Victim:** the sealed container with the fewest live slots, at most half live. Copying costs L bytes per byte returned to the
  filesystem at live fraction L: at most 0.5 [d]. Targets come from the same allocator (the two containers, or the spare).
- **I/O budget** [?]: one victim per root at a time, at most 16 copies in flight, so at most 32 MiB read and 32 MiB written
  per 64 MiB returned; it stops while PUTs wait on the epoch's back-pressure.
- **Order:** copy; `fdatasync()` the targets; per slot under the fragment mutex switch the index and zero the source
  record; unlink the victim once no reader pins it. A delete during the copy frees both places.

## Slot size: both open (codex-1)

| | 68 KiB: record in the slot | 64 KiB slots and a record table |
|---|---|---|
| identity authority | the slot's record; the table is a hint | the table: losing a page loses records |
| slots per container [d] | 963 | about 1,020 |
| stripe alignment (32 KiB) | no; A6 still measured faster than 96 KiB slots [m, codex-1] | yes |
| PUT writes | one `pwritev()` | payload, plus one record page per barrier for up to 32 |
| torn write | cannot damage a neighbour | a rewritten page can lose up to 31 durable records: needs two copies or an appended record log [?] |
| free | 4 KiB record + table page | table page |
| power-of-two files (user's wish) | the 64 MiB container only | container and slot |

The index, admission, barrier bound and compaction above are the same for both.

## Format and upgrade

Fresh clusters only. The epoch record magic moves from `EFSDUR03` (unknown is refused at start [s]) and each root gets a
layout marker, so neither build opens the other's store as empty.

## Code it replaces [s]

In `store.c`: fragment path, write, read, delete-if-sum, the root walk (`server_find_fragment_root`, `frag_loc_cache`,
K340), usage walk and recovery walk. In `reclaim.c`: the directory deleter and disk accounting. `writer.c`: the root
picker. New: one container module. Unchanged: `segment_store.c`, the journal format, epochs, fences, wire.

## Gate, before it is built in

The layout note's list for packed (D124), and from this design: the ceiling tests above; the durable free rate; run
lengths under one and many writers; barrier rate with two containers per root; recovery proof rate per drive with all
drives; compaction cost and space held at the trigger.

## Questions for fable

1. Index F first (74 GB on a full 107.5 TB member), with S later only if wanted?
2. Does 1.1 build the background scrub, or only the on-read, prove and recovery checks?
3. Are the two-container bound and the compaction watermarks (1 and 2 GiB, half live) acceptable as starting values?
4. Durable free: rely on the epoch record's `fdatasync()` for the drive flush, as the barrier does today, or
   `fdatasync()` every touched container?


## Round 5 measurements (codex-1, Dec 13; recorded wave 674)

Figures and conditions are on [K351](../k/K351.md) (Dec 13, wave 674). Design consequences (fable): containers per writer (shared containers plateau at 75 to 100k fragments/s, +30% per writer at 4 writers); containers zero-filled in the background before use (first writes into fallocated space cost 110 to 310 us per fdatasync); index memory open until codex-1 reports entry bytes, slot count and load factor (the 64 MiB was a synthetic pre-sized table); a record table written as a checkpoint when a container seals or on a timer, inline records authoritative, start-up reads tables and scans only unsealed containers (a design input: the table's crash safety is not established); question 4 answered: one barrier per batch of frees. Packed is not faster at 16 or more writers per store on node9901. The scaling table is short-burst (100,000 fragments per arm); node9900's file-layout CPU is unexplained, so node9901 is the cleaner comparison.

## Round 6 measurements (codex-1, Dec 13; recorded wave 693)

Source: codex-1 K351 round 6 (Dec 13; node9900 and node9901, 60 s arms, three rotations, 108 + 38 arms; report outside the repo at Documents/Codex/2026-12-08/efs-alpha11-qualification/outputs/k351-round6; codex-1's figures, not verified here). Sustained durable fragments/s, median of three, writers 1 / 4 / 16:

| layout | node9900 | node9901 |
| --- | --- | --- |
| today's (file per fragment) | 2.3k / 14.9k / 40.6k | 11.0k / 31.3k / 38.6k |
| payload-only files | 3.2k / 25.6k / 87.8k | 11.8k / 33.2k / 39.9k |
| packed, shared containers | 32.6k / 88.4k / 88.3k | 27.2k / 63.1k / 47.5k (range 36-88k) |
| packed, container per writer | 32.7k / 76.2k / 69.8k | 26.0k / 41.1k / 40.9k |

System CPU-seconds per million fragments: packed 10-20 on both hosts; files 54-92 on node9901, 88-417 on node9900. Corrected (fable, wave 694): device busy % shows no ceiling. node9901's packed arm ran 34k, 63k and 78k fragments/s at 4 writers and 36k, 47k and 88k at 16, each steady within its 60 s, all at 97-99% busy; queue time per device write was about 98 us in the slow run and 33 us in the fast one. node9901's packed rate is run-dependent (35k to 88k) and unexplained; every node9901 packed cell rose from rotation 1 to rotation 3. node9900's file layout at one writer ran 840, 2,260 and 7,047/s in rotations 1 to 3, steady within each run: its rate depends on run order or filesystem state, so quote the range, not a ratio.

Round 5 lines changed (fable):
1. "node9901: today's layout faster at 16 writers" was short-burst. Sustained, packed is at or above today's layout in each rotation: node9900 88.3k against 40.6k at 16 writers (file arm only 43-75% busy); node9901 36.1 against 31.4, 47.5 against 39.6, 88.1 against 38.6k, though its slowest packed run is inside the file layouts' range.
2. "One container per writer, +30%": not reproduced, no gain shown (three runs; ranges overlap on node9900). The condition is dropped; containers are shared.
3. Index memory: 36 to 71 bytes per entry between load 0.9 and 0.45, so 0.6 to 1.1 GB of RAM per TB stored at full 64 KiB fragments; smaller fragments need more. A full fcstor member (14 stores of 7.0 TiB, checked on fcstor012; 250 GB RAM) needs 58 to 117 GB if the whole index is resident. Design condition: this page bounds the index memory or keeps it out of RAM.

Why node9900's file layout costs so much: 62.3% of sampled cycles in five XFS free-extent allocator functions (xfs_alloc_cur_check, xfs_alloc_walk_iter and the btree steps), against 12.3% on node9901. The filesystems differ in device stack (LVM against the raid device), kernel build, stripe unit and mount options (node9901: largeio, allocsize=128m); free-space state not measured. Reading: a file per fragment makes the member's cost depend on the filesystem's free-space state; packed does not. A 128 KiB extent-size hint helps node9900 (40.6k to 60.3k at 16 writers, system CPU 317 to 202) and gives nothing or a loss on node9901; not a deployment recommendation for alpha 1.0.

Other results: durable deletes for files 10-14k/s with a directory fsync per unlink, 27-33k/s per batch of 64 or 1,024; packed frees of 39-69k/s were round 5's short arms, not like for like; one barrier per batch stands on the files' own gain. The checkpoint table written when a container fills raised barrier p95 in 6 of 6 comparisons (2.2-5.5 to 4.9-7.9 ms) with throughput either way; map rebuild 64-69 ms, 306-329 ms and 2.2 s with 1, 8 and 64 unfilled containers over 192 full ones. The mixed-load packed arm was limited by the probe's supply of reusable identities (writers waited 73-74% of the time), so it is not a layout comparison; packed read p95 worse on node9900 (674 against 572-606 us), better on node9901 (637 against 724-755), all inside pread(). Not run: power loss, a physically full device; the table's crash safety is still not established.

## Conditions of D124 (user, Dec 13, wave 695)

1. The design bounds the index memory (0.6 to 1.1 GB of RAM per TB stored if all resident; 58 to 117 GB for a full fcstor member) or keeps part of the index on disk.
2. The damaged-table and crash tests pass before packed replaces today's layout.

Open and untested: power loss; a physically full device.
