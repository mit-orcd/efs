# K485, second cause: form, three answers by source, five red units (Dec 23, for fable; no src change)

Red units: `python3 tests/test_k485_late_row.py` on the step 1 head (`056e7add7`): 5 orders FAIL, 2 controls PASS.
Production pull/apply, commit, read worker and row table; the members are a model.

| case | order | today |
|---|---|---|
| `before-answer` | PUT landed; old row applied; REPORT answered; read (the order traced on a mount) | old |
| `late-reply` | row asked; REPORT answered; reply applied; read | old |
| `two-commits` | commit 1; row asked; write, commit 2; reply applied; read | commit 1's |
| `trimmed` | as `late-reply`, the cache node emptied before the apply | old |
| `commit-in-fetch` | own 4 KiB over a row with a delta; its commit lands during the data fetch | own bytes gone |

Owed with the code (nothing to drive yet): row evicted, then a late old reply.

## Form
1. One mount-wide rising number, `efs_client_seq_next()` in write.c on `g_dcache_seq` (agreed with K501; no branch has
   it yet). A row request takes its number **before** it is sent: the pull loop (ops.c:795) and open (open.c:794).
2. The row keeps one new field, `own_seq`, plus a "pull first" bit. A reply numbered below `own_seq` is not installed.
   A commit sets `own_seq` to a new number and the bit, under idx_mu before the body is freed; a newer reply clears it.
3. A read sets its own unpublished ranges aside, then looks at the row; with the bit set it pulls once; it lays the
   ranges over what it fetched. (The whole image is step 1's.) One pull is enough: a later commit is of a write()
   that either was set aside or had not returned when this read began.

## fable's three questions
1. **The clock, and where the last stamp lives.** `map_snap_next()` cannot serve: it numbers the apply, not the
   request. The stamp is on the row, not the cache node (which `trimmed` removes). The row is removed by
   `map_drop_absent()` (ops.c:622), truncate (ops.c:2101), forget_name (ops.c:2241) and the evictor
   (stage_evict.c:830). Proposed: a fixed floor per inode hash bucket, raised by each removal; a reply numbered below it
   creates no row and the reader asks again. No allocation and nothing to sweep, unlike a floor in `epoch_seen`.
2. **Every writer of the table** (only `efs_client_set_chunk()` adds a row): the pull apply and open's install (both
   through `apply_chunk_recs()`: refused when older); the PUT's own row (write.c:7458, :7487) and
   `export_forget_unreported()` (write.c:12143) keep `own_seq` (`efs_export_set_chunk()` rewrites an existing row in
   place and zeroes only `map_snap`); the removals above raise the floor; `map_drop_absent()` also drops no row stamped
   after its request.
3. **Where stored own bytes stop being served from the entry:** `dcache_note_committed()` (write.c:11944; callers
   REPORT, STALE replay, replay_unheard). So the stamp is set there, with or without a cache node.

## Readers that must obey the bit
The read worker; the one-part path and `efs_client_read_refs()` (before their read-cache hit: an old row's key matches
an old image); `efs_client_map_fresh()` (false with the bit: covers the 200 ms trust of a leased read); the flush's and
a partial write()'s base fetch. Shared-mode reads use private maps and are not touched.

## Files
ops.c, read.c, write.c, efs_fuse/open.c, client_internal.h, include/efs/metadata.h, src/meta/metadata.c (the field's
setters and the floor). Cost: one row pull per part after its commit (a read after a commit already pulls, by the
revision); an extra buffer only for a read chunk that has own unpublished ranges. Not measured.
