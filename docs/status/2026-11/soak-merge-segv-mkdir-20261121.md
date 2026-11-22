# Soak merge: W155 SIGSEGV and K114 MKDIR "no reply" (Task Y3)

**Verdict: PASS for the two reproducers (5 of 5 each on fstor007, FAIL before).
Neither failure was in efsd: both were test fixtures whose buffers were sized
for the old CREATE message. The lead about `res_acc` was a real stack hazard
in efsd, but it was not what killed the test; it is fixed too.** Not merged,
not pushed. No K row; blocks alpha: no.

- Purpose: gate failures 266 and 340 of the devel `5a0ecccca` gate
  (`~/efs-artifacts/merge-wave110-20261121-fstor007/`, FAIL 18 of 780), both
  introduced by merge `c327e6fc5`. Y3 of the soak-merge repair set (Y1 and Y2
  own the other failures).
- Source: base devel `5a0ecccca`; branch `claude/y3-soak-merge-segv-mkdir-f7afd1`.
  Host trees copied with `git archive` (before = `5a0ecccca`, after = the same
  plus this change).
- Environment: fstor007, gcc 11.5.0, `EFS_FUSE_PREFIX` pointing at a private
  `lib64`/`include` link to the shared libfuse deps, `TMPDIR=/tmp/efs-y3-tmp`,
  unit-level tests (no cluster, no transport).

## 1. `test_w155_identified_resolve.py`: SIGSEGV

Faulting frame (ASan build of the test, `EFS_SANITIZE=1`):

```
stack-buffer-overflow ... WRITE of size 4400
  #0 memset
  #1 packet   (the test's own helper)
  #2 call     [32, 1056) 'buf' <== overflows this variable
  #3 main
```

Cause: `call()` in the test declared `uint8_t buf[1024]`. Since merge
`c327e6fc5` `struct efs_msg_inode_create` carries a fixed 4,100-byte symlink
target (`target[EFS_MAX_PATH]`), so `packet()` builds 4,400 bytes plus the 36
op-id bytes into a 1,024-byte local. The overflow smashed the stack of the test
binary only. It is not in `src/meta/txn.c`, not in efsd and not related to
`EFS_TXN_VALUE_MAX`; the test links `inode_rpc.c` snippets and a fake server,
never `txn.c`.

Fix: `buf` is sized `sizeof(struct efs_msg_inode_create) + EFS_OPID_WIRE_LEN`.
Mutant: the old 1,024-byte buffer (`5a0ecccca`) dies with SIGSEGV 5 of 5 and
ASan names `call`.

## 2. `test_k114_read_sites.py mkdir`: "no reply for 30 s"

There is no server in this test. `efs_conn_recv_msg` is a stub that returns -1
for every call, so the `recv_ms=30000 ... cut=conn` lines are the test's
scripted "silent member" and `elapsed_ms=0` shows nothing waited. The real
failure was the final assertion `sent_len[0]==idlen`: the fake `efs_conn_send_msg`
records a frame only when `l <= sizeof sent[0]` (1,024), and the MKDIR request
is now 4,436 bytes, so no frame was captured and `sent_len[0]` stayed 0.

Fix: `sent[8][...]` is sized `sizeof(struct efs_msg_inode_create) +
EFS_OPID_WIRE_LEN`. The assertion is unchanged. Mutant: the 1,024-byte capture
fails on `5a0ecccca` (`Assertion nsent==2&&sent_len[0]==idlen...`).

Production check: `src/server/handler.c` handles `EFS_MSG_INODE_CREATE` with
`base = sizeof(struct efs_msg_inode_create)` and answers every refused request
(`EFS_INODE_RPC_UNREGISTERED` without an op-id suffix); there is no length check
that drops a 4,436-byte frame, and the wire limit is `EFS_MSG_MAX_LEN`
(3 GiB). A production MKDIR cannot hit this; it was a fixture limit only. The
live MKDIR paths passed in the same gate.

## 3. The `res_acc` lead (real hazard, not the SEGV)

`EFS_TXN_VALUE_MAX` rose from 784 to 4095, so `EFS_TXN_RECORD_MAX` is about
4,700 bytes. `efs_txn_resolve` kept `struct res_acc` (48 items, each a
key and a record-sized value) on the stack: `-fstack-usage` gives a
**243,424-byte frame** before, 15,456 bytes (the largest function in the file)
after. `efs_txn_resolve` runs from `src/meta/meta_apply/pub_stage.c:548`, that is
on the efsd Raft apply thread, whose stack is `EFSD_THREAD_STACK` = 1 MiB. It
fit, but a quarter of the stack in one frame, on a deterministic apply path,
is one deep call chain from overflow.

Fix (no bigger stack, no change to the value bound): `efs_txn_resolve` now
allocates the accumulator with `calloc` and frees it
(`EFS_ERR_NOMEM` on failure), as the other large accumulators in `txn.c`
already do; the body is `txn_resolve_acc`. Test:
`tests/test_txn_stack_frames.py` compiles `src/meta/txn.c` with
`-Wframe-larger-than=32768 -Werror` (build refuses any function over 32 KB) and
compiles an in-test mutant with the accumulator back on the stack, which must
be refused. It is wired into `make test` and `tests/budgets.tsv`. On
`5a0ecccca` the test fails.

I did not narrow the symlink-target bound to one record kind: that touches
`kv_snap.c`, `create.c` and the Y1 files.

## 4. Review follow-up (stack frames beyond `res_acc`)

The review of `548877b5d` found the same hazard in `struct host_command_cohort`
(`src/server/raft_host.c`): eight inline `cmd[EFS_TXN_PREPARE_MAX]` slots, and
`EFS_TXN_PREPARE_MAX` rose from 2,498 to 9,120, so about 73 KB per cohort, a
stack local in six functions. A MKDIR holds one and calls `host_txn_commit`,
which holds another.

- Fix: each slot is `HOST_CMD_COHORT_CMD_MAX` = 2,560 bytes (the old maximum
  rounded up; about 20 KB per cohort) with `_Static_assert(sizeof(cohort) <=
  24 KB)`. A command larger than a slot (a symlink-bearing PREPARE) flushes the
  cohort and is proposed on its own, in order, instead of failing with
  `EFS_ERR_INVAL`; the same rule already existed in `host_txn_batch_submit`
  and now lives once in `host_command_cohort_add`. No allocation on the hot
  path.
- `txn_resolve_acc` no longer `memset`s the `calloc`ed accumulator.
- `tests/test_txn_stack_frames.py` compiles `txn.c`, `raft_host.c`, `handler.c`,
  `inode_rpc.c`, `kv_snap.c` and `efs_mgmt.c` with the Makefile's own `CC` and
  `CFLAGS` plus `-fstack-usage` and checks every function against a table in the
  test (function, measured, limit = measured rounded up to 1 KB plus 1 KB; gcc 11,
  x86-64, project flags). A function not in the table gets 8 KB, so a new 73 KB
  local in MKDIR or `host_txn_commit_ex` fails (`server_raft_host_mkdir` is
  limited to 24 KB, `host_txn_commit_ex` to 26 KB). Mutants: the on-stack
  `res_acc`, and full-size cohort slots with the static assertion removed; both
  are refused. It requires gcc: clang ignores `-Werror=frame-larger-than` and
  has no per-function report, so under another compiler the test prints NOTRUN
  with that reason and exits 0 (Apple clang 21 checked). A different gcc may
  size frames differently; the table then needs a re-measure, not a wider limit.
- Cohort sizing: two more static assertions (before `host_txn_batch_submit`) tie
  `HOST_CMD_COHORT_CMD_MAX` to the ordinary PREPARE (784-byte values, the bound
  before symlink targets) and to the MKDIR admission CREATE, so growth of either
  fails the build instead of silently taking the oversize path.
- Oversize path, `tests/test_cohort_oversize.py`: one oversized command between
  two small ones is proposed after the first and before the third; exactly
  slot-sized stays captured; outside a cohort it is proposed at once. Mutant
  (propose without flushing) is killed. Cost: the oversized command and the
  cohort it flushes no longer share one fsync, so a transaction with a symlink
  PREPARE, or more than about 106 parts in one group (2,560 bytes), pays one
  extra fsync round for that group.
- Deepest chain against the 1 MB `EFSD_THREAD_STACK` (one-off
  `-fcallgraph-info=su` run, direct calls only; indirect calls and libc are not
  in the graph): `server_handle_conn` (100 KB) through the query-page path
  (`subtree_page` 46 KB, `private_derived` 74 KB) sums to about 288 KB, 28% of
  the stack. The write chain `server_raft_host_rename_at` (122 KB) to
  `host_txn_commit_ex` (25 KB) down to `kv_flush_locked` sums to about 180 KB;
  MKDIR (`server_raft_host_mkdir` 24 KB, `host_txn_commit_ex` 25 KB, then the
  KV flush) sums to about 81 KB.
- Frames still large and not touched here: `server_raft_host_rename_at`
  (K149), `host_query_thread` 104 KB, `server_raft_host_rmdir` 81 KB,
  `server_raft_host_readdir` 72 KB, `cmd_status` 72 KB, `server_handle_conn`
  100 KB. They are in the table at their measured size, so they can only shrink.

## Results

| Command (fstor007) | Before (`5a0ecccca`) | After |
|---|---|---|
| `test_w155_identified_resolve.py` | SIGSEGV 3 of 3; ASan stack-buffer-overflow in `call`/`packet` | PASS 5 of 5; ASan build PASS |
| `test_k114_read_sites.py mkdir` | assertion `sent_len[0]==idlen` | PASS 5 of 5 |
| `test_txn_stack_frames.py` (new) | FAIL | PASS |
| `scripts/tests_for.py meta/txn` | not run | PASS (rc 0) |
| `scripts/tests_for.py server/raft_host` | not run | PASS (rc 0, 206 commands) |
| `tests/sanitizer_check.sh asan` | not run | 84 run, 1 failed: `client_memory` (Y2 test) |
| `tests/sanitizer_check.sh tsan` | not run | PASS, 70 run, 0 failed |
| `make -j16 all`, `make -j16 efsd`, `test_make_test_recipe.py`, `gen_settings.py --check` | n/a | rc 0 |
| `make test`, each recipe command run on its own | n/a | 607 PASS, 12 FAIL: `k136_create_capture`, `soak_symlink_probe`, `fuse_lease_retention`, `tmpdir_hygiene`, `open_lease`, `wb_worker_budget`, `declaration_gate_handler`, `report_owner_prepare` (Y2); `gc_status_expiry`, `expiry_cli`, `kv_kind_unique` (Y1); `fuse_worker_options` (no named owner, not touched here) |
| Mac: `rebuild-code-graph.sh`, `test_code_graph.py`, `make docs-check` | n/a | rc 0 |

Follow-up run (base `merge-wave111` `5470a780d`, fstor007, raw logs
`~/efs-artifacts/y3-segv-mkdir-20261121-r2/` with `SHA256SUMS`): `make -j16 all`,
`efsd`, `test-bins` rc 0; `test_txn_stack_frames.py` PASS (6 sources, both
mutants refused, about 10 s); `tests_for meta/txn` and `server/raft_host` rc 0;
ASan PASS (84 run, 0 failed); TSan PASS (70 run, 0 failed); W155 and K114
`mkdir` PASS. The 12 failures of the first table are gone on this base (Y1 and
Y2 merged). Timing was not measured: the cohort change removes stack use and
adds no allocation, so no cost comparison was run.

Second follow-up run (base devel `8f2ac6540`, fstor007, gcc 11, raw logs
`~/efs-artifacts/y3-segv-mkdir-20261121-r3/` with `SHA256SUMS`): `make -j16 all`,
`efsd`, `test-bins` rc 0; `test_txn_stack_frames.py` PASS (6 sources, both
mutants refused); `test_cohort_oversize.py`, `test_append_cohort.py`,
`test_prepare_cohort.py`, `test_append_prepare_batch.py`,
`test_mtime_prepare_batch.py`, `test_k32_entry_count.py`,
`test_txn_parts_bounds.py`, `test_make_test_recipe.py`, `gen_settings.py --check`
rc 0; ASan PASS (84 run, 0 failed); W155 and K114 `mkdir` PASS. TSan was not
rerun (the changes since the TSan pass are two static assertions, a test and the
frame test; no runtime code). An intermediate run failed four cohort-slicing
tests because the new assertions sat inside the source range they cut out; the
assertions moved after `host_txn_commit` and the run above is the rerun.

## Reproduction

```
git archive <head> | tar -x -C /tmp/efs-y3-fix      # on fstor007, via the checked helper
cd /tmp/efs-y3-fix
for i in 1 2 3 4 5; do python3 tests/test_w155_identified_resolve.py; python3 tests/test_k114_read_sites.py mkdir; done
python3 tests/test_txn_stack_frames.py
EFS_SANITIZE=1 python3 tests/test_w155_identified_resolve.py   # ASan variant
```

Raw logs: `~/efs-artifacts/y3-segv-mkdir-20261121/` on the ORCD hosts with
`SHA256SUMS`. Trees under `/tmp/efs-y3-*` are deleted at the end.

## Limits

- `make test` aborts in this branch at `test_k136_create_capture` (a Y2 test),
  so the table runs each recipe command on its own; none of the 12 failures is
  in a file this branch touches.
- No live cluster run: both reproducers are unit-level.
