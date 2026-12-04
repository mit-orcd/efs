# txnbatch piece 1: unlink by transaction proposes its PREPAREs as one batch (Dec 4)

Coordinator's serial-wait review, piece 1 of 4 (`host_unlink_txn`). Performance work, not an alpha gate. **Verdict: PASS
for the count (0 serial PREPARE waits and 1 batch wait per flush per group, from 4 to 5 serial waits; 1 quorum read per
raft group, from 2 for the parent's group) and for the behaviour checks on amd. Stack frame (coordinator's ruling,
option (b) form 1): the PREPARE phase moved to a `noinline` helper that owns the cohort, so `host_unlink_txn` keeps its
devel frame; no existing row in `tests/test_txn_stack_frames.py` rises.**

Tested source: branch `claude/txn-prepare-batch-680920`, code at `2fa19cff1` on devel `6166005c2` (first round at `fb3e18fcb`, before the helper). Baseline: devel
`6166005c2`. Host: amd (32 cores, Python 3.14, gcc 15.2), shared with another agent's sanitizer run (named per run below).

## What changed (`src/server/raft_host.c`)

- `host_unlink_txn` proposes every PREPARE (dentry drop values, dseq bump, dir-lane stamp, op-id receipt, parent
  delta, expiry rows, inode row delta or EXCL delete, reap marker) into one `host_command_cohort` with a reference, ends
  it, and waits once with `host_wait_refs`, as `server_raft_host_mkdir` does. Then, unchanged in order: `host_ug_pin`,
  `host_still_local`, DECIDE (`host_txn_commit` / `host_txn_commit_ex`), RESOLVE. A refused PREPARE (the wait's verdict)
  or a failed proposal goes to `host_drop_parts`, which drops by txid on every part, as before.
- The op-id step is counted only when the request has an op-id (`host_has_opid`); the dentry drop counts the 0, 1 or 2
  values it proposes. The `prefs` array allocates 12; at most 9 PREPAREs are reachable in one call (an expiry call
  has no op-id receipt, and the lane stamp and the parent delta never occur in the same call).
- New functions: `struct host_unlink_prep` (pointers to the caller's locals, no keys or values copied) and
  `static __attribute__((noinline)) int host_unlink_txn_prepare(const struct host_unlink_prep *)`, which owns the
  `host_command_cohort` and the `prefs` array, proposes every PREPARE, ends the cohort and waits with `host_wait_refs`,
  and returns the rc. `host_ug_pin`, `host_still_local`, the drop (`host_drop_parts`, `host_aborted_busy`), DECIDE and
  RESOLVE stay in `host_unlink_txn`, in their places.
- A covered mask local to the call: the parent's group is read once (before, the inode's group was compared only with
  the dentry's group and was read a second time when it was the parent's group). Nothing is carried across a
  proposal or a retry (K121).
- `host_prep_value` takes a reference and `host_dent_drop_prep` takes references and a count; every other caller passes
  `NULL` and proposes and waits as before: `host_dir_migrate_txn`, `host_expiry_update_txn`, `host_expiry_policy_txn`,
  `host_hashed_create_txn`, `server_raft_host_rmdir`, `server_raft_host_link`, `server_raft_host_rename_at`.
- A participant group this member does not host: the cohort proposes it through `host_propose_mode` ->
  `host_propose_impl`, which finds no local raft and returns `host_remote_cmd`'s rc, the leader's submit verdict, after
  the same `host_forward_refused` check; the old `host_propose_wait` used the same `host_remote_cmd` for such a group.
  A refusal is therefore the proposal's error and goes to the drop; `host_apply_rc` answers OK only for an entry that
  the leader already accepted. A forwarded entry is proposed alone, outside the shared log hold (cohort flush rule).
- Unchanged: `host_unlink_impl` (off limits for this piece) still does its own reads before it calls
  `host_unlink_txn`, so a call still reads the groups there and again here.

## What a program sees

`unlink(2)` of a name whose file has two links (the handler takes the transaction): it returns 0 as before and the other
name keeps the bytes with `st_nlink` 1. Before, the handler proposed 4 to 5 PREPARE entries one after the other, each
waited until committed and applied (a log append and an fsync on every member each) before the next; now they are
proposed together (one shared log sync when this member leads the groups) and waited for once.

Measured on amd, three loopback members, one mount on node 1, node 1 leads both groups, TCP, the faults efsd
(`scripts/evidence/txnbatch/unlink_batch.py`, N=200, two rounds per tree, alternating devel and fix):

| | devel `6166005c2` | fix `fb3e18fcb` |
|---|---|---|
| `unlink(2)`, file with 2 links, median (p10, p90) | 3,314 us (3,086, 3,662); 3,251 us (2,987, 3,654) | 1,793 us (1,588, 2,055); 1,652 us (1,463, 1,934) |
| same, third round (load 4.7 to 6.3) | 3,286 us (3,006, 3,679) | 1,729 us (1,507, 2,068) |
| fourth round, fix at `2fa19cff1` (the helper; load 1.4 to 1.7) | 3,299 us (3,023, 3,567) | 1,688 us (1,466, 1,936) |
| `mkdir(2)` on the same cluster, median | 470 us; 467 us; 467 us; 462 us | 504 us; 463 us; 468 us; 459 us |

Every timed `mkdir(2)` (200 of 200 in rounds 3 and 4, split by the child's group) put the child in the parent's group: the
figure is the single-entry mkdir, not mkdir's transaction.

Load average at the start of each run was 1.8 to 2.2; another agent's `sanitizer_run.py tsan` ran on the host throughout.
The second node's handler (forwarding to the leader) and leaders on different members were not timed.

Refusal race (same script, in every round on both trees, at `2fa19cff1` too): 40 names with two links; both mounts `unlink(2)` the same name at once. In every case one
call returned 0 and the other -1 ENOENT, the second link kept `st_nlink` 1, and the members logged at least 40 refused
unlink transactions (one loser per name). Afterwards each name was created again and both names unlinked: every call
returned 0, no refused unlink transaction was logged, and the directory was empty (nothing stayed prepared).

## Stack frames (gcc 15.2 on amd, `-fstack-usage`, bytes)

| function | devel `6166005c2` | cohort in `host_unlink_txn` (`fb3e18fcb`) | helper (`2fa19cff1`) | row |
|---|---|---|---|---|
| `host_unlink_txn` | 7,736 | 28,488 | 7,736 | 8,192 (gcc 11 on node9900: 6,872; was 24,576) |
| `host_unlink_txn_prepare` (new) | | | 21,200 | 22,528 (gcc 11 on node9900: 21,152) |
| `host_prep_async` | 9,312 (as `.constprop`) | | 9,312 (plain name, no longer cloned) | 10,240 under the plain name (gcc 11 on node9900: 9,232) |
| `server_raft_host_mkdir` | 25,160 | | 25,160 | unchanged |
| `server_raft_host_rmdir` | 81,088 | | 81,104 | unchanged |
| `host_prep_value` | 8,368 | | 8,368 | unchanged |

`test_txn_stack_frames.py` on amd still fails at `src/meta/txn.c` `res_cb` (12,976, gcc 15 only, devel's own failure, K182
class); every `raft_host.c` row passes. The rows are the coordinator's gcc 11 measurements on node9900 (wave 261), no
longer provisional; on intel1's gcc 14 the table passes too.

## Tests

`tests/test_txn_prepare_batch.py` (in `make test`, budget row 5 s, the fast-suite ceiling: on node9900 under gcc 11 the slowest of eight copies at once took 0.99 s in three rounds; amd under gcc 15 and load took 16.7 s): `host_unlink_txn` cut from the source
with its PREPARE helpers and the command cohort, against stubs that count, per call, the serial proposal waits, the
batch waits and the quorum reads per group. Cases: LOCAL parent with parent and inode in one group and the dentry in the
other; the same without an op-id; a last link whose reap marker's anchor is the parent's shard (the marker after the
loop); a HASHED parent whose drop puts a tombstone and stamps the lane; a HASHED parent with an expiry policy, nine
PREPAREs (more than the cohort's eight, so two flushes and a wait per flush per group); the same with one oversize
command (proposed alone, in order, as in `tests/test_cohort_oversize.py`); and the same with the second group led by
another member (forwarded entries proposed alone). On devel: 4 to 5 serial waits, 0 batch waits,
2 reads of the parent's group (red). With the fix: 0, 1, 1. Order: the stubs of `host_still_local` and DECIDE assert
that every proposed PREPARE was covered by a wait before them, and the `host_wait_refs` stub asserts its references are
exactly the proposals made. Refusal: a BUSY verdict and a failed proposal in the cohort flush both reach
`host_drop_parts` with all parts and never DECIDE. Mutants killed: one PREPARE proposed alone (`NULL` reference on the
dseq bump), the batch wait removed, the inode's group read again.

On amd at `fb3e18fcb`, raw output under `amd:~/efs-artifacts/txnbatch-20261204/` (SHA256SUMS sha256
`0983b5a2127e019f18fb759a6466fca42f62a39040ce44b6b7245a9ce732e47d`; host unreachable since about 03:15 Dec 4, hash
recorded before; the later files there, `r2/` and the round-4 bench, are not in that hash and are not readable while
the host is down):

- `make -j16 all`, `make -j16 efsd`, `make test-bins`, `gen_settings.py --check`: 0.
- `make test`: stops at `test_k161_retained_create_parent.py` on devel and on the fix (devel's own failure: the
  `host_append_transaction` audit). Each of the recipe's 809 commands run one by one on both trees: the same 17 Python
  and make commands fail on both (append paths after the durable-close merge, `test_forward_once`, `test_txn_stack_frames`
  at `src/meta/txn.c` `res_cb` 12,976 on gcc 15, and mounted tests refused by `fusermount3` under `/dev/shm`); the
  multi-line recipe commands cannot run line by line and were not counted. `test_txn_prepare_batch.py` passes.
- `test_make_test_recipe.py`: 1 before the new test had its recipe line, 0 at `fb3e18fcb`.
- Mounted, fix and devel each: `test_expiry_policy_live` (expiry deletes through `host_unlink_txn`),
  `test_k121_fwd`, `test_k205_prepare_stopped` (K205 PREPARE resend), `test_k209_late_prepare`: all 0 on both.
- Mounted, `TMPDIR` under `$HOME` (fusermount refuses `/dev/shm`), fix and devel each: `test_k121_unlink_link`,
  `test_k121_dup_entry`, `test_k121_late_entry`, `test_k121_dirop`, `test_k121_pin_recovery`, `test_k126_victim`,
  `test_k126_rename_guard`, `test_k138_split_admission`, `test_k154_foreign_retry cross unlink` and `cross unlink txn`,
  `test_k154_prepared_retry unlink`, `test_k165_rename_stale_pause`: all 0 on both.
- Sanitizers (`tests/sanitizer_check.sh`, `EFS_SAN_ONLY`): tsan `k165_report_wait read_sites_mkdir` PASS (2 run, 0
  failed); asan `k206_namespace_size retained_namespace_audit k165_report_wait` PASS (3 run, 0 failed). No entry in
  either list runs `host_unlink_txn`; these are the nearest namespace entries, each about a second.
- Source slices on the Mac: every test that cuts a touched function passes, except `test_k161_retained_create_parent`
  (devel's failure) and `test_dir_migrate_visibility` (needs `libefs.a`; 0 on amd after its stub took the reference).

On intel1 (8 cores, gcc 14.3.1, Python 3.12) at `138421c89` (this branch with devel `59e85ef68` merged; amd was down),
raw output under `intel1:~/efs-artifacts/txnbatch-20261204/intel1/` (SHA256SUMS over `intel1/` alone sha256
`8649eb8c78345180a62c83b795c2c3acbc69e0175c493050043b04fe7705ae72`; the file was later extended with piece 2's
`intel1-p2/`):

- `make -j8 all`, `make -j8 efsd`, `make test-bins`: 0 on devel `59e85ef68` and on `138421c89`.
- `make -i test`: devel and `138421c89` fail the same eight commands by name (devel's own: `test_k190_cut`,
  `test_append_extent`, `test_report_session_apply`, `test_k161_retained_create_parent`, `test_append_cohort`,
  `test_forward_once`, `test_append_prepare_batch`, `test_publication_persistence`).
- `test_txn_stack_frames.py` on gcc 14: 0 on both trees (no row differs).
- `test_txn_prepare_batch`, `test_make_test_recipe`, `gen_settings.py --check`, `test_prepare_cohort`,
  `test_k121_recapture`, `test_k189_still_local`, `test_dir_migrate_visibility`, `test_unlink_verdict`,
  `test_k138_replay`, `test_k165_drop_faults`: 0.
- Mounted at `138421c89` (FUSE present, no NOTRUN): K121 `unlink_link`, `dup_entry`, `late_entry`, `dirop`,
  `pin_recovery`, `fwd`; K126 `victim`, `rename_guard`; K138 `split_admission`; K154 `cross unlink`, `cross unlink
  txn`, `prepared unlink`; K165 `rename_stale_pause`; K205 `prepare_stopped`; K209 `late_prepare`;
  `expiry_policy_live`: all 0. The coordinator's gate also ran them on the wave tree (wave 261).
- Sanitizers, the same entries as on amd: tsan and asan PASS.

## Not verified

- `host_ug_pin` on a one-link file is not reached by the harness (its stub aborts); its position after the wait is
  covered by the K121 mounted tests only.
- K205 resend of a forwarded batched PREPARE: the cohort path is mkdir's (`host_command_cohort_add`, `host_propose_mode`);
  `test_k205_prepare_stopped` passes, but no case forces a leader change inside this caller's batch.
- Leaders on different members, a forwarding handler, and the expiry path (`server_raft_host_expire`) were not timed;
  the expiry path runs in `test_expiry_policy_live` only, not in the harness.
- The new test and driver were run on Python 3.14 (amd) and the Mac only, not on 3.9; they use no f-strings or `match`.

## Reproduce

```bash
python3 tests/test_txn_prepare_batch.py
python3 scripts/evidence/txnbatch/unlink_batch.py <built tree>   # make all tests/faults/efsd in that tree; N=200 RACE=40
```
