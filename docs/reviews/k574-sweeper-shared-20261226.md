# K574: a sweeper upload of a shared-mode part

Source reading of 99b14b1145ca for K574 and 1.0.2. Nothing was run. Line numbers are `src/client/write.c` unless named.
"Traced" means the lines were read along the path; "inferred" means a step was not followed to the end.

**Result.** The background sweeper can upload a shared-mode `pwrite()` part before that call's own flush. On success the
call still publishes it before returning. The new exposure is a call that **fails** while the sweeper's upload is still
out: one narrow window in which a REPORT could publish the failed bytes (row 3), and `EIO` for the next `write()` of
that chunk while the upload runs (row 4).

## Can the sweeper take the part

| Part staged by the shared call | have_base | Sweeper takes it |
|---|---|---|
| Partial, chunk has a map record (also past end of file inside it) | 1 (8795 cache hit, 8805 base fetched) | only when `dirty_bytes` > limit (13376–13391) |
| Whole chunk | 1 (8890, 8911) | at any dirty level: it kicks the sweeper (8896, 8917, 13538) |
| Hole, or chunk past the last record | 0 (8792) | no |
| Base fetch failed (silent) | 0 (8805) | no |
| Piece of at least half a chunk at one end (lazy) | 0 (8802) | no |
| `O_APPEND` part (append stage commit) | 0 (~12079) | no; `dcache_flush_slot(…,0,0)` skips it too (10173) |

The limit is 128 MiB by default (`EFS_DCACHE_BYTES`, 13255) and counts the whole mount's dirty bytes. The steal's
`EFS_ERR_BUSY` for an owned writer state cannot happen: neither `efs_dcache_bind_writer` nor `efs_dcache_write_lane`
has a caller. The sweeper looks at neither the shared call table nor the append lock (traced).

## What the shared path assumes

| # | Assumption (line) | With the sweeper's upload | Which call sees what | Basis |
|---|---|---|---|---|
| 1 | The call's flush publishes what it staged (`efs_append_flush_report`, append.c 183) | Holds. The entry stays pinned, so the flush does not skip the file (append.c 177, 203); it waits for the sweeper's upload window (`put_win_wait`, 10580) and makes one more pass if that upload failed | `pwrite()` succeeds as before | traced |
| 2 | Same, when the sweeper's upload is slow | The wait for another's window has a bound (10580). Past it the flush fails and the part is taken back | `pwrite()` fails (errno by `fuse_write_errno`, `EAGAIN` or `EIO`) though its bytes are still being stored | traced; own slow upload fails the call too |
| 3 | A `write()` that returned -1 is never published (12652, D53) | Take-back marks the entry `taken_back` and frees the REPORT marks (12607–12690). The sweeper's upload, ending later, records its object and **marks the chunk again** (7607) before the upload's end discards it (9913 → 7062 → 12602). The call is no longer listed (1228), and no REPORT code reads `taken_back` | A REPORT of the file that snapshots between 7607 and the discard can publish the bytes of a failed `pwrite()`; then `read()` on either mount returns them. No RPC lies between, so the window is short | inferred: the REPORT's own handling of that record was not followed |
| 4 | Nothing of the file is left over when a call starts (12656) | A chunk whose upload still runs is refused (`efs_dcache_taken_back_pending`, 12637; efs_fuse/write.c 681) | the next `pwrite()` of that chunk on this mount fails `EIO` until the upload ends; the sweeper's job runs under its own deadline, not the failed call's | traced |
| 5 | A failed call's late bytes never overwrite the other mount's later write | Holds by source for the cases read. A span is not compared with the row's generation (publish.c 380), but is refused `STALE` when it overlaps a live span (OVERLAP) or when a full image was stamped after its ticket was admitted (`late_image`, 195). A whole-chunk image is also refused against a newer span (FOLD_LIST) | other mount's `pread()` keeps its own bytes. A later write of a **different** range does not refuse row 3's span | traced in publish.c; a `STALE` replay after take-back not followed |
| 6 | One upload of a part's bytes (K236 comment) | No two concurrent uploads of one snapshot: the entry is clean while the sweeper holds it. A second upload is sequential: after a failed sweeper upload re-dirties the entry (9834), or the forced retake in `dcache_own_look` (10624) for `fsync()`, `close()`, `O_SYNC` | nothing visible | traced |
| 7 | A background REPORT leaves a file with a shared call alone (1497, 2111–2135) | Holds: the sweeper sends no REPORT itself, and one it asks for is held until the call ends | nothing | traced |
| 8 | Ticket and base generation | The sweeper uses the same steal and PUT as a flush (9617, 13877), with its own ticket per upload | nothing new | traced |

## Other takers with the same blind spot

A check added only at the sweeper's choice (13376) does not cover the per-file flushes (10534, 10694, 10741), the
flush-all and over-limit inline flushes (10446, 13573) or the write-back worker (13950).

## Not checked

Whether a clean pinned entry left by take-back is served to `read()` on this mount while the upload runs. The real
flusher of K574's `O_APPEND` arm. Sticky write-back errors from a sweeper upload refused for quota.

## Red unit for row 3, and two repair candidates (Dec 26)

`/usr/bin/python3 scripts/evidence/k575/red_unit.py` (sliced, Mac or Linux) is red on `99b14b1145ca` in three orders:
the take-back before the landing, between the landing's slot unlock and its mark, and around a landing that runs after
the take-back freed the marks (12665) and before it flags the part. Controls: a part not taken back is marked, and the
upload's end forgets the row. **Candidate 1, mark inside the slot hold, is not enough alone:** tried on a scratch copy it
passes the first two orders and fails the third (a check of `taken_back` with the mark left where it is fails the last
two). It would also need the take-back to flag before it frees the marks (untried). Its lock order: a lexical scan of
`src/client` found **no place** that takes `dcache_mu` with `dirty_mu` held, directly or through a callee, and none that
takes `dirty_mu` under `dcache_mu`, so the repair would add the first such order; the scan does not follow function
pointers, and its hits were dismissed by hand (`efs_wait_cond`'s generic mutex; `efs_client_append_stage_enter` and
others past an early-return unlock). **Candidate 2, skip `taken_back` entries where the REPORT collects (3769, 4106):**
once the mark is consumed nothing brings the record back: the upload's end forgets it (12628), and a later mark on the
forgotten row finds no identity (`report_fill_owned`). But `shared_take_back_chunk` clears the flag and drops the entry
under the slot lock (12613, 12621) **before** `putid_drop` and `export_forget_unreported` (12627, 12628), so a REPORT in
between sees no flag and can still send it: those two would have to come first. Candidate 2 was not tried; the unit
asserts at the mark, so it would need its assert moved to the collection. No repair is built (K575 is proposed for 1.2).
