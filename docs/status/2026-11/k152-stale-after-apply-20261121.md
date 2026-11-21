# K152: fsync EIO after two forwarded batches of one fsync are each answered STALE (X1, Nov 21)

**Verdict: route B, no product change. The EIO is the designed fail-closed result of an injected refusal that the product cannot produce; the data is not lost.**
Base: devel `5a0ecccca`. Tests: `tests/test_k152_double_stale.py` (new), `tests/test_pub_unit_forward_abort.py` (one fault per fsync).

## The question and the answer

Without `EFS_FAULT_FWD_TXN_STALE`, does the forwarding member answer STALE or BUSY to the client for a TXN_BATCH the leader applied with verdict OK?

- **STALE: no.** A forwarded entry's verdict is the leader's reply rc (`host_propose_impl`, `src/server/raft_host.c:5890`-`5910`, `host_remote_cmd`). The leader computes it from its own apply ring (`host_propose_wait_idx_impl`, `raft_host.c:6059`-`6093`). STALE comes only from the apply layer: a CAS, base or generation mismatch (`pub_stage.c:325`-`333`, `363`-`367`; `raft_host.c:26187` `p.inode_gen`, `26197` content epoch). The state it comes from repeats or moves the pulled view.
- **Intent conflicts answer BUSY, not STALE** (`src/meta/txn.c:511`, `554`; `src/meta/meta_apply/pub_stage.c:212`, `420`). BUSY resets `prev_sig` (`src/client/write.c:2734`).
- **A lost or slow reply is a transport error.** `host_rpc_submit` fails; `host_remote_cmd_impl` (`raft_host.c:5132`-`5190`) retries the same command on another peer, and a duplicate PREPARE of the same transaction id is idempotent (`pub_record_same`, `pub_stage.c:316`-`334`, the leader's hint is not stored). Past its deadline it returns the transport rc, not STALE.
- **A leader change** answers NOT_PRIMARY (a term miss in `host_arc_verdict`, `raft_host.c:5979`-`5983`, on the leader's `host_wait_verdict`), which the forwarder retries.
- **The leader's apply wait timing out is BUSY** (`host_wait_applied_mode`, `raft_host.c:5395`-`5445`, `return EFS_ERR_BUSY`) although the entry may apply OK later: a real "BUSY after apply". The client treats BUSY as a transport-class retry (`write.c:2728`-`2742`), resets the no-progress compare, and is bounded by attempt 7 and the 8 s budget. It never reaches the no-progress exit.
- **The hook is the only source of STALE-after-OK** (`raft_host.c:16315`-`16335`). A STALE that sends the same records against the same pulled view twice is the constant refusal `report_no_progress` exists for (K122 B-1, `tests/test_k38_report_bound.py`).

## Trace of the failure (node9900 wave 108 and fstor007, same shape)

Not two faults in one REPORT round: the flush stops after the first failed batch (`host_txn_batch_flush`, `raft_host.c:19699`), so one round fires one.

1. The REPORT runs on member 1 (it leads neither group): it forwards both groups' PREPARE batches.
2. Round 1: group A's leader applies its batch and answers STALE (hook). Member 1 aborts the unit (`host_pub_unit_abort`, `batch.submitted`); DECIDE ABORT and RETIRE apply. `report-stale: committed=0 retained=8` is true: nothing was published.
3. Round 2, 5 to 9 ms later: same retained records (ticket still ADMITTED, `stale_retry_owned`), same pulled view. Group B's leader answers STALE (its flag was still armed). Aborted again.
4. `report_no_progress`: same signature and view hash twice: exit, `report-sync-fail rc=-14`, fsync EIO. A third round would have succeeded: the flags were spent.
5. The mount republishes the retained records at once (a third `report count=8`, DECIDE COMMIT 1 ms later). The data is exact and every member holds it; only the first fsync reported an error.

Why 6 of 6 passed alone: a fault needs a TXN_BATCH on the forwarded group (two or more commands; one command goes out as a plain PREPARE, `host_txn_batch_close`, `raft_host.c:19630`). Both fire only when the REPORT's member leads neither group and both groups carry two or more commands. Passing runs had member 1 lead a group (its batch is local) so only one fault fired.

## Step 1: fail-closed, proven (`tests/test_k152_double_stale.py`)

Leaders are placed on members 2 and 3 (`place_leaders`), the file is chosen so both groups carry a TXN_BATCH, both flags are armed, one write and fsync. Asserted: EIO; the hook fired on both leaders; `report-no-progress` in the mount log; next fsync with no fault succeeds; both mounts read the exact bytes; every member holds no intent, no staged publication and exactly 8 chunk rows; key spaces equal; no `txn-recover ... -> ABORT`. It passes on devel (6 of 6 on fstor007) because devel is already fail-closed; it pins that behaviour.

## Step 2: `tests/test_pub_unit_forward_abort.py`

One member armed per fsync, alternating the groups: no double fire. The rounds that arm the first batch's group still exercise the F1 abort.

## Proposed K152 text

- Title: K152: two injected forwarded-batch STALE answers in one fsync end the REPORT loop with EIO (fail closed, data retained)
- Cause: The fault hook answers STALE for a batch the leader applied OK, twice in two rounds; no product path does (STALE is state-derived, lost replies and apply timeouts are NET/BUSY). The no-progress exit fires.
- Invariant: An fsync refused by two identical STALE rounds returns EIO, both units are aborted, the retained records publish at once, and no intent or stage is left.
- Owed: Nothing in product code. The mount's immediate republish after the EIO is kept. Live gate runs stay the coordinator's.

## Remaining

An fsync caller sees EIO for data that is durable a millisecond later (retained records republished). Not changed: the exit is K122's fail-closed design.
