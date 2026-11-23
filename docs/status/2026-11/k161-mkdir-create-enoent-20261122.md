# K161: a file create returned ENOENT right after a successful mkdir of its parent

**Verdict: FIXED in source, VERIFY owed on Linux (round 2 code was not built or run: the hosts were unreachable when this page was written).** The ENOENT came from plain, intent-blind reads of a just-made directory's inode row. Round 2 puts every parent read on the create path, and the namespace handlers that name a possibly just-made directory, behind two shared readers. Source of the sighting: K158 page (`docs/status/2026-11/k158-link-symlink-20261122.md` on branch `claude/x5-k158-link-symlink`) section "Other finding" (session X5, `open(d/t, 'wb')` after `os.mkdir(d)`, 20 of about 14,400 rounds beside the POSIX suite and 8 gate jobs). Tested source for the numbers below: devel `620c46c37` plus round 1 of this branch; the final head is rebased on devel `c60946b3f`.

## Cause

`mkdir` of a directory whose inode lands on a different Raft group than its parent is a cross-group transaction. The reply is sent when the decision is committed; the new directory's inode row on its own group is still a PREPAREd intent until the RESOLVE entry is applied there, a moment later. Under load that moment is long (the failing runs show 400 ms read waits and 15 s suite timeouts). The plain getter `efs_meta_apply_get_inode` does not see an intent and answers NOT_FOUND. A create inside the new directory goes to the group that owns the directory's row, and three steps read that row plainly:

1. `server_raft_host_create_retained` (`src/server/raft_host.c`) read the parent before routing. NOT_FOUND went back as `EFS_ERR_NOT_FOUND`, the mount logged `create t failed (err efs_rc=-3)`, the application saw ENOENT.
2. `create_file_batch` (`src/meta/meta_apply/create.c`), the replicated apply of CREATE, read the parent plainly too. With step 1 fixed alone the failures moved here: member logs showed `raft-host: apply create rc=-3 index=9866 parent=463 name=t` on all three members.
3. (Round 2, found by review) `host_expiry_collect` read each ancestor plainly. `host_create_ex` calls it whenever expiry folders exist, so the handler's own read saw the directory and the expiry walk did not.

`stat(d)` and `getattr` succeed at once because they use the resolving reader.

## What was traced, and what was inferred

Traced (step 1 fixed only): the failing request is the retained CREATE (`EFS_MSG_CREATE_RETAINED`), the answer is NOT_FOUND from the apply of the CREATE on the owning group, on all three members, the mount line carries `efs_rc=-3`. Inferred: on unfixed devel the same NOT_FOUND comes from step 1, because the unfixed runs have 0 `apply create rc=-3` lines but the same mount lines. Step 3 was found by reading, not by a failure. The first failing devel run's work tree was deleted before its logs were copied (my mistake); the numbers come from later runs whose logs are kept.

## Fix (round 2)

- `efs_meta_apply_get_parent_row` (`src/meta/meta_apply/lookup.c`), used by every apply that takes a directory as parent: the plain read; only when the row is absent, `efs_txn_key_exclusive` on its key (an intent only, never the pending-REDUCE test of `efs_txn_key_busy`, because D25 reductions take no exclusive guard); an exclusive intent answers BUSY (replicated state, deterministic, the client retries), no intent keeps NOT_FOUND. Users: `create_file_batch`, `mkdir_batch`, and in `namespace.c` the local unlink parent, link destination parent, rename source and destination parent. The guarded unlink applies were left alone (X3's area).
- `host_get_dir_row(h, ino, covered, row)` (`raft_host.c`), used by the handlers: the transactional reader with `host_txn_read_coord`, the caller's `covered` goes in and the read's comes back (no second ReadIndex), an unhosted coordinator is NOT_PRIMARY. Users: `server_raft_host_create_retained` (an unhosted coordinator forwards, as before), `host_expiry_collect` (each ancestor; a RESOLVE during the walk already turns into BUSY through the pver check), `server_raft_host_mkdir` (parent and the post-commit child read), `server_raft_host_link` and `server_raft_host_rename_at` (new parent), `server_raft_host_readdir` (first parent read).
- Not changed: the rmdir and unlink handler reads (X3), `host_lookup_plan_group` (a routing hint only), symlink (its apply is `create_file_batch`, covered by the shared reader).

No sleep, retry loop, timeout or bound changed.

## Tests (deterministic)

- `tests/test_k161_retained_create_parent.py` (`make test`, row in `tests/budgets.tsv`): real functions cut out of `raft_host.c` and run against stubs where the plain read misses. Part 1: `server_raft_host_create_retained` (A intent-visible parent is submitted, B absent stays NOT_FOUND, C unhosted coordinator forwards, D the read's coverage reaches the create); mutants plain read, no forward, no covered. Part 2: `host_get_dir_row` (H1 intent reads present, H2 absent stays NOT_FOUND, H3 unhosted is NOT_PRIMARY, H4 other failures keep their code, H5 coverage in and out); mutants plain read, no NOT_PRIMARY, coverage dropped in or out. Part 3 (source text only): mkdir, link, rename_at, readdir take their parent through the helper, mkdir passes its coverage, the retained CREATE has no inline read left. Part 4: `host_expiry_collect` with a directory that is only an intent under a root that carries the expiry policy (E1); mutant plain read. These are helper harnesses plus source structure checks, not a spliced run of each sibling handler.
- `tests/test_meta_apply.c` `test_k161_parent_row_intent`: undecided and COMMIT-decided intent: create, mkdir, link and rename into the directory are BUSY, OK after RESOLVE(COMMIT); ABORT-decided: BUSY, then NOT_FOUND after RESOLVE(ABORT); a pending REDUCE on the parent leaves the create OK; a committed rmdir DEL intent on an existing row: the parent read is OK (the test does not assert that a create under a decided rmdir succeeds; that is the rmdir guard's question and is unchanged).
- Local (Mac) results on the head: the K161 python test, `test_k136_create_capture`, `test_retained_create_authority`, `test_namespace_envelope_fixture`, `test_host_cover_route` pass with all mutants killed. `test_meta_apply` and `test_namespace_bounds` need a Linux build and were not run on the head.

## Numbers (round 1 code, node9900, TCP, 3 members, 8 workers x 1,800 rounds per run beside the POSIX core suite, host load 13 to 34)

| Tree | Runs | Rounds | ENOENT after mkdir | Slow runs (145 to 253 s) |
|---|---|---|---|---|
| devel `620c46c37` | 4 | 57,600 | **21** (6, 0, 10, 5) | 3 of 4 |
| devel + step 1 only | 3 | 43,200 | 8 (6, 2, 0) | 2 of 3 |
| devel + steps 1 and 2 (round 1 code) | 6 | 86,400 | **0** | 3 of 6 |

Per operation on devel `620c46c37` with the extended loop (`K161_OPS=create,mkdir,rename,link,symlink,readdir,rmdir`, 900 rounds, suite on): the 887.7 s run failed create 2, link 2, symlink 3 and 0 for mkdir, rename, readdir, rmdir; two further runs (149.5 s, 478.9 s) failed nothing. So link and symlink in a just-made directory are reproduced live (same cause), while mkdir, rename, readdir and rmdir in one are not reproduced; their fix rests on reading the code and on the unit tests. There are no round 2 per-operation "after" numbers: the one attempt used a stale build (objects newer than the overlaid sources, so the old binaries ran, shown by identical failure counts); those runs are discarded, not reported.

## Reproduce

On a Linux host with FUSE (`EFS_FUSE_PREFIX` set, `TMPDIR` private): `make -j16 all efsd tests/faults/efsd efs-mgmt`, then `K161_SUITE=1 K161_ROUNDS=900 K161_OPS=create,mkdir,rename,link,symlink,readdir,rmdir python3 scripts/evidence/k161/mkdir_create_loop.py` (prints `MKDIR-CREATE {json}` with load, `failures_by_op`, and for the first failures `stat_d`/`second_open`; exit 1 on a failure; `K161_KEEP=1` keeps the work tree; `K161_TRACE=1` sets `EFS_OPID_TRACE_VERBOSE`). Only runs of 145 s or longer show the failure. Raw logs of the round 1 and base runs stay on node9900 in `~/efs-artifacts/y4-k161-20261122/` (`SHA256SUMS` there). The unit tests need no cluster; build with a fresh `make` (never overlay files onto an old tree).

## Checks

| Check | Result |
|---|---|
| Round 1 code: `make test`, `tsan` (70 run, 0 failed), `asan` (84 run, 0 failed), reproducer 0 in 86,400 | PASS on node9900, before round 2 |
| Round 2 head: `make -j16 all efsd`, `make test`, `tests/sanitizer_check.sh tsan` and `asan`, the extended reproducer base vs fix | **NOT RUN, owed** (hosts unreachable) |
| Round 2 head: K161 python test (all mutants killed) and the splice tests named above, on the Mac | PASS |
| `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py`, `make docs-check` | see the final report |

## Not verified

- Everything under "Checks" marked owed: no Linux build, `make test`, sanitizer or reproducer run covers the round 2 code, the expiry walk change included, nor `test_meta_apply` on the head.
- mkdir, rename, readdir and rmdir in a just-made directory were never reproduced live (round 1 base runs: 0). The rmdir and unlink handlers and the guarded unlink applies were not changed (not reachable by reading, X3's area).
- Sibling handler tests are a helper harness plus source-structure checks, not a spliced run of each handler.
- On an unhosted coordinator `host_get_dir_row` answers NOT_PRIMARY from readdir, link and rename (lookup, getattr and the retained create forward instead). By the comment at `set_inode_rc` a hint-less NOT_PRIMARY makes the client back off (50 ms << n, 16 tries) and retry, not spin on one leader; I did not run it, and a very slow RESOLVE could still surface EBUSY after the tries.
- `host_lookup_plan_group` is a routing hint and unchanged. RDMA, a 4-member cluster, leader moves and a halted member were not run.
- Step 1 as the devel origin is inferred; step 3 (expiry walk) was never seen failing.

## Text for the K row

- Summary: A file create (and, by the same cause, link and symlink) returned ENOENT right after a successful mkdir of its parent, under load (about 1 in 2,700 rounds beside the POSIX suite when the suite times out).
- Cause: A cross-group MKDIR replies when its decision is committed, but the new directory's inode row is an intent on its own group until RESOLVE applies. The retained CREATE handler, the CREATE apply and the expiry ancestor walk read that row with the plain getter, which does not see an intent, and answered NOT_FOUND.
- Owners: `src/server/raft_host.c` (`host_get_dir_row`, `server_raft_host_create_retained`, `host_expiry_collect`, `server_raft_host_mkdir`, `server_raft_host_link`, `server_raft_host_rename_at`, `server_raft_host_readdir`), `src/meta/meta_apply/lookup.c` (`efs_meta_apply_get_parent_row`), `create.c`, `namespace.c`.
- Reproducer: `K161_SUITE=1 K161_ROUNDS=900 K161_OPS=create,mkdir,rename,link,symlink,readdir,rmdir python3 scripts/evidence/k161/mkdir_create_loop.py` (node9900, devel: create 2, link 2, symlink 3 in the 887.7 s run; round 1 code: 0 in 86,400 create rounds); deterministic: `tests/test_k161_retained_create_parent.py` and `test_k161_parent_row_intent` in `tests/test_meta_apply.c`.
- Invariant: A mkdir that returned success is visible to every later operation from the same mount: a create, mkdir, link, rename or symlink into it never answers ENOENT; while its row is an unresolved intent the answer is BUSY (retried) or a routing retry, never NOT_FOUND.
- Owed: Linux build, `make test`, tsan, asan and the extended reproducer on the round 2 head; a live reproducer for mkdir, rename, readdir and rmdir; rmdir/unlink handler reads (X3); a longer loaded run on 4 members.
- Blocks alpha: no for the create, link and symlink paths once the owed Linux runs pass; yes until then.
