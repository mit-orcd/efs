# K205 path a and K204: one member stopped, forwarded commands and leftover transaction records (2026-11-29)

Rows: [K205](../k/K205.md), [K204](../k/K204.md). Diagnosis (below), then the fixes F1 (K205 path a, four commands) and F2 (K204, retained publication pins), sections "F1" and "F2".

## Verdicts

| Question | Verdict |
|---|---|
| K205 path a over TCP (intel1) | Forward wait reproduced in 6 of 12 runs; **0 of 12** runs gave `write()`/`fsync()`/`close()` an errno or short count (longest `write()` 30.7 s). |
| K205 over RDMA (fcstor006) | **10 of 12 FAIL** (`write()` `EAGAIN` or short count after about 30 s). 9 carry the client's lost PUT-ticket exchange to the stopped member (path b, session K171). **1 (`stall-3-2-3-3`) is path a alone.** 2 PASS. |
| "A member forwarding a mutation waits 30 s and does not pick again after the election" | **Confirmed.** |
| K204 forced | **FAIL**: `ftruncate()` (shrink) returned `EBUSY` after 8.0 s, **9 calls in 130 runs with a leader stopped** (9379 calls); **0 in 40 runs with a graceful leader transfer** (1765 calls). |
| K204 = the K205 forward? | **1 of 9 yes; the other 8 are refusals on leftover transaction records** (below). |
| F1 (cut and send again; DECIDE, RESOLVE, DROP, TXN_RETIRE) forced over TCP | **PASS**: the `ftruncate()` case of M3 below failed 5 of 5 before (`EBUSY` at 8.00 s) and passed 20 of 20 after (0.58 to 1.00 s). |
| F1 forced over RDMA (fcstor006) | **PASS** for `ftruncate()`: 0 of 3 before (`EBUSY` at 8.01 s), 10 of 10 after (0.52 to 0.85 s). |
| F1 and `write()` over RDMA (K205 matrix) | **NOTRUN** for path a alone: no run with F1 was free of path b; 12 of 12 FAIL with F1 (10 of 12 without). Forward waits of 30 s on the four commands: 3 runs before, 0 after. |
| F2 (a shrink finishes a decided publication) forced over TCP | **PASS** for the wait: `ftruncate()` + `fsync()` 6.0 to 6.7 s without, 0.04 to 0.05 s with (20 of 20). No `EBUSY` was reproduced in this forced case. |
| F1 in the TCP K205 matrix | **Not shown**: no `forward-cut` line in 12 runs, and the same merged tree without it already had 0 of 12 runs with a 30 s wait for the four commands. |

All 24 K205 runs: every `fsync()` and `close()` returned 0, and the sampled read-back on a fresh mount had the accepted size and 0 wrong MiB.

## What the application sees

* `write()`, 1 MiB, one member of three stopped: -1 `EAGAIN`, or 1,048,528 of 1,048,576 bytes, after about 30 s. A healthy quorum should accept the full count; the descriptor is not `O_NONBLOCK`.
* `ftruncate(fd, 4096)` on a 2 MiB file, one member stopped 10 s: -1 `EBUSY` after 8.0 s. POSIX has no `EBUSY` for `ftruncate()`, expects success once a quorum serves, and expects a failed call to leave the file unchanged. In **4 of the 9** a fresh mount then read 4096 bytes: the call failed and the file was cut. One of the four is M3 (cut before the reply). The other three are calls whose first attempt sat on the stopped member (runs 5, 14 second, 50): the resumed member finished the request **after** `EBUSY` was returned. In the fourth call of that shape (run 13 second) the application's next `pwrite()`/`fsync()` had completed first and the late request was refused (`truncate-end rc=-14`), so no case showed a late cut over newer data; the refusal rests on the handler comparing the caller's observed state (by reading).

## Every K205 run

Run = `<leader group 0>-<leader group 2>-<stopped member>-<round>`. A cell is the one `write()` that did not return the full 1 MiB (errno or bytes, duration), else "full" and the longest call. `close()` returned 0 at once in every run.

| Transport, run | file f `write()` | file g `write()` | `fsync()` f / g, all 0 |
|---|---|---|---|
| TCP 1-3-3-1 | full, longest 7.56 s | full, longest 7.7 s | 0.13 / 0.16 s |
| TCP 1-3-3-2 | full, longest 29.95 s | full, longest 8.25 s | 0.17 / 0.2 s |
| TCP 1-3-3-3 | full, longest 7.55 s | full, longest 7.67 s | 0.25 / 0.23 s |
| TCP 2-3-3-1 | full, longest 7.37 s | full, longest 7.38 s | 0.21 / 0.12 s |
| TCP 2-3-3-2 | full, longest 7.45 s | full, longest 7.64 s | 1.25 / 0.03 s |
| TCP 2-3-3-3 | full, longest 29.95 s | full, longest 8.08 s | 0.1 / 0.14 s |
| TCP 3-1-3-1 | full, longest 30.7 s | full, longest 7.91 s | 0.02 / 0.03 s |
| TCP 3-1-3-2 | full, longest 6.29 s | full, longest 6.32 s | 0.09 / 0.12 s |
| TCP 3-1-3-3 | full, longest 7.58 s | full, longest 7.74 s | 0.19 / 0.13 s |
| TCP 3-2-3-1 | full, longest 7.08 s | full, longest 7.52 s | 0.19 / 0.16 s |
| TCP 3-2-3-2 | full, longest 29.95 s | full, longest 7.58 s | 0.21 / 0.16 s |
| TCP 3-2-3-3 | full, longest 7.21 s | full, longest 7.08 s | 0.13 / 0.3 s |
| RDMA 1-3-3-1 | EAGAIN, 30.3 s | EAGAIN, 30.3 s | 0.07 / 0.06 s |
| RDMA 1-3-3-2 | EAGAIN, 30.17 s | full, longest 30.23 s | 0.07 / 0.05 s |
| RDMA 1-3-3-3 | EAGAIN, 30.5 s | EAGAIN, 30.48 s | 0.07 / 0.11 s |
| RDMA 2-3-3-1 | 1048528 B, 30.16 s | EAGAIN, 30.03 s | 0.07 / 0.06 s |
| RDMA 2-3-3-2 | full, longest 7.03 s | full, longest 3.91 s | 0.14 / 0.1 s |
| RDMA 2-3-3-3 | 1048528 B, 30.17 s | 1048528 B, 30.21 s | 0.52 / 0.06 s |
| RDMA 3-1-3-1 | full, longest 23.53 s | 1048528 B, 30.53 s | 0.12 / 0.07 s |
| RDMA 3-1-3-2 | 1048528 B, 30.37 s | 1048528 B, 30.32 s | 0.07 / 0.07 s |
| RDMA 3-1-3-3 | EAGAIN, 30.04 s | 1048528 B, 30.19 s | 0.05 / 0.07 s |
| RDMA 3-2-3-1 | full, longest 9.11 s | full, longest 8.54 s | 0.09 / 0.13 s |
| RDMA 3-2-3-2 | EAGAIN, 30.17 s | full, longest 30.22 s | 0.11 / 0.05 s |
| RDMA 3-2-3-3 | EAGAIN, 30.05 s | 1048528 B, 31.04 s | 0.04 / 0.03 s |

## K205 path a

`host_remote_cmd_impl` (`src/server/raft_host.c:5377`) waits `EFS_IO_TIMEOUT_MS` (30 s) for a mutation's reply (`:5417-5419`). Its routing deadline (400 ms, `:5390`) is taken before the receive, so a failed 30 s exchange returns the error (`:5420-5421`) and is never sent again. Nothing ends the exchange when the group elects another leader.

Waits logged by members that were running, all by member 1 to the stopped member (lines a stopped member logs about its own forwards measure its freeze and are ignored):

| Run | Command, group | Wait | New leader at the end of the wait | Effect |
|---|---|---|---|---|
| TCP `stall-1-3-3-2` | 88 TXN_BATCH, 2 | 30495 ms | member 2 | REPORT outcome unknown, `write()` 29.95 s |
| TCP `stall-2-3-3-3` | 88, 2 | 30311 ms | **member 1, the forwarder** | same, 29.95 s |
| TCP `stall-3-1-3-1` | 88, 0 | 30197 ms | member 2 | same, 30.7 s |
| TCP `stall-3-2-3-2` | 6 DECIDE, 0 | 30100 ms | **member 1, the forwarder** | same, 29.95 s |
| TCP `stall-3-1-3-3`, `stall-3-2-3-1` | 83 TXN_RETIRE, 0 | 30.2 to 30.4 s | member 1, member 2 | background |
| RDMA `stall-3-2-3-3` | 88 sub 7 (batched RESOLVE), 0 | 30001 ms | member 2 | mount `report-sync-fail rc=-13`; `write()` `EAGAIN` 30.05 s and a short count 31.04 s |

The TCP matrix ran before the batch sub-command was printed. Why TCP shows no errno (reading and logs, partly inference): the forward still waits the full 30 s, but the mount's reply-wait cut ends its own exchanges with the stopped member within seconds, which RDMA does not have (path b). Three TCP calls ended at 29.95 s, under the 30 s bound by 50 ms.

`host_inode_rpc_peer` forwards wait 30 s the same way by reading; the one seen on a running member was RPC 177 (`EFS_MSG_PUT_ORPHAN_DELETE`, garbage collection).

## K204: three causes

Counts per series (stop = SIGSTOP of the named group's leader for 10 s):

| Series | Runs | `ftruncate()` calls | `EBUSY` |
|---|---|---|---|
| group 0 transfer / group 2 transfer | 20 + 20 | 868 + 897 | 0 + 0 |
| group 0 stop, first | 20 | 1374 | 7 (runs 5, 12, 13, 14) |
| group 2 stop | 20 | 845 | 1 (run 10) |
| group 0 stop, traced | 20 | 1639 | 0 (longest 7.72 s) |
| group 0 stop, traced | 70 | 5521 | 1 (run 50) |

| Cause | `EBUSY` calls | Which |
|---|---|---|
| M1 undecided truncate pins | 2 | run 50 (traced), run 5 (inferred: same shape, no trace) |
| M2 retained publication pin | 4 | runs 12, 13 first and third, 14 first: `attempts=7`, every answer `BUSY` (inferred) |
| M1 or M2, not separable | 2 | runs 13 second and 14 second: first attempt on the stopped member while the M2 pin stood |
| M3 the K205 forward | 1 | group 2 stop run 10 (log) |

**M1, undecided pins of the stopped member's truncate.** Member 1 stops while its truncate holds pins (a transaction with 9 parts, no decision). The mount waits 6 s for member 1, retries on member 2, and member 2's pin PREPARE is refused 16 times per attempt (the loop at `src/server/raft_host.c:24774-24791`; traced `pin=16`, pending record `decision=0`, age 7.0 s). The mount gives up at 8.0 s (`src/client/inode_rpc.c:1470`). Recovery aborts the transaction at age 9.9 s: `HOST_REC_AGE_NS` is 5 s (`raft_host.c:10653`, tested at `:10901`) and a shard with something found is looked at again one age period later (`:10929`). 2.1 s after the failed call the resumed member 1 logs `truncate-end rc=0`: its request ran on and cut the file.

**M2, the retained pin of a committed publication.** A publication (`fsync()`) is decided COMMIT and its coordinator stops before TXN_RETIRE. `truncate_lazy_inner` refuses every shrink with `BUSY` while such a pin exists (`efs_meta_pub_pinned`, `src/meta/meta_apply/append.c:384`). Traced as stalls, not as an `EBUSY`: `propose=16` with a pending record `pin_only=1 decision=1` on the inode's shard (calls of 4.4 and 2.3 s). The recovery pass skips that record (`raft_host.c:10907`) and leaves it to the decision sweep, which reads 256 decision keys, deleted ones included, per pass (`efs_txn_scan_decisions`, `src/meta/txn.c:1613`) and passes again no sooner than 5 s. In a traced series, pages logged `visited=0 live=0 complete=0` preceded a sweep at age 23.9 s; the first series, which logged no pages, has a sweep at age 60.4 s. In the first series runs 12 to 14 are one episode on one cluster: `EBUSY` six times over about 50 s, also while all members were running, forwarded TRUNCATE entries answered `BUSY` in milliseconds, and the first success right after the 60.4 s sweep. That series recorded no pending records, so the attribution is **inferred**.

Limits of M2: each K204 series reuses one cluster and moves a leader about every 12 s, the pages show different members sweeping the same shard and starting from the beginning again, so 23.9 s and 60.4 s are ages **under that churn**, and "9 in 130" is a count, not a rate.

**M3, the K205 forward (group 2 stop, run 10).** Member 1, running, applied the truncate, then forwarded the batched RESOLVE of its pins (`raft_host.c:24840-24841`) to group 2's stopped leader and waited 10013 ms (`:5417`), until that member resumed (reply `NOT_PRIMARY`, not sent again). `truncate-end rc=0 ms=10022`; the mount's single attempt ran out at 8.0 s (`attempts=1 last_status=255`): `EBUSY`, file already 4096 bytes.

In the windows examined (runs 50 and 12 to 14) no running member waited 1 s or more on a forward, so a forward cut does not fix M1 or M2.

The original K204 sighting (intel2) is **not attributed**: its mount log shows `EBUSY` after the 8 s bound (`retry-stop type=63 attempts=6 last_status=5 elapsed_ms=7997`, not "about 1 s"), group 2 changed leader 0.5 s before the call, and nothing records pending transactions. Its shape (`attempts` near 7, last answer `BUSY`) is that of the M2 rows, which is a resemblance only (inferred).

## K204: what refuses a late shrink once newer bytes exist

**A rule in the code, not timing.** Every publication changes the state a shrink compares, and the compare is made twice:

| Where | Rule |
|---|---|
| Every publication | bumps its lane's `seq` (`chunk.c:476`, `publish.c:492`, `pack.c:182`); the first write to a lane sets `active_lanes` in the inode row (`lanes.c:44`, `:617`) |
| Handler, before it proposes | `efs_meta_apply_truncate_precond` (`append.c:344`): the caller's observed revision (1 + sum of lane `seq`, `attr.c:208`), epoch and size must equal the current ones, else `EFS_ERR_STALE` |
| Apply of the entry | `efs_meta_pin_compare` (`pins.c:104`, `:150`; called at `append.c:403`): inode row digest and the own-group lanes' `seq` must equal the handler's capture; lanes of the other group are pinned by the entry's transaction |

**Forced, 24 of 24 PASS** (`scripts/evidence/k205/late_shrink.py`, intel1, TCP, three members, source of `4d05c4d6e` plus `trace_forward.py`). Per run: `ftruncate(fd, 4096)` held in one handler (before its first read, after the capture, or before the proposal; 8 runs each), that member `SIGSTOP`ped, the others refusing the shrink; `ftruncate()` returned -1 `EBUSY` at 8.0 s in 24 of 24; the same descriptor then `pwrite()` past byte 4096 (inside the old size, or a new chunk at 5 MiB; 2 MiB and 8 KiB files) and `fsync()` returned 0 in 24 of 24 (7.5 to 12.0 s); `SIGCONT` and the held request released and ended 24 of 24: `EFS_ERR_STALE` 22 (11 at the precondition without a proposal, 11 after one proposal), `EFS_ERR_NOT_PRIMARY` 2 (the proposal failed). A new mount read the exact old bytes with the newer ones on top: **0 wrong bytes, 0 runs with a lost byte.** Raw log: `item2/late-full.log`, sha256 `5ebcf212a1925d9a9fdd19b1820fcc8ef047bb6db65591c508d1d60fec80c6cd`.

Not covered: `pwrite()` without `fsync()` before the late request applies; a late shrink that applies before any newer byte exists (the 3 of 9 above: the call fails and the file is cut); RDMA.

```
python3 scripts/evidence/k205/trace_forward.py <tree>
make -C <tree> all tests/faults/efsd
EFS_K205_PORTS=18700-18799 TMPDIR=<dir> python3 <tree>/scripts/evidence/k205/late_shrink.py <tree> 24
```

## K204 F2: nothing needs the retention pin between DECIDE and RETIRE (by reading)

The only reader of the pin is `efs_meta_pub_pinned`, at the shrink (`append.c:384`), the content fence (`lanes.c:112`, `:227`) and the epoch fence (`attr.c:324`): they keep the content epoch still until every staged record has applied. `efs_meta_apply_txn_retire` removes it; the verdict stays in the retired tombstone. The publisher, the finisher and the sweep retire only after every RESOLVE answered OK, and RESOLVE does not read the decision. So a handler that drives the RESOLVEs and then TXN_RETIRE of a decided publication is safe beside a live publisher, provided it retires only after every RESOLVE answered OK.

## K205: `shutdown()` ends a member-to-member receive over RDMA

fcstor006, soft state as in the RDMA matrix, a copy of the tree with `scripts/evidence/k205/shutdown_probe.py <tree>` applied (it shuts the socket of a forwarded mutation older than a threshold; evidence only). Two cuts in 10 runs (threshold 3000 ms: 1 in 4 runs; 1000 ms: 1 in 6): both receives returned `EFS_ERR_NET` 0 ms after `shutdown()`, and the connection drop took 1 ms. The runs themselves still FAIL (path b). Raw: `rdma-probe/fcstor006-probe.tar.gz`.

## F1: cut the forward at the election and send the command again

### What the application sees

One member of three stops (TCP stays open) after another member committed a shrink and before its RESOLVE reaches the stopped member, which leads the other group. Before: `ftruncate()` returns -1 `EBUSY` after 8.0 s (in the M3 run below the file was cut anyway; the forced test stops at the errno). After: `ftruncate()` returns 0 within 1.0 s, once that group has a new leader, and another mount reads the new size and bytes. POSIX expects the second.

Only **DECIDE, RESOLVE, DROP and TXN_RETIRE** (RESOLVE and DROP also batched) are cut and sent again. PREPARE, TRUNCATE and every other forwarded command keep the 30 s wait.

### Mechanism

While such a forward waits, a published view naming another leader of that group calls `shutdown()` on the exchange's socket (RDMA: the control socket), including a connection still being dialed through the peer pool. The command is then sent to the new leader, or submitted locally when the forwarder itself leads. The 400 ms routing window starts again. No timer, thread or changed bound. A connection whose dial was cut, or whose arm is refused (the leader moved while the call waited for it), is dropped and never pooled; such a dial does not count toward the peer pool's failure streak (three failures in a row mark a member down for 10 s for every kind of request). If no reply was obtained and a copy was cut, the caller gets `EFS_ERR_IO` (outcome unknown), as before. Code: `host_remote_cmd_resend` and `host_rpc_submit` (`raft_host.c`), `host_leader_wait_*` (`group_view.c`), `server_peer_conn_get_armed` (`peer_pool.c`). Log: `raft-host: forward-cut cmd= sub= group= to= leader=`; it is printed only when the last copy of a routing window was cut, so a cut that the window retries at once prints nothing.

**The whole bound.** The 30 s budget clips each exchange's transport wait only. A call can last 30 s plus at most one self-submit (its own propose-and-verdict wait), one 400 ms routing window and one dial; a copy that also waited for a pool slot adds that wait (5 s per wake-up), because its transport wait was computed before it.

**A command waiting for a pool slot is not cut.** While PREPAREs to the stopped leader hold every slot, a covered command waits unarmed for one, returns `BUSY` after 5 s with nothing sent, and is not sent again, as without F1.

### Tests (intel1, source `4d05c4d6e` plus the F1 change)

| Check | Result |
|---|---|
| `make test` (units) | fix tree `UNITS rc=0`; merged tree without the fix `UNITS rc=0` |
| Second apply of each of the four commands (at this source `tests/test_pub_stage.c` `test_k205_replay`, calling the library; twice and out of order) | store hash unchanged, the opposite DECIDE refused `PROTO`, reduce counted once, no pin returns: PASS |
| Mounted `tests/test_k205_forward_cut.py`, with the fix | **20 of 20 PASS**, wall 5.0 to 6.9 s, `ftruncate()` 0.58 to 1.00 s; new leader the forwarder 13, the third member 7 |
| Same test, without the fix | **0 of 5 PASS**: `ftruncate()` errno 16 after 8.00 s each, wall 12.1 to 14.0 s |
| Mutants (`scripts/evidence/k205/mutants.py`) | **35 of 35 killed** (a compile refusal does not count) |
| TSan: `group_view_interface`, `read_proof_interface`, `read_proof_shutdown`; `test_pub_stage`, `test_txn_retire`, `test_host_read_deadline`, `test_k168_hint_unit`, `test_read_retry_budget`, `test_peer_pool_deadline`; mounted test | all PASS, mounted 3 of 3 (8 to 9 s), 0 report files |
| ASan/UBSan: the same list | PASS, mounted 3 of 3 (5 to 7 s), except `test_pub_stage` rc=66: LeakSanitizer, leaks from three older cases that never free their store (`test_k122_late_prepare`, `test_late_under_other_stage`, `test_reason_reset`); rc=0 with `detect_leaks=0` |

The mounted test is in the sanitizer lists and **not yet in the Makefile or `tests/budgets.tsv`**. The unit suite may bind ephemeral loopback ports.

### TCP K205 matrix, before and after (does not show F1)

Same 12 placements, `forward-slow` trace, merged tree `4d05c4d6e` without and with the fix. Counted by `scripts/evidence/k205/count_forwards.py` from the logs of the **running** members (the stopped member's own lines measure its freeze).

| Series | Runs with a 30 s wait, four commands | Other 30 s waits | `forward-cut` lines | Writes short or errno; longest `write()` |
|---|---|---|---|---|
| First series (`08e7fd97e`, no sub-command in the trace) | 3 of 12 (DECIDE 1, TXN_RETIRE 2) | 3 batched, sub-command not traced | no fix | 0; 30.7 s |
| Merged, without F1 | 0 of 12 | none | no fix | 0; 8.45 s |
| Merged, with F1 | 0 of 12 | 1 batched PREPARE (30154 ms, leader had moved) | **0** | 0; **30.45 s** (that PREPARE) |

All 24 runs of the last two series PASS. No running member's forward of the four commands took 1 s or failed in either, so there was nothing to cut. Why the merged tree stopped showing the wait is not determined. The "6 of 12" of the diagnosis counts all forwarded mutations; at most 3 of those runs are known to be the four commands. The PREPARE wait shows that a 30 s forward wait stays possible on this path.

### RDMA, before and after (fcstor006)

`mlx5_0`, ports 18400-18499; trees = base `6ede10a1e` plus the diff to `4d05c4d6e` (without F1) and to `d119ad37c` (with F1), both with `trace_forward.py`.

Forced mounted test with `EFS_TRANSPORT=rdma`: without F1 **0 of 3** (`ftruncate()` errno 16 after 8.01 s); with F1 **10 of 10** (0.52 to 0.85 s; new leader the third member 7, the forwarder 3).

K205 matrix (the `write()` workload, 12 runs each; `count_forwards.py`, running members' logs):

| | Without F1 | With F1 |
|---|---|---|
| Runs FAIL (`write()` errno or short count) | 10 | **12** |
| Runs with a PUT-ticket call ending in NET on the stopped member (path b) | 8 | **12** |
| Runs with such a call on a running member | 0 | 3 (13 lines) |
| Runs with such a call and no connection obtained (`nid=0`) | 0 | 3 (14 lines) |
| Runs with a 30 s forward wait on the four commands | 3 (RESOLVE 3, DECIDE 2) | 0 |
| Longest forward of the four commands | 30002 ms | 905 ms |
| `forward-cut` lines | none (no fix) | 3 (RESOLVE 2, DECIDE 1) |
| Other 30 s forward waits | none | 1 batched PREPARE |
| Runs with path a alone (30 s wait, no lost ticket) | 2 (`3-2-3-1`, `3-2-3-2`), both FAIL | **no run without path b**, so the case was not observed |

A line counts only when it ends `-> NET`: the call's deadline had passed (every such line is `attempt=0`, so one attempt used it up); retried lines (`; another voter`) are not counted. The lines on a running member and without a connection are new with F1 (5 runs together; none in either matrix without it). They fall 29.7 to 30.9 s after the stop, when those calls' budgets end and the `write-admission-fail` lines appear; 4 of the 5 runs had no `forward-cut` line (which does not show that no copy was cut, see "Mechanism"). The line does not say why the attempt failed, and the cause of the difference is **not determined**.

The peer pool's failure streak, which a cut dial counted toward at this source, does not explain these lines (by reading, not run again): they are the mount's own exchange with a member, which `rpc_mkfs_exchange` reports failed only without a connection or when its send or receive fails, while the pool is member to member and a member whose pool refuses a peer still answers the mount, with an error status. The K205 path b session reports such lines on devel without F1 (its rounds 3, 5, 8 and 10).

The forward waits the fix covers are gone; the application result is not shown better. In the three runs with a cut the mount's lost exchanges were logged about 30 s later, which is path b. Whether 12 against 10 failures is chance is not determined. Raw logs: `f1/fcstor006-f1-rdma-logs.tar.gz` (`eacd63f503b84535`), binaries `f1/fcstor006-f1-binaries.sha256`.

### Re-run on the hand-over head (intel1)

Source `7f85eac15` (the F1 commits on devel `5ec369398`, which adds no `src/` change). "Before" is the same tree with `src/` and `include/` of devel `5ec369398`.

| Check | Result |
|---|---|
| `make test` (units) | `UNITS rc=0` |
| `tests/test_k205_forward_cut.py` before | **0 of 5 PASS**: `ftruncate()` errno 16 after 8.00 s, wall 12.1 to 12.8 s |
| `tests/test_k205_forward_cut.py` with F1 | **20 of 20 PASS** (0.55 to 0.96 s), wall 5.4 to 6.9 s |
| Mutants (`mutants.py`) | **35 of 35 killed** |
| `sanitizer_check.sh` tsan and asan, `group_view_interface read_proof_interface read_proof_shutdown k205_forward_cut_live` | **4 of 4 PASS** each (the copy's `k33_daemons.free_port` limited to 18700-18799, not committed) |

Identity (sha256, first 16 hex): before `tests/faults/efsd` `352fa6dfcd15afce`, `efs-fuse` `427b4641878e6cb5`; with F1 `eca0c968739181d4`, `430d215354b2f631`. Raw logs: `f1/intel1-f1-handover-head-logs.tar.gz` (`13bc65dda810d852`). The mounted test is in both sanitizer lists and in `make test-long` (budget 10 s, 1 slot, from these solo runs; one host, not measured at 8 jobs). `tests/test_make_test_recipe.py`: budgeted gate 1679 s on devel `5ec369398`, 1680 s with the row, of 1750 s.

### Review fixes (`ccc822e6c`)

From the independent review of F1. What the application could see: after an election one later forwarded command, a PREPARE included, could be sent on a connection whose socket was already shut and had to be retried; three cut dials in a row could mark a member down for 10 s. Neither was observed in a run; both are from reading.

| Change | Unit case |
|---|---|
| A connection whose dial was cut, or whose arm is refused, is dropped | `tests/test_host_read_deadline.py` |
| A dial its caller cut or refused is not counted in the peer pool's failure streak (`struct server_peer_arm.cut`) | `tests/test_peer_pool_deadline.py` |
| The second-apply case goes through `apply_txn_cmd` and `apply_txn_batch_cmd` as encoded commands, with a batched RESOLVE whose first copy is refused (verdict -14 both times, no further write; the state is hand-made: the mapping is deleted) | `tests/test_txn_batch_apply.py` (second program, on the fixtures of `tests/test_pub_stage.c`) |

Verified on fcstor006 (one host, `mlx5_0`, ports 18400-18499): base `6ede10a1e` plus the diff to `ccc822e6c`, 2602 files of `src include tests Makefile deps scripts` equal to the commit by sha256; gcc, no warning from a changed file.

| Check | Result |
|---|---|
| 17 unit harnesses that compile or slice the changed code, `test_k168_hint_down.py` (live, four members), `test_read_proof_shutdown.py` | **19 of 19 PASS** (the last failed once, its client not yet built by the runner, and passed with it) |
| `tests/test_group_view`, `tests/test_pub_stage`, `tests/test_read_proof` | PASS |
| `tests/test_k205_forward_cut.py`, `EFS_TRANSPORT=rdma` | **20 of 20 PASS**: `ftruncate()` 0.52 to 0.91 s, wall 4.1 to 5.8 s; new leader the third member 15, the forwarder 5 |
| The same, `EFS_TRANSPORT=tcp` | **20 of 20 PASS**: 0.54 to 0.92 s, wall 4.0 to 6.3 s; new leader the forwarder 13, the third member 7 |
| `mutants.py`, gcc | **42 of 42 killed** |
| `sanitizer_check.sh` tsan and asan, `group_view_interface read_proof_interface read_proof_shutdown k205_forward_cut_live` (the mounted one over RDMA) | **4 of 4 PASS** each |
| `test_peer_pool_deadline.py`, `test_host_read_deadline.py`, `test_txn_batch_apply.py` compiled with TSan and with ASan/UBSan (the harness code; `libefs.a` not instrumented) | 6 of 6 PASS |

The daemon logs name the transport: `rdma` in the 22 mounted runs started as RDMA (two of them under the sanitizers), `tcp` in the 20 TCP runs. The mounted test passed before these fixes too and forces neither changed path; the unit cases are what show them.

NOTRUN at this head: `make test` (the unit suite binds ports outside this run's range; intel1 unreachable), the K205 matrix, the budget row at 8 jobs.

Identity (sha256, first 16 hex): `efsd` `0f203aa6badbb3e9`, `efs-fuse` `95d856b040bc2c81`, `tests/faults/efsd` `e291ae16537bff84`. Scripts of the run (port wrapper, runner) and raw logs: `f1/fcstor006-f1-review-logs.tar.gz` (`0d46203ca6eb1804`).

Merged with devel `f3ffafffd` as `805b7ed76` (one conflict, `tests/budgets.tsv`: both sides appended rows, all kept, none edited). Same host and ports, 2610 files equal by sha256: build; 13 harnesses PASS, `test_make_test_recipe.py` among them (budgeted gate 1680 s of 1750 s); mounted test 5 of 5 over TCP and 5 of 5 over RDMA. Identity: `efsd` `07f990b2e2df4097`, `efs-fuse` `0cb2391d33f657b1`, `tests/faults/efsd` `e247c3047c04d556`; raw logs `f1/fcstor006-f1-merged-head-logs.tar.gz` (`6b3a97b73bafad2e`). Sanitizers and mutants not repeated on the merge.

### Limits

* Not covered: a member with no replica of the command's group (6 and 9 members) has no view to cut on; a forward to a hinted member is cut only by a newer view; the dial before the peer pool (`efs_connect_tcp` itself) is not shut down.
* The mounted test covers only the batched RESOLVE: the stopped member never receives that copy, so nothing is applied twice live. No mounted case for a plain DECIDE, DROP or TXN_RETIRE, for the self-leader submit, or for a PREPARE still taking 30 s.
* Dials cut by a view change never mark a member down; dials that fail on their own still do. A healthy pooled connection is discarded when the leader moved while the call waited for it. A second TXN_RETIRE runs the bounded tombstone reclaim again.
* Does not address K204 causes M1 and M2, or K205 path b (client side).

### Reproduce F1

```
make -C <tree> -j16 efsd efs-fuse efs-mgmt tests/faults/efsd libefs.a tests/test_group_view
make -C <tree> test
python3 <tree>/tests/test_txn_batch_apply.py             # second apply of the four commands through the apply functions
python3 <tree>/tests/test_peer_pool_deadline.py
python3 <tree>/tests/test_host_read_deadline.py
python3 <tree>/tests/test_k205_forward_cut.py            # three loopback daemons, Linux, FUSE; about 6 s
python3 scripts/evidence/k205/mutants.py <tree>
EFS_SAN_ONLY="group_view_interface read_proof_interface read_proof_shutdown k205_forward_cut_live" bash tests/sanitizer_check.sh tsan   # and asan
sh <tree>/scripts/evidence/k205/run_matrix.sh <traced tree> <out> 18700-18799 3 "1:3:3 3:1:3 2:3:3 3:2:3"
python3 scripts/evidence/k205/count_forwards.py <out>
```

On an RDMA host: `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0 python3 <tree>/tests/test_k205_forward_cut.py`, 20 times, and the same with `EFS_TRANSPORT=tcp` (the review-fix runs bounded listeners to 18400-18499). `test_read_proof_shutdown.py` needs `make tests/test_read_proof_shutdown_client` first.

"Before" is the same test file run in a tree without the `src/` change. The runs above bound listeners to 18700-18799 with a wrapper that replaces `k33_daemons.free_port`.

Identity (sha256, first 16 hex): without F1 `tests/faults/efsd` `b9051b59094907ca`, `efs-fuse` `e18d5d0ce87dc7b6`; with F1 `6a5ae87c38cb217b`, `9a79ad1e372505f2`; matrix builds with trace, before `65ecff6605484a98`, `6a0d15d9fe695057`, after `981178950338d528`, `abdb789f64abcaf8`. Raw logs: `f1/intel1-f1-logs.tar.gz` (`6b6e3d93849e550d`).

## F2: a shrink finishes the decided publications whose pins it finds (K204 cause M2)

### What the application sees

A publication (`fsync()`) was committed and its coordinator stopped before TXN_RETIRE. Every shrinking `ftruncate()` of that file is refused until the decision sweep reaches the record: the call waits, and in the series above it returned -1 `EBUSY` after 8 s. POSIX expects success. With F2 the shrink itself finishes the record. Forced here, `ftruncate()` + `fsync()` took 6.0 to 6.7 s and returned 0 without F2 (the sweep came in time on an idle cluster) and 0.04 to 0.05 s with it.

### Mechanism

Before each attempt of a shrink (requested size below the size the caller observed), after the ReadIndex of the inode's group, `host_pins_finish` (`raft_host.c`) looks up at most 4 of the file's pins (`efs_meta_pub_pins`, `pub_stage.c`). For each with a recorded COMMIT or ABORT it sends RESOLVE to every participant and, only if all answer OK, TXN_RETIRE (`host_decision_drive`, now also the sweeper's body). An undecided one is left alone. No timer, no changed bound.

### Tests (intel1)

| Check | Result |
|---|---|
| `make test` (units) | `UNITS rc=0` |
| `test_pub_stage`: the pin names its owner, at most `cap` owners, none after RETIRE | PASS |
| `test_txn_decision_sweep.py`: undecided left alone, a failed participant keeps its decision, a decided one is retired, a failed row or pin read does nothing; the sweeper cases unchanged | PASS |
| `test_truncate_read_reuse.py`: called once per attempt of a shrink, after the fence, never for an equal or larger size | PASS |
| Mounted `tests/test_k204_pin_finish.py`, with F2 | **20 of 20 PASS**, wall 4.8 to 6.5 s |
| Same test, handler call removed | **0 of 5 PASS** (no `truncate-pin-finish`; the calls returned 0 after 6.0 to 6.7 s), wall 11.5 to 11.8 s |
| Mounted F1 test on the tree with both fixes | 5 of 5 PASS |
| Mutants (`mutants.py`, F1 and F2) | **44 of 44 killed** |
| TSan: `test_pub_stage`, the three Python harnesses (with `test_recovery_pin_owner.py`), F2 test 3 times, F1 test once | all PASS, 0 report files |
| ASan/UBSan: the same list | all PASS except the `test_pub_stage` leak report of the three older cases named above (rc=0 with `detect_leaks=0`) |

The test arms `EFS_FAULT_RETIRE_DROP_FILE` (new, `EFS_FAULTS` builds: no TXN_RETIRE is proposed while the file exists). It is in the sanitizer lists and **not in the Makefile or `tests/budgets.tsv`**.

### Limits

* Only the state "resolved, not retired" is forced. A publication still unresolved when the shrink arrives is covered by the unit case only: in a first attempt, with the publisher parked between DECIDE and RESOLVE, a second mount's `ftruncate()` returned at once, the request reached a member about 7 s later, after the recovery pass had resolved the record, and F2 did not act.
* Under a steady stream of publications on one file new pins keep appearing and a shrink can still be refused (by reading).
* Every shrink attempt scans the file's pin prefix and may send RESOLVE and RETIRE that the live publisher also sends.
* K204 causes M1 (undecided truncate pins) and the late shrink after `EBUSY` are unchanged. RDMA: NOTRUN.

### Reproduce F2

```
make -C <tree> -j16 efsd efs-fuse efs-mgmt tests/faults/efsd
make -C <tree> test
python3 <tree>/tests/test_k204_pin_finish.py     # three loopback daemons, Linux, FUSE; about 6 s
# "without": the same tree with the line `host_pins_finish(h, ino);` of host_truncate_lazy replaced by `(void)0;`
python3 scripts/evidence/k205/mutants.py <tree>  # built tree
EFS_SAN_ONLY="k204_pin_finish_live k205_forward_cut_live" bash tests/sanitizer_check.sh tsan   # and asan
```

Identity (sha256, first 16 hex): with F2 `tests/faults/efsd` `1410737c6798ad82`, `efs-fuse` `d4715e6f93c2793c`; call removed `35e4e37da7c9e340`, `ae1df9c57ed727c4`. Raw logs: `f2/intel1-f2-logs.tar.gz` (`504fbd98229559c6`).

## Not shown, limits

* The diagnosis series ran before the fix existed; its replay table below is from reading (the unit case in section "F1" covers the four commands of F1).
* The traced series add a scan of all 4096 shards' pending records after a failed truncate (at most once per 5 s per member) and a line per incomplete decision page. The first and traced series' rates are therefore not comparable.
* One host per cluster (three members and the mounts on the same machine); application I/O buffered; RDMA only on fcstor006.
* The RDMA path-b failures were classified by their log lines, not analyzed further.

## Replay safety of forwarded commands (by reading)

| Command | Safe to send again | Ground |
|---|---|---|
| DECIDE 6 | yes | same decision answers OK, a different one `PROTO` (`txn.c:1367-1421`) |
| RESOLVE 7, DROP 8, also batched in 88 | yes | a second apply finds no records and answers OK (`txn_resolve_acc`, `efs_txn_drop` `txn.c:1248`); the per-record scan callbacks and the `efs_meta_apply_txn_*` wrappers were not read |
| TXN_RETIRE 83 | yes | already retired answers OK; after the 60 s retention `NOT_FOUND` (`txn.c:1470`; the top of the function read, not its wrapper) |
| PREPARE 5, also batched in 88 | only the exclusive and exact-value kinds | same transaction answers OK (`txn.c:416`, `:497`); guard, reduce and publication kinds **not verified** |
| TRUNCATE 15 | not claimed | duplicate handled by decision and receipt, but the publication-pin refusal (`append.c:384`) comes before the receipt lookup (`:390`) |
| all others (REPORT_PUBLISH 41, guards 97/98, ticket batch 91, ...) | not verified | |
| empty command (ReadIndex), 40 | read-only | 400 ms routing bound |

## Environment and identity

Source: `src/` equal to devel `08e7fd97e` in every build, plus the diagnostic `scripts/evidence/k205/trace_forward.py` applied to a copy of the tree (never committed to `src/`). Drivers use `tests/k33_daemons.py`: three `tests/faults/efsd` (`--quota 32G --writers 2`), one `efs-fuse` mount for the writers, a second for read-back.

| Series | Host, transport | Script commit | `efsd` (tests/faults), `efs-fuse` sha256 |
|---|---|---|---|
| K205 TCP matrix | intel1, TCP loopback, ports 18700-18799 | `7a98ab93c` | `023e2f09…`, `3e4a4014…` |
| K204 transfers and first stops | intel1 | `1e6101ab6` | `516284d8…`, `dcebb5d2…` |
| K204 traced 20 and 70 | intel1 | the commit adding this page | `c3096322…`, `4a9a82e5…` |
| K205 RDMA matrix | fcstor006, `mlx5_0`, ports 18400-18499 | tree `1e6101ab6`, runner `f58665191` | `11e4035e…`, `8f55aeb0…` |

## Reproduce

In a copy of the checkout (Linux, FUSE, three free ports per cluster):

```
python3 scripts/evidence/k205/trace_forward.py <tree>
make -C <tree> -j16 efsd efs-fuse efs-mgmt tests/faults/efsd
sh <tree>/scripts/evidence/k205/run_matrix.sh <tree> <out> 18700-18799 3 "1:3:3 3:1:3 2:3:3 3:2:3"
sh <tree>/scripts/evidence/k205/run_truncate.sh <tree> <out> 18700-18799 20 "0:transfer 2:transfer 0:stop 2:stop"
sh <tree>/scripts/evidence/k205/run_truncate.sh <tree> <out> 18700-18799 70 "0:stop"
```

The runners call `scripts/evidence/k205/stopped_forward.py` (K205) and `scripts/evidence/k205/truncate_change.py` (K204). A K205 placement is `<leader of group 0>:<leader of group 2>:<member stopped>`; each run writes for 3 s, stops the member 40 s, then 15 s more. A K204 run loops `pwrite(2 MiB)`, `fsync`, `ftruncate(4096)` while the leader changes once, at a different offset per run. RDMA: export `EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0`; on ORCD hosts set `EFS_K205_RM` to the edelete command and use `EFS_FUSE_PREFIX` for the build. Each run takes 1.5 min (K205) or about 12 s (K204). The runners delete the stores and end with a listener count. K204's failures are timing-dependent: 0 to 7 per 20 to 70 runs.

## Raw logs (outside Git)

`/Users/mike/efs-artifacts/k205-20261129/` with `SHA256SUMS`: `intel1-tcp-logs.tar.gz` (`8590ccae…`; directories `m` TCP matrix, `a` one trial run, `t`, `t3`, `t4` truncate series, `binaries.sha256`), `fcstor006-rdma-matrix.tar.gz` (`6ca7a059…`). Both hosts' run trees were removed afterwards; no process, listener or mount of these runs remained. The K204 sighting was read from `client-evidence.tar.gz` of the K190 session (`ee591437…`), a copy extracted read-only.
