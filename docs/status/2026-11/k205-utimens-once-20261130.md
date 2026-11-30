# K205: `utimens()` no longer waits 30 s for a stopped group leader (Nov 30)

Item [K205](../k/K205.md), the `utimens()` half of the
[stopped `utimens()` and `O_APPEND` measurement](k205-utimens-append-stopped-20261130.md). The `O_APPEND` half is not
changed here.

**Verdict: PASS for `utimens()` in the forced order, TCP and RDMA.** With the member that leads the other group stopped
while it holds the first change forwarded to it, `utimens()` returned 0 in 0.57 to 0.97 s on TCP and 0.58 to 0.90 s on
RDMA (9 of 9 runs; on the earlier source 30.09 to 30.11 s, 9 of 9). POSIX expects 0, and the new times on disk; a new
mount read them. `O_APPEND` `write()` still returns -1 `EIO` after 30 s in this order (not changed).

**Not passed, and not caused by this change:** 8 processes calling `utimens()` on 8 files through one mount of a healthy
cluster get -1 `EBUSY` on both sources ([below](#a-healthy-cluster-returns-ebusy-to-concurrent-utimens)).

## What changed

On disk: a regular file's `utimens()` writes two new `PREPARE` kinds into the Raft log, `EFS_TXN_EXCL_VALUE_ONCE` (14)
and `EFS_TXN_GUARD_VALUE_ONCE` (15) ([include/efs/txn.h](../../../include/efs/txn.h)). **Freshly formatted cluster
only.**

A member that meets a `PREPARE` kind it does not know now stops the group. Before this change it did not:
`efs_txn_apply_prepare`'s default case returned `EFS_ERR_PROTO`, which apply records as the answer to that `PREPARE`
and moves past. The default case now returns `EFS_ERR_UNSUPPORTED` (`src/meta/txn.c:1199-1202`; that return value is
tested by `test_txn`). What apply then does is **by reading**, not run: `src/server/raft_host.c:3993-3995` keeps the
code as the entry's result (`apply_txn_batch_cmd` returns it at once for a batch, `:3734-3736`), and `:4032-4040` calls
`host_mark_incompatible` and returns: the applied index does not move and the group is not served. A binary built
**before** this change still records `PROTO` for kinds 14 and 15 and goes on; nothing here can change that, and no
store format version was raised. The proposal-time check of W140 does not look at the `PREPARE` kind.

Why the new kinds may be sent a second time when the old ones may not:

| A copy of the `PREPARE` applies | In the group that holds the inode (the transaction's coordinator) | In the other group (lane rows only) |
|---|---|---|
| before the transaction's decision | writes the intent, as before | writes the intent, as before |
| after the decision, `RETIRE`, or under the reclaim floor | refused `STALE`, nothing written | accepted only if the row still has the captured bytes and the new value raises its sequence number; after `COMMIT` it cannot match |

For that, the transaction id is drawn until the coordinator shard is the inode's shard (at most 4096 draws, then
`EBUSY`; about two draws on average with two groups). The one new answer path: a resent copy in the other group may
write its intent after recovery has recorded `ABORT`; the `COMMIT` is then refused, the server resolves `ABORT` and
captures once more (a second such refusal is `EBUSY`).

Two cells that remain, **by reading**, not seen in a run: a late first copy in the other group after `ABORT` leaves an
intent until recovery drops it; a copy for a lane that had no row at capture, applied only after `COMMIT`, `RESOLVE` and
the file's removal, could write a row of the removed file's generation. The second needs a proposal of the old leader to
apply after all of those.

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
allowed in-flight depth); that a call fails `EBUSY` when it is full was found in no K row, decision or known-error entry.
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

## Limits

One host per transport, loopback addresses, one stop position per order. The late-copy cells above are by reading.
The runs above are on devel `19229fbd3`; the merge with devel
`9a5b886d7` is [below](#on-the-merge-with-devel-9a5b886d7). NOTRUN: the after-`ABORT`
order on the before source (it has no resend), RDMA under load, RDMA sanitizers, RDMA append rates.

Raw logs (not in Git), `/Users/mike/efs-artifacts/k205-20261129/utimens-once/`, SHA-256:

* `intel1-utimens-once-tcp-logs.tar.gz` `d3d9914d252cd7d3d52ed28d98f82ae422356eee5eb84e4215876bf60317d545`
* `fcstor006-utimens-once-rdma-logs.tar.gz` `cf9509e9b759ce22007b4654e9cb47d58ea438a12019b945ed1bbb2f112f7646`
* `intel1-utimens-x8-ebusy-logs.tar.gz` `aa11e77a940c74e1799430e951452ea143fa04de18e4501bff32d14c08c74420`
* `host-scripts.tar.gz` `70cb7054e711979207459104abab98544903b3b33c39f9b9e0d71cecc2a6da7a`

Both hosts were left with no process, mount or listener of these runs, and their trees removed.
