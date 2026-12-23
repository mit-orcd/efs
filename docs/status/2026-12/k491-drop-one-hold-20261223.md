# K491: a chunk is judged and dropped in one hold of the slot lock (Dec 23)

Branch `claude/fix-k491`. [K491](../k/K491.md).

**In POSIX terms:** a write() returns the full count while the mount is discarding the same part of the file after an
earlier write() failed. The new bytes are discarded with the old ones. The next fsync() can then return 0 with the
bytes not stored.

## What changes

`report_drop_chunk()` and `shared_take_back_chunk()` (`src/client/write.c`) judged a cached chunk under its slot lock,
let go, and dropped it under a second hold. Both now drop it in the first hold. `dcache_drop_locked()` keeps its
callers; its body is `dcache_drop_held()`, for a caller that holds the lock. The conditions for dropping are unchanged.

A write() can reach `shared_take_back_chunk()`'s entry between the two holds, by source: the first hold cleared the
`taken_back` mark, and that mark is what makes `efs_fuse_write()`'s shared path refuse a chunk
(`efs_dcache_taken_back_pending`). The call runs at a PUT's end, under no write gate. Not shown on a mount.

**The second case in POSIX terms** (by source): the file is open on more than one mount, and a write() fails while its
upload is still running. Until that upload ends, another write() of the same part gets EIO. A write() issued as the
upload ends can return its full count and have its bytes discarded. No later call reports it: the take-back records no
writeback error, so fsync() and close() answer 0, and a later read() returns the older data. The unit shows the bytes
dropped (2 of 2); it does not call fsync().

**1.0** (`d6c2a095ec2a`) has both functions with the same two holds, and the same refusal that the mark lifts.

The ticket, row and read-image steps that follow the drop are still outside the lock, as before; this change does not
look at them.

## Lock order

`g_wb_error_mu` is now taken under a slot lock on two more paths (`wb_error_record_dropped`, `wb_error_record_lost`);
`wb_error_record_resolve` already was. No function takes a slot lock while it holds `g_wb_error_mu`. From
`grep -n 'g_wb_error_mu' src/` (all in `write.c`), the 13 holders call only:

- `efs_wb_error_sample`, `_sync`, `_add`, `_lose`, `_discard`, `_resolve` (inline, no lock);
- `wb_error_get`, `wb_error_retire`, `wb_stalled_moved` (list, allocation and an atomic; no lock);
- `wb_loss_settle`, which calls `efs_client_lost_byte()` (`ops.c`). That takes `g_epoch_mu`, and no holder of
  `g_epoch_mu` reaches the chunk cache or `g_wb_error_mu`.

The gate runs ThreadSanitizer with `detect_deadlocks=0`, so this reading is the only check of the order.

## Units

`tests/test_k491_discard_gap.py` (in `make test`) runs a write() at the first release of the slot lock inside the
function. Before: `report_drop_chunk()` dropped it in 8 of 8 cases, 4 of them with fsync() answering 0;
`shared_take_back_chunk()` in 2 of 2. After: 0 of 10.

Harnesses that slice these functions follow the split: `test_client_memory.py` and `test_slot_flush_node_move.py`
add `dcache_drop_held` to the sliced names. `test_k201_ordered_size.py` has its stand-in for `dcache_drop_locked`
split the same way (a `dcache_drop_held` and a no-op `dcache_uncount_extra`). No expected value changed.

## Member cells

Not needed for this change (fable decides). Both functions run only after a write() has already failed: a given-up
write's chunks, or a shared-mode take-back. With one of three members stopped, stripes are still acknowledged, so
neither runs. When they do run, the change adds no wait and no network call: it moves the drop into the hold that was
already taken, and the conditions for dropping are the same.

## Gates

Lands directly after K508, as `claude/k491-landing` (`claude/k508-landing` 725779400, devel f9ce11a62, this branch).
Counts are in the hand-over. Only as extra evidence: the join with `claude/k501-on-k508` 9fc7c8775 at `e8f2f083a` ran
`make -i test` with 0 ignored.

Budget row for `tests/test_k491_discard_gap.py`: eight copies at once on fcstor005 (GCC 11.5.0, 24 CPUs, load 6 to 7),
three rounds, 24 of 24 exit 0, 0.631 to 0.638 s each. 0.638 s times 1.25, rounded up to 5 s: 5 s.
`tests/test_make_test_recipe.py` is in `make test-long` only, so the `make -i test` runs did not include it.
