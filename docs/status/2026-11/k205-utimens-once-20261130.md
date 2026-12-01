# K205: `utimens()` no longer waits 30 s for a stopped group leader (Nov 30)

Item [K205](../k/K205.md), the `utimens()` half of the
[stopped `utimens()` and `O_APPEND` measurement](k205-utimens-append-stopped-20261130.md). The `O_APPEND` half is not
changed here.

**Verdict: PASS for `utimens()` in the forced order, TCP and RDMA.** With the member that leads the other group stopped
while it holds the first change forwarded to it, `utimens()` returned 0 in 0.57 to 0.97 s on TCP and 0.58 to 0.90 s on
RDMA (9 of 9 runs; on the earlier source 30.09 to 30.11 s, 9 of 9). POSIX expects 0, and the new times on disk; a new
mount read them. `O_APPEND` `write()` still returns -1 `EIO` after 30 s in this order (not changed).

**Not passed, and not caused by this change:** 8 processes calling `utimens()` on 8 files through one mount of a healthy
cluster get -1 `EBUSY` on both sources ([below](#a-healthy-cluster-returns-ebusy-to-concurrent-utimens); row
[K218](../k/K218.md)).

The review's [follow-ups](#review-follow-ups) were added after the runs below.

## What changed

On disk: a regular file's `utimens()` writes two new `PREPARE` kinds into the Raft log, `EFS_TXN_EXCL_VALUE_ONCE` (14)
and `EFS_TXN_GUARD_VALUE_ONCE` (15) ([include/efs/txn.h](../../../include/efs/txn.h)). **Freshly formatted cluster
only.**

A member that meets a `PREPARE` kind it does not know now stops the group. Before this change it did not:
`efs_txn_apply_prepare`'s default case returned `EFS_ERR_PROTO`, which apply records as the answer to that `PREPARE`
and moves past. The default case now returns `EFS_ERR_UNSUPPORTED` (`src/meta/txn.c:1199-1202`; that return value is
tested by `test_txn`). What apply then does is **by reading** (line numbers of `c2a9a89e7`), not run:
`src/server/raft_host.c:3993-3995` keeps the
code as the entry's result (`apply_txn_batch_cmd` returns it at once for a batch, `:3734-3736`), and `:4032-4040` calls
`host_mark_incompatible` and returns: the applied index does not move and the group is not served. A binary built
**before** this change still records `PROTO` for kinds 14 and 15 and goes on; nothing here can change that, and no
store format version was raised. The proposal-time check of W140 did not look at the `PREPARE` kind; it does now
([follow-ups](#a-prepare-of-an-unknown-kind-is-refused-before-the-log)).

Why the new kinds may be sent a second time when the old ones may not:

| A copy of the `PREPARE` applies | In the group that holds the inode (the transaction's coordinator) | In the other group (lane rows only) |
|---|---|---|
| before the transaction's decision | writes the intent, as before | writes the intent, as before |
| after the decision, `RETIRE`, or under the reclaim floor | refused `STALE`, nothing written | accepted only if the row still has the captured bytes and the new value raises its sequence number; after `COMMIT` it cannot match |

For that, the transaction id is drawn until the coordinator shard is the inode's shard (at most 4096 draws, then
`EBUSY`; about two draws on average with two groups). The one new answer path: a resent copy in the other group may
write its intent after recovery has recorded `ABORT`; the `COMMIT` is then refused, the server resolves `ABORT` and
captures once more (a second such refusal is `EBUSY`).

Two cells remain: a late first copy in the other group after `ABORT` leaves an intent until recovery drops it (a unit
case drives that since the [follow-ups](#cells-added)), and a lane row of a removed file can be written again
([by reading](#a-lane-row-written-again-for-a-removed-file)).

## Waits that keep the 30 s

By reading, not measured; neither is changed:

| Forwarded command | Which call waits |
|---|---|
| lane-bootstrap `PREPARE` | the first write into a lane that has no row, plain `write()` too |
| `APPEND_CATCHUP` | the completion of an append that finishes several rows |

and everything the [measurement](k205-utimens-append-stopped-20261130.md) found for `O_APPEND`.

## What was run

Six `efsd` processes (the `EFS_FAULTS` build) on one host, buffered I/O, group 0 led by member 2 and group 2 by member
3, FUSE mounts through member 1. Forced runs: 4 GiB quota a member; rate runs: 8 GiB. "Before" is the source of
`60229fb03` (equal to devel `19229fbd3` in `src/`, `include/`), "after" is `ca401ff2f` (product source of
`3c3659113`).

| | TCP | RDMA |
|---|---|---|
| Host | `intel1`, Core Ultra 7 256V, 8 CPUs, 6.12.0-211.67.1.el10_2 | `fcstor006`, EPYC 7402P, 24 CPUs, 5.14.0-687.39.1.el9_8, `mlx5_0` (RoCE) |
| Ports | 18700 to 18799 | 18400 to 18499 |
| `tests/faults/efsd` SHA-256 before / after | `d2bfefbbfc68512f…` / `3cc4e1dec7c7aa4d…` | `c354adca02d7…` / `e55103e03243…` |
| `efs-fuse` SHA-256 before / after | `95ae50ae0fc5ecda…` / `df126a2356dc8b1a…` | `0051b9e82bca…` / `55f45a740f1e…` |

## Reproduce

Linux, FUSE, Python 3.9 or newer, 100 free ports. Build both trees with `make -j8 all tests/faults/efsd`, then on the
after tree:

```sh
bash scripts/evidence/k205/run_utimens_once.sh <before> <after> <out> 18700 forced load rates san
```

RDMA: `export EFS_TRANSPORT=rdma EFS_RDMA_DEV=mlx5_0`, then
`ROUNDS_PAIR=3 ROUNDS_ABORT=3 RATE_ROUNDS=8 RATE_SECONDS=30 RATE_CELLS=utimens:1,utimens:8` and steps
`forced rates`. The runs below were made with earlier per-host scripts that the committed one combines (kept with the raw logs). On
TCP the rate cells were three rounds of all cells (`RATE_ROUNDS=3`) and seven more of `utimens:8` (one of them keeping
its logs, `EFS_K205_KEEP=1`). The committed script was then run on `intel1` with `ROUNDS_PAIR=1 ROUNDS_ABORT=1
RATE_ROUNDS=1 RATE_SECONDS=5`, all four steps, with the expected result on every line; its `san` step ran the second
list in the uninstrumented tree, which was fixed, and `san` was run again (14 entries each, PASS).
`python3 scripts/evidence/k205/utimens_summary.py <out>/*.log` prints the forced figures. Mutants:
`python3 scripts/evidence/k205/mutants_utimens.py <built after tree>`. Each forced run waits at most 300 s; each
cluster removes its stores.

## Results

### The stopped leader (`utimens()`, every call returned 0)

| Order | TCP before | TCP after | RDMA before | RDMA after |
|---|---|---|---|---|
| leader stopped on the forwarded `PREPARE` | 30.09 to 30.11 s (6) | **0.57 to 0.97 s** (6) | 30.10 to 30.11 s (3) | **0.58 to 0.90 s** (3) |
| the same, second mount calling `utimens()` throughout | 30.08 to 30.09 s (3) | **0.94 to 2.50 s** (3) | 30.10 to 30.11 s (3) | **0.66 to 2.50 s** (3) |
| second mount's longest call in that order | 5.75 to 5.79 s, 87 calls, no error | 1.04 to 2.59 s, no error | 6.40 to 6.41 s, 93 calls, no error | 0.96 to 2.56 s, no error |
| other group's `PREPARE` held until recovery recorded `ABORT` (new order) | not run | 0 after 5.58 to 6.35 s (6) | not run | 0 after 5.67 to 6.29 s (3) |

"After" runs each logged one `forward-cut cmd=88 sub=5 … why=leader`; "before" runs logged none, which is why the
harness calls them FAIL. In the `second` variant (3 TCP runs, after) the calls returned 0 in 0.87 to 2.52 s.

In the after-`ABORT` order the second mount's call after the release returned 0 after 0.01 to 0.05 s in 5 of 9 runs and
after 15.0 s in the other 4 (2 TCP, 2 RDMA; 2 of 3 again [on the merge](#on-the-merge-with-devel-9a5b886d7)). The second
mount's log of each of the 6 such runs holds one slow request: a name lookup (message type 43), one attempt, no busy
answer, 10.0 s; none holds a slow, busy or retried `SETATTR` (type 63), the request that carries `utimens()`. The other
5 s are in no line of those logs and are **not accounted for**.

A second mount's `utimens()`: `EBUSY` was **not seen in 12 of 12 runs on idle hosts** in the measurement before this
change and not in the runs here; neither series ran to the limit of about 76 s of busy answers (by reading).

### Under load (TCP, after)

The [K209](../k/K209.md) stress (16 files, 150 s, `K208_GAP_S=0.3`) ran on the same host for the whole series, load
average 4.8 to 9.5. Stopped leader: 0.56 to 0.73 s (3), with a second mount 0.70 to 0.99 s (3), its longest call 1.00 to
1.10 s, no errors. The stress ended with 0 stuck lines and 0 failed recovery drives. Before: not run under load.

### Earlier K205 cases and tests on the after source

* TCP: `after-abort-write`, `after-abort-truncate`, `after-commit-write`, `stopped-write`, `stopped-truncate` PASS;
  RDMA: the new gate test PASS. TCP gate tests: `test_k205_utimens_stopped` 9.7 s, `test_k205_prepare_stopped` 10.2 s,
  `test_k205_forward_cut` 5.6 s.
* Unit tests on `intel1`, all rc=0: `test_txn`, `test_txn_retire`, `test_meta_apply`, `test_k211_pin_claim`,
  `test_append_cleanup`, `test_lane_bootstrap_recovery`, `test_mtime_barrier`, `test_pub_stage`, `test_sim`; Python
  `mkdir_alloc_claim_gate`, `alloc_value_guard`, `txn_batch_apply`, `txn_batch_mixed`, `put_drain`,
  `mtime_prepare_batch`, `append_owner_guard`, `u4_utimens_receipt`, `k134_mtime_rerun`, `txn_stack_frames`,
  `k136_parent_lifetime`, `pending_create_command`, `txn_parts_bounds`; the five negative controls of
  `mtime_prepare_batch` fail as required.
* Mutants: 18 edits of the new conditions, each killed by its test; the restored tree passed. One
  (`coordinator-any`) first died on a compile error only; reworked, it is killed by an assertion.
* Sanitizers on `intel1`, ThreadSanitizer and AddressSanitizer with UBSan, all PASS: `meta_apply`,
  `k205_forward_cut_live`, `txn`, `txn_retire`, `pub_stage`, `k211_pin_claim`, `sim`, `txn_batch_apply`,
  `txn_batch_mixed`, `mtime_prepare_batch`, `append_owner_guard`, `u4_utimens_receipt` and the two stopped-leader gate
  tests (14 entries each). `nm` showed the sanitizer in the Makefile-built binaries; the programs the Python harnesses
  compile get the flags from a `cc` wrapper first in `PATH` (by construction, those temporary binaries were not
  inspected). The ThreadSanitizer gate runs with `detect_deadlocks=0`.
* New budget row for `test_k205_utimens_stopped`: `fcstor006`, TCP, 10 solo runs 8.8 to 10.7 s, 24 runs as 3 rounds of
  8 copies 8.0 to 11.6 s, all passed; 15 s.

### Rates, healthy cluster, calls per second

TCP, `intel1`, 15 s a cell, before and after alternating on the idle host; x1 and x8 are processes, each on its own
file, through one mount. Median of the rounds (range).

| Cell | rounds | before | after |
|---|---|---|---|
| `utimens()` x1 | 3 | 132.5 (131.5 to 133.2) | 132.6 (131.5 to 132.7) |
| `utimens()` x8 | 10 | 10.45 (8.1 to 11.6), 39 to 50 `EBUSY` | 8.75 (7.3 to 11.3), 30 to 63 `EBUSY` |
| `O_APPEND` 4 KiB x1 | 3 | 42.7 | 42.7 (42.7 to 42.9) |
| `O_APPEND` x8 | 3 | 124.3 (122.1 to 129.2) | 122.3 (120.4 to 123.2) |
| `O_APPEND` + `fsync()` x1 | 3 | 18.1 (17.9 to 18.2) | 18.1 (18.0 to 18.2) |
| `O_APPEND` + `fsync()` x8 | 3 | 56.6 (56.4 to 56.9) | 56.9 (56.4 to 57.5) |

RDMA, `fcstor006`, 30 s a cell, 8 rounds before and after alternating. Median (range).

| Cell | before | after |
|---|---|---|
| `utimens()` x1 | 686 (656 to 713), 0 failed | 678 (651 to 705), 0 failed |
| `utimens()` x8 | 30.6 (28.2 to 34.9), 12 to 27 `EBUSY` | 32.2 (27.4 to 41.3), 2 to 36 `EBUSY` |

Exact permutation tests on the 8 rounds: x1 p = 0.63, x8 rate p = 0.37, x8 failures p = 0.45.

The x8 `utimens()` difference on TCP is at the edge of the noise: exact permutation test on the 10 rounds p = 0.066 for
the rate, p = 0.30 for the failure count. No cause was identified. The cell is dominated by the failure described next,
so it says little about the cost of the added point read. In the x1 cells, where no call failed, before and after do not
differ by more than the rounds differ among themselves, on either transport.

### A healthy cluster returns `EBUSY` to concurrent `utimens()`

Both sources, both transports. 8 processes, 8 different files, one mount, no member stopped: some `utimens()` calls
return -1 `EBUSY` (30 to 63 a 15 s cell on TCP, 2 to 36 a 30 s cell on RDMA; every failure counted was `EBUSY`). POSIX
gives `utimens()` no `EBUSY`. In one kept TCP run (source `ca401ff2f`, `efsd` `340c0dfbc061…`, `scripts/evidence/k205/rates.py <tree> 15
utimens:8` with `EFS_K205_KEEP=1`) 50 calls failed and the mount log holds 50 lines of the form
`opid-admission: BUSY oldest=36 next=52 live=1 window=16`; an earlier kept run on the before source showed the same
kind of line, 42 for 42 failed calls (its logs were not retained). By reading `opid_begin` (`src/client/inode_rpc.c`): a session's operation ids move in a
window of 16 from the oldest unfinished one; one older `utimens()` that is retrying on busy answers (`saw_busy=1`, 6 or
7 attempts, 1.6 to 2.4 s in the lines read) holds it, and a call without a caller deadline waits 1 s for admission and
then fails without sending anything, so the file's times are not changed by that call. Why the server answers busy was **not traced**. This also
qualifies the "about 76 s" above, which is only the busy-answer path. The 16 is the size of the reply cache
(`EFS_OPID_REPLY_CACHE`, [sessions](../../how-it-works/protocols/sessions.md): the window is bounded by the client's
allowed in-flight depth). That a call fails `EBUSY` when it is full had no K row, decision or known-error entry; it is
now [K218](../k/K218.md).
Measured on `19229fbd3` and `ca401ff2f`, not on current devel, whose only change to `src/client/inode_rpc.c` since adds
a permission `GETATTR` and does not touch admission (by reading the diff). Not fixed here (client wait code is another
item's).

## On the merge with devel `9a5b886d7`

Merge `9c73f3629` (waves 178 and 179; conflicts only in `tests/budgets.tsv`, resolved as devel's file plus the one new
row, and `graphify-out/graph.json`, rebuilt). PASS on `intel1`, TCP:

* 28 of 28 unit entries: the C tests and Python harnesses listed above, plus `append_prepare_batch`,
  `k165_report_wait`, `k194_report_resolve`, `atomic_append_host`, `report_log_coverage`, `report_partial_verdict`.
* 18 of 18 mutants killed.
* `scripts/evidence/k205/run_utimens_once.sh <devel> <merge> <out> 18700 forced san` with `ROUNDS_PAIR=2
  ROUNDS_ABORT=3`, "before" being devel `9a5b886d7`: stopped leader 0.70 and 0.81 s against 30.09 s (2); with a second
  mount 0.60 to 2.49 s against 30.09 to 30.11 s (3); `second` 0.66 to 2.51 s (3); after-`ABORT` 0 after 5.80 to 6.32 s
  (3), the second mount's call 0.03 s once and 15.0 s twice (see [Results](#results)); the five earlier cases and the three gate
  tests PASS; ThreadSanitizer 2 and 12 entries, AddressSanitizer with UBSan 3 and 12 entries, 0 failed.
* On the Mac: `make docs-check`; `test_make_test_recipe` (budgeted gate 1714 s of 1750 s).
* `efsd` / `efs-fuse` SHA-256 used in the forced runs: before `884f2f88cc55…` / `d4edd119f999…`, after
  `a2d8ed0f6277…` / `f1adae506fea…`. Raw logs: `intel1-utimens-once-merged-9a5b886d7-logs.tar.gz`
  `354b471ce7976aec91cb96effd7d9809a7db7eba039889f6a143cb48e309a25c`, in the directory named below.

NOTRUN on the merge: RDMA, load, rates, the full `make test-all` gate.

## Review follow-ups

On devel `c87f9eeff` (wave 182, which holds `c2a9a89e7`). One product change (the proposal check), unit cases, and
four answers. Line numbers in this section are of this change's source.

### A `PREPARE` of an unknown kind is refused before the log

Without the check, by reading, one such request from anything that reaches the port stops a metadata group on every
member, and again after each restart, so no later call that needs the group is served. Now, by the unit case (the real
gate in front of a one-member in-memory log; no such request was sent to a running `efsd`), the request is answered `EFS_ERR_PROTO`,
nothing is appended, and the group goes on. `host_tag_bad` (`src/server/raft_host.c`) refuses a `PREPARE` whose kind
byte `efs_txn_kind_known` (`include/efs/txn.h`: 1 to 15) rejects, or that is too short to name one; the `TXN_BATCH`
frame check does the same for each command inside a batch. Every log append of the host sits behind that gate
(`host_propose_impl`, `raft_host.c:6211`; both append calls, `:6283` and `:6358`, are inside it, which
`test_submit_unknown_tag.py` asserts).

**Can something outside a member submit a raw `PREPARE`? Yes: anything that can connect to the port.** `EFS_MSG_RAFT_MKFS`
(`src/server/handler.c:1526-1541`) hands the payload to `server_raft_host_submit`, whose generic branch
(`raft_host.c:17185`) proposes the command bytes as sent. The only check on the connection is the `CLIENT_HELLO`
declaration of the protocol version (`src/common/protocol.c:873-927`). The check at `handler.c:1533` refuses only a
`PREPARE` whose sender has already closed. The client (`src/client/inode_rpc.c:2361`, `:4903`) and `efs-mgmt`
(`src/mgmt/efs_mgmt.c:1144` and others) use the same message. There is no authentication: the trusted-network limitation
L22 ([decisions](../decisions.md)).

Still able to stop a group from the same entry in this change, **by reading**: a malformed `PREPARE` of a known kind
(refused by the [second follow-up](#a-malformed-prepare-of-a-known-kind)) and other malformed commands of a known tag
(W127, not changed). Not traced further: `EFS_MSG_RAFT`
(`handler.c:1521`, `server_raft_host_inbox`, `raft_host.c:15114`) queues a Raft frame without this gate, and nothing at
that entry identifies the sender.

### The `floor-accepted` mutant

It is killed: 18 of 18 stands. `test_txn_retire.c` has two new checks, one while the retired record exists (`:188`) and
one after it is reclaimed (`:208`), and the mutant fails the second. From `mutants.log` in both `intel1` log archives
named on this page:

    floor-accepted: killed rc=1 ['FAIL tests/test_txn_retire.c:208: K205: and after the tombstone is reclaimed']

### Cells added

| Cell | Test | Expected |
|---|---|---|
| a row on a second shard of the coordinator's group (shards 1 and 3): any image, and a guard | `test_txn` | written before the verdict, `STALE` after it |
| the op-id receipt and the session owner row after `ABORT` and after `COMMIT` of a transaction (their captured bytes still match) | `test_txn` | `STALE`, no intent; after `ABORT` the owner row stays free for a writer |
| a late copy in the other group after `ABORT`, with the verdict's record live, retired, reclaimed | `test_txn_decision_sweep.py`, production apply | the scan for pending transactions finds the intent and `host_txn_recover_one` removes it (by `RESOLVE`; by `DROP` once reclaimed); the row keeps its bytes |

### A lane row written again for a removed file

**By reading**, not run. Needed, in order: a `utimens()` that captured an active lane with no row
(`src/meta/meta_apply/mtime.c:51`; the capture allows it, how a regular file gets there was not shown); its `COMMIT` and
`RESOLVE`; the removal of the file and the reaper's sweep of that lane; then a late copy of the `PREPARE` in the other
group. The row is absent again, so the copy matches and writes an intent. While the decision record is still stored,
recovery's `DECIDE ABORT` is answered `PROTO` and it resolves `COMMIT` (`raft_host.c:11126`): a lane row of the removed
file's generation is written. (After the record is reclaimed the intent is dropped instead.)

**Nothing was found that removes that row.** The only deletes of a lane row found are the reaper's lane sweeps
(`src/meta/meta_apply/sweep.c:214`, `:293`), driven by the removed file's reap marker, and `REAP_DONE` (`sweep.c:425`)
drops the marker without looking for lane rows. On disk: one lane row, with no size or blocks, that stays. No effect on
a call was found; the query catalog copies every lane row of a shard (`src/meta/query_catalog.c:176`), and the readers
of that copy were not traced further. The `PREPARE` kind used before this change compared the same bytes and read no verdict either, so by
reading a late first copy could do this before; a resend adds a second copy that can be late.

### The errno when `COMMIT` meets a recorded `ABORT`

**By reading**; the host rule is a unit case (`test_mtime_prepare_batch.py`), no run produced it through a mount.

* Before: the server answered `PROTO`, sent to the client as a plain error status (`rc_to_inode_status`), which the
  client reads as `EFS_ERR_IO` (`rpc_status_to_efs`) and does not retry: `utimens()` returned -1 `EIO`, times
  unchanged.
* Now: the server removes the intents and runs the change once more from a new capture, in the same request. If that
  succeeds, `utimens()` returns 0 and the times are set. If it ends `STALE` too, the server answers `BUSY` and the mount
  sends the same request again: up to 16 busy answers a round and 8 rounds (`inode_rpc.c:3709`; fewer past a caller's
  deadline; about 76 s of busy answers by the [measurement](k205-utimens-append-stopped-20261130.md)'s reading). If
  every one is busy, `utimens()` returns -1 `EBUSY`, times unchanged. POSIX expects 0 and gives `utimens()` neither
  errno.

### Checks of the follow-ups

**PASS** on `intel1` (as above), source `3291fc3b3`; `tests/faults/efsd` `4dcd31cde2c6…`, `efs-fuse` `4b41615d9f80…`.

* 9 C unit tests and 27 Python harnesses, all rc=0; the three live gate tests PASS.
* A healthy six-process cluster, `rates.py`, 10 s a cell: no `refused proposal` line in its 6 daemon logs; the only
  failed calls were 34 `EBUSY` in `utimens()` x8 ([K218](../k/K218.md)). One round: not a rate comparison.
* Mutants: 25 of 25 killed, the restored tree passed. New: the group compare turned into a shard compare, the proposal
  check removed or passing a one-byte `PREPARE`, the batch check removed, either end of the kind range moved, and the
  recovery's `DROP` not proposed (existing code: it shows the new case reaches it). The five check and range mutants
  show only a Python exception line in `mutants.log`; run again, each ends on an abort of the compiled test program,
  not a build error.
* Sanitizers: ThreadSanitizer 2 and 18 entries, AddressSanitizer with UBSan 3 and 18 entries, 0 failed. The one report
  file (`k165_drop_faults`, a ThreadSanitizer `SEGV`) comes from that harness's own mutant that proposes once per
  shard and overruns the stub's 16 slots; the harness expects it to fail, and neither is changed here.
* On the Mac: `make docs-check`, `test_code_graph.py` (15 tests).

NOTRUN: a raw unknown-kind `PREPARE` sent to a running `efsd`, RDMA, rate comparison, load, the full `make test-all`
gate.

Reproduce: unpack the commit on a Linux host as the header of
[run_utimens_followups.sh](../../../scripts/evidence/k205/run_utimens_followups.sh) says, then run it with
`bash $HOME/efs-k205/after/scripts/evidence/k205/run_utimens_followups.sh`. Raw logs (not in Git), in
`/Users/mike/efs-artifacts/k205-20261129/utimens-once-followups/`:
`intel1-utimens-followups-3291fc3b3-logs.tar.gz`, SHA-256
`df0813ed9593796113f5b99aa3b2ec8037871f262a950024bcc15768f3989aac`. `intel1` was left with no process, mount, listener
or tree of these runs.

## A malformed `PREPARE` of a known kind

Second follow-up, from the review of the check above; source `1d0c30fee` on `6380d5d56`.

**By reading**, one such request, from anything that reaches the port, stopped a metadata group on every member and
again after each restart, so no later call that needs that group was served. Now it is answered `EFS_ERR_PROTO`, nothing is appended
and the group goes on. Shown by unit cases; no such request was sent to a running `efsd`. A correct client's calls do
not change: **by reading**, what is refused is what apply stopped on before.

One decoder, `efs_txn_prepare_decode` (`include/efs/txn.h`), now serves apply (`apply_txn_cmd`), the proposal check
(`host_tag_bad`) and the batch frame check. It refuses:

* a frame shorter than the header through the key;
* a participant count of 0 or over 144, or a key length over 320;
* an unknown kind;
* an `ALLOC_INODE` `PREPARE` with a payload, or with a key that is not a shard's allocator row
  (`efs_txn_alloc_key_ok`, also used by `efs_meta_apply_alloc_prepare`).

A payload that another kind rejects passes: it is a verdict (`PROTO`) that the log advances past.

Still able to stop a group, **by reading** `src/meta` and `src/kv`:

* a well-formed `ALLOC_INODE` `PREPARE` that meets stored rows it cannot use (`efs_meta_apply_alloc_prepare` answers
  `PROTO`, which `src/meta/txn.c` turns into `UNSUPPORTED`; other raw requests could write such rows);
* any command whose apply meets a stored value that does not decode (`lsm_decode_error`, `src/kv/kv_lsm.c`);
* a `TXN_BATCH` whose command answers `TXN_FULL` or `TXN_VALUE` (`raft_host.c:3715`, `:4013`; named by the review,
  older than this change; whether a legitimate batch can reach it was not examined);
* malformed commands of other tags, and the `EFS_MSG_RAFT` entry above.

The first two depend on stored rows, which the proposal check does not see. The symlink and long-value gate of a
`PREPARE` (`efs_kv_lsm_require_reader`) answers OK, `INVAL` or an I/O error, none of which stops a group. Raw
requests that reach any of these are under L22.

#### A shard that finds no free inode number

Review question, **by reading** at `f3adf54cf`; nothing run. Verdict: no sequence of file system calls found that
reaches it, so no row is proposed.

* **Size.** An inode number has 64 bits (`common.h:168`), the low 12 naming the shard (`kv_key.h:11`, `:91`): 2^52,
  about 4.5 x 10^15, per shard. At 10^6 creates a second, all on one shard, that is about 142 years.
* **The `NOMEM` is not that end.** `alloc_next_free` answers it when 4,096 numbers in a row, from the shard's stored
  next number, are in use: a live row or a non-zero transaction version (`meta_apply/init.c:37-90`).
* **Calls do not build that run.** Each path that writes a new inode row moves the next number past it in the same
  apply: file `create()` and one-group `mkdir()` (`create.c:316`, `:709`), the hashed-directory `create()`
  (`raft_host.c:23115`, compared with the value it read), the cross-group `mkdir()` (reserved at `init.c:536-545`,
  committed by the same shard's `RESOLVE` as the new row); `mkfs` sets the root shard's (`init.c:330-346`), and a
  proposer's number is taken only at or above it (`init.c:106-135`). In `txn.c` only a `COMMIT` writes a version
  (`:2258`, `:2277`, `:2352`), so a failed or aborted `mkdir()` uses up no number. A snapshot install leaves the group's keys equal
  to the image (`kv_snap.c:765` deletes the others). The comment at `init.c:50-53` (from `42501c7fe`) also names a
  rewind after `unlink()`; no `unlink()` path writes that row now. Left: a damaged row, a raw request (L22), or a
  member whose stored shard already differs from the others (not proved impossible).
* **If it happened.** The cross-group `mkdir()` reaches the apply without a lookup first (`raft_host.c:21291`); the
  other creates only if the leader's number does not hold at apply (below). The apply writes
  nothing and does not move the applied index (`raft_host.c:3974`, `raft.c:643-647`). It does **not** mark the group
  incompatible (`raft_host.c:4013` lists `UNSUPPORTED`, `TXN_FULL`, `TXN_VALUE`); the entry is retried on later Raft
  traffic and fails the same way on every member holding the same rows. The call's wait for the apply ends `BUSY` within
  2 s (`raft_host.c:107`), as would any wait for a later index of that group; `mkdir()` does not get `ENOSPC`. No log
  line was found on this path, and the errno the mount reports after its retries was not traced.
* The other creates look the number up on the leader first (`raft_host.c:20000`, `:22982`, `:23343`) and, when the
  leader's own rows give none, fail before the log. A file `create()` or one-group `mkdir()` entry carries that number;
  on a member where it is below the stored next number or in use, the apply searches again (`create.c:219`, `:636`,
  `init.c:135`) and can answer `NOMEM` on that member alone. The mount maps `NOMEM` to `ENOMEM` (`efs_fuse/namespace.c:422`); whether the reply carries `NOMEM` that far
  was not traced.

### Checks

**PASS** on `intel1` (as above), source `1d0c30fee`; `tests/faults/efsd` `dc15ca3ef41b…`, `efs-fuse` `3d03f8dd1e8e…`.

* 19 C unit tests and 45 Python harnesses: rc=0. They are the harnesses a search found to slice the changed functions
  or to include `efs/txn.h` directly; includes through another header were not followed. `make all` built. One of them, `tests/faults/test_reduce_scan_unlocked`, first failed to build because the script named the
  wrong target; it passed when built under its own name.
* Live: the three `K205` gate tests PASS. In `rates.py` (healthy cluster, 10 s a cell) no daemon log has a `refused
  proposal` line; the only failed calls were 31 `EBUSY` in `utimens()` x8 ([K218](../k/K218.md)). A search of those
  three tests and `rates.py` finds no `mkdir`, so `test_k189_mkdir_exclusive.py` (three members, five cases, a separate
  build of the same source: efsd `a8811b82ada0…`) was run too: PASS. The one place in `src` that sends an
  `ALLOC_INODE` `PREPARE` is `host_mkdir_alloc_reserve` (`raft_host.c:21291`), called by the `mkdir()` transaction
  (`:23375`); which of the live calls went through it is not logged.
* Mutants: 38 of 38 killed, each by a failing check or an abort of the compiled test; the restored tree passed. In the
  first round the two mutants that remove the proposal check and the batch check stopped on a compiler warning, which
  tests nothing; they were rewritten to compile and all 38 run again.
* Sanitizers: the standard entries (ThreadSanitizer 2, AddressSanitizer with UBSan 3) and 18 of 20 listed entries
  passed under ThreadSanitizer, 19 of 20 under AddressSanitizer. The other three stops were in two harnesses added to
  the list for this change: under ThreadSanitizer `apply_unsupported` and `txn_apply_exact` did not compile (gcc
  refuses the fence in `apply_ring.h` under `-Werror`), and AddressSanitizer reported 24 leaks in `txn_apply_exact`,
  all allocated by the harness's own `dump_cb`. Run again with `-Wno-tsan` and with leak detection off: rc=0, no
  report. With `-Wno-tsan` ThreadSanitizer does not see ordering made by that fence.
* On the Mac: `make docs-check`, `test_code_graph.py`.

NOTRUN: a malformed `PREPARE` sent to a running `efsd`, RDMA, rate comparison, load, the full `make test-all` gate.

Reproduce as above with [run_utimens_followups.sh](../../../scripts/evidence/k205/run_utimens_followups.sh); for the
live `mkdir()` cases, in the built tree: `EFS_EVIDENCE_PORTS=18700-18799 python3 scripts/evidence/k185/gate_ports.py
tests/test_k189_mkdir_exclusive.py`. The script's unit target and sanitizer entries were corrected after this run, and
the corrected script was not run as a whole. Raw logs (not in Git), in
`/Users/mike/efs-artifacts/k205-20261129/prepare-decode/`, SHA-256:

* `intel1-prepare-decode-1d0c30fee-logs.tar.gz` `7f763808e84c6129939b6b86199b3237269c1b5add2be736a78152816d0aad0a`
* `intel1-prepare-decode-mkdir-1d0c30fee-logs.tar.gz` `f55d573e51da88146419ffce5af71804601bb942c4fbb86f474f2f2f8bf516d3`

`intel1` was left with no process, mount, listener or tree of these runs.

## Limits

One host per transport, loopback addresses, one stop position per order. No run applied a late copy on a live cluster;
the late-copy cells are unit cases or by reading.
The runs above are on devel `19229fbd3`; the merge with devel
`9a5b886d7` is [below](#on-the-merge-with-devel-9a5b886d7). NOTRUN: the after-`ABORT`
order on the before source (it has no resend), RDMA under load, RDMA sanitizers, RDMA append rates.

Raw logs (not in Git), `/Users/mike/efs-artifacts/k205-20261129/utimens-once/`, SHA-256:

* `intel1-utimens-once-tcp-logs.tar.gz` `d3d9914d252cd7d3d52ed28d98f82ae422356eee5eb84e4215876bf60317d545`
* `fcstor006-utimens-once-rdma-logs.tar.gz` `cf9509e9b759ce22007b4654e9cb47d58ea438a12019b945ed1bbb2f112f7646`
* `intel1-utimens-x8-ebusy-logs.tar.gz` `aa11e77a940c74e1799430e951452ea143fa04de18e4501bff32d14c08c74420`
* `host-scripts.tar.gz` `70cb7054e711979207459104abab98544903b3b33c39f9b9e0d71cecc2a6da7a`

Both hosts were left with no process, mount or listener of these runs, and their trees removed.
