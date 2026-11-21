# Task Y1: defects the review of merge `c327e6fc5` found (Nov 21)

Verdict: PASS for the three fixes (every new test fails on devel and passes
here, one mutant per fix killed); the wider gates are NOT green because of
failures that predate this branch (see "Gates"). All three defects were confirmed on devel
`5a0ecccca` and are fixed on branch `claude/y1-soak-merge-fixes-50d21f`. Not
merged, not pushed. No K row was edited (the coordinator owns them).

- Base: devel `5a0ecccca`. Tested on fstor007 (Linux, `git archive` of the
  branch head, `EFS_TRANSPORT=tcp` private loopback daemons, buffered I/O),
  build identity `unknown` (plain `make`, no stamp).
- Raw logs: `~/efs-artifacts/y1-merge-fixes-20261121/` on fstor007 with
  `SHA256SUMS`; not committed.
- Out of scope, reported to the user: the write-admission pressure wait in
  `src/client/efs_fuse/write.c` and the `EFS_TXN_VALUE_MAX` change.

## 1. Two KV kinds numbered 58 (BLOCKER): confirmed, fixed

`EFS_KV_KIND_WAIT_WINDOW` and `EFS_KV_KIND_SYMLINK` were both 58 in
`include/efs/kv_key.h`; git merged them without a conflict. The symlink row
check in `src/kv/kv_snap.c` then refused any 58 row that is not 19 bytes
(`EFS_ERR_PROTO`), so a snapshot with a WAIT_WINDOW row could not be imported,
and `symlink_intent_gate` in `src/meta/txn.c` refused an EXCL intent on a
WAIT_WINDOW key.

- Fix: `EFS_KV_KIND_SYMLINK` is now 59 (59 was unused; no compatibility with
  stores written at 58, per the project rule).
- Guard: `tests/test_k136_digest_kinds.py` (already in `make test`, it parses
  every `EFS_KV_KIND_*` define) now fails when two defines share a number.
  On devel it fails with `[58]`.
- Test: `test_wait_window_with_symlink` in `tests/test_kv_snap_import.c`
  exports a group holding a WAIT_WINDOW row and a symlink row and imports it.
  Mutant (kind restored to 58): `test_kv_snap_import` rc=1, killed. Fix: ok.

## 2. `efs-mgmt raft-lookup` and the victim lookup: confirmed, fixed

`cmd_raft_lookup` and `mgmt_victim` in `src/mgmt/efs_mgmt.c` required
`reply_len == sizeof(struct efs_msg_inode_reply)`, but the server always
answers LOOKUP with `efs_msg_inode_lookup_reply` (larger). Confirmed on
Linux: `tests/test_k126_victim.py` (three loopback daemons, one mount; it runs
`efs-mgmt raft-lookup` and the raw UNLINK/RENAME victim lookup) with devel's
`efs_mgmt.c` fails with `Failed to raft-lookup`; with the fix it passes
(`k126-devel-mgmt.log`, `k126-branch.log`).

- Fix: one helper `mgmt_lookup_reply` takes the lookup frame and verifies the
  parent proof as `efs_client_rpc_lookup_parent` does (ABSENT needs the
  parent inode and NOT_FOUND; NONE cannot carry OK or NOT_FOUND; PRESENT needs
  the requested parent; an OK child must name that parent and that name).
  Any mismatch prints `Failed to raft-lookup` / `Failed to look up ... for its
  victim` and exits 1. Both commands use it.
- Test: `tests/test_mgmt_lookup_reply.py` (new budget row, in `make test`)
  compiles the real `cmd_raft_lookup` over scripted replies: a good frame
  passes, a short frame, a wrong parent, NONE with an OK child, a wrong child
  parent or name and ABSENT with OK are refused. Against devel's source it
  aborts. Its `mgmt_victim` use is covered by the K126 live test above.

## 3. A symlink without a target: confirmed, fixed

`host_create_ex` (`src/server/raft_host.c`) and `create_file_batch`
(`src/meta/meta_apply/create.c`) only checked "a target implies S_IFLNK", not
the reverse, so a CREATE with mode `S_IFLNK` and no target made an inode that
`readlink` can never read. `host_holds_chunks` and the publish apply
(`src/meta/meta_apply/publish.c`) also let an `S_ISLNK` inode take data
publications, with a stale comment ("FUSE stores a symlink target as ordinary
published bytes"); a published chunk could move `base_size`.

- Fix: the gate refuses `!symlink && S_ISLNK(mode)`; apply refuses
  `!target && S_ISLNK(mode)`; `host_holds_chunks` and the publish apply accept
  `S_ISREG` only (this also keeps symlinks out of GETCHUNKS); comments fixed.
  Truncate already required `S_ISREG` (`raft_host.c` truncate gate, lanes in
  `meta_apply`).
- Tests: `tests/test_symlink_create_gate.py` (new budget row, `make test`)
  compiles `host_create_ex`'s gate and `host_holds_chunks` from the real source:
  a targetless link, a flagged link without a target and a target without the
  flag are INVAL, a flagged link with a target and a plain file pass, and
  `host_holds_chunks` is true for files only. Against devel's source it aborts.
  `test_symlink` in `tests/test_meta_apply.c` (rewritten: the old one built a
  targetless link and published its bytes, the retired model) checks the apply
  refusal of a targetless CREATE and of a publish on a symlink. Mutant (devel's
  `create.c` and `publish.c`): `test_meta_apply` 3 failures, killed.
- Collateral, same merge: `tests/test_k136_create_capture.py` still called
  `create_file_batch` with the pre-merge argument list and linked without
  `efs_kv_lsm_require_reader`, so `make test` stopped there on devel. Fixed in
  the test only (two extra `NULL,0` arguments and a stub).

## Gates (fstor007, `/tmp/efs-y1-src` = head of the branch, load average 6 to 12 from other sessions)

| Run | Result |
| --- | --- |
| `make -j16 all efsd tests/faults/efsd` | rc 0 |
| `python3 scripts/gen_settings.py --check`, `tests/test_make_test_recipe.py` | rc 0, rc 0 |
| `./tests/test_kv_snap_import`, `./tests/test_meta_apply` | ok, ok |
| the three new Python tests and `test_k136_digest_kinds.py` | PASS |
| `test_k126_victim.py` (3 daemons + mount): devel `efs_mgmt.c` / branch | rc 1 `Failed to raft-lookup` / rc 0 |
| `tests_for kv/kv_snap`, `tests_for meta/meta_apply` | rc 0, rc 0 |
| `tests_for mgmt/efs_mgmt` | rc 1 at the first run: protocol 5 fixtures, fixed (see "Gate failures 142, 144, 690, 725"); the six tests of that section pass at head `2aa165774` |
| `make test` | stops (rc 2) at pre-existing failures below; every test before it passes |
| `tests/sanitizer_check.sh tsan` | 70 run, 1 failed (`read_sites_mkdir`, pre-existing) |
| `tests/sanitizer_check.sh asan` | 84 run, 2 failed (`client_memory`, `identified_resolve`, pre-existing) |
| Mac: `make docs-check`, `scripts/rebuild-code-graph.sh`, `tests/test_code_graph.py` | rc 0, rc 0, OK |

Not run: the full `tests_for server/raft_host` (207 tests, over 15 minutes and
still at test 17 when stopped; it was stopped by exact pid). The raft_host
splice tests in `make test` and the new gate test cover the changed lines.

Pre-existing failures, none caused by this branch (it changes nothing in
`src/client`, and these tests and sources are unchanged by it): the merge left
them, the coordinator should route them.

- `tests/test_soak_symlink_probe.py` `test_atomic_refusal_and_targets`:
  `OSError errno=36` creating a 4095-byte link on fstor007's xfs `/tmp`
  (xfs holds shorter targets); a host issue, passes on tmpfs.
- `tests/test_fuse_lease_retention.py`: `wb_lock_budget_observed` undeclared
  (stale splice, the write-admission change).
- `tests/test_k114_read_sites.py mkdir` (tsan, also plain build): MKDIR retry
  asserts two identical sends, sees one (`retry-stop reason=deadline`).
- asan `identified_resolve` (`tests/test_w155_*`): a 1024-byte stack buffer
  receives the 4400-byte lookup reply frame (stack-buffer-overflow in the
  test); asan `client_memory`: test program no longer compiles.
- Fixed here because it blocked `make test` on the lines this task touches:
  `tests/test_k136_create_capture.py` (see defect 3).

Raw logs: `~/efs-artifacts/y1-merge-fixes-20261121/` on fstor007 with
`SHA256SUMS` (build, targeted, mutants, k126, gates, tsan, asan). Trees under
`/tmp/efs-y1-*` and `/dev/shm/efs-y1-tmp` were deleted at the end.

## Gate failures 142, 144, 690, 725 (coordinator addendum): protocol 6 fixtures

The merge raised `EFS_PROTOCOL_VERSION` to 6 (`include/efs/protocol.h`); four
fixtures still declared and expected 5, so the daemon (or `efs-mgmt`) refused
the declaration: `test_gc_status_expiry.py` (also the helper of
`test_expiry_cli.py`), `test_k54_member_down_fence.py` and
`test_expiry_policy_live.py` ("short reply"), and
`tests/measure/expiry_create_cost.py`. Fixed by declaring 6 in the fixtures.
Not the mgmt lookup defect. Checked on fstor007 at `2aa165774`: 142, 144, 690,
725, 679 (`test_k126_victim.py`, defect 2) and 430 (`test_kv_kind_unique.py`,
defect 1, already in the tree) and `test_live_protocol_version.py` all rc 0.
Left alone, same cause, owned by Y2: `test_declaration_gate_handler.py` (428)
and `test_decoder_refusal.py` (627) still assert protocol 5.
`test_live_protocol_version.py` scans only `tests/live` and `scripts`, which is
why these top-level fixtures were missed.

## Follow-up commit (coordinator review of `66ecb3ab9`)

- `tests/stress/raft_host_smoke.sh` `check_symlink` now uses the new model:
  `efs-mgmt raft-create ... 0120777 TARGET` (new optional argument, sends the
  SYMLINK flag and target) and the new `raft-readlink`; it checks readlink,
  the INVAL refusal of a targetless create (no name left) and of a chunk read
  on the link, and the duplicate EXIST. The publish refusal is not in the
  script: `raft-publish` has no ticketed session and answers UNREGISTERED
  (status 15) whatever the inode, so it would prove nothing; the apply test
  covers it. `tests/test_smoke_symlink.py` (new budget row, test-long) runs
  that function unchanged on a private 3-daemon cluster: rc 0 on fstor007.
- `scripts/stage2_helpers.py` `PROTOCOL` and the mock in
  `tests/test_qualify_driver.py` are 6 (no existing helper derives it from the
  header). `wire_node` against a real 3-daemon cluster, one member: all
  protocol checks pass (older declaration answered PROTO with 6, current
  accepted `(0, 6)`); 10 of 11 checks ok, the 11th (`unknown-tag-254-group-2`)
  got NOT_PRIMARY (-15) because the one member queried was not that group's
  leader, a routing limit of the single-member run, not the protocol.
- `host_hashed_create_txn` refuses a symlink mode without a target; the gate
  test covers it (against devel's source it aborts) and now compiles with
  `-Wall -Wextra -Werror`.
- `test_mgmt_lookup_reply.py` adds NONE with a BUSY status and `mgmt_victim`
  (accepts the frame, refuses a short frame, wrong parent proof, NONE with OK).
- asan on the raft_host change: 84 run, the same 2 failed as before
  (`client_memory`, `identified_resolve`; Y2/Y3's), nothing new.

## Reproduce

```bash
orcd fstor007 'cd <tree> && EFS_FUSE_PREFIX=<prefix> make -j16 all efsd tests/faults/efsd'
python3 tests/test_k136_digest_kinds.py; python3 tests/test_mgmt_lookup_reply.py
python3 tests/test_symlink_create_gate.py
./tests/test_kv_snap_import; ./tests/test_meta_apply
TMPDIR=/tmp python3 tests/test_k126_victim.py     # needs FUSE, three daemons
```

Negative control: run the same commands with devel's `kv_key.h`,
`create.c`, `publish.c` (`test_kv_snap_import`, `test_meta_apply`) and
`EFS_RAFT_HOST_SOURCE=<devel raft_host.c>` or `python3 tests/test_mgmt_lookup_reply.py <devel efs_mgmt.c>`.
