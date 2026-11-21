# K148: a REPORT retried after its coordinator was killed answers BUSY for 7 s

- Verdict: **PASS on fstor007** for the test, the mutant, `make test`, TSan, ASan and three settled `combined-2k` runs; not run: RDMA, the base-commit run (see Verification). K row owned by the coordinator; this page is the branch's evidence.
- Linked item: [K148](../k/K148.md), A11 availability bound (3 s per leader change), K110 gate.
- Source: branch `claude/w2-k148-dead-coordinator-7d7d0b`, cut from `merge-wave107` (`55df2f632`); tested head `2ce9a667b` (the code is identical to the final head apart from this page).

## Mechanism

`host_resolve_caught_up` ends in `efs_meta_retire_append_barriers`, a multi-shard transaction whose PREPAREs the coordinator batches and whose DECIDE follows. A SIGKILL between the two leaves intents on up to 33 shards. The retried REPORT on the new leader meets them (`efs_txn_prepare_excl` answers BUSY) and, until now, only `host_txn_recover_pass` could clear them, after `HOST_REC_AGE_NS` (5 s) of mark age plus record age. The finisher hand-off never runs for a killed process.

## Change

Direction taken: the BUSY path resolves the dead issuer's transaction itself, once, then retries.

- `fill_txid` ([`src/server/raft_host.c`](../../../src/server/raft_host.c)) now carries the issuing node in the txid (bit 63 set, bits 48 to 55 the Raft id). Publication txids are content hashes; their bit 63 is cleared so they never name an issuer. No compatibility with old txids: a fresh cluster.
- `host_resolve_caught_up`: when the retire answers BUSY/STALE, `host_recover_dead_issuers` scans the inode shard's pending records and, for each node-issued, non-pin record that is at least one election timeout old (`HOST_ELECT_BASE` ticks, 500 ms) whose issuer is a voter this node, as leader of at least one of its groups for that long (`lead_age`, new in `efs_raft_peer_progress`), has heard no acknowledgement from for that long (never heard counts), runs the same `host_txn_recover_one` the scan runs (DECIDE ABORT at the coordinator, RESOLVE on every participant the record names). The retire is then retried once.
- Nothing was raised or lowered: `HOST_REC_AGE_NS` is unchanged, no sleep was added, the scan stays as the fallback.
- Fault hook `EFS_FAULT_RETIRE_PARK` (EFS_FAULTS builds): parks a barrier retirement after its PREPAREs and before its DECIDE.

## Why no live coordinator's transaction is wrongly aborted

"Wrongly" means a transaction whose coordinator is alive ends aborted while the coordinator reports success, or a participant ends in a different state than the decision.

1. **The decision row is the single arbiter.** Recovery only proposes DECIDE ABORT at the coordinator shard. `efs_txn_decide_parts` is first-writer-wins: ABORT over ABORT is OK, ABORT over COMMIT is PROTO, and `host_txn_recover_one` then resolves every participant with COMMIT (the existing "coordinator got there first" branch). RESOLVE applies the one stored decision on every shard, so participants never diverge.
2. **A live coordinator cannot acknowledge a lost race.** `finish_execute` ends in `ops->decide(COMMIT)`; if an ABORT is already decided, that DECIDE returns PROTO, which `host_append_reserve_decide` and `finish_execute` return to the caller as an error without a COMMIT having applied. A REPORT is acknowledged only after `retire_barriers` returns OK.
3. **A late PREPARE after the abort is harmless.** It leaves an intent whose transaction is decided ABORT; the next recovery or the same assist resolves it. It cannot commit.
4. A node that has led for less than one election timeout has had no chance to hear its peers, so it never calls one silent (a live peer would otherwise look dead right after an election).
5. So the liveness guess (silent for one election timeout, transaction at least that old) decides only *when* recovery runs, never whether atomicity holds. A coordinator that was alive but paused longer than the guess loses its transaction (its fsync/REPORT fails and is retried by the client); that is the cost the old 5 s gate had at 5 s. It is a performance property, and it is narrower than before only in the other direction: the issuer must also be unresponsive to the group leader.

A self-issued transaction (issuer = this node) is never touched by the assist: its owner is this process, which has its own finisher.

## Test

[`tests/test_k148_dead_coordinator.py`](../../../tests/test_k148_dead_coordinator.py) (budget row 10 s): three fault-build daemons, one mount. Four writers append 8 records each to one O_APPEND file, fsync and close, so four lanes' barriers remain and no reservation is open. `EFS_FAULT_RETIRE_PARK` parks the next barrier retirement after its PREPAREs; a reopened descriptor writes one record and fsyncs, its REPORT parks, and the test SIGKILLs that coordinator and disarms. It asserts the fsync across the kill is within 3 s, no recovery-scan resolution at age 4 s or more, and the 33 records exact. A single writer or a writer that never closes never reaches the retire (one lane has no barrier; open reservations stop it): the first four shapes of the test did not park for that reason and, once, for a missing environment variable.

`tests/test_append_catchup_host.py` now also covers the retry (a BUSY retire retried once after a recovery, never otherwise).

## Verification

fstor007 (load 1 to 5), source from `git archive`, `EFS_FUSE_PREFIX` a private directory over the host's libfuse 3.16.2. Raw logs: `~/efs-artifacts/k148-20261119/` on fstor007 with `SHA256SUMS` (hash `6f23fc83a3b66556c3a7027e15564212fa088cb58d7c3a6506f3ebfa75aa93e0`), not committed; the trees were deleted with `edelete`.

| Check | Result |
| --- | --- |
| `make -j16 all`, `make -j16 efsd` | rc 0 |
| `make test` | rc 0 |
| `python3 tests/test_make_test_recipe.py`, `scripts/gen_settings.py --check` | rc 0 |
| `tests/sanitizer_check.sh tsan` | PASS, 70 run, 0 failed, 823 s |
| `tests/sanitizer_check.sh asan` | PASS, 84 run, 0 failed, 527 s |
| K148 test, fix, 10 runs on the code before the `lead_age` change (any-led-group check) | 10 of 10 PASS, slowest fsync 0.67 to 1.88 s |
| K148 test, final code, 3 runs | 3 of 3 PASS, 0.65 / 0.68 / 0.82 s |
| Mutant: assist disabled (`if(1 \|\| ...)` in `host_resolve_caught_up`) | killed 2 of 2: fsync 9.51 s and 9.57 s (the base's behaviour, 7 to 10 s) |
| Earlier code, leader-of-the-shard's-group check only | failed 2 of 12 runs (8.06 s, 9.57 s): the retry was served by the leader of the other group; fixed by the any-led-group check and recorded here because the residual below remains |
| `combined-2k` settled TCP, 3 runs (batch R command plus `--settle-before-fsync --post-fsync`, 600 s cap) | 3 of 3 PASS (36 to 38 s each), `report_within_latency_bound` true, `report_over_latency_bound` empty, integrity PASS |

Mac, worktree: `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py`, `make docs-check` (see the report).

## Not verified

- The base commit itself was not run: the "fails on the base" proof is the mutant with the assist disabled, which keeps the new hook and the txid layout but takes the base's code path (fsync 9.5 s, `txn-recover ... -> ABORT` by the scan).
- `combined-2k` failed about 1 run in 3 on the base only when a REPORT was in flight at the kill; three passing runs do not show that one was. The deterministic test is the proof.
- A retry served by a node that leads neither group sees no silence evidence and falls back to the 5 s scan.
- A live but paused coordinator (longer than one election timeout) loses its transaction to the assist; its DECIDE COMMIT gets PROTO and the REPORT fails and is retried by the client. What the client reports to the application for that PROTO was not traced.
- RDMA, distinct hosts, `sigkill-8k`, other BUSY paths that meet a dead issuer's intents (namespace operations) are not covered.
- Txid minters were enumerated by grep (`fill_txid` and the publication content hash in `raft_host.c`); the simulator under `src/sim` was not read.
