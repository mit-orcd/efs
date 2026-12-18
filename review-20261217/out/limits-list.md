# Limits list: errno per line and existing published coverage

Source: devel a15da70ac (wave 982). The cited source files are unchanged from 79efa3fe1 (git diff empty for src/client, src/server, POSIX page, release notes). No state changes; nothing run on a host.
Verdict key: UNCOVERED means no published L or P line names the call and condition; COVERED-BY-POINTER means a line exists and the row becomes a pointer; PARTLY means a pointer plus the named gap.

## K148: does fsync() return EBUSY, EIO, or 0?
- Answer: EIO when the retries run out; 0 when a retry lands after recovery. Never EBUSY from fsync().
- Server: BUSY at the 3 s bound (src/server/raft_host.c:33558-33569); the dead issuer is recovered before the wait (raft_host.c:33571-33574).
- Client retry: REPORT BUSY is retried with backoff until the caller's deadline or attempt cap (src/client/inode_rpc.c:4506-4520); the stop returns BUSY (inode_rpc.c:4561 onward).
- Mapping: report AGAIN becomes BUSY or IO (src/client/write.c:4412-4413). fsync maps any non-zero rc other than QUOTA to -EIO (src/client/efs_fuse/write.c:1068-1074).
- Published cover: PARTLY. L35 (docs/release-notes/alpha-1.0.md:71) and P33 (docs/using/alpha-1.0-posix.md:162) name fsync() or close() EIO after about 30 s of a report that did not apply.
- Gap: the dead-issuer cause and the 3 s bound are not named. Pointer to L35 and P33 for the errno class; the cause stays a limit line.

## K146: close() of the last flock descriptor when the server UNLOCK fails
- Errno: close() returns 0 on the path shown. A failed release is logged and the release continues (src/client/efs_fuse/release.c:29-33, "release-flock"). The FUSE release return is not a close() errno (inferred
    from the kernel contract, not from a test).
- Ledger: the failed unlock is retained as a release obligation (src/client/efs_fuse/open.c:294-296).
- Published cover: UNCOVERED. POSIX page line 92 lists flock release on close as working; no L or P line covers a failed release.
- Limit line stays: call close() on the last fd of a flock owner; condition: server UNLOCK fails; result: lock still held after close() returns, remote LOCK_EX with LOCK_NB sees contention; wait: at most 30 s.

## K176: fsync() or close() on a full cluster when the flush exchange fails before the quota verdict
- Errno: EIO at once (src/client/efs_fuse/write.c:1068-1074 for fsync; write.c:1138-1139 for close, any rc other than QUOTA).
- Published cover: PARTLY. L41 (docs/release-notes/alpha-1.0.md:75) covers fsync or close EIO when servers cannot be reached, with the bytes kept.
- Gap (the only part to sort): a full cluster whose verdict is not reached gives EIO, not ENOSPC. L41 names no full cluster and no ENOSPC expectation. This part stays a limit line.

## K202: a mount with a peer that answers its declaration then hangs
- Errno: the mount does not come up. Bootstrap failure prints "Could not establish the single Raft export root" and exits 1 (src/client/efs_fuse/main.c:723-729). The wait is raft_bootstrap_metadata (main.c:622).
- Timing: from K202 Owed, 19 s for one silent member; -f fails after 62 to 65 s with two silent. A hang after declaration is not measured on devel.
- Published cover: UNCOVERED. Searches for silent, hung member, start-up, declar and -f find only P24 (a hung metadata leader holds another mount's call for 30 s), a different call and cause.

## K273: pwrite() past this mount's own unpublished append reservation
- Errno: EIO. The unit begin returns -EAGAIN (src/client/efs_fuse/write.c:343 on round 8 gives -EBUSY; write.c:344-348 gives -EAGAIN), and efs_fuse_write (write.c:737 then 743) maps a blocking descriptor's EAGAIN to
    -EIO via fuse_write_errno (write.c:560-565).
- Timing: 30 s (K273 Owed).
- Published cover: UNCOVERED. L37 is read() about 16 s behind a held write (a read, not this route). P33 is fsync or close EIO after the 30 s report. L30 (docs/release-notes/alpha-1.0.md:95) is another client's
    append after a dead appender, about 26 s. None is this mount's own reservation.

## K218: no-quorum part (utimensat or futimens with no quorum in the coordinator group)
- Errno: EIO, inferred. fuse_stat_errno maps BUSY and NOT_PRIMARY to EBUSY (src/client/efs_fuse/support.c:1101-1102); NO_QUORUM is not listed, so it falls to -EIO (support.c:1113). The times path
    (efs_utimens_flush_dirty at src/client/efs_fuse/append.c:490-506) was not traced to the handler's return; inferred.
- Published cover: PARTLY, by pointer. P22 (docs/using/alpha-1.0-posix.md:151) names the no-quorum class: stat, open, unlink, rmdir, rename and ftruncate fail EIO (8 s for ftruncate, 16 to 38 s for the others);
    readlink, readdir and xattr reads fail EBUSY. P22 then says the times are owed, so utimensat has no published line.
- Verdict: the class is covered by P22; the utimensat no-quorum part stays a limit line. Mark the sentence "the times are owed" as the gap.
- Also: D53 (docs/status/decisions.md:610) is not built for this case.

## K170: "covered by category only"
- Kind line (K170.md:5): "client, write admission under dcache pressure". This names a category and a condition (cache pressure). It names write only.
- Summary (K170.md:9) lists write, fsync, close, fallocate, utimensat and truncate for the wait; it gives no errno.
- The truncate ENOMEM appears only in Owed (K170.md:13), with no condition.
- Answer: the category wording does not name the truncate call or its condition. Only the Owed names it. Covered by category alone: no. Source site not located at a15da70ac.

## K218 vs K410: which part K410 does not cover
- K410 Invariant (K410.md:14) names utimensat() only; K218 names utimens() and futimens(). K410's POSIX text (K410.md:19) mentions futimens() but its Invariant does not.
- K410 covers sustained SETATTR contention on a file being written: 76.7 s then EBUSY, parked (D67, blocks no).
- K410 does not cover the no-quorum case (K218 Owed; D53 not built), and it does not bind the futimens() Invariant gap.
- K410 Owed (K410.md:15) proposes EIO at the end of the wait, not EBUSY, after 1.0.
