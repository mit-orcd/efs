# K167: a descriptor open before a rename-over: the EIO at close and the ENOENT of a held truncate (trace and proposal, Nov 24 2026)

Verdict: **trace complete; the fix is built (sections "Fix (a) as built" and "Fix (b) as built" at the end) with unit tests; host cells in section "Cells after the fix" (NOTRUN until filled).** The text up to "Proposal" is the trace as written on devel `49b09516c`, with its line numbers (since moved: `lease_open_guard` is `session.c:671`, `host_ug_pin_victim` `raft_host.c:22912`, the rename's recheck call `raft_host.c:25788`). Purpose: the K167 row's "Owed" (trace one EIO and one ENOENT on devel, say what the right behaviour is, count opens before and after the pin). Tested source: devel `49b09516c` (K165 merged), built unchanged except for log lines (`scripts/evidence/k167/trace_patch.py`, build id `unknown`). Nothing in `src/` is changed by this page; `src/server/raft_host.c` and `src/client/efs_fuse/open.c` belong to R2's wave for now.

## Result

1. **The EIO is the rename deleting the victim row although a descriptor of it is open.** The rename reads "does an open lease exist" once (`efs_lease_any` at `src/server/raft_host.c:25505`, the `xput` decision: keep the row at nlink 0 for the open lease, or delete it and write a reap marker), then pins the victim (`host_ug_pin_victim`, `raft_host.c:25700`). A writer's lease OPEN edge that is applied between the read and the pin is not seen: the pin does not compare the lease set (it compares ino, generation, revision, size, nlink), and an OPEN edge does not change the row. The rename commits with the DEL; the writer's close finds no row. In all 36 failing inodes of 3 runs the read said "no lease" and an OPEN edge landed between the read and the pin (section "One EIO"). Unlink does not have this window because it reads the lease inside the apply (`src/meta/meta_apply/namespace.c:337`).
2. **The client is right and POSIX is met whenever the lease exists at the decision.** A descriptor opened before an unlink or a rename-over writes, truncates, fsyncs, reads and closes with 0 errors in 120 of 120 rounds of each kind (section "Control").
3. **The ENOENT is a truncate by path, not a descriptor.** `truncate(2)` on a path whose inode a held rename then removes waits out the hold and returns ENOENT at the release (`efs_fuse_truncate_run`, `src/client/efs_fuse/namespace.c:607`). A truncate through a descriptor cannot meet it (the lease keeps the row; control: ftruncate 120 of 120). The kernel retries a path call once when the daemon answers ESTALE; with that answer the truncate lands on the new file (scratch tree: 3 of 3).
4. **Proposal (two small changes, details below):** (a) after the pin, read the lease set again and refuse the attempt (STALE, the client's existing retry) when a lease appeared: 0 close errors in 3 x 1,000 renames, against 11 to 13 failing inodes (15 to 18 close errors) per 1,000 before; (b) answer ESTALE instead of ENOENT for a truncate without a descriptor whose inode is gone.

## What was run

- Host fstor007, 3 loopback members (`tests/k33_daemons.py`, TCP, leaders on node 3), two FUSE mounts, `EFS_RAFT_DBG=1`. Load average 5 to 22 (another session's gates were running; the counts below are per 1,000 renames and per run, not rates). Raw output: `~/efs-artifacts/r2-20261124/` on the ORCD home (shared by fstor007 and node9900; `eio3`, `enoent2`, `ctl`, `fixA`, `fixB`, earlier sets `eio`, `eio2`, `enoent`; `SHA256SUMS` in each directory), not committed.
- EIO runs: `K126_ROUNDS=1000 K126_KEEP=1 K131_WRITE=1 K131_MODES=wronly K131_READERS=1 python3 scripts/evidence/k126/rename_open.py` (mount A renames `tmp` over `f` 1,000 times; mount B loops open O_WRONLY, write 16 bytes, close). Analysis: `python3 scripts/evidence/k167/analyze.py RUN_DIR`.
- ENOENT runs: `HOLD_S=2.5 K165_KEEP=1 python3 scripts/evidence/k165/held_pin_truncate.py` (the rename is parked 2.5 s after its victim pin; `os.truncate(path, 5000)` through the other mount).
- Control: `ROUNDS=20 WBEFORE=0|1 python3 scripts/evidence/k167/open_removed.py` (three runs of each).
- Trace build: copy a tree, `python3 scripts/evidence/k167/trace_patch.py TREE`, `make -j16 all efsd tests/faults/efsd`. Scratch experiments: `python3 scripts/evidence/k167/experiment_patch.py TREE [a] [b]` (not product code).

## One EIO, step by step (devel, run 1, inode 2360618; times in ms from the first line)

| t | where | what |
|---|---|---|
| +20.08 | member n3, session.c lease edge apply | writer's OPEN edge (flags 1) applied: the lease exists |
| +23.79 | n3, `server_raft_host_rename_at` | `R2XPUT held=1`: the rename of the previous round reads the lease, chooses `xput` |
| +24.58 to +25.12 | n3 | its pin answers STALE (`R1REN pin rc=-14`, "victim moved since the caller looked"); the client retries |
| +25.14 | n3 | the writer's CLOSE edge (flags 2) applied: no lease any more |
| +25.15 | mount B | the next open of the same file (`R2FIRST first=1`: it takes a new server lease) |
| +25.48 | n3 | the retried rename reads the lease set: `R2XPUT held=0`, so `xput = 0`: the victim row will be deleted |
| +25.62 | n3 | the new OPEN edge (flags 1, verdict 0) applied: the lease exists again |
| +25.71 | n3 | the pin applies (`R1REN pin rc=0`): it compares the row, not the lease set |
| +27.31 | n3 | the rename resolves with the DEL (`R1REN done rc=0`) |
| +27.32 | mount B, `write.c:7006` | the flush at close: GETCHUNKS of the merge base answers NOT_FOUND (`R2MB rc=-3`); the pipeline's steal returns -3 (`R2PIPE`, `write.c:7785`) |
| +27.32 | mount B, `dcache_retire_gone` (`write.c:7290`) | a getattr also says NOT_FOUND: the unpublished bytes are dropped and a writeback error is recorded (`dcache-inode-gone`) |
| +27.32 | mount B, `efs_fuse_flush_ino` (`src/client/efs_fuse/write.c:753`) | `efs_file_sync_error` returns -1: FUSE FLUSH answers -EIO; `close(2)` returns EIO. The write itself returned 16 |

The write (buffered) never fails; only the close does (`write_errors` {5: n} in every run, `write_call` absent). The error is the client's correct answer to a file that is gone: the missing piece is the lease the rename should have honoured.

## The three runs, and the opens before and after the pin

Per run: 1,000 renames of a 4,092-byte file over `f`; one writer thread on mount B. "Before" and "after" are relative to the successful pin of the same victim inode (`R1REN pin rc=0`), by the start of the open.

| run | renames | opens returning 0 | close EIO (inodes) | opens before the pin: rc 0 / ESTALE | opens after the pin: rc 0 / ESTALE | EIO inodes with held=0 at the read and an OPEN edge before the pin |
|---|---|---|---|---|---|---|
| 1 | 1,000 | 1,409 | 15 (13) | 1,649 / 210 | 2 / 9 | 13 of 13 |
| 2 | 1,000 | 1,324 | 18 (12) | 1,665 / 229 | 1 / 20 | 12 of 12 |
| 3 | 1,000 | 1,348 | 16 (11) | 1,532 / 184 | 1 / 19 | 11 of 11 |

Every merge-base GETCHUNKS and every pipeline steal that failed answered -3 (NOT_FOUND), 13, 12 and 11 times; no ticket-admit STALE (`R2ADM`) and no failed flush completion (`R2FLUSH`) was logged, so the put-ticket path is not involved. All EIO opens had returned 0 before the pin or straddled it by under a millisecond; none started after it (after the pin an open waits for the resolve and then gets ESTALE, so the application re-walks to the new file). Two earlier sets on the same tree (with fewer log lines) gave 5 to 6 and 20 to 26 close errors per 1,000 renames at other loads; the merge-base NOT_FOUND was the same in all of them (`R2MB`, `R2PIPE`).

## Control: the descriptor is fine once the lease exists

`open_removed.py`: mount B opens `f` O_WRONLY and O_RDONLY, mount A removes the name (unlink, or rename of `tmp` over it), then B does pwrite 16 bytes, ftruncate 2,048, fsync, pread 16, close. 20 rounds x 3 runs x (with and without a 16-byte write before the removal) = 120 rounds of each kind: every step returned 0 for unlink and for rename-over (the lease was held before the rename read it). The behaviour K167 asks for already exists; the rename only has to decide on the lease set as it stands when the row is changed.

## One ENOENT, step by step (devel, `held_pin_truncate.py`, hold 2.5 s, 3 runs, ENOENT after 2.53, 2.53 and 2.54 s)

1. `truncate(2)` by path: the kernel has the dentry of the old inode and sends SETATTR(size) without a file handle; `efs_fuse_truncate_run` (`namespace.c:607`) flushes (`R2TR flush rc=0`) and calls `efs_client_truncate` (`src/client/ops.c:1651`).
2. The leader's `host_truncate_lazy` (`raft_host.c:24126`) proposes its entry again and again; the apply refuses each with BUSY (the victim's pin): 48 `applied truncate-lazy ... rc=-13` entries in 2.5 s in every run, the client's pauses between them (`rpc_writer_retry_pause`).
3. The rename resolves; the next attempt's `efs_meta_apply_get_inode_tx` finds no row (`R2TL attempt=0 get_inode_tx rc=-3`), the handler answers NOT_FOUND.
4. `efs_client_truncate` returns -3; `efs_fuse_truncate_run` ends in `efs_rc_to_errno` (`R2TR truncate rc=-3 errno=-2`): ENOENT at the application, while the name exists again (the rename succeeded, `rename: 0`).

In production the pin lasts one rename (milliseconds), so the window is a truncate that arrives during a rename of the same file; the hold only makes it 2.5 s long. `O_TRUNC` on open does not show it: `src/client/efs_fuse/open.c` (the `trc == -ENOENT ? -ESTALE` line) already answers ESTALE there so that the kernel walks the path again.

## What is right for a descriptor that was open before the rename

POSIX: the old file stays usable through every descriptor that was open before the rename until its last close; writes go to the now unnamed file and are lost when the last descriptor closes; a path operation that resolved the old name before the rename may act on either file but never fails because the name was replaced. In EFS terms: (1) the victim keeps its row at nlink 0 while a lease exists (unlink and rename already do this, control above); (2) a close or flush through such a descriptor returns 0; (3) a path-based call whose inode vanished re-resolves the path (ESTALE to the kernel), it does not return ENOENT for a name that exists. Nothing reaches another reader of the replaced file except through descriptors that were open on it; no acknowledged write is lost (the row's reclaim at the last close drops the bytes anyway), which is why the row stays `Blocks alpha: no`.

## Proposal (nothing applied in the repository)

**(a) EIO: re-read the lease set after the pin.** In `server_raft_host_rename_at`, after `host_ug_pin_victim` and `host_ug_pin` succeed and when the decision was `xput == 0` for a regular file at its last link, run `efs_lease_any` again; a lease now present means the pin was applied after an OPEN edge, so release the parts (`host_drop_parts`) and answer STALE: the client's existing retry reads the lease set again and chooses `xput = 1`. After the pin no OPEN edge can land (`lease_open_guard` refuses it while the inode row is under an intent, `src/meta/session.c:606`), so the second read is exact. Scratch measurement (`experiment_patch.py ... a`, fstor007, load 6 to 8): 0 close errors in 3 x 1,000 renames (1,327 to 1,367 opens each; before: 15 to 18 per run); the recheck refused 108, 98 and 152 attempts per 1,000 renames (the writer's open lease often lands inside the window; only 11 to 13 of them per run would have lost the row), each retried by the client in 1 to 3 ms (the 1,000 renames took 5.6 to 6.0 s, against 5.5 to 5.6 s in the earlier runs at lower load). Cost: one local KV prefix scan per rename of a last-link victim, no new sleep, no new bound, no format change. If the retry rate matters, the stronger variant folds the lease-held bit into the pin's guard so the apply itself compares it (the guard struct and `src/meta` apply change; the same STALE path).
   Test to add with it: park the rename at `EFS_FAULT_RENAME_HOLD_CAPTURED_FILE` (after the lease read, before the pin), open and write on mount B, release; the close must return 0 and the bytes must read back through the descriptor; the mutant without the recheck must fail it.

**(b) ENOENT: ESTALE for a truncate without a descriptor.** In `efs_fuse_truncate_run`, return `-ESTALE` for NOT_FOUND when `!(fi && fi->fh)`, as `open.c` already does for `O_TRUNC`. Scratch measurement (`experiment_patch.py ... b`, 3 runs, hold 2.5 s): the truncate returns 0 at the release (2.51 s) and the new file has 5,000 bytes (before: ENOENT, `size_after` 1); the client log shows the second SETATTR on the new inode a millisecond after the first (`R2TR truncate rc=-3` then `rc=0` on another ino). A descriptor-based call is unchanged. The kernel retries a path call once; a second rename inside the retry returns ESTALE to the application (as K159 step 2 for open).

Not proposed: any change to the writer's ENOENT elsewhere, to timeouts or to the client's flush; (a) needs only the handler, (b) one line in `namespace.c`.

## Limitations

- The EIO counts depend on the opener/closer loop (one thread, open-write-close back to back); a process that keeps its descriptor open for long is hit only when its OPEN edge lands in the window, so rare in production, but it is a plain data race and the loop makes it visible.
- All runs are three loopback members on one host. The analysis reads the lease edges on the leader n3 only (the applying member of the victim's group).
- The scratch fixes were measured on single runs of three; (a) has not been run against the K121 and K131 gates; (b) not against the posix suite. Neither is a merge candidate before the R2 wave and a review.
- The EIO rate varies between sets (5 to 26 close errors per 1,000 renames) with the host load, which was not controlled; only the cause is established, not a rate.
- Not done: the same decision in the directory-victim path (`raft_host.c:25457`, a lease on a directory refuses the rename BUSY, not DEL).

Raw captures: `~/efs-artifacts/r2-20261124/{eio,eio2,eio3,enoent,enoent2,ctl,fixA,fixB}` with `SHA256SUMS`; recreate with the commands above from the tested commit. Cleanup: the scripts delete their work directories; the traced trees are `/tmp/efs-r2-*` on fstor007.

## Fix (a) as built: the second read after the pin (code, unit tests; host cells not yet run)

`server_raft_host_rename_at` calls `host_victim_lease_moved` (`src/server/raft_host.c:22900`, call at `:25714`) after `host_ug_pin_victim` and `host_ug_pin`, when the victim is a file the first read judged to have no lease (not xput). A lease found there is STALE: the attempt is dropped (`host_drop_parts`) and the client's retry decides xput from the lease, so the row stays at nlink 0 for the open lease and is reaped at the last close.

**Why the second read is race-free.** The pin is an exact-value EXCL intent on the victim's inode row, and `host_ug_pin_victim` returns only after the pinning entry has applied (`host_wait_refs`). A lease OPEN edge, legacy or identified, applies `lease_open_guard` (`src/meta/session.c:671`, called from `:715`, `:791` and `:1299`), which is `efs_txn_key_exclusive` on that inode row: BUSY while the intent stands. So an OPEN edge either applied before the pin entry (the second read sees it) or is refused until the rename resolves (the lease set cannot grow under the rename). `efs_lease_open_blocked` is the same check K165's REPORT wait uses. No edge can apply after the pin, so the re-read is exact and the comparison need not move into the apply. Open edge ordering inside one group is the log order; the pin and the edge are in the same inode group's log.
Test: `test_k167_pin_refuses_open_edge` (`tests/test_session.c`, a real C test): a prepared exclusive intent on the inode row makes `efs_lease_open_blocked`, the legacy `efs_lease_open` and the identified `efs_lease_guarded_edge_deferred` OPEN answer BUSY and leave `efs_lease_any` at 0; after the abort the same edge applies. (Compiled only on Linux hosts: not run yet.)

`tests/test_k167_victim_lease_recheck.py` compiles the real helper and the real xput decision block: an edge planted between the first read and the pin gives STALE, the retried attempt takes the xput branch, a failed read is the result; three mutants (recheck dropped, lease answers OK, call before the pin) are killed.

## Fix (b) as built: ESTALE for a truncate by path (unit test; host cells not yet run)

`efs_fuse_truncate_run` (`src/client/efs_fuse/namespace.c`) answers `-ESTALE` instead of `-ENOENT` when a truncate with no open handle meets NOT_FOUND, at the access check's `stat_refresh` or at the server's truncate. The kernel retries a path walk once on ESTALE (`do_sys_truncate`, LOOKUP_REVAL) and lands on the file the rename put there; a path that is really gone fails again at the lookup with ENOENT. A handle (ftruncate) keeps ENOENT. Test: `tests/test_k167_truncate_estale.py` (the real function with stubs; 3 mutants killed).

By-path audit, what each returns today for an inode a rename removed (code read, not run): all four go through `efs_fuse_setattr_ino` (`lookup.c:405`), one call per attribute with no shared error path, only `efs_rc_to_errno`.
| call | today | changed |
|---|---|---|
| truncate by path | ENOENT (stat_refresh or server truncate NOT_FOUND) | ESTALE (this fix) |
| chmod | `efs_client_chmod` NOT_FOUND to ENOENT (`namespace.c:423`) | no: does not share the truncate code |
| chown | `stat_refresh` via `fuse_stat_errno`, then ENOENT from `efs_client_chown` | no |
| utimens | ENOENT from `efs_client_utimens`/`both` (`namespace.c:560`) | no |
Linux also retries these on ESTALE, so the same change would apply; left for a decision (and K131's cells do not exercise them).

**Scope of the recheck.** It runs only inside `if (ug.on)`, and `host_ug_capture` (`raft_host.c:22823`) sets `ug.on` only for a regular file at nlink 1 (`S_ISREG` and `nlink == 1`). The other victims cannot lose a lease row to this window: a victim with nlink above 1 is always `xput` (the row is kept, never deleted), and a directory or symlink takes no lease OPEN edge (leases are taken by file opens); a same-group victim is decided inside one apply. The recheck also runs only when the first read said "no lease" (`!xput`): a held lease is never answered STALE.
**Cost.** A row left at nlink 0 with no lease (the lease closed between the retry's read and the reap) is reaped by the next orphan pass; this state is now somewhat more frequent, because an attempt that used to delete the row now keeps it when a lease exists. The refused attempt drops its parts (`host_drop_parts`) and the client retries the rename as a new transaction.
**Live case.** `scripts/evidence/k167/held_capture_open.py` parks the rename after its capture (`EFS_FAULT_RENAME_HOLD_CAPTURED_FILE`), opens the victim for writing on the other mount, releases, and expects: the rename returns 0, the descriptor writes and closes with 0, the destination holds the source's content (`K167H PASS`). Fault build needed; to be run on the unfixed head for the failure and on the fixed head for the pass (see "Cells after the fix").
**Follow-up (not changed).** chmod, chown and utimens by path still return ENOENT for a removed inode (table above); they share only the dispatcher (`lookup.c:405`), so the same ESTALE change would be three more edits, to be decided with the cells.
**Unit tests.** `tests/test_k167_victim_lease_recheck.py` splices the real call-site statement (condition `xist && !xdir && !xput`, after `host_ug_pin` inside `if (ug.on)`) and kills mutants of the product text: call dropped, `!xput` dropped, `xist` dropped, the helper answering OK.

## Cells after the fix (node9900 timed cells, fstor007 live case; Nov 25 2026)

Verdict: **PASS for K167(a) and the live case; K167(b) is covered by its unit test only (no live cell).** Before: devel `ec999268e`; after: the merged tree `7d6f2a5c4` (same `src/` as head `52a6ea4c4`; the later review commit changes one comment in `raft_host.c`). Hosts: node9900 (192 cores, one session at a time; 1-minute load 1.5 to 2.0 before each run, 5-minute load 5 to 6 from the two builds that had just finished, one screen of mine, `.pre` files record each), fstor007 (live case, not timed). Cluster: `scripts/evidence/k126/rename_open.py`, 3 loopback members, TCP, buffered FUSE, two mounts, 1,000 renames, one reader thread, `K131_WRITE=1`.

| cell | devel: close EIO per 1,000 renames (3 runs) | after: close EIO (3 runs) | renamer seconds per 1,000, devel / after |
|---|---|---|---|
| wronly | 26, 23, 4 | 0, 0, 0 | 6.0, 6.0, 6.1 / 6.1, 6.4, 6.4 |
| creat | 17, 9, 15 | 0, 0, 0 | 6.0, 6.5, 6.0 / 6.0, 6.2, 5.9 |

The renamer's rate does not drop in creat; in wronly it is about 4 % lower (164 to 167 renames/s against 156 to 164), inside the run-to-run spread of devel itself (6.0 to 6.5 s). The retried rename takes `xput`, so the removed file's row lives until the last close. No ENOENT, no bad content in any run.

Live case (`held_capture_open.py`, fstor007, 3 runs each, fault build): devel `K167H FAIL` 3 of 3 (rename 0, the held descriptor's write and close EIO, destination `S`); fixed head `K167H PASS` 3 of 3 (write 0, close 0). The park is deterministic, so this is the cause itself and not a rate.

Reproduction: `K126_ROUNDS=1000 K126_KEEP=1 K131_WRITE=1 K131_MODES=wronly|creat K131_READERS=1 python3 scripts/evidence/k126/rename_open.py` in each tree (fixed prefix `EFS_FUSE_PREFIX=/data1/efs/deps/libfuse`, `TMPDIR=/tmp/efs-r2-tmp`); `python3 scripts/evidence/k167/held_capture_open.py`. Raw: `~/efs-artifacts/r2-20261125-timed` (node9900) and `~/efs-artifacts/r2-20261125-live` (fstor007), ORCD shared home, `SHA256SUMS` of the first `19f4f704...`, of the second `b2f91cc7...`; not committed. Limitations: one host, three runs per cell, no interval; the truncate ESTALE (b) has no live cell; chmod, chown and utimens by path are unchanged.

## Follow-up (Nov 25 2026, branch `claude/r2-by-path-estale`): chmod, chown, utimens by path

`efs_fuse_setattr_ino` (`src/client/efs_fuse/lookup.c`) now maps `-ENOENT` to `-ESTALE` for the chmod, chown and utimens calls when the request has no open handle (`fi` absent or `fi->fh` 0), the same test truncate makes in `efs_fuse_truncate_run`. The four calls reach the client only through this dispatcher, so one helper (`setattr_gone_by_path`) covers them. The kernel retries a path walk once on ESTALE for each of the four system calls. Unit test: `tests/test_k167_setattr_estale.py` (the real dispatcher with stubs; four mutants killed on the Mac). Live case: `scripts/evidence/k167/truncate_estale_live.py` (a mount whose cached entry names a removed inode runs truncate, chmod, chown and utimens by path after a rename on the other mount; PASS when truncate, chmod and utimens land on the new file; chown sets the caller's own ids, so its codes are printed and not counted) is written; ran on Nov 26: **FAIL, and it does not test the mapping** (next section but one). The by-path fix is **not proven live**.

**Descriptor calls change too.** `fchmod`, `fchown` and `futimens` reach the client without a handle, like the calls by
path, so on an inode the metadata answers NOT_FOUND they now return ESTALE (before: ENOENT), and the kernel does not
retry a descriptor call. This is accepted.

Read from upstream source: Linux v5.14 (`fs/fuse/dir.c`, `fs/open.c`, `fs/utimes.c`, `handle_truncate` in
`fs/namei.c`), v6.12 (`fs/fuse/dir.c`, `fs/utimes.c`), libfuse 3.10.2, 3.10.5 and 3.16.2 (`do_setattr`). A system
call's SETATTR carries `FATTR_FH` only with `ATTR_FILE`, which `chmod_common`, `chown_common` (v5.14) and `vfs_utimes`
(both) do not set, and libfuse passes `fi` only with `FATTR_FH`. `ftruncate` sets it. `open` with `O_TRUNC` does not
reach the handle branch: its truncate carries `ATTR_OPEN`, and then, with atomic `O_TRUNC`, which the client asks for,
no SETATTR is sent, and without it the kernel drops the file. So the handle branch of `setattr_gone_by_path` can only
meet an `ftruncate`'s request.

That request carries a mode beside its size on a set-id file when the kernel does the clearing of those bits itself. The
libfuse on node9900 (`/data1/efs/deps/libfuse`) is 3.16.2 by its pkg-config file, installed without source. In that
upstream tag `do_init` sets the `FUSE_CAP_HANDLE_KILLPRIV` want bit by default but writes no `FUSE_HANDLE_KILLPRIV`
into the INIT reply, so by reading the kernel keeps the clearing. `fuse_flush_times` also sends times with a handle; its
callers (`fs/fuse/file.c`) were not read, and the client turns the writeback cache off.

Not read: the test hosts' kernels, the installed library binary and other hosts' libfuse, the kernel's handling of the
INIT reply (`fs/fuse/inode.c`), and v6.12 `fs/open.c` and `fs/namei.c`.

## Live run (Nov 26): the by-path mapping is not proven; the writer's mount reads stale size and mtime

Verdict: **`truncate_estale_live.py` FAIL; the ESTALE mapping NOTRUN live; a stale read on the writing mount observed,
cause not traced.** fstor007 (kernel 5.14.0-687.66.1.el9_8, libfuse 3.16.2 by pkg-config), base `6ede10a1e` plus the
diff to `a40ac6f97`, `make -j16 all efsd tests/faults/efsd tests/faults/symlink-replay-client`; fault daemon, that
client, 3 loopback members, TCP, leaders on node 3, mount A on node 1, mount B on node 2; 1-minute load 2.0 to 2.6.

**The script's result** (5 rounds each; its check reads through mount A): truncate 1 ok, 4 `WRONG_FILE` (the size read
did not match); `utimens` 0 ok, 5 `WRONG_FILE` (the mtime); `chmod` 5 ok; `chown` 5 returned 0 (not counted).

**It cannot reach the mapping.** Every lookup and attribute reply gives the kernel timeout 0 (`entry_timeout` and
`attr_timeout` in `lookup.c:20-21`, `fuse_reply_attr(..., 0.0)` in `ll_run.c:70` and `:96`), so B's call after the
rename looks the name up again and gets the new inode. Neither mount log has a line containing "failed". The script's
claim that an unfixed client answers ENOENT is wrong, and its `chmod` passes say nothing about the fix. A live proof
needs B's lookup held across the rename (the fault `EFS_FAULT_LOOKUP_BARRIER` holds one, in a client built with
`EFS_FAULTS=1`, once per process, for a file named `memo-blocked`); not built.

**Stale read on the writing mount** (`stale_view_live.py`, 5 rounds each). One round:

1. A writes `sd/source` (8,192 B; open, write, close) and `dd/target` (100 B).
2. B stats `dd/target`; A stats `sd/source` (size 8,192).
3. A renames `sd/source` over `dd/target`.
4. B, by path: `truncate(5000)`, `chmod(0600)` or `utime(1000000000)`. The call returns 0.
5. B stats the file, then A; after a 2 s sleep A stats, then B.

| B's call (rc 0 in 5 of 5) | B, at once and after 2 s | A, at once | A, after 2 s |
|---|---|---|---|
| truncate | size 5,000, 5 of 5 | still 8,192 in 5 of 5 | still 8,192 in 1 of 5 |
| utimens | new mtime, 5 of 5 | old mtime in 3 of 5 | new in 5 of 5 |
| chmod | new mode, 5 of 5 | new in 5 of 5 | new in 5 of 5 |

Every value B read, and the inode (the source's), was right, so the change was not lost. A's close had returned before
B's call. The kernel caches no attributes (timeout 0), so by reading the old values come from the client; the client
overlays its own size and mtime, not its mode, while it counts an inode as having unpublished data
(`overlay_local_size`, `src/client/ops.c:1104`), which fits the pattern and was not confirmed by a trace. How long A can
stay stale beyond 2 s, whether the rename or the second open is needed, and devel without this branch were not measured.

Reproduce on a tree built as above: `python3 scripts/evidence/k167/truncate_estale_live.py` and
`KEEP=<dir> python3 scripts/evidence/k167/stale_view_live.py`. Outputs: shared home `~/efs-artifacts/r2-20261126-w/`:
`truncate-live.out` sha256 `49e15b51f011643b2a68e2fb5a72ea34a71e6ff483e69dfdcad1352c72191609`,
`truncate-diag.out` (the same script under its first name) `c1bf93fc48656bc9a5e43b9ef358c40bab2c666c447e3b5a57a41d26a089ffa3`,
`diag-logs/caller.log` `583dee21543963012b16dcb8cf9e98334f41d74e474f1dde3b0db5ae25fdc834`, `diag-logs/renamer.log`
`dd4f57c8e9725e8742923879be7565eb3b817a5ee59f2e52bacf0ceb7cc9273d`.
