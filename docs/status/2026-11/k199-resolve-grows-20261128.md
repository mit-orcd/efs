# K199 step 2: a large commit applies instead of being refused (Nov 28 2026)

Verdict: **PASS on intel2 at `7368d3bde` (devel `595b1266d`, wave 148, merged): a directory rename and an
expiry-policy create into a deep one-shard chain succeed, the group keeps applying, and a group that the old build
stalled, or that step 1 halted, applies the entry after a restart. The [follow-ups after
review](#follow-ups-after-review) PASS at `fee32c4ba` (devel `af91becf4`, wave 149, merged). The stack frame test passes
under gcc 14, and under gcc 11 by the reviewer's run on `78abe43a2` (tech lead, node9900); under gcc 15 (amd, before
wave 148 was merged) it fails, as it does on devel there. NOTRUN: full gate by this session, TSan, ASan, Python 3.9
execution (changed scripts only parsed under 3.9.6, except the append test, which ran), RDMA.** Row
[K199](../k/K199.md). Branch `claude/k199-resolve-paging`, on top of
[step 1](k199-apply-halt-20261128.md) (`7336a2e07`, on devel as `e05447ac8`).

## What an application sees

| call | before wave 147 (`3fb2b260d`) | step 1 (devel `e05447ac8` to `595b1266d`) | this change |
|---|---|---|---|
| `rename()` of a directory, new parent 38 deep, all on one metadata shard | `EBUSY`; the group applies nothing more | `EOVERFLOW` above 8 ancestors on a shard | succeeds (measured up to 143 deep) |
| the same, 144 deep | not run | `EOVERFLOW` | `EOVERFLOW` (more than 144 directories to guard) |
| `mknod()` under a folder expiry policy, 20 deep on one shard | stall | `EOVERFLOW` above 3 | succeeds (measured up to 144 deep) |
| the same, 145 or 150 deep (one shard or many) | `EIO`, then a mount that creates nothing ([step 1](k199-apply-halt-20261128.md#what-an-application-can-do-to-devel), 150 deep) | `EOVERFLOW` | `EOVERFLOW`; 21 times in a row, the mount keeps working |
| a group already stalled by the 38-deep rename | stays stalled over restarts | halts with a log line | after a restart on this build, also after step 1 had halted it: the rename is there, `mkdir()` works, replicas identical |

So step 1's statement that recovery needs a fresh format does not hold for this build: the same stores were stalled
by `3fb2b260d`, started on devel `595b1266d` (all three members logged the halt) and then on this change, which applied
the entry. `595b1266d` and this change speak protocol 7 and `3fb2b260d` speaks 6, so `efs-mgmt` and the mounts are
restarted from the new build together with the servers.

The old server stalled; it could not apply part of such an entry (by reading `3fb2b260d`). A full accumulator sets an
error that nothing clears, and `efs_txn_resolve` returns it before its one batch write. What the same entry had already
staged (publication stage commits, earlier commands of a `TXN_BATCH`) sits in the apply scope: `host_apply` returns
`ENOMEM` and ends the scope without the cursor, which discards all of it, and the same index is retried. So a stalled
store holds nothing of that entry.

POSIX lists no `EOVERFLOW` for `rename()` or `mknod()`; the server already answered it there on devel.

## How

- One RESOLVE still builds **one batch**; it grows on the heap in blocks of 48 items, and the first block is in the
  accumulator as before. Nothing is written during the scan, versions and folds are computed as before, and the whole
  entry commits atomically with its cursor. Paging was not used: `host_apply` counts most RESOLVE errors as applied,
  so an error on a later page could have committed half a commit.
- Failures stay apart. A failed allocation while growing is `ENOMEM`: nothing is written, the same entry is retried.
  An entry that writes more than one apply takes (32,768 keys / 64 MiB), or a record value over the record bound,
  halts the group with a line naming the entry, tag, txid, shard and which of the two. The apply scope itself now
  answers "never appliable" at its ceiling (it answered `ENOMEM`, retried for ever); this holds for every entry type.
  No caller could have recovered from that `ENOMEM`: the failure was already sticky for the scope.
- The server counts every PREPARE it builds, per transaction, and refuses the 8,193rd with `EOVERFLOW` before any
  decision (32,768 keys / at most 4 keys per record). No decision site needs its own check.
- Both ancestor-per-shard refusals and their constants are gone. The **144** bound stays: the guard list holds one
  entry per directory on the walk in a 144-entry array, and a transaction's participant list (in every PREPARE, one
  count byte) holds 144 shards, which a chain on distinct shards fills.
- A retained create whose refusal cannot be recorded now answers why it could not be recorded, so the client keeps
  resending; before, the application got `EOVERFLOW` while the file could still appear later. The simulator counts an
  entry that can never apply as not applied.
- No wire change beyond step 1's `CREATE_REFUSAL` verdict byte. A `CREATE_REFUSAL` entry with a verdict byte above 2,
  a wrong length or a shard of another group now halts the group: it answered `EFS_ERR_PROTO`, which `host_apply` counts
  as applied, so the log moved on with no receipt (also on devel). An `EXPIRY_RENEW` entry with a wrong length or for the
  other group's inode halts the same way, for the same reason; no build writes that entry (by reading: the renewal request
  runs as a transaction, and the request path answers a malformed one with `EFS_ERR_INVAL`).

## Did anything else depend on 48?

By search of `src` and `include`: the constant was used by the accumulator's three arrays, the two capacity tests in
it, the halt line and one comment. A RESOLVE command carries no item count; a snapshot carries records, not batches;
the accumulator stays on the heap (`tests/test_txn_stack_frames.py` refuses an on-stack one). No reference to the removed
names or halt wording is left outside `docs/archive` and the generated graph.

One more user came with step 1: a compile-time assert in `src/meta/append_plan.c` that an append completion's records
on one shard (12 images and 2 owner records, 43 items) fit the 48. It is **removed, no longer needed**: there is no
per-shard capacity left, and the whole completion is small by its own run-time checks: at most `EFS_META_LANES` + 4 +
`EFS_META_APPEND_COMPLETE_MAX` captured records, one more when it closes the file (77 in all, `EFS_ERR_INVAL` above
that), plus at most two owner records added once per transaction: under 80, against 8,192. The run-time check of 12
images per shard protected only that capacity (by reading: nothing after it holds a per-shard array) and is removed too;
`tests/test_append_images_one_shard.py` prepares and commits 13 images of one shard. K194 (wave 148) adds no records to
a transaction (its author, by reading).

## The ceiling in operator terms

| | records of one transaction | keys in its commit |
|---|---|---|
| largest operation today (expiry-birth create, 144 directories; by reading) | about 300 | about 610 |
| publication of a full set (512 stages, at most 28 keys each; by reading) | 513 | at most about 14,400 |
| refused before the decision | more than 8,192 | |
| apply halts | | more than 32,768, or 64 MiB |

No operation reaches the 8,192-record refusal; only a unit test does. The count assumes one thread stages one
transaction (by reading) and keeps four transactions per thread; a publication resend repeats its txid and restarts
its count. It counts 4 keys per record. A publication stage writes more (at most 28, by reading), so for publications
the bound is the fixed set size of 512 stages: a compile-time assert keeps 513 × 28 under the 32,768 keys, and the apply
halt remains behind it. 8,192 records of the largest size at 4 keys also fit 64 MiB (compile-time assert); the byte
ceiling is not asserted for publications.
Memory: the accumulator takes about 5 KB per item, so about 3 MB for 610 and 165 MB at the ceiling.

## Apply time

The group's apply runs on the pump thread under the host lock, so a commit holds the group for this long. intel2,
devel `595b1266d` against `7368d3bde`.

**In a cluster**: time inside `host_apply` for the call's largest RESOLVE entry, 3 runs of 3 members (median, range;
ms):

| call | devel | this change |
|---|---|---|
| rename, depth 1 | 0.60 (0.39-0.82) | 0.58 (0.33-0.72) |
| rename, depth 8 | 0.47 (0.29-0.67) | 0.60 (0.44-0.69) |
| rename, depth 143 (144 guards) | refused | 0.87 (0.72-0.94) |
| expiry create, depth 1 | 0.71 (0.55-0.85) | 0.75 (0.58-0.83) |
| expiry create, depth 3 | 0.65 (0.57-0.89) | 0.71 (0.55-0.94) |
| expiry create, depth 144 | refused | 2.9 (2.5-3.2) |

Each run has its own shard layout, so entries of the "same" call differ in size between builds; these figures do not
resolve a difference for ordinary calls.

**Unit level** (`resolve_bench.c`: one committed RESOLVE on an LSM store without sync, 400 rounds, 4 runs; range of
the run medians, and of the run p99s, µs):

| RESOLVE | devel median (p99) | this change median (p99) |
|---|---|---|
| ordinary, 14 items | 35 (66-88) | 25-36 (61-74) |
| 46 items | 153-170 (266-285) | 154-168 (275-303) |
| rename, 144 guards, 168 items | refused | 1,161-1,173 (1,836-1,876) |
| expiry create, 580 guards, 613 items | refused | 1,155-1,215 (3,550-7,219) |

Each case runs on the same store after the ones before it and includes what earlier rounds left, so only the two
columns of a row compare. The largest legitimate transaction could not be applied before; here it takes 2.9 ms in a
cluster, and 1.2 ms at the median in the benchmark with a p99 up to 7.2 ms.

## Environment and build

intel2, one host, 3 members and FUSE mounts over TCP loopback, ports 18800-18899, xfs on `/home`, buffered I/O, 8
CPUs, 15 GiB, kernel `6.12.0-211.67.1.el10_2`, gcc 14.3.1, Python 3.12.15, no other EFS process of the account at the
start; default store quota of the test harness. Source by `git archive` of `7368d3bde`, with `595b1266d` (step 1 and
K194) and `3fb2b260d` trees for comparison and recovery (their `scripts/evidence/k199` from `7368d3bde`). sha256 of
`efsd`: this change `6c964d4b...`, devel `fdda19f3...`, `3fb2b260d` `e907e698...` (all binaries in
`binaries.sha256`).

## Reproduce

```sh
make -j8 efsd efs-fuse efs-mgmt libefs.a tests/faults/efsd tests/faults/symlink-replay-client
```

Each line of [`deep_rename.py`](../../../scripts/evidence/k199/deep_rename.py) starts a cluster, stops it and removes
it; set `TMPDIR` to a scratch directory and `K199_PORT_BASE=18800` to confine ports.

```sh
K199_RESTART=1 python3 scripts/evidence/k199/deep_rename.py 143
```

```sh
K199_RESTART=1 python3 scripts/evidence/k199/deep_rename.py 144 --expiry-create
```

```sh
K199_REPEAT=20 python3 scripts/evidence/k199/deep_rename.py 150 --expiry-create
```

```sh
K199_SPREAD=1 K199_REPEAT=20 python3 scripts/evidence/k199/deep_rename.py 150 --expiry-create
```

Recovery: copy `scripts/evidence/k199` into a built `3fb2b260d` tree and run it there, with a built tree of this change
as `../head`.

```sh
python3 scripts/evidence/k199/deep_rename.py 38 --recover-with ../head
```

Recovery through step 1: the same in a `3fb2b260d` tree, with a built `595b1266d` tree as `../step1`.

```sh
K199_HALT_FIRST=../step1 python3 scripts/evidence/k199/deep_rename.py 38 --recover-with ../head
```

Live apply times: on a copy of each tree run [`apply_time.py`](../../../scripts/evidence/k199/apply_time.py) `COPY`,
rebuild `tests/faults/efsd`, then run `deep_rename.py` in the copy with `EFS_RAFT_OBS=1 K199_TIMES=1`. Benchmark: the
build lines are at the top of [`resolve_bench.c`](../../../scripts/evidence/k199/resolve_bench.c).

Units: make and run `tests/test_{txn,kv_lsm,kv_lsm_concurrent,snap_import_pump,snap_import_host,append_transaction,expiry,meta_apply,pub_stage,txn_retire,sim,session_fence_guard,txn_resolve_faults}`;
then every `tests/test_*.py` that mentions `csrc`, `tests/mkdir_alloc_claim_gate.py` and
`tests/test_txn_stack_frames.py` (all after `make libefs.a`). The other tests that read the changed sources (67; after
the `make` line above), `test_b6_unavailable.py` once with `EFS_B6_MODES=down` and once with `refuse`:

```sh
grep -lE 'raft_host\.c|meta/txn\.c|kv_lsm\.c|sim_txn\.c|common\.[ch]|efs/(txn|kv|kv_lsm|common)\.h' tests/*.py | xargs grep -L csrc
```

Daemons: `tests/posix/posix_expiry.py --private`,
`tests/test_expiry_policy_live.py`, `tests/test_k184_create_stale.py`, `tests/test_k192_mknod_burst.py`,
`tests/test_k189_mkdir_exclusive.py`, `tests/test_k154_prepared_retry.py unlink` and `rmdir`,
`tests/test_k189_commit_aborted.py unlink`, `tests/test_k189_name_matrix.py root nested --families-ab`,
`tests/test_k126_rename_guard.py`, and `tests/test_k188_held_append.py` three times, with the arguments `rewrite`,
`cut` and `open closed stale-cut lost relen held`.

## Results

On intel2 at `7368d3bde`:

| check | result |
|---|---|
| 13 unit binaries; 236 `csrc` tests; `mkdir_alloc_claim_gate.py` | pass |
| the 67 other tests reading the changed sources (B6, K22, K163, K168 and the frame test among them) | pass |
| the 13 daemon runs listed under Reproduce (the name matrix 36/36; the three K188 held-append runs) | pass |
| live: rename 38, 143 (restart) and 144; create 20, 143, 144 (restart), 145, 150 one shard and spread | as in the first table |
| live: `3fb2b260d` 37 deep works, 38 deep stalls; restart on this change, directly (1 run) and after devel `595b1266d` halted on it (3 runs, all three members) | applied, replicas identical |
| live: devel `595b1266d`, rename 9 deep and create 4 deep | `EOVERFLOW` (step 1's refusals, gone here) |

The unit tests of this change are in the first row:

| test | what it asserts |
|---|---|
| `test_k199_resolve_grows` (in `test_txn`) | 300 exclusive records and 600 guards, COMMIT and ABORT: one batch each, versions bumped from current, no record left |
| `test_k199_resolve_halt` (in `test_snap_import_pump`) | 600 records apply and stay over restarts; a batch of 32,968 records and a RESOLVE of 32,769 halt with the cause, nothing applied; 208 allocations of a 100-record apply each failed once (all that grow the batch among them): retried, nothing half-applied, 101 needed the store reopened (as on devel after a failed commit) |
| `test_namespace_bounds.py` | the 8,193rd PREPARE of a transaction is `EOVERFLOW`; interleaved transactions keep their counts |
| `test_kv_lsm` | a batch past the key or byte ceiling is the never-appliable error and commits nothing |

**Frames, gcc 14** (`-fstack-usage`, bytes, devel `595b1266d` to this change): `res_cb` 10,736 to 11,056 (limit
12,288), `host_apply` 352 to 416; `host_report_once` 24,568, `host_resolve_caught_up` 21,744 and
`host_pub_unit_commit` 11,648 on both.

**Frames, gcc 15** (amd, `9b8b7bae4` with devel `e05447ac8`, before wave 148). The limits were measured with gcc 11.
Under gcc 15 the test fails on devel and here: `host_put_orphan_pass` 8,208 and `server_raft_host_mkdir` 29,256 bytes
on both; `host_report_once` 31,704 on devel and 38,360 here, over its 26,624. The difference is inlining: here gcc 15
puts `host_resolve_caught_up` (22,256 on devel) into `host_report_once` and keeps `host_pub_unit_commit` (11,696) out
of line, on devel the other way round. gcc 15 has not seen the merged head and is not part of K199;
gcc 11, which the gate hosts build with, passed on `78abe43a2` in the review (tech lead, node9900). The other checks of
that run passed too (235 `csrc` tests, 66 of the 67 others, the daemon and recovery runs).

Runner mistakes in the raw logs, not failures: `test_txn_batch_apply BUILD FAIL` in the unit summary (it is a Python
test, which passes in the Python list); `## rest rc=1` in `all.out` (the runner's last command counts leftover mounts,
none); `*.old-harness.log` in the recovery logs (the script then checked the new servers with the old tree's
`efs-mgmt`, which speaks protocol 6; the script now switches tools with the server, as committed after `7368d3bde`,
and only the recovery cases were run again; the three through step 1 also had the timeout diagnostics of the committed
script).

## Follow-ups after review

On top of `78abe43a2`: the 12-images check is gone, a malformed `CREATE_REFUSAL` or `EXPIRY_RENEW` halts the group, and
the limit of the per-thread record count is written down as a `shortcut:` comment. intel2, gcc 14.3.1, no kernel errors in the final
run's last 20 minutes. `ee0eddbe6` differs from `b111563a3` by one `noinline` on `host_resolve_caught_up`, which was
tried and dropped (gcc 15 frames fail on devel too and are not part of K199).

| source | check | result |
|---|---|---|
| `ee0eddbe6` | 13 unit binaries; 236 `csrc` tests; `mkdir_alloc_claim_gate.py`; the 68 other tests reading the changed sources (the frame test and the new test among them) | pass |
| `ee0eddbe6` | daemon: `test_k184_create_stale.py`; `test_k188_held_append.py` three times | pass |
| `b111563a3` | rebuild; frame test; 13 unit binaries; 236 `csrc` tests; `test_k184_create_stale.py`; K188 `rewrite`; the new test | pass |
| `fee32c4ba` (devel `af91becf4` merged) | build; frame test; `mkdir_alloc_claim_gate.py`; 13 unit binaries; 237 `csrc` tests; 63 of the 68 other reading tests (the five cluster ones not rerun); `test_k184_create_stale.py`; K188 `rewrite` | pass |
| the same, with the `EXPIRY_RENEW` line put back to `EFS_ERR_PROTO` | `test_txn_apply_exact.py` | fails as expected (`renew truncated`: the entry counts as applied) |

`test_txn_apply_exact.py` now also drives the production `CREATE_REFUSAL` and `EXPIRY_RENEW` branches: with the DECIDE
and `TXN_RETIRE` cases, 668 malformed entries halt the group with the store unchanged; a valid refusal is recorded and a
well-formed renewal of a missing inode advances the log. `test_append_images_one_shard.py` failed on the code before
the change (13 images refused) and passes with it. Reproduce with the commands under Reproduce plus
`python3 tests/test_append_images_one_shard.py`; add `|append_plan\.c` to the `grep` pattern there to get the 68. By
reading, the arrays of the production append operations count records over the whole transaction (none per shard) and
refuse past their end, and no server path calls the multi-offset completion. Not run on these commits: live deep rename
and expiry create, recovery, benchmarks, full gate, gcc 11, TSan, ASan, RDMA. Under Python 3.9 the append test ran
(Mac, 3.9.6, at `b111563a3` plus comments); the other changed tests were only parsed.

## Limits

- The "value over the record bound" halt is **untested**: a PREPARE bounds a value to 4,095 bytes and the folds write
  bounded buffers, so no stored record reaches it.
- A halt on the apply ceiling by an entry other than a RESOLVE was not run.
- By reading, not run: the metadata submit request logs a frame after checking its tag (and a `TXN_BATCH` frame), so a
  sender that puts a malformed `CREATE_REFUSAL` on it halts that group, as a malformed `DECIDE` or `TXN_RETIRE` already
  does. No build of this tree sends one. A malformed `EXPIRY_RENEW` request is answered and never logged.
- One run is unexplained. Of five runs of the recovery through step 1 on this head, one gave up after 30 s waiting for
  all three members to log step 1's halt; this change's server had not been started yet, and the member logs of that run
  were not kept, and no recovery was attempted in it. In the other four all three logged it (the last three with a
  script that prints each member's state on that timeout), and those three recovered. The wait is on devel's build.
  Cause unknown (`d38halted.timeout.log`).
- Allocation failures were injected at `calloc` only, and not under ASan.
- `test_snap_import_pump` takes 2.8 s on intel2 (1.6 s without this change, measured before wave 147; budget 5 s).
  `test_kv_lsm` takes 5.4 s on intel2, over its 5 s budget row, as the build without this change did.

Raw logs (not in Git): `/Users/mike/efs-artifacts/k199-step2-20261128/`, `SHA256SUMS` sha256
`b6ffc1fa4be4f246e5c71720e23cfebc592a323cee36bbc3bd0319e1aa3d8f31`. The run on `7368d3bde` is under
`logs/intel2-7368d3bde/` with its runner scripts, which only confine ports and run the lists above (`run.sh` names the
phases); the follow-up runs are under `logs/intel2-followups-ee0eddbe6/` (with `all.sh`) and
`logs/intel2-followups-b111563a3/`; the run on `fee32c4ba` under `logs/intel2-followups-fee32c4ba/` (with `all.sh`;
`first-attempt-timeout.txt` is a first attempt whose ssh connection to intel2 timed out before anything ran there). The
other folders under `logs/` are earlier runs of this change (amd, and intel2
before waves 147 and 148), superseded except for the gcc 15 frames.
