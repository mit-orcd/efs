# K217: read() after a given-up write below the published size returns the stored bytes (Nov 30)

Purpose: [K217](../k/K217.md), blocks alpha: yes. Verdict: **PASS** in unit cases and on one host, with one case left
open (an earlier `PUT` still in flight, below); the full gate is **NOTRUN**. Branch `claude/k217-drop` on devel
`042fdb605`, not merged; source tested: `1bb3b5acc`. Client only: no protocol, store or `REPORT` change.

## Behaviour, in POSIX terms

Condition: on one mount a `write()` returned its count, the client then gave the publication of those bytes up
(`fsync()` returns -1 `EIO`), the loss lies wholly at or below the file's published size, and no newer bytes of that
128 KiB chunk are waiting to be stored.

| | before | with this change |
|---|---|---|
| `read()`, `pread()` of the range on that mount, any descriptor, also after all were closed and the file reopened | the given-up bytes, no errno, for as long as the mount lives | the stored bytes (zeros where nothing was ever stored), size unchanged |
| the same after another mount's `pwrite()` over the range and its `fsync()` returned 0 | still the given-up bytes | the other mount's bytes |
| other mounts | the stored bytes | unchanged |
| stored data | the old bytes | unchanged |

POSIX leaves the file's content unspecified after a failed `fsync()`; it does not allow one client to keep returning
bytes that no other client and no later mount will see, over a later successful write.

### The errno does not change (not fixed by this item)

1. **Which calls:** after the give-up, on the writer's mount only and for that file only (every name of it), `write()`,
   `pwrite()`, `fsync()`, `fdatasync()` and `close()` return -1 `EIO` on every descriptor, those open at the time and
   those opened later (a read-only one gets it from `close()`), until the mount is unmounted; `open()`, `read()` and
   truncate calls succeed, and other files and other mounts are not affected.
2. **Why a truncate ends it above the size and not below:** where the loss reaches past the file's published size the
   mount records the first lost byte, and a truncate to or below it removes everything the error stands for; at or below
   that size the old bytes stay in the file, no byte is recorded, and what is left is the plain write-back error, which
   only a later publication of the given-up bytes would resolve, and that never happens.

How each is known: `write()`, `fsync()` and `close()` returning `EIO`, also on descriptors opened later, and the other
mount and another file unaffected: the mounted test below (forced give-up). `fdatasync()`, truncate succeeding without
ending the error, hard links and sentence 2: by reading (`efs_fuse_write`, `efs_file_sync_error`,
`efs_client_lost_note`, `efs_client_published_cut`) and the [K201 page](k201-ordered-size-20261128.md).

### Cases that behave as before or differ

- **Newer bytes of the chunk still to be stored** (a later `write()` into the same chunk returned success): `read()`
  shows both writes and the next store publishes both (K201's known limit). If the newer one is given up too, the table
  applies.
- **Left open: an earlier `PUT` of the chunk still in flight at the give-up:** the cached copy stays, so `read()` can
  go on returning the given-up bytes as before this change, and nothing added here drops it later (by
  reading: while that `PUT` runs the bytes are laid over every fetch, and an image cached then can be served until the
  chunk's row changes; no case runs past the `PUT`'s end) (`shortcut:` comment in `dcache_identity_abandon`). By reading; unit case `below-kept-flying` asserts that it
  stays.
- **A chunk that belongs to a multi-chunk `write()` with a given-up member:** every member is discarded by K201 at the
  file's next report, not at the give-up (by reading; unit cases `unit-below`, `unit-merged`).
- **Loss past or across the published size:** K201's behaviour, unchanged.

## Reachability

Forced here with the test hook `EFS_FAULT_GIVE_UP` of `tests/faults/fullwait-client`, which makes the calls the
stuck-flush path makes. The product's two give-up paths (`report-stuck`, `report-span-lost`) were not provoked; neither
has a known current reproducer, and neither is excluded.

## Change (internals)

- `dcache_identity_abandon`: when nothing newer of the chunk is left, no lost byte was noted by this call and the chunk
  is no member of a dead unit, it drops the mount's unreported object name, the cached body, the read cache's images of
  the chunk, and marks the file's map to be pulled again. A stalled entry's own pending error ends with it; all three
  callers record the give-up's error first, so `EIO` stays (by reading; the stalled case is in unit stubs only, the
  mounted test's entry is given up by the hook and was never seen stalled).
- A fetch racing the drop could store an image with the bytes laid over it after the invalidation. A discard counter,
  read before the overlay in `chunk_get_worker` and re-read after the put, invalidates the key if it moved.
  `report_drop_chunk` (K201) had the same window and now moves the counter too.
- After the drop the file no longer counts as having unpublished data because of that entry, which the size logic of
  `read()` and `stat()` consults; the only evidence is the mounted test's size check after the give-up.
- Differences from the ruled wording: everything runs at the end of `dcache_identity_abandon` (no list handled after
  the report's snapshot lock, since the test hook also gives up inside `report_claim_sizes`; the report loop is not
  edited); "no lost byte" is this call's result, so a lost byte higher up in the file does not block the drop.
- `REPORT` claims: unchanged (by reading: a claim uses carried records' written ends only, and an abandoned entry
  reports nothing unpublished).
- K201's unit case `pinned-below` is flipped: it asserted that such an entry keeps its body.

## Evidence

Unit cases (Mac): `test_k201_ordered_size.py` (`pinned-below`, `below-dropped-beside-loss`, `below-dropped-stalled`,
`below-kept-dirty`, `-flying`, `-owned`, `-newer`, `below-raced-write`, `unit-below-stalled`, ordering in
`discard-short`),
`test_k38_stale_span_replay.py` (the no-body path), `test_k185_read.py` (a discard during the overlay or the store).
K201's harness under ThreadSanitizer: no report. `scripts/evidence/k217/mutants.py`: 13 broken builds, 15 runs, all
caught.

Mounted: `tests/test_k217_dropped_read.py`, three members on one host, the writing mount with the hook, rounds `before`
(chunk read before the failing `write()`), `after` (read after it, before `fsync()`) and `hole` (never-stored chunk
below the size).

Host: fcstor004 (24 CPUs, 250 GB, Linux, gcc 11.5.0, Python 3.9.25, libfuse from a private prefix), loopback TCP,
default chunk geometry, no feature flags. Builds: 11 compiler warnings each, none in `read.c` or `write.c`. First 12 hex
digits of SHA-256:

| Tree | `efs-fuse` | `efsd` (fault build) | `fullwait-client` |
|---|---|---|---|
| base `042fdb605` | `481ab53cf7d0` | `a3c0a3cfc86a` | `f27143175237` |
| `1bb3b5acc` | `715bc14f7d1a` | `7423e6160272` | `665a36311d1e` |

| Check | Tree | Result |
|---|---|---|
| the new test, each round alone | base | `before`, `after`, `hole` each fail at the first 4 KiB `read()` after `fsync()`: the given-up bytes |
| the new test | `1bb3b5acc` | 5 of 5 alone, 4.3 to 5.2 s; 24 of 24 as 3 rounds of 8 at once, 3.9 to 5.7 s |
| `k201_mounted` (also `dropped`), `k201_forced_unmount`, `k201_twoends`, `k176_full_store`, `k212_append_read` | `1bb3b5acc` | PASS |
| harnesses `k201_ordered_size`, `k38_stale_span_replay`, `k185_read`, `k38_report_bound`, `pub_units`, `k122_report_loop`, `k171_unit_gate` | `1bb3b5acc` | PASS |
| `k201_ordered_size`, `k38_stale_span_replay`, `k185_read` under ThreadSanitizer, and under AddressSanitizer with UndefinedBehaviorSanitizer | `1bb3b5acc` | PASS, no report |

Last run on `c434334b1` with the budget-row commit on top (same sources as `1bb3b5acc`; build id `3ca5ae088`, a commit no
longer on the branch since the commits were re-ordered: `f3f164fe9ad8` `de67a8200c86` `f7b3af6ad371` in the table's order), PASS: the new test once; `read_own_bytes`, `k185_read_truncate`, `k187`, `k195`,
`k188`; `two_mount` 72 of 72 twice; the harnesses `get_integrity`, `read_cache_reuse`, `fence_read`, `get_pool_budget`,
`rdcache_steal`, `fold_observation`, `append_prepared`, `client_memory`, `pressure_signals`, `pressure_admission`,
`write_privileges`, `create_retry_ack`, `k150_collector`, `k32_entry_count`, `meta_flush_batch`, `report_orphan`,
`report_span_base`, `k201_ordered_size`, `k38_stale_span_replay`, `k185_read`, `make_test_recipe`; all 31 cases of
`k114_read_sites` and `node_waiter_cut`. `k38_stale_span_replay` and `k185_read` repeated under both sanitizer sets
through a compiler wrapper whose use was counted: no report.

On the Mac, at `1bb3b5acc`'s sources, the 125 Python tests that name `write.c`, `read.c` or `client_internal.h` ran:
117 exit 0 (one prints `NOTRUN`); the other 8 fail the same way on `042fdb605` (no `libefs.a`, a Linux-only call, or required arguments).

Cache images, on a scratch copy of `1bb3b5acc` with prints ([driver](../../../scripts/evidence/k217/images.sh)):
`before` leaves a marked (published) image of the chunk before the failing `write()`; `after` leaves an unmarked one
holding the unflushed bytes. The test passed on that copy.

Logs, outside Git on the author's Mac: `~/efs-artifacts/k176-20261128/k217/` (`run1.tar.gz` sha256
`083c7b985cd44d34...`, `run2-3.tar.gz` `a9deabaac840ed7a...`, `run5.tar.gz` `aa8a9eaa231a77b5...`). The host tree is
removed.

## Reproduce

Linux host with FUSE; prerequisites and cleanup in each script's header:

```
bash scripts/evidence/k217/run.sh     # base and 6bb662d3f
bash scripts/evidence/k217/run2.sh    # 1bb3b5acc
bash scripts/evidence/k217/run3.sh    # with the budget row; its last two blocks ran as separate commands after it
bash scripts/evidence/k217/images.sh  # cache images
python3 scripts/evidence/k217/mutants.py
```

## Limits and remaining gates

One host, loopback TCP. Not run: the full gate, RDMA, multi-host, sanitized mounted clients, and the two product
give-up paths. The case with an earlier `PUT` in flight is not fixed. The mounted test has no `tests/budgets.tsv` row yet:
the row (10 s, 1 slot) raises the modeled gate from 1,720 to 1,721 of 1,750 s, under the 30 s that must stay free,
so it waits for room (same figures on a trial merge with devel `eadae2e3b`; nothing was run on a merged tree).
