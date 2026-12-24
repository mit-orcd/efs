# Lock arm 4: a waiting lock request of a killed mount, and the operator fence (2026-12-24)

Verdict: the grant of a blocked `F_SETLKW` to a vanished client is held until the operator fences that client's
session; the first `F_SETLK` on the range from another mount succeeds in the same second as the fence. This is the
documented family (P25, P39; `docs/release-notes/alpha-1.0.md` line 30: "A dead appender is fenced by the operator
only; no session expires by itself in alpha") with one more member: a waiting lock request. Not a new defect; not
a fence that fails to release.

## Build and command

- Source: devel `177b41f64aed` (tree `~/orcd/scratch/efs/177b41f64aed-setattr` on fcstor006).
- Cell: `scripts/evidence/setattr-stale/lock_fence.py`, commit `18cdb57df440` (ref `claude/lock-fence`).
  Earlier runs on `claude/lock-arm4-vanished` (`0cbbd31dc74e`): the same sequence without the fence.
- Command: `EFS_STORE_ROOT=/data1/09/<run>/store TMPDIR=/tmp/efs/mounts/<run> EFS_EVIDENCE_PORTS=21000-21999 python3 scripts/evidence/setattr-stale/lock_fence.py <run>`
- Environment: fcstor006, three members on loopback over TCP, one mount per member, run in a screen. One driver
  process, one call at a time (no threads).

## Sequence

1. H (mount B) takes `LOCK_EX` on `f`.
2. W (mount A) blocks in `lockf(LOCK_EX)`. After 3 s, A's efs-fuse is SIGKILLed (no WAIT_CANCEL is sent by W; W's own
   process ends with `ConnectionAbortedError` (ECONNABORTED, errno 103) at once).
3. H unlocks at t=0. The grant goes to W's queued request.
4. t=20 s: `F_GETLK` from B reports a write lock held, pid 0, whole file.
5. t=20.1 s: operator fence of A's session: `efs-mgmt raft-session <member 1> fence <uuid>` returns rc 0,
   `op=fence … epoch=2 state=1 touched=1`. The UUID is A's session, read from A's mount log
   (`session uuid=377f007224db208be9151fe901c2d740 epoch=1`).
6. t=20.1 s: `F_GETLK` from B: no lock. B's `lockf(LOCK_EX|LOCK_NB)`: OK, at the fence second.

Run kept: store `/data1/09/lockf2-36d91ad6/store` (cluster `c-6c12q7jp`), log
`~/orcd/scratch/efs/lockf2-36d91ad6/cell.log`. A first attempt (`lockf-36d91ad6`) stopped before the fence: the
rights row had no owner for a file A had written and closed, so the UUID came from A's log instead. Its store
`/data1/09/lockf-36d91ad6/store` stays.

Earlier run without a fence (`lock4-36d91ad6`, store `/data1/09/lock4-36d91ad6/store`, cluster `c-koqzcihu`): B's
`LOCK_EX|LOCK_NB` probe was refused EAGAIN once a second for 300 s, and no fence was run.

## Verdicts per arm

A verdict is PASS when the arm measured what this page says it measures; for the limit arms the expectation is the
documented behaviour (a granted waiter is held until the fence). FAIL is a different result; NOTRUN is not run here.

| Arm | Verdict | Basis |
|-----|---------|-------|
| fence run (`lockf2-36d91ad6`, `lock_fence.py`) | PASS | The grant to the dead waiter is held until the fence; B's first `LOCK_EX\|LOCK_NB` succeeds in the fence second (20.1 s). |
| no-fence run (`lock4-36d91ad6`, `lock_vanished.py`, branch `claude/lock-arm4-vanished` `0cbbd31dc74e`) | PASS | B's `LOCK_EX\|LOCK_NB` refused EAGAIN once a second for 300 s; no fence was run. |
| first attempt (`lockf-36d91ad6`) | NOTRUN | Stopped before the fence (no owner in the rights row); its store is kept. |
| server parked-waiter reading | NOTRUN | Source reading of devel `177b41f64aed`; nothing was run. |
| v1.0.0-alpha, same sequence | NOTRUN | Not built and not run. |

## Scripts on this branch

- [`scripts/evidence/setattr-stale/lock_fence.py`](../../../scripts/evidence/setattr-stale/lock_fence.py): the fence run above.
- [`scripts/evidence/setattr-stale/lock_vanished.py`](../../../scripts/evidence/setattr-stale/lock_vanished.py): the no-fence run above.
- [`scripts/evidence/setattr-stale/killed_creator.py`](../../../scripts/evidence/setattr-stale/killed_creator.py): its results are on the killed-creator page on `claude/setattr-killed-cell`, not on this branch.
- [`scripts/evidence/setattr-stale/cell.py`](../../../scripts/evidence/setattr-stale/cell.py): no result on this page.

## What the page still owes

- The limit line for the POSIX page ("a blocked lock request of a killed client is granted and held until the operator
  fences its session") is not on devel: P39 covers truncates and overlapping writes, and names no waiting lock.
- The server change (no grant to a waiter whose connection is gone) has no row yet; it needs a connection-to-session
  record that does not exist.
- v1.0.0-alpha: the same sequence is not run.
- The verdicts above were measured on devel `177b41f64aed`, not on the merge with devel `831fc6cb0abd`; no rerun was made.

## Load

fcstor006 was under gate part 6b's load during the first runs (1-minute load 573 at 11:59, 305 at 12:01 by the lead's
reading). The fence run began after the load fell (1-minute load 8.05 at 12:14). The timings here are not the
product's worst case; the outcome is a functional result.

## The server's parked waiter (devel source, read for this page)

- The waiter is the RPC thread of the request's connection, in `host_lock_wait` (`src/server/raft_host.c` 20923–21076).
  Its record `struct host_lock_wait` (382–400) has no connection, socket or fd field; the loop cannot see whether the
  client's connection is open.
- What the loop checks: `abort` and `fenced` (21010; set only by session fencing in `host_lock_wait_drop_session`,
  called at 3632, defined 21077, setting `fenced` at 21091), leader and running state (21006), and head-of-queue (21017), then `efs_lock_blocked` (21021).
- The grant: `raft_host.c:21028`, `pack_lock_cmd(... EFS_MD_LOCK_WAIT_GRANT ...)`, proposed at 21030. It runs at the
  head once the range is free, with no connection check before it.
- WAIT_CANCEL: sent by the client only when the waiting syscall is interrupted (client `open.c` 458–464, cancel
  path); the server applies it at `raft_host.c` 21167–21186 (`efs_lock_wait_cancel`, 3771). Closing the connection
  sends nothing. So a killed client's waiter is not withdrawn; the grant at 21028 goes to it.
- Proposed change for the next wave (the row the tech lead holds): no grant to a waiter whose connection is gone.
  This needs a connection-to-session record on the server, checked before 21028.

## Not measured

- The server's own lock table: `F_GETLK` from B is the only read. It names no owner pid (pid 0): the holder is a
  remote client's session, not a local process.
- The fence's effect on other sessions: not checked.
- Whether W's waiting request was withdrawn at the kill. The log shows W's client aborting its own wait, not whether
  the server received a WAIT_CANCEL. The result (a grant held after the kill) shows it was not withdrawn.
- Whether the same happens on v1.0.0-alpha: not run.

## Reading

- A waiting lock request of a killed mount is granted when the holder unlocks, and then held by a client that is
  gone, until the operator fences that client's session. A fence releases it at once.
- This is the operator-fence family of P25 and P39. The limit line for the POSIX page: "a blocked lock request of a
  killed client is granted and held until the operator fences its session".
