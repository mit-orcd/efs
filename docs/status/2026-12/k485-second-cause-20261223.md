# K485, second cause: form, three answers by source, the units and the code (Dec 23)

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

## The code (claude/k485-step2, on the step 1 head ac2fd847f)
As the form above, and where it differs (for fable to rule with the diff):
- A row created again starts with `own_seq` at its bucket's floor, so a reply older than the eviction stays out after
  a newer reply has made the row again. `map_drop_absent()` raises the floor to its own request's number, so the other
  records of that reply are not refused by it.
- Own ranges are set aside in the read thread **before** the batch's pull takes its number (`client_read_run()`), and
  in the worker before its own forced pull.
- A refused reply that creates no row is kept for the caller that asked: the read batch, and also the flush's and a
  partial write()'s base fetch (the form named the read only).
- A pull with no caller to keep it (prefetch, open's window, the fallback fetch) asks again: treating the record as a
  hole would write zeros. It ends at the thread's RPC deadline (EBUSY) or, after one D64 budget (30 s) of refusals in
  a row, with EIO; the bound is a fixed time from the first refusal, so a refused reply renews nothing. A range with a
  refused record is not stamped fresh.

## fable's two conditions
**(a) What a store on a kept base is conditioned on.** No source change was needed: a flush's and a replay's condition
is the row their own fetch returned, so for a kept reply it is that reply's generation (`bg = obs.generation`), never
unconditional. A full image is a compare-and-swap (`publish.c`: `!delta_len && expect != committed` is STALE); a span
is made only for one contiguous own range and carries only its bytes (`span_of()`). `kept-absent` (the reply says no
row): condition 0, which a server holding a row refuses by the same line. Orders that reach it: the row survives a
pull that says "no row" because it is this mount's unreported PUT, was committed again during the request, or changed
during it; the server has no row only after another mount's truncate or unlink.
Units: `kept-base` (stored on 600 while the server holds 700; the second fetch is stored on 700 with both commits'
bytes), `kept-absent`, `floor-every-reply` (EIO at the bound, no row, never zeros).

Units, `python3 tests/test_k485_late_row.py` (also under Python 3.9): 16 cases PASS: the five orders, `evicted-late`
(red with the floor disabled, built a second time that way), `floor-always` (a removal during the reader's own request:
one request, no row, new bytes), the forced pull failing for a read, a flush base and a write base (the error, no
fetch), two controls. The order "set aside before the number" is asserted on the source. 119 tests that slice the
changed files: the six red ones are red on ac2fd847f too. Linux (fcstor012): `make` and test-bins rc=0, no new warning
in src/client or src/meta.

**Found after fable's read: two removals raised no floor.** Up to `c6a812372` only the close-time ghost drop raised
it in the evictor; the LRU eviction (`evict_one()` through `efs_export_evict_ino()`) and the cold-tab drop
(`efs_export_drop_tab()`, all 1,024 buckets) removed rows without it, so a reply in flight installed the row from
before the commit. Units `evicted-lru` and `evicted-tab` run the two real functions: red without the raises, green
with them. The `evicted-late` unit had removed the row by hand and could not see it.

Also since fable's read: a run of refusals ends EIO at the thread's deadline too, never EBUSY (`floor-deadline`), and
`k485_row_floor` is on the ThreadSanitizer list (`floor-race`; red with the commit's lock removed; 152 entries).

**The reply's errno (fable).** No source change: read() maps a failed pull to EIO in `efs_client_read_open()`,
write() in `fuse_write_errno()`, fsync() in `fuse_fsync_run()`, close() in `efs_fuse_flush_ino()`. Unit
`tests/test_k485_errno.py`. truncate() and fallocate() reach a flush through the namespace mapper, which can still say
EBUSY on devel for a flush out of time (K510's row; the flush pulled before this change too).

**(a) as a unit.** `kept-base` now stores a whole image on the kept reply's 600, takes the replay the server's refusal
starts, fetches again and stores on 700 with both commits' bytes; `kept-absent` sends a whole image with condition 0.
The refusal itself is `publish.c`'s base compare, asserted in the source.

**A raise only when a chunk row left (fable).** Chunk rows leave only through `remove_chunk_at()` (`drop_chunk`,
`drop_chunks_from`, `evict_ino`, `forget_ino`) and with a whole table (`drop_tab`, `efs_export_free`). Both count the
rows per thread (`efs_export_chunk_rows_left()`), and every client site raises only if the count moved: `evict_ino`
answers 2 both for "nothing staged" and for a stale count whose rows did leave, so its answer is not the test.
`forget_name` keeps chunk rows and raises nothing now. `efs_export_free` has three client call sites and no raise:
`efs_client_shutdown()` (node_cache.c, after the evictor and read pools are stopped and every connection is destroyed,
the FUSE loop over), the launcher parent's empty shell (main.c, it never sends a request), and the re-init at mount
start (main.c `ready:`, under the table lock, before FUSE serves): no reply can be installed after any of them.
Unit `raise-only-rows` (red before: a `stat()`ed inode raised).

## Cost in requests (GETCHUNKS from the mounts' `EFS_RPC_PROF`, head 01f280437 beside devel a1141b92d, two rounds each)
| run | files | head | devel |
|---|---|---|---|
| fstor007, 1 mount: 1 MiB write, fsync, read back | 200 | 400, 400 | 400, 400 |
| fstor007, 1 mount: 4 KiB | 200 | 400, 400 | 400, 400 |
| fstor007, 1 mount: 1 MiB, four rewrites each | 50 | 550, 550 | 550, 550 |
| node9900, 12 mounts x 8 writers, 1 MiB | 1920 | 4780, 4754 | 4786, 4751 |

3 members, TCP, private cluster under `/data1/efs/runs/k485-cost*`; no writer failed. Reproduce: each writer writes,
fsyncs, drops the page cache (`posix_fadvise`), reads back; 3 s later one stat() on each mount, then the last
`RPC-PROF ... getchunks=` line of each mount log, before subtracted from after.

## Runs on f8578e4fa (Dec 23)

**Full sanitizer lists, on mount hosts.** ASan on fcstor004: 159 of 159. TSan on fcstor005: 150 PASS of 152;
`tsan_tsd_destructor` NOTRUN (this toolchain shows no report without the suppression; not run on devel here) and
`k485_row_floor` failed by the test itself: the arm with the commit's lock removed sent its expected report to the
list's log. Fixed in `cd3e58400` (test only); that entry alone then PASS on fcstor005, red without the lock.

**Eviction stress**, node9900, TCP, 3 members and 1 mount, `EFS_CLIENT_META_MB=64`, 100,000 files of 4 KiB, a `stat`
walk and a read walk with 4 threads rewriting and reading beside; arms `walk`, `io` (+ fio write and verify, 2 x 1 GiB)
and `slow` (+ member 2 stopped 300 ms of every second; rerun, because fio did not start in the first pass of this arm).
Counting lines added to a copy of each tree. Every arm, both builds: 0 wrong reads, 0 failed calls, fio rc 0; head
0 calls ended by the refusal path.

| head f8578e4fa | pulls | repeated | refused | longest run | floor raises | evictions | GETCHUNKS head / devel a1141b92d |
|---|---|---|---|---|---|---|---|
| stat, walk | 5,718 | 3 | 7 | 2 | 162,496 | 17,602 | 14,300 / 13,375 |
| read, walk | 17,456 | 67 | 793 | 12 | 693,696 | 196,173 | 244,226 / 242,661 |
| stat, io | 7,312 | 142 (1.9 %) | 159 | 54 | 225,526 | 37,505 | 14,650 / 13,107 |
| read, io | 19,364 | 62 | 707 | 54 | 699,593 | 179,578 | 245,356 / 243,475 |
| stat, slow | 7,910 | 0 | 1 | 0 | 70,916 | 23,936 | 16,011 / 17,241 |
| read, slow | 20,149 | 164 | 577 | 57 | 841,845 | 52,416 | 248,649 / 247,817 |

Evictions count calls of `evict_one()`; a table drop raises 1,024 floors, which is most of the raises. **fable's bar
(repeated pulls under 1 in 100) is missed by one arm, `stat` with fio beside (1.9 %).** By the ruling the next piece
is that the callers which drop a refused reply keep it. Those are `efs_client_pull_chunks_range()` (read ahead, the
range pull of read(), the FUSE write path's base) and `efs_client_pull_chunks_range_absent()` (read.c, write.c, FUSE
write); the reader's own pull and `efs_client_row_refresh()` keep it. At the end of the budget they return NET or, if
the thread's deadline passed before the first request, BUSY; read() makes both EIO (`efs_client_read_open`, read.c:3398).

The earlier walk on 8f5c70c64 (same small table): 52, 55 and 108 refused replies, 194,895, 74,816 and 125,632 raises;
evictions were not counted.

**Rate** (node9901 alone, `c6a812372`, before the floor change, against devel a1141b92d; one 4 GiB file, 5 alternating
rounds). First read, `O_DIRECT`: median 2,397 against 2,633 MB/s (-9 %), mean 2,557 against 2,587 (-1 %), head lower
in 3 of 5 rounds. Buffered: median 876 against 828. Writes within 2 %. GETCHUNKS on the first read about 575 against
520. Not rerun on a later head.

## make -i test and the floor entry (Dec 23)

`make -i test` on fcstor003, 3d7d9e693 beside devel a1141b92d, one arm after the other: devel no failure; head two,
both harnesses that compile slices of the source (`test_get_integrity.py` named `chunk_get_worker` for code now in
`chunk_get_local`; `test_client_metadata_authority.py` lacked the floor stubs). Fixed in `647cec7f0` (tests only); the
two then PASS on fcstor003. The whole run was not repeated on 647cec7f0.

`k485_row_floor` as a list entry on 3d7d9e693 (fcstor004): PASS, red without the commit's lock. With the full TSan run
(152 run) that is 151 and `tsan_tsd_destructor` NOTRUN.

A repeated pull costs one extra GETCHUNKS (mean 0.26 ms in the stress run). In the `stat` with fio arm: 142 repeats;
devel has no ask-again path (GETCHUNKS 13,107 devel, 14,650 head; the difference beyond the 142 is not attributed).

## Before the go (fable and the tech lead, Dec 23)

**One hold of `idx_mu` at all four removals** (f8578e4fa): `resize_file()` ops.c lock 2238, drop and raise 2246-2249,
unlock 2257, no exit between; `evict_one()` stage_evict.c lock 488, raise 513, unlock 524; the cold-tab drop lock 643,
raise 655, unlock 661; `efs_client_stage_evict_ino()` lock 831, raise 840, unlock 846. A reply is tested against the
floor and installed under the same mutex (`apply_chunk_recs()`, ops.c 356-407, test at 361).

**Cost of the repeats (bar moved by fable, met).** 142 repeats at 0.26 ms are about 37 ms against 160 thread-seconds
of walk (16 threads, 10 s), about 0.02 %. Step 2 lands without callers-keep-reply, which is a 1.2 line on K485.

**GETCHUNKS 14,650 against 13,107 was unequal work, not more asks per call.** In that run the four rewriting threads
looped for as long as the arm ran. Counted again on node9900 with fixed work (20,000 rewrite and read pairs beside each
walk, fio beside, same `EFS_CLIENT_META_MB=64`), head f8578e4fa against devel a1141b92d, one run each:

| arm | GETCHUNKS head / devel | walk head / devel | files/s head / devel |
|---|---|---|---|
| `stat` with fio | 102,585 / 102,452 (+0.1 %) | 9.96 / 9.62 s | 10,041 / 10,390 |
| read with fio | 303,275 / 305,238 (-0.6 %) | 28.07 / 29.20 s | 3,563 / 3,425 |

The pull loop's requests by call stack agree too (each mount's log, whole run): 100,000 / 100,000, 40,025 / 40,000,
39,680 / 39,523, 4,008 / 4,079. Callers, the same on both: the flush's merge base
(`efs_client_pull_chunks_range_absent()` from `dcache_fetch_merge_base()`, under `efs_dcache_flush_ino()` and the
pressure flush) and `shared_write_refresh()` in `efs_fuse_write_buf()`. Wrong reads: head 0; devel 4 in the read arm (the defect this row is about).

**O_DIRECT reads, ten alternating rounds**, f8578e4fa against devel a1141b92d, node9901 held alone (a live cluster
runs on that host; 1-minute load 3.3 to 8.4), Dec 23 23:20:59Z to 23:33:23Z, MB/s:

| | head median (range) | devel median (range) | rounds head lower |
|---|---|---|---|
| read1 | 2,721 (2,547-2,850) | 2,736 (2,572-2,883) | 6 of 10 |
| read2 | 2,782 (2,528-2,981) | 2,813 (2,678-2,910) | 6 of 10 |

No difference shown. The head sends 575 GETCHUNKS on the first read against 520, in every round.

**TSan, 150 of 152 in the full run:** the two are `tsan_tsd_destructor` (NOTRUN, this toolchain) and `k485_row_floor`
(my test's fault; PASS as a list entry on 3d7d9e693), so 151.

**`make -i test`, 3d7d9e693 beside devel a1141b92d:** devel no failing line. Head:
`make: [Makefile:906: test] Error 1 (ignored)` (test_get_integrity) and
`make[1]: [Makefile:606: test-wb-runtime] Error 1 (ignored)` (test_client_metadata_authority); both fixed in 647cec7f0.

**Units** (tests/test_k485_late_row.py): the base of a refused store, `kept-base` and `kept-absent`; the floor rule,
`raise-only-rows`, `evicted-lru`, `evicted-tab`, `evicted-late`.

## Join with K387 and K501 (Mac only, no host run)

K508's cut changes what `tests/test_k485_unreported_base.py` reads after `dcache_cut_at_lost()`. Both directions were run: the old expectations fail on the join (byte 0 `A`, want `r`), and the new ones fail on step 2 without K508 (byte 0 `r`, want `A`).

**`own_seq` and `pull_first` are neither stored nor sent** (read from source). A member's store holds `struct efs_meta_chunk`,
written field by field by `pack_chunk()` (`src/meta/meta_apply/rows.c`). A GETCHUNKS reply is `struct efs_chunk_rec`,
zeroed and filled field by field in `host_getchunks_collect()` (`src/server/raft_host.c`). Neither takes a
`struct efs_chunk_entry`; its `sizeof` appears only in allocations, memory accounting and one count bound. So no row or
wire encoding changes and the protocol number stays.

**Memory.** `struct efs_chunk_entry` is 856 bytes on 17d871b6db and 872 here (+16). Members do not keep their rows in
this struct: nothing under `src/server` or `src/meta/meta_apply` calls `efs_export_set_chunk*()`, so a member pays only
for the initial 16-row table of an export. A client pays 16 MB per million cached rows. For K503's 1.2 work:
client-local fields belong in a client-side record.

## Gate on the landing shape (Dec 23 and 24) — PASS

**Heads.** `a355efddd9` (17d871b6db, K501 `d6ce3ac75d`, K485 steps 1 and 2) beside `d6ce3ac75d` without K485.
**Hosts** (ORCD, RHEL 9.8, x86_64, private libfuse 3.18.3, TCP): fcstor006 for the lists and `make -i test`
(stores `/data1/07/k485-join`, mounts and `TMPDIR` under `/tmp/efs/mounts/k485-join`), node9900 for the counts, the
race and K501's mounted unit (stores `/data1/efs/runs/k485-join`, mounts `/data1/efs/mounts/k485-join`). Both shared
with other sessions' runs. No privileged command.

| check | result on `a355efddd9` |
|---|---|
| `bash tests/sanitizer_check.sh asan` | 177 run, 0 failed, rc 0 |
| `bash tests/sanitizer_check.sh tsan` | 170 run, 1 failed: `tsan_tsd_destructor` NOTRUN (toolchain), expected beforehand |
| `make -i test`, head and base | rc 0 and rc 0, no `(ignored)` line on either; the same two NOTRUN notes on both (cluster scripts absent, no `valgrind/memcheck.h`) |
| `test_k501_mounted.py` (not in `make test`) | 0 of 20 tries with wrong bytes |
| docs-check, `test_sanitizer_run.py`, `test_make_test_recipe.py` (Mac) | pass |
| Mac, every unit naming a touched source file (239) | none fails that `d6ce3ac75d` passes, except one `test_posix_phase_trace.py` failure below |

No member cells (fable: no line of `node_cache.c` or `inode_rpc.c` changes).

`test_posix_phase_trace.py` failed once in a parallel Mac unit run; its failing line was not kept. It then passed 3 of 3
on both trees, 24 of 24 under 24-way parallel load on the Mac, and 3 of 3 on fcstor006.

**Requests and wrong reads at fixed work** (`scripts/evidence/k485/walk_count.py TREE NAME`, on a copy of each tree
patched by `scripts/evidence/k485/count_getchunks.py TREE` and built with `make -j32 && make -j32 tests/faults/efsd`; 100,000 files,
`EFS_CLIENT_META_MB=64`, 20,000 rewrite and read pairs and fio beside each walk):

| arm | GETCHUNKS head / base | walk head / base | wrong reads head / base (of 100,000 walked + 20,000 beside) |
|---|---|---|---|
| `stat` with fio | 102,604 / 102,443 (+0.16 %) | 10.00 / 11.13 s | 0 / 0 |
| read with fio | 303,599 / 303,698 (-0.03 %) | 31.49 / 33.96 s | 0 / 0 |

This arm does not show the defect on the base; the race does.

**Zero-read race** (`scripts/evidence/k485/mounted_loops.py`, once per tree, on built trees with `tests/faults/efsd`).
The first attempt did not build the fault daemon and ran no cell; it was run again.

| | head | base |
|---|---|---|
| load reads returning zeros | 0 of 122,880 | 32 of 102,400 |
| cells rewriting old data, 200 reads each | 0 wrong reads in every cell | 12 cells with wrong reads, up to 40 of 200 |
