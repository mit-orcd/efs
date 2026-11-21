# K148: a REPORT retried after its coordinator was killed answers BUSY for 7 s

- Verdict: **fix written; host verification NOTRUN so far** (see "Verification"). K row owned by the coordinator; this page is the branch's evidence.
- Linked item: [K148](../k/K148.md), A11 availability bound (3 s per leader change), K110 gate.
- Source: branch `claude/w2-k148-dead-coordinator-7d7d0b`, cut from `merge-wave107` (`55df2f632`).

## Mechanism

`host_resolve_caught_up` ends in `efs_meta_retire_append_barriers`, a multi-shard transaction whose PREPAREs the coordinator batches and whose DECIDE follows. A SIGKILL between the two leaves intents on up to 33 shards. The retried REPORT on the new leader meets them (`efs_txn_prepare_excl` answers BUSY) and, until now, only `host_txn_recover_pass` could clear them, after `HOST_REC_AGE_NS` (5 s) of mark age plus record age. The finisher hand-off never runs for a killed process.

## Change

Direction taken: the BUSY path resolves the dead issuer's transaction itself, once, then retries.

- `fill_txid` ([`src/server/raft_host.c`](../../../src/server/raft_host.c)) now carries the issuing node in the txid (bit 63 set, bits 48 to 55 the Raft id). Publication txids are content hashes; their bit 63 is cleared so they never name an issuer. No compatibility with old txids: a fresh cluster.
- `host_resolve_caught_up`: when the retire answers BUSY/STALE, `host_recover_dead_issuers` scans the inode shard's pending records and, for each node-issued, non-pin record that is at least one election timeout old (`HOST_ELECT_BASE` ticks, 500 ms) whose issuer is a voter this node, as leader of the shard's group, has heard no acknowledgement from for that long (never heard counts), runs the same `host_txn_recover_one` the scan runs (DECIDE ABORT at the coordinator, RESOLVE on every participant the record names). The retire is then retried once.
- Nothing was raised or lowered: `HOST_REC_AGE_NS` is unchanged, no sleep was added, the scan stays as the fallback.
- Fault hook `EFS_FAULT_RETIRE_PARK` (EFS_FAULTS builds): parks a barrier retirement after its PREPAREs and before its DECIDE.

## Why no live coordinator's transaction is wrongly aborted

"Wrongly" means a transaction whose coordinator is alive ends aborted while the coordinator reports success, or a participant ends in a different state than the decision.

1. **The decision row is the single arbiter.** Recovery only proposes DECIDE ABORT at the coordinator shard. `efs_txn_decide_parts` is first-writer-wins: ABORT over ABORT is OK, ABORT over COMMIT is PROTO, and `host_txn_recover_one` then resolves every participant with COMMIT (the existing "coordinator got there first" branch). RESOLVE applies the one stored decision on every shard, so participants never diverge.
2. **A live coordinator cannot acknowledge a lost race.** `finish_execute` ends in `ops->decide(COMMIT)`; if an ABORT is already decided, that DECIDE returns PROTO, which `host_append_reserve_decide` and `finish_execute` return to the caller as an error without a COMMIT having applied. A REPORT is acknowledged only after `retire_barriers` returns OK.
3. **A late PREPARE after the abort is harmless.** It leaves an intent whose transaction is decided ABORT; the next recovery or the same assist resolves it. It cannot commit.
4. So the liveness guess (silent for one election timeout, transaction at least that old) decides only *when* recovery runs, never whether atomicity holds. A coordinator that was alive but paused longer than the guess loses its transaction (its fsync/REPORT fails and is retried by the client); that is the cost the old 5 s gate had at 5 s. It is a performance property, and it is narrower than before only in the other direction: the issuer must also be unresponsive to the group leader.

A self-issued transaction (issuer = this node) is never touched by the assist: its owner is this process, which has its own finisher.

## Test

[`tests/test_k148_dead_coordinator.py`](../../../tests/test_k148_dead_coordinator.py): three fault-build daemons, one mount, one O_APPEND writer. `EFS_FAULT_RETIRE_PARK` parks the first barrier retirement between PREPARE and DECIDE; the test SIGKILLs that coordinator, disarms, and keeps writing. It asserts every write and fsync succeeds, the slowest fsync across the kill is within 3 s, no recovery-scan resolution at age 4 s or more, and the record set is exact.

## Verification

Filled in by the host runs below.
