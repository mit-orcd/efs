# K634 · Reuse verified attributes during lookup

**Rank 2 · Under 40 production lines · No format change**

## Test first

Use the populated regular file from `tests/test_meta_apply.c:test_k269_stat_cache` in a server lookup fixture. Warm GETATTR, then resolve the same name twice on that member. Record the change in cache hits and reads of the child’s write lanes during attribute collection. Today LOOKUP adds no hits. Require a hit on each stable lookup and compare the entire answer against an uncached lookup. Exclude the parent and read-proof work from the lane count.

## Change

1. Keep name resolution and the child’s group and lane read proofs in `src/server/raft_host.c:21913-22011`.
2. At the final attribute call in `host_lookup_once`, use the cached entry point and revision provider already used by GETATTR at lines 21081–21084. Pass the same transaction context, revision and content epoch outputs.
3. Keep the eligibility rules in `src/meta/meta_apply/attr.c:86-121`. A miss still reads the lane sequences again to detect concurrent changes. A value that required a coordinator decision must stay out of the cache.

## What must stay true

Change size, mode and append state between calls. Also replace the name, remove its inode mid-lookup and change a pending transaction’s decision. Verify the current data, retry and forwarding outcomes. Update the extracted function stubs in `tests/test_lookup_replacement.py` and check `tests/test_k269_two_mounts.py`.

## Check the gain

Compare warm and cold path walks at low and high lane counts. Measure child lane reads, hit rate, p95 lookup time and cache mutex wait. Reject stale answers or regressions on frequently modified files.
