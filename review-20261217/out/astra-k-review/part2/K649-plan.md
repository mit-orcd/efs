# K649 · Remove a synchronous wait for a rebuildable query hint

**Rank 4 · Under 40 production lines · No format change**

## Test first

Extend `tests/test_kv_lsm.c:test_durable_query_hints` to identify sync calls by file during one publication, excluding segment and WAL writes. The baseline syncs the temporary manifest, the query hint and the directory. Require only the manifest and directory syncs. Make the hint file unwritable and verify that publication succeeds with a visible hint failure. Inject manifest and directory failures separately and require publication to report failure.

## Change

1. In `src/kv/kv_lsm.c:419-438`, separate the checkpoint’s checked write, flush, close and rename from its private fsync. Omit only the private sync on the manifest publication path. Keep startup behavior separate.
2. At lines 568–590, record optional hint errors in a bounded diagnostic. Keep the full list, checksum, checked manifest sync, atomic rename and checked directory sync in their present order.
3. On restart, retain the validation at lines 440–466. A missing, torn or mismatched hint must force a fresh lineage before catalogue reuse. Never accept matching revision numbers alone.

## What must stay true

Exercise clean reopen, WAL replay and interruptions on either side of each rename. Compare recovered rows and query results with a fresh catalogue. Preserve refusal on authoritative store errors. Include `tests/test_query_disk.c` and `tests/faults/test_kv_compact_crash.c`.

## Check the gain

Compare publication latency, writer stalls and sync counts for identical flush and compaction sequences. Include recovery time after losing the optional hint. Keep the change only if saved wait time justifies possible extra catalogue rebuilds.
