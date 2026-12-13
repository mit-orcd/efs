# K351: packed fragment containers, the design

Alpha 1.1. Paper only: no code, host or run. Verdict: **NOTRUN** (for fable before any code, [D123](../decisions.md)).
[D124](../decisions.md): the user chose packed containers, provided the measurements pass; payload-only files are the
fallback. Source read at devel `2c78fd72a` (`src/server` unchanged since `5cf6f7df4`). Measured figures and why packed:
[layout note](k351-layout-note-20261213.md). Row: [K351](../k/K351.md).

Marks: **[m]** measured, with whose; **[s]** read from source; **[d]** arithmetic; **[?]** proposal, assumption or unknown.

## Terms and shape

- **Container:** one preallocated 64 MiB file `data/containers/<id>` on one store root. **Slot:** room for one fragment.
  **Table block:** a container's list of which identity is in which slot. **Compaction** here means moving live slots
  out of a container; it is not W125 segment compaction. "Packed segments" (W125) stay files and are unchanged.
- A 4 KiB header (magic, layout version, slot size, export), written once at creation and never rewritten. 963 slots of
  `frag_len + 4096` (payload, today's 128-byte record, `efs/frag_record.h`), one `pwritev()` per PUT [s for the iovecs].
  48 KiB tail, holding the table block [d]. Chunk fragments of one export all have one length [s].
- Chunk fragments only. Segment and metadata-table fragments stay files with their own barriers [s].
- A fragment's location never leaves the member (fable). No chunk row, ticket or wire message changes.

## Where writes go

Per root and slot size, **at most two containers accept writes**: one being appended, one sealed container reopened to
refill its free slots. This bound sets four things:
- **Barrier:** at most two `fdatasync()` and the epoch record's, per root and epoch: about 0.75 ms at the 258 us
  `pwrite()`+`fdatasync()` median [m, KCD6 drive, `fsync-data-commit` page] [d]; today one `syncfs()` of the filesystem.
- **Unclean start:** only those two can hold slots their table does not list.
- **Runs:** a root's writes arrive in one container in order (index variant R below).
- **Compaction** is not needed to reuse space: a free slot takes any new fragment of that size.

A free slot is allocated under a per-root lock; writes then run concurrently at their own offsets. The refill container
is the sealed one with the most free slots, taken only if it has at least 64 [?]; otherwise append.

## Index

The record in the slot is the authority; RAM finds the slot; table blocks rebuild RAM. Device bytes added per PUT: the
table block, 32 KiB per 963 fragments, 34 bytes each [d]. Key: inode, chunk, fragment, plus the object generation, which
is a hash and can't be derived (`efs_meta_candidate_gen`) [s]; a 4-byte tag of it is enough, the record decides.

| variant | RAM per TB (14.4 M fragments) | lookup | update | 107.5 TB member |
|---|---|---|---|---|
| F: one hash entry per fragment, about 48 B [?] | 0.69 GB | one probe | insert, delete O(1) | 74 GB |
| R: per inode, runs of consecutive slots: 12 B per run + 6 B per fragment [?] | 0.09 to 0.26 GB | inode, then search runs by chunk | append O(1); a delete leaves a hole; a new run is an insert | 9 to 28 GB |
| **S (proposed):** per inode, sorted blocks of {chunk 4, location 4, tag 4, fragment 1} = 13 B | 0.19 to 0.27 GB (full to 70 % full blocks) | inode, then O(log n) | B-tree insert, delete | 20 to 29 GB |
| T: RAM holds only ranges of (inode, chunk) per container; tables read on demand | 0.4 MB to 0.34 GB | + one 32 KiB read per uncached container; misses may read too | extend a range; stale ranges stay until rewritten | under 1 to 37 GB |

- A file with one fragment on the member costs a per-inode node as well: R and S then cost about what F does [?].
- **This corrects the layout note's "9 to 49 GB".** R reaches 9 GB only when a root's container holds one file's
  fragments in a row. The writer picks the root by load and a hash of inode, chunk and fragment (`pick_write_path`) [s],
  and concurrent writers share the open container, so runs may be one long: then R is 28 GB [d].
- S is proposed because its bound does not depend on the workload and it has no run logic. R saves at most 20 GB, in the
  best case only. F is the fallback if the B-tree is not worth it: simplest, 74 GB of 250 GB.
- T caches nothing useful cheaply: keeping every table is 0.48 GB per TB, more than S [d]. It suits only a small working set.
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
- **GC ACK is unchanged.** Journaled reclaim ACKs after the journal `fsync()` and replays by identity, never by slot;
  `retire_some` and the put-orphan batch keep their one `server_gc_sync_roots()`, a `syncfs()` that also covers freed
  slots, so deletes add no per-container sync and no new code there.
- **Reuse** waits until no reader pins the slot. It need not wait for the free to be durable: a replayed free goes by
  identity, and the direct path has not replied yet.

**Scrub.** There is none today [s]. In containers: read a container whole (64 MiB), check every listed slot's record and
64-bit sum, report a bad one the way the segment audit does, at a bounded rate. 8 TB at 100 MiB/s is 22 h per drive [d].
Whether 1.1 builds a background pass is a question below; reads, prove and recovery check sums without it.

## Start-up

A container is **sealed** when every 4 KiB page of its table block has a good checksum (8 pages, 127 entries each);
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
7,319 MiB/s [d]. Per-drive parallel rate is not measured [?].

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
- **Victim:** the sealed container with the fewest live slots, at most half live. Copying costs L/(1-L) bytes per byte
  returned at live fraction L: at most 1 [d]. Targets are free slots elsewhere, or the spare.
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

The layout note's list for packed (D124), and from this design: run lengths under one and many writers; barrier rate with
two containers per root; recovery proof rate per drive with all drives; compaction cost and space held at the trigger.

## Questions for fable

1. Index S (13 B sorted per inode), or F first for simplicity at 74 GB on a full member?
2. Does 1.1 build the background scrub, or only the on-read, prove and recovery checks?
3. Are the two-container bound and the compaction watermarks (1 and 2 GiB, half live) acceptable as starting values?
