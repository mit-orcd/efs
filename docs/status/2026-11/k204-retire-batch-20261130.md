# K204: the finisher retires queued publications in one log entry a group (Nov 30)

Rows: [K204](../k/K204.md) (refused shrinks beside a writer); the cause is [the retire-lag page](k204-retire-lag-20261130.md).
Release gate: NOTRUN (the lead gates the landing). **Verdict: FAIL on one point of
condition 2.** The clean-up lag is gone: with one member leading both groups `ftruncate()` `EBUSY` went from 39 calls in
10 runs to 0 in 10. In that layout the writer got [`fsync()` `EIO`](#fsync-eio-beside-the-shrinks) 23 times against 9,
and its `fsync()` p99 was 39 ms higher.

## In POSIX terms

Mount B's `ftruncate()` of a file mount A keeps writing and `fsync()`ing returns -1 `EBUSY` after about 8 s, size
unchanged. Each of A's committed `fsync()`s leaves a mark on the file until a `TXN_RETIRE` removes it, and a shrink is
refused while one stands. One background thread of the serving member removed them one log round at a time; when that
round is slower than the writer, the marks pile up for up to 18 s. Now the thread removes all that are queued in one
round per metadata group.

Not fixed, and more frequent per run in one layout: while mount B shrinks files, mount A's `fsync()` can return -1 `EIO`
within about a second ([below](#fsync-eio-beside-the-shrinks)); both trees do it.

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
2. **Placed leadership, before and after:** [below](#placed-leadership-before-and-after). Queue, mark age, shrinks and
   `ftruncate()` `EBUSY` as expected. "`fsync()` latency not worse": **not met** when one member leads both groups
   (p99, median of runs, 543 to 582 ms, with nine times as many shrinks running; the runs' ranges overlap), and
   `fsync()` `EIO` is more frequent there.
3. **Why a retire costs more when one member leads both groups: not determined.** Measured, a finisher round's p50 is
   16.2 to 17.4 ms in that layout, 6.3 to 7.3 ms split and 11.3 to 11.7 ms with every retire forwarded, the same before
   and after: batching does not make a round cheaper, it puts up to 26 retires into one. By the layout alone, member 1
   then leads every entry of both groups and serves every report and shrink, where the split layout gives member 2 half
   of the leading. No profile of CPU, log sync or locks was taken.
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

fcstor011, Nov 30 about 20:00 to 21:06 UTC; 3 members on loopback TCP, `--quota 1G`, 2 mounts, 16 files: mount A one
thread a file (`pwrite()` 1 MiB, `fsync()`), mount B one `ftruncate()` every 0.3 s, 4 KiB off one file's far end in turn;
150 s a run. Leadership of groups 0 and 2 placed before the mounts; no run changed leaders. 10, 10 and 3 pairs, all 46
runs and the probe exit 0. Ranges are over a cell's runs.

| Layout (leaders of groups 0, 2) | one (1,1) before | after | split (1,2) before | after | forwarded (2,1) before | after |
|---|---|---|---|---|---|---|
| runs | 10 | 10 | 10 | 10 | 3 | 3 |
| `ftruncate()` returned 0, all runs | 313 | 2,815 | 3,666 | 3,728 | 1,083 | 1,097 |
| `ftruncate()` `EBUSY`, calls (runs) | 39 (6) | 0 | 0 | 0 | 0 | 0 |
| **`fsync()` `EIO`, calls (runs)** | **9 (6)** | **23 (10)** | **1 (1)** | **0** | **0** | **0** |
| `fsync()` returned 0, all runs | 80,828 | 80,104 | 82,888 | 83,202 | 25,322 | 25,420 |
| `fsync()` ms p50 / p90 / p99, median of runs | 283 / 408 / 543 | 284 / 415 / 582 | 275 / 402 / 564 | 273 / 409 / 574 | 267 / 397 / 568 | 266 / 398 / 564 |
| `fsync()` longest ms | 734 to 2177 | 756 to 2796 | 974 to 3782 | 805 to 1209 | 1019 to 1117 | 939 to 1103 |
| decision sweeper takes | 153 | 0 | 0 | 0 | 0 | 0 |
| finisher round p50 ms | 16.2 to 17.4 | 16.2 to 17.0 | 6.3 to 7.0 | 6.6 to 7.3 | 11.3 to 11.7 | 11.4 to 11.7 |
| retires in a round, largest | 1 | 22 to 26 | 1 | 13 to 16 | 1 | 13 to 15 |
| finisher queue, largest | 229 to 486 | 22 to 26 | 12 to 16 | 13 to 16 | 14 to 16 | 13 to 15 |
| finisher queue at 140 s | 67 to 454 | 1 to 16 | 1 to 2 | 1 to 4 | 1 | 1 |
| longest wait in the queue, s | 4.33 to 9.66 | 0.39 to 1.00 | 0.19 to 0.29 | 0.16 to 0.26 | 0.28 to 0.31 | 0.19 to 0.25 |
| decided to retired p50 ms | 2473 to 6283 | 44 to 46 | 30 to 34 | 26 to 28 | 48 to 51 | 33 |
| decided to retired max ms | 4359 to 9700 | 434 to 1134 | 228 to 412 | 230 to 362 | 324 to 359 | 242 to 325 |
| finisher busy, % | 100 | 69 to 73 | 47 to 52 | 36 to 40 | 74 to 77 | 53 to 55 |

In every run: queue never full, nothing dropped, every decided publication retired. The telemetry queue dropped 3 to 79
log records a member a run.

Reproduction (trees `19a84d035` and `262db4c53`, each with `scripts/evidence/k208/stuck_resolve.py` from `d45aba60c`):
`python3 scripts/evidence/k204/trunc_hooks.py .` and `python3 scripts/evidence/k204/fin_hooks.py .` in each tree,
`make -j20 all tests/faults/efsd libefs.a`, then with a private libfuse in the environment (`PKG_CONFIG_PATH`,
`LD_LIBRARY_PATH`, `fusermount3`), trees as `RUNDIR/before` and `RUNDIR/after`:

```bash
sh scripts/evidence/k204/placed_stress.sh RUNDIR
```

The tables are `scripts/evidence/k204/fin_sum.py --runs <cell>` and `scripts/evidence/k204/eio_sum.py <cell>...` (the
script runs both into `RUNDIR/sum.txt`);
the shrink counts and latencies are each run log's first and third lines.

## `fsync()` `EIO` beside the shrinks

**In POSIX terms.** On a healthy cluster with no leader change, mount A's `fsync()` returns -1 `EIO` while mount B
shrinks files at the far end, cutting none of A's bytes; the calls the run logs list took 0.4 to 1.1 s. POSIX expects 0.
What the file holds afterwards was not read.

* One member leading both groups, `EIO` a run: before 2, 2, 1, 0, 2, 0, 1, 0, 1, 0; after 1, 2, 2, 3, 1, 5, 4, 2, 1, 2.
  That is 0.011% against 0.029% of the writer's calls, and 2.9 against 0.82 for each 100 shrinks that returned 0. No
  rule was fixed before the runs: an observation, not a tested difference.
* The count of shrinks alone does not explain it: the split layout has more of them and 1 and 0 `EIO`.

| All runs of a cell | one, before | one, after | split, before | split, after |
|---|---|---|---|---|
| publication reports refused at the unit (`rc=-13 phase=unit`) | 243 | 1,150 | 753 | 707 |
| the same per shrink that returned 0 | 0.78 | 0.41 | 0.21 | 0.19 |
| members' `(finisher abort)` lines | 105 | 455 | 142 | 151 |
| mount's `report-no-progress` lines | 10 | 23 | 1 | 0 |
| `fsync()` `EIO` | 9 | 23 | 1 | 0 |

* **The chain.** The mount logs of the failed calls end `report-no-progress rounds=2`, `report-sync-fail ... rc=-14`.
  In the one case read in the member logs (after, one, run 6, inode 20481) each of the two rounds is a report refused
  `rc=-13` at the unit, then, on the resend under the same publication id, `txn-commit ... decide rc=-7 (finisher
  abort)` and a reply `rc=-14` (matched by time: the abort line names no transaction). This is the chain the
  [K211 page](k211-append-beside-pwrite-20261130.md#the-two-failures-without-the-stuck-state) traced for another
  refusal: the resend loses to **its own** member's earlier abort. By reading, `host_pub_unit_commit`'s abort
  (`host_pub_unit_abort`) records `ABORT` under the content-derived id, so no resend of that id can commit; no other
  member's recovery is involved.
* **This change does not touch that path** (by reading): the unit's abort is proposed by the report itself, not through
  the finisher's queue, and the aborted verdict is kept after its retire. More shrinks get through, so more reports meet
  one. Why a member leading both groups turns more of them into `EIO` is not determined.
* Counted before on devel trees: the [shrink A/B page](k204-shrink-ebusy-ab-20261130.md) (22 and
  7 calls in 24 runs a tree) and [the K171 page](k171-close-flush-deadline-20261125.md).
  [K208](../k/K208.md)'s invariant (no `EIO` from `fsync()` on a healthy cluster) is what it breaks.

## Limits

* One host, loopback TCP, three members. RDMA, six or more members and separate hosts: NOTRUN.
* The stress trees are `19a84d035` and `262db4c53`, before this branch took `1fb17f6a8` (the size report's intent wait)
  and devel's waves 178 and 179. By reading neither touches the finisher's queue or the unit refusal; the errno counts
  on the head that lands were not measured.
* The members and mounts carried the trace hooks; the telemetry queue dropped 3 to 79 records a member a run.
* No rule was fixed before the runs. The stress tables count calls inside the affected runs: they are not independent
  trials.
* Not covered: one shrinking `ftruncate()` of 10 refused `EBUSY` after 8.0 s with one of six members stopped, the held
  request a `GETATTR` member 1 forwarded to the stopped member, so none of the three recorded causes (facts session, on
  devel `19229fbd3`; page `k106-k202-k205-halted-member-calls-20261130.md`, on devel, not in this branch).

## Evidence

RESULT_EVIDENCE
