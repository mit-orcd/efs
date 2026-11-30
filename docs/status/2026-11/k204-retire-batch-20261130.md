# K204: the finisher retires queued publications in one log entry a group (Nov 30)

Rows: [K204](../k/K204.md) (refused shrinks beside a writer); the cause is [the retire-lag page](k204-retire-lag-20261130.md).
Release gate: NOTRUN (the lead gates the landing). **Verdict: RESULT_VERDICT**

## In POSIX terms

Mount B's `ftruncate()` of a file mount A keeps writing and `fsync()`ing returns -1 `EBUSY` after about 8 s, size
unchanged. Each of A's committed `fsync()`s leaves a mark on the file until a `TXN_RETIRE` removes it, and a shrink is
refused while one stands. One background thread of the serving member removed them one log round at a time; when that
round is slower than the writer, the marks pile up for up to 18 s. Now the thread removes all that are queued in one
round per metadata group.

## Change (`adf184220`; `src/server/raft_host.c`)

* The finisher takes the retire-only items at the head of its queue (up to `EFS_MD_TXN_BATCH_MAX`, 96) and proposes one
  `TXN_BATCH` of `TXN_RETIRE` commands per coordinator group; a single one goes as a plain `TXN_RETIRE`. Whatever is
  queued when the thread comes free is the batch: no timer, no new thread, no bound changed.
* Every other queued item (a transaction still to be finished or aborted) is handled one at a time, in order, as before.
* A batch is resent after a leader change like a single retire; a second copy changes nothing.
* Outside the files this session owns, one clause each: `host_cmd_resendable` (a batch of retires is resendable) and the
  forwarded-batch fault hook in `server_raft_host_submit` (it skips retire batches).

## Log format

**A `TXN_BATCH` entry may now hold `TXN_RETIRE` commands** (`[88][83][n:2]`, then n times `[len:2 = 29]`
and the 29 bytes of one retire). A binary from
before this change answers such an entry `EFS_ERR_UNSUPPORTED` at apply, applies none of its commands, and halts the
group (W127). A cluster is formatted fresh.

Fail closed, tested two ways: `scripts/evidence/k204/old_binary_refuses.py` compiles an older `raft_host.c`'s own batch
apply and gives it a retire batch (on `19a84d035` and on devel `19229fbd3`: `UNSUPPORTED`, 0 commands applied; on this
tree's source it exits 1, the batch applies); `tests/test_apply_unsupported.py` shows the group halting on
`UNSUPPORTED`. Both on the Mac. No mixed-build cluster was run.

```bash
git show 19a84d035:src/server/raft_host.c > /tmp/old_raft_host.c
```

```bash
python3 scripts/evidence/k204/old_binary_refuses.py /tmp/old_raft_host.c
```

## The lead's five conditions

1. **Unit cases** (`tests/test_txn_batch_apply.py`, `test_fin_abort_handoff.py`, `test_host_read_deadline.py`,
   `test_submit_unknown_tag.py`, `test_k165_drop_faults.py`, `test_txn_decision_sweep.py`): a retire batch leaves the
   same keys as single retires; a mixed batch, a retire of 28 or 30 bytes and another group's shard are refused with
   nothing applied; the proposal gate admits it; it is resendable; the queue take across a wrapped ring and a 200-item
   backlog (96, 96, 8). **A refused retire** (no decision and no record of a retired one) answers `NOT_FOUND` and leaves nothing
   behind; the others of the entry still retire and drop their marks. The finisher sees one answer for the whole entry:
   forwarded, it counts all of them as failed; on its own leader, all as retired (counters only, nothing is resent).
   11 of 11 source mutants fail a harness (Mac, `adf184220`).
2. **Placed leadership, before and after:** below.
3. **Why a retire costs more when one member leads both groups:** RESULT_COND3
4. **A writer faster than the batch:** unchanged. The queue holds 1,024; a publication that finds it full is only
   counted (`fin_full`) and left to the recovery pass and the decision sweep.
5. **Resend and replay:** a forwarded batch whose leader changes is sent to the new leader (`host_cmd_resendable`); a
   second copy of an applied batch changes no key (unit case).

## Static review before the gate

A fresh agent read `19a84d035..` the branch (no build, no run). It found no wrong retire, permanent leak or apply
divergence. Findings, none changed in code:

| Finding | Disposition |
|---|---|
| One refused retire: a forwarded batch counts all of it in `dec_retire_fail`, a local one all in `dec_retired` | counters only; documented in `apply-visibility.md` |
| A batch refused or unanswered (`BUSY`, `NOT_PRIMARY`, timeout) leaves up to 96 decisions and marks to the sweep, which takes 32 a shard a pass (a single retire left one) | accepted, not measured on its own; the stress counts sweeper takes |
| Shutdown can wait for two proposals (one per group) where it waited for one | accepted |
| Finisher stack frame near the cap | gcc 11.5 `-fstack-usage`, `host_fin_thread`: 5,696 bytes, 6,832 with `EFS_FAULTS=1`, cap 8,192 |
| 96 retires in one apply (96 scans of the shard's stages and marks) | the round time below includes it |
| `scripts/evidence/k190/late_loss_hooks.py` and `scripts/evidence/pk/k152_instrument.py` patch a line this change removes | they reproduce on their pages' commits only |

## Tests

RESULT_TESTS

## Placed leadership: before and after

RESULT_STRESS

## Evidence

RESULT_EVIDENCE
