# K638 · Avoid reading the same inode twice in one request

**Rank 5 · 40 to 200 production lines · No format change**

## Test first

Count reads by inode and by stage on an unchanged local directory. Exercise LOOKUP, a retained CREATE and a REPORT with several independent files. Print the parent reads during routing and name resolution, then the file reads during append checks and staging. The baseline fetches each twice in those stages. Require one fetch for eligible stable rows. Keep validation reads separate.

## Change

1. In `src/server/raft_host.c`, start with `host_lookup_once` at 21913–21951 and `host_create_ex` at 22699–22752. Use the captured parent with `efs_meta_apply_lookup_row_tx` in `src/meta/meta_apply/lookup.c:247-273` only when the read remains valid.
2. Record a nonzero inode revision before capture and check it again after the name read. Discard the result and restart on change. Keep the original path for coordinator-dependent reads, layout transitions and changes of group coverage.
3. Separately expose the inode already read by `efs_meta_apply_append_state` in `src/meta/meta_apply/append.c:1521-1526`. Reuse it from the admission check through staging only within the same attempt and revision. Otherwise reread. Keep every prepare-time check.

## What must stay true

Race a split, replacement, parent removal, truncate and append reservation against the saved observation. Preserve name absence, replay, forwarding, generation checks and publication ordering. Include `tests/test_k136_own_group.py` and `tests/test_lookup_replacement.py`.

## Check the gain

Measure reads per request, retries, CPU and p95 latency for each path independently. Keep only paths where the saved reads outweigh revision checks and replies remain identical.
