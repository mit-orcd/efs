# A11-G: span eligibility on rewritten chunks, design (2026-12-08)

Follows the [A11-G baseline](a11g-baseline-20261208.md): a chunk gets eight spans once in its life, so compact spans
miss the 20% bound on rewritten chunks. The user put eligibility on rewritten chunks in scope (December 8). This is a
design with measurements. **No product source changed; nothing here is built or reviewed.**

## Recommendation

Three changes, in this order:

1. **E2, no base data read for a span.** Independent of the format, and the read it removes costs today too.
2. **E1, count live spans.** About 12 lines. Not before E2: alone it saves almost no device bytes (25.2 against 26.6
   per logical byte at 16 KiB, 98.4 against 106.1 at 4 KiB) and costs a third of the writes per second.
3. **Compact spans** (the two slices on the baseline page).

Gate before building 3: E1 plus E2, measured, within 5% of today's writes per second on the 64 MiB shapes. The
estimate below is borderline: 4% at 4 KiB and 8% at 16 KiB, both probably optimistic.

## E1: the bound counts live spans everywhere

| Place | Counts today |
| --- | --- |
| server apply, `src/meta/meta_apply/publish.c` (drops the oldest tombstone to make room) | live |
| client STALE classifier, `span_refused` in `src/client/write.c` | live |
| client choice, `span_of` in `src/client/write.c` | **every entry** |
| client table, `efs_export_add_chunk_delta` in `src/meta/metadata.c` | **every entry** |

Change the last two to match: `span_of` counts entries with `len != 0`; the table append drops the first tombstone
when the list is full. `scripts/evidence/a11g/whatif_live_spans.py` is that change.

### Stale retries after a tombstone is gone

The baseline page first called this the K13 / W88 hazard. That was too strong. Replay authority on the ticketed path,
the only data path, is the ticket and not the span list ([K13 record](../2026-10/k13-w86-ticket-default-20261023.md)):

- the host answers a PUBLISHED ticket with success before it reads the chunk row (`host_pub_pack`);
- the apply does the same, and applies only an ADMITTED ticket (`publish_ticketed`);
- `tests/test_put_ticket.c` `w88_replay` evicts the first span's tombstone and retries it: no reappearance. It passes
  with and without E1 (fstor007). The K13 cluster gate ran the same history through a host on October 23.

The server already evicts tombstones today. E1 makes it frequent. Places that still read a tombstone:

| Reader | After eviction |
| --- | --- |
| `host_pub_pack_inner`, `publish_inner` (`efs_meta_apply_chunk_holds`) | reached only with an ADMITTED ticket, which was never applied |
| `pub_stage.c`, RETIRED ticket | STALE instead of success. The owner retires a ticket only when it is done with it; argued, not tested |
| client reconcile after STALE (`write.c`, `done` from `ce.deltas`) | asks the ticket (`efs_client_put_published`, K225) when the record's base differs from the row's generation. If the two are equal it treats a stored span as refused. Whether that can happen after a fold and eviction is **open**: test it |

The append path with durable receipts (`server_raft_host_publication`) was not examined.

## E2: build a span without reading the chunk

A flush of a partial chunk reads the published base and overlays every live span before it chooses between a span and
a full image (`dcache_fetch_merge_base`). A span exposes only its own dirty range, so those bytes are not needed.

- Keep the row pull. Decide from the row (one range, fewer than eight live spans, no overlap, not a packed base past
  the threshold). If eligible, skip the data read; `base_gen` comes from the row.
- The cache entry then holds ranges, not a chunk image (`have_base` stays 0). Nothing may later treat it as one.
- Every path that turns the attempt into a full image (append to the table refused, STALE replay, fold) reads the
  bytes first. This is the W38 rule: a metadata-only observation never authorizes a fold.
- The rest of the uploaded object is padding until compact spans exist; readers copy only the span's range.

Not worked out: which readers of the retained body assume a whole image after a flush. That inventory is the first
task of an E2 build, and the main risk in it.

## Cost measurement

fstor007, 64 MiB file, 60 s, one trial each, source `7dc5270e1` with `scripts/evidence/a11g/probe.py` and
`scripts/evidence/a11g/cost.py`; "with E1" adds the what-if script. "Read" is the time in the base-and-spans read per
flush, without the row pull.

| Shape | Build | ms per write | Eligible | Read ms, mean (p50) | Span objects read per flush |
| --- | --- | --- | --- | --- | --- |
| 16 KiB | today | 4.60 | 31% | 1.19 (0.55) | 0.69 |
| 16 KiB | with E1 | 6.70 | 78% | 2.17 (2.08) | 1.73 |
| 4 KiB | today | 5.69 | 39% | 1.83 (0.67) | 1.37 |
| 4 KiB | with E1 | 8.73 | 88% | 3.18 (2.95) | 2.90 |

- The extra read time is 46% (16 KiB) and 44% (4 KiB) of the extra time per write. **The rest is not explained**; it
  was not profiled.
- Estimate for E1 plus E2, by arithmetic only (read time removed from eligible writes at the mean): 5.0 ms at 16 KiB
  (8% fewer writes per second than today) and 5.9 ms at 4 KiB (4% fewer). Folds still read, and they carry more spans
  than the mean, so eligible writes read less than the mean and the real saving is likely smaller than this. Compact
  spans would shrink what a fold reads. Neither is measured.

## Tests an E1 build needs

1. Red first: `tests/test_span_selection.py` with eight tombstones must choose a span. Its current "eight entries,
   no span" case is built from tombstones, so it fails with E1 and must use eight live spans. Of eight span-related
   unit tests and `test_put_ticket`, it is the only one that failed with E1.
2. A client table list full of tombstones accepts a span.
3. Lost REPORT reply, fold, tombstone eviction, retry: no second upload, exact bytes (the open row above).
4. One chunk rewritten more than sixteen times, cold read compared byte for byte. The what-if verified no contents.

## Reproduction

```bash
python3 scripts/evidence/a11g/probe.py TREE
```

```bash
python3 scripts/evidence/a11g/cost.py TREE
```

With `whatif_live_spans.py` applied to a second copy, build both (`make -j32 all efsd`), then for `rand16k` and
`rand4k`:

```bash
python3 TREE/scripts/evidence/a11g/drive.py TREE WORK rand16k 64 60 1
```

Result lines had SHA-256 `349f72e302b9`. `efs-fuse`: `da08b71305aa` (today), `eb5e25acc0d0` (with E1). Unit tests: on
an unprobed copy, `make -j32 all efsd tests/test_put_ticket`, run it and `tests/test_{fold_observation,span_selection,
put_window_callers,u1_owned_write,writer_fence_merge,get_integrity,k122_flush_direct,slot_flush_node_move}.py`, apply
the what-if, rebuild, run again.

## Not checked

RDMA, concurrent writers, a database, more than one trial for the cost, the full test suite with E1, and anything
about E2 beyond reading the code named above.
