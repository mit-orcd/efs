# K148: a recovery's unanswered RESOLVE goes to the finisher (Dec 1)

Row: [K148](../k/K148.md), the `rename()` limit left by [wave 202](../2026-11/k148-report-apply-wait-20261130.md).
Release gate: NOTRUN (the lead gates the landing).
**Verdict: PASS for the split-leader mounted case with the member killed: `rename()` returned 0 in 20 of 20 runs, every
call 1.10 to 2.11 s. Devel in the same session: 0 in 19, -1 `EBUSY` in 1 (8.00 s), 5 calls over 3 s.**

## In POSIX terms

Mount A calls `rename("D/s", "D/F")`. The member that executes it (X) is killed between prepare and decide. Mount B
`pwrite()`s 4 KiB to F and `fsync()`s; B's size report meets X's intents and the other leader (Y) aborts X's
transaction early. The abort then has to reach every shard the transaction touched (RESOLVE). X led one of the two
metadata groups, so that group has no leader for a moment: Y's send gave up after about 400 ms with `NOT_PRIMARY`, and
the early recovery stopped there. Those shards kept X's intents, and A's `rename()`, retried on another member, met
them until the 5 s recovery scan: success after 7.4 to 7.7 s, or -1 `EBUSY` at 8 s. POSIX expects success; `EBUSY` is
not an error a directory that nobody uses should return. On disk nothing is lost: D keeps `s` and `F` as before the
call until the intents are dropped.

## Change (`src/server/raft_host.c`, `host_txn_recover_one`; `43e61f059`)

When the recovery's RESOLVE leaves a shard unanswered, the transaction is handed to the existing finisher thread. It
reads the recorded verdict behind a ReadIndex, resends RESOLVE to every named shard, retries `NOT_PRIMARY` and `BUSY`
every 5 ms for up to 10 s, then retires the decision. No new thread, timer or bound. Three conditions:

* only an unanswered shard: a refusal by a shard's apply is a verdict;
* only a record younger than the scan's 5 s age: the scan retries older ones itself, so a group that stays leaderless
  gets no hand-offs from this path after 5 s;
* only when the shard the record was found on is among its named shards: the finisher retires after the named ones.

## Result

Three members on one host, two members each leading one metadata group, X killed while its prepared `rename()` is held
(`EFS_FAULT_NAME_HOLD_PREPARED_FILE`). 20 runs a tree.

| | devel `b781e3508` | this change |
|---|---|---|
| `rename()` returned 0 / -1 `EBUSY` | 19 / 1 | **20 / 0** |
| `rename()` call, range (median) | 1.12 to 8.00 s (1.56) | 1.10 to 2.11 s (1.66) |
| calls over 3 s | 5 | **0** |
| B's size report applied, range | 1.11 to 1.89 s | 1.02 to 1.94 s |
| runs whose early recovery logged a RESOLVE unanswered (`rc=-15`) | 5, the 5 slow ones | 10, calls 1.65 to 2.11 s |
| `decide-abort` failures logged by a recovery | 0 | 0 |

That the finisher did the work is inferred: every run with an unanswered RESOLVE was slow on devel (5 of 5) and fast
with the change (10 of 10). It logs nothing on success, and the driver did not keep its failure lines, so drops by the
finisher were not measured.

B's `pwrite()` was full, its `fsync()` returned 0 and its bytes read back in all 40 runs.

The other two cases of the same driver on this change, 20 runs each, no devel run in this session. The change did not
engage in either (no RESOLVE went unanswered).

| Case | `rename()` returned 0 | `rename()` call | B's size report | B's `fsync()` returned 0, after the signal |
|---|---|---|---|---|
| `brief` (X stopped 0.55 to 1.53 s) | 20 | 1.02 to 2.00 s | 0.95 to 1.94 s | 0.55 to 1.53 s |
| `stop` (X stopped until B's `fsync()` returned) | 20 | 6.05 to 6.06 s | 1.05 to 1.93 s | 6.55 to 7.44 s |

In `stop`, `rename()` takes 6 s and `fsync()` up to 7.4 s although the size report is applied within 2 s; X is the
stopped member and stays stopped until `fsync()` returns. Wave 202's runs had X stopped for 6.6 to 7.4 s the same way.
What the two calls wait on was not traced.

## What it does not do

* The finisher is one thread with a 1,024-entry queue. An item whose group has no leader holds it until a leader is
  known or the item is 10 s old, and the items behind it age meanwhile. A RESOLVE forwarded to a member that stays
  leader but does not answer can hold it for the transport bound (30 s), as the publisher's hand-offs already could.
  Concurrent reports can hand over one record several times (RESOLVE is replay-safe); a full queue counts `fin_full`
  and drops a hand-off, the publisher's included, leaving it to the scan. Neither was forced or measured.
* The finisher retries only `BUSY` and `NOT_PRIMARY`: a RESOLVE at a dead leader answered with a network or I/O error
  ends the item, and the scan is what is left. The `kill` runs did not meet that: the recovery's unanswered RESOLVE was
  `NOT_PRIMARY` (`rc=-15`) in all 15 runs that logged one (10 with the change, 5 on devel), as in the 6 archived ones of
  wave 202. The answers the finisher itself got were not kept.
* An abort that cannot be decided (the coordinator's group has no leader) still waits for the scan; not seen here.
* From 6 members a member may not host the coordinator's group. The finisher then drops the item, so the hand-off does
  nothing there and the scan stays the fallback. Three members all host every group: the runs here could not meet it.
* A truncate's own marks and a shrink's pin finish do not hand over.
* A killed member's transaction already decided but not resolved was not forced.

## Follow-ups of the wave 202 review

**a. A recovery that has started is not cut.** Two unit cases in `tests/test_k165_report_wait.py`: a recovery that
returns after 30 s answers the report `BUSY` with no further wait if the intent is still there, and runs the identical
request and answers it if the intent is gone. What `fsync()` sees, by reading only, not forced or run:

* the client waits for the one reply for 30 s plus 0.5 ms a record (`efs_client_rpc_report_dirty_pub`), less only if
  the connection's probe finds the member halted (`rpc_reply_wait_cut`);
* a hold of about 30 s uses up the report loop's own 30 s without an applied record (`EFS_WAIT_B_MS`, `fsync()`'s wait
  scope), whether it ends in a late `BUSY` or in the client's receive bound;
* the receipt lookup that follows (`report-resolve`) has 30 s of its own: it asks the host and resends the same
  identity, and `fsync()` returns 0 if the report is found or becomes applied in that time, -1 `EIO` if its outcome
  is still not known then.

So such a hold makes `fsync()` return after 30 s or more, 0 or `EIO`; by this reading `EIO` needs about 60 s without an
applied report. Wave 202 page: a leader change or a mark cuts a forward, so a 30 s hold needs a member that stays
leader and does not answer.

**b. Threads.** Each report runs on its connection's thread; there is no worker pool, and the cap is 4,096 connections
(`EFS_SERVER_MAX_CONNS`). Every concurrent report with its own publication identity that is blocked on the shard runs
the recovery itself (no single flight): N of them hold N threads, each for at most the report's bound (400 ms, no
record starts later) plus one record's recovery, and propose the same entries N times. A resend of a report that is
still running joins it and runs nothing, holding its own thread for the receipt's join wait (5 s).

**c. Kinds with no rerun when their COMMIT is refused `PROTO`** (an early recovery aborted them while their coordinator
stalled 0.5 to 5 s). Traced by reading, nothing forced; the `efs-mgmt` strings and the status mapping
(`rc_to_inode_status` answers a generic error for `PROTO`) were checked in the source. Nothing of the transaction is
applied. For the three append kinds a refused COMMIT also hands nothing to the finisher (`host_resize_decide`), so by
reading an intent prepared after the recovery's RESOLVE would stand until the scan.

| Kind | What the requester gets |
|---|---|
| directory migrate (`host_dir_migrate_txn`) | `efs-mgmt` prints `raft-dir status=3 rc=-7`, exit 1; the spread pass notes the directory again and the GC thread retries |
| expiry update (`host_expiry_update_txn`) | `efs-mgmt` `expiry rc=-7` or `expiry-enable rc=-7`, exit 1; no retry; no FUSE sender found |
| expiry policy write (`host_expiry_policy_txn`) | `efs-mgmt` `expiry-policy rc=-7`, exit 1; its loop retries `BUSY` only; `expiry_folders` not updated |
| fenced append | session revoke: `rc=-7`, the cleanup stops; GC close step: skipped, the marker stays for a later pass (the earlier lock step stays applied) |
| session cleanup | `efs-mgmt` prints `raft-session op=cleanup-appends ... rc=-7`, exit 1; unmount logs `session revoked at unmount ... rc=-7 phase=cleanup` (its exit status not determined); running it again resumes |
| append abandon and fence | the server answers a generic error, the client reads `EIO` internally and resends the same identity under a new transaction, up to 10 s and then the owed worker; `write()` treats an unanswered fence as busy. No errno comes from the `PROTO` itself |

Also seen, callers not traced: `server_raft_host_lane_bootstrap` commits without reading the verdict.

**d.** `recovered` remembers one shard, so reports blocked on A, B, A recover A twice. Harmless: the abort is decided
once and RESOLVE is replay-safe; the cost is duplicate proposals.

## Tests

| Test | Without the change | With it |
|---|---|---|
| `tests/test_txn_decision_sweep.py`: hand-off for an unanswered young record only; none for refused, old, unnamed-shard, undecided, reclaimed or answered | FAIL (`handed == ...`) | PASS |
| `tests/test_fin_abort_handoff.py`: the finisher takes an ABORT it did not decide and retries `NOT_PRIMARY` | PASS (a check of existing behaviour) | PASS |
| `tests/test_k165_report_wait.py`: follow-up a | PASS (a check of existing behaviour) | PASS |

Host checks on the built tree: `make -k -j16 test` exit 0 (480 s), `test_txn_stack_frames.py` PASS,
`k165_report_wait` ThreadSanitizer and ASan 1 of 1 each, `append_cohort` ASan 1 of 1 (it has no TSan entry, so that
line of `checks.sh` reads `FAIL (no entries selected)`), the five hand-off mutants killed, and the K219, K205 and
publication mutant scripts exit 0. The two sweep and finisher harnesses have no sanitizer entry. NOTRUN inside
`make test`: RDMA paths, the RDMA Memcheck gate, cluster stop/remount scripts.

## Method

fcstor011 (24 cores, RHEL 9.8, kernel 5.14.0-687.39.1.el9_8, gcc 11.5.0, Python 3.9.25), three members and the mounts
on one host over loopback TCP in a private network and mount namespace with `/dev/infiniband` masked, ports 19200 to
19299, buffered I/O, FUSE. Trees: `efs-base-6ede10a1e.tar.gz` plus `git diff --binary 6ede10a1e <commit> -- .
':!graphify-out'`; `devel` is `b781e3508`, `head` is `43e61f059` with the test files of `a4289c10b` and `27788ca48`
copied in (tests only), `red` is `b781e3508` plus this branch's test files. The chain's own `sweep` lines show both
trees failing: the first version of the new cases wrote the transaction time in the wrong byte order. Fixed in
`27788ca48` and rerun on `red` (FAIL) and `head` (PASS) before the checks, which ran the fixed file. Built with
[`build.sh`](../../../scripts/evidence/k219/build.sh) `RUNDIR 'devel red head'`. Sha256 prefixes: `tests/faults/efsd`
devel `64f6d464bf4ae84e`, head `adfe45e22b1c805f`; `efs-fuse` `c411026c50423363`, `d218c43fb1dbd41b`;
`src/server/raft_host.c` `f36954358c8eab33`, `54f68e3665c5ad87`. Series:
[`split.sh`](../../../scripts/evidence/k189/split.sh) `RUNDIR TREE 20 CASE`. Host checks:
[`checks.sh`](../../../scripts/evidence/k148/checks.sh) `RUNDIR`, which also runs
[`handoff_mutants.py`](../../../scripts/evidence/k148/handoff_mutants.py). Clean up by deleting `RUNDIR`.

NOTRUN: RDMA, separate hosts, 6 or more members, a mounted case for follow-ups a to c, the full gate, and anything on
a tree with wave 203 (devel `09c8e12f6`), which landed during these runs and also changes `raft_host.c`.

## Evidence

fcstor011 `~/efs-artifacts/k148-handoff-20261201/` (`out.tar.gz`: build logs, series logs, checks, mutants),
`SHA256SUMS` sha256 `d0a2e3510d7cef2260b491b71a3c6f5aacf748ea3ea6b4b0d0e99f822bfcd813`. Member and mount logs were not
kept; the lines counted here are printed by the driver. The `sweep2` rerun logs are in the same archive.
