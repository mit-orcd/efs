# K161: a file create returned ENOENT right after a successful mkdir of its parent

**Verdict: FIXED in source, VERIFY owed on Linux (round 2 code was not built or run: the hosts were unreachable when this page was written).** The ENOENT came from plain, intent-blind reads of a just-made directory's inode row. Rounds 2 and 3 put every read of an inode row that a client operation can reach with a just-made directory behind two shared readers, and the complete audit is the table below (and a test, Parts 6 and 7). Source of the sighting: K158 page (`docs/status/2026-11/k158-link-symlink-20261122.md` on branch `claude/x5-k158-link-symlink`) section "Other finding" (session X5, `open(d/t, 'wb')` after `os.mkdir(d)`, 20 of about 14,400 rounds beside the POSIX suite and 8 gate jobs). Tested source for the numbers below: devel `620c46c37` plus round 1 of this branch; the branch has devel `c60946b3f` merged in (merge commit `6ff179c30`, not a rebase).

## Cause

`mkdir` of a directory whose inode lands on a different Raft group than its parent is a cross-group transaction. The reply is sent when the decision is committed; the new directory's inode row on its own group is still a PREPAREd intent until the RESOLVE entry is applied there, a moment later. Under load that moment is long (the failing runs show 400 ms read waits and 15 s suite timeouts). The plain getter `efs_meta_apply_get_inode` does not see an intent and answers NOT_FOUND. A create inside the new directory goes to the group that owns the directory's row, and three steps read that row plainly:

1. `server_raft_host_create_retained` (`src/server/raft_host.c`) read the parent before routing. NOT_FOUND went back as `EFS_ERR_NOT_FOUND`, the mount logged `create t failed (err efs_rc=-3)`, the application saw ENOENT.
2. `create_file_batch` (`src/meta/meta_apply/create.c`), the replicated apply of CREATE, read the parent plainly too. With step 1 fixed alone the failures moved here: member logs showed `raft-host: apply create rc=-3 index=9866 parent=463 name=t` on all three members.
3. (Round 2, found by review) `host_expiry_collect` read each ancestor plainly (`host_create_ex` calls it whenever expiry folders exist).
4. (Round 3, found by review and by the audit) the same plain read in: the second read of `server_raft_host_readdir`; `host_pver_guard_chain` (rename of a directory into a just-made one); `host_expiry_policy_txn`; the handler pre-reads of setattr and utimens (and the applies `efs_meta_apply_setattr` and `efs_meta_apply_utimens`, which receipted NOT_FOUND, so a retry could not recover); setxattr, getxattr, listxattr (`xattr.c`, the set receipted NOT_FOUND); the directory read of `readdir_impl`; the flock and hold handlers and `check_gen` (`lock.c`) and `efs_lease_open` (`session.c`); the source of a link; the expiry query reads in `server_raft_host_submit`.

`stat(d)` and `getattr` succeed at once because they use the resolving reader.

## What was traced, and what was inferred

Traced (step 1 fixed only): the failing request is the retained CREATE (`EFS_MSG_CREATE_RETAINED`), the answer is NOT_FOUND from the apply of the CREATE on the owning group, on all three members, the mount line carries `efs_rc=-3`. Inferred: on unfixed devel the same NOT_FOUND comes from step 1, because the unfixed runs have 0 `apply create rc=-3` lines but the same mount lines. Step 3 was found by reading, not by a failure. The first failing devel run's work tree was deleted before its logs were copied (my mistake); the numbers come from later runs whose logs are kept.

## Fix (rounds 2 and 3)

- `efs_meta_apply_get_parent_row` (declared in `include/efs/meta_apply.h`, defined in `src/meta/meta_apply/lookup.c`): the plain read; only when the row is absent, `efs_txn_key_exclusive` on its key (an intent only, never the pending-REDUCE test of `efs_txn_key_busy`, because D25 reductions take no exclusive guard); an exclusive intent answers BUSY (replicated state, deterministic, the client retries), no intent keeps NOT_FOUND. Used by `create_file_batch`, `mkdir_batch`, the local unlink parent, link destination parent, rename source and destination parent (`namespace.c`), `efs_meta_apply_setattr`, `efs_meta_apply_utimens`, `efs_meta_apply_xattr_op`, `efs_meta_xattr_get`, `efs_meta_xattr_list`, `readdir_impl` (both reads), `check_gen`, `efs_lease_open`.
- `host_get_dir_row(h, ino, covered, row)` (`raft_host.c`), the one name for the handler-side read of a directory row: the transactional reader with `host_txn_read_coord`; the caller's `covered` goes in and the read's comes back; an unhosted coordinator is NOT_PRIMARY. Used by `server_raft_host_create_retained` (an unhosted coordinator forwards), `host_expiry_collect`, `host_pver_guard_chain`, `host_expiry_policy_txn`, `host_utimens`, `server_raft_host_setattr`, mkdir (parent and the post-commit child), link (new parent and the source), rename_at (new parent), readdir (both reads), flock, hold, and the two expiry query reads in `server_raft_host_submit`.
- (Round 4) `server_raft_host_setattr` (chmod, chown) and `host_utimens` waited with `host_wait_settled`, which throws the apply's verdict away: the apply's BUSY for a directory that is still an intent wrote and receipted nothing, the handler read the unchanged row back and answered OK (a silent no-op: mode unchanged, `touch -a` ignored). Both now wait with `host_wait_verdict`, so BUSY reaches the client, which retries under the same op-id. `efs_lease_hold_apply` (`session.c`) reads through `efs_meta_apply_get_parent_row` too (a file made by a cross-group create is an intent as well, so an open-hold was receipted NOT_FOUND).
- Every other wait after a propose, checked by reading: all other handlers use `host_wait_verdict` (directly or through `host_propose_wait`). `host_wait_settled` is left only in the recovery wrapper (`raft_host.c` about line 9817, which uses it when the caller does not want the verdict: DECIDE/RESOLVE of recovery, none of the new probes is on that path). `host_wait_applied_own` without a verdict is used by the forwarded-command helper (about line 9836, GC and recovery commands), the PREPARE/RESOLVE reference wait (`host_wait_refs`, PREPARE outcomes are read back by the transaction) and the publication batch wait (files). None is a client operation whose apply can now answer BUSY from the new probes.
- Not changed, with the reason in the audit: the rmdir and unlink handler reads, the rename source parent and victim, `lookup_path`, `host_lookup_plan_group`, and the file-only paths.

No sleep, retry loop, timeout or bound changed.

## Tests (deterministic)

- `tests/test_k161_retained_create_parent.py` (`make test`, row in `tests/budgets.tsv`, 10 s ceiling kept): real functions cut out of `raft_host.c` and run against stubs where the plain read misses. Part 1 `server_raft_host_create_retained` (A intent-visible parent submitted, B absent stays NOT_FOUND, C unhosted coordinator forwards, D coverage reaches the create; mutants plain read, no forward, no covered). Part 2 `host_get_dir_row` (H1 to H5; mutants plain read, no NOT_PRIMARY, coverage dropped in or out). Part 3 source text: mkdir, link, rename_at, readdir (now with no plain read left), the retained CREATE. Part 4 `host_expiry_collect` (E1; mutant plain read). Part 5 `host_pver_guard_chain` with a just-made directory as the destination parent (G1; mutant plain read). Part 6 the audit as a test: every plain inode-row read left in `raft_host.c` is in a table with its reason, every function that uses the helper is in a table with its count, and 13 mutants (one helper read per function turned plain) must each fail the audit. Part 7: eleven apply readers (`create_file_batch`, `mkdir_batch`, setattr, utimens, xattr set/get/list, `readdir_impl`, `check_gen`, `efs_lease_open`, `efs_lease_hold_apply`) contain `efs_meta_apply_get_parent_row` and no plain read. Handlers that are too large to splice (readdir, setattr, utimens, expiry policy, flock, hold, link, rename_at, mkdir) are covered by Parts 2, 3 and 6, not by a run of the whole handler.
- Part 8 (round 4): the real `server_raft_host_setattr` (mode, and an atime-only call through the real `host_utimens`) run against stubs where the row is only an intent and the apply answers BUSY: the client must get BUSY (S1, S2); the mutant that waits with `host_wait_settled` again is killed.
- The existing handler-splice tests that run the real `server_raft_host_setattr`, `host_utimens` and the real apply on an in-memory KV (`tests/test_u4_setattr_receipt.py`, `tests/test_u4_utimens_receipt.py`) now model the propose faithfully (the entry's apply verdict is only reachable through the verdict wait) and carry the K161 case: a directory that is an intent gives BUSY and an unchanged row. With the settled-wait mutant the setattr one fails at the new assertion and the utimens one at its INVAL case.
- Splice tests that broke on rounds 2 and 3 and that I had not run until round 4 (they would have failed `make test`): `test_lookup_replacement`, `test_txn_coord_read_index`, `test_txn_read_reuse` (fixed by placing `host_get_dir_row` after `stat_to_inode`, outside their slices), `test_u4_flock_receipt`, `test_u4_hold_receipt`, `test_u4_wait_terminal`, `test_u4_wait_wire`, `test_readdir_source_cursor` (stub for the helper), `test_namespace_envelope_fixture`, `test_namespace_bounds` (stub; this one needs `libefs.a` and was not run on the Mac). Every Mac-runnable test that mentions the changed files and functions passes now; the ones that need `libefs.a`, a faults binary or Linux headers were not run.
- `tests/test_meta_apply.c` `test_k161_orphan_unlink` (new; Linux run owed): an orphan dentry is repaired, a dentry whose inode row is an unresolved intent is BUSY, and an open-hold of that file is BUSY (`efs_lease_hold_apply`). `test_k161_parent_row_intent` now also renames a directory (`m`) into the just-made directory end to end: BUSY while the intent lasts, OK and visible in the new parent after RESOLVE.
- `tests/test_meta_apply.c` `test_k161_parent_row_intent` (runs the applies; Linux run owed): undecided and COMMIT-decided intent: create, mkdir, link, rename, chmod, utimens, setxattr, getxattr, listxattr and listing the directory are all BUSY, and OK after RESOLVE(COMMIT); ABORT-decided: BUSY, then NOT_FOUND after RESOLVE(ABORT); a pending REDUCE on the parent leaves the create OK; a committed rmdir DEL intent on an existing row: the parent read is OK (no create is asserted there, see below).
- Mutants of the applies (turning `efs_meta_apply_get_parent_row` back into the plain read) are killed in the Mac test by Part 7 and in the C test by the BUSY cases; the C run is owed.

## Audit: every read of an inode row that a client operation can reach with a just-made directory

Method: every call of `efs_meta_apply_get_inode(` (plain) and of the transactional variants in `src/` (raft_host.c by me; `src/meta`, `src/kv`, `src/server/packer.c`, `src/sim` by a read-only review agent whose table I spot-checked against the code). A directory made by a cross-group mkdir is an intent until RESOLVE; "helper" means `host_get_dir_row` (handlers) or `efs_meta_apply_get_parent_row` (applies).

`src/server/raft_host.c` (Part 6 pins this table):

| Function (site) | Operation | Reads through | Why NOT_FOUND is right where plain |
|---|---|---|---|
| `server_raft_host_create_retained`, `host_create_ex` via `host_expiry_collect` | create/open O_CREAT | helper | |
| `server_raft_host_mkdir` (parent, child), `server_raft_host_link` (new parent, source), `server_raft_host_rename_at` (new parent), `host_pver_guard_chain` | mkdir, link, rename into | helper | |
| `server_raft_host_readdir` (both reads), `server_raft_host_flock`, `server_raft_host_hold`, `server_raft_host_setattr`, `host_utimens`, `host_expiry_policy_txn`, two reads in `server_raft_host_submit` | listing, flock, hold, chmod/chown, utimens, expiry policy and queries | helper | |
| `server_raft_host_rmdir`, `host_unlink_txn`, `host_unlink_impl` (parent) | rmdir/unlink of a name | plain | a directory with a child is resolved (create into an intent is BUSY), so the name cannot exist yet: ENOENT is true |
| `host_unlink_txn` (expiry root), `host_unlink_impl` (reply stat) | | plain | NOT_FOUND maps to STALE; a miss falls back to the receipt |
| `server_raft_host_rename_at` (source parent, victim) | rename | plain | the source parent holds the source name, so it is resolved; a missing victim becomes STALE and the client re-runs |
| `server_raft_host_setattr` (replay read after a known receipt) | chmod replay | plain | NOT_FOUND answers OK: the effect already happened |
| `server_raft_host_lookup_path` (2) | path lookup | plain | falls back to the per-component walk through the resolving reader |
| `host_lookup_plan_group` | routing | plain | a hint only |
| `host_retained_create_proof` | create replay | plain | reads the row of a receipt that already exists |
| `host_dir_migrate_txn`, `host_dir_migrate`, `host_dir_spread_pass` | directory spreading | plain | existing directories the pass names; absence skips |
| `host_expiry_update_txn` | expiry renew | plain | parent of an existing record, born in a resolved directory |
| `server_raft_host_inode_reaped` | | plain | NOT_FOUND is followed by the explicit `efs_txn_key_busy` probe |
| `host_lease_close_effects`, `host_gc_trunc_pass`, `host_fault_remove_placement`, `host_read_inode_lanes_mask`, `server_raft_host_status`, `host_resolve_caught_up` | internal | plain | gone inode means nothing to do, hints, the root row, or NOT_FOUND mapped to BUSY |
| `host_pub_pack_inner`, `host_pub_unit_commit`, `server_raft_host_report` (2) | publication, REPORT | plain | files only |

`src/meta` and others (from the review agent; verdict (a) means fixed in this branch):

| File | Sites | Verdict |
|---|---|---|
| `attr.c` | `efs_meta_apply_utimens` | (a) fixed; `efs_meta_apply_epoch_fence`: files only |
| `namespace.c` | `efs_meta_apply_setattr` | (a) fixed; unlink parent, victim, expiry root, `name_in_group`, orphan unlink (the inode-key `efs_txn_key_busy` runs before its read; test added), renew: plain is right (parents cannot hold a child while an intent; victims map to STALE; files only); `efs_meta_apply_expiry_policy` has no production caller (the policy-set path is the transaction `host_expiry_policy_txn`), left plain |
| `namespace.c:796` `dir_is_under`, `lookup.c:368` `efs_meta_apply_lookup_path` | | no caller in `src/server` or `src/sim` (unit tests only); left plain, reported |
| `lookup.c` | `get_parent_row`, `inode_read_tx` fallback, `efs_meta_apply_resolve` | the fixed reader; by design; same-group only, dentry without a row is IO, not NOT_FOUND |
| `readdir.c` | `readdir_impl` (2 reads), also reached by rmdir's emptiness check (`raft_host.c` about line 22606): `mkdir d; rmdir d` in the window now answers BUSY (retried) where it answered ENOENT | (a) fixed; rmdir parent and victim reads: plain is right (as unlink; the victim is same-group) |
| `xattr.c` | set, get, list | (a) fixed |
| `lock.c` `check_gen`, `session.c` `efs_lease_open`, `efs_lease_hold_apply` | | the agent could not show the client never locks or leases a directory; made intent-aware (BUSY) rather than argued |
| `create.c` | `expiry_local_default` | plain is right: `efs_txn_key_busy` runs first |
| `pins.c`, `pub_stage.c`, `publish.c`, `chunk.c`, `append.c`, `append_plan.c`, `lanes.c`, `pack.c`, `reclaim.c`, `sweep.c`, `tsweep.c`, `init.c`, `session.c` (other sites), `dir_layout.c`, `packer.c`, `query_disk.c` | | files only, internal sweeps, intent-aware by an earlier `key_exclusive`/`key_busy`, or a split that needs a resolved parent: plain is right |
| `query_walk.h`, `check.c` | name search walk, fsck | not a client operation: an unresolved child stops a query / reports IO; left, reported |
| `src/sim/*` | model | mirrors the plain reader; no production effect |

## A create under a decided rmdir, and BUSY receipts

- Where a create under a committed rmdir is refused: `create_file_batch` has no intent check of its own when the row exists, but every apply write goes through `meta_write_batch` (`create.c:360`), whose `meta_write_check_as` (`src/meta/meta_apply/rows.c:20` to `30`) refuses a PUT of an inode row that carries an exclusive intent. For a LOCAL-layout parent the create writes the parent row (`touch_parent`), so a DEL intent on it makes the create BUSY. For a HASHED parent the create does not write the parent row; I did not trace the lane guards of the rmdir for that case: by reading it is not proved. Reported as a possible separate defect, not changed here; this branch does not change that behaviour.
- A BUSY from `create_file_batch`'s parent read returns before any receipt is built (`opid_item` is reached only at the end); the apply wrapper in `raft_host.c` (about line 1834) only logs and returns the code. `efs_meta_apply_setattr` returns BUSY before `opid_item` ("storage/intent failure is retryable, never receipted"), `efs_meta_apply_utimens` and `efs_meta_apply_xattr_op` jump to the receipt label only for NOT_FOUND. So a BUSY from these applies is never a receipt. Verified by reading, not run.

## Possible separate defect (not fixed here): a create racing a committed rmdir of a HASHED directory

Trace by reading to a yes: **yes, a create can succeed into a directory whose rmdir has prepared, and the rmdir then commits.** (Not run.)

1. The rmdir of a HASHED directory with the child on another group takes the transaction path (`raft_host.c` about 22600 to 22810): the handler observes each lane's dseq witness (`efs_txn_dseq_observe`), PREPAREs by-value GUARDs on them (`efs_txn_prepare_guard`, `src/meta/txn.c:702`: the value must equal the observation *at PREPARE time*, and no EXCL may be prepared over it) and an exclusive DEL intent on the directory's inode row, then decides and RESOLVEs.
2. RESOLVE of a GUARD only deletes the guard record (`txn.c` about 2154); it re-checks nothing. A guard protects only against writers that ask: `efs_txn_key_guarded` is called by `append_plan.c`, `expiry.c`, `session.c` and `query_disk.c`, never by the create apply.
3. The create apply (`create_file_batch`, and the captured-parent variant at `create.c:108-120`, which does not read the parent row at all) writes: the dentry, the child inode row, the allocation, the dseq witness (`dseq_bump`, `rows.c:268`, no guard check), the lane stamp (`dir_lane_stamp`, kind LANE: `meta_write_check_as` tests only for an EXCL on the lane row, and the rmdir put none there) and, only when the directory's lane bit is new (`create.c:253` to `257`), the parent row, which is the one write that the DEL intent refuses. With the lane bit already set (a spread directory that held entries) none of these writes is refused.
4. So between the rmdir's PREPARE and its RESOLVE(COMMIT) a create into that directory returns success, the dseq moves past the guarded value (nothing re-checks it), and RESOLVE deletes the directory row: a file whose dentry and inode exist under a removed directory. A LOCAL directory is not exposed: the create writes the parent row and `rows.c:24` to `27` refuses it.

Reproducer plan (Linux, fault build `tests/faults/efsd`, 3 members, `EFS_FAULT_DIR_SPREAD_MIN=64`, one mount):
- Setup: `mkdir d`, create 100 files in it (the directory spreads to HASHED), `unlink` all of them (it is empty and keeps its lane bits). Make `d`'s inode group differ from the groups of its lanes (`efs-mgmt` placement or retry mkdir names until it is cross-group).
- Set `EFS_FAULT_REMOVE_HOLD_PREPARED_FILE=<path>` for the leader (the hook `host_fault_hold_file` at about line 22809 holds the rmdir after PREPARE and before the decision). Run `rmdir d` in the background: it parks at the hook. While it is parked run `open("d/new", O_CREAT|O_EXCL|O_WRONLY)` and keep the fd. Release the hold.
- Defect shown if: the create returned a valid fd (not ENOENT, not EBUSY) AND `rmdir d` returned 0 AND afterwards `stat("d")` is ENOENT while `fstat(fd)` shows `st_nlink == 1` (or `efs-mgmt` dentry/kvdigest shows a dentry under the removed directory's inode). Correct behaviour: either the create fails (BUSY or ENOENT) or the rmdir fails (ENOTEMPTY/STALE).
- Without the hold, the same sequence in a loop of `mkdir`, spread, `rmdir` racing `creat` shows it only as a rare race; the hold is the deterministic form.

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
| Round 1 code: `make test`, `tsan` (70 run, 0 failed), `asan` (84 run, 0 failed), reproducer 0 in 86,400 | PASS on node9900, before rounds 2 and 3 |
| Head: `make -j16 all efsd`, `make test`, `tests/sanitizer_check.sh tsan` and `asan`, `tests/test_meta_apply` (and its fail-on-devel check), the extended reproducer devel vs head | **NOT RUN, owed** (hosts unreachable) |
| Head, Mac: `python3 tests/test_k161_retained_create_parent.py` (Parts 1 to 7, 15 mutants killed) | PASS |
| Head, Mac: `test_k136_create_capture`, `test_retained_create_authority`, `test_namespace_envelope_fixture`, `test_host_cover_route` | PASS |
| Head, Mac: `-fsyntax-only` of `test_meta_apply.c`, `xattr.c`, `readdir.c`, `attr.c`, `namespace.c`, `lock.c`, `session.c` | no errors (`raft_host.c` needs Linux headers: not compiled) |
| Head, Mac: `python3 tests/test_make_test_recipe.py`, `python3 scripts/gen_settings.py --check` | PASS (budgets 168 rows) |
| Head, Mac: `sh scripts/rebuild-code-graph.sh`, `python3 tests/test_code_graph.py`, `make docs-check` | PASS (graph 23k nodes; 8 known-bug checks; `make docs-check` rc 0 after adding `host_get_dir_row` to the raft-host concern map) |

## Not verified

- Everything marked owed above: no Linux build, `make test`, sanitizer, `test_meta_apply` or reproducer run covers rounds 2 and 3. The C cases in `tests/test_meta_apply.c` were only syntax-checked.
- Source-text checks only (no run of the handler): readdir (both reads), `host_expiry_policy_txn`, the two `submit` reads, flock, hold, link (both), rename_at, mkdir (both); on the apply side `check_gen` and `efs_lease_open`. Setattr and utimens (Part 8) and the helper, expiry walk and ancestry chain run. The live per-operation reproducer on Linux (`K161_OPS=...`) is the behavioural test of the source-text sites and is owed.
- mkdir, rename, readdir and rmdir in a just-made directory were never reproduced live (round 1 base runs: 0); link and symlink were (devel: 2 and 3 in one slow run).
- The audit of `src/meta` is a review agent's read, which I spot-checked at the fixed sites and at `rows.c`; the "plain is right" verdicts for the file-only paths were not each re-derived. Sites left plain and reported: `dir_is_under` and `efs_meta_apply_lookup_path` (no production caller), `query_walk.h`, `check.c`.
- A create under a decided rmdir: refusal shown by reading for a LOCAL-layout parent (`rows.c:20` to `30` through `create.c:360`); for a HASHED parent the rmdir's lane guards were not traced. Possible separate defect, not fixed here.
- On an unhosted coordinator `host_get_dir_row` answers NOT_PRIMARY from readdir, link, rename and the others, where lookup, getattr and the retained create forward. By the comment at `set_inode_rc` a hint-less NOT_PRIMARY makes the client back off (50 ms << n) and retry, not spin on one leader. The 16 tries bound holds only for calls without a deadline (`src/client/inode_rpc.c:1110`: with a deadline the loop runs until it); I did not run it, and a very slow RESOLVE could still surface EBUSY after the tries or the deadline.
- RDMA, a 4-member cluster, leader moves and a halted member were not run. Step 1 as the devel origin is inferred; steps 3 and 4 were never seen failing.

## Text for the K row

- Summary: A file create (and, by the same cause, link and symlink, and by reading chmod and utimens (ENOENT, or a silent OK through the settled wait), xattr ops, listing, flock and expiry queries) returned ENOENT right after a successful mkdir of the parent or directory, under load (about 1 in 2,700 rounds beside the POSIX suite when the suite times out).
- Cause (replacement text): A cross-group MKDIR replies when its decision is committed, but the new directory's inode row stays an exclusive intent on its own group until RESOLVE applies. The plain row reader does not see an intent and answers NOT_FOUND; a retained CREATE, the CREATE apply, the expiry ancestor walk, the rename ancestry guard, setattr/utimens (whose applies also receipted the NOT_FOUND), xattr ops and listing read the row that way. Handlers now read through `host_get_dir_row` (the transactional reader) and applies through `efs_meta_apply_get_parent_row` (BUSY on an exclusive intent).
- Owners: `src/server/raft_host.c` (`host_get_dir_row` and its users, listed on the page), `src/meta/meta_apply/lookup.c` (`efs_meta_apply_get_parent_row`) and its users in `create.c`, `namespace.c`, `attr.c`, `xattr.c`, `readdir.c`, `src/meta/lock.c`, `src/meta/session.c`.
- Reproducer: `K161_SUITE=1 K161_ROUNDS=900 K161_OPS=create,mkdir,rename,link,symlink,readdir,rmdir python3 scripts/evidence/k161/mkdir_create_loop.py` (node9900, devel: create 2, link 2, symlink 3 in the 887.7 s run; round 1 code: 0 in 86,400 create rounds); deterministic: `tests/test_k161_retained_create_parent.py` (Parts 1 to 7) and `test_k161_parent_row_intent` in `tests/test_meta_apply.c`.
- Invariant: A mkdir that returned success is visible to every later operation from the same mount: no operation on or inside it answers ENOENT; while its row is an unresolved intent the answer is BUSY (retried) or a routing retry, never NOT_FOUND, and never a receipted NOT_FOUND.
- Owed: Linux build, `make test`, tsan, asan, `test_meta_apply` and the extended reproducer on the head; a live reproducer for mkdir, rename, readdir and rmdir; a HASHED-parent create under a decided rmdir (possible separate defect); a longer loaded run on 4 members.
- Blocks alpha: no for the create, link and symlink paths once the owed Linux runs pass; yes until then.

## Round 5 nits

- utimens `expect_gen`: it comes from the txn-aware read while the apply compares the plain row. They cannot differ in generation, because a row an intent replaces keeps its generation and inode numbers are reused only through an absent row, where the apply answers BUSY before it compares. STALE cannot appear, so no mapping was added; a comment in `host_utimens` says so.
- Orphan unlink: the test now also checks that `efs_meta_apply_resolve` of the dentry does not itself answer BUSY, so the BUSY must come from the `efs_txn_key_busy(ki)` line in `apply_orphan_unlink`. The Mac source check in `tests/test_k161_retained_create_parent.py` fails if that line is removed or changed. The C run of `test_meta_apply` on that mutant is owed on Linux.

## K164 reproducer run (Nov 23, fstor007)

Purpose: K164 (a create racing a prepared rmdir of a HASHED directory). Verdict: NOT REPRODUCED on devel `c60946b3f` and on `merge-wave117` `89dde88a6`; PASS for the invariant in those runs, not a proof for every interleaving.

- Driver: `scripts/evidence/k164/rmdir_create_race.py`. Fault builds (`make -j16 all efsd tests/faults/symlink-replay-client tests/faults/efsd`, `EFS_FUSE_PREFIX` set), 3 loopback members on private TCP ports, one mount, `EFS_FAULT_DIR_SPREAD_MIN=64`, `d` made HASHED (100 files created and unlinked; DSEQ rows 30 and 29 in the two groups prove the split), rmdir parked after PREPARE (`EFS_FAULT_REMOVE_HOLD_PREPARED_FILE`), `open(d/new, O_CREAT|O_EXCL)` issued while parked, hold released after `K164_PARK` seconds (2 here), then create result, rmdir rc, `stat(d)` and `fstat` are printed. Run as `K164_PARK=2 python3 scripts/evidence/k164/rmdir_create_race.py` from the tree root with `TMPDIR` set.
- Result, 3 runs on each tree: the create does not return while the rmdir is parked (it waits), then answers ENOENT; rmdir returns 0; `stat(d)` ENOENT. No descriptor, no dentry under the removed directory.
- A first devel run with `K164_PARK=8` is not a test of the race: the park outlasts the server's abort of an undecided PREPARE (about 6 s), the rmdir answered EIO and `d` survived. Parks must stay under about 6 s.
- Host load 15 to 25 (other sessions' builds). Raw logs on fstor007 `~/efs-artifacts/k161-20261123/k164-*.log`.
- Limits: only the create issued after PREPARE was tested; a create admitted before the PREPARE and applied after it, and the mechanism by which the create waits (which BUSY or intent refuses it), were not traced in these runs.
