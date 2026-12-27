# K582: a hung store met by a session fence stops its server (measured Dec 26)

Known limit in 1.0.1, planned for a later release. The row is not on this commit. The test and the script named below are not in this tree:
they are on branch `claude/k331-guard-11` (`73d759d421`). The 17 runs per call used two builds: 8 on `f0ba47ed80` (with the K331 guard, 1.1 work) and 9
on `81e91a0462c0` (without it).

Title: a store that does not return, met by a fence of its session, freezes that member's raft work; other mounts'
calls fail with `EIO` or wait 30 to 90 s until the store returns or that server is stopped

- Cause: The pump applies a session fence and waits in server_put_session_fence (raft_host.c:3581, under h->mu) for a store that does not return. The member applies nothing, and a former leader answers ticket reads BUSY.
- Owners: src/server/raft_host.c (apply of EFS_MD_SESS_FENCE_LOC, PUT ticket status), src/server/put_fence.c (storage_fence_seal, fence_lock), src/client/write.c (K34 resend of a BUSY fragment).
- Reproducer: python3 tests/test_k331_fence_held.py leader (red 8 of 8, fstor007, a487a3dca0, not wired); per call: scripts/evidence/k331/k582_calls.py. Made by a test hook that holds one store, not by a failing drive.
- Invariant: A drive that does not return fails at most the stores on that drive. A session fence does not stop its member's raft work, and other sessions' calls succeed within an election's time.
- Owed: Move the store wait out of the apply, or have a stalled member stop answering as leader, and find why calls sent to it fail at 30 s instead of going to the new leader. Red first.

## Not these rows (Cause lines read)

- [K475](../k/K475.md): the pump waits in `fsync()` of the Raft log or an image part. Here it waits for another session's
  PUT store behind a fence.
- [K109](../k/K109.md): a stalled member's fence error failed a clean unmount. [K106](../k/K106.md): a halted, silent
  member; this one answers requests, so it is not marked down. [K410](../k/K410.md): a `utimensat()` retry budget.
- [K5](../k/K005.md), [K163](../k/K163.md), [K233](../k/K233.md): fence identity, hints and cleanup, not a wait in apply.
- [K367](../k/K367.md): a healthy leader deposed by a long apply pass; here the deposing is right.
  [K341](../k/K341.md), [K468](../k/K468.md), [K369](../k/K369.md): the pump holds `h->mu` or waits in a log or image
  `fsync()` or a memtable flush; none waits for a PUT store behind a fence.
- [K342](../k/K342.md) is the nearest symptom (`fsync()` `EIO` after 35 s behind a member holding a REPORT 32 s). Its
  cause is not located and its Cause line names no fence. It is not shown to be this.
- [K205](../k/K205.md): calls waiting 30 s on a halted member, fixed call by call. This member is not halted.
  [K54](../k/K054.md): a clean unmount with a member down. [K237](../k/K237.md), [K389](../k/K389.md): REPORT retry
  and late bytes.

## 1. What sends such a fence

- `efs_session_revoke` has two callers: the operator's `efs-mgmt raft-session ... fence` (`src/mgmt/efs_mgmt.c:2308`)
  and **every clean unmount** (`src/client/inode_rpc.c:6034`, from `node_cache.c:1625`).
- The fence command is packed only inside `efs_session_revoke` (`session_revoke.c`, its two stage runs), so no other
  sender exists by reading: none for a session taken over or expired. Whether a mount restarted after a crash takes a
  new identity and leaves the old session unfenced was not checked.
- The other callers of `server_put_session_fence` (`put_upload.c:145`, `:322`; the storage-fence RPC at
  `raft_host.c:19492`) run on request threads and block only those.
- The raft command is proposed only after the storage barrier. If the member running that barrier holds the store, it
  waits in its own seal and nothing is proposed, so no apply waits (from one untraced run, `f-5_6xrvj5`; the test
  now sends the fence to another member).
- A hung drive can bring this about with no operator: the mount gives the fragment up (stored degraded), is later
  unmounted, and its revoke reaches the member still holding the store. By reading, not run.

## 2. Leadership, heartbeats, and a drive that never returns

- The pump is one thread under `h->mu` (`raft_host.c`, K367 comment). While it is inside a pass, sender threads repeat
  the leader's probe, but only for `HOST_UNRESPONSIVE_TICKS` (400 ticks of 5 ms, 2 s) without pump progress. Then the
  followers elect: `raft-status` on the other two members showed a term 2 leader 10 s after the calls began, in all
  of the six runs of the table below, for the group the held member had led.
- The frozen member cannot process the new term, so it still believes it leads. Its ticket read answers BUSY
  (`put-upload status rc=-13 hint=1`, its own id), and the mount asks the same member again (K34).
- With three members every stripe has a fragment on the frozen one.
- A frozen member that led no group forwards its ticket reads to the leader, and mount B was mostly not disturbed. **Not
  always:** with the fence sent through member 2 and member 1 held (it led neither group), 2 of 15 runs stalled mount B
  too (`f-85h_p3w2`, `f-6cskq26m`): its stores were done but its REPORT made no progress for about 29 s. Why the
  leader's REPORT waits for that member is not explained.
- A drive that never returns: nothing ends the wait, so the member stays so for ever (by reading). A restart replays
  the fence with no holder, unless the drive that takes the fence certificate is the hung one. Not run.

### Stopping the server heals it (shown, store still held)

The held member (leader of group 2) was stopped 10 s after the calls began: 6 runs, 4 on the guard and 2 on the base.

| Stop | Server process exits | Calls of mount B still waiting |
|---|---|---|
| `SIGTERM` (3 runs) | rc 3 after 40 s, its own forced exit; `SIGKILL` not needed | returned ok about 1 s after the signal, 39 s before the exit |
| `SIGKILL` (3 runs) | at once | returned ok about 1 s after the signal |

A hung drive may leave a thread in an uninterruptible kernel wait, which delays the process exit. The calls came back
on the signal, not the exit, in the `SIGTERM` runs; whether that holds with such a thread is not shown.

## 3. In POSIX terms (mount B, another session)

fstor007, held member = leader of group 2, fence sent to another member, hold 90 s. Seven calls, each in its own
process, started together 1.1 s after the hold. 17 runs: guard (`f0ba47ed80`) 6 + 2, base (`81e91a0462c0`) 5 + 4.
Times in seconds; a time of 90 is the hook releasing the store, not a client limit.

| Call | held led group 2 only: guard (6) | base (5) | held led groups 0 and 2: guard (2) | base (4) |
|---|---|---|---|---|
| `write()` | ok, 0 to 2 | ok, 0 to 2 | `EIO` 31 (2) | `EIO` 31 (4) |
| `fsync()` after a `write()` | `EIO` 31 (2), 61 (4) | `EIO` 31 (2), 61 (3) | nothing to measure: `write()` failed | same |
| `close()` after a `write()` | `EIO` 30 or 31 (4), 61 (2) | `EIO` 31 (2), 61 (3) | same | same |
| `open(O_CREAT)` | ok 2 | ok 2 | `EIO` 60, `EIO` 90 | ok 30, ok 90 (2), `EIO` 90 |
| `stat()` | ok 2 | ok 2 | `EIO` 30, `EIO` 90 | ok 30, `EIO` 30 (3) |
| `open()` of an unopened file | ok 2 | ok 2 | ok 90, `EIO` 90 | ok 30, ok 90 (2), `EIO` 90 |
| `read()` after it | ok at once | ok at once | ok at once (1) | ok at once (3) |
| `unlink()` | ok 2 | ok 2 | `EIO` 30, `EIO` 60 | `EIO` 30, `EIO` 60 (3) |

- Both values of `fsync()` and `close()` occur on both trees. No difference between guard and base is visible in these
  runs; they are too few to rule one out.
- A held member that led group 0 only was not measured.
- Mount A is fenced: its calls fail `EIO` (`session fenced` in its log, three runs read). The `efs-mgmt ... fence`
  command exited 1 in all 17 runs (its message was not kept); in the test, where the store is released early, it
  exits 0.
- The calls ran side by side on one mount, so one may have delayed another.
- With one writer and a 30 or 60 s hold, earlier runs saw `fsync()` return 0 late with stripes stored degraded.

## 4. In 1.0

Same code, by reading `d6c2a095ec2a`: `raft_host.c:3566`, `put_fence.c:323`, the unmount revoke
(`inode_rpc.c:5783`) and the K367 probe bound are all there. Not run on 1.0.

## 5. Repair ideas, not built

- Stop answering as leader: the peers already take the lead, so a member whose pump has passed the 2 s bound should
  answer ticket reads "not primary", not BUSY. Whether the client then stores the fragment degraded is not checked.
- Move the wait out of the apply: a separate thread waits for the running stores. The session's metadata fence must
  still not take effect before they finish (the comment at that apply).

Reproduce the table and the stops: build the two trees with `scripts/evidence/k331/fence_ab.sh` (it adds the hook and
trace lines to the base), raise the hook's loop in each tree's `src/server/writer.c` from 3000 to 4500,
`make tests/faults/efsd`, then in the tree `python3 scripts/evidence/k331/k582_calls.py calls|term|kill` (the script
taken from this branch). Raw logs: fstor007 `/data1/efs/runs/k331-e9560c64/fh-f0ba47ed80/logs/k582*`.
