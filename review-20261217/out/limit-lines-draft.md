# Limit lines draft (release notes, table form of L30 to L44)

Source: devel a15da70ac, cited files unchanged on the head. Nothing run on a host. Draft only: not applied to docs/release-notes/alpha-1.0.md.
Table rows contain pipe characters by necessity (table syntax); the 220-character limit of the review files does not apply to them.
Proposed IDs L45 to L47 are the next free numbers after L44.

## New lines

| ID | Limitation | Trigger | What the user sees | Reference |
|---|---|---|---|---|
| L45 | A write past an append that this mount has not published returns `EIO` after about 30 s | This mount made an `O_APPEND` write to a file and has not yet `fsync()`ed or `close()`d it, then a `write()` or `pwrite()` on the same file ends past the appended bytes. The extending write must publish the append first (`src/client/efs_fuse/write.c:335-348`; `src/client/write.c:11652-11686`). The append stays unpublished when an earlier `fsync()` or `close()` of that descriptor returned an error (source-derived, not tested) | The extending call returns `-1` with `EIO` after about 30 s. Recognise it: the error is on the write past the end, not on the append. Do: call `fsync()` (or `close()`) on the appending descriptor before writing past its end. Not timed on devel | [K273](../status/k/K273.md) |
| L46 | A mount exits with status 1 when a member accepts the protocol declaration and then does not answer during start-up | A cluster member accepts the declaration, then stops answering the Raft status request during mount start-up (`src/client/efs_fuse/main.c:622-645`). A member that stays silent at the declaration is skipped (`main.c:608-611`, `626-627`) and does not cause this | The mount prints `Could not establish the single Raft export root` and exits 1 (`main.c:723-729`). With one silent member start-up takes about 19 s; with two, the foreground mount fails after 62 to 65 s. Do: run `efs-mgmt raft-status` as the message says, and retry the mount once the member answers, or bring the member back. The mount has no option to exclude a member at start-up | [K202](../status/k/K202.md) |
| L47 | `fsync()` or `close()` on a full cluster can return `EIO` where `ENOSPC` is expected | The cluster is full, and a flush exchange fails before the members give their quota verdict. Any result other than a quota verdict is `EIO` (`src/client/efs_fuse/write.c:1068-1074` for `fsync()`; `write.c:1138-1139` for `close()`) | The call returns `-1` with `EIO`. The bytes are kept and offered again on a later `fsync()` or `close()`, because only bytes the members refuse for good are discarded (`src/client/write.c:4269-4280`, D86). Do: free space or add capacity, then call `fsync()` again | [K176](../status/k/K176.md), L41 |

## Clause to add to L35 (dead issuer)

Add to the Trigger cell of L35, after its current text: "or a leader change happens while a killed member's decided transaction is still unresolved; the server waits at most 3 s per leader change (`src/server/raft_host.c:33558-33575`) and the client keeps retrying until its own budget ends, then returns the same `EIO`" (`src/client/inode_rpc.c:4506-4520`). [K148](../status/k/K148.md).

## Sentence for P22's owed times (utimensat and futimens without quorum)

Replace "the times are owed" in P22 with: "`utimensat()` with no quorum returns `EBUSY` when the last member answer was BUSY, otherwise `EIO` (`src/client/efs_fuse/namespace.c:485` for BUSY; `namespace.c:490-492` for NO_QUORUM, NOT_PRIMARY, NET and every other code; the SETATTR loop returns the last code at `src/client/inode_rpc.c:3932-3946`). `futimens()` is not traced to this handler: it needs a mounted cell before it is stated."

Confirmation status: utimensat errno confirmed from source (the handler `efs_fuse_utimens_ino`, `namespace.c:665-746`, returns `efs_rc_to_errno(rc)` at 733, 741 and 743). futimens not confirmed; it needs a cell.

## Not written as lines

- K146: no line (Owed until lane 3 has a cell).

## L29 timers (question from fable on K042): two timers, not one number

Source: devel a15da70ac.
- 15 s: the storage-fence barrier. `efs_session_revoke` runs `efs_session_storage_barrier` at `src/common/session_revoke.c:496` (phase name at :495). That calls `sess_retry_until` (:32-55), which sets its own deadline at `session_revoke.c:39` (now + 15000 ms), clamped by any earlier caller deadline at :40, and repeats BUSY and NOT_PRIMARY with 100 ms pauses (:49-52). The header comment at `include/efs/session_revoke.h:85-86` says the same: "within 15 s". L29's "repeats only BUSY and NOT_PRIMARY for 15 s ... phase=storage-fence" matches this timer.
- 20 s: the per-shard cleanup budget. `EFS_SESSION_CLEANUP_BUDGET_MS` is 20000 (`include/efs/session_revoke.h:84`). It bounds `efs_session_cleanup_bounded` (`src/common/session_revoke.c:97`, deadline at :122-125, clamped by the caller's deadline at :124). That function is called per shard from `sess_item_step` (:291, :293), after the storage fence. Its own BUSY and NOT_PRIMARY retries (:141-151) run until that 20 s deadline, but only for steps the server certifies as no-op retries (:133-140).

The two timers apply to different phases, so L29 is not wrong for the phase it names. Its text omits the 20 s per-shard budget, which applies to shard cleanup after the fence passes.

Sentence for K042's page: "The storage-fence step gives up after 15 s of BUSY or NOT_PRIMARY (`session_revoke.c:39`); each metadata shard's cleanup gets its own 20 s budget (`session_revoke.h:84`, `session_revoke.c:122-125`), so a stop can fail at either phase."
