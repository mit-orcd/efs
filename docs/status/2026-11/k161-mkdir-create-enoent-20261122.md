# K161: a file create returned ENOENT right after a successful mkdir of its parent

**Verdict: FIXED (VERIFY) on the file-create path; the same class is open in other places (listed under "Not verified").** The ENOENT came from two plain, intent-blind reads of the new directory's inode row: one in the server's retained CREATE handler and one in the replicated apply of the CREATE. Both are fixed. Source of the sighting: K158 page (`docs/status/2026-11/k158-link-symlink-20261122.md` on branch `claude/x5-k158-link-symlink`) section "Other finding" (session X5, `open(d/t, 'wb')` after `os.mkdir(d)`, 20 of about 14,400 rounds beside the POSIX suite and 8 gate jobs). Tested source: devel `620c46c37` plus the change on this branch.

## Cause

`mkdir` of a directory whose inode lands on a different Raft group than its parent is a cross-group transaction. The reply is sent when the decision is committed; the new directory's inode row on its own group is still a PREPAREd intent until the RESOLVE entry is applied there, a moment later. Under load that moment is long (the failing runs show 400 ms read waits and 15 s suite timeouts). A create inside the new directory goes to the group that owns the directory's inode row, and two steps read that row with the plain getter, which does not see an intent and answers NOT_FOUND:

1. `server_raft_host_create_retained` (`src/server/raft_host.c`) read the parent with `efs_meta_apply_get_inode` before routing. NOT_FOUND went back as `EFS_ERR_NOT_FOUND`, the mount logged `create t failed (err efs_rc=-3)` and the application saw ENOENT. `host_create_ex` right next to it already used the intent-resolving `efs_meta_apply_get_inode_tx`.
2. `create_file_batch` (`src/meta/meta_apply/create.c`), the replicated apply of CREATE, read the parent with the plain getter too and never checked for an intent on the row (the other namespace applies call `efs_txn_key_busy` first). With step 1 fixed alone, the failures moved here: member logs show `raft-host: apply create rc=-3 index=9866 parent=463 name=t` on all three members. Apply must stay deterministic, so the fix is the same one the neighbouring applies use: BUSY while the row is an intent, which the client already retries.

`stat(d)` and `getattr` succeed at once because they use the resolving reader; that is why the failing runs show `stat_d ok` and a second open that sometimes succeeds.

## What was traced, and what was inferred

Traced (fix-2 tree, step 1 fixed only): the failing request is the retained CREATE (`EFS_MSG_CREATE_RETAINED`), the answer is NOT_FOUND from the apply of the CREATE on the group that owns the parent (`parent=463`), on all three members, and the mount line carries `efs_rc=-3`. Inferred: on the unfixed devel tree the same NOT_FOUND comes from step 1 (the server read), because the unfixed runs have 0 `apply create rc=-3` lines but the same mount lines, and the read fix is what makes the apply ones appear. No log line names the server handler on devel; I did not add one. The first failing devel run's work tree was deleted before its logs were copied (my mistake); the numbers below come from the runs that followed, whose tail logs are kept as listed.

## Fix

- `src/server/raft_host.c`, `server_raft_host_create_retained`: read the parent with `efs_meta_apply_get_inode_tx` and `host_txn_read_coord`; an unhosted coordinator forwards the request exactly as `host_create_ex` does.
- `src/meta/meta_apply/create.c`, `create_file_batch`: `efs_txn_key_busy` on the parent's inode key before the plain read.

No sleep, retry loop, timeout or bound changed.

## Tests (deterministic)

- `tests/test_k161_retained_create_parent.py` (new, `make test`, row in `tests/budgets.tsv`): cuts the real `server_raft_host_create_retained` out of `raft_host.c`, compiles it against stubs where the plain read misses and the transactional read finds the directory. Cases: directory visible only to the resolving read is submitted (A), an absent directory stays NOT_FOUND (B), an unhosted coordinator forwards (C). Two mutants built into the test (plain read again, no forward) are killed. On the devel source it fails (case A).
- `tests/test_meta_apply.c`, the existing COMMIT-decided, RESOLVE-pending fixture: a CREATE applied inside that directory is BUSY, and OK after the resolve. On devel's `create.c` it fails at the new line (`K161 create in a committed-unresolved directory is BUSY`, run on node9900); with the busy check removed it is that same failure.

## Numbers (node9900, kernel 5.14, TCP, 3 members, 8 workers x 1,800 rounds = 14,400 rounds per run beside the POSIX core suite; host load 13 to 34 from other sessions)

| Tree | Runs | Rounds | ENOENT after mkdir | Slow runs (suite timeouts, 145 to 253 s) |
|---|---|---|---|---|
| devel `620c46c37` | 4 | 57,600 | **21** (6, 0, 10, 5) | 3 of 4: 6, 10, 5; the fast run (33 s) had 0 |
| devel + step 1 only | 3 | 43,200 | 8 (6, 2, 0) | 2 of 3 |
| devel + both steps | 6 | 86,400 | **0** | 3 of 6 (199.6 s, 204.4 s, 145.6 s): 0 |

Alone (800 rounds, no suite): 0. The earlier X5 rate (20 of 14,400 per slow run set) matches. Fast runs show 0 on every tree, so only the slow runs discriminate: 21 in 43,200 slow-run rounds on devel, 0 in 43,200 with the fix; the 95% upper bound for 0 of 43,200 is about 1 in 14,000.

## Reproduce

On a Linux host with FUSE (`EFS_FUSE_PREFIX` set, `TMPDIR` private): `make -j16 all efsd tests/faults/efsd efs-mgmt`, then `K161_SUITE=1 K161_ROUNDS=1800 python3 scripts/evidence/k161/mkdir_create_loop.py` (prints `MKDIR-CREATE {json}` with load, failures and, per failure, `stat_d` and `second_open`; exit 1 on a failure; `K161_KEEP=1` keeps the work tree with the mount and member logs; `K161_TRACE=1` sets `EFS_OPID_TRACE_VERBOSE`). Only runs of 145 s or longer (the suite timing out under load) show the failure. Raw logs stay on node9900 in `~/efs-artifacts/y4-k161-20261122/` (`SHA256SUMS` there); the unit tests need no cluster.

## Checks

All on node9900 (Linux), from a tree of this branch's source (docs from devel), logs in `~/efs-artifacts/y4-k161-20261122/` (`SHA256SUMS`; `base2-run-logs/` and `fix2-run-logs/` hold the mount and member logs of one failing devel run and one step-1-only run):

| Check | Result |
|---|---|
| `make -j16 test` (after the two splice tests below were adapted) | rc 0 |
| `tests/sanitizer_check.sh tsan` | VERDICT PASS, 70 run, 0 failed (819 s) |
| `tests/sanitizer_check.sh asan` | VERDICT PASS, 84 run, 0 failed (518 s) |
| `tests/test_meta_apply` on devel's `create.c` | FAIL at the new K161 line (rc 1) |
| `tests/test_meta_apply` on the fix | OK |
| `tests/test_k161_retained_create_parent.py` on devel's `raft_host.c` | FAIL (case A) |
| reproducer, devel / fix | see the table above |

The sanitizer runs were made before I adapted `tests/test_k136_create_capture.py` (stub for `efs_txn_key_busy`) and `tests/test_retained_create_authority.py` (stub for the transactional read); those are test-only edits and the product code was identical. The first `make test` stopped on missing `docs/` and on stray AppleDouble `._*` files from my own copy (both mine, not the product); the run reported here is the clean one. Mac: `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py` and `make docs-check` (see the final report).

## Not verified

- The same plain parent read exists in other server handlers and could give the same ENOENT for other operations in a just-made directory: `server_raft_host_mkdir` (stage 4, `raft_host.c` about line 21920; the MKDIR admission path is Y3's), the rmdir, rename, link and symlink handlers that call `efs_meta_apply_get_inode(h->kv, parent, ...)` before proposing (about lines 22450, 22833, 23197 and 19376). The reproducer only creates files, so mkdir-in-a-fresh-directory and the others were not exercised; I did not touch them.
- The apply sites other than `create_file_batch` that read an inode row plainly (readdir, symlink target reads) were not audited beyond the ones named above.
- RDMA, other kernels, a 4-member cluster, and runs beside leader moves or a halted member.
- Step 1 as the devel-tree origin is inferred (see "What was traced").
- Whether the client's BUSY retry of a CREATE is bounded in a way that a very slow RESOLVE could still surface EBUSY: not observed in 86,400 rounds.

## Text for the K row

- Summary: A file create returned ENOENT right after a successful mkdir of its parent, under load (about 1 in 2,700 rounds beside the POSIX suite when the suite times out).
- Cause: A cross-group MKDIR replies when its decision is committed, but the new directory's inode row is an intent on its own group until RESOLVE applies. `server_raft_host_create_retained` and the apply `create_file_batch` read that row with the plain getter, which does not see an intent, and answered NOT_FOUND.
- Owners: `src/server/raft_host.c` (`server_raft_host_create_retained`), `src/meta/meta_apply/create.c` (`create_file_batch`); same class, not fixed: the plain parent reads in `server_raft_host_mkdir`, rmdir, rename, link and symlink handlers.
- Reproducer: `K161_SUITE=1 K161_ROUNDS=1800 python3 scripts/evidence/k161/mkdir_create_loop.py` (node9900: devel 21 in 57,600 rounds, fixed 0 in 86,400); deterministic: `tests/test_k161_retained_create_parent.py` and the K161 lines in `tests/test_meta_apply.c`.
- Invariant: A mkdir that returned success is visible to every later operation from the same mount: a create, mkdir, link or symlink inside it never answers ENOENT; while the directory's row is an unresolved intent the answer is BUSY (retried), never NOT_FOUND.
- Owed: the sibling plain parent reads above (a live reproducer for mkdir-in-a-fresh-directory), then a longer loaded run on 4 members.
- Blocks alpha: yes until the sibling handlers are fixed or shown unreachable; the file-create path itself no longer blocks.
