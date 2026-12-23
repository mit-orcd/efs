# K201: the drop count one short, forced cells

**Verdict: the count was short, the contents right in every state the code can reach.** Linked: K201.

`tests/test_k201_mounted.py dropped` once saw `chunks=5 bytes=655360 kept=0` for a failed `write()` of 6 chunks (head
of the second group, one of 132 runs); it did not come back in about 130 traced runs each on that head and on devel.

**Cells** (devel `c30498866` and `b761dd85ab60`, plain builds with the scratch patches below, fcstor004, 2+1 on three
loopback members, stores on `/data1/04`), chunks 1-6 each, identical on both trees:

| State forced at the drop | `report-drop` | Stored bytes (writer, other mount, remount) |
|---|---|---|
| the chunk's cache entry gone | 5 chunks, one line, the failure's signature | old, right |
| a PUT of it in flight (a pinned snapshot count, not a real PUT), released before or after the next `fsync()` | 5, then a later line with 1 (`lost=-1`, which the test's pattern does not match) | old, right |
| the chunk left out of the held list | chunk 1: 5; chunks 2-6: 6 | chunk 1: **the writer's mount reads the new bytes**; all else right |

In the last row the test itself removes the entry; no source path does (`report_cut_units()` lists a dead unit's members
whole). In every cell `write()` succeeded and `close()` returned the first error, `EIO`.

**Change** (`cbce8f720`): a unit's first cut counts every member, with a cache entry or without one. After it, the six
"entry gone" cells count 6 (`bytes` stays 655360: an absent entry has no extent), contents right; the unchanged mounted
`dropped` test passes; `tests/test_k201_ordered_size.py` was red on devel in the two new checks.

**Which state fits the old failure:** the absent entry does, the pinned form does not. The failed run had passed the
checks before the count (`close()` `EIO`, then `fsync()` success on that description), and with a pinned chunk that
`fsync()` returns `EIO`, with the change and without it.

**That second `EIO` reports the same loss again:** `close()` had returned it to the description, and the pinned bytes are
of the same failed `write()`, with nothing newer unstored. It is recorded when the pinned member is dropped
(`report_drop_chunk()`, which calls `wb_error_record_lost()`, or `wb_error_record_dropped()` for a settled copy; the
latter records too once the lost byte has ended the give-up). Which of the two ran is not traced. Whether a real `PUT` of
a unit member can still be in flight at that drop is not established; the pin here is synthetic.

**Reproduce:** `scripts/evidence/k201/trace_patch.py`, then `scripts/evidence/k201/cells_patch.py`, in a throwaway copy of the commit, then
`STORE=<run dir> OUT=<dir> scripts/evidence/k201/cells.sh <copy>`.

**Not covered:** which state the original failing run was in (its store is gone); the test still requires 786432 bytes,
so an absent entry fails it until the assertion checks contents. The two chunk-1 "omitted" run directories are kept:
fcstor004 `/data1/04/k201-cells-devel/omit-1`, `/data1/04/k201-cells-head/omit-1`.
