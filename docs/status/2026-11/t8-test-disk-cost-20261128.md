# T8: barrier-history and query-delta disk cost (2026-11-28)

Purpose: two tests over their time limit on a slow disk (task T8, [K110](../k/K110.md)).
Verdict: **barrier history: PASS** (under 10 s with margin on amd, 8 copies under a disk load, proof of the old test
restored). **Query delta: NOT MET and accepted** (coordinator, Nov 28): the test is correct and stays as on devel;
it is slow on a loaded disk (5.8 s median against 5 s on amd, 11,255 `fsync()` calls per run).
No product code, budget row, K row or candidate-plan line changed.

The first T8 version (commit `0043ea3ed`) met both targets partly by proving less. This page replaces its claims;
its measurements (efs3, a smaller fixture) are in that commit's copy of this page and in
`/Users/mike/efs-artifacts/agent-T8-20261128/` (`SHA256SUMS` sha256
`dd833d6673ea9683815b447357aabce7255212f123e3e66348c23b96f6bad978`; driver
[run_loaded.py](../../../scripts/evidence/t8/run_loaded.py)). They do not describe the tests below.

## What the two tests are

- `tests/test_k110_barrier_history.py`: three members, one mount. A file is written and covered by every member's
  durability barrier, two members are SIGKILLed and restarted in turn, and `fsync` must succeed with the bytes
  intact. Then a second file is written with one member down and the same is required after two more kills.
- `tests/test_query_delta.c` (`EFS_QUERY_DELTA_DIRS=1`): the on-disk query catalog, built incrementally, must equal
  a catalog built in RAM after changes on both sides of its documented bounds.

## Review points

| Point | Result |
|---|---|
| 1 teardown | `stop_all()` again: mount unmounted, members stopped in order. |
| 2 kills | Four SIGKILL restarts again (nodes 3, 2, 3, 2). |
| 3 `fsync` | Close, reopen, `fsync` again. |
| 4 barrier wait | At least 1.0 MiB acknowledged per member again; 3 MiB files; the 300 ms poll too. |
| 5 leader setup | `place_leaders()` of `tests/k33_daemons.py`. Coverage note below. |
| 6 shard spread | Query test identical to devel: names spread over the catalog shards, 6,000 files, every build. |
| 7 budget note | Not edited (existing rows are not edited). The 3 MiB part is right again; "two SIGKILL restarts" is wrong and was already wrong on devel: there are four. |
| 8 comment | The comment went with the restore. |
| 9 start-up race | `wait_voters` asks for status only once each member's current log has its `listening on` line, inside the same deadline and poll. `tests/test_k33_setup.py` has the case; it fails with devel's helper (`Cannot connect`). |

Kept from the first version, setup only: the cluster is formed as soon as both joiners registered (`raft-mkfs`)
instead of after the seed's quiet second, and node 1 leads both metadata groups before data is written.

**Coverage that moved.** Node 1 is never killed, so no restart here is a SIGKILL of a metadata leader during the
barrier-history case. The old test hit that only when an election happened to pick node 2 or 3. No other test found
covers it: `test_k35_fsync_degraded.py` step 7b stops a group-2 leader in an orderly way, and
`test_k43_coordinator_kill.py` SIGKILLs the group-0 leader during a write but relies on no restarted member's barrier
history.

## Measurement

Host amd: Ubuntu 26.04, Linux 7.0.0-43, gcc 15.2.0, 32 CPUs, NVMe ext4 (`$HOME`, `TMPDIR` there), TCP loopback,
default features (members use direct I/O, the query fixture's key-value store is `EFS_KV_LSM_NOSYNC`, the catalog
syncs). Load of our own: `fio` 3.41, 4 jobs of 4 KiB random writes with an `fsync` after each on the same file
system (about 1,680 synced writes/s per job, sync mean 0.58 ms, max 12.7 ms), plus **8 copies of the measured test
at once**, 3 repetitions (24 copies). "Solo": one copy, no load, 3 repetitions. Each sync call is logged by an
`LD_PRELOAD` shim ([fsynclog.c](../../../scripts/evidence/t8/fsynclog.c)) in the test and its daemons.

Source: tree built from `git archive 93782688f` (product sources are devel `3fb2b260d`'s); tests overlaid from
`ad1fa2058`. SHA-256: fault `efsd` `9abece80c70cde5f8c430d7823712d29af397e61a470dccb63a0713aa495026a`, `efs-fuse`
`c38d2afeacc61e602c04a74b69b5e6c5142beb24ce80664ba012496673fad3a6`, query binary
`bbf5ff01dc32a7ffdadda6fda69e3178ab58b44bc19ebb0264d24b79cffded82`. "devel" below is the test as at `3fb2b260d`.

Wall seconds (min / median / max):

| Test | Loaded, 8 at once | Solo |
|---|---|---|
| Barrier history, devel | 7.42 / 8.65 / 11.84 | 7.30 / 7.53 / 8.55 |
| Barrier history, this branch | **6.26 / 6.47 / 7.75** | 6.60 / 6.84 / 6.89 |
| Query delta, devel = this branch | **5.13 / 5.79 / 6.05** | 1.63 / 1.63 / 1.77 |
| Query delta, syncs skipped (cost split only) | 0.84 / 0.94 / 1.05 | 0.55 / 0.55 / 0.55 |

An earlier loaded series the same day gave 5.20 / 5.43 / 5.69 for the query test and 6.17 / 6.31 / 7.44 for the
barrier-history test (then with a 20 ms barrier poll, which saved nothing and was put back).

Barrier history, loaded, median seconds per phase and sync calls (this branch):

| Phase | devel s | branch s | `fsync` | `fdatasync` |
|---|---:|---:|---:|---:|
| Start and formation | 2.66 | 1.56 | 122 | 20 |
| Leader transfer | | 1.02 | 14 | 31 |
| Mount | 0.35 | 0.10 | 0 | 6 |
| Write W, barrier | 1.05 | 0.69 | 0 | 460 |
| Restarts for W, `fsync` check | 1.14 | 0.23 | 107 | 59 |
| Write X, restart, barrier, restart | 1.15 | 0.87 | 151 | 395 |
| Teardown | 2.06 | 2.06 | 59 | 116 |

Time inside sync calls is about 0.9 s in total, summed over processes; the rest is formation, recovery waits and the orderly teardown.

Two costs are the same loaded and solo, so they are not disk time (one timed solo run on amd, head `8e940bcea`).
Teardown: mount close 0.2 s, then the members are stopped one after another, 0.2, 0.6 and 1.0 s from `SIGTERM` to
exit, the last with both peers gone. Leader transfer: `leader_placement()` waits for the placement that
`efs-mgmt status` reports to be complete and polls every 0.5 s; two such polls make the 1.0 s, the transfer command
itself takes milliseconds. Neither shared helper was changed.

Query delta, loaded, median per phase:

| Phase | s | `fsync` | s inside `fsync` (summed over threads) | s with syncs skipped |
|---|---:|---:|---:|---:|
| Fixture, initial catalog, file rounds, insert/delete, subtree | 0.29 | 73 | 0.05 | 0.23 |
| 1,025 directories added, one build | 1.31 | 2,801 | 1.71 | 0.13 |
| Three directory rounds | 4.04 | 8,381 | 5.33 | 0.51 |

The 64-parent, four-lane run of the same binary
(`EFS_QUERY_DELTA_PARENTS=64 EFS_QUERY_DELTA_LANES=1 EFS_QUERY_DELTA_MULTI_LANES=1`, 5 s row) is devel's again as
well: 11.3 s in one solo run on amd (head `ac87e1052`), over its row. It was not measured per phase or under load.

## Why the query test stays slow

A catalog build writes one new view directory. For each catalog shard that changed (there are 4,096) it writes up
to five private files and calls `fsync()` on each, then `fsync()` on the manifest and on the view directory
(`src/meta/query_disk.c`; unchanged shards reuse the previous files). POSIX is met; it is the cost of that design.
The directory phases make 11,182 of the test's 11,255 calls, and the count follows from the shard spread the test
must keep. Seeding the directories before the first catalog would save one build (2,801 calls, about 1.3 s) but
drops the incremental build in which 1,025 directories appear, and would still leave no margin.

**Ruling (coordinator, Nov 28 2026):** the time is accepted. The test's `fsync` is not made to return without
syncing (the skipped-sync row above is a cost split only: such a test would stop failing on a real `fsync` error).
The cost of the catalog build is a product question, not a test fix.

## Limits

amd's disk syncs in well under a millisecond even under this load. The times do not carry over to a slow disk
(efs3, fstor007, where the failures were seen); the call counts do. Not measured there, not run under the
sanitizers.

## Reproduce

On a Linux host with FUSE and fio, in a checkout of this branch:

```sh
make -j16 all tests/test_query_delta tests/faults/efsd
git show 3fb2b260d:tests/test_k110_barrier_history.py > /tmp/k110_devel.py
git show 3fb2b260d:tests/test_query_delta.c > /tmp/query_devel.c
python3 scripts/evidence/t8/measure.py --out "$HOME/t8-loaded" \
  k110-orig:k110:/tmp/k110_devel.py k110-final:k110:tests/test_k110_barrier_history.py \
  query-orig:query:/tmp/query_devel.c query-orig-nosync:query:/tmp/query_devel.c:skip
```

Solo: the same with `--copies 1 --load 0`. In a tree without Git, copy the two devel files in first. Remove the
output directory afterwards. Captures: `/Users/mike/efs-artifacts/test-followups-20261128/t8/` (`SHA256SUMS` in the
parent folder).
