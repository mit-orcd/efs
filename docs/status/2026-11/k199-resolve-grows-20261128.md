# K199 step 2: a large commit applies instead of being refused (Nov 28 2026)

Verdict: **PASS on intel2: a directory rename and an expiry-policy create into a deep one-shard chain succeed, the
group keeps applying, and a group that the old build stalled applies the entry after a restart. NOTRUN: full gate,
gcc 11 frames, TSan, ASan, Python 3.9 execution (changed scripts only parsed under 3.9.6), RDMA.** Row [K199](../k/K199.md). Branch
`claude/k199-resolve-paging`, on top of [step 1](k199-apply-halt-20261128.md) (`7336a2e07`); old build compared:
devel `3fb2b260d`.

## What an application sees

| call | devel `3fb2b260d` | step 1 | this change |
|---|---|---|---|
| `rename()` of a directory, new parent 38 deep, all on one metadata shard | `EBUSY`; the group applies nothing more | `EOVERFLOW` above 8 ancestors on a shard | succeeds (measured up to 143 deep) |
| the same, 144 deep | not run | `EOVERFLOW` | `EOVERFLOW` (more than 144 directories to guard) |
| `mknod()` under a folder expiry policy, 20 deep on one shard | stall | `EOVERFLOW` above 3 | succeeds (measured up to 144 deep) |
| the same, 145 or 150 deep (one shard or many) | `EIO`, then a mount that creates nothing ([step 1](k199-apply-halt-20261128.md#what-an-application-can-do-to-devel), 150 deep) | `EOVERFLOW` | `EOVERFLOW`; 21 times in a row, the mount keeps working |
| a group already stalled by the 38-deep rename | stays stalled over restarts | halts with a log line | after a restart on this build: the rename is there, `mkdir()` works, replicas identical |

So step 1's statement that recovery needs a fresh format does not hold for this build. A group halted by step 1 was
not restarted on it (same stores, nothing of the entry written; by reading it applies too).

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
- No wire change beyond step 1's `CREATE_REFUSAL` verdict byte.

## Did anything else depend on 48?

By search of `src` and `include`: the constant was used by the accumulator's three arrays, the two capacity tests in
it, the halt line and one comment. A RESOLVE command carries no item count; a snapshot carries records, not batches;
the accumulator stays on the heap (`tests/test_txn_stack_frames.py` refuses an on-stack one). No reference to the removed
names or halt wording is left outside `docs/archive` and the generated graph.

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

The group's apply runs on the pump thread under the host lock, so a commit holds the group for this long.

Live, time inside `host_apply` for the call's largest RESOLVE entry, TCP loopback, 3 runs of 3 members
(median, range; ms):

| call | devel | this change |
|---|---|---|
| rename, depth 1 | 0.39 (0.30-0.69) | 0.62 (0.52-0.80) |
| rename, depth 37 | 0.49 (0.35-0.55) | 0.36 (0.28-0.55) |
| rename, depth 143 (144 guards) | cannot apply | 0.76 (0.67-0.80) |
| expiry create, depth 1 | 0.73 (0.36-0.83) | 0.80 (0.41-0.89) |
| expiry create, depth 144 | cannot apply | 2.9 (2.4-3.2) |

Each run has its own shard layout, so entries of the "same" call differ in size between builds; the live figures do
not resolve a difference for ordinary calls. The benchmark does the same sequence on both builds
(`resolve_bench.c`, LSM store without sync, 400 rounds, 4 runs; range of the run medians, µs):

| RESOLVE | devel | this change |
|---|---|---|
| 14 items | 25-35 | 31-36 |
| 46 items | 156-172 | 158-170 |
| 168 items (144 guards) | refused | 1,136-1,173 (p99 about 1,850) |
| 613 items (591 records) | refused | 1,124-1,199 (p99 3,100-7,300) |

Only the two columns of one row compare. Each case runs on the same store after the ones before it, so its times
include scanning what earlier rounds left (deletions, compaction): the 613-item row is no slower than the 168-item row
for that reason, and neither is a commit cost on its own. The cost of the largest commits in a cluster is the live
table above (0.76 ms and 2.9 ms).

## Environment and build

intel2, one host, 3 members and FUSE mounts over TCP loopback, ports 18800-18899, xfs on `/home`, buffered I/O,
8 CPUs, 15 GiB, kernel `6.12.0-211.67.1.el10_2`, gcc 14.3.1, Python 3.12.15.

- Live runs and live apply times: sources of `01083973e`, scripts of `753f58f1c`.
- Unit tests, daemon tests, benchmark table, frames: `abb391fd7` (all 2,497 files under `src include tests scripts
  Makefile` compared by sha256). Between the two only the accumulator's member order and its free loop changed.
- `f68bfa204` adds only the publication compile-time assert. Rebuilt (`efsd`, `libefs.a`) and re-run on it: the 13
  unit binaries, the 235 `tests/test_*.py` that mention `csrc`, `mkdir_alloc_claim_gate.py` and the frame test; all
  pass. On the same sources, a second build (`efsd` `81d24f1b...`): the 67 other tests that read the changed sources;
  all pass.
- sha256, this change: `efsd` `1b2a5e9c...`, `efs-fuse` `c3c800fb...`, `tests/faults/efsd` `75ce4036...`; devel:
  `db217857...`, `808c3ab2...`, `250aac3c...`.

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

Recovery: copy `scripts/evidence/k199` into a built devel tree and run it there.

```sh
python3 scripts/evidence/k199/deep_rename.py 38 --recover-with ../head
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
`tests/test_k126_rename_guard.py`.

## Results

| check | result |
|---|---|
| 13 unit binaries; 235 `csrc` tests; `mkdir_alloc_claim_gate.py` | pass |
| 67 other tests reading the changed sources (A6, B6, K22, K163 and K168 among them) | pass |
| the 9 daemon runs above, and the name matrix 36/36 | pass (expiry POSIX 120 s, K126 70 s, others 6-30 s) |
| `test_k199_resolve_grows` | 300 exclusive records and 600 guards, COMMIT and ABORT: one batch each, versions bumped from current, no record left |
| `test_k199_resolve_halt` | 600 records apply and stay over restarts; a batch of 32,968 records and a RESOLVE of 32,769 halt with the cause, nothing applied; 208 allocations of a 100-record apply each failed once (all that grow the batch among them): retried, nothing half-applied, 101 needed the store reopened (as on devel after a failed commit) |
| `test_namespace_bounds.py` | the 8,193rd PREPARE of a transaction is `EOVERFLOW`; interleaved transactions keep their counts |
| `test_kv_lsm` | a batch past the key or byte ceiling is the never-appliable error and commits nothing |

Two lines in the raw logs look like failures and are runner mistakes: `test_txn_batch_apply BUILD FAIL` in a unit
summary (it is a Python test, which passes in the Python list), and `test_k189_name_matrix rc=2` (run without its
shape arguments; the run listed above passes).

Frames (gcc 14 `-fstack-usage`, changed `.c` files, devel to this change, bytes): `res_cb` 10736 to 11056,
`efs_txn_drop` 11632 to 11648, `host_apply` 336 to 416, `host_prep_raw_pack` 64 to 112, `host_prep` 9264 to 9232,
`host_prep_async` 9216 to 9232, `host_ug_pin` 12144 to 12128; `res_add_put` 560 with its helper inlined;
`efs_txn_resolve` unchanged.

## Limits

- The "value over the record bound" halt is **untested**: a PREPARE bounds a value to 4,095 bytes and the folds write
  bounded buffers, so no stored record reaches it.
- A halt on the apply ceiling by an entry other than a RESOLVE was not run.
- Allocation failures were injected at `calloc` only, and not under ASan.
- `test_snap_import_pump` takes 2.8 s (devel 1.6 s; budget 5 s). `test_kv_lsm` takes 5.3 s on intel2 on both builds,
  over its 5 s budget row.

Raw logs (not in Git): `/Users/mike/efs-artifacts/k199-step2-20261128/`, `SHA256SUMS` sha256
`023c52ece9a72f2fc7a0f93a6d80c6cfeeb9fa537f99386aca3d9cb043a8d702`. `portrun.py`, `live.sh`, `d.sh` and `units.sh`
there, and `confine.py` and `rest.sh` under `logs/final-f68bfa204/`, only confine ports and run the lists above.
`rest-run/rest/summary-fast` has one `rc=5` for `test_stage3_h_correlation` (the wrapper passed a relative path); it
passes in `summary-live`.
