# K158: link() of a symlink followed the target, once (not reproduced)

**Verdict: NOT REPRODUCED in 15 runs of the reported reproducer and 19,200 executions of the case; the code path cannot follow a symlink. No product change. The test now says what it saw if it fails again.** Row: [K158](../k/K158.md) (blocks alpha: no). Source of the sighting: [TCP dry runs, F5, N1](tcp-dry-runs-20261122.md), `rerun4/o2`, devel `65cc5b54f`.

## What the check can and cannot say

`link_of_symlink` (`tests/posix/posix_suite.py`) creates `t`, `l -> t`, calls `os.link(l, h, follow_symlinks=False)` (linkat without AT_SYMLINK_FOLLOW) and fails with "followed the target" when `lstat(h)` is not a symlink. It runs in its own directory (`<base>/link_of_symlink`), in its own worker process, so none of its three names is shared with another case (`link_of_symlink_follow` and `_dangling` use their own directories). The message is a guess: the check cannot tell a wrong link (`h` is `t`'s inode) from a wrong `lstat` answer for the right inode. The kernel narrows it: for a nodeid it already knows, FUSE refuses an entry or attribute reply whose file type differs (EIO), so a reply that says "regular" for the symlink's nodeid does not produce "not a symlink"; `lstat(h)` must have resolved to a different, regular nodeid (the target's).

## The LINK path, end to end (devel `620c46c37`)

1. The kernel resolves `l` without following (link(2) semantics) and sends `FUSE_LINK(oldnodeid = l's nodeid, newparent, newname)`; the daemon never sees a path.
2. `ll_link_run` calls `efs_fuse_link_at(src_ino, newparent, newname)` (`namespace.c:500`): stat-refresh of that nodeid, refusal of directories, then `efs_client_link(src.ino, parent.ino, newname)` (`ops.c:1984`): the RPC carries inode numbers only.
3. `server_raft_host_link` (`raft_host.c:24229`) reads the inode row of `src_ino` and writes the new dentry with `ndent.ino = row.ino`, `ndent.type = row.mode & S_IFMT`; no step resolves a symlink target. The expiry/lease guard keys on the same inode.
4. The reply entry is `lookup_fill_committed(ino, ...)`: GETATTR of the same inode.
5. A later `lstat(h)` is an authoritative LOOKUP RPC (`lookup.c:155`, `entry_timeout` and `attr_timeout` are 0), which returns the dentry's inode row.

So "followed the target" needs the kernel to hand the daemon the target's nodeid (a LOOKUP of `l` answered with `t`'s row), or LOOKUP of `h` answered with `t`'s row. No code path does either, and nothing in the surviving log of the sighting (the POSIX log has only the FAIL line; `mnt.log` and the member logs have no link, symlink or error line) tells which happened.

## Reproduction attempts (node9900, kernel 5.14.0-687.39.1.el9_8, TCP, devel `620c46c37` plus the scripts below; logs `~/efs-artifacts/x5-k158-20261122/`)

| Shape | Runs | Case executions | Link failures |
|---|---|---|---|
| [`scripts/evidence/k158/link_symlink_loop.py`](../../../scripts/evidence/k158/link_symlink_loop.py) alone (3 members, `EFS_FAULT_DIR_SPREAD_MIN=64`, one mount, 8 workers x 300 rounds, exact checks of the case) | 2 | 4,800 | 0 |
| the same beside the unchanged POSIX core suite (`K158_SUITE=1`, the ao shape: 16 test workers) | 3 | 7,200 | 0 |
| the same beside the suite and 8 parallel gate jobs (load 17 to 39) | 3 | 7,200 | 0 |
| the reported reproducer `qualify_ao_readdir.py --work W --output O --transport tcp --posix` (churn, leader moves, a halted member, a fourth member, then the core suite), 3 in parallel, load 31 to 44 | 15 | 15 | 0 |

Total: 0 of 19,215 executions. The original rate was 1 of 9 ao runs; 15 further ao runs at 1 of 9 would show it in 78% of attempts if the rate were 1 in 9, so the sighting is either much rarer or tied to the build or the moment of that run (devel `65cc5b54f` is before waves 113 to 115, which changed OPEN, LOOKUP error answers, symlink targets and the gate tests). The ao runs failed on other cases only: `flock_second_fd_exclusive` 8, `flock_unlock_on_close` 6, `flock_basic` 1 ([K146](../k/K146.md) signature), `opt_copy_file_range` 1, `err_create_under_a_file` 1.

## Other finding, not link-related (not fixed here)

In the six suite-shaped loop runs, `open(t, 'wb')` returned ENOENT right after a successful `os.mkdir` of its parent in **20** rounds (suite run 3: 6; loaded runs 1 to 3: 2, 7, 5), never in the runs alone (0 of 4,800) or in the two suite runs that finished in 25 to 32 s; the failing runs took 183 to 219 s and show 15 s timeouts in the suite (`names_crazy_*`, `concurrent_creates_same_dir`). A created directory was briefly not found by a create inside it. It needs its own row and trace (mount log, LOOKUP answers for the parent); I did not investigate it.

## Change

Not merged in wave 116: the edit of `tests/posix/posix_suite.py` described here. That file is hash-pinned by the soak observer (`scripts/soak/concurrent_create_observer.py`), so the diagnostic waits for that owner's re-pin; it is on branch commit `f3b74addf`. The loop script and this page are merged.

`link_of_symlink` now reports the inode numbers of `t`, `l` and `h`, the mode of `h` and the three link counts when `h` is not a symlink, so a recurrence shows a wrong link (`h` equals `t`) apart from a wrong lstat. `posix_suite.py --self-test` passes. No product code changed, so no sanitizer run and no mutant apply.

## Reproduce

Needs FUSE and `EFS_FUSE_PREFIX`; on the test host: `make -j16 all efsd tests/faults/efsd efs-mgmt`, then `K158_SUITE=1 python3 scripts/evidence/k158/link_symlink_loop.py` (prints `LINK-SYMLINK {json}`, exit 1 on a failure; `K158_WORKERS`, `K158_ROUNDS` size it), and the ao reproducer above. `TMPDIR` private; both delete their trees. Raw logs stay on node9900 (`SHA256SUMS` in the artifact directory).

## Not verified

Other kernels and RDMA; the 4-member ao mount with the suite and the loop together; the `65cc5b54f` build itself (not rebuilt); any state of the original run beyond its log (no daemon trace survives); the mkdir/create ENOENT above.

## Diagnostic in the suite, 2,000 more executions (Nov 28)

The failure message is now in `tests/posix/posix_suite.py` (replacing the "not merged" state above): inode, mode and link count of `t`, `l` and `h`, or the errno of the lstat that failed; the verdict is unchanged. Observer re-pinned ([provenance](../../evidence/concurrent-create-provenance-20261122.md)). Forced on macOS by replacing `os.link` with a following one, with and without a failing lstat: both report and fail.

`K158_WORKERS=8 K158_ROUNDS=250 python3 scripts/evidence/k158/link_symlink_loop.py` on nuc (kernel 6.12.0-211.67.1.el10_2, TCP, 3 loopback members, tree `aeded731d`), beside the `make test` commands run four at a time (load 11): **0 failures in 2,000 executions**, 67 s. Total now 0 of 21,215. Raw log `logs/k158-loop.log` in `~/efs-artifacts/rename-errno-frames-20261129/` on the author's Mac, `SHA256SUMS` sha256 `4f3731bb4e212a7426e06dd1b6019b9570014d67728a0dcffcdd515bbc7ca1c9`.

Again on fcstor006 (gcc 11.5 build of `d57f3783e`, 24 cpus, run alone, same command): **0 failures in 2,000 executions**, 5.5 s. Total 0 of 23,215. Log `logs/k158.log` in `~/efs-artifacts/rename-errno-frames-20261129-fcstor006/` on the author's Mac, `SHA256SUMS` sha256 `b4c48432065e920e4a4934ec8cf149bd5d0119893042f5f657531e1f78f13215`.
