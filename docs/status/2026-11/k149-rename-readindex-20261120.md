# K149: a rename reads the victim's inode row before its group's ReadIndex (Nov 20 and 22 2026)

- Purpose: fix K149 ([row](../k/K149.md)); follow-up of the independent review of U3 ([page](u3-k121-cost-20261119.md), "Follow-up for a new K row").
- Verdict: FIXED on this branch; the stale read is reproduced on Linux by a lagging member and killed by the fix (PASS on the branch; FAIL on the devel order and on the ReadIndex-removed mutant). Checks: see "Linux checks".
- Code: `server_raft_host_rename_at`, `src/server/raft_host.c`. W1 wrote the first fix (`bdd1351fe`, source-order test only, never run on Linux); Z1 cherry-picked it onto devel `65cc5b54f` and finished it. Binary identity: the trees named below, built from the commits in the report.

## What was wrong

`nrow` is the row of the destination dentry's inode. It was read from the local KV before any ReadIndex of the victim's group (`nsh`). `nrow.nlink > 1` makes `host_ug_capture` skip the guard (it only captures a one-link regular file), makes `host_victim_check` return after the link-count compare (revision and size are compared only at one link), and makes the destination a plain `nlink - 1` delta (`xput`: no nver EXCL, no DEL, no REAP marker). If the member lagged in `nsh`'s group, `nrow` could show `nlink = 2` for a file that already had one link; the caller's tuple (taken before the other name was unlinked) matched the stale row.

What the delta then does (traced by reading): PREPARE carries the delta (`host_prep_ino_delta`); at COMMIT `fold_reduce` (`src/meta/txn.c`, `EFS_KV_KIND_INODE`) applies `nlink = max(0, nlink - 1)` to the real row, and `res_add_put` (`txn.c:1944`) sees a put of an inode row with `nlink == 0` and queues an ORPHAN marker (the reap key retyped to `EFS_KV_KIND_ORPHAN`, value = the generation). So the file is not leaked: the orphan path reclaims it later. The harm is that the last link is retired without the K121/K126 destination guard: no lane-pin capture, no revision and size compare, no EXCL on the row version. A write, append or overwrite published between the caller's look and the decision is reclaimed together with the file, so acknowledged bytes are lost. (An earlier version of this page said "no reap marker, never collected"; that was wrong.) The old ReadIndex of `nsh` came after the check and before PREPARE, so it did not help: once the member caught up it succeeded.

## Fix

1. The ReadIndex of the victim's group is taken before the `nrow` read (W1's move of the existing call).
2. Z1: the ReadIndex is skipped for every group this attempt already read-indexed (`psh`, `dpsh`, `ssh`, `dsh`, `ish`; W1 skipped only `psh` and `ish`), and the victim's group joins the `covered` mask passed to `host_ug_capture` and `host_victim_check`, so the capture's `host_read_inode_lanes_reuse` no longer takes a second ReadIndex of that group. The mask names only groups this attempt really read-indexed.

### Every read of the victim in the rename path

| Read | Group | Covered by |
| --- | --- | --- |
| destination dentry (`efs_meta_apply_lookup_tx`) | `dsh` | ReadIndex of `dsh` (or the group it equals) before the lookup |
| victim inode row `nrow` | `nsh` | the victim-group ReadIndex, now before the read (this fix) |
| `host_row_lanes_hosted` | hosting check only | no data read |
| `host_ug_capture`: lane rows, lane pins | lane groups of the victim | `host_read_inode_lanes_reuse` reads each lane group not in the mask; `nsh` is in the mask because it was just read-indexed |
| `host_victim_check` (one link: lanes, revision, size) | same | same mask |
| directory victim: readdir, lease, hashed lanes (`host_read_inode_lanes`) | `nsh` and lane groups | `nsh` by the same ReadIndex; hashed lanes read-index their groups themselves |
| apply-time compares (PREPARE, EXCL, delta) | per shard | the entries' own apply, not a read of this handler |

Not changed, not the victim: the source row `row` is also read before the ReadIndex of `ish` (`resolve_tx`, then `host_read_index(ish)`). It decides the source kind and hosting, not the victim guard; same shape, listed as a possible follow-up.

## Test

`tests/test_k149_rename_stale_victim.py` (test-long, daemon test, new budget row, provisional): three TCP members, directory d in group A led by node 3, d2 and the victim's inode in group B led by node 1. The victim `d/v` is a hard link of `d2/w` (dentry in A, inode in B, nlink 2); the caller's tuple has nlink 2. Node 3 stalls its apply of B (`EFS_FAULT_GROUP_APPLY_FILE`), `d2/w` is unlinked through B alone (real nlink 1, node 3 still sees 2), then `raft-rename s over v` with the stale tuple goes to node 3. A new hook `EFS_FAULT_RENAME_HOLD_VICTIM_FILE` holds a rename right after the victim row read. The raw tool's session is pinned to group A's shard (`EFS_MGMT_SESSION`), because the handler's session admission would otherwise read the stalled group and refuse every variant before the row read. The test requires: the stale-tuple rename does not return 0; `v` and `s` intact; after the member caught up the same request returns 16 (MOVED); the fresh tuple is applied; replicas identical.

| Tree (fstor007) | Result |
| --- | --- |
| branch (`913b5380d` code) | PASS: refused (`status=7`, the ReadIndex of B cannot be served by the lagging node) before the row read |
| devel order (hook added, ReadIndex put back after the check) | FAIL: `status=0`, "rename acted on a victim row older than the ReadIndex of its group" |
| mutant: victim-group ReadIndex removed | FAIL: same assertion (killed) |

`tests/test_k149_rename_victim_order.py` (fast, source order) still checks the order and kills two mutants (removed, moved after the read).

Live mutants (`scripts/evidence/k149/mutant.py TREE remove|late`, patches a built disposable tree, rebuilds the daemon, runs the test, restores): see "Live mutant run" below. Reproduce: build a tree on a Linux host (`EFS_FUSE_PREFIX=<libfuse dir> make -j16 all tests/faults/efsd`), then `python3 tests/test_k149_rename_stale_victim.py`. For the devel order, patch `raft_host.c` to move the `host_read_index(nsh)` block after `host_victim_check`; for the mutant, delete it.

## Live mutant run

Tree built from the branch head on fstor007 (load about 20 from other sessions); `mutant.py` patched `raft_host.c`, rebuilt `tests/faults/efsd`, ran the live test, restored the source.

| Mutant | Live test | Evidence |
| --- | --- | --- |
| `remove`: victim-group ReadIndex deleted | FAIL, KILLED | the rename was held after reading the stale row, then returned `status=0` ("acted on a victim row older than the ReadIndex of its group") |
| `late`: ReadIndex after `host_victim_check` (the devel order) | FAIL, KILLED | same: held after the row read, `status=0` |
| none (fixed tree, control) | PASS | refused before the row read, `status=7` |

Logs: `~/efs-artifacts/z1-k149-20261122/mutant-*.log` with `SHA256SUMS`.

## Cost

A rename over an existing file now takes no ReadIndex that devel did not take: W1's move keeps one ReadIndex of `nsh`, and Z1's mask makes it, and the capture's re-read of the same group, disappear when another group read of this attempt already covers it. `scripts/evidence/k149/rename_latency.py`: 3 members, TCP, one mount, 200 `os.rename` over an existing one-link file per case; devel and branch alternated, 6 pairs on node9900 (load average 40 from other sessions; fstor007's first 4 pairs ran at load 18 to 34 and swung 2.5 to 16 ms, discarded as unusable).

| Case | devel median of pair medians (µs) | branch (µs) |
| --- | --- | --- |
| victim in the directory's group | 2716 | 2754 |
| victim in the other group, both groups led by node 3 | 3265 | 3159 |
| as above, group B led by node 1 (remote ReadIndex) | 4237 | 4119 |

No measurable cost (differences inside the pair-to-pair spread of about 10 %). Raw logs: `~/efs-artifacts/z1-k149-20261122/` on the test hosts (`lat9.log`, `lat9-*.json`, `SHA256SUMS`), not committed.

## Linux checks

Branch code `913b5380d` (tests and settings at `a345a8208`), trees built on fstor007 (`EFS_FUSE_PREFIX` libfuse) and node9900; both hosts loaded by other sessions.

| Check | Host | Result |
| --- | --- | --- |
| `python3 scripts/tests_for.py server/raft_host` (212 commands plus the K149 test, 6 at a time) | node9900 | 213 run; 211 rc 0; `test_pump_logging` and `test_k109_stalled_member_unmount` failed at load 40 to 60 and pass alone on branch and devel |
| `test_k126_victim.py`, the K121 tests (in the selector) | node9900 | rc 0 |
| `gen_settings.py --check` (after regenerating for the new hook, 89 to 90) | fstor007 | rc 0 (first run rc 1: stale count, fixed in `a345a8208`) |
| `make test` | fstor007 | rc 0 (first run stopped at the settings check) |
| `python3 tests/test_make_test_recipe.py` | fstor007 | rc 0 |
| `tests/sanitizer_check.sh tsan` | fstor007 | PASS, 70 run, 0 failed, 848 s |
| `tests/sanitizer_check.sh asan` | fstor007 | first run FAIL (84 run, 1 failed: `pump_logging` under load); rerun PASS, 84 run, 0 failed, 569 s |
| `rebuild-code-graph.sh`, `test_code_graph.py` | Mac | PASS |

## Rerun on devel `b5ba068df` (wave 113)

Rebased onto devel `b5ba068df` (one conflict: both sides appended rows to `tests/budgets.tsv`; both kept). fstor007, tree built from the rebased head, load about 1: `make all tests/faults/efsd`, `gen_settings.py --check`, `test_k149_rename_victim_order.py`, `test_k149_rename_stale_victim.py` (PASS, refused before the row read), `test_k126_victim.py`: all rc 0. `make test` stops at `test_concurrent_create_observer.py` (stale pinned hash, another agent's test, known to the coordinator); `make -i test` runs the rest with that one error and no other. Logs: `final-*.log` in `~/efs-artifacts/z1-k149-20261122/`.

## Limits

- The test depends on a lagging member (a stalled apply); it is deterministic in outcome (the stale-tuple rename never returns 0 on the branch) but its devel-order failure needs the hold hook, which devel does not have.
- The `nlink` delta at nlink 1 without an EXCL when `nrow` is current but an unlink commits between the read and PREPARE is the K121 late-execution window (a separate guard, not this row).
- The source-row read order (`row` before the `ish` ReadIndex) is not changed.
- `test_pump_logging` failed twice under heavy load on the branch (selector and asan) and passes alone on both the branch and devel; not related to rename.

## Reported by reading, not fixed (Z1 follow-up; the coordinator opens rows for the real ones)

1. Source row `row` read before the `ish` ReadIndex (`resolve_tx`, about line 24654, then the ReadIndex at 24660). REAL for a directory source, by reading: `row.parent_version` feeds `row.parent_version++` and `v_pver` (about 24934 and 24968), the value PUT under the pver EXCL; the EXCL's version (`efs_txn_ver_get(k_pver)`, 24964) is read after the ReadIndex and so is current, and nothing compares the row's stale `parent_version` with it, so a lagging member can write a `parent_version` lower than the real one. Also `row.nlink == 1` decides an expiry move (24899). A file source's stale row cannot change a guard decision (the type comes from the dentry, the moves are commutative deltas); a stale `active_lanes` only mis-decides hosting, which ends in NOT_PRIMARY.
2. `nver` read after `nrow` (the `efs_txn_ver_get(k_nino)` at about 24970 against the `nrow` read at 24687). REAL only for a non-regular last-link victim: a regular one-link file has the `host_ug_capture` compare (identity and link count copied from the `nrow` read), so a `link()` committing between the two reads is refused at decide. A symlink with nlink 1 gets no capture (`!S_ISREG` returns), and `host_victim_check` returns OK after the (ino, generation) compare for non-regular rows, so a `link()` between the reads (its fold bumps the row version before `nver` is read) lets the EXCL DEL pass against a two-link row: the other name dangles (if `link()` of a symlink is accepted, which I did not check). No guard refuses it.
3. Same shape for a directory victim: the readdir emptiness check (about 24760) precedes `efs_txn_dseq_observe(k_ndseq)` (about 24972), so an entry created in between is observed as the baseline and the GUARD passes. By reading only; not run, and I did not check whether the create's single-entry apply bumps the dseq before the observe.

## What the K row should say

K149: FIXED on branch `claude/z1-k149-rename-readindex-cb3f2c` (the victim's group is read-indexed before `nrow`; the round is shared with the attempt's covered groups); reproduced by `test_k149_rename_stale_victim.py` (fails on the devel order and on the removed-ReadIndex mutant); no measured rename latency cost.
