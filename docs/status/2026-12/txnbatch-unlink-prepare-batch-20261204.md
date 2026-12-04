# txnbatch piece 1: unlink by transaction proposes its PREPAREs as one batch (Dec 4)

Coordinator's serial-wait review, piece 1 of 4 (`host_unlink_txn`). Performance work, not an alpha gate. **Verdict: PASS
for the count (0 serial PREPARE waits and 1 batch wait per call, from 4 to 5 serial waits; 1 quorum read per raft group,
from 2 for the parent's group) and for the behaviour checks on amd; OPEN: with the cohort on its stack the function's
frame is 28,488 bytes on amd's gcc 15 (7,736 on devel), over its 24,576 row in `tests/test_txn_stack_frames.py`,
whose numbers are gcc 11 (22,928 on devel; with the cohort about 43 KB by estimate, amd has no gcc 11). Question to
the coordinator; the row is not changed here.**

Tested source: branch `claude/txn-prepare-batch-680920`, code at `fb3e18fcb` on devel `6166005c2`. Baseline: devel
`6166005c2`. Host: amd (32 cores, Python 3.14, gcc 15.2), shared with another agent's sanitizer run (named per run below).

## What changed (`src/server/raft_host.c`)

- `host_unlink_txn` proposes every PREPARE (dentry drop values, dseq bump, dir-lane stamp, op-id receipt, parent
  delta, expiry rows, inode row delta or EXCL delete, reap marker) into one `host_command_cohort` with a reference, ends
  it, and waits once with `host_wait_refs`, as `server_raft_host_mkdir` does. Then, unchanged in order: `host_ug_pin`,
  `host_still_local`, DECIDE (`host_txn_commit` / `host_txn_commit_ex`), RESOLVE. A refused PREPARE (the wait's verdict)
  or a failed proposal goes to `host_drop_parts`, which drops by txid on every part, as before.
- The op-id step is counted only when the request has an op-id (`host_has_opid`); the dentry drop counts the 0, 1 or 2
  values it proposes. The `prefs` array holds 12: each of the 11 steps happens at most once per call, because
  `parts` holds a shard once.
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
| `mkdir(2)` on the same cluster, median | 470 us; 467 us; 467 us | 504 us; 463 us; 468 us |

Every timed `mkdir(2)` (200 of 200 in round 3, split by the child's group) put the child in the parent's group: the
figure is the single-entry mkdir, not mkdir's transaction.

Load average at the start of each run was 1.8 to 2.2; another agent's `sanitizer_run.py tsan` ran on the host throughout.
The second node's handler (forwarding to the leader) and leaders on different members were not timed.

Refusal race (same script): 40 names with two links; both mounts `unlink(2)` the same name at once. In every case one
call returned 0 and the other -1 ENOENT, the second link kept `st_nlink` 1, and the members logged at least 40 refused
unlink transactions (one loser per name). Afterwards each name was created again and both names unlinked: every call
returned 0, no refused unlink transaction was logged, and the directory was empty (nothing stayed prepared).

## Tests

`tests/test_txn_prepare_batch.py` (in `make test`, provisional budget row 23 s): `host_unlink_txn` cut from the source
with its PREPARE helpers and the command cohort, against stubs that count, per call, the serial proposal waits, the
batch waits and the quorum reads per group. Cases: LOCAL parent with parent and inode in one group and the dentry in the
other; the same without an op-id; a last link whose reap marker's anchor is the parent's shard (the marker after the
loop); a HASHED parent whose drop puts a tombstone and stamps the lane. On devel: 4 to 5 serial waits, 0 batch waits,
2 reads of the parent's group (red). With the fix: 0, 1, 1. Order: the stubs of `host_still_local` and DECIDE assert
that every proposed PREPARE was covered by a wait before them, and the `host_wait_refs` stub asserts its references are
exactly the proposals made. Refusal: a BUSY verdict and a failed proposal in the cohort flush both reach
`host_drop_parts` with all parts and never DECIDE. Mutants killed: one PREPARE proposed alone (`NULL` reference on the
dseq bump), the batch wait removed, the inode's group read again.

On amd at `fb3e18fcb`, raw output under `amd:~/efs-artifacts/txnbatch-20261204/` (SHA256SUMS sha256
`0983b5a2127e019f18fb759a6466fca42f62a39040ce44b6b7245a9ce732e47d`):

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

## Not verified

- The stack-frame row (above): the frame grows by the cohort, as in mkdir. Not changed here.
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
