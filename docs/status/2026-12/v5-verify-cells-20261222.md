# V5: five VERIFY rows' cells on devel 3c0131a3c (Dec 22)

Purpose: run the existing cell of five 1.2 checklist rows on a private cluster, TCP and, where transport-sensitive, hardware RDMA. Verdict: all PASS against what each cell asserts; the remaining owed part of each row is named. Not a row closure.

## Which rows are plain cell runs

| Row | Close condition (Owed line) | Class |
|---|---|---|
| K12 | historical trigger unisolated; all four cell combinations already run (wave 1002 and netem arm) | needs more: trigger isolation |
| K15 | lost-reply mode on distinct hosts, cold-remount read, W52 A/B | needs more: cells not written |
| K20 | lane 2 capacity cell, 3 to 8 members, status/df equal the 3-of-N bound | needs more: no cell when classified; certified-BUSY arm added below |
| K42 | a shard held BUSY through the 20 s budget, exit code and reason | needs more: no cell |
| K48 | none beyond K075's lane reading (cell merged wave 1294, green wave 1296) | plain cell (run) |
| K109 | S2 method gate with clean unmounts during the stall at production caps, distinct hosts | needs more: S2 gate |
| K113 | 512 MiB snapshot window, distinct hosts, RDMA | plain cell (run; 512 MiB window not run) |
| K136 | retired-lane markers never collected (a different defect from the row's digest invariant) | digest cell plain (run); the marker defect needs a cell |
| K170 | locate the truncate ENOMEM site, ior-shape candidate run | needs more |
| K205 | same cell on a second host, with K205_STOP=2 | plain cell (run; second host not run) |
| K217 | a real stuck flush needs a persistent server STALE hook | gate tests plain (run); owed part needs a hook |
| K220 | non-root 0.942 of uid 0, real-root mount | needs more |
| K224 | sanitized client from a Linux clang build | needs more |
| K273 | counter at the append flush's room-wait deadline, then the load cell | needs more |
| K329 | forced sustained-delay cell, stat() EIO at or under 35 s, source of the excess named | needs more |
| K341 | decided by the K342 rerun with K367 and K369 | needs more |
| K367 | natural-election series on the fixed head | needs more |
| K369 | the K342 rerun with K367 | needs more |
| K393 | which deadline, how long the third member took | needs more (analysis) |
| K399 | mounted face has no hook yet | needs more |

Chosen five: K48, K113, K136, K205, K217 (existing cells only; no new cell was needed, so nothing is NOT_WIRED).

## Environment

fstor007 (x86_64, RHEL 9.7, mlx5_0), tree `git archive` of devel `3c0131a3c` at `/data1/efs/src/3c0131a3c-verify5`, built `make -j24 all tests/faults/efsd tests/faults/fullwait-client` and `make tests/live/k201_committed_read`; private libfuse 3.18.3. Three (K205 six-member) loopback members and mounts per cell, stores under `/data1/efs/runs/v5-*`. RDMA arms: `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0`, with the members' own transport lines in the logs ("rdma on mlx5_0 (TCP carries setup)"). Driver: `scripts/evidence/v5/run_cases.sh TREE RUNDIR tcp|rdma` (WANT="K113 K205" selects rows).

## Results

| Row | Cell | TCP | RDMA |
|---|---|---|---|
| K48 | tests/test_k075_k048_migrate_set.py | PASS 25 s | not run (not transport-sensitive) |
| K48 | tests/test_k48_readdir.py | PASS 5 s | not run |
| K113 | tests/test_k22_snapshot_import.py | PASS 104 s | PASS 108 s (832 files byte-exact through node 3) |
| K136 | tests/test_k136_replica_digest.py alone (240 s) | PASS | not run |
| K136 | same, four copies at once on one host | PASS 4 of 4 | not run |
| K205 | tests/test_k205_write_stopped.py, K205_STOP=3 (SIGSTOP) | PASS 8 s | PASS 9 s |
| K205 | same, K205_STOP=2 (a follower stopped) | PASS 9 s | PASS 10 s |
| K205 | same, K205_STOP=3, K205_SIG=term | PASS 6 s | PASS 5 s |
| K205 | tests/test_k205_prepare_stopped.py, test_k205_utimens_stopped.py | PASS 7, 8 s | PASS 10, 10 s |
| K217 | tests/test_k217_dropped_read.py, test_k217_shapes.py | PASS 5, 4 s | not run |
| K217 | tests/test_k201_mounted.py window tail | PASS 21 s | not run |

One harness gap, not a result: the first K217 `k201_window_tail` run exited 1 in 4 s with FileNotFoundError for `tests/live/k201_committed_read` (the binary is in TEST_SPECIAL_BINS and was not built by my `make`); built and rerun, PASS.

## Against each close condition

- K48: the cell is green on devel; the row's Owed ("none beyond K075's lane reading") holds. Nothing else owed from this run.
- K113: invariant held on TCP and hardware RDMA (follower finishes importing, 832 files read back whole). Owed and not run: the 512 MiB snapshot window and a member converging while the leader moves to newer images, on distinct hosts.
- K136: members identical at equal applied index after the load, alone and with four copies at once (devel `13d2c6714` differed in 4 of 5 at four copies). One round of four is not the 5-run series. The row's separate Owed (retired-lane markers never collected) has no cell here.
- K205: write() blocks until admitted and returns the full count, fsync 0, close 0, read-back exact, with the leader of both groups stopped (SIGSTOP, SIGTERM) or a follower stopped (K205_STOP=2), TCP and RDMA. Owed and not run: the same cell on a second host.
- K217: after a given-up write the writer's mount reads what the file holds in every shape, and the window and tail cases pass. Owed and not run: a real stuck flush (two STALE rounds on an uncommitted base) needs a persistent server STALE hook.

## Reproduction

`make -j24 all tests/faults/efsd tests/faults/fullwait-client tests/live/k201_committed_read`, then on a held host `scripts/evidence/v5/run_cases.sh <tree> /data1/efs/runs/<run> tcp` (and `rdma` with WANT="K113 K205"), in a screen. Raw logs stay on fstor007 under `/data1/efs/runs/v5-tcp`, `v5-tcp2`, `v5-rdma`, `v5-k136x4b`; summary.tsv in each lists rc and seconds.

## K42 owed cell (added)

`tests/test_k42_busy_budget.py` (NOT_WIRED): one shard's append cleanup held certified BUSY (`EFS_FAULT_APPEND_HOLD_FILE`, `cleanup <shard>`, no `src/` change) through the whole budget on three healthy members. fcstor005, devel `3c0131a3c`, TCP loopback, EFS_FAULTS members: PASS 5 of 5 (no run kept its work dir, which a failure does). Three logs survive (`run.log`, `run2.log`, `run3.log`): two earlier runs wrote into `run.log` and were overwritten by a quoting error in my launch line, and `done` holds a literal 0, not an exit status. Unmount exit 1, revoke `rc=-13 phase=cleanup shard=1 reason=append-open-by-other-session refused=1 unfinished=0`, `cleanup_ms` 20036 to 20040; a new mount reads both appends back and unmounts with `rc=0`. Run dir `/data1/07/v5-k42-busy`, mounts under `/tmp/efs/mounts/v5-k42-busy/`. About 45 s a run.

Not covered: only the certified refusal (the hook always answers `WAIT_OPEN`), so the end-of-budget reason (`session_revoke.c:115-118`, `:168-169`). An uncertified BUSY, which ends the step at once with the wait reason cleared (`:154`), is not exercised; the row's Dec 18 note calls its reachability unproven, and no existing hook produces it. The Owed line is not discharged for that arm.

## K205 on a second host

fcstor005, same tree, the five K205 cases PASS on TCP and on hardware RDMA (`mlx5_2`, member logs name it), 5 to 9 s each. Run dirs `/data1/07/v5-k205-tcp2` and `v5-k205-rdma`, mounts under `/tmp/efs/mounts/<run>`. An earlier TCP run (`v5-k205-tcp`, also 5 of 5) put its mount points under the store volume because `EFS_MOUNT_ROOT` was unset; it is not counted.
