# Limit lines draft (release notes, table form of L30 to L47)

Source: devel a15da70ac (cited files unchanged on the head). Figures from Codex 590 (`/Users/mike/Documents/Codex/2026-12-16/ea/outputs/alpha-32/review-2507/590.md`) where marked. Draft only: not
applied to docs/release-notes/alpha-1.0.md. Nothing run on a host.
Table rows contain pipe characters by necessity (table syntax); the 220-character limit does not apply to them.

## New lines

| ID | Limitation | Trigger | What the user sees | Reference |
|---|---|---|---|---|
| L45 | An extending write past this mount's own unpublished append returns `EIO` on a blocking descriptor, or `EAGAIN` with `O_NONBLOCK` | This mount has appended to a file and not yet published the append, then a `write()` or `pwrite()` ends past the appended bytes. The write first tries to publish the append; a flush that stays BUSY or AGAIN, or the retry cap, fails the call (Codex 590; `src/client/efs_fuse/write.c:331-348`, `557-565`, `737-744`) | The call returns `-1` with `EIO` (blocking) or `EAGAIN` (nonblocking). There is no fixed deadline; the source gives none. Do: `fsync()` or `close()` the appending descriptor, then write past its end. The condition "an earlier `fsync()` or `close()` of that descriptor returned an error" leaves the append unpublished (by source; `src/client/write.c:11667-11685`) | [K273](../status/k/K273.md) |
| L46 | A mount can exit with status 1 when a member answers the protocol declaration and then stalls during start-up | A member answers the declaration, then does not answer the membership or Raft status exchange within the ordinary 30 s receive timeout (Codex 590; `src/client/efs_fuse/main.c:590-643`, `719-734`, `1127-1145`). A member that does not answer the declaration is skipped at start-up (`main.c:608-611`) | The foreground mount may continue with a healthy member, or exit 1 with `Could not establish the single Raft export root` if bootstrap fails (`main.c:723-729`). The background launcher exits 1 when its 30 s ready wait is spent. Do: retry the mount when the member answers, or bring the member back. No start-up option to exclude a member was found in `main.c` | [K202](../status/k/K202.md) |
| L47 | `fsync()` or `close()` on a full cluster can return `EIO` where `ENOSPC` is expected | The cluster is full and a flush fails before the members give their quota verdict. Only a quota verdict gives `ENOSPC`; any other flush failure gives `EIO` (Codex 590; `src/client/efs_fuse/write.c:1068-1074` for `fsync()`, `1138-1139` for `close()`) | The call returns `-1` with `EIO`. Bytes are kept and offered again on a later `fsync()` or `close()` unless the members refuse them for good (`src/client/write.c:4269-4280`, D86). Do: free space, then `fsync()` again. L41 covers the unreachable-server case; this line covers the other pre-verdict failures | [K176](../status/k/K176.md), L41 |

## Clause to add to L35 (dead issuer), with K148 wait check

Add to the Trigger cell of L35, after its current text: "or an issuing member is gone and its transaction stays unresolved after leadership moves. A terminal BUSY then makes `fsync()` return `EIO`; the server stops waiting 400 ms after the request began, checked between steps, and a step already started can run past it" ([K148](../status/k/K148.md)).

Source check (devel a15da70ac):
- The 80 x 5 ms is `HOST_READ_TRIES` 80 and `HOST_TICK_US` 5000 (`src/server/read_proof_host.h:21-22`), 400 ms.
- The REPORT wait loop's bound is `end`, set once on entry: `uint64_t end = now_us_() + (uint64_t)HOST_READ_TRIES * HOST_TICK_US;` (`src/server/raft_host.c:33554`, so 400 ms from entry). It is checked only at `raft_host.c:33568-33569` (`if (now_us_() >= end) return;`), and passed to `host_recover_dead_issuers(h, sh, end)` (`:33573`).
- `host_recover_dead_issuers` checks `end` only before each record (`raft_host.c:30192-30193`); `host_txn_recover_one` (`:30194`) has no deadline of its own, so one started recovery can run past `end`.
- The wait itself: the non-own apply wait has grant and cap both 400 ms (`raft_host.c:6676-6678`; `apply_wait.h:35-43` sets `cap_us` to the same value), so one wait is bounded at 400 ms absolute.
- The rerun comment says the last rerun is a whole REPORT with its own wait up to `HOST_APPLY_WAIT_CAP_US` (`raft_host.c:33541-33542`; define at `:114`, 2 s). I did not trace that rerun's wait mode, so its bound is taken from the comment.

So the bound is not "no caller bound". It is a 400 ms deadline from entry, checked between steps; started steps and the final rerun can exceed it. The earlier "80 x 5 ms with no caller bound" is corrected to this.

## Sentence for P22's owed times (utimensat without quorum)

Replace "the times are owed" in P22 with: "`utimensat()` with no quorum returns `EBUSY` when the last member answer was BUSY, otherwise `EIO` (`src/client/efs_fuse/namespace.c:485` and `490-492`;
SETATTR loop at `src/client/inode_rpc.c:3932-3946`)." `futimens()` is not in this sentence until a mounted cell confirms its errno.

## Not written as lines

- K146: no line. It stays Owed until lane 3 has a cell (Codex 590 gives the release and lock-retention path; no published coverage).

## L29 timers (K042): two timers, not one number

Source: devel a15da70ac.
- 15 s: the storage-fence barrier. `efs_session_revoke` calls `efs_session_storage_barrier` at `src/common/session_revoke.c:496` (phase name at :495). That calls `sess_retry_until` (:32-55), which
sets its own deadline at :39 (now + 15000 ms), clamped by any earlier caller deadline at :40, and repeats BUSY and NOT_PRIMARY with 100 ms pauses (:49-52). `include/efs/session_revoke.h:85-86` says
the same. L29's "repeats only BUSY and NOT_PRIMARY for 15 s ... phase=storage-fence" is correct for this timer.
- 20 s: the per-shard cleanup budget. `EFS_SESSION_CLEANUP_BUDGET_MS` is 20000 (`include/efs/session_revoke.h:84`). It bounds `efs_session_cleanup_bounded` (`src/common/session_revoke.c:97`, deadline
at :122-125), called per shard from `sess_item_step` (:291, :293) after the fence. Its BUSY and NOT_PRIMARY retries (:141-151) run until that deadline, only for steps the server certifies as
retry-safe (:133-140).

Sentence for K042's page: "The storage-fence step gives up after 15 s of BUSY or NOT_PRIMARY (`session_revoke.c:39`); each metadata shard's cleanup gets its own 20 s budget (`session_revoke.h:84`,
`session_revoke.c:122-125`), so a stop can fail at either phase."
