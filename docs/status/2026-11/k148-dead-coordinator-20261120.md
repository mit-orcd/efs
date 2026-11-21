# K148: a REPORT retried after its coordinator was killed answers BUSY for 7 s

- Verdict: **PASS on fstor007** for the test, the mutant, `make test`, TSan, ASan and three settled `combined-2k` runs; not run: RDMA, the base-commit run (see Verification). K row owned by the coordinator; this page is the branch's evidence.
- Linked item: [K148](../k/K148.md), A11 availability bound (3 s per leader change), K110 gate.
- Source: branch `claude/w2-k148-dead-coordinator-7d7d0b`, cut from `merge-wave107` (`55df2f632`).

## Mechanism

`host_resolve_caught_up` ends in `efs_meta_retire_append_barriers`, a multi-shard transaction whose PREPAREs the coordinator batches and whose DECIDE follows. A SIGKILL between the two leaves intents on up to 33 shards. The retried REPORT on the new leader meets them (`efs_txn_prepare_excl` answers BUSY) and, until now, only `host_txn_recover_pass` could clear them, after `HOST_REC_AGE_NS` (5 s) of mark age plus record age. The finisher hand-off never runs for a killed process.

## Change

Direction taken: the BUSY path resolves the dead issuer's transaction itself, once, then retries.

- `fill_txid` ([`src/server/raft_host.c`](../../../src/server/raft_host.c)) now carries the issuing node in the txid (bit 63 set, bits 48 to 55 the Raft id; `_Static_assert(EFS_RAFT_MAX_PEERS <= 256)`). Publication txids are content hashes with bit 63 cleared, so they never name an issuer. No compatibility with old txids: a fresh cluster.
- `efs_raft_peer_progress` gained `lead_age` (ticks since this replica became leader; `src/raft/raft.c`).
- `host_resolve_caught_up`: when the retire answers BUSY or STALE, `host_recover_dead_issuers` scans the inode shard's pending records (up to `HOST_REC_MAX`, 32, recovered synchronously on the REPORT path). A record is recovered when it is node-issued, not a pin, at least one election timeout old (`HOST_ELECT_BASE` ticks, 500 ms) and its issuer is silent. `host_peer_silent` (computed once per issuer) says silent only when, in **every** group this node leads and the issuer votes in (at least one such group), this node has led for at least one election timeout and has heard no acknowledgement from the issuer for that long (never heard counts). Recovery is the same `host_txn_recover_one` the scan runs (DECIDE ABORT at the coordinator, RESOLVE on every participant). The retire is then retried once, whatever the outcome (the count is attempts).
- Nothing was raised or lowered: `HOST_REC_AGE_NS` is unchanged, no sleep was added, the scan stays as the fallback.
- Fault hook `EFS_FAULT_RETIRE_PARK` (EFS_FAULTS builds): parks a barrier retirement after its PREPAREs and before its DECIDE.

## Why no live coordinator's transaction is wrongly aborted

"Wrongly" means a transaction whose coordinator is alive ends aborted while the coordinator reports success, or a participant ends in a different state than the decision.

1. **The decision row is the single arbiter.** Recovery only proposes DECIDE ABORT at the coordinator shard. `efs_txn_decide_parts` is first-writer-wins: ABORT over ABORT is OK, ABORT over COMMIT is PROTO, and `host_txn_recover_one` then resolves every participant with COMMIT (the existing "coordinator got there first" branch). RESOLVE applies the one stored decision on every shard, so participants never diverge.
2. **A live coordinator cannot acknowledge a lost race.** `finish_execute` ends in `ops->decide(COMMIT)`; if an ABORT is already decided, that DECIDE returns PROTO, which `host_append_reserve_decide` and `finish_execute` return to the caller as an error without a COMMIT having applied. A REPORT is acknowledged only after `retire_barriers` returns OK.
3. **A late PREPARE after the abort is harmless.** It leaves an intent whose transaction is decided ABORT; the next recovery or the same assist resolves it. It cannot commit.
4. A node that has led for less than one election timeout has had no chance to hear its peers, so it never calls one silent (a live peer would otherwise look dead right after an election). An ack timestamp moves only on a successful AppendEntries reply, so a live peer that is backtracking, taking a snapshot or behind a full outbox in one group still acks in another: silence must hold in every led group the peer votes in (review B1; the first version called a peer silent if any group was quiet).
5. So the liveness guess (silent for one election timeout, transaction at least that old) decides only *when* recovery runs, never whether atomicity holds. A coordinator that was alive but paused longer than the guess loses its transaction (its fsync/REPORT fails and is retried by the client); that is the cost the old 5 s gate had at 5 s. It is a performance property, and it is narrower than before only in the other direction: the issuer must also be unresponsive to the group leader.

A self-issued transaction (issuer = this node) is never touched by the assist: its owner is this process, which has its own finisher.

## Test

[`tests/test_k148_dead_coordinator.py`](../../../tests/test_k148_dead_coordinator.py) (budget row 10 s): three fault-build daemons, one mount. Four writers append 8 records each to one O_APPEND file, fsync and close, so four lanes' barriers remain and no reservation is open. `EFS_FAULT_RETIRE_PARK` parks the next barrier retirement after its PREPAREs; a reopened descriptor writes one record and fsyncs, its REPORT parks, and the test SIGKILLs that coordinator and disarms. It asserts the fsync across the kill is within 3 s, no recovery-scan resolution at age 4 s or more, and the 33 records exact. A single writer or a writer that never closes never reaches the retire (one lane has no barrier; open reservations stop it): the first four shapes of the test did not park for that reason and, once, for a missing environment variable.

`tests/test_append_catchup_host.py` now also covers the retry (a BUSY retire retried once after a recovery, never otherwise).

## What a PROTO becomes

If the assist (or the scan) aborts the transaction of a coordinator that is in fact alive, its DECIDE COMMIT gets PROTO. Read from the code, not run: `host_append_reserve_decide` and `host_resolve_caught_up` return it; `rc_to_inode_status` has no PROTO case and answers `EFS_INODE_RPC_ERROR`; the client's `rpc_status_to_efs` maps that to `EFS_ERR_IO`. The REPORT retry loop in `src/client/write.c` (near 2726) retries only NET, NO_QUORUM, NOT_PRIMARY, BUSY and NOT_FOUND, so **IO breaks the loop: the client does not retry it** (an earlier draft of this page said it did; that was wrong). The W155 receipt resolution then runs (`efs_client_rpc_report_resolve`): the REPORT did not apply, so the verdict stands, and `efs_append_flush_report` (`src/client/efs_fuse/append.c`) returns the nonzero rc, which the fsync reports as EIO. The chunk records were committed before the retire step, so no data is lost, but the application sees EIO.

## Residuals

- A restarted member that is backtracking or taking a snapshot in all its groups for over 500 ms while it coordinates a retire is called silent: its live transaction is aborted and its fsync fails with EIO. No data is lost.
- A coordinator that votes in no group the retrying node leads is never called silent: the retry falls back to the 5 s scan, so K148 remains in larger clusters (more than three members) when the retry is served by a node that leads none of the issuer's groups.
- After a spurious EIO an O_APPEND application that rewrites the records may duplicate them.
- Under the every-group rule the new leader of the dead coordinator's group is young and does not count the issuer as quiet until about 500 ms after the election; the measurements below record whether the 3 s bound holds.

## Verification

fstor007 (load 1 to 5), source from `git archive`, `EFS_FUSE_PREFIX` a private directory over the host's libfuse 3.16.2. Raw logs: `~/efs-artifacts/k148-20261119/` (final runs in `rev2/`) on fstor007 with `SHA256SUMS` (hash `b82fd77305d1d9ee8a1fd9965fa606a7551451c6d6a573cb4c5752282d1c3f3f`), not committed; the trees were deleted with `edelete`. Final runs used the archive of `7dcdf3f8d`; the branch head differs from it only by removing a test file (`tests/test_k148_live_coordinator.py`), its Makefile and budget rows, and this page; the product code is identical.

| Check | Result |
| --- | --- |
| `make -j16 all`, `make -j16 efsd` | rc 0 |
| `make test` | rc 0 |
| `python3 tests/test_make_test_recipe.py`, `scripts/gen_settings.py --check` | rc 0 (earlier head; the Makefile and budgets changed only by this branch's rows) |
| `tests/sanitizer_check.sh tsan` | PASS, 70 run, 0 failed, 820 s |
| `tests/sanitizer_check.sh asan` | PASS, 84 run, 0 failed, 517 s |
| `tests/test_k148_peer_silent.py` | PASS; mutant OR (`quiet > 0`) killed, mutant without `led > 0` killed |
| `tests/test_k148_dead_coordinator.py`, 10 runs | 10 of 10 PASS; slowest fsync across the kill 0.75, 0.79, 0.88, 1.18, 1.22, 1.48, 1.72, 1.76, 1.88, 1.88 s (bound 3 s); 3.1 to 5.0 s per run |
| Same test, assist disabled (`if(1 \|\| ...)` in `host_resolve_caught_up`), 2 runs | killed 2 of 2: fsync 8.82 s and 7.78 s |
| Earlier code, leader-of-the-shard's-group check only | failed 2 of 12 runs (8.06 s, 9.57 s); superseded |
| `combined-2k` settled TCP, 3 runs at the final code (batch R command plus `--settle-before-fsync --post-fsync`) | 3 of 3 PASS (35 to 36 s), `report_within_latency_bound` true, `report_over_latency_bound` empty, integrity PASS; an earlier-head series was also 3 of 3 |

The every-group rule delays the verdict by up to one election timeout after the new leader is elected (its tenure must reach 500 ms); the 3 s bound still held in all ten runs.

Mac, worktree: `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py`, `make docs-check`: rc 0 (see the report).

## Review round (B1 and nits)

`tests/test_k148_peer_silent.py` (fast, real `host_peer_silent` against stubs) pins the predicate: silent in both led groups is silent; acking in either one is alive; never heard counts only after a full election timeout of tenure; a group not led, or one the peer does not vote in, shows nothing; no led group is no evidence. The mutant that restores the OR (`led > 0 && quiet > 0`) is killed (`Assertion failed: (!host_peer_silent(&h,0))`). `tests/test_k148_live_coordinator.py`: the coordinator is parked and not killed, a second client's REPORT meets its intents and retries BUSY (so the assist runs on every retry), the park is released after at least 4 retries, and both fsyncs must succeed with no `txn-recover` line in any daemon. It cannot cut one group's acks with this hook, which is why the partial-silence case is the unit test. Nits: `_Static_assert(EFS_RAFT_MAX_PEERS <= 256)` beside `fill_txid`; the assist's return value is documented as attempted, not succeeded (the caller retries once either way); the comment says it recovers up to 32 records synchronously on the REPORT path; the silence verdict is computed once per issuer.

## Not verified

- The base commit itself was not run: the "fails on the base" proof is the mutant with the assist disabled, which keeps the new hook and the txid layout but takes the base's code path (fsync 9.5 s, `txn-recover ... -> ABORT` by the scan).
- `combined-2k` failed about 1 run in 3 on the base only when a REPORT was in flight at the kill; three passing runs do not show that one was. The deterministic test is the proof.
- A retry served by a node that leads none of the issuer's groups sees no silence evidence and falls back to the 5 s scan (see Residuals).
- No cluster test shows a live coordinator surviving the assist (see the Review round): the predicate unit test and the arbiter argument carry that claim.
- A live but paused coordinator (longer than one election timeout) loses its transaction to the assist; its DECIDE COMMIT gets PROTO and its REPORT fails; the client does not retry it and the application's fsync gets EIO (read from the code, not run; see "What a PROTO becomes").
- RDMA, distinct hosts, `sigkill-8k`, other BUSY paths that meet a dead issuer's intents (namespace operations) are not covered.
- Txid minters were enumerated by grep (`fill_txid` and the publication content hash in `raft_host.c`); the simulator under `src/sim` was not read.
